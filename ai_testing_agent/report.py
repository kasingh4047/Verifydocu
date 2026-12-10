"""Turns an agent outcome into the Markdown page shown on the GitHub run."""
import html

from .agent import MODEL, Outcome

SEVERITY = {"high": 0, "medium": 1, "low": 2}
MARKUP = {ord(char): f"&#{ord(char)};" for char in "\\`*_[]|@~"}


def plain(text: str) -> str:
    """Model-written text on one line, with nothing that GitHub would treat as markup."""
    return html.escape(" ".join(str(text).split()), quote=False).translate(MARKUP)


def failed_tests(outcome: Outcome) -> list[str]:
    results = outcome.final_run.results if outcome.final_run else {}
    return sorted(test for test, result in results.items() if result == "failed")


def render(outcome: Outcome) -> str:
    findings = sorted(outcome.report.get("findings", []), key=lambda f: SEVERITY.get(f["severity"], 3))
    cited = {finding["test"].split("[")[0] for finding in findings}  # ids without pytest parameters
    failed = failed_tests(outcome)
    lines = ["# AI testing agent", ""]
    if outcome.status != "complete":
        lines += [f"**Did not finish.** {plain(outcome.reason)} Do not read this run as a pass.", ""]
    elif findings:
        lines += [f"**{len(findings)} possible problem{'s' if len(findings) != 1 else ''} found.** "
                  "Written by an AI: check each one before changing the code.", ""]
    elif failed:
        lines += ["**No problem was reported, but some generated tests fail.** See below.", ""]
    else:
        lines += ["**No problems found.** This lowers the risk; it does not prove the change is correct.", ""]
    if outcome.report:
        lines += [plain(outcome.report["summary"]), ""]

    for number, finding in enumerate(findings, 1):
        confirmed = finding["test"].split("[")[0] in failed
        evidence = f"a generated test fails: {plain(finding['test'])}" if confirmed else "no failing test confirms this"
        lines += [f"## {number}. {plain(finding['title'])}", "",
                  f"- **Severity:** {plain(finding['severity'])}", f"- **Where:** {plain(finding['file'])}",
                  f"- **Evidence:** {evidence}", "", plain(finding["explanation"]), ""]

    unexplained = [test for test in failed if test not in cited]
    if unexplained:
        lines += ["## Failing tests the agent did not explain", "", *(f"- {plain(test)}" for test in unexplained), ""]
    if outcome.report.get("not_tested"):
        lines += ["## Not tested", "", plain(outcome.report["not_tested"]), ""]

    results = list(outcome.final_run.results.values()) if outcome.final_run else []
    lines += ["---", f"Generated tests: {results.count('passed')} passed, {results.count('failed')} failed, "
              f"{results.count('skipped')} skipped. Estimated cost ${outcome.cost:.2f}, {outcome.turns} steps, {MODEL}."]
    return "\n".join(lines) + "\n"
