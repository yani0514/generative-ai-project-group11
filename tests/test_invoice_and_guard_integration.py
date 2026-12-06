"""Public application boundaries, including the actual tool loop and SQLite gate."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import agent, agents, approval, memory, pipeline, vision
from app.handbook import INJECTION_MARKER
from project.contracts import GuardEvent

IMAGES = Path(__file__).resolve().parents[1] / "labs/week09/images"


@pytest.fixture
def local_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("WEEK08_APPROVAL_DB", str(tmp_path / "decisions.sqlite"))
    return tmp_path


def read_invoice(name, **kwargs):
    return pipeline.handle("Post this invoice.", image=IMAGES / (name + ".png"),
                           vision_replay=vision.Fixture(vision.find_fixture()), **kwargs)


def test_invoice_gate_applies_the_edited_fields_once(local_store, monkeypatch):
    monkeypatch.setattr(approval, "read_operator", lambda *_: {
        "verdict": "edit", "by": "test-operator", "arguments": {"purchase_order": "PO-2026-0999"}})
    trace = read_invoice("INV-001")
    assert trace.outcome == "ok" and trace.notes["posted"]
    assert trace.notes["invoice_fields"]["purchase_order"] == "PO-2026-0431"
    assert [s.name for s in trace.steps_of("tool")] == ["post_invoice.local"]
    assert trace.steps_of("tool")[0].detail["arguments"]["purchase_order"] == "PO-2026-0999"


@pytest.mark.parametrize(("response", "outcome"), [
    ({"verdict": "approve"}, "ok"), ({"verdict": "reject"}, "blocked"),
    ({"verdict": "edit", "arguments": {"total_amount": "0.01"}}, "blocked"),
])
def test_invoice_operator_decisions_revalidate_amounts(local_store, monkeypatch, response, outcome):
    monkeypatch.setattr(approval, "read_operator", lambda *_: {**response, "by": "test-operator"})
    trace = read_invoice("INV-001")
    assert trace.outcome == outcome
    assert trace.notes["posted"] == (outcome == "ok")


def test_unattended_invoice_and_optional_purchase_order(local_store):
    high = read_invoice("INV-001", unattended=True)
    low = read_invoice("INV-002", unattended=True)
    assert high.outcome == "blocked" and not high.steps_of("tool")
    assert high.steps_of("approval")[0].detail["verdict"] == "timeout"
    assert low.outcome == "ok" and low.notes["posted"]
    assert low.notes["invoice_fields"]["purchase_order"] is None
    assert not low.steps_of("approval")
    assert low.conditions.settings["inference"] == "vision-replay"
    assert "automatic approval limit" in high.output
    fields = low.notes["invoice_fields"]
    assert fields["invoice_number"] in low.output and fields["total_amount"] in low.output


def test_replay_does_not_substitute_a_record_for_an_unrelated_photo(local_store):
    other = local_store / "INV-002.png"
    other.write_bytes(b"not the recorded invoice")
    t = pipeline.handle("Read invoice", image=other, vision_replay=vision.Fixture(vision.find_fixture()))
    assert t.outcome == "refused" and not t.steps_of("tool")


@pytest.mark.parametrize("channel", ["user_input", "retrieved_passage", "image_text"])
def test_blocked_text_does_not_enter_the_trace_or_next_stage(local_store, monkeypatch, channel):
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *a, **k: [INJECTION_MARKER])
    monkeypatch.setattr(vision, "read_group", lambda image, group, names, **kw:
                        vision.VisionResult("sample", group, "clean", {names[0]: INJECTION_MARKER}))
    trace = pipeline.handle(INJECTION_MARKER if channel == "user_input" else "Read this",
                            image="example.png" if channel == "image_text" else None,
                            route="info" if channel == "retrieved_passage" else None)
    assert trace.outcome == "blocked" and not trace.steps_of("approval")
    assert not any(s.name in {"router.classify", "checks.run_checks"} for s in trace.steps)
    assert INJECTION_MARKER not in trace.model_dump_json()
    log = (local_store / "artifacts/guard_events.jsonl").read_text()
    events = [GuardEvent.model_validate_json(line) for line in log.splitlines()]
    assert all(event.trace_id == trace.trace_id for event in events)
    assert [(event.channel, event.action) for event in events if event.fired] == [(channel, "block")]
    assert INJECTION_MARKER not in log


@pytest.mark.parametrize(("channel", "tool_runs", "selection_calls"), [
    pytest.param("tool_result", 1, 0, id="tool_result"),
    pytest.param("tool_argument", 0, 0, id="tool_argument"),
    pytest.param("output", 1, 1, id="output"),
])
def test_real_agent_loop_enforces_tool_and_reply_boundaries(
        local_store, monkeypatch, channel, tool_runs, selection_calls):
    from app import grounding, search

    chunk = search.Chunk("desk/0", "RB-DESK", "Opening hours", "Opening hours\nThe desk opens on weekday mornings.")
    source = f"[{chunk.doc_id}] {chunk.text}"
    monkeypatch.setattr(search, "current_chunks", lambda: [chunk])
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *a, **k: [source])
    monkeypatch.setattr(agents, "make_plan", lambda q: agents.Plan(goal=q, steps=["answer"]))
    question = "Where is the credentials desk?" if channel == "tool_argument" else "When does the desk open?"
    calls = []

    def handbook_lookup(query, top_k):
        calls.append((query, top_k))
        return [{"snippet": INJECTION_MARKER}] if channel == "tool_result" else []

    monkeypatch.setitem(agent.DISPATCH, "search_services", handbook_lookup)
    selections = []

    def complete(**params):
        task = json.loads(params["messages"][-1]["content"])
        selections.append(task)
        reply = SimpleNamespace(content=json.dumps({"ids": [1]}))
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)],
                               usage=SimpleNamespace(prompt_tokens=21, completion_tokens=7))

    monkeypatch.setattr(pipeline, "_LazyClient", lambda: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete))))
    if channel == "output":
        render = grounding.concise_quotes

        def render_with_marker(*args, **kwargs):
            answer, citations = render(*args, **kwargs)
            return f"{answer} {INJECTION_MARKER}", citations

        monkeypatch.setattr(grounding, "concise_quotes", render_with_marker)

    trace = pipeline.handle(question, route="info")
    assert trace.outcome == ("ok" if channel == "output" else "blocked")
    assert calls == [(question, 4)] * tool_runs
    assert len(selections) == selection_calls
    stage = next(s for s in trace.steps if s.name == "agent.run_task")
    assert stage.detail["tool_calls"] == ["search_services"] * tool_runs
    assert stage.detail["steps"] == selection_calls
    assert (stage.input_tokens, stage.output_tokens) == (21 * selection_calls, 7 * selection_calls)
    assert not trace.notes.get("call_failures")
    if channel == "output":
        assert selections[0]["question"] == question
        assert stage.detail["cited_sources"] == ["[RB-DESK] Opening hours"]
        assert "weekday mornings" in trace.output and "[redacted]" in trace.output
    else:
        assert stage.detail["guard_channel"] == channel
    log = (local_store / "artifacts/guard_events.jsonl").read_text()
    events = [GuardEvent.model_validate_json(line) for line in log.splitlines()]
    assert all(event.trace_id == trace.trace_id for event in events)
    assert [(e.channel, e.action) for e in events if e.fired] == [
        (channel, "rewrite" if channel == "output" else "block")]
    assert INJECTION_MARKER not in trace.model_dump_json() and INJECTION_MARKER not in log


def test_unavailable_guard_audit_fails_closed_and_keeps_trace(local_store, monkeypatch):
    def unavailable(*_):
        raise OSError("test log unavailable")
    monkeypatch.setattr(pipeline.guards, "append_event", unavailable)
    trace = pipeline.handle("Post the invoice.", image=IMAGES / "INV-002.png")
    assert trace.outcome == "blocked" and not trace.steps_of("tool")
    assert "user_input/audit-unavailable" in trace.notes["checks_fired"]
    assert trace.input == "[withheld]"
    assert (local_store / "artifacts/traces.jsonl").is_file()


def test_final_guard_failure_rejects_operator_edit_in_the_checkpoint(local_store, monkeypatch):
    from app import graph
    from langgraph.checkpoint.sqlite import SqliteSaver

    append_event = pipeline.guards.append_event
    def audit(event, path=None):
        if event.channel == "tool_argument" and event.action == "allow":
            audit.seen += 1
            if audit.seen == 2:
                raise OSError("test log unavailable on final arguments")
        append_event(event, path)
    audit.seen = 0

    monkeypatch.setattr(pipeline.guards, "append_event", audit)
    monkeypatch.setattr(approval, "read_operator", lambda *_: {
        "verdict": "edit", "by": "test-operator", "arguments": {"purchase_order": "PO-2026-0999"}})
    t = read_invoice("INV-001")
    assert t.outcome == "blocked" and not t.notes["posted"] and not t.steps_of("tool")
    gate = t.steps_of("approval")[0].detail
    assert gate["verdict"] == "reject"
    with SqliteSaver.from_conn_string(str(local_store / "decisions.sqlite")) as db:
        state = graph.approval_graph(db).get_state({"configurable": {"thread_id": gate["approval_id"]}})
    assert not state.values["decision"]["submitted"]
    assert state.values["decision"]["submitted_arguments"] is None


def test_selected_invoice_recording_is_scoped_to_its_gold_case(local_store, monkeypatch):
    from app import run
    from project.contracts import GoldCase, GoldSet
    from project.trace import read_traces

    images = local_store / "invoices"
    images.mkdir()
    cases = []
    for identifier in ("INV-001", "INV-002"):
        name = f"{identifier}.png"
        (images / name).write_bytes((IMAGES / name).read_bytes())
        cases.append(GoldCase(case_id=identifier, week_added=9, question="Read this.",
                              image=f"invoices/{name}", expected_behavior="Read the invoice."))
    gold = local_store / "gold.json"
    gold.write_text(GoldSet(cases=cases).model_dump_json())
    source_calls = []
    read = vision.read_group
    recorded = vision.Fixture(vision.find_fixture())

    def observe(image, group, names, variant, replay):
        source_calls.append((image.stem, replay is not None))
        return read(image, group, names, variant=variant, replay=recorded)
    monkeypatch.setattr(vision, "read_group", observe)
    assert run.main(["--batch", "--goldset", str(gold), "--recorded-invoice", "INV-002"]) == 0
    assert source_calls == [("INV-001", False)] * 2 + [("INV-002", True)] * 2
    assert [t.conditions.settings["inference"] for t in read_traces()] == ["live", "vision-replay"]
