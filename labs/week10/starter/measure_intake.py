"""Measure the live application extractor on the original ten Week 2 intake messages.

Run from the repository root with its Python environment active:
    python -m labs.week10.starter.measure_intake
"""

from datetime import datetime, timezone

from app import extractor
from labs.week02.starter.documents import DOCS, GOLD
from project.models import SMALL, client_for
from project.trace import write_json


def score_record(client, case_id, language, text, expected):
    record, meta = extractor.extract(client, extractor.SYSTEM, text)
    observed = record.model_dump(mode="json") if record else {}
    matches = {key: key in observed and observed[key] == value for key, value in expected.items()}
    matches["quote"] = bool(observed.get("quote")) and observed["quote"] in text
    row = {"case_id": case_id, "language": language, "expected": expected,
           "observed": observed, "match": matches,
           "prompt_tokens": meta["prompt_tokens"], "output_tokens": meta["completion_tokens"]}
    print(case_id, matches, flush=True)
    return row


def main():
    client = client_for().with_options(max_retries=0, timeout=60)
    rows = []
    for doc in DOCS:
        expected = {key: getattr(GOLD[doc.id], key) for key in ("category", "urgency", "due_date")}
        rows.append(score_record(client, doc.id, doc.lang, doc.text, expected))

    # Additional regression for a local fault with a deadline but no stated immediate impact.
    room = ("Die Heizung im Sitzungsraum funktioniert nicht. "
            "Wir brauchen die Reparatur bis zum 18. Dezember 2026.")
    check = score_record(client, "single_room_scheduled_repair", "de", room,
                         {"category": "facilities", "urgency": "standard", "due_date": "2026-12-18"})
    check["input"] = room
    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "live local Ollama; app.extractor.extract on labs.week02.starter.documents.DOCS, compared with GOLD after extraction",
        "conditions": {"model": SMALL.name, "temperature": 0.0, "max_output_tokens": 300,
                       "prompt_version": extractor.PROMPT_VERSION,
                       "scope": "component only, no routing or ticket submission",
                       "evidence_rule": "nonempty observed quote is a literal substring of the original message"},
        "case_count": len(rows),
        "field_matches": {key: sum(row["match"][key] for row in rows) for key in rows[0]["match"]},
        "whole_record_matches": sum(all(row["match"].values()) for row in rows), "rows": rows,
        "additional_regression": check,
    }
    write_json("artifacts/week10/intake_component.json", report)
    print(report["field_matches"])


if __name__ == "__main__":
    main()
