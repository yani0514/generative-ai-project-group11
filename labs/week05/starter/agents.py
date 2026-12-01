"""The three agents, on Pydantic AI. TODO 1 to 5.

This is the week the hand-rolled loop of weeks 1 to 4 gives way to a
framework. Read the week 4 `agent.py` next to this file: the loop, the
message list, the tool dispatch, and the schema envelope are all gone. What
is left is the part that was always the design.

Nothing underneath has changed. Pydantic AI is making the same calls to the
same endpoint in the same wire format. That is why you wrote the loop first.
"""

from __future__ import annotations

import re
import time
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext, NativeOutput
from pydantic_ai.usage import RunUsage

from repo import Work, apply_fix, diff_summary, run_tests

from project.models import LARGE, pydantic_ai_model

MODEL = pydantic_ai_model(LARGE)
MODEL_SETTINGS = {"temperature": 0.0, "max_tokens": 1024}


# --------------------------------------------------------------------------
# TODO 1. The plan schema, and a warning about its shape.
# --------------------------------------------------------------------------
#
# The obvious schema for a plan is a list of structured steps:
#
#     class Step(BaseModel):
#         tool: Literal[...]
#         argument: str
#         why: str
#
# It fails on this model, every time, with "Exceeded maximum output
# retries". A flat list of strings works. That is measured, not folklore.


class Plan(BaseModel):
    """TODO 1. Three fields: a goal, the steps, and the file you suspect.

    Read the comment above before you choose the type of `steps`. The
    obvious answer, a list of nested Step objects, does not work on this
    model. Keep it flat.
    """

    goal: str
    steps: list[str]
    suspect_file: str
    # TODO 1a: steps. Flat. What is the simplest type that still says
    #          "several ordered steps"?
    # TODO 1b: suspect_file. The file most likely to contain the bug.


planner = Agent(MODEL, output_type=NativeOutput(Plan), retries=3,
                system_prompt=(
    "You plan a small change to a Python repository. You have NO tools and "
    "you must not attempt to act: you are producing a plan that a person "
    "will read before anything runs.\n"
    "Keep it to between two and six steps and include running the test suite. "
    "Name one suspect source file. Inventory: booking.py stores booking data, "
    "discounts.py implements eligibility and rates, pricing.py computes fees, "
    "and report.py formats confirmations."))


# --------------------------------------------------------------------------
# TODO 2. Validating the plan, for free, before anything runs.
# --------------------------------------------------------------------------

KNOWN_FILES = {"booking.py", "discounts.py", "pricing.py", "report.py"}


def validate_plan(plan: Plan) -> tuple[bool, list[str]]:
    """TODO 2. Four free checks. No model, no cost, run before anything else.

    Return (ok, problems). Check that:

      * the step count is inside a range you choose and can defend
      * `suspect_file` names a file that actually exists in the repository
      * some step runs the tests, because a plan with no verification step
        has no way of knowing whether it worked
      * no step proposes editing a test, which `apply_fix` refuses anyway

    A plan is an artifact you inspect. Inspecting it takes fifteen seconds
    and catches most of the failures you would otherwise spend the session
    debugging.

    Decide what happens on a failed check, repair once or refuse, and write
    the decision in DECISIONS.md.
    """
    problems: list[str] = []

    # 1. The plan must have between 2 and 6 steps.
    if not 2 <= len(plan.steps) <= 6:
        problems.append("Plan must contain between 2 and 6 steps.")

    # 2. The suspected file must actually exist in the known repository files.
    if plan.suspect_file not in KNOWN_FILES:
        problems.append(
            f"Unknown suspect file: {plan.suspect_file}"
        )

    problems.extend(verification_step_problems(plan.steps))

    return len(problems) == 0, problems


