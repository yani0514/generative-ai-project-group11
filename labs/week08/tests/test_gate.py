"""Offline tests for interrupted, edited and unanswered submissions."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from langgraph.checkpoint.sqlite import SqliteSaver
import pytest

from app import approval, graph

LAB = Path(__file__).resolve().parents[1]
DEMO = LAB / "starter" / "02_gate.py"
PROBE = LAB / "tests" / "side_effect_probe.py"
PAYLOAD = {"action": "submit_case", "case_id": "SYNTHETIC",
           "arguments": {"category": "access", "urgency": "standard",
                         "due_date": None, "quote": "The badge reader is broken."},
           "evidence": ["The badge reader is broken."], "degraded": False, "missing": []}


def cli(root, *args, script=DEMO, check=True, approval_seconds=120):
    env = {**os.environ, "PROJECT_ROOT": str(root), "PYTHONDONTWRITEBYTECODE": "1",
           "WEEK08_APPROVAL_TIMEOUT": str(approval_seconds)}
    return subprocess.run([sys.executable, str(script), *args], cwd=LAB, env=env,
                          capture_output=True, text=True, timeout=30, check=check)


@pytest.mark.parametrize("verdict,expected_amount", [("approve", 60), ("edit", 55),
                                                      ("reject", None)])
def test_separate_process_outcomes(tmp_path, verdict, expected_amount):
    started = cli(tmp_path, "start")
    assert "next node: ('submit',)" in started.stdout and "side effects: []" in started.stdout
    done = cli(tmp_path, "resume", verdict)
    assert started.stdout.split()[0] != done.stdout.split()[0]  # distinct PIDs
    record = json.loads((tmp_path / "artifacts/week08_approval.json").read_text())
    assert record["verdict"] == verdict
    assert record["by"] == "synthetic-lab-operator"
    assert record["original_arguments"]["fee"]["fee_eur"] == 60
    assert record["evidence"] and record["draft"]
    assert len(record["side_effects"]) == int(expected_amount is not None)
    if expected_amount is not None:
        assert record["submitted_arguments"]["fee"]["fee_eur"] == expected_amount
    else:
        assert record["submitted_arguments"] is None
    assert bool(record["changes"]) == (verdict == "edit")
    assert "Persisted decision:" in cli(tmp_path, "status").stdout
    assert cli(tmp_path, "resume", "approve", check=False).returncode != 0


def test_external_markers_but_only_one_state_contribution(tmp_path):
    cli(tmp_path, "start", script=PROBE)
    markers = tmp_path / "probe-markers.txt"
    assert len(markers.read_text().splitlines()) == 1
    cli(tmp_path, "resume", "approve", script=PROBE)
    assert len(set(markers.read_text().splitlines())) == 2  # one write from each PID
    record = json.loads((tmp_path / "artifacts/week08_approval.json").read_text())
    assert record["side_effects"].count("WROTE_ABOVE_INTERRUPT") == 1
    assert sum(effect.startswith("SUBMITTED") for effect in record["side_effects"]) == 1


def test_late_approval_cannot_renew_dormant_checkpoint(tmp_path):
    started = cli(tmp_path, "start", approval_seconds=0.1)
    expires = float(next(line.split(": ")[1] for line in started.stdout.splitlines()
                         if line.startswith("approval deadline (Unix seconds):")))
    time.sleep(max(0, expires - time.time()))
    cli(tmp_path, "resume", "approve", approval_seconds=120)
    record = json.loads((tmp_path / "artifacts/week08_approval.json").read_text())
    assert record["deadline_unix"] == expires <= record["observed_unix"]
    assert (record["verdict"], record["by"]) == ("timeout", "deadline-policy")
    assert record["draft"] and record["submitted_arguments"] is None


@pytest.mark.parametrize("answer,wanted", [
    ({"verdict": "approve"}, "approve"),
    ({"verdict": "reject"}, "reject"),
    ({"verdict": "edit", "arguments": {"urgency": "urgent"}}, "edit"),
    ({"verdict": "edit", "arguments": {"urgency": "unknown"}}, "reject"),
    ({"verdict": "edit", "arguments": {"quote": "fabricated"}}, "reject"),
    ({"verdict": "approve", "arguments": {"urgency": "urgent"}}, "reject"),
    ({"verdict": "allow"}, "reject"),
])
def test_application_operator_outcomes(monkeypatch, tmp_path, answer, wanted):
    path = tmp_path / "app.sqlite"
    monkeypatch.setenv("WEEK08_APPROVAL_DB", str(path))
    monkeypatch.setattr(approval, "read_operator", lambda *_: {**answer, "by": "synthetic-test"})
    result = graph.request_approval(PAYLOAD)
    assert result["verdict"] == wanted
    with SqliteSaver.from_conn_string(str(path)) as saver:
        state = graph.approval_graph(saver).get_state(
            {"configurable": {"thread_id": result["approval_id"]}})
    audit = state.values["decision"]
    assert audit["submitted"] == (wanted in ("approve", "edit"))
    assert audit["original_arguments"] == PAYLOAD["arguments"]
    if wanted == "edit":
        assert result["arguments"] == audit["submitted_arguments"] == {
            **PAYLOAD["arguments"], "urgency": "urgent"}
    elif wanted == "reject":
        assert audit["submitted_arguments"] is None


def test_unattended_never_reads_input(monkeypatch, tmp_path):
    monkeypatch.setenv("WEEK08_APPROVAL_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setattr(approval, "read_operator", lambda *_: pytest.fail("waited for input"))
    result = graph.request_approval(PAYLOAD, unattended=True)
    assert (result["verdict"], result["by"]) == ("timeout", "unattended-policy")


def test_open_unanswered_stdin_times_out_and_checkpoints(tmp_path):
    db = tmp_path / "app.sqlite"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "WEEK08_APPROVAL_DB": str(db), "WEEK08_APPROVAL_TIMEOUT": "0.5",
           "PROPOSAL": json.dumps(PAYLOAD)}
    program = ("import json, os, time; from app.graph import request_approval; "
               "t=time.monotonic(); result=request_approval(json.loads(os.environ['PROPOSAL'])); "
               "print(json.dumps([result, time.monotonic()-t]))")
    with subprocess.Popen([sys.executable, "-c", program], env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as worker:
        try:
            worker.wait(timeout=20)  # Deliberately keep stdin open without sending any bytes.
        finally:
            if worker.poll() is None:
                worker.kill()
        stdout, stderr = worker.communicate()
    assert worker.returncode == 0, stderr
    result, elapsed = json.loads(stdout.splitlines()[-1])
    assert 0.45 <= elapsed < 5
    assert (result["verdict"], result["by"]) == ("timeout", "deadline-policy")
    with SqliteSaver.from_conn_string(str(db)) as saver:
        saved = graph.approval_graph(saver).get_state(
            {"configurable": {"thread_id": result["approval_id"]}})
    assert not saved.next and saved.values["decision"]["submitted_arguments"] is None
    assert saved.values["payload"] == PAYLOAD and saved.values["expires"] <= time.time()
