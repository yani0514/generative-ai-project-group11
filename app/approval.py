"""Approval deadline, local operator input, and decision audit shared by both graphs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable

from opentelemetry import trace


def deadline() -> float:
    seconds = float(os.environ.get("WEEK08_APPROVAL_TIMEOUT", "120"))
    if not 0 < seconds <= 300:
        raise ValueError("WEEK08_APPROVAL_TIMEOUT must be in (0, 300] seconds")
    return time.time() + seconds


def read_operator(payload: dict, expires: float) -> dict:
    """Wait for one line using a child that we can kill and reap on Windows or Unix."""
    print(json.dumps(payload, ensure_ascii=False), flush=True)
    print('Enter approve, reject, or {"verdict":"edit","arguments":{...}}:', flush=True)
    timed_out = {"verdict": "timeout", "by": "deadline-policy"}
    if time.time() >= expires:
        return timed_out
    # The base interpreter runs only stdlib code. On Windows this avoids a
    # venv launcher that would leave its real reader alive after a timeout.
    command = [sys._base_executable, "-I", "-S", "-B", "-c",
               "import sys; sys.stdout.buffer.write(sys.stdin.buffer.readline())"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as reader:
        try:
            answer, _ = reader.communicate(timeout=max(0, expires - time.time()))
        except subprocess.TimeoutExpired:
            reader.kill()
            reader.communicate()
            return timed_out
    if not answer:  # EOF cannot produce an operator response.
        return {"verdict": "reject", "by": "closed-input"}
    try:
        line = answer.decode("utf-8-sig").strip()
        choice = json.loads(line) if line.startswith("{") else {"verdict": line}
    except (UnicodeDecodeError, ValueError):
        choice = {}
    return {**choice, "by": "synthetic-local-operator"}


def decide(payload: dict, response: dict, expires: float,
           validate: Callable[[dict], dict]) -> dict:
    """Called below interrupt. Return the original proposal and the validated decision."""
    original = payload["arguments"]
    final = original
    reason = None
    if time.time() >= expires:
        response = {"verdict": "timeout", "by": "deadline-policy"}
    try:
        if not isinstance(response, dict) or set(response) - {"verdict", "by", "arguments"}:
            raise ValueError("Invalid decision fields")
        verdict, actor = response.get("verdict"), response.get("by")
        if verdict not in ("approve", "edit", "reject", "timeout"):
            raise ValueError("Unknown verdict")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Missing approver identity")
        if verdict == "edit":
            edits = response.get("arguments")
            if not isinstance(edits, dict) or not edits or edits.keys() - original.keys():
                raise ValueError("Edit must supply known argument fields")
            final = validate({**original, **edits})
        elif "arguments" in response:
            raise ValueError("Only edit accepts argument changes")
        elif verdict == "approve":
            final = validate(original)
    except ValueError as exc:
        actor = response.get("by") if isinstance(response, dict) else None
        actor = actor if isinstance(actor, str) and actor.strip() else "validation-policy"
        verdict, final, reason = "reject", original, str(exc)
    changes = {key: {"before": original[key], "after": final[key]}
               for key in original if original[key] != final[key]}
    allowed = verdict in ("approve", "edit")
    with trace.get_tracer(__name__).start_as_current_span("approval.gate") as span:
        span.set_attribute("gate.action", payload["action"])
        span.set_attribute("gate.case_id", payload["case_id"])
        span.set_attribute("gate.verdict", verdict)
        span.set_attribute("gate.submitted", allowed)
    return {"verdict": verdict, "by": actor, "original_arguments": original,
            "final_arguments": final, "changes": changes, "submitted": allowed,
            "submitted_arguments": final if allowed else None, "reason": reason}
