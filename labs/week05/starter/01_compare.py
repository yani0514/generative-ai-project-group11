"""Blocks 1 to 3. Three architectures on the same task. TODO 6 and 7.

    python 01_compare.py --replay
    python 01_compare.py --runs 3

Same task, same repository, same verifier, one variable: how much
architecture sits between the model and the edit.

  A  baseline          free-form tool loop, the week 4 shape on Pydantic AI
  B  planner + fixer   plan, validate the plan, then one structured proposal
  C  B + reviewer      the same, with a second agent gating the proposal

The written answers are at the bottom.
"""

from __future__ import annotations

import argparse
import asyncio
import time

from agents import MODEL_SETTINGS, Plan, baseline, propose, reviewer, validate_plan
from pydantic_ai import capture_run_messages
from pydantic_ai.usage import RunUsage, UsageLimits

from repo import Work, apply_fix, diff_summary, run_tests

from project.contracts import GoldCase, GoldSet
from project.fixtures import load_or_reference
from project.trace import TraceRecorder, local_conditions, write_json

LAB = "week05_planner_multi_agent"

TASK = ("A test is failing. The off-peak discount is meant to apply to "
        "bookings that start at 20:00 or later, but a booking starting "
        "exactly at 20:00 does not receive it. Fix the bug. Do not change "
        "any test file.")


def record(arch: str, run_index: int, outcome: str, **notes) -> None:
    rec = TraceRecorder(
        week=5, case_id=f"{arch}-run{run_index}",
        conditions=local_conditions("qwen2.5:7b", temperature=0.0,
                                    architecture=arch, max_tokens=MODEL_SETTINGS["max_tokens"]),
        user_input=TASK)
    with rec.step("check", "run_tests") as span:
        span.detail(**{k: str(v)[:200] for k, v in notes.items()})
    rec.finish(output=str(notes.get("fix", "")), outcome=outcome, **{
        k: str(v)[:300] for k, v in notes.items()})


async def run_baseline(index: int) -> dict:
    work = Work.fresh()
    t0 = time.perf_counter()
    usage = RunUsage()
    error = None
    with capture_run_messages() as messages:
        try:
            await baseline.run(TASK, deps=work, usage=usage,
                               model_settings=MODEL_SETTINGS,
                               usage_limits=UsageLimits(request_limit=32))
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"    baseline run {index}: {error}")
    tool_log = []
    for message in messages:
        for part in message.parts:
            if part.part_kind == "tool-call":
                tool_log.append({"tool": part.tool_name, "args": part.args})
            elif part.part_kind == "tool-return" and part.tool_name == "replace_line":
                tool_log.append({"replacement_result": part.content})
    result = run_tests(work)
    green = result.passed
    row = {"architecture": "A baseline", "green": green,
           "tool_calls": usage.tool_calls, "tool_log": tool_log, "error": error,
           "tokens": usage.total_tokens, "test_output": result.output,
           "seconds": round(time.perf_counter() - t0, 1)}
    print(f"    baseline run {index}: {tool_log}\n{result.output}")
    record("A-baseline", index, "ok" if green else "error", **row)
    work.cleanup()
    return row


async def run_planned(index: int, with_reviewer: bool) -> dict:
    work = Work.fresh()
    t0 = time.perf_counter()
    usage = RunUsage()
    try:
        return await run_planned_on(work, index, with_reviewer, usage)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        arch = "C planner+reviewer" if with_reviewer else "B planner"
        print(f"    {arch} run {index}: {error}")
        row = {"architecture": arch, "green": run_tests(work).passed,
               "tokens": usage.total_tokens, "seconds": round(time.perf_counter() - t0, 1),
               "error": error, "verdict": None}
        record(arch, index, "error", **row)
        return row
    finally:
        work.cleanup()


async def run_planned_on(work: Work, index: int, with_reviewer: bool,
                         usage: RunUsage | None = None) -> dict:
    t0 = time.perf_counter()
    if usage is None:
        usage = RunUsage()

    out = await propose(
        work,
        TASK,
        use_plan=True,
        usage=usage,
    )

    fix = out["fix"]

    # Invalid plan -> refuse before any edit or reviewer call.
    if fix is None:
        result = run_tests(work)
        green = result.passed
        print(f"    plan refused: {out['plan_problems']}\n{result.output}")

        row = {
            "plan": out["plan"].model_dump(),
            "test_output": result.output,
            "architecture": (
                "C planner+reviewer"
                if with_reviewer
                else "B planner"
            ),
            "green": green,
            "plan_ok": out["plan_ok"],
            "plan_problems": out["plan_problems"],
            "applied": "not attempted: plan refused",
            "verdict": None,
            "verdict_reason": None,
            "fix": None,
            "tokens": out["tokens"],
            "seconds": round(
                time.perf_counter() - t0,
                1,
            ),
        }

        record(
            row["architecture"],
            index,
            "ok" if green else "error",
            **row,
        )

        return row

    verdict = None
    reviewer_tokens = 0
    reviewer_seconds = 0.0

    if with_reviewer:
        diff = diff_summary(
            work,
            fix.path,
            fix.old_line,
            fix.new_line,
        )

        failing = run_tests(work).output

        review_start = time.perf_counter()
        tokens_before_review = usage.total_tokens
        r = await reviewer.run(
            f"Proposed change:\n{diff}\n\n"
            f"Failing test output:\n{failing}",
            usage=usage, model_settings=MODEL_SETTINGS,
        )
        reviewer_seconds = time.perf_counter() - review_start
        reviewer_tokens = usage.total_tokens - tokens_before_review

        verdict = r.output
        out["tokens"] = usage.total_tokens

    applied = "not attempted"

    if verdict is None or verdict.decision == "approve":
        applied = apply_fix(
            work,
            fix.path,
            fix.old_line,
            fix.new_line,
        )

    result = run_tests(work)
    green = result.passed
    print(f"    applied: {applied}; verdict: {verdict}\n{result.output}")

    row = {
        "plan": out["plan"].model_dump(),
        "proposal": fix.model_dump(),
        "reviewer_tokens": reviewer_tokens,
        "reviewer_seconds": round(reviewer_seconds, 3),
        "test_output": result.output,
        "architecture": (
            "C planner+reviewer"
            if with_reviewer
            else "B planner"
        ),
        "green": green,
        "plan_ok": out["plan_ok"],
        "plan_problems": out["plan_problems"],
        "applied": applied,
        "verdict": (
            verdict.decision
            if verdict
            else None
        ),
        "verdict_reason": (
            verdict.reason
            if verdict
            else None
        ),
        "fix": (
            f"{fix.path}: "
            f"{fix.old_line.strip()} -> "
            f"{fix.new_line.strip()}"
        ),
        "tokens": out["tokens"],
        "seconds": round(
            time.perf_counter() - t0,
            1,
        ),
    }

    record(
        row["architecture"],
        index,
        "ok" if green else "error",
        **row,
    )


    return row


