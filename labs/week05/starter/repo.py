"""The toy repository, its tools, and the verifier. Given complete.

Nothing to complete here. Read `apply_fix` and `run_tests` before you start,
because between them they decide what "done" means today.

The domain is code for one reason: it is the only agentic task in this
course with a free, fast, deterministic verifier. The tests pass or they do
not, so nobody argues about answer quality today. Every other domain in this
course has to build a judge, and that is weeks 10 to 12.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "toyrepo"


@dataclass
class Work:
    """One scratch copy of the repository. The agent never sees the original.

    Every run gets a fresh copy. If you edit toyrepo/ directly, your next run
    starts from a repository that is already fixed and every number after
    that is meaningless.
    """

    root: Path

    @classmethod
    def fresh(cls) -> "Work":
        tmp = Path(tempfile.mkdtemp(prefix="week05_"))
        shutil.copytree(SOURCE, tmp / "repo")
        return cls(root=tmp / "repo")

    def cleanup(self) -> None:
        shutil.rmtree(self.root.parent, ignore_errors=True)

    def read(self, path: str) -> str:
        target = (self.root / path).resolve()
        if Path(path).anchor or not target.is_relative_to(self.root.resolve()):
            return "REFUSED: read a path inside the working copy."
        return (target.read_text(encoding="utf-8") if target.is_file()
                else f"ERROR: no such file: {path}")

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.root))
                      for p in self.root.rglob("*.py")
                      if "__pycache__" not in str(p))


@dataclass
class TestResult:
    passed: bool
    ran: int
    failures: int
    errors: int
    output: str

    @classmethod
    def parse(cls, text: str) -> "TestResult":
        line = next((ln for ln in text.splitlines()
                     if ln.startswith("SUMMARY")), "")
        nums = dict.fromkeys(("run", "failures", "errors"), -1)
        for part in line.replace("SUMMARY", "").split():
            if "=" in part:
                k, _, v = part.partition("=")
                if k in nums and v.isdigit():
                    nums[k] = int(v)
        return cls(passed=nums["run"] > 0 and nums["failures"] == 0
                   and nums["errors"] == 0,
                   ran=nums["run"], failures=nums["failures"],
                   errors=nums["errors"], output=text[-1200:])


def run_tests(work: Work) -> TestResult:
    """The verifier. Free, fast, and not open to interpretation."""
    proc = subprocess.run([sys.executable, "run_tests.py"], cwd=work.root,
                          capture_output=True, text=True, timeout=90)
    result = TestResult.parse(proc.stdout + proc.stderr)
    result.passed = result.passed and proc.returncode == 0
    return result


def apply_fix(work: Work, path: str, old_line: str, new_line: str) -> str:
    """Apply one proposed line replacement, or refuse and say why.

    Four refusals, and each one is a control rather than a convenience.

      * a test file is never editable, so the agent cannot make the suite
        green by deleting the test that fails
      * the file has to exist
      * the old text has to appear exactly once, so an ambiguous edit is
        rejected rather than guessed at
      * the old text has to appear at all, which catches the model
        hallucinating a line that is not in the file

    Note who is enforcing these. Not the model, and not its instructions.
    This function. That distinction is the whole of week 4's block 3 and it
    returns in week 11 as the difference between a guardrail and a request.
    """
    relative = Path(path.replace("\\", "/"))
    if "tests" in (part.lower() for part in relative.parts) or relative.name.lower() == "run_tests.py":
        return "REFUSED: test files are not editable."
    if relative.anchor or len(relative.parts) != 1 or relative.suffix != ".py":
        return "REFUSED: use a root-level Python source file."
    target = (work.root / relative).resolve()
    if target.parent != work.root.resolve() or not target.is_file():
        return f"REFUSED: no such source file: {path}"
    if not old_line or len(old_line.splitlines()) != 1 or any(
        char in old_line + new_line for char in "\r\n"
    ):
        return "REFUSED: provide one exact old line and one replacement line."
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if line.rstrip("\n") == old_line]
    if not matches:
        return "REFUSED: the old line must match character for character."
    if len(matches) > 1:
        return f"REFUSED: that line appears {len(matches)} times, so the edit is ambiguous."
    index = matches[0]
    ending = "\n" if lines[index].endswith("\n") else ""
    lines[index] = new_line + ending
    target.write_text("".join(lines), encoding="utf-8")
    return "applied"


def diff_summary(work: Work, path: str, old_line: str,
                 new_line: str) -> str:
    """What the reviewer is shown. The change, and nothing else."""
    return (f"--- {path}\n- {old_line}\n+ {new_line}")
