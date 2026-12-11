"""Turns a release test report into one HTML file that opens offline in any browser.

    python report_html.py REPORT.md            writes REPORT.html next to it

Handles only the Markdown that build_report.py and the notes use: headings, paragraphs,
tables, flat lists, bold and code.
"""
import argparse
import html
import re
from pathlib import Path

STATUS = {"Passed": "pass", "Failed": "fail", "Blocked": "block", "Skipped": "block", "Not executed": "block", "Known problem": "known"}
ITEM = re.compile(r"(-|\d+\.) +(.*)")


def inline(text: str) -> str:
    parts = re.split(r"`([^`]*)`", text)  # odd parts are code
    return "".join(f"<code>{html.escape(part)}</code>" if number % 2 else re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(part))
                   for number, part in enumerate(parts))


def cells(line: str) -> list[str]:
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def convert(text: str) -> str:
    """Markdown blocks to HTML. Headings are handled by the caller."""
    lines, out, at = text.split("\n"), [], 0
    while at < len(lines):
        line = lines[at]
        if not line.strip():
            at += 1
        elif line.startswith("|"):
            rows = []
            while at < len(lines) and lines[at].startswith("|"):
                rows.append(cells(lines[at]))
                at += 1
            head = "<thead><tr>" + "".join(f'<th scope="col">{inline(c)}</th>' for c in rows[0]) + "</tr></thead>" if any(rows[0]) else ""
            body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in rows[2:])
            out.append(f'<div class="scroll" tabindex="0"><table>{head}<tbody>{body}</tbody></table></div>')
        elif match := ITEM.match(line):
            tag, items = "ul" if match[1] == "-" else "ol", []
            while at < len(lines) and lines[at].strip():
                if match := ITEM.match(lines[at]):
                    items.append(match[2])
                else:
                    items[-1] += " " + lines[at].strip()
                at += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline(item)}</li>" for item in items) + f"</{tag}>")
        else:
            paragraph = []
            while at < len(lines) and lines[at].strip() and not lines[at].startswith("|") and not ITEM.match(lines[at]):
                paragraph.append(lines[at].strip())
                at += 1
            out.append(f"<p>{inline(' '.join(paragraph))}</p>")
    return "\n".join(out)


def split(text: str, marker: str) -> tuple[str, list[tuple[str, str]]]:
    first, *rest = re.split(rf"^{marker} ", text, flags=re.M)
    return first, [(part.partition("\n")[0].strip(), part.partition("\n")[2]) for part in rest]


def metric(text: str, name: str, required: bool = True) -> str | None:
    match = re.search(rf"^\| {re.escape(name)} \| (.+?) \|$", text, re.M)
    if match is None:
        if not required:
            return None
        raise SystemExit(f"The report has no '{name}' value")
    return match[1]


def test_cases(body: str) -> str:
    intro, cases = split(body, "###")
    counts, blocks = {}, []
    for title, text in cases:
        match = re.search(r"^- \*\*Status:\*\* \**(.+?)\**$", text, re.M)
        if match is None or match[1] not in STATUS:
            raise SystemExit(f"Unknown status for {title}")
        status = match[1]
        counts[status] = counts.get(status, 0) + 1
        case_id, _, name = title.partition(": ")
        blocks.append(f'<details data-status="{STATUS[status]}"{"" if status == "Passed" else " open"}><summary><code>{case_id}</code>'
                      f'<span>{inline(name)}</span><b class="chip {STATUS[status]}">{status}</b></summary><div>{convert(text)}</div></details>')
    groups = {"all": len(cases)}
    for status, number in counts.items():
        groups[STATUS[status]] = groups.get(STATUS[status], 0) + number
    names = {"all": "All", "pass": "Passed", "fail": "Failed", "known": "Known problems", "block": "Not run"}
    buttons = "".join(f'<button type="button" data-filter="{key}" aria-pressed="{str(key == "all").lower()}">{names[key]} ({groups[key]})</button>'
                      for key in names if key in groups)
    return f'{convert(intro)}<div class="filters" role="group" aria-label="Show test cases">{buttons}</div>{"".join(blocks)}'


