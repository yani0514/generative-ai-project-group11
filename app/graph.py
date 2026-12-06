"""SQLite-backed approval of simulated service tickets and invoice postings."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from project.trace import repo_root
from . import approval, checks
from .extractor import ServiceRequest


class ApprovalState(TypedDict):
    payload: dict
    expires: float
    decision: dict


def _arguments(value: dict, evidence: list[str]) -> dict:
    if set(value) != set(ServiceRequest.model_fields):
        raise ValueError("Invalid service request fields")
    try:
        record = ServiceRequest.model_validate_json(json.dumps(value), strict=True)
    except (TypeError, ValidationError):
        raise ValueError("Invalid service request arguments") from None
    if not record.quote.strip() or not evidence or record.quote not in evidence[0]:
        raise ValueError("A verbatim request quote is required")
    return record.model_dump(mode="json")


def _review(state: ApprovalState, *, inspect_final: Callable[[dict], None] | None = None) -> dict:
    payload = state["payload"]
    response = interrupt(payload)

    def validate(value: dict) -> dict:
        if payload["action"] == "post_invoice":
            if set(value) != set(checks.ALL_FIELDS) or not checks.run_checks(value).clean:
                raise ValueError("Invoice fields must pass the supplier checks")
        else:
            value = _arguments(value, payload["evidence"])
        if inspect_final:
            inspect_final(value)
        return value
    return {"decision": approval.decide(payload, response, state["expires"], validate)}


def approval_graph(saver: SqliteSaver, inspect_final: Callable[[dict], None] | None = None):
    graph = StateGraph(ApprovalState)
    graph.add_node("open_review", lambda _: {"expires": approval.deadline()})
    graph.add_node("approve_submission", partial(_review, inspect_final=inspect_final))
    graph.add_edge(START, "open_review")
    graph.add_edge("open_review", "approve_submission")
    graph.add_edge("approve_submission", END)
    return graph.compile(checkpointer=saver)


def request_approval(payload: dict, unattended: bool = False, *,
                     inspect_final: Callable[[dict], None] | None = None) -> dict:
    """Review one proposal. Keep each invocation's draft and decision in SQLite."""
    if payload.get("action") not in {"submit_case", "post_invoice"}:
        raise ValueError("Unsupported approval action")
    if (not isinstance(payload.get("case_id"), str) or not payload["case_id"].strip()
            or not isinstance(payload.get("arguments"), dict)
            or type(payload.get("degraded")) is not bool
            or not all(isinstance(payload.get(key), list)
                       and all(isinstance(s, str) for s in payload[key])
                       for key in ("evidence", "missing"))):
        raise ValueError("Invalid submission proposal")
    path = Path(os.environ.get("WEEK08_APPROVAL_DB", repo_root() / "artifacts" /
                               "week08_app_approval.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    identifier = uuid4().hex
    cfg = {"configurable": {"thread_id": identifier}}
    with SqliteSaver.from_conn_string(str(path)) as saver:
        graph = approval_graph(saver, inspect_final)
        paused = graph.invoke({"payload": payload}, cfg)
        proposal = paused["__interrupt__"][0].value
        if unattended:
            response = {"verdict": "timeout", "by": "unattended-policy"}
        else:
            response = approval.read_operator(proposal, paused["expires"])
        state = graph.invoke(Command(resume=response), cfg)
    audit = state["decision"]
    result = {"verdict": audit["verdict"], "by": audit["by"], "approval_id": identifier}
    if audit["verdict"] == "edit":
        result["arguments"] = audit["final_arguments"]
    if audit["reason"]:
        result["reason"] = audit["reason"]
    return result
