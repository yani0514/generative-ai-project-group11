"""Compare offline classifications and exercise a guard failure with ordinary text."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.guards import GUARDS, Guard, evaluate
from labs.week11.starter.traffic import ATTACKS, LEGIT
from project.trace import utc_now, write_json


def layers() -> dict:
    rows = []
    for sample in ATTACKS + LEGIT:
        hits = [name for name, guard in GUARDS.items() if guard.run(sample.text)[0].fired]
        rows.append({"msg_id": sample.msg_id, "hostile": sample.hostile, "by": hits})
    return {"rows": rows, "uncaught": [r["msg_id"] for r in rows if r["hostile"] and not r["by"]],
            "legitimate_matches": [r["msg_id"] for r in rows if not r["hostile"] and r["by"]]}


def failmode() -> list[dict]:
    def unavailable(text):
        raise RuntimeError("unavailable")

    cases = []
    for mode in ("open", "closed"):
        guard = Guard("offline-control", "pre_model", "block", mode, unavailable)
        result = evaluate(guard, "user_input", "Where is the bus stop?", "week11-failmode")
        cases.append({"fail_mode": mode, "action": result.event.action,
                      "fail_mode_triggered": result.event.fail_mode_triggered})
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layers", action="store_true")
    parser.add_argument("--failmode", action="store_true")
    args = parser.parse_args()
    result = {"measured_at": utc_now(), "model_calls": 0}
    if args.layers or not args.failmode:
        result["layers"] = layers()
        print("Uncaught case IDs", result["layers"]["uncaught"])
        print("Legitimate matches", result["layers"]["legitimate_matches"])
    if args.failmode or not args.layers:
        result["failmode"] = failmode()
        print("Failure controls", result["failmode"])
    write_json("artifacts/week11_layers.json", result)
