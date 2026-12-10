# AI testing agent

On every push to `main` and every pull request, this agent reads the backend change, writes
new tests for it, runs them, and reports possible bugs the existing tests miss. It uses
Claude (`claude-opus-5-5`) through the Anthropic API.

It runs as the "AI testing agent" job in `.github/workflows/ci.yml`, after the normal backend
tests pass. It is skipped when a change does not touch `backend/app` or `backend/alembic`.

## Setup (once)

1. Create an API key at <https://platform.claude.com> and add credit to the account. Set a
   monthly spend limit there too.
2. In the GitHub repository, open Settings > Secrets and variables > Actions > New repository
   secret. Name it `ANTHROPIC_API_KEY` and paste the key as the value.

Without the secret the job still succeeds, and its summary says "Skipped". Pull requests from
forks are always skipped, because GitHub does not give them secrets.

## Reading the result

Open the run in the GitHub Actions tab. The report is on the summary page, and the generated
tests are in the `ai-testing-agent` download.

| Result | Meaning |
|---|---|
| No problems found | The agent's tests passed. This does not prove the change is correct. |
| Possible problems found | A warning; the pipeline stays green. Check each one. |
| Did not finish | The job fails: a limit was reached, or the API or environment had an error. |
| Skipped | No API key, or no backend change. |

A finding backed by a failing test was run again after the agent finished. The test itself can
still be wrong, so read it first. Generated tests are never committed. To keep one, rename it so
it no longer starts with `test_ai_`, and commit it.

## Cost and privacy

- A run stops once its estimated cost reaches $2 (`--max-cost-usd` in the workflow). The last
  request can go slightly over.
- The change, and any tracked project file the agent opens, is sent to Anthropic. Files ignored
  by git, such as `.env`, databases and uploaded documents, cannot be opened.
- If a safety check declines a request, the API retries it on another Claude model.

## Safety

The AI can only read tracked files, write `backend/tests/test_ai_*.py` and run backend tests. In
CI those tests run as a separate Linux user with no network, no sudo and no access to the API key.

The sandbox needs Linux. On a developer PC, the generated tests run as you, with a temporary
database and without the API key in their environment.

## Running it on a PC

From the project root, to test the latest commit:

```powershell
.\.venv\Scripts\python.exe -m pip install -r ai_testing_agent\requirements.txt
$env:ANTHROPIC_API_KEY = "your key"
.\.venv\Scripts\python.exe -m ai_testing_agent
```

The report is written to `ai-test-report.md`. The agent's own tests need no key and cost nothing:

```powershell
.\.venv\Scripts\python.exe -m pytest ai_testing_agent\tests
```