def page(text: str) -> str:
    intro, sections = split(text, "##")
    title = intro.strip().partition("\n")[0].removeprefix("# ")
    # A release report has Blocked; the report of a GitHub run has the other two optional ones.
    optional = ("Known problems", "Not run here", "Blocked")
    tiles = "".join(f'<div class="tile {style}"><span>{label}</span><strong>{value}</strong></div>' for label, name, style in (
        ("Test cases", "Total test cases", ""), ("Passed", "Passed", "pass"), ("Failed", "Failed", "fail"),
        ("Known problems", "Known problems", "block"), ("Not run here", "Not run here", "block"), ("Blocked", "Blocked", "block"),
        ("Pass rate", "Pass rate (of executed)", "")) if (value := metric(text, name, name not in optional)) is not None)
    nav, main = [], []
    for number, (heading, body) in enumerate(sections):
        nav.append(f'<a href="#s{number}">{inline(heading)}</a>')
        if heading == "Test cases":
            content = test_cases(body)
        else:
            first, subsections = split(body, "###")
            content = convert(first) + "".join(f'<article><h3>{inline(name)}</h3>{convert(part)}</article>' for name, part in subsections)
        main.append(f'<section id="s{number}"><h2>{inline(heading)}</h2>{content}</section>')
    return TEMPLATE.replace("{{title}}", html.escape(title)).replace("{{facts}}", convert(intro.partition("\n")[2])) \
        .replace("{{tiles}}", tiles).replace("{{nav}}", "".join(nav)).replace("{{main}}", "\n".join(main))


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{title}}</title>
<style>
:root { --navy: #14233b; --blue: #1d4ed8; --text: #1f2937; --muted: #4b5563; --line: #dde3ec; --bg: #f4f6fa;
  --pass: #166534; --pass-bg: #dcfce7; --fail: #991b1b; --fail-bg: #fee2e2; --block: #854d0e; --block-bg: #fef3c7; }
* { box-sizing: border-box; }
html { scroll-behavior: smooth; scroll-padding-top: 16px; }
body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.6 "Segoe UI", system-ui, -apple-system, Arial, sans-serif; }
header { background: var(--navy); color: #fff; padding: 32px max(24px, calc((100vw - 1240px) / 2)); }
header h1 { margin: 0 0 12px; font-size: 28px; line-height: 1.25; }
header table { border: 0; width: auto; }
header td { border: 0; padding: 2px 20px 2px 0; color: #e2e8f0; overflow-wrap: anywhere; }
header td:first-child { color: #a9b8d0; white-space: nowrap; }
header code { background: rgba(255,255,255,.14); color: #fff; }
.layout { max-width: 1288px; margin: 0 auto; padding: 24px; display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 28px; }
nav { position: sticky; top: 24px; align-self: start; display: flex; flex-direction: column; }
nav a { color: var(--muted); text-decoration: none; padding: 6px 10px; border-radius: 6px; font-size: 14px; }
nav a:hover { background: #e6ebf4; color: var(--navy); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; margin-bottom: 20px; }
.tile, section { background: #fff; border: 1px solid var(--line); border-radius: 10px; }
.tile { padding: 14px 16px; }
.tile span { display: block; color: var(--muted); font-size: 13px; }
.tile strong { font-size: 28px; line-height: 1.2; color: var(--navy); }
.tile.pass strong { color: var(--pass); } .tile.fail strong { color: var(--fail); } .tile.block strong { color: var(--block); }
section { padding: 20px 24px; margin-bottom: 20px; }
h2 { margin: 0 0 12px; font-size: 20px; color: var(--navy); }
h3 { margin: 0 0 8px; font-size: 16px; color: var(--navy); }
article { border-top: 1px solid var(--line); padding-top: 18px; margin-top: 18px; }
section > p, section > ul, section > ol, article > ul, article > ol { max-width: 80ch; }
ul, ol { padding-left: 22px; } li { margin: 3px 0; }
code { background: #eef2f8; border-radius: 4px; padding: 1px 5px; font: 13px Consolas, ui-monospace, monospace; overflow-wrap: anywhere; }
.scroll { overflow-x: auto; margin: 12px 0; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; vertical-align: top; padding: 8px 12px; border-bottom: 1px solid var(--line); }
th { background: #f1f4f9; color: var(--navy); white-space: nowrap; }
.filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
button { font: inherit; font-size: 14px; padding: 6px 14px; border: 1px solid #94a3b8; border-radius: 999px; background: #fff; color: var(--text); cursor: pointer; }
button[aria-pressed=true] { background: var(--blue); border-color: var(--blue); color: #fff; }
details { border: 1px solid var(--line); border-radius: 8px; margin-bottom: 8px; }
summary { display: flex; align-items: center; gap: 12px; padding: 10px 14px; cursor: pointer; }
summary span { flex: 1; min-width: 0; } summary code { white-space: nowrap; }
details > div { padding: 2px 18px 10px; border-top: 1px solid var(--line); font-size: 14px; }
.chip { font-size: 12px; padding: 2px 10px; border-radius: 999px; white-space: nowrap; }
.chip.pass { background: var(--pass-bg); color: var(--pass); } .chip.fail { background: var(--fail-bg); color: var(--fail); } .chip.block, .chip.known { background: var(--block-bg); color: var(--block); }
a:focus-visible, button:focus-visible, summary:focus-visible, .scroll:focus-visible { outline: 3px solid #60a5fa; outline-offset: 2px; }
@media (max-width: 860px) { .layout { grid-template-columns: minmax(0, 1fr); padding: 16px; } nav { display: none; } section { padding: 16px; } }
@media print { body { background: #fff; font-size: 11pt; } header { background: #fff; color: #000; padding: 0 0 12px; } header td, header td:first-child { color: #000; }
  .layout { display: block; padding: 0; } nav, .filters { display: none; } section { border: 0; padding: 0; } details, tr, .tile { break-inside: avoid; } }
</style>
</head>
<body>
<header><h1>{{title}}</h1>{{facts}}</header>
<div class="layout">
<nav aria-label="Report sections">{{nav}}</nav>
<main><div class="tiles">{{tiles}}</div>
{{main}}</main>
</div>
<script>
const buttons = [...document.querySelectorAll('[data-filter]')];
buttons.forEach((button) => button.addEventListener('click', () => {
  buttons.forEach((other) => other.setAttribute('aria-pressed', String(other === button)));
  document.querySelectorAll('details').forEach((item) => { item.hidden = !['all', item.dataset.status].includes(button.dataset.filter); });
}));
// Print every test case in full, then put the page back as it was.
let closed = [];
addEventListener('beforeprint', () => { closed = [...document.querySelectorAll('details:not([open])')]; closed.forEach((item) => { item.open = true; }); });
addEventListener('afterprint', () => closed.forEach((item) => { item.open = false; }));
</script>
</body>
</html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    source = parser.parse_args().report
    target = source.with_suffix(".html")
    target.write_text(page(source.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    print(target)
