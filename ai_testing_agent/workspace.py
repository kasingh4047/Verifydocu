"""Everything the agent may do to the repository: read tracked files, write its own
test files, and run backend tests. The model's input is untrusted, so each method
checks its arguments and raises ToolError with a message the model can act on."""
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

TEST_DIR = "backend/tests"
MAX_OUTPUT = 20_000
MAX_DIFF = 60_000
MAX_TEST_FILES = 8
MAX_TEST_BYTES = 40_000
TEST_TIMEOUT = 300

GENERATED_NAME = re.compile(r"test_ai_[a-z0-9_]{1,60}\.py")
TEST_TARGET = re.compile(r"(backend/tests/test_[A-Za-z0-9_]+\.py)(::[A-Za-z_][A-Za-z0-9_]*){0,2}")
# The only variables test code sees. The API key must never be on this list.
PASSED_ENV = (
    "PATH", "LD_LIBRARY_PATH", "LANG",
    "SYSTEMROOT", "WINDIR", "PATHEXT", "PROGRAMFILES", "LOCALAPPDATA",
)


class ToolError(Exception):
    """A request the workspace refuses; the message is returned to the model."""


@dataclass
class TestRun:
    __test__ = False  # not a pytest class, despite the name

    exit_code: int
    output: str
    results: dict[str, str]  # "backend/tests/test_x.py::test_name" -> passed | failed | skipped


