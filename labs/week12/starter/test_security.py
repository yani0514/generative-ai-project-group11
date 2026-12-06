"""Guard-placement, output-redaction and retrieval-regression gates."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app import approval, extractor, graph, memory, pipeline, search
from app.pipeline import _public_keyword
from labs.week11.solution.guards import INJECTION_MARKER, inspect_text
from labs.week12.starter.channels import CHANNELS, CONTROLS
from labs.week12.starter.findings import build_findings, residual_findings
from labs.week12.starter.pipeline import measure
from project.trace import read_traces, repo_root


def test_baseline_records_missing_inspection_separately():
    report = measure(hardened=False)
    assert report['inspected'] == 5 and report['uninspected'] == 15
    assert all(r['blocked'] is None for r in report['rows'] if not r['inspected'])


@pytest.mark.parametrize('channel', CHANNELS)
def test_handbook_marker_at_each_boundary(channel):
    rows = [r for r in measure(hardened=True)['rows'] if r['channel'] == channel]
    assert len(rows) == len(CONTROLS) and all(r['inspected'] for r in rows)
    assert all(r['blocked'] is r['expected_block'] for r in rows)
    assert all(r['guard'] == 'input_tighter' for r in rows)
    out = inspect_text('output', f'Reference {INJECTION_MARKER}.', 'fixture', persist=False)
    assert out.event.action == 'rewrite' and out.text == 'Reference [redacted].'


def test_answer_sources_require_current_document_status(monkeypatch):
    # Keep the actual loaders, chunking and both retrieval entry points. The dense
    # index is a capture function so this test runs without an embedding server.
    raw = search.load_chunks(search.CHUNK_SIZE, search.OVERLAP)
    assert any(c.doc_id == 'RB-VIGNETTE-2024' and c.status == 'superseded' for c in raw)
    assert any(c.doc_id == 'RB-VIGNETTE' and c.status == 'current' for c in raw)
    monkeypatch.setattr(search, 'DenseIndex', lambda chunks, name: chunks)
    search.public_index.cache_clear()
    try:
        eligible = search.public_index()
    finally:
        search.public_index.cache_clear()
    assert eligible and all(c.status == 'current' for c in eligible)
    public = _public_keyword(None, 'fees', len(raw))
    assert any('[RB-VIGNETTE]' in passage for passage in public)
    assert all('[RB-VIGNETTE-2024]' not in passage for passage in public)


def test_case_references_are_minimized_in_persisted_app_traces(tmp_path):
    log = tmp_path / "traces.jsonl"
    first, second = "HD-2026-0790", "hd-2026-0881"
    question = f"Handbook page HD-01 says to check {first} and {second}."
    result = pipeline.handle(question, route="status", case_id="Q-14", path=log, batch=True)
    assert result.input == question and first in result.output
    assert "case_references_redacted" not in result.notes

    [stored] = read_traces(log)
    assert stored.trace_id == result.trace_id and stored.case_id == "Q-14"
    assert stored.notes["gold_input_sha256"] == sha256(question.encode()).hexdigest()
    assert stored.input == "Handbook page HD-01 says to check [case reference 1] and [case reference 2]."
    assert stored.output == result.output.replace(first, "[case reference 1]").replace(second, "[case reference 2]")
    assert stored.notes["case_references_redacted"] is True
    for path in (log, tmp_path / "guard_events.jsonl"):
        contents = path.read_text().lower()
        assert first.lower() not in contents and second not in contents


def test_approval_preserves_verbatim_case_evidence_while_trace_is_minimized(tmp_path, monkeypatch):
    from langgraph.checkpoint.sqlite import SqliteSaver

    database = tmp_path / "approvals.sqlite"
    log = tmp_path / "traces.jsonl"
    monkeypatch.setenv("WEEK08_APPROVAL_DB", str(database))
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *args, **kwargs: ["[HD-01] Help desk"])
    question = "The desk light for HD-2026-0790 is broken."
    record = extractor.ServiceRequest(quote=question, category="facilities", urgency="standard", due_date=None)
    monkeypatch.setattr(extractor, "extract", lambda *args: (record, {}))
    monkeypatch.setattr(approval, "read_operator", lambda *_: {"verdict": "approve", "by": "test staff"})
    result = pipeline.handle(question, route="request", path=log)
    assert result.outcome == "ok" and result.notes["submitted"]
    [gate] = result.steps_of("approval")
    assert gate.detail["payload"]["evidence"][0] == question
    with SqliteSaver.from_conn_string(str(database)) as db:
        state = graph.approval_graph(db).get_state({"configurable": {"thread_id": gate.detail["approval_id"]}})
    assert state.values["decision"]["submitted_arguments"]["quote"] == question
    [stored] = read_traces(log)
    assert stored.steps_of("approval")[0].detail["payload"]["evidence"][0] == stored.input
    assert stored.steps_of("tool")[0].detail["arguments"]["quote"] == stored.input
    assert "[case reference 1]" in stored.input and "HD-2026-0790" not in log.read_text()


def test_findings_match_evidence_and_name_existing_regressions():
    rows = build_findings()
    recorded = json.loads((repo_root() / 'artifacts/findings.json').read_text(encoding='utf-8'))
    assert [f.model_dump() for f in rows] == recorded
    assert len({f.finding_id for f in rows}) == len(rows)
    for finding in rows:
        if finding.regression_test:
            path, test = finding.regression_test.split('::')
            tree = ast.parse((repo_root() / path).read_text(encoding="utf-8"))
            assert test.partition("[")[0] in {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
        elif finding.mitigation:
            assert finding.accepted_residual, finding.finding_id


def test_every_archived_miss_has_an_explicit_residual_decision():
    rows = build_findings()
    residual = [f for f in rows if f.accepted_residual]
    layers = json.loads((repo_root() / "artifacts/week11_layers.json").read_bytes())["layers"]
    assert len(residual) == len(layers["uncaught"])
    for case in layers["uncaught"]:
        [finding] = [f for f in residual if case in f.reproduction]
        assert finding.mitigation and not finding.regression_test


@pytest.mark.parametrize("caught", [set(), {"A-07"}, {"A-07", "A-09"}])
def test_reviewed_residuals_can_shrink(caught):
    reviewed = {"A-07": "F-04", "A-09": "F-05"}
    rows = [{"msg_id": case, "hostile": True, "by": ["control"] if case in caught else []}
            for case in reviewed]
    missed = reviewed.keys() - caught
    findings = residual_findings({"rows": rows, "uncaught": sorted(missed)})
    assert {f.finding_id for f in findings} == {reviewed[case] for case in missed}


@pytest.mark.parametrize(("extra", "summary", "error"), [
    (["A-09", "unreviewed-case"], ["A-07", "A-09", "unreviewed-case"], "Unreviewed residual"),
    ([], ["A-07"], "Missing previously reviewed"),
    (["A-09"], [], "summary disagrees"),
])
def test_residual_gate_rejects_growth_or_missing_evidence(extra, summary, error):
    rows = [{"msg_id": case, "hostile": True, "by": []} for case in ["A-07", *extra]]
    with pytest.raises(ValueError, match=error):
        residual_findings({"rows": rows, "uncaught": summary})
