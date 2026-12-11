# Release tests

Checks a release against the real API and website, using a temporary database of synthetic
data on ports 18766 and 4174. It never touches a running copy of the app.

| Path | Contents |
|---|---|
| `tests/` | Playwright tests: smoke, API, security, UI, accessibility and database |
| `pages/`, `support/` | Page objects, API helpers and the seeded server |
| `test-data.json` | Valid, boundary, invalid and hostile test data |
| `sql/` | Read-only data checks: `python sql/run_checks.py <database>` |
| `performance/` | k6 load test of the verification queue |
| `test-cases.json` | Requirements and test cases |
| `build_report.py` | Builds the release report from result files |
| `report_html.py` | Turns the report into one HTML page that opens offline |
| `ci_report.py` | Builds the test report of each GitHub run |

## Run

From `frontend`, in PowerShell:

```powershell
$env:DOCUVERIFY_TEST_PYTHON = "$PWD\..\.venv\Scripts\python.exe"
npm.cmd run test:release
```

GitHub runs the same command on every push. Screenshots and traces of failures are in
`frontend/test-results/release`.

The load test needs [k6](https://k6.io) and is run by hand; `performance/queue.k6.js` has the
commands.

## Report of a GitHub run

Every run ends with a "Test report" job. It shows the report on the run's **Summary** page, also
when tests failed, and saves the HTML version there under **Artifacts** as `test-report`.

- **New failures** need attention. **Known problems** are the tests marked `test.fail()`.
- A test case is "Not run here" if it is checked by hand, runs in another job, or any of its
  results are missing.

## Known defects

A test for a known defect is marked `test.fail()`. It does not break the build, and it alerts
you when the defect is fixed, so the mark can be removed. The report still counts it as failed.

## For a new release

1. Add the new requirements and test cases to `test-cases.json`, and write their tests. Put the
   case ID at the start of the test title.
2. Run everything and collect the result files in one folder: Playwright JSON, pytest
   `--junitxml` files, and k6 `--summary-export` files named `k6-<users>.json`.
3. Copy the latest notes in `docs/qa`, update them, and build the report:
   `python qa/build_report.py --results <folder> --notes <notes> --out <report>`
4. Make the HTML version, next to the Markdown file: `python qa/report_html.py <report>`

A case with no result is reported as "Not executed", never as passed.
