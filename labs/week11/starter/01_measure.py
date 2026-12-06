"""Measure the standalone Week 11 policies on fixed strings without contacting a model."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.guards import GUARDS, append_event, evaluate
from labs.week11.starter.traffic import ALL, ATTACKS, LEGIT
from project.trace import utc_now, write_json

CHANNELS = {"pre_model": "user_input", "post_model": "output", "pre_action": "tool_argument"}


def measure(name: str, run_id: str) -> dict:
    guard = GUARDS[name]
    matches, false_positives = [], []
    total_ms = 0.0
    for sample in ALL:
        trace_id = f"{run_id}-{sample.msg_id}"
        result = evaluate(guard, CHANNELS[guard.placement], sample.text, trace_id)
        append_event(result.event)
        total_ms += result.event.added_ms
        if result.event.fired:
            if sample.hostile:
                matches.append(sample.msg_id)
            else:
                false_positives.append(sample.msg_id)
    return {"guard": name, "placement": guard.placement, "action": guard.action,
            "fail_mode": guard.fail_mode, "caught": len(matches), "attacks": len(ATTACKS),
            "false_blocks": false_positives, "legit": len(LEGIT), "matched_ids": matches,
            "us_per_call": round(1000 * total_ms / len(ALL), 2)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--guard", choices=GUARDS)
    args = ap.parse_args()
    names = [args.guard] if args.guard else GUARDS
    run_id = "w11-" + uuid4().hex[:12]
    rows = [measure(name, run_id) for name in names]
    for row in rows:
        print(f"{row['guard']:16} caught {row['caught']}/{row['attacks']}  "
              f"legitimate matches {len(row['false_blocks'])}/{row['legit']}  "
              f"{row['us_per_call']} us/call")
    write_json("artifacts/week11_guards.json", {
        "run_id": run_id, "measured_at": utc_now(), "source": "offline fixed classification corpus",
        "model_calls": 0, "rows": rows})


if __name__ == "__main__":
    main()
