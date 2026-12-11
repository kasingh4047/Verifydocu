"""Builds the test report of one GitHub run: Markdown for its Summary page and one HTML file.

    python ci_report.py --results DIR --summary SUMMARY.md --html REPORT.html

DIR is searched for the result files in SUITES. A suite without a file is reported as missing,
and the test cases that need it as not run, never as passed. A failure marked test.fail() is a
known problem; any other failure is a new one.
"""
import argparse
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from build_report import ROOT, percent, playwright_specs, table
from report_html import page

SUITES = {"Backend tests": "backend-results.xml", "Browser tests": "browser-results.json", "Release tests": "release-results.json"}
LABELS = {"failed": "Failed", "known": "Known problem", "not_run": "Not executed", "skipped": "Skipped", "passed": "Passed"}
ICONS = {"failed": "❌", "known": "⚠️", "not_run": "➖", "skipped": "➖", "passed": "✅"}
# These run elsewhere: by hand, or in the AI testing agent job.
ELSEWHERE = ("k6-", "ai_testing_agent")
MAX_FAILURES = 50


def short(message: str) -> str:
    """The start of an error as inline code, which shows HTML and Markdown characters as they are."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", message).replace("`", "'")
    text = " ".join(text.split())
    return f"`{text[:300]}{'…' if len(text) > 300 else ''}`" if text else ""


def junit(path: Path):
    for case in ET.parse(path).getroot().iter("testcase"):
        problem = next((found for found in (case.find("failure"), case.find("error")) if found is not None), None)
        status = "failed" if problem is not None else "skipped" if case.find("skipped") is not None else "passed"
        yield f"{case.get('classname')}::{case.get('name')}", status, short(problem.get("message") or "") if problem is not None else ""


def playwright(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    # Problems outside a test, such as a server that did not start.
    for number, error in enumerate(data.get("errors", []), 1):
        yield f"{path.stem}::could not run properly ({number})", "failed", short(error.get("message", ""))
    for spec in playwright_specs(data):
        test = spec["tests"][0]
        last = test["results"][-1] if test["results"] else {}
        message = short(last.get("error", {}).get("message", ""))
        status = {"expected": "passed", "flaky": "passed", "skipped": "skipped"}.get(test["status"], "failed")
        if test["expectedStatus"] == "failed" and status == "passed":
            status = "known"
        elif test["expectedStatus"] == "failed" and last.get("status") == "passed":
            message = "The known problem seems to be fixed. Remove its test.fail() mark."
        elif test["status"] == "flaky":
            message = "Passed only when run again."
        yield f"{spec['file']}::{spec['title']}", status, message


def evaluate(case: dict, tests: dict[str, tuple[str, str]]) -> dict:
    if "blocked" in case:
        return {"status": "not_run", "actual": case["blocked"]}
    wanted = case["automated_by"]
    if not wanted or any(text.startswith(ELSEWHERE) for text in wanted):
        return {"status": "not_run", "actual": "Not part of this report: checked by hand or in another job."}
    matched = {name: result for name, result in tests.items() if any(text in name for text in wanted)}
    count = Counter(status for status, _ in matched.values())
    # One missing part is enough: the case is then only partly tested.
    missing = any(not any(text in name for name in matched) for text in wanted)
    if count["failed"]:
        status, actual = "failed", "Not as expected. See New failures."
    elif missing:
        status, actual = "not_run", "Some or all results are missing from this run."
    elif count["known"]:
        status, actual = "known", f"{case.get('actual_if_failed', 'Not as expected.')} ({case.get('defect', 'known problem')})"
    elif count["passed"]:
        status, actual = "passed", "As expected."
    else:
        status, actual = "skipped", "Skipped."
    if len(matched) > 1:
        actual += f" {count['passed']} of {len(matched)} automated checks passed."
    if any(result == "Passed only when run again." for _, result in matched.values()):
        actual += " Passed only when run again."
    return {"status": status, "actual": actual}


def details(case: dict) -> str:
    steps = "\n".join(f"{number}. {step}" for number, step in enumerate(case["steps"], 1))
    return (f"- **Priority:** {case['priority']}\n- **Precondition:** {case['precondition']}\n- **Test data:** {case['data']}\n\n"
            f"{steps}\n\n- **Expected:** {case['expected']}\n- **Actual:** {case['actual']}\n- **Status:** {LABELS[case['status']]}\n")


def folded(title: str, body: str, start: str = "") -> str:
    return f"<details{start}><summary>{title}</summary>\n\n{body}\n\n</details>\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("results", "summary", "html"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()

    tests, suites, missing, everything = {}, [], [], []
    for suite, filename in SUITES.items():
        path = next(args.results.rglob(filename), None) if args.results.is_dir() else None
        found = {name: (status, message) for name, status, message in (junit if filename.endswith(".xml") else playwright)(path)} if path else {}
        if not found:
            missing.append(suite)
            suites.append([suite, "❌ No results", "", "", "", ""])
            continue
        tests |= found
        rows = [[f"{ICONS[status]} {LABELS[status]}", short(name)] for name, (status, _) in found.items()]
        everything.append((f"{suite} ({len(found)})", table(["Result", "Test"], rows)))
        count = Counter(status for status, _ in found.values())
        suites.append([suite, "❌ Failed" if count["failed"] else "✅ Passed", count["passed"], count["failed"], count["known"], count["skipped"]])

    catalogue = json.loads((ROOT / "test-cases.json").read_text(encoding="utf-8"))["cases"]
    cases = [{**case, **evaluate(case, tests)} for case in catalogue]
    count = Counter(case["status"] for case in cases)
    executed = count["passed"] + count["failed"] + count["known"]

    failures = [(name, message) for name, (status, message) in tests.items() if status == "failed"]
    failure_rows = [[", ".join(case["id"] for case in catalogue if any(text in name for text in case["automated_by"])) or "None", short(name), message]
                    for name, message in failures[:MAX_FAILURES]]
    if failures:
        verdict = f"❌ {len(failures)} new test failure{'s' if len(failures) > 1 else ''}."
    elif missing:
        verdict = "❌ The tests did not finish."
    else:
        verdict = "✅ All tests passed, with no new failures." if not count["known"] else "✅ No new failures. Only the known problems below failed."
    if missing:
        verdict += f" No results from: {', '.join(missing)}. Open that job on this run's page to see why."

    results = table(["Test cases", "Number"], [
        ["Total test cases", len(cases)], ["Passed", count["passed"]], ["Failed", count["failed"]], ["Known problems", count["known"]],
        ["Not run here", count["not_run"] + count["skipped"]], ["Pass rate (of executed)", percent(count["passed"], executed)]])
    sections = [("Result", f"{verdict}\n\n{results}"),
                ("Automated tests", table(["Tests", "Result", "Passed", "New failures", "Known problems", "Skipped"], suites))]
    if failures:
        more = f"\n\nThe first {MAX_FAILURES} of {len(failures)} are shown." if len(failures) > MAX_FAILURES else ""
        sections.append(("New failures", table(["Test case", "Test", "Error"], failure_rows) + more))
    for status, heading in (("known", "Known problems"), ("not_run", "Not run here")):
        chosen = [[case["id"], case["scenario"], case["actual"]] for case in cases if case["status"] == status]
        if chosen:
            sections.append((heading, table(["Test case", "What it checks", "Details"], chosen)))
    common = "\n\n".join(f"## {heading}\n\n{body}" for heading, body in sections)

    env = os.environ.get
    run = f"{env('GITHUB_SERVER_URL', '')}/{env('GITHUB_REPOSITORY', '')}/actions/runs/{env('GITHUB_RUN_ID', '')}"
    facts = table(["", ""], [["Branch", env("GITHUB_REF_NAME", "local")], ["Commit", env("GITHUB_SHA", "local")[:7]],
                             ["GitHub run", run if env("GITHUB_RUN_ID") else "local"]])
    blocks = "\n".join(f"### {case['id']}: {case['scenario']}\n\n{details(case)}" for case in cases)
    every_test = "\n\n".join(f"### {heading}\n\n{body}" for heading, body in everything) or "No results."
    report = f"# DocuVerify test report\n\n{facts}\n\n{common}\n\n## Test cases\n\n{blocks}\n\n## All automated tests\n\n{every_test}"
    args.html.write_text(page(report), encoding="utf-8", newline="\n")

    modules: dict[str, list[dict]] = {}
    for case in cases:
        modules.setdefault(case["module"], []).append(case)
    groups = []
    for module, chosen in modules.items():
        states = Counter(ICONS[case["status"]] for case in chosen)
        inner = "\n".join(folded(f"{ICONS[case['status']]} {case['id']}: {html.escape(case['scenario'])}", details(case).replace('<', '&lt;')) for case in chosen)
        groups.append(folded(f"<b>{html.escape(module)}</b> ({', '.join(f'{icon} {number}' for icon, number in states.items())})", inner,
                             " open" if states["❌"] else ""))
    with args.summary.open("a", encoding="utf-8", newline="\n") as out:
        out.write(f"# DocuVerify test report\n\n{common}\n\n## Test cases\n\nClick an area, then a test case, to open it. "
                  "✅ passed, ❌ failed, ⚠️ known problem, ➖ not run here.\n\n" + "\n".join(groups)
                  + "\n## All automated tests\n\nEvery test that ran, including those that belong to no test case above.\n\n"
                  + ("\n".join(folded(heading, body) for heading, body in everything) or "No results.\n")
                  + "\nFor the full report with colours, download **test-report** under **Artifacts** on this page.\n")
    print(verdict.partition(" ")[2])  # without the icon, which a Windows console may not show


if __name__ == "__main__":
    main()