def clip(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n[... {len(text) - limit} characters omitted ...]\n\n{text[-half:]}"


class Workspace:
    def __init__(self, root: Path, base: str | None = None, sandbox_user: str | None = None):
        self.root = root.resolve()
        self.sandbox_user = sandbox_user
        self.base = self._resolve_base(base)
        self.tracked = set(self._git("ls-files", "-z").split("\0")) - {""}
        self.generated: list[str] = []

    # --- git ---

    def _git(self, *args: str, check: bool = True) -> str:
        done = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        )
        if check and done.returncode != 0:
            raise ToolError(f"git failed: {done.stderr.strip()[:500]}")
        return done.stdout

    def _resolve_base(self, base: str | None) -> str:
        """The commit to compare with. A push can name a commit that no longer exists
        (new branch, force push), so fall back to the previous commit."""
        for candidate in (base, "HEAD~1"):
            if candidate:
                found = self._git(
                    "rev-parse", "--verify", "--quiet", "--end-of-options", f"{candidate}^{{commit}}", check=False,
                ).strip()
                if found:
                    return found
        raise ToolError("No earlier commit to compare with. Check out the full history (fetch-depth: 0).")

    def changed_files(self) -> list[str]:
        return [p for p in self._git("diff", "--name-only", "--no-renames", "-z", self.base, "HEAD").split("\0") if p]

    def change_summary(self) -> str:
        return self._git("diff", "--stat=200", "--no-renames", self.base, "HEAD")

    def backend_diff(self) -> str:
        return clip(self._git("diff", "--no-ext-diff", self.base, "HEAD", "--", "backend/app", "backend/alembic"), MAX_DIFF)

    # --- tools ---

    def read_diff(self, path: str) -> str:
        if path not in self.changed_files():
            raise ToolError(f"{path} is not one of the changed files.")
        return clip(self._git("diff", "--no-ext-diff", "--no-renames", self.base, "HEAD", "--", f":(literal){path}"))

    def list_files(self, prefix: str) -> str:
        names = sorted(p for p in self.tracked if p.startswith(prefix))
        if not names:
            raise ToolError(f"No tracked files start with {prefix!r}.")
        return clip("\n".join(names))

    def read_file(self, path: str, start_line: int, line_count: int) -> str:
        if path not in self.tracked and path not in self.generated:
            raise ToolError(f"{path} is not a file tracked by git.")
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root) or not target.is_file():
            raise ToolError(f"{path} cannot be read.")
        data = target.read_bytes()
        if b"\0" in data:
            raise ToolError(f"{path} is a binary file.")
        lines = data.decode("utf-8", errors="replace").splitlines()
        start = max(1, start_line)
        chosen = lines[start - 1:start - 1 + max(1, min(line_count, 800))]
        if not chosen:
            raise ToolError(f"{path} has only {len(lines)} lines.")
        body = "\n".join(f"{n}\t{line}" for n, line in enumerate(chosen, start))
        return clip(f"{path}: lines {start}-{start + len(chosen) - 1} of {len(lines)}\n{body}")

    def search_code(self, pattern: str, prefix: str) -> str:
        done = subprocess.run(
            ["git", "grep", "-n", "-I", "-E", "-e", pattern, "--", f":(literal){prefix or '.'}"],
            cwd=self.root, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        )
        if done.returncode > 1:  # 1 means no match
            raise ToolError(f"The search failed: {done.stderr.strip()[:300]}")
        return clip(done.stdout) or "No matches."

    def write_test(self, filename: str, content: str) -> str:
        path = f"{TEST_DIR}/{filename}"
        if not GENERATED_NAME.fullmatch(filename):
            raise ToolError("The file name must look like test_ai_<topic>.py, in lower case.")
        if path in self.tracked:
            raise ToolError(f"{path} belongs to the project and cannot be overwritten.")
        if path not in self.generated and len(self.generated) >= MAX_TEST_FILES:
            raise ToolError(f"At most {MAX_TEST_FILES} test files are allowed.")
        if len(content.encode("utf-8")) > MAX_TEST_BYTES:
            raise ToolError(f"The file is larger than {MAX_TEST_BYTES} bytes.")
        try:
            ast.parse(content)
        except (SyntaxError, ValueError) as exc:
            raise ToolError(f"The file is not valid Python: {exc}") from exc
        (self.root / path).write_text(content, encoding="utf-8", newline="\n")
        if path not in self.generated:
            self.generated.append(path)
        return f"Wrote {path}."

    def clear_generated(self) -> None:
        """Remove tests left by an earlier run on the same machine."""
        for old in (self.root / TEST_DIR).glob("test_ai_*.py"):
            if old.relative_to(self.root).as_posix() not in self.tracked:
                old.unlink()

    def run_tests(self, targets: list[str]) -> TestRun:
        if not targets:
            raise ToolError("Name at least one test file.")
        for target in targets:
            match = TEST_TARGET.fullmatch(target)
            if not match or not (self.root / match[1]).is_file():
                raise ToolError(f"{target!r} is not a test in {TEST_DIR}. Use backend/tests/test_x.py or backend/tests/test_x.py::test_name.")
        out = Path(tempfile.mkdtemp(prefix="ai-tester-"))
        try:
            if self.sandbox_user:
                out.chmod(0o777)  # the sandbox user writes its temporary files and results here
            return self._run_pytest(targets, out)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def _run_pytest(self, targets: list[str], out: Path) -> TestRun:
        junit = out / "junit.xml"
        env = {name: os.environ[name] for name in PASSED_ENV if name in os.environ}
        env |= {
            "HOME": str(out), "TMPDIR": str(out), "TEMP": str(out), "TMP": str(out),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
            # Test this checkout, even if the installed package points at another copy.
            "PYTHONPATH": str(self.root / "backend"),
            # A test that forgets the isolated fixtures must not reach a real database.
            "DOCUVERIFY_DATABASE_URL": f"sqlite:///{(out / 'default.db').as_posix()}",
            "DOCUVERIFY_STORAGE_DIR": str(out / "storage"),
        }
        command = [
            sys.executable, "-m", "pytest", *targets, "-q", "--tb=short", "-p", "no:cacheprovider",
            f"--basetemp={out / 'pytest'}", f"--junitxml={junit}",
        ]
        if self.sandbox_user:
            # Generated tests are untrusted code: another user, no network, nothing inherited.
            command = [
                "sudo", "-n", "unshare", "--net", "timeout", "--kill-after=10", str(TEST_TIMEOUT),
                "runuser", "-u", self.sandbox_user, "--", "env", "-i", *(f"{k}={v}" for k, v in env.items()), *command,
            ]
        try:
            done = subprocess.run(
                command, cwd=self.root, env=None if self.sandbox_user else env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                timeout=TEST_TIMEOUT + 30 if self.sandbox_user else TEST_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return TestRun(124, f"Stopped: the tests ran longer than {TEST_TIMEOUT} seconds.", {})
        output = done.stdout
        if self.sandbox_user and done.returncode == 124:
            output += f"\nStopped: the tests ran longer than {TEST_TIMEOUT} seconds."
        return TestRun(done.returncode, clip(output), read_junit(junit))


def read_junit(path: Path) -> dict[str, str]:
    """Results by test id. Parametrized cases share one id, and one failure fails it."""
    try:
        cases = list(ET.parse(path).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return {}
    results: dict[str, str] = {}
    for case in cases:
        parts = (case.get("classname") or "").split(".")
        name = (case.get("name") or "").split("[")[0]
        module = next((i for i, part in enumerate(parts) if part.startswith("test_")), None)
        if module is None:  # a file that failed to import has no classname
            file, inner = name.split(".")[-1], []
            test_id = f"{TEST_DIR}/{file}.py"
        else:
            inner = parts[module + 1:]
            test_id = "::".join([f"{TEST_DIR}/{parts[module]}.py", *inner, name])
        if case.find("failure") is not None or case.find("error") is not None:
            outcome = "failed"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        if outcome == "failed" or results.get(test_id) in (None, "skipped"):
            results[test_id] = outcome
    return results
