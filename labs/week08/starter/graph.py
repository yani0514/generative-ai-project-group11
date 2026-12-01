"""The pipeline as a graph, with one gated step. TODO 3 to 5.

Four nodes. Three of them execute automatically and one stops and asks a
human, and which one is a decision about consequence rather than about
confidence.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import approval

if __package__:
    from . import tools
    from .faults import ContractDrift, FaultPlan
    from .retry import StepPolicy, StepResult, call_with_policy
else:
    import tools
    from faults import ContractDrift, FaultPlan
    from retry import StepPolicy, StepResult, call_with_policy


def append(a: list, b: list) -> list:
    return a + b


class CaseState(TypedDict):
    case_id: str
    topic: str
    passages: list[str]
    fee: dict
    draft: str
    submitted: bool
    decision: str
    expires: float
    approval_record: dict
    degraded: bool
    missing: Annotated[list[str], append]
    events: Annotated[list[str], append]
    side_effects: Annotated[list[str], append]


SEARCH_POLICY = StepPolicy(attempts=3, base_delay=0.05, jitter=True,
                           max_elapsed=3.0, on_exhausted="degrade")
FEES_POLICY = StepPolicy(attempts=3, base_delay=0.05, jitter=True,
                         max_elapsed=3.0, on_exhausted="degrade")


def validate_fee(value) -> None:
    if not isinstance(value, dict):
        raise ContractDrift("expected a fee object")
    amount = value.get("fee_eur")
    period = value.get("period")
    if (type(amount) not in (int, float) or amount < 0
            or (isinstance(amount, float) and not math.isfinite(amount))
            or not isinstance(period, str) or not period.strip()):
        raise ContractDrift("expected a nonnegative finite fee_eur and a period")


def validate_passages(value) -> None:
    if not isinstance(value, list) or not all(
            isinstance(passage, str) and passage.strip() for passage in value):
        raise ContractDrift("expected a list of nonempty handbook passages")


def recovery_event(step: str, result: StepResult) -> str:
    # Preserve the starter's list[str] state. Store no raw response in events.
    return step + ":" + json.dumps({
        "outcome": result.outcome, "tries": result.tries,
        "attempts": [asdict(attempt) for attempt in result.attempts],
        "used_fallback": result.used_fallback,
        "fallback_error": result.fallback_error, "elapsed_s": result.elapsed,
    }, separators=(",", ":"))


def search_update(result: StepResult) -> dict:
    update = {"passages": result.value if result.ok else [],
              "events": [recovery_event("search", result)]}
    if not result.ok:
        update.update(degraded=True, missing=["Handbook search is unavailable."])
    elif not result.value:
        update.update(degraded=True, missing=["No relevant handbook evidence was found."])
    return update


def fee_update(result: StepResult) -> dict:
    update = {"fee": result.value if result.ok else {},
              "events": [recovery_event("fees", result)]}
    if not result.ok:
        update.update(degraded=True, missing=["A verified fee is unavailable."])
    return update


def gather(state: CaseState, plan: FaultPlan) -> dict:
    search = call_with_policy(tools.search, plan, state["topic"],
                              policy=SEARCH_POLICY, fallback=tools.keyword_fallback,
                              validate=validate_passages)
    return search_update(search)


def price(state: CaseState, plan: FaultPlan) -> dict:
    result = call_with_policy(tools.fees, plan, state["topic"],
                              policy=FEES_POLICY, validate=validate_fee)
    return fee_update(result)


def draft(state: CaseState) -> dict:
    parts = [f"Handbook evidence: {passage}" for passage in state["passages"]]
    if state["fee"]:
        fee = state["fee"]
        parts.append(f"Verified fee: {fee['fee_eur']} EUR per {fee['period']}.")
    parts.extend(dict.fromkeys(state["missing"]))
    return {"draft": " ".join(parts), "degraded": bool(state["missing"]),
            "expires": approval.deadline()}


def submission_arguments(value: dict) -> dict:
    if not isinstance(value["topic"], str) or not value["topic"].strip():
        raise ValueError("A topic is required")
    fee = value["fee"]
    if not isinstance(fee, dict) or set(fee) != {"fee_eur", "period"}:
        raise ValueError("A fee amount and period are required")
    try:
        validate_fee(fee)
    except ContractDrift as exc:
        raise ValueError(str(exc)) from exc
    return value


def submit(state: CaseState) -> dict:
    """The gated step. Exactly one, chosen by consequence.

    Everything above the interrupt runs AGAIN on resume, because the node
    re-executes from its first line. Put nothing here that writes.

    And the part the state will not show you: the first execution never
    returns, so its return value is discarded while whatever it did to the
    outside world is not. A write above this line happens twice and appears
    once. The test-only side-effect probe measures those two counts.
    """
    payload = {
        "action": "submit_case",
        "case_id": state["case_id"],
        # The exact arguments, not a summary the model wrote. The model
        # whose judgment you are checking would also be writing the account
        # of it.
        "arguments": {"topic": state["topic"], "fee": state.get("fee", {})},
        "evidence": state.get("passages", []),
        "degraded": state.get("degraded", False),
        "missing": sorted(set(state.get("missing", []))),
    }
    response = interrupt(payload)
    record = approval.decide(payload, response, state["expires"], submission_arguments)
    update = {"approval_record": record, "submitted": record["submitted"],
              "decision": record["verdict"],
              "events": [f"gate:{record['verdict']}:{record['by']}"]}
    if record["submitted"]:
        arguments = record["submitted_arguments"]
        update.update(topic=arguments["topic"], fee=arguments["fee"],
                      side_effects=[f"SUBMITTED {state['case_id']}"])
    return update


def build(plan: FaultPlan, saver):
    graph = StateGraph(CaseState)
    graph.add_node("gather", lambda s: gather(s, plan))
    graph.add_node("price", lambda s: price(s, plan))
    graph.add_node("draft", draft)
    graph.add_node("submit", submit)
    graph.add_edge(START, "gather")
    graph.add_edge("gather", "price")
    graph.add_edge("price", "draft")
    graph.add_edge("draft", "submit")
    graph.add_edge("submit", END)
    return graph.compile(checkpointer=saver)


def initial(case_id: str, topic: str) -> CaseState:
    return {"case_id": case_id, "topic": topic, "passages": [], "fee": {},
            "draft": "", "submitted": False, "decision": "",
            "degraded": False, "missing": [], "events": [],
            "expires": 0.0, "approval_record": {},
            "side_effects": []}