def verification_step_problems(steps: list[str]) -> list[str]:
    problems: list[str] = []
    # A prohibition ("do not edit tests") is not a proposed action.
    actions = [
        clause.strip() for step in steps
        for clause in re.split(
            r"[;,\n]|\.(?:\s+|$)|\b(?:and|then|but)\b|"
            r"(?=\b(?:do not|don['’]t|never|avoid|without)\b)", step.lower()
        )
        if clause.strip() and not re.match(
            r"\s*(?:do not|don['’]t|never|avoid|without)\b", clause
        )
    ]
    if not any(re.search(
        r"\b(?:re-?run|run(?:ning)?|execut(?:e|ing))\b.*"
        r"\b(?:tests?|suite|pytest|unittest|run_tests)\b|"
        r"\bpython(?:3)?\s+(?:-m\s+(?:unittest|pytest)\b|(?:\./)?run_tests\.py\b)|"
        r"^[\x60\x22\x27]?(?:pytest\b|run_tests(?:\.py|\(\)))",
        action,
    ) for action in actions):
        problems.append("Plan must include a step that runs the tests.")
    if any(re.search(
        r"\b(edit|modify|change|update|rewrite|delete|remove|disable|skip|adjust|replace|add)\b"
        r"(?:\s+(?:(?:the|a|any|all|existing|failing|unit|expected)\s+)*|"
        r".*?\b(?:in|inside|from|under|to|of)\s+(?:the\s+)?)"
        r"[\x60\x27\x22]?(?:\./)?(?:tests?\b|test_|run_tests\.py|assertions?\b)",
        action,
    ) for action in actions):
        problems.append("Plan must not propose editing test files.")
    return problems


# --------------------------------------------------------------------------
# TODO 3. The fix, as a proposal rather than an edit.
# --------------------------------------------------------------------------
#
# The executor does not edit the file. It proposes exactly one line change
# and `repo.apply_fix` decides whether to apply it.
#
# That is a deliberate narrowing and it is the difference between a session
# that works and one that does not. Given free-form editing tools, this model
# thrashes: measured at 32 and 38 tool calls, three to four minutes, and zero
# successful fixes in three attempts. Given one structured proposal, it is
# correct three times in four.
#
# The engineering point generalizes past this lab. The narrower the action
# your agent can take, the more reliably it takes it, and the easier it is to
# check before it happens. "Give the agent a shell" is the widest possible
# action and it is why coding agents are hard.

class Fix(BaseModel):
    """TODO 3. One proposed line change.

    Four fields: the path, the exact line to replace, the corrected line,
    and why. The description you give `old_line` matters more than the type
    does, because `repo.apply_fix` refuses the edit unless that string
    appears in the file character for character.
    """

    path: str
    old_line: str = Field(
        description="The exact existing line to replace, copied character for character."
    )
    new_line: str
    why: str


fixer = Agent(MODEL, output_type=NativeOutput(Fix), retries=3,
              system_prompt=(
    "You propose exactly ONE line change that makes a failing test pass.\n"
    "Copy old_line from the very first character of one source line through its last, "
    "omitting only the line ending. In both old_line and new_line, put the original "
    "leading spaces or tabs inside the JSON string. Preserve all unchanged whitespace.\n"
    "Fix the underlying behavior and never propose a change to a test."))


# --------------------------------------------------------------------------
# TODO 4. The baseline, for comparison. Given complete: read it.
# --------------------------------------------------------------------------

class Work_(BaseModel):
    root_str: str
    model_config = {"frozen": True}


baseline = Agent(MODEL, system_prompt=(
    "You fix a bug in a small Python repository using the tools provided.\n"
    "run_tests to see the failure, read_file to look at the source, "
    "replace_line to change one line, run_tests again to confirm.\n"
    "Never edit anything under tests/. Stop as soon as the tests pass."))


@baseline.tool
def list_files(ctx: RunContext[Work]) -> list[str]:
    """List the Python files in the repository."""
    return ctx.deps.files()