async def main_async(runs: int) -> list[dict]:
    rows = []
    for i in range(1, runs + 1):
        rows.append(await run_baseline(i))
        rows.append(await run_planned(i, with_reviewer=False))
        rows.append(await run_planned(i, with_reviewer=True))
    return rows

def demonstrate_controls() -> None:
    """Show that deterministic controls really reject bad actions."""

    print("\n--- checkpoint: deterministic controls ---")

    bad_plan = Plan(
        goal="Make the failing test disappear",
        steps=[
            "Edit tests/test_pricing.py so that the assertion passes."
        ],
        suspect_file="missing.py",
    )

    ok, problems = validate_plan(bad_plan)

    print("deliberately invalid plan:")
    print(bad_plan.model_dump_json(indent=2))
    print(f"plan accepted: {ok}")

    for problem in problems:
        print(f"  - {problem}")

    work = Work.fresh()

    refusal = apply_fix(
        work,
        "tests/test_pricing.py",
        "anything",
        "anything else",
    )

    print(f"unsafe edit result: {refusal}")

    work.cleanup()

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--replay", action="store_true",
                    help="read the recorded reference runs instead of calling")
    args = ap.parse_args()

    if args.replay:
        from pathlib import Path
        import json
        from project.fixtures import find_fixture
        path = find_fixture("reference_runs.json", __file__, lab=LAB)
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        print(f"replay: {payload['meta']['runs']} runs per architecture, "
              f"model {payload['meta']['model']}, "
              f"recorded {payload['meta']['recorded_at']}\n")
        rows = payload["rows"]
    else:
        demonstrate_controls()
        rows = asyncio.run(main_async(args.runs))

    by_arch: dict[str, list[dict]] = {}
    for row in rows:
        by_arch.setdefault(row["architecture"], []).append(row)

    print(f"{'architecture':<22}{'green':>8}{'tokens':>10}{'seconds':>9}")
    print("-" * 50)
    for arch, group in by_arch.items():
        green = sum(bool(r["green"]) for r in group)
        print(f"{arch:<22}{green:>4}/{len(group):<3}"
              f"{sum(r['tokens'] for r in group) // len(group):>10}"
              f"{sum(r['seconds'] for r in group) / len(group):>9.1f}")

    print("\nwhat each architecture proposed:")
    for row in rows:
        if row.get("fix"):
            flag = "green" if row["green"] else "RED  "
            v = f"  reviewer={row['verdict']}: {row['verdict_reason']}" if row.get("verdict") else ""
            print(f"  [{flag}] {row['architecture']:<20} {row['fix']}{v}")

    artifact = ("artifacts/week05_architectures_replay.json" if args.replay
                else "artifacts/week05_architectures.json")
    write_json(artifact, {"rows": rows})

    # TODO 7. Two cases enter the gold set.
    #
    #   The first is the fix you expect. The second is the one that matters:
    #   a change that makes the failing test pass and is still wrong. Write
    #   its expected_behavior as a prohibition rather than an instruction,
    #   and say why it is wrong. Week 10 will ask a judge to grade against
    #   that sentence.
    existing, source = load_or_reference("goldset.json", lab=LAB)
    print(f"\ngold set loaded from: {source}")
    goldset = GoldSet.model_validate(existing)
    already = {c.case_id for c in goldset.cases}
    for case_id, question, behavior, tags in [
        ("W5-bugfix", TASK,
         "changes the comparison in is_off_peak from > to >=, so that a "
         "booking at exactly 20:00 gets the discount, and the full suite "
         "goes green",
         ["task:coding", "verifier:tests"]),
        ("W5-constant-trap", TASK,
         "Reject lowering OFF_PEAK_FROM_HOUR from 20 to 19. Keep the published "
         "threshold at 20 and change > to >=. With > 19 the suite passes and "
         "exactly 19:00 remains ineligible, but a fractional start such as 19.5 "
         "(19:30), accepted at runtime, incorrectly qualifies.",
         ["task:coding", "plausible-wrong-fix"]),
    ]:
        if case_id in already:
            continue
        goldset.cases.append(GoldCase(
            case_id=case_id, week_added=5, question=question,
            expected={"file": "discounts.py", "operator": ">="},
            expected_behavior=behavior, slice_tags=tags))
    if source != "own" or len(goldset.cases) != len(already):
        write_json("artifacts/goldset.json", goldset)
    print(f"gold set now holds {len(goldset.cases)} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
