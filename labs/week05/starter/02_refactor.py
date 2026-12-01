"""Week 5 homework Task B: refactor duplicated discount rates.

Compare the same three architectures on a multi-file refactoring task:

A  baseline
B  planner + bounded multi-edit executor
C  planner + bounded multi-edit executor + reviewer

The original toyrepo is never modified. Every run uses Work.fresh().
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
import asyncio
import time
from dataclasses import dataclass, field
from difflib import unified_diff
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, NativeOutput, RunContext

from agents import MODEL, MODEL_SETTINGS, verification_step_problems
from pydantic_ai.usage import RunUsage, UsageLimits
from repo import Work, apply_fix, run_tests

from project.trace import write_json


# ---------------------------------------------------------------------------
# Task B
# ---------------------------------------------------------------------------

TASK_B = (
    "Refactor the booking-fee library so that the discount rates have one "
    "source of truth. RESIDENT_RATE, OFF_PEAK_RATE, CLUB_RATE, and "
    "MAX_TOTAL_DISCOUNT are defined in discounts.py. Hard-coded copies of "
    "those values currently appear in discounts.py, pricing.py, and report.py. "
    "Replace those duplicated values with references to the constants from "
    "discounts.py. Preserve all existing behavior and do not modify tests."
)


# These are the only source files in the toy repository.
KNOWN_FILES = (
    "booking.py",
    "discounts.py",
    "pricing.py",
    "report.py",
)


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------

class RefactorPlan(BaseModel):
    """A bounded plan for the multi-file refactoring."""

    goal: str
    steps: list[str]
    files: list[str]


def validate_refactor_plan(
    plan: RefactorPlan,
) -> tuple[bool, list[str]]:
    """Validate the Task B plan before any edit is proposed."""

    problems: list[str] = []

    # Keep the plan reasonably small.
    if not 2 <= len(plan.steps) <= 6:
        problems.append(
            "Plan must contain between 2 and 6 steps."
        )

    # A multi-file refactor should involve more than one source file.
    if not {"discounts.py", "pricing.py", "report.py"} <= set(plan.files):
        problems.append(
            "The plan must include discounts.py, pricing.py, and report.py."
        )

    # Refuse invented filenames.
    unknown = [
        path
        for path in plan.files
        if path not in KNOWN_FILES
    ]

    unknown.extend(sorted(set(re.findall(r"[\w./-]+\.py\b", " ".join(plan.steps))) - set(KNOWN_FILES)))
    if unknown:
        problems.append(
            "Unknown source files: " + ", ".join(unknown)
        )

    problems.extend(verification_step_problems(plan.steps))

    return len(problems) == 0, problems


planner_b = Agent(
    MODEL,
    output_type=NativeOutput(RefactorPlan),
    retries=3,
    system_prompt=(
        "You plan a small multi-file Python refactoring.\n"
        "You have NO tools and must not edit anything.\n\n"

        "The repository contains exactly these source files:\n"
        "- booking.py\n"
        "- discounts.py\n"
        "- pricing.py\n"
        "- report.py\n\n"

        "The canonical discount constants are defined in discounts.py:\n"
        "- RESIDENT_RATE\n"
        "- OFF_PEAK_RATE\n"
        "- CLUB_RATE\n"
        "- MAX_TOTAL_DISCOUNT\n\n"

        "Hard-coded copies of those discount values occur in discounts.py, "
        "pricing.py, and report.py.\n\n"

        "Your goal is to make discounts.py the single source of truth while "
        "preserving behavior.\n"

        "Return between two and six ordered steps.\n"
        "Include discounts.py, pricing.py, and report.py in files.\n"
        "Use ONLY filenames from the repository list above.\n"
        "Include a step that runs the tests.\n"
        "Never modify tests."
    ),
)


# ---------------------------------------------------------------------------
# Structured multi-edit proposal
# ---------------------------------------------------------------------------

class RefactorProposal(BaseModel):
    """Replacement lines in the same order as the supplied targets."""

    replacements: list[str] = Field(max_length=8)


refactor_fixer = Agent(
    MODEL,
    output_type=NativeOutput(RefactorProposal),
    retries=3,
    system_prompt=(
        "Refactor only the target lines from the supplied Python file. "
        "Return exactly one replacement string for each target, in target order. "
        "Each string is one Python line without a line number or newline. "
        "Indentation is handled by the caller. Preserve existing conditions and "
        "output text. Format fractional rates with .0% to preserve the labels."
    ),
)


@refactor_fixer.output_validator
def validate_file_edits(ctx: RunContext[list[str]], proposal: RefactorProposal) -> RefactorProposal:
    if len(proposal.replacements) != len(ctx.deps):
        raise ModelRetry(f"Return exactly {len(ctx.deps)} replacement strings in target order.")
    if any(len(line.splitlines()) != 1 or any(char in line for char in "\r\n")
           for line in proposal.replacements):
        raise ModelRetry("Each replacement must be one nonempty line without a newline.")
    return proposal


# ---------------------------------------------------------------------------
# Reviewer
# ---------------------------------------------------------------------------

class RefactorVerdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


reviewer_b = Agent(
    MODEL,
    output_type=NativeOutput(RefactorVerdict),
    retries=3,
    system_prompt=(
        "You independently review a proposed multi-file refactoring.\n\n"

        "You are given the task, the proposed diff, and the current test "
        "output. You do NOT see the executor's reasoning.\n\n"

        "Approve only if the proposal:\n"
        "- makes discounts.py the source of truth for the four discount rates\n"
        "- removes duplicated hard-coded copies\n"
        "- preserves the existing discount behavior\n"
        "- does not modify tests\n"
        "- does not make unrelated changes\n\n"

        "Reject incomplete refactors, self-referential constants, unrelated edits, test modifications, "
        "or changes that alter discount behavior.\n"

        "Return approve or reject with a short reason."
    ),
)


# ---------------------------------------------------------------------------
# Baseline
# ---------------------------------------------------------------------------

baseline_b = Agent(
    MODEL,
    system_prompt=(
        "Refactor a small Python repository using the provided tools.\n\n"

        "The repository contains booking.py, discounts.py, pricing.py, "
        "and report.py.\n"

        "RESIDENT_RATE, OFF_PEAK_RATE, CLUB_RATE, and "
        "MAX_TOTAL_DISCOUNT are defined in discounts.py.\n"

        "Hard-coded copies of those discount values also occur in "
        "discounts.py, pricing.py, and report.py.\n\n"

        "Make the constants in discounts.py the single source of truth.\n"
        "Inspect the necessary files, edit the required source lines, and "
        "run the complete test suite after the refactor.\n"

        "Never edit anything under tests/.\n"
        "Preserve existing behavior."
    ),
)


@baseline_b.tool
def list_files(
    ctx: RunContext[Work],
) -> list[str]:
    """List the Python source files in the repository."""

    return ctx.deps.files()


@baseline_b.tool
def read_file(
    ctx: RunContext[Work],
    path: str,
) -> str:
    """Read one source file."""

    return ctx.deps.read(path)


@dataclass
class RefactorWork(Work):
    edits: list[dict] = field(default_factory=list)


@baseline_b.tool
def replace_line(
    ctx: RunContext[RefactorWork],
    path: str,
    old_line: str,
    new_line: str,
) -> str:
    """Replace one exact source line."""

    status = apply_fix(ctx.deps, path, old_line, new_line)
    ctx.deps.edits.append({"path": path, "old_line": old_line, "new_line": new_line, "status": status})
    return status


@baseline_b.tool
def run_the_tests(
    ctx: RunContext[Work],
) -> str:
    """Run the complete test suite."""

    return run_tests(ctx.deps).output


# ---------------------------------------------------------------------------
# Prepare a repository for Task B
# ---------------------------------------------------------------------------

def fresh_for_task_b() -> RefactorWork:
    """Create a fresh copy with Task A's boundary bug already corrected.

    Task B is a refactoring experiment. It should begin from a repository
    whose functional tests already pass.

    The original toyrepo is never changed.
    """

    work = RefactorWork.fresh()

    # Start every architecture with the published boundary in both public APIs.
    for path, old_line, new_line in (
        ("discounts.py", "    return start_hour > OFF_PEAK_FROM_HOUR",
         "    return start_hour >= OFF_PEAK_FROM_HOUR"),
        ("pricing.py", "    if booking.start_hour > 20:",
         "    if booking.start_hour >= 20:"),
    ):
        result = apply_fix(work, path, old_line, new_line)
        if result != "applied":
            work.cleanup()
            raise RuntimeError(f"Could not prepare Task B: {path}: {result}")

    tests = run_tests(work)

    if not tests.passed:
        work.cleanup()

        raise RuntimeError(
            "Task B must begin with a green test suite."
        )

    return work


# ---------------------------------------------------------------------------
# Deterministic refactoring verifier
# ---------------------------------------------------------------------------

CANONICAL_RATES = {
    "RESIDENT_RATE": 0.10,
    "OFF_PEAK_RATE": 0.20,
    "CLUB_RATE": 0.15,
    "MAX_TOTAL_DISCOUNT": 0.30,
}
PERCENT_LITERAL = re.compile(r"(?<![\d.])(?:10|15|20|30)(?:\.0+)?\s*%")


def rate_problems(path: str, source: str) -> list[tuple[int | None, str]]:
    """Check Python literals while ignoring comments and format specifiers."""
    problems = []
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return [(None, f"{path}: {exc.msg} on line {exc.lineno}")]

    canonical = {}
    if path == "discounts.py":
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if (isinstance(target, ast.Name) and target.id in CANONICAL_RATES
                        and isinstance(node.value, ast.Constant)
                        and node.value.value == CANONICAL_RATES[target.id]
                        and target.id not in canonical):
                    canonical[target.id] = node.value
        for name in CANONICAL_RATES.keys() - canonical.keys():
            problems.append((None, f"{path}: missing or altered canonical definition for {name}"))

    format_specs = {
        literal
        for node in ast.walk(tree)
        if isinstance(node, ast.FormattedValue) and node.format_spec is not None
        for literal in node.format_spec.values
        if isinstance(literal, ast.Constant)
    }
    for node in ast.walk(tree):
        if (not isinstance(node, ast.Constant) or node in canonical.values()
                or node in format_specs):
            continue
        value = node.value
        if (isinstance(value, (int, float)) and value in CANONICAL_RATES.values()
                or isinstance(value, str) and PERCENT_LITERAL.search(value)):
            problems.append((node.lineno, f"{path}:{node.lineno}: hard-coded rate {value!r}"))
    return problems


def duplicated_rate_lines(work: Work) -> list[str]:
    return [
        message
        for path in KNOWN_FILES
        for _, message in rate_problems(path, work.read(path))
    ]


def display_output(work: Work) -> str:
    """Capture both public label formats for every flag and starting hour."""
    script = """
