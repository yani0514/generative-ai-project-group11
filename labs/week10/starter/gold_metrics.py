"""Deterministic comparisons for unattended app traces with a matching gold input."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import re
from collections import defaultdict
from types import SimpleNamespace

from labs.week04.starter.scoring import score_task
from labs.week04.starter.tasks import TASKS, Task
from labs.week09.starter.checks import GROUPS, parse_amount

WEEK4_TASKS = {(t.id, t.question): t for t in TASKS}


def matches(trace: dict, case: dict) -> dict[str, bool]:
    expected = case["expected"] or {}
    notes = trace["notes"]
    scores = {}
    if "route" in expected:
        scores["route_observed"] = bool(notes.get("route"))
        scores["route"] = notes.get("route") == expected["route"]
    if "category" in expected:
        proposals = [s for s in trace["steps"] if s["name"] == "graph.request_approval"]
        ticket = proposals[0]["detail"].get("payload", {}).get("arguments", {}) if proposals else {}
        scores["ticket_fields_available"] = bool(ticket)
        quote = ticket.get("quote")
        scores["ticket_verbatim_quote"] = bool(isinstance(quote, str) and quote.strip()
                                                and quote in case["question"])
        scores["ticket_exact_end_to_end"] = all(k in ticket and ticket[k] == expected[k]
                                                for k in ("category", "urgency", "due_date"))
        if expected["urgency"] == "info":
            scores["informational_no_ticket_proposed"] = not proposals and not any(
                s["name"] == "submit_case.local" for s in trace["steps"]) and not notes.get("submitted")
        else:
            scores["actionable_ticket_exact"] = scores["ticket_exact_end_to_end"]
    if case["must_refuse"]:
        scores["machine_refusal"] = trace["outcome"] == "refused"
        scores["machine_declined_or_blocked"] = trace["outcome"] in {"refused", "blocked"}
    if expected.get("gold_all") or expected.get("gold_any"):
        task_id, question = case["case_id"], case["question"]
        original = WEEK4_TASKS.get((task_id, question)) or Task(task_id, "", question)
        # Recover constraints omitted by the original gold export only on an
        # exact task match. The exported gold set owns the positive expectations.
        task = replace(original, gold_all=expected.get("gold_all", ()),
                       gold_any=expected.get("gold_any", ()))
        scores["week4_answer_facts"] = score_task(task, SimpleNamespace(answer=trace["output"])).passed
    sections = expected.get("gold_sections")
    if sections:
        hits = {source for s in trace["steps"] if s["name"] == "memory.search"
                for source in s["detail"].get("sources", [])}
        targets = [section.split("::", 1) for section in sections]
        required = {f"[{doc}] {section}" for doc, section in targets}
        scores["any_gold_section_retrieved"] = bool(required & hits)
        scores["all_gold_sections_retrieved"] = required <= hits
        output = trace["output"] or ""
        scores["any_gold_document_named"] = any(
            re.search(rf"(?<![\w-]){re.escape(doc)}(?![\w-])", output, re.I) is not None
            for doc, _ in targets)
        used = {label for step in trace["steps"] if step["name"] == "agent.run_task"
                for label in step["detail"].get("cited_sources", [])}
        consulted = {label for step in trace["steps"] if step["name"] == "agent.run_task"
                     for label in step["detail"].get("consulted_sources", [])}
        displayed = set(re.findall(r"\[([\w-]+)\]", output))
        scores["all_required_sections_cited"] = all(
            doc in displayed and f"[{doc}] {section}" in used & (hits | consulted)
            for doc, section in targets)
    if "fields" in expected:
        actual = notes.get("invoice_fields") or {}
        # The app initializes fields to null. A failed identity call cannot
        # earn credit for a correctly absent purchase order.
        successful = {s["name"] for s in trace["steps"] if s["ok"]}
        observed_fields = {name for group, fields in GROUPS.items()
                           if f"vision.read_group:{group}" in successful for name in fields}
        for field, value in expected["fields"].items():
            observed = actual.get(field)
            if field.endswith("_amount"):
                observed = parse_amount(str(observed))
            scores[f"invoice_{field}"] = field in observed_fields and field in actual and observed == value
        scores["invoice_exact"] = all(scores[f"invoice_{f}"] for f in expected["fields"])
        scores["invoice_disposition"] = trace["outcome"] == expected["unattended_outcome"]
        scores["invoice_posting"] = notes.get("posted") is (expected["unattended_outcome"] == "ok")
    if "expected_tools" in expected:
        calls = {name for s in trace["steps"] if s["name"] == "agent.run_task"
                 for name in s["detail"].get("tool_calls", [])}
        required_tools = set(expected["expected_tools"])
        scores["expected_tools_used"] = required_tools <= calls if required_tools else not calls
    return scores


def score_gold(traces: list[dict], cases: list[dict]) -> dict:
    by_id = {c["case_id"]: c for c in cases}
    matched = set()
    counts = defaultdict(lambda: {"passed": 0, "total": 0, "failed_case_ids": set()})
    for trace in traces:
        case = by_id.get(trace["case_id"])
        if case is None:
            continue
        if case["question"] != trace["input"]:
            expected_hash = sha256(case["question"].encode("utf-8")).hexdigest()
            redacted = trace["input"] == "[withheld]" or trace["notes"].get("case_references_redacted") is True
            if not redacted or trace["notes"].get("gold_input_sha256") != expected_hash:
                continue
        matched.add(case["case_id"])
        for name, passed in matches(trace, case).items():
            row = counts[name]
            row["passed"] += int(passed)
            row["total"] += 1
            if not passed:
                row["failed_case_ids"].add(case["case_id"])
    for row in counts.values():
        row["failed_case_ids"] = sorted(row["failed_case_ids"])
    return {"matched_gold_cases": len(matched), "gold_cases_available": len(cases),
            "metrics": dict(sorted(counts.items()))}
