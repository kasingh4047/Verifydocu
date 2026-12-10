"""Run sla-checks.sql against a database, read only: python run_checks.py <database>"""
import re
import sqlite3
import sys
from pathlib import Path

text = (Path(__file__).parent / "sla-checks.sql").read_text(encoding="utf-8")
connection = sqlite3.connect(f"{Path(sys.argv[1]).resolve().as_uri()}?mode=ro", uri=True)
failed = False
try:
    for name, query in re.findall(r"-- name: ([^\n]+)\n(.+?;)", text, re.S):
        rows = connection.execute(query).fetchall()
        failed = failed or bool(rows)
        print(f"FAIL {name}: {len(rows)} rows, e.g. {rows[0]}" if rows else f"ok   {name}")
finally:
    connection.close()
sys.exit(failed)