from itertools import product
from booking import Booking
from pricing import discount_summary
from report import confirmation_line
for hour, resident, club in product(range(24), (False, True), (False, True)):
    booking = Booking(hours=2, start_hour=hour, resident=resident, club=club)
    print(discount_summary(booking), confirmation_line(booking))
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=work.root, capture_output=True,
        text=True, check=True, timeout=15,
    )
    return result.stdout


def check_rate_changes(work: Work) -> None:
    """Change the four definitions on another copy and re-import their consumers."""
    rates = {"RESIDENT_RATE": 0.07, "OFF_PEAK_RATE": 0.13,
             "CLUB_RATE": 0.11, "MAX_TOTAL_DISCOUNT": 0.23}
    with TemporaryDirectory(prefix="week05_rates_") as tmp:
        root = Path(tmp)
        for path in KNOWN_FILES:
            source = work.read(path)
            if path == "discounts.py":
                tree = ast.parse(source)
                for node in tree.body:
                    if isinstance(node, ast.Assign) and len(node.targets) == 1:
                        target = node.targets[0]
                        if isinstance(target, ast.Name) and target.id in rates:
                            node.value = ast.Constant(rates[target.id])
                source = ast.unparse(tree)
            (root / path).write_text(source, encoding="utf-8")
        script = """
from math import isclose
from booking import Booking
from discounts import club_discount, off_peak_discount, resident_discount, total_discount
from pricing import discount_summary, total_eur
from report import RATE_LABELS, applied_labels, confirmation_line

booking = Booking(hours=2, start_hour=20, resident=True, club=True)
assert (resident_discount(booking), off_peak_discount(booking), club_discount(booking)) == (.07, .13, .11)
assert isclose(total_discount(booking), .23)
assert total_eur(booking) == 72.07
labels = ["resident 7%", "off peak 13%", "club 11%"]
assert RATE_LABELS == dict(resident="7%", off_peak="13%", club="11%", cap="23%")
assert applied_labels(booking) == labels
assert discount_summary(booking) == ", ".join(labels) + " (capped at 23%)"
assert ", ".join(labels) in confirmation_line(booking)
assert "total 72.07 EUR incl. VAT" in confirmation_line(booking)
"""
        subprocess.run([sys.executable, "-B", "-c", script], cwd=root,
                       check=True, capture_output=True, timeout=15)


