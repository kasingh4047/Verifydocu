"""CSV, Excel and PDF writers for report exports.

* CSV and Excel cells that start with = + - @ (or tab/CR) are prefixed with an
  apostrophe so spreadsheet software never evaluates them as formulas.
* Excel output is a minimal Office Open XML workbook built with the standard
  library (no extra dependency), using inline strings.
* PDF output is laid out from simple HTML by PyMuPDF.
"""

import csv
import html
import io
import zipfile
from datetime import date, datetime

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        text = value.isoformat(sep=" ", timespec="seconds")
    elif isinstance(value, date):
        text = value.isoformat()
    else:
        text = str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def to_csv(headers: list[str], rows: list[list]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows([[safe_cell(value) for value in row] for row in rows])
    return ("﻿" + buffer.getvalue()).encode("utf-8")  # BOM so Excel detects UTF-8


def _column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _xml(text: str) -> str:
    # Drop characters XML 1.0 cannot represent.
    return html.escape("".join(char for char in text if char in "\t\n\r" or ord(char) >= 32), quote=True)


def to_xlsx(sheet_name: str, headers: list[str], rows: list[list]) -> bytes:
    def row_xml(number: int, values: list) -> str:
        cells = []
        for index, value in enumerate(values):
            reference = f"{_column(index)}{number}"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{reference}" t="inlineStr"{" s=\"1\"" if number == 1 else ""}><is><t xml:space="preserve">{_xml(safe_cell(value))}</t></is></c>')
        return f'<row r="{number}">{"".join(cells)}</row>'

    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             + row_xml(1, headers) + "".join(row_xml(number, row) for number, row in enumerate(rows, start=2))
             + "</sheetData></worksheet>")
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{_xml(sheet_name[:31])}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="2"><xf/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": sheet,
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


PDF_STYLE = """
body { font-family: sans-serif; font-size: 9pt; color: #1F2937; }
h1 { font-size: 16pt; color: #14243A; margin-bottom: 2pt; }
h2 { font-size: 11pt; color: #14243A; margin-top: 12pt; }
p.meta { color: #64748B; font-size: 8pt; }
table { border-collapse: collapse; width: 100%; }
th { background-color: #F1F5F9; text-align: left; font-size: 8pt; padding: 3pt; }
td { border-bottom: 1px solid #E5E9F0; padding: 3pt; font-size: 8pt; }
"""


def html_table(headers: list[str], rows: list[list]) -> str:
    head = "".join(f"<th>{html.escape(str(item))}</th>" for item in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(safe_cell(value))}</td>" for value in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def to_pdf(title: str, meta: str, sections: list[tuple[str, list[str], list[list]]]) -> bytes:
    import pymupdf

    body = f"<h1>{html.escape(title)}</h1><p class='meta'>{html.escape(meta)}</p>"
    body += "".join(f"<h2>{html.escape(heading)}</h2>{html_table(headers, rows)}" for heading, headers, rows in sections)
    story = pymupdf.Story(html=f"<html><body>{body}</body></html>", user_css=PDF_STYLE)
    output = io.BytesIO()
    writer = pymupdf.DocumentWriter(output)
    page = pymupdf.paper_rect("a4-l")
    area = page + (36, 36, -36, -36)
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
    writer.close()
    return output.getvalue()
