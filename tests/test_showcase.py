"""Showcase checks use the real scorer and guard without model inference."""

import logging
import os
from io import BytesIO

import httpx
import pytest

from project import ollama_events
from project.models import OLLAMA_URL, SMALL
from showcase import runner


def test_rehearsal_order_and_evidence(monkeypatch, capsys):
    def no_live_calls(*args, **kwargs):
        pytest.fail("A saved rehearsal must never call the application")

    monkeypatch.setattr("app.pipeline.handle", no_live_calls)
    assert runner.main(["--saved", "--auto"]) == 0
    out = capsys.readouterr().out
    positions = [out.index(f"{i}. {label}") for i, label in runner.STAGES.items()]
    assert positions == sorted(positions)
    assert "SAVED REHEARSAL" in out
    assert "[Ollama API]" not in out
    assert "8.91 s" in out and "Estimated hosted cost EUR 0.000376" in out
    assert "Planning took 3.13 s of 8.91 s" in out
    assert "0/22 replies" in out and "22/22 replies" in out
    assert "2026-12-06" in out and "Temperature 0.0" in out
    assert "11 distinct answerable questions" in out


def test_live_guard_writes_and_reads_the_matching_block(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "HERE", tmp_path)
    monkeypatch.setenv("WEEK08_APPROVAL_DB", "existing-setting")
    assert runner.main(["--step", "2"]) == 0
    assert os.environ["WEEK08_APPROVAL_DB"] == "existing-setting"
    folder, = (tmp_path / "runs").iterdir()
    trace, = runner.read_traces(folder / "traces.jsonl")
    block, = [e for e in runner.rows(folder / "guard_events.jsonl") if e["fired"]]
    assert block["trace_id"] == trace.trace_id
    assert block["rule"] == "approval-policy" and block["placement"] == "pre_model"
    out = capsys.readouterr().out
    assert trace.trace_id in out and "Outcome blocked    Model steps 0" in out
    assert "0 requests attempted" in out
    assert "[Ollama API]" not in out
    assert ollama_events.observer.get() is None


def test_guard_rejects_an_unrelated_record(tmp_path):
    parking, guard = runner.read_traces(runner.HERE / "evidence" / "traces.jsonl")
    log = tmp_path / "guard_events.jsonl"
    log.write_text((runner.HERE / "evidence" / log.name).read_text(encoding="utf-8")
                   .replace(guard.trace_id, parking.trace_id), encoding="utf-8")
    with pytest.raises(ValueError, match="No fired input event"):
        runner.show_guard(tmp_path, guard)


def test_scoring_needs_no_live_or_saved_demo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "HERE", tmp_path)
    assert runner.main(["--step", "3"]) == 0
    assert "22/22 replies" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def menu_inputs(monkeypatch, *entries):
    answers = iter(entries)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))


def test_menu_retries_invalid_choices_and_reuses_parking(monkeypatch, capsys):
    menu_inputs(monkeypatch, "?", "6", "1", "4", "2", "2", "0")
    assert runner.main(["--menu", "--saved"]) == 0
    out = capsys.readouterr().out
    assert out.count("Enter a number from 0 to 5") == 2
    assert out.count(runner.QUESTION) == 1
    assert "Planning took" in out
    assert out.count("Outcome blocked    Model steps 0") == 2


def test_menu_guided_run_returns_to_menu(monkeypatch, capsys):
    menu_inputs(monkeypatch, "5", "", "", "", "", "", "0")
    assert runner.main(["--menu", "--saved"]) == 0
    out = capsys.readouterr().out
    assert out.count("Guided showcase") == 2
    positions = [out.index(f"{i}. {label}") for i, label in runner.STAGES.items()]
    assert positions == sorted(positions)


def test_menu_recovers_from_failure_and_checks_invoice_outcomes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "HERE", tmp_path)
    monkeypatch.setattr(runner, "ARTIFACTS", tmp_path / "missing")
    menu_inputs(monkeypatch, "3", "6", "7", "0")
    assert runner.main(["--menu"]) == 0
    output = capsys.readouterr()
    assert output.err.count("Case failed") == 1
    assert "Recorded vision output" in output.out
    assert "[Ollama API]" not in output.out
    assert "Outcome ok    Posted True" in output.out
    assert "Outcome blocked    Posted False" in output.out
    folder, = (tmp_path / "runs").iterdir()
    assert [t.outcome for t in runner.read_traces(folder / "traces.jsonl")] == ["ok", "blocked"]


def test_chat_progress_shows_real_status_and_hides_payload(caplog):
    caplog.set_level(logging.INFO)
    url = f"{OLLAMA_URL}/v1/chat/completions"
    request = httpx.Request("POST", url, headers={"Authorization": "secret-header"},
                            json={"model": SMALL.name, "messages": ["private-message"]})
    log = runner.OllamaLog()
    token = ollama_events.observer.set(log)
    try:
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(503)),
            event_hooks={"request": [ollama_events.before_chat], "response": [ollama_events.after_chat]},
        ) as client:
            client.send(request)
        assert any(r.name == "httpx" and f"POST {url}" in r.message and "503" in r.message
                   for r in caplog.records)
        assert "private-message" not in caplog.text and "secret-header" not in caplog.text
        assert (log.sent, log.successful) == (1, 0)
    finally:
        ollama_events.observer.reset(token)


def test_embedding_progress_tracks_actual_batches(monkeypatch, capsys):
    from labs.week07.starter import retrieval

    def endpoint(request, timeout):
        response = BytesIO(b'{"embeddings":[[0.1,0.2]]}')
        response.status = 200
        return response

    monkeypatch.setattr(retrieval.urllib.request, "urlopen", endpoint)
    log = runner.OllamaLog()
    token = ollama_events.observer.set(log)
    try:
        retrieval.embed(["private-query", "private-text"], batch=1)
    finally:
        ollama_events.observer.reset(token)
    assert not capsys.readouterr().out
    assert (log.sent, log.successful) == (2, 2)


def test_address_menu_uses_app_display_and_isolated_trace(tmp_path, monkeypatch, capsys):
    from app import pipeline
    from project.trace import append_trace

    sample = next(iter(runner.read_traces(runner.HERE / "evidence" / "traces.jsonl")))

    def fake_handle(message, *, case_id, path, subject, unattended):
        assert message == "How do I register a new address?"
        assert case_id == "showcase-address" and subject == "Example resident"
        assert path.is_relative_to(tmp_path / "runs") and unattended
        trace = sample.model_copy(deep=True)
        trace.case_id = case_id
        trace.output = "Test answer"
        search = next(step for step in trace.steps if step.name == "memory.search")
        search.detail["public_preview"] = ["[EXAMPLE] Test source"]
        append_trace(trace, path)
        return trace

    monkeypatch.setattr(pipeline, "handle", fake_handle)
    monkeypatch.setattr(runner, "HERE", tmp_path)
    menu_inputs(monkeypatch, "8", "0")
    assert runner.main(["--menu"]) == 0
    captured = capsys.readouterr()
    assert "Case failed" not in captured.err
    for part in ("stage    week   status", "memory.search (public synthetic corpus) hits=1",
                 "[EXAMPLE] Test source", "agents.make_plan", "outcome  ok", "case     showcase-address",
                 "mode     live", "Measured request time", "Estimated hosted cost"):
        assert part in captured.out
    assert "appended to artifacts" not in captured.out
