"""Offline tests: no API key, no network and no cost."""
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from ai_testing_agent import __main__ as cli
from ai_testing_agent import agent
from ai_testing_agent.agent import Outcome, run_agent
from ai_testing_agent.report import render
from ai_testing_agent.workspace import TestRun, ToolError, Workspace

FAILING = "def test_total():\n    assert 1 == 2\n"
REPORT = {"summary": "Checked totals.", "not_tested": "", "findings": [{
    "title": "Total is wrong", "severity": "high", "file": "backend/app/a.py:1",
    "explanation": "It is off by one.", "test": "backend/tests/test_ai_total.py::test_total"}]}


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "backend/app").mkdir(parents=True)
    (tmp_path / "backend/tests").mkdir()
    (tmp_path / "backend/app/a.py").write_text("x = 1\n")
    (tmp_path / "backend/tests/test_ai_kept.py").write_text("def test_ok():\n    pass\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "one")
    (tmp_path / "backend/app/a.py").write_text("x = 2\n")
    git(tmp_path, "commit", "-qam", "two")
    (tmp_path / ".env").write_text("SECRET=1")
    return tmp_path


def call(name, number=1, **args):
    return SimpleNamespace(type="tool_use", id=f"toolu_{number}", name=name, input=args)


def message(*content, stop="tool_use", output_tokens=100):
    usage = SimpleNamespace(input_tokens=100, output_tokens=output_tokens, cache_creation_input_tokens=0, cache_read_input_tokens=None)
    return SimpleNamespace(content=list(content), stop_reason=stop, usage=usage)


class FakeClient:
    """Replays prepared responses and records what was sent."""

    def __init__(self, *responses):
        self.responses, self.sent = list(responses), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.sent.append({**request, "messages": list(request["messages"])})
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


# --- what the agent may touch ---

@pytest.mark.parametrize("path", [".env", "../outside.txt", ".git/config", "backend/app"])
def test_only_tracked_files_can_be_read(repo, path):
    with pytest.raises(ToolError):
        Workspace(repo).read_file(path, 1, 10)


@pytest.mark.parametrize("name", ["test_bank_portal.py", "../app/test_ai_x.py", "conftest.py", "test_ai_x.py/../conftest.py", "test_ai_kept.py"])
def test_only_new_generated_test_files_can_be_written(repo, name):
    with pytest.raises(ToolError):
        Workspace(repo).write_test(name, "x = 1\n")


@pytest.mark.parametrize("target", ["--version", "-c/etc/passwd", "backend/app/a.py", "backend/tests/test_ai_missing.py"])
def test_run_tests_refuses_options_and_other_paths(repo, target):
    with pytest.raises(ToolError):
        Workspace(repo).run_tests([target])


def test_test_code_cannot_see_the_api_key(repo, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-token")
    workspace = Workspace(repo)
    workspace.write_test("test_ai_env.py", (
        "import os\n\ndef test_env():\n"
        "    assert not [k for k in os.environ if k.startswith(('ANTHROPIC', 'GITHUB'))]\n"
        "    assert 'ai-tester-' in os.environ['DOCUVERIFY_DATABASE_URL']\n"))
    run = workspace.run_tests(["backend/tests/test_ai_env.py"])
    assert run.results == {"backend/tests/test_ai_env.py::test_env": "passed"}, run.output


def test_the_code_under_test_comes_from_this_checkout(repo):
    (repo / "backend/app/__init__.py").write_text("MARKER = 'this checkout'\n")
    workspace = Workspace(repo)
    workspace.write_test("test_ai_where.py", "import app\n\ndef test_where():\n    assert app.MARKER == 'this checkout'\n")
    run = workspace.run_tests(["backend/tests/test_ai_where.py"])
    assert run.exit_code == 0, run.output


def test_sandbox_command_drops_privileges_network_and_environment(repo, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    workspace = Workspace(repo, sandbox_user="aitester")
    real, seen = subprocess.run, []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or real(["git", "--version"], **kw))
    workspace.run_tests(["backend/tests/test_ai_kept.py"])
    command = seen[0]
    assert command[:4] == ["sudo", "-n", "unshare", "--net"]
    assert command[command.index("runuser"):][:6] == ["runuser", "-u", "aitester", "--", "env", "-i"]
    assert not any("synthetic-key" in part for part in command)


def test_results_cover_classes_parameters_and_import_errors(repo):
    workspace = Workspace(repo)
    workspace.write_test("test_ai_mix.py", (
        "import pytest\n\nclass TestA:\n    def test_in_class(self):\n        pass\n\n"
        "@pytest.mark.parametrize('n', [1, 2, 3])\ndef test_each(n):\n    assert n != 2\n"))
    assert workspace.run_tests(["backend/tests/test_ai_mix.py"]).results == {
        "backend/tests/test_ai_mix.py::TestA::test_in_class": "passed", "backend/tests/test_ai_mix.py::test_each": "failed"}
    workspace.write_test("test_ai_broken.py", "import no_such_module_here\n")
    assert workspace.run_tests(["backend/tests/test_ai_broken.py"]).results == {"backend/tests/test_ai_broken.py": "failed"}


def test_missing_base_commit_falls_back_to_the_previous_one(repo):
    for base in (None, "", "0" * 40, "--help"):
        workspace = Workspace(repo, base)
        assert workspace.changed_files() == ["backend/app/a.py"]
        assert "+x = 2" in workspace.backend_diff()


def test_search_reports_matches_and_bad_patterns(repo):
    workspace = Workspace(repo)
    assert workspace.search_code("x = [0-9]", "backend/app/") == "backend/app/a.py:1:x = 2\n"
    assert workspace.search_code("nothing-here", "") == "No matches."
    with pytest.raises(ToolError):
        workspace.search_code("(", "")


# --- the loop ---

def test_agent_writes_a_test_and_its_finding_is_confirmed_by_a_fresh_run(repo):
    client = FakeClient(
        message(call("write_test", 1, filename="test_ai_total.py", content=FAILING), call("read_file", 2, path=".env", start_line=1, line_count=5)),
        message(call("submit_report", **REPORT)),
    )
    outcome = run_agent(client, Workspace(repo), max_cost=1)
    assert outcome.status == "complete" and outcome.turns == 2
    results = client.sent[1]["messages"][-1]["content"]
    assert [(r["tool_use_id"], r["is_error"]) for r in results] == [("toolu_1", False), ("toolu_2", True)]
    # Earlier messages are never rewritten.
    assert client.sent[1]["messages"][:1] == client.sent[0]["messages"]
    text = render(outcome)
    assert "1 possible problem found" in text and "a generated test fails" in text


def test_a_finding_without_a_failing_test_is_marked_unconfirmed(repo):
    outcome = run_agent(FakeClient(message(call("submit_report", **REPORT))), Workspace(repo), max_cost=1)
    assert "no failing test confirms this" in render(outcome)


def test_cost_limit_warns_then_stops_and_is_not_reported_as_a_pass(repo):
    client = FakeClient(message(call("list_files", prefix=""), output_tokens=20_000))  # $0.40 a turn
    outcome = run_agent(client, Workspace(repo), max_cost=1)
    assert outcome.status == "incomplete" and outcome.turns == 3
    assert "close to its limit" in client.sent[2]["messages"][-1]["content"][-1]["text"]
    assert "Did not finish" in render(outcome) and "No problems found" not in render(outcome)


def test_cut_off_tool_call_is_not_run(repo):
    workspace = Workspace(repo)
    client = FakeClient(
        message(call("write_test", filename="test_ai_total.py", content="def test_x():\n    pass\n"), stop="max_tokens"),
        message(call("submit_report", summary="s", not_tested="", findings=[])))
    run_agent(client, workspace, max_cost=1)
    assert workspace.generated == []


def test_refusal_silence_and_turn_limit_are_incomplete(repo, monkeypatch):
    workspace = Workspace(repo)
    assert "declined" in run_agent(FakeClient(message(stop="refusal")), workspace, 1).reason
    silent = FakeClient(message(SimpleNamespace(type="text", text="Done."), stop="end_turn"))
    assert "without sending a report" in run_agent(silent, workspace, 1).reason
    assert len(silent.sent) == 2
    monkeypatch.setattr(agent, "MAX_TURNS", 3)
    assert "limit of 3 steps" in run_agent(FakeClient(message(call("list_files", prefix=""))), workspace, 10).reason


def test_report_text_cannot_inject_markup():
    finding = {**REPORT["findings"][0], "title": "x\n# <img src=x> [a](http://b) @someone"}
    text = render(Outcome("complete", report={**REPORT, "findings": [finding]}, final_run=TestRun(0, "", {})))
    assert "<img" not in text and "[a]" not in text and "@someone" not in text
    assert "\n# &lt;" not in text


# --- the command line ---

@pytest.fixture
def run_cli(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "ROOT", repo)
    monkeypatch.setattr(cli, "PREFLIGHT", "backend/tests/test_ai_kept.py")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def run(*args, client=None):
        path = tmp_path / "report.md"
        return cli.main([*args, "--report", str(path)], client=client), path.read_text(encoding="utf-8")
    return run


def test_missing_secret_skips_without_failing(run_cli, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    code, text = run_cli()
    assert code == 0 and "Skipped" in text


def test_change_outside_the_backend_is_skipped(run_cli, repo):
    (repo / "README.md").write_text("hello")
    git(repo, "add", "README.md")
    git(repo, "commit", "-qm", "docs")
    code, text = run_cli(client=FakeClient())
    assert code == 0 and "does not touch the backend" in text


def test_broken_environment_stops_before_calling_the_ai(run_cli, monkeypatch, repo):
    (repo / "backend/tests/test_ai_kept.py").write_text("def test_ok():\n    assert False\n")
    client = FakeClient(message())
    code, text = run_cli(client=client)
    assert code == 1 and client.sent == [] and "Did not finish" in text


def serve(*replies):
    """A local stand-in for the API, so the real SDK builds and sends the request."""
    seen, pending = [], list(replies)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, body = pending.pop(0)
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


def api_message(*content, stop="tool_use"):
    return 200, {"id": "msg_1", "type": "message", "role": "assistant", "model": agent.MODEL, "content": list(content),
                 "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 10}}


def test_real_sdk_request_and_replayed_history(run_cli, monkeypatch):
    thinking = {"type": "thinking", "thinking": "", "signature": "synthetic-signature"}
    server, seen = serve(
        api_message(thinking, {"type": "tool_use", "id": "toolu_1", "name": "write_test", "input": {"filename": "test_ai_total.py", "content": FAILING}}),
        api_message({"type": "tool_use", "id": "toolu_2", "name": "submit_report", "input": REPORT}),
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        code, text = run_cli()
    finally:
        server.shutdown()
    assert code == 0 and "a generated test fails" in text
    _, headers, first = seen[0]
    assert first["model"] == agent.MODEL and first["fallbacks"] == "default"
    assert {k.lower(): v for k, v in headers.items()}["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert all(tool["strict"] for tool in first["tools"])
    assert thinking in seen[1][2]["messages"][1]["content"]


def test_rejected_key_is_explained(run_cli, monkeypatch):
    server, _ = serve((401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        code, text = run_cli()
    finally:
        server.shutdown()
    assert code == 1 and "key was rejected" in text
