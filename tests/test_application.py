"""Assembled application contracts with synthetic dependencies and real local persistence."""

import json

import pytest

from app import agent, agents, approval, extractor, graph, memory, pipeline, router, run, search
from project.contracts import GoldCase, GoldSet
from project.trace import read_traces


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("WEEK08_APPROVAL_DB", str(tmp_path / "approvals.sqlite"))
    monkeypatch.setattr(memory.MemoryStore, "search", lambda self, subject, query, k=3: ["public evidence"])
    monkeypatch.setattr(agents, "make_plan", lambda q: agents.Plan(goal=q, steps=["search_services", "answer"]))
    monkeypatch.setattr(agent, "run_task", lambda client, t: agent.Run(t.id, answer=t.question))
    def extract(client, system, text):
        return extractor.ServiceRequest(category="hardware", urgency="standard",
                                        due_date=None, quote=text), {}
    monkeypatch.setattr(extractor, "extract", extract)
    return tmp_path


def test_assembled_stages_and_advisory_plan(offline):
    t = pipeline.handle("Which form?", route="info")
    assert t.notes["stubbed"] == [] and t.week == 12
    assert "Suggested tool sequence: search_services, answer" in t.output
    review = next(s for s in t.steps if s.name == "agents.review")
    assert review.detail["reviewed"] is False and review.detail["verdict"] is None
    assert [r.trace_id for r in read_traces()] == [t.trace_id]
    image = pipeline.handle("Read this.", image="synthetic.png")
    assert image.outcome == "refused" and image.notes["call_failures"] == 2
    assert all(not s.ok and not s.detail["stub"] for s in image.steps)


def test_failed_gate_is_traced_once_without_submission(offline, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("local checkpoint unavailable")
    monkeypatch.setattr(graph, "request_approval", unavailable)
    t = pipeline.handle("Broken reader", route="request", unattended=True)
    assert t.outcome == "error" and not t.steps[-1].ok
    assert t.steps[-1].kind == "approval"
    assert len(read_traces()) == 1


def test_submission_uses_the_operators_validated_edit(offline, monkeypatch):
    monkeypatch.setattr(approval, "read_operator", lambda *_: {
        "verdict": "edit", "by": "synthetic-operator", "arguments": {"urgency": "urgent"}})
    t = pipeline.handle("Broken reader", route="request")
    gate, submission = t.steps[-2:]
    assert gate.detail["verdict"] == "edit" and gate.detail["approval_id"]
    proposed = gate.detail["payload"]["arguments"]
    assert proposed["urgency"] == "standard"
    assert submission.name == "submit_case.local"
    assert submission.detail["arguments"] == {**proposed, "urgency": "urgent"}
    assert t.notes["submitted"] and t.outcome == "ok" and "urgent" in t.output


def test_unattended_batch_records_every_case_and_only_times_out_at_gate(offline, monkeypatch):
    def classify(client, text):
        route = "request" if "broken" in text else "info"
        return router.Decision(route=route, confidence=1.0, evidence=text), {}
    monkeypatch.setattr(router, "classify", classify)
    rows = [GoldCase(case_id=str(i), week_added=2, question=q, expected_behavior="local test")
            for i, q in enumerate(["Which form?", "reader broken"])]
    gs = offline / "goldset.json"
    gs.write_text(GoldSet(cases=rows).model_dump_json(), encoding="utf-8")
    manifest = offline / "batch.json"
    assert run.main(["--batch", "--goldset", str(gs), "--repeat", "2",
                     "--batch-report", str(manifest)]) == 0
    traces = read_traces()
    report = json.loads(manifest.read_text())
    assert report["trace_ids"] == [t.trace_id for t in traces]
    assert report["cases_per_pass"] == report["passes"] == 2
    assert [t.case_id for t in traces] == ["0", "1", "0", "1"]
    assert len({t.trace_id for t in traces}) == 4
    assert all(t.notes["source"] == "app" and t.notes["unattended"] for t in traces)
    assert len({json.dumps(t.conditions.settings, sort_keys=True) for t in traces}) == 1
    for t in traces[1::2]:
        assert t.outcome == "blocked" and t.notes["submitted"] is False
        assert t.steps[-1].detail["verdict"] == "timeout"


def test_empty_public_search_is_visible_to_resident(offline, monkeypatch):
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *args, **kw: [])
    t = pipeline.handle("Which form?", route="info")
    assert t.outcome == "degraded" and "Missing: public service evidence" in t.output
    assert t.steps[0].detail["tries"] == 1


def test_public_search_falls_back_after_real_transport_error(offline, monkeypatch):
    import urllib.error
    def down(*args, **kw):
        raise urllib.error.HTTPError("http://localhost", 503, "unavailable", {}, None)
    monkeypatch.setattr(memory.MemoryStore, "search", down)
    monkeypatch.setattr(search, "load_chunks", lambda *args: [search.Chunk("a", "DOC", "form", "form")])
    t = pipeline.handle("form", route="info")
    step = t.steps[0]
    assert step.detail["tries"] == 3 and step.detail["fallback"] and step.detail["hits"] == 1
    assert all(a["error"] == "ServerError" for a in step.detail["attempts"])


def test_authentication_errors_are_permanent():
    import urllib.error
    denied = urllib.error.HTTPError("http://localhost", 401, "unauthorized", {}, None)
    def read():
        raise denied
    with pytest.raises(urllib.error.HTTPError):
        pipeline._transport(read)()


def test_keyword_fallback_has_no_evidence_for_zero_overlap(monkeypatch):
    monkeypatch.setattr(search, "load_chunks", lambda *args: [search.Chunk("a", "DOC", "form", "form")])
    assert pipeline._public_keyword(None, "zzqqxx", 3) == []


def test_unverifiable_extraction_stops_before_gate(offline, monkeypatch):
    record = extractor.ServiceRequest(category="other", urgency="standard", due_date=None,
                                      quote="words the resident never said")
    monkeypatch.setattr(extractor, "extract", lambda *args: (record, {}))
    t = pipeline.handle("Reader broken", route="request", unattended=True)
    assert t.outcome == "refused" and not t.steps[-1].ok
    assert all(s.kind != "approval" for s in t.steps)


def test_router_requires_nonempty_verbatim_evidence():
    decision = router.Decision(route="request", confidence=1.0, evidence="")
    routed = router.apply_policy(decision, "Broken reader")
    assert not routed.evidence_ok and routed.applied_route == router.SAFE_DEFAULT


def test_unsupported_batch_modality_has_a_trace_without_accessing_any_repository(offline):
    case = GoldCase(case_id="sample", week_added=5, question="Make this change",
                    expected_behavior="unrelated to dispatch", slice_tags=["task:coding"])
    [t] = pipeline.run_batch([case])
    assert t.outcome == "refused" and "cannot inspect or edit" in t.output
    assert t.conditions.model == "none" and t.notes["unattended"]
    assert [s.name for s in t.steps] == ["application.capability"]
    assert read_traces()[0].trace_id == t.trace_id
