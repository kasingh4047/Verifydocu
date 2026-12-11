"""Builds a release test report. Every status and number comes from result files.

    python build_report.py --results DIR --notes NOTES.md --out REPORT.md

DIR holds the raw output of the test runs: Playwright JSON, pytest JUnit XML and k6 summary
exports (named k6-<users>.json). If a test appears in several files, the newest file wins
and the report says that it was rerun. NOTES.md is the written part of the report; its
{{SUMMARY}}, {{COVERAGE}}, {{RTM}}, {{FAILED}} and {{TEST_CASES}} markers are filled in.
"""
import argparse
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
LABELS = {"passed": "Passed", "failed": "**Failed**", "skipped": "Skipped", "blocked": "Blocked", "not_run": "Not executed"}


def playwright_specs(suite: dict):
    for child in suite.get("suites", []):
        yield from playwright_specs(child)
    yield from suite.get("specs", [])


def playwright_tests(suite: dict):
    for spec in playwright_specs(suite):
        status = spec["tests"][0]["results"][-1]["status"]
        yield f"{spec['file']}::{spec['title']}", {"timedOut": "failed", "interrupted": "failed"}.get(status, status)


def read_results(folder: Path) -> dict[str, list[str]]:
    """Every outcome of every test, oldest first."""
    outcomes: dict[str, list[str]] = {}
    for path in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime):
        if path.suffix == ".xml":
            found = [(f"{case.get('classname')}::{case.get('name')}",
                      "failed" if case.find("failure") is not None or case.find("error") is not None
                      else "skipped" if case.find("skipped") is not None else "passed")
                     for case in ET.parse(path).getroot().iter("testcase")]
        elif path.suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            if path.name.startswith("k6-"):
                # k6 marks a crossed limit as true.
                crossed = any(value for metric in data["metrics"].values() for value in metric.get("thresholds", {}).values())
                found = [(path.stem, "failed" if crossed else "passed")]
            elif "suites" in data:
                found = list(playwright_tests(data))
            else:
                continue
        else:
            continue
        for name, status in found:
            outcomes.setdefault(name, []).append(status)
    return outcomes


def evaluate(case: dict, outcomes: dict[str, list[str]]) -> dict:
    if "blocked" in case:
        return {"status": "blocked", "actual": case["blocked"]}
    matched = {name: runs for name, runs in outcomes.items() if any(text in name for text in case["automated_by"] + case.get("recorded_as", []))}
    if not matched:
        return {"status": "not_run", "actual": "No result found for this test."}
    final = Counter(runs[-1] for runs in matched.values())
    status = "failed" if final["failed"] else "passed" if final["passed"] else "skipped"
    actual = case.get("actual_if_failed", "Not as expected.") if status == "failed" else "As expected." if status == "passed" else "Skipped."
    if len(matched) > 1:
        actual += f" {final['passed']} of {len(matched)} automated checks passed."
    if any("failed" in runs[:-1] for runs in matched.values()):
        actual += " Passed only when run again; see the notes."
    return {"status": status, "actual": actual}


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def table(header: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(line) + " |" for line in (header, ["---"] * len(header))]
                     + ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("results", "notes", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    catalogue = json.loads((ROOT / "test-cases.json").read_text(encoding="utf-8"))
    outcomes = read_results(args.results)
    cases = [{**case, **evaluate(case, outcomes)} for case in catalogue["cases"]]

    count = Counter(case["status"] for case in cases)
    executed = count["passed"] + count["failed"]
    final = Counter(runs[-1] for runs in outcomes.values())
    summary = table(["Metric", "Value"], [
        ["Total test cases", len(cases)], ["Executed", executed], ["Passed", count["passed"]], ["Failed", count["failed"]],
        ["Blocked", count["blocked"]], ["Skipped", count["skipped"]], ["Not executed", count["not_run"]],
        ["Execution rate", percent(executed, len(cases))], ["Pass rate (of executed)", percent(count["passed"], executed)],
        ["Fail rate (of executed)", percent(count["failed"], executed)],
        ["Individual automated checks behind these cases", f"{len(outcomes)}: {final['passed']} passed, {final['failed']} failed, {final['skipped']} skipped"],
    ])

    def coverage(label: str, chosen: list[dict]) -> list:
        automated = [case for case in chosen if case.get("automated_by")]
        return [label, len(chosen), len(automated), percent(len(automated), len(chosen))]

    groups = {"UI and accessibility": {"UI", "Accessibility", "End-to-end", "Smoke"}, "API, security and data": {"API", "Negative", "Boundary", "Functional", "Security", "Role access", "Database"},
              "Regression": {"Regression"}}
    coverage_table = table(["Area", "Test cases", "Automated", "Share"], [coverage("All", cases)] + [
        coverage(label, [case for case in cases if case["type"] in types]) for label, types in groups.items()])

    rtm = []
    for requirement in catalogue["requirements"]:
        linked = [case for case in cases if requirement["id"] in case["requirements"]]
        states = Counter(case["status"] for case in linked)
        automated = sum(bool(case.get("automated_by")) for case in linked)
        rtm.append([requirement["id"], requirement["description"], ", ".join(case["id"] for case in linked),
                    f"{automated} of {len(linked)}", ", ".join(f"{number} {LABELS[state].strip('*').lower()}" for state, number in states.items()), requirement["risk"]])

    details = []
    for case in cases:
        steps = "\n".join(f"{number}. {step}" for number, step in enumerate(case["steps"], 1))
        details.append(
            f"### {case['id']}: {case['scenario']}\n\n"
            f"- **Module:** {case['module']}\n- **Type:** {case['type']}\n- **Priority:** {case['priority']}\n"
            f"- **Precondition:** {case['precondition']}\n- **Test data:** {case['data']}\n\n**Steps**\n\n{steps}\n\n"
            f"- **Expected:** {case['expected']}\n- **Actual:** {case['actual']}\n- **Status:** {LABELS[case['status']]}\n")

    failed = [[case["id"], case["scenario"], case["actual"], case.get("defect", "")] for case in cases if case["status"] == "failed"]
    report = args.notes.read_text(encoding="utf-8")
    for marker, text in {
        "SUMMARY": summary, "COVERAGE": coverage_table,
        "RTM": table(["Requirement", "Description", "Test cases", "Automated", "Result", "Risk"], rtm),
        "FAILED": table(["Test case", "Scenario", "What happened", "Defect"], failed) if failed else "None.",
        "TEST_CASES": "\n".join(details),
    }.items():
        report = report.replace("{{" + marker + "}}", text)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8", newline="\n")
    print(summary)
    for case in cases:
        if case["status"] != "passed":
            print(case["status"], case["id"], case["actual"])


if __name__ == "__main__":
    main()
