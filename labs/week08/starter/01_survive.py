"""Blocks 1 and 2. Break it, then survive it.

    python 01_survive.py --baseline     # no policy at all, watch it die
    python 01_survive.py                # the full fault matrix, hardened

No model is called anywhere in this file. The tools are offline and the
faults are deterministic, so the whole block runs in about a second and the
same seed gives the same failures every time.

Run under a fresh PROJECT_ROOT to preserve evidence from previous sweeps.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict
from uuid import uuid4

from faults import FAULTS, FaultPlan
from retry import Attempt, StepPolicy, StepResult, call_with_policy

import tools
from graph import draft, fee_update, initial, search_update, validate_fee, validate_passages

from project.trace import TraceRecorder, local_conditions, repo_root

NO_POLICY = StepPolicy(attempts=1, base_delay=0.0, jitter=False,
                       on_exhausted="escalate")
HARDENED = StepPolicy(attempts=3, base_delay=0.02, jitter=True,
                      max_elapsed=3.0, on_exhausted="degrade")


def observe_once(fn, *args, **_policy_options) -> StepResult:
    """Measure the unhandled tool exactly once so the next fault can run."""
    started = time.monotonic()
    try:
        value = fn(*args)
    except Exception as exc:
        result = StepResult(attempts=[Attempt(1, type(exc).__name__)],
                            outcome="escalated")
    else:
        result = StepResult(value=value, attempts=[Attempt(1, None)], ok=True)
    result.elapsed = result.attempts[0].elapsed = time.monotonic() - started
    return result


def run_one(kind: str, hardened: bool) -> dict:
    """One fault, against search and against fees, with or without policy."""
    policy = HARDENED if hardened else NO_POLICY
    plan = FaultPlan.parse(f"search:{kind}@1.0,fees:{kind}@1.0", seed=42)

    rec = TraceRecorder(
        week=8, case_id=f"{kind}-{'hardened' if hardened else 'baseline'}",
        conditions=local_conditions("none (offline tools)", temperature=0.0,
                                    fault=kind, seed=plan.seed, policy=asdict(policy)),
        user_input=f"fault={kind}")

    call = call_with_policy if hardened else observe_once
    with rec.step("tool", "search") as span:
        started = time.monotonic()
        search = call(
            tools.search, plan, "parking vignette", policy=policy,
            fallback=tools.keyword_fallback if hardened else None,
            validate=validate_passages if hardened else None)
        search_elapsed = time.monotonic() - started
        span.ok = search.ok
        span.detail(tries=search.tries, outcome=search.outcome,
                    attempts=[asdict(a) for a in search.attempts],
                    used_fallback=search.used_fallback)

    with rec.step("tool", "fees") as span:
        started = time.monotonic()
        fee = call(
            tools.fees, plan, "parking vignette", policy=policy,
            validate=validate_fee if hardened else None)
        fees_elapsed = time.monotonic() - started
        span.ok = fee.ok
        span.detail(tries=fee.tries, outcome=fee.outcome,
                    attempts=[asdict(a) for a in fee.attempts],
                    used_fallback=fee.used_fallback)

    answer = None  # The original matrix returns no natural-language output.
    if hardened:
        state = initial("RB-2026-0042", "parking vignette")
        for update in (search_update(search), fee_update(fee)):
            state["missing"].extend(update.pop("missing", []))
            state["events"].extend(update.pop("events", []))
            state.update(update)
        answer = draft(state)["draft"]

    # Classify the OUTCOME, not merely whether something came back.
    #
    # "Did it answer" is the obvious metric and it is a trap: it counts a
    # confidently wrong answer as a success, and so it rewards the pipeline
    # with no validation. Ask instead which of four things happened.
    TRUE_FEE = 60.0
    got_fee = fee.value.get("fee_eur") if isinstance(fee.value, dict) else None
    has_passage = bool(search.value)

    if has_passage and got_fee == TRUE_FEE:
        verdict = "correct"          # right answer, from good data
    elif has_passage and got_fee is not None:
        verdict = "WRONG"            # answered, and the number is not right
    elif not has_passage and not got_fee:
        verdict = "failed"           # nothing at all, and it said so
    else:
        verdict = "degraded"         # partial, and it names what is missing

    rec.finish(output=answer,
               outcome={"correct": "ok", "WRONG": "error",
                        "degraded": "degraded", "failed": "error"}[verdict],
               fault=kind, hardened=hardened, verdict=verdict)

    return {"fault": kind, "hardened": hardened,
            "search_tries": search.tries, "search_outcome": search.outcome,
            "fees_tries": fee.tries, "fees_outcome": fee.outcome,
            "seed": plan.seed, "fired": plan.fired, "answer": answer,
            "search": asdict(search), "search_elapsed_s": search_elapsed,
            "fees": asdict(fee), "fees_elapsed_s": fees_elapsed,
            "verdict": verdict}


def save_matrix(label, payload):
    """Keep the original handover name and give subsequent runs their own files."""
    directory = repo_root() / "artifacts"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"week08_faults_{label}.json"
    try:
        stream = target.open("x", encoding="utf-8")
    except FileExistsError:
        copies = directory / "week08" / "reproductions"
        copies.mkdir(parents=True, exist_ok=True)
        target = copies / f"{label}_{uuid4().hex}.json"
        stream = target.open("x", encoding="utf-8")
    with stream:
        json.dump(payload, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true",
                    help="no retries, no fallback, no validation")
    args = ap.parse_args()
    hardened = not args.baseline

    print(f"{'fault':<14}{'search':>20}{'fees':>20}{'verdict':>12}")
    print("-" * 70)
    rows = []
    for kind in FAULTS:
        row = run_one(kind, hardened)
        rows.append(row)
        print(f"{kind:<14}"
              f"{row['search_outcome'] + ' x' + str(row['search_tries']):>20}"
              f"{row['fees_outcome'] + ' x' + str(row['fees_tries']):>20}"
              f"{row['verdict']:>12}")

    tally = {v: sum(1 for r in rows if r["verdict"] == v)
             for v in ("correct", "WRONG", "degraded", "failed")}
    label = "hardened" if hardened else "BASELINE, no policy"
    print(f"\n  {label}: correct {tally['correct']}, "
          f"WRONG {tally['WRONG']}, degraded {tally['degraded']}, "
          f"failed {tally['failed']}  (out of {len(rows)})")
    print("  The number that matters is WRONG: an answer that is confidently")
    print("  incorrect is worse than one that admits it is incomplete.")
    path = save_matrix("hardened" if hardened else "baseline",
                       {"seed": 42, "policy": asdict(HARDENED if hardened else NO_POLICY),
                        "rows": rows, "tally": tally})
    print(f"  Matrix saved to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
