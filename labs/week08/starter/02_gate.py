"""Pause and resume an independent SQLite-backed case from separate processes.

Run `python starter/02_gate.py start`, then `resume approve|reject|edit`,
`wait` for bounded operator input, or `status` to inspect the saved decision.
Use a fresh PROJECT_ROOT per demonstration to retain the fixed case's history.
"""

from __future__ import annotations

import argparse
import json
import os
import time

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from app import approval
from faults import FaultPlan
from graph import build, initial
from project.trace import repo_root, write_json

CASE = "RB-2026-0042"
DB = repo_root() / "artifacts" / "week08_runs.sqlite"
RECORD = repo_root() / "artifacts" / "week08_approval.json"


def show(graph, cfg) -> None:
    snap = graph.get_state(cfg)
    print(f"next node: {snap.next}")
    print(f"side effects: {snap.values.get('side_effects')}")
    print(f"events: {snap.values.get('events')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "resume", "wait", "status"),
                        default="start", nargs="?")
    parser.add_argument("verdict", choices=("approve", "reject", "edit", "timeout"),
                        nargs="?")
    args = parser.parse_args()
    if args.verdict and args.mode != "resume":
        parser.error("Only resume takes a verdict")
    if args.mode == "resume" and not args.verdict:
        parser.error("Supply an explicit verdict")
    cfg = {"configurable": {"thread_id": CASE}}
    DB.parent.mkdir(parents=True, exist_ok=True)
    print(f"process={os.getpid()} thread={CASE} sqlite={DB}")
    with SqliteSaver.from_conn_string(str(DB)) as saver:
        graph = build(FaultPlan.parse(""), saver)
        before = graph.get_state(cfg)
        if args.mode == "start":
            if before.values or RECORD.exists():
                parser.exit(1, "This run already exists. Use a fresh PROJECT_ROOT.\n")
            out = graph.invoke(initial(CASE, "parking vignette"), cfg)
            print("PAUSED:", json.dumps(out["__interrupt__"][0].value, ensure_ascii=False))
            print(f"approval deadline (Unix seconds): {out['expires']}")
            show(graph, cfg)
            return 0
        if args.mode == "status":
            show(graph, cfg)
            if before.values.get("approval_record"):
                print("Persisted decision:", json.dumps(before.values["approval_record"]))
            return 0
        if not before.interrupts:
            parser.exit(1, "Nothing is paused.\n")
        payload = before.interrupts[0].value
        expires = before.values["expires"]
        print(f"Loaded checkpoint paused before {before.next}; draft: {before.values['draft']}")
        if args.mode == "wait":
            response = approval.read_operator(payload, expires)
        else:
            response = {"verdict": args.verdict, "by": "synthetic-lab-operator"}
            if args.verdict == "edit":
                response["arguments"] = {"fee": {"fee_eur": 55.0, "period": "year"}}
        out = graph.invoke(Command(resume=response), cfg)
        show(graph, cfg)
        record = {**payload, **out["approval_record"], "draft": out["draft"],
                  "events": out["events"], "side_effects": out["side_effects"],
                  "deadline_unix": expires, "observed_unix": time.time()}
        write_json(RECORD, record)
        print("Saved decision:", json.dumps(out["approval_record"]))
        print("Decision record:", RECORD)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
