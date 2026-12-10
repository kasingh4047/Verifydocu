"""Command line: python -m ai_testing_agent [--base COMMIT]"""
import argparse
import os
import sys
from pathlib import Path

from .agent import Outcome, run_agent
from .report import failed_tests, render
from .workspace import ToolError, Workspace

ROOT = Path(__file__).resolve().parents[1]
TESTED = ("backend/app/", "backend/alembic/")
# Proves that tests can run here before any money is spent.
PREFLIGHT = "backend/tests/test_bank_portal.py::test_customer_validation_duplicates_search_and_audit"


def publish(text: str, report_path: Path) -> None:
    report_path.write_text(text, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)


def annotate(level: str, message: str) -> None:
    print(f"::{level} title=AI testing agent::{message}" if os.environ.get("GITHUB_ACTIONS") else message)


def main(argv: list[str] | None = None, client=None) -> int:
    parser = argparse.ArgumentParser(prog="ai_testing_agent", description="Write and run tests for a code change.")
    parser.add_argument("--base", help="commit to compare with (default: the previous commit)")
    parser.add_argument("--max-cost-usd", type=float, default=2.0, help="stop after this estimated spend (default: 2)")
    parser.add_argument("--sandbox-user", help="Linux user that runs the tests, without network access")
    parser.add_argument("--report", type=Path, default=ROOT / "ai-test-report.md", help="where to write the report")
    args = parser.parse_args(argv)

    def skip(reason: str) -> int:
        publish(f"# AI testing agent\n\n**Skipped.** {reason}\n", args.report)
        annotate("notice", f"Skipped. {reason}")
        return 0

    # GitHub passes a missing secret as an empty value. Pull requests from forks never get it.
    if client is None and os.environ.get("ANTHROPIC_API_KEY") == "":
        return skip("The ANTHROPIC_API_KEY secret is not available to this run.")

    def fail(reason: str) -> int:
        publish(render(Outcome("incomplete", reason)), args.report)
        annotate("error", "The agent did not finish. See the run summary.")
        return 1

    try:
        workspace = Workspace(ROOT, args.base, args.sandbox_user)
        if not any(path.startswith(TESTED) for path in workspace.changed_files()):
            return skip("This change does not touch the backend code.")
        workspace.clear_generated()
        check = workspace.run_tests([PREFLIGHT])
    except ToolError as exc:
        return fail(str(exc))
    if check.exit_code != 0:
        print("\n".join(f"| {line}" for line in check.output.splitlines()), file=sys.stderr)
        return fail("An existing test could not be run in this environment, so the AI was not started.")

    import anthropic

    try:
        outcome = run_agent(client or anthropic.Anthropic(max_retries=4), workspace, args.max_cost_usd)
    except anthropic.AuthenticationError:
        return fail("The Anthropic API key was rejected.")
    except anthropic.APIStatusError as exc:
        return fail(f"The Anthropic API returned error {exc.status_code}: {exc.message}")
    except anthropic.APIConnectionError:
        return fail("The Anthropic API could not be reached.")
    except anthropic.AnthropicError as exc:  # for example, no credential on this machine
        return fail(str(exc))

    publish(render(outcome), args.report)
    if outcome.status != "complete":
        annotate("error", "The agent did not finish. See the run summary.")
        return 1
    # Findings are advice for a person, so they warn without failing the pipeline.
    if outcome.report["findings"] or failed_tests(outcome):
        annotate("warning", "Possible problems found. See the run summary.")
    else:
        annotate("notice", "No problems found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