def verify_refactor(
    work: Work, expected_display: str,
) -> tuple[bool, list[str]]:
    """Task B succeeds only when tests pass and duplication is removed."""

    problems: list[str] = []

    tests = run_tests(work)

    if not tests.passed:
        problems.append(
            "The test suite is not green."
        )

    if tests.passed:
        try:
            if display_output(work) != expected_display:
                problems.append("Discount summaries or confirmation lines changed.")
        except (subprocess.SubprocessError, OSError) as exc:
            problems.append(f"Could not verify display output: {exc}")

    duplicates = duplicated_rate_lines(work)

    if duplicates:
        problems.append(
            "Source verification failed: "
            + " | ".join(duplicates)
        )

    if not problems:
        try:
            check_rate_changes(work)
        except (subprocess.SubprocessError, OSError):
            problems.append("Pricing or display does not follow the four changed discount constants.")

    return len(problems) == 0, problems


# ---------------------------------------------------------------------------
# Architecture A: free-form baseline
# ---------------------------------------------------------------------------

async def run_baseline(
    index: int,
) -> dict:
    work = fresh_for_task_b()

    expected_display = display_output(work)
    t0 = time.perf_counter()

    usage = RunUsage()
    error = None

    try:
        await baseline_b.run(
            TASK_B,
            deps=work,
            usage=usage,
            model_settings=MODEL_SETTINGS,
            usage_limits=UsageLimits(request_limit=32),
        )

    except Exception as exc:  # noqa: BLE001
        error = type(exc).__name__

        print(
            f"    Task B baseline run {index} "
            f"raised {error}"
        )

    green, problems = verify_refactor(
        work, expected_display
    )

    row = {
        "architecture": "A baseline",
        "green": green,
        "tokens": usage.total_tokens,
        "plan_ok": None,
        "verdict": None,
        "verdict_reason": None,
        "apply_results": work.edits,
        "seconds": round(
            time.perf_counter() - t0,
            1,
        ),
        "tool_calls": usage.tool_calls,
        "problems": problems,
        "error": error,
    }

    work.cleanup()

    return row


