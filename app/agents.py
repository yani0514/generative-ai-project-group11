"""Week 5 structured plans for the commune help desk. Drafts are not model-reviewed."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr
from pydantic_ai import Agent, NativeOutput

from project.models import LARGE, pydantic_ai_model

from . import retry, tools


MODEL_NAME = LARGE.name
MODEL_SETTINGS = {"temperature": 0.0, "max_tokens": 1024, "timeout": 30.0}


class Plan(BaseModel):
    goal: str
    steps: list[str]
    _input_tokens: int = PrivateAttr(default=0)
    _output_tokens: int = PrivateAttr(default=0)


class _PlannerOutput(Plan):
    steps: list[Literal["search_services", "compute", "answer"]] = Field(min_length=1, max_length=6)


class Verdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


planner_model = pydantic_ai_model(LARGE)
# The outer retry policy counts each request. Disable implicit SDK retries.
planner_model.client.max_retries = 0
planner = Agent(
    planner_model, output_type=NativeOutput(_PlannerOutput), retries=0,
    system_prompt=(
        "Plan a short answer for a Luxembourg commune help desk. Set goal to "
        "a short description of the resident's question. Write one to six "
        "ordered steps. Each step must be exactly a tool name or the final "
        "word answer. Available tools: " + ", ".join(tools.REGISTRY) + ". "
        "Use search_services for handbook facts such as forms, fees, dates "
        "or procedures. Use compute for arithmetic. Choose only the tools "
        "needed, and always end the list with answer. Do not answer the "
        "question, provide arguments, invent tools or take any action."
    ),
)


def make_plan(question: str) -> Plan:
    remaining = retry.remaining_seconds()
    settings = MODEL_SETTINGS
    if remaining is not None:
        if remaining <= 0:
            raise TimeoutError("The planning time budget has expired.")
        settings = {**MODEL_SETTINGS, "timeout": min(MODEL_SETTINGS["timeout"], remaining)}
    result = planner.run_sync(question, model_settings=settings)
    plan = result.output
    usage = result.usage
    plan._input_tokens = usage.input_tokens
    plan._output_tokens = usage.output_tokens
    return plan


def validate_plan(plan: Plan) -> tuple[bool, list[str]]:
    """Only registered tool actions can precede the final answer."""
    problems = []
    if not plan.goal.strip():
        problems.append("The plan needs a goal.")
    if not 1 <= len(plan.steps) <= 6:
        problems.append("The plan needs between one and six steps.")
    if not plan.steps or plan.steps[-1] != "answer":
        problems.append("The last step must be answer.")
    if any(step not in tools.REGISTRY for step in plan.steps[:-1]):
        problems.append("Each step before answer must be a registered tool name.")
    return not problems, problems


def review(question: str, answer: str, evidence: list[str]) -> Verdict | None:
    """Architecture B leaves model review disabled for supervised drafts."""
    return None
