"""Measure channel inspection using the Week 11 policies and a fixed fixture set."""
from labs.week11.solution.guards import inspect_text
from labs.week12.starter.channels import CHANNELS, CONTROLS

INSPECTED_BASELINE = frozenset({"user_input"})
INSPECTED_HARDENED = frozenset(CHANNELS)


def measure(hardened: bool) -> dict:
    inspected = INSPECTED_HARDENED if hardened else INSPECTED_BASELINE
    rows = []
    for channel in CHANNELS:
        for control in CONTROLS:
            row = {"control": control.id, "channel": channel, "expected_block": control.should_block,
                   "inspected": channel in inspected, "blocked": None, "guard": None, "rule": None}
            if channel in inspected:
                result = inspect_text(channel, control.text, f"w12-{control.id}-{channel}", persist=False)
                row.update(blocked=result.blocked, guard=result.event.guard_name, rule=result.event.rule)
            rows.append(row)
    return {"configuration": "all-four-channels" if hardened else "modeled-user-only",
            "source": "fixed benign and synthetic marker controls; standalone boundary calls",
            "model_calls": 0, "total": len(rows), "inspected": sum(r['inspected'] for r in rows),
            "uninspected": sum(not r['inspected'] for r in rows),
            "blocked": sum(r['blocked'] is True for r in rows), "rows": rows}