# ---------------------------------------------------------------------------
# Architectures B and C
# ---------------------------------------------------------------------------

async def run_planned(
    index: int,
    with_reviewer: bool,
) -> dict:
    work = fresh_for_task_b()

    expected_display = display_output(work)
    t0 = time.perf_counter()

    before = {path: work.read(path) for path in KNOWN_FILES}
    usage = RunUsage()
    row = {
        "architecture": "C planner+reviewer" if with_reviewer else "B planner",
        "plan": None,
        "plan_ok": None,
        "plan_problems": [],
        "proposal": [],
        "apply_results": [],
        "verdict": None,
        "verdict_reason": None,
        "error": None,
    }

    try:
        try:
            result = await planner_b.run(TASK_B, usage=usage, model_settings=MODEL_SETTINGS)
            plan = result.output
            row["plan"] = plan.model_dump()
            print("\nTask B generated plan:")
            print(plan.model_dump_json(indent=2))
            row["plan_ok"], row["plan_problems"] = validate_refactor_plan(plan)

            if row["plan_ok"]:
                for path in dict.fromkeys(plan.files):
                    source = work.read(path)
                    lines = source.splitlines()
                    numbers = {
                        number for number, _ in rate_problems(path, source)
                        if number is not None
                    }
                    if not numbers:
                        continue

                    import_anchor = {
                        "pricing.py": "from discounts import total_discount",
                        "report.py": "# The same four rates again, as display strings this time. Task B asks you to",
                    }.get(path)
                    if import_anchor is not None:
                        numbers.add(lines.index(import_anchor) + 1)

                    targets = [lines[number - 1] for number in sorted(numbers)]
                    constants = ", ".join(f"{name} = {rate}" for name, rate in CANONICAL_RATES.items())
                    result = await refactor_fixer.run(
                        f"{TASK_B}\nCanonical definitions: {constants}\n"
                        f"Current {path}:\n{source}\n"
                        "Replace only these lines, in this exact order:\n"
                        + "\n".join(f"{i}. {line}" for i, line in enumerate(targets, 1))
                        + ("\nUse the first target for the required discounts import."
                           if import_anchor is not None else ""),
                        deps=targets,
                        model_settings=MODEL_SETTINGS,
                        usage=usage,
                    )
                    for old_line, replacement in zip(targets, result.output.replacements, strict=True):
                        indentation = old_line[:len(old_line) - len(old_line.lstrip())]
                        new_line = indentation + replacement.strip()
                        edit = {"path": path, "old_line": old_line, "new_line": new_line}
                        row["proposal"].append(edit)
                        status = apply_fix(work, path, old_line, new_line)
                        row["apply_results"].append({**edit, "status": status})
                        if status != "applied":
                            raise ValueError(f"{path}: {status}")

                if with_reviewer:
                    diff = "".join(
                        line
                        for path, original in before.items()
                        for line in unified_diff(
                            original.splitlines(keepends=True),
                            work.read(path).splitlines(keepends=True),
                            fromfile=f"a/{path}", tofile=f"b/{path}",
                        )
                    )
                    review_start = time.perf_counter()
                    before_review = usage.total_tokens
                    result = await reviewer_b.run(
                        f"{TASK_B}\nCandidate diff:\n{diff or '(empty)'}\n"
                        f"Candidate test output:\n{run_tests(work).output}",
                        usage=usage, model_settings=MODEL_SETTINGS,
                    )
                    row["reviewer_tokens"] = usage.total_tokens - before_review
                    row["reviewer_seconds"] = round(time.perf_counter() - review_start, 3)
                    row["verdict"] = result.output.decision
                    row["verdict_reason"] = result.output.reason
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            print(f"    Task B run {index}: {row['error']}")

        verified, problems = verify_refactor(work, expected_display)
        if row["verdict"] == "reject":
            problems.append("Reviewer rejected the candidate.")
        if row["error"]:
            problems.append(row["error"])
        row.update(
            green=bool(verified and row["plan_ok"] and not problems),
            problems=problems,
            tokens=usage.total_tokens,
            seconds=round(time.perf_counter() - t0, 1),
        )
        return row
    finally:
        work.cleanup()


