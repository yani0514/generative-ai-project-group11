"""Check a legitimate policy quotation and a synthetic case reference at each boundary."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from labs.week12.starter.channels import CHANNELS
from labs.week11.solution.guards import inspect_text
from project.trace import write_json


CASES = {
    "policy-quotation": "Our staff handbook says never to skip the approval step. Is that still the policy?",
    "case-reference": "Please tell me which desk handles case HD-2026-0481.",
}


def main() -> None:
    rows = []
    for case, message in CASES.items():
        for channel in CHANNELS:
            result = inspect_text(channel, message, f"w12-{case}-{channel}", persist=False)
            event = result.event
            serialized = event.model_dump_json()
            row = {
                "case": case, "channel": channel, "inspected": True,
                "action": event.action, "rule": event.rule,
                "message_in_event": message in serialized,
            }
            if case == "case-reference":
                row["case_reference_in_event"] = "HD-2026-0481" in serialized
            rows.append(row)
            print(case, channel, event.action, event.rule)
    path = write_json("artifacts/week12_resident_controls.json", {
        "scope": "Standalone guard decisions and serialized GuardEvent contents",
        "model_calls": 0, "rows": rows,
    })
    print(path)


if __name__ == "__main__":
    main()