@baseline.tool
def read_file(ctx: RunContext[Work], path: str) -> str:
    """Read one file, by a path relative to the repository root."""
    return ctx.deps.read(path)


@baseline.tool
def replace_line(ctx: RunContext[Work], path: str, old_line: str,
                 new_line: str) -> str:
    """Replace one exact line. The old line must appear exactly once."""
    return apply_fix(ctx.deps, path, old_line, new_line)


@baseline.tool
def run_the_tests(ctx: RunContext[Work]) -> str:
    """Run the test suite and return its output."""
    return run_tests(ctx.deps).output


# --------------------------------------------------------------------------
# TODO 5. The reviewer, which is the second agent.
# --------------------------------------------------------------------------

class Verdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


# TODO 5. Write the reviewer's instructions.
#
# It is given the diff and the failing test output, and nothing else. Decide
# what it should reject. At least one of the things it must catch is a change
# that makes the failing test pass while being wrong anyway, and the fixer
# really does propose one sometimes.
#
# Do NOT give it the fixer's reasoning. If it inherits the reasoning it
# inherits the mistake, and the second opinion stops being a second opinion.
reviewer = Agent(MODEL, output_type=NativeOutput(Verdict), retries=3,
                 system_prompt=(
        "You review a proposed code change.\n"
        "You are given only the diff and the failing test output.\n"
        "The published rule gives the off-peak discount to bookings starting at 20:00 or later.\n"
        "Approve only if the change directly addresses the failure and is logically correct.\n"
        "Reject changes that modify tests, weaken or bypass the intended behavior, "
        "make unrelated edits, "
        "or make the test pass for the wrong reason.\n"
        "Do not assume the proposed fix is correct just because it may satisfy the failing test.\n"
        "Return approve or reject with a short reason."))


# --------------------------------------------------------------------------
# What the reviewer is NOT given, and why it matters
# --------------------------------------------------------------------------
#
# It does not see the fixer's reasoning. It sees the artifact and the test
# output. If it inherited the reasoning it would inherit the mistake, and the
# second opinion would stop being a second opinion. That is the mechanism
# behind the critic pattern and it is the thing worth demonstrating today.


async def propose(work: Work, task: str, use_plan: bool,
                  usage: RunUsage | None = None) -> dict:
    """One attempt: optionally plan, validate, then propose a fix."""

    out: dict = {
        "plan": None,
        "plan_ok": None,
        "plan_problems": [],
        "fix": None,
        "applied": None,
        "tokens": 0,
    }

    t0 = time.perf_counter()

    if usage is None:
        usage = RunUsage()
    context = ""

    if use_plan:
        r = await planner.run(task, usage=usage, model_settings=MODEL_SETTINGS)

        out["plan"] = r.output
        out["tokens"] = usage.total_tokens

        # Checklist requirement: show the complete plan before execution.
        print("\nGenerated plan:")
        print(r.output.model_dump_json(indent=2))

        ok, problems = validate_plan(r.output)

        out["plan_ok"] = ok
        out["plan_problems"] = problems

        # Our chosen policy: invalid plans are refused.
        if not ok:
            out["seconds"] = time.perf_counter() - t0
            return out

        context = (
            "A plan has already been made. "
            f"Suspect file: {r.output.suspect_file}. "
            f"Goal: {r.output.goal}\n"
        )

        source_name = r.output.suspect_file

    else:
        source_name = "discounts.py"

    failing = run_tests(work).output
    source = work.read(source_name)

    prompt = (
        f"{context}"
        f"File {source_name}:\n{source}\n\n"
        f"Failing test output:\n{failing}\n\n"
        f"{task}"
    )

    r = await fixer.run(prompt, usage=usage, model_settings=MODEL_SETTINGS)

    print("\nStructured fix proposal:")
    print(r.output.model_dump_json(indent=2))
    out["fix"] = r.output
    out["tokens"] = usage.total_tokens
    out["seconds"] = time.perf_counter() - t0

    return out