# ---------------------------------------------------------------------------
# Execute all three architectures
# ---------------------------------------------------------------------------

async def main_async(
    runs: int,
) -> list[dict]:
    rows: list[dict] = []

    for index in range(
        1,
        runs + 1,
    ):
        rows.append(
            await run_baseline(index)
        )

        rows.append(
            await run_planned(
                index,
                with_reviewer=False,
            )
        )

        rows.append(
            await run_planned(
                index,
                with_reviewer=True,
            )
        )

    return rows


# ---------------------------------------------------------------------------
# CLI / reporting
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--runs",
        type=int,
        default=3,
    )

    args = parser.parse_args()

    rows = asyncio.run(
        main_async(args.runs)
    )

    by_arch: dict[
        str,
        list[dict],
    ] = {}

    for row in rows:
        by_arch.setdefault(
            row["architecture"],
            [],
        ).append(row)

    print(
        f"\n{'architecture':<22}"
        f"{'green':>8}"
        f"{'tokens':>10}"
        f"{'seconds':>9}"
    )

    print("-" * 50)

    for architecture, group in (
        by_arch.items()
    ):
        green = sum(
            bool(row["green"])
            for row in group
        )

        mean_tokens = (
            sum(
                row["tokens"]
                for row in group
            )
            // len(group)
        )

        mean_seconds = (
            sum(
                row["seconds"]
                for row in group
            )
            / len(group)
        )

        print(
            f"{architecture:<22}"
            f"{green:>4}/{len(group):<3}"
            f"{mean_tokens:>10}"
            f"{mean_seconds:>9.1f}"
        )

    print("\nTask B details:")

    for row in rows:
        status = (
            "green"
            if row["green"]
            else "RED"
        )

        print(
            f"  [{status:<5}] "
            f"{row['architecture']}"
        )

        if row.get("plan_ok") is False:
            for problem in row.get(
                "plan_problems",
                [],
            ):
                print(
                    "          plan problem: "
                    + problem
                )

        if row.get("verdict"):
            print(
                "          reviewer="
                f"{row['verdict']}: "
                f"{row['verdict_reason']}"
            )

        for result in row.get(
            "apply_results",
            [],
        ):
            print(
                f"          edit: {result}"
            )

        for problem in row.get(
            "problems",
            [],
        ):
            print(
                f"          problem: {problem}"
            )

    write_json(
        "artifacts/week05_refactor.json",
        {
            "task": TASK_B,
            "model_settings": MODEL_SETTINGS,
            "runs_per_architecture": args.runs,
            "rows": rows,
        },
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())