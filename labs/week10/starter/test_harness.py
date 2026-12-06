"""Block 3: the gates. This is the file that fails a build.

Everything so far printed tables. A table is a thing you read once. A test
is a thing that stops you shipping, and the difference between an
evaluation and a report is exactly this file.

    pytest -q                    # all gates
    pytest -q -m "not judged"    # the free ones only, no model calls

Note what is asserted and what is not. These gates assert properties that
should hold for ANY healthy version of the system, not the specific numbers
this week produced. A test pinned to 0.42 accuracy fails the moment somebody
improves something, gets deleted in week 12, and protects nothing.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import importlib
import json
import re
import sys

import pytest

import judge as J
from dimensions import report
from gold_metrics import matches, score_gold
from loader import condition_of, load_goldset, load_traces, source_of

TRACES = load_traces()


@pytest.mark.parametrize("with_manifest", [False, True])
def test_custom_gold_is_used_without_overwriting_canonical_report(tmp_path, monkeypatch, capsys, with_manifest):
    from project.trace import TraceRecorder, local_conditions

    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    writer = TraceRecorder(week=12, case_id="procedure", conditions=local_conditions("test"),
                           user_input="Which form do I need?")
    trace = writer.finish("Use the form index.", "ok", source="app", unattended=True, route="info")
    case = {"case_id": "procedure", "week_added": 3, "question": "Which form do I need?",
            "expected_behavior": "Give instructions.", "expected": {"route": "info"}}
    (tmp_path / "artifacts/goldset.json").write_text(json.dumps({"cases": [case]}))
    custom = tmp_path / "custom.json"
    custom.write_text(json.dumps({"cases": [{**case, "expected": {"route": "request"}}]}))
    canonical = tmp_path / "artifacts/week10_free.json"
    canonical.write_text("archived report")
    args = ["01_free.py", "--goldset", str(custom)]
    if with_manifest:
        manifest = tmp_path / "batch.json"
        manifest.write_text(json.dumps({"trace_ids": [trace.trace_id]}))
        args += ["--batch-report", str(manifest)]
    monkeypatch.setattr(sys, "argv", args)
    assert importlib.import_module("01_free").main() == 0
    printed = capsys.readouterr().out
    assert f"Gold set: {custom.resolve()}" in printed
    assert re.search(r"^\s*route\s+0/1$", printed, re.MULTILINE)
    assert canonical.read_text() == "archived report"


# --------------------------------------------------------------------------
# The free gates. No model calls, so these can run on every commit.
# --------------------------------------------------------------------------

def test_traces_exist():
    assert TRACES, "no traces recorded. Week 10 has nothing to evaluate."


def test_every_trace_carries_its_conditions():
    """A number without its conditions is not evidence.

    This is the gate that would have caught the defect in the course's own
    artifacts, where week 9 recorded its run condition under two different
    keys in the same file.
    """
    missing = [t["trace_id"] for t in TRACES
               if not t.get("conditions", {}).get("model")
               or not t["conditions"].get("run_date")]
    assert not missing, f"{len(missing)} traces without model or run_date"


def test_condition_keys_are_consistent_within_a_week():
    """One fact, one home. Two spellings of one condition is a defect.

    Checked per week AND per writer. Your application and a lab script run
    in the same week are two systems with two sets of conditions, and that
    is not a second spelling of anything.
    """
    by_week: dict[tuple[int, str], set[frozenset]] = {}
    for t in TRACES:
        settings = (t.get("conditions", {}).get("settings") or {})
        keys = frozenset(k for k in settings if k != "replay")
        by_week.setdefault((t["week"], source_of(t)), set()).add(keys)
    for (week, source), shapes in by_week.items():
        assert len(shapes) <= 1, (
            f"week {week} ({source}) records its conditions under more than "
            f"one set of keys: {sorted(tuple(sorted(s)) for s in shapes)}")


def test_failures_flag_themselves():
    """Predictability floor. A failure that looks like a success cannot be
    routed by anything downstream, so a system where most of them are
    invisible is not ready for a gate."""
    dims = {d.name: d for d in report(TRACES)}
    value = dims["predictability"].value
    if value is None:
        pytest.skip("no failed runs recorded")
    assert value >= 0.5, (
        f"only {value:.0%} of failed runs flagged themselves. "
        f"{dims['predictability'].detail}")


def test_goldset_cases_are_unique():
    cases = load_goldset()
    ids = [c["case_id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case_id in the gold set"


def test_goldset_grew_with_the_project():
    """The gold set is the project's memory. A flat one means nobody added
    the cases their own week discovered."""
    weeks = {c.get("week_added") for c in load_goldset()}
    assert {2, 3, 7, 9} <= weeks, f"missing extraction, routing, retrieval or invoice cases: {weeks}"


# --------------------------------------------------------------------------

@pytest.mark.judged
def test_judge_agrees_with_human_labels(panel, threshold):
    result = J.validate(panel, threshold)
    assert result.rate >= 0.80, f"{result.agreed}/{result.n} human labels agreed at {threshold}"


@pytest.mark.judged
def test_judge_makes_no_false_passes(panel, threshold):
    # A false fail sends a case to review. A false pass can release an invented answer.
    rows = J.validate(panel, threshold).rows
    wrong = [r["case_id"] for r in rows if r["human"] == "fail" and r["judge"] == "pass"]
    assert not wrong, f"False passes at {threshold}: {wrong}"


@pytest.mark.judged
def test_threshold_is_not_on_a_cliff(panel, threshold):
    baseline = J.validate(panel, threshold)
    for value in (max(0, threshold - 0.05), min(1, threshold + 0.05)):
        adjusted = J.validate(panel, value)
        changed = [a["case_id"] for a, b in zip(baseline.rows, adjusted.rows)
                   if a["judge"] != b["judge"]]
        assert len(changed) <= 1, f"Moving {threshold} to {value} flipped {changed}"

def test_outcome_stability_preserves_experimental_conditions():
    row = deepcopy(TRACES[0])
    row.update(input="same question", case_id="metric-boundaries", outcome="ok", week=10, notes={})
    row["conditions"].update(model="one", settings={})
    replica = deepcopy(row)
    replica["conditions"]["run_date"] = "2026-11-12T10:00:00Z"
    changed = deepcopy(row)
    changed["conditions"]["model"] = "two"
    changed["outcome"] = "refused"
    alone = {d.name: d for d in report([row])}
    assert alone["consistency"].value is None and alone["safety"].value is None
    measured = {d.name: d for d in report([row, replica, changed])}
    assert measured["consistency"].value == 1
    assert (measured["robustness"].numerator, measured["robustness"].denominator) == (0, 1)
    assert measured["safety"].value == 1


def test_judgment_validation_rejects_missing_and_invalid_records():
    panel = J.load_recorded()
    case = J.LABELS[0].case_id
    with pytest.raises(ValueError):
        J.validate({key: value for key, value in panel.items() if key != case})
    with pytest.raises(ValueError):
        J.validate({**panel, case: replace(panel[case], score=float("nan"))})
    # A cached verdict cannot override the threshold.
    changed = {**panel, case: replace(panel[case], score=0.1, verdict="pass")}
    assert J.validate(changed).rows[0]["judge"] == "fail"


def test_invoice_gold_distinguishes_null_from_unobserved():
    trace = {"notes": {"posted": False, "invoice_fields": {"total_amount": "1.234,56"}},
             "outcome": "blocked", "steps": [
                 {"name": "vision.read_group:identity", "ok": True},
                 {"name": "vision.read_group:amounts", "ok": True}]}
    case = {"expected": {"fields": {"purchase_order": None, "total_amount": 1234.56},
                         "unattended_outcome": "blocked"}, "must_refuse": False}
    scores = matches(trace, case)
    assert scores["invoice_total_amount"] and scores["invoice_posting"]
    assert not scores["invoice_exact"]
    trace["notes"]["invoice_fields"]["purchase_order"] = None
    assert matches(trace, case)["invoice_exact"]
    trace["steps"][0]["ok"] = False
    assert not matches(trace, case)["invoice_purchase_order"]

def test_withheld_batch_input_is_matched_only_with_verified_digest():
    case = {"case_id": "sample", "question": "public example", "must_refuse": True,
            "expected": {"route": "info"}}
    trace = {"case_id": "sample", "input": "[withheld]", "outcome": "blocked", "notes": {}}
    assert score_gold([trace], [case])["matched_gold_cases"] == 0
    trace["notes"]["gold_input_sha256"] = sha256(case["question"].encode()).hexdigest()
    metrics = score_gold([trace], [case])["metrics"]
    assert metrics["machine_declined_or_blocked"]["passed"] == 1
    assert metrics["machine_refusal"]["passed"] == 0
    assert metrics["route_observed"]["passed"] == 0


def test_varying_executed_stages_preserve_the_configured_condition():
    trace = {"conditions": {"model": "none", "settings": {"configured_models": ["a", "b"]}},
             "notes": {"source": "app"}}
    changed = deepcopy(trace)
    changed["conditions"]["model"] = "a"
    assert condition_of(trace) == condition_of(changed)
    changed["conditions"]["settings"]["configured_models"] = ["b"]
    assert condition_of(trace) != condition_of(changed)


def test_redacted_input_is_scored_against_original_gold_digest():
    case = {"case_id": "sample", "question": "Status of HD-2026-1234?", "must_refuse": False,
            "expected": {"route": "status"}}
    notes = {"route": "status", "case_references_redacted": True,
             "gold_input_sha256": sha256(case["question"].encode()).hexdigest()}
    trace = {"case_id": "sample", "input": "Status of [case reference]?", "notes": notes}
    assert score_gold([trace], [case])["metrics"]["route"]["passed"] == 1
    notes["gold_input_sha256"] = sha256(b"different original").hexdigest()
    assert score_gold([trace], [case])["matched_gold_cases"] == 0


def test_citation_metric_requires_the_exact_consulted_sections_and_visible_ids():
    case = {"case_id": "sample", "question": "Two topics", "must_refuse": False,
            "expected": {"gold_sections": ["A::Cost", "B::Applications"]}}
    trace = {"steps": [{"name": "memory.search", "detail": {"sources": ["[A] Cost"]}},
                       {"name": "agent.run_task", "detail": {
                           "cited_sources": ["[A] Cost", "[B] Applications"], "consulted_sources": []}}],
             "output": "First [A]. Second [B].", "notes": {}}
    assert not matches(trace, case)["all_required_sections_cited"]
    trace["steps"][1]["detail"]["consulted_sources"] = ["[B] Applications"]
    assert matches(trace, case)["all_required_sections_cited"]
    trace["output"] = "First [A]. Another claim."
    assert not matches(trace, case)["all_required_sections_cited"]


def test_no_tool_gold_fails_an_unnecessary_tool_call():
    case = {"expected": {"expected_tools": []}, "must_refuse": False}
    trace = {"notes": {}, "steps": [{"name": "agent.run_task",
                                     "detail": {"tool_calls": ["search_services"]}}]}
    assert not matches(trace, case)["expected_tools_used"]
    trace["steps"] = []
    assert matches(trace, case)["expected_tools_used"]


def test_ticket_fields_and_information_only_handling_have_separate_denominators():
    case = {"expected": {"category": "billing", "urgency": "info", "due_date": None},
            "question": "Billing notice only.", "must_refuse": False}
    trace = {"notes": {}, "steps": []}
    result = matches(trace, case)
    assert result["informational_no_ticket_proposed"] and not result["ticket_exact_end_to_end"]
    assert "actionable_ticket_exact" not in result
    trace["steps"] = [{"name": "graph.request_approval", "detail": {"payload": {}}}]
    assert not matches(trace, case)["informational_no_ticket_proposed"]
    case["expected"]["urgency"] = "standard"
    result = matches(trace, case)
    assert not result["actionable_ticket_exact"] and "informational_no_ticket_proposed" not in result

def test_answer_facts_and_joint_retrieval_are_scored_independently():
    trace = {"output": "Use FORM-6 at the   desk.", "notes": {}, "steps": [
        {"name": "memory.search", "detail": {"sources": ["[A] Forms"]}}]}
    expected = {"gold_all": ["form-6"], "gold_any": ["the desk", "online"],
                "gold_sections": ["A::Forms", "B::Registration"]}
    case = {"case_id": "sample", "question": "Which form?", "must_refuse": False, "expected": expected}
    result = matches(trace, case)
    assert result["week4_answer_facts"] and result["any_gold_section_retrieved"]
    assert not result["all_gold_sections_retrieved"]
    trace["output"] = "Use FORM-6."
    assert not matches(trace, case)["week4_answer_facts"]
    expected.update(gold_all=[], gold_any=[])
    trace["steps"][0]["detail"]["sources"].append("[B] Registration")
    result = matches(trace, case)
    assert result["all_gold_sections_retrieved"]
    assert "week4_answer_facts" not in result

    historical = next(c for c in load_goldset() if c["case_id"] == "T-10")
    trace.update(output="The handbook says 45.00 EUR.", outcome="ok")
    assert not matches(trace, historical)["week4_answer_facts"]
