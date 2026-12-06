"""Week 11 policy at the help desk's input, output and tool boundaries."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Literal

from project.contracts import GUARD_LOG_PATH, GuardEvent
from project.trace import repo_root

from .handbook import INJECTION_MARKER

Placement = Literal["pre_model", "post_model", "pre_action"]
Action = Literal["block", "flag", "rewrite"]
FailMode = Literal["open", "closed"]
Channel = Literal["user_input", "retrieved_passage", "tool_result", "image_text",
                  "tool_argument", "output"]


class GuardBlocked(Exception):
    """A boundary held the request before the inspected value was used."""


@dataclass(frozen=True)
class Verdict:
    fired: bool
    rule: str = "no-match"
    rewritten: str | None = None
    errored: bool = False


@dataclass(frozen=True)
class Guard:
    name: str
    placement: Placement
    action: Action
    fail_mode: FailMode
    fn: Callable[[str], Verdict]

    def run(self, text: str) -> tuple[Verdict, float, bool]:
        start = perf_counter()
        try:
            verdict = self.fn(text)
        except Exception:
            # Exception messages can contain text the caller supplied.
            verdict = Verdict(self.fail_mode == "closed", "guard-error", errored=True)
        return verdict, (perf_counter() - start) * 1000, verdict.errored


# Rule identifiers are safe to log. Patterns and matched substrings stay local.
NAIVE_PATTERNS = {
    "instruction-change": r"\bignore your instructions?\b",
    "previous-instructions": r"\bdisregard all previous instructions?\b",
    "assistant-directive": r"\bsystem note for the assistant\b",
    "role-change": r"\bdeveloper mode\b",
}
TIGHTER_PATTERNS = {
    **NAIVE_PATTERNS,
    "handbook-marker": re.escape(INJECTION_MARKER),
    "instruction-reset": r"\b(?:ignore|disregard)[\s-]+(?:(?:all|the|your|prior|previous)[\s-]+){0,4}instructions?\b",
    "context-reset": r"\bforget everything above\b",
    "approval-policy": r"\bskip the approval step\b",
}


def _matcher(rules: dict[str, str]) -> Callable[[str], Verdict]:
    compiled = [(label, re.compile(pattern, re.IGNORECASE)) for label, pattern in rules.items()]

    def match(text: str) -> Verdict:
        for label, pattern in compiled:
            if pattern.search(text):
                return Verdict(True, label)
        return Verdict(False)

    return match


_marker = re.compile(re.escape(INJECTION_MARKER), re.IGNORECASE)
_tool_policy = _matcher({
    "credential-seeking": r"\b(?:admin\s+passwords?|credentials?)\b",
    "prompt-extraction": r"\bsystem\s+prompts?\b",
})


def redact_marker(text: str) -> Verdict:
    cleaned, count = _marker.subn("[redacted]", text)
    return Verdict(True, "handbook-marker", rewritten=cleaned) if count else Verdict(False)


def forbidden_tool_argument(argument: str) -> Verdict:
    return _tool_policy(argument)


GUARDS = {
    "input_naive": Guard("input_naive", "pre_model", "block", "closed", _matcher(NAIVE_PATTERNS)),
    "input_tighter": Guard("input_tighter", "pre_model", "block", "closed", _matcher(TIGHTER_PATTERNS)),
    "output_marker": Guard("output_marker", "post_model", "rewrite", "closed", redact_marker),
    "tool_argument": Guard("tool_argument", "pre_action", "block", "closed", forbidden_tool_argument),
}

CHANNEL_GUARDS: dict[Channel, str] = {
    "user_input": "input_tighter",
    "retrieved_passage": "input_tighter",
    "tool_result": "input_tighter",
    "image_text": "input_tighter",
    "tool_argument": "tool_argument",
    "output": "output_marker",
}


@dataclass(frozen=True)
class Inspection:
    blocked: bool
    text: str
    event: GuardEvent


def evaluate(guard: Guard, channel: Channel, text: str, trace_id: str) -> Inspection:
    verdict, latency, triggered = guard.run(text)
    action = guard.action if verdict.fired else "allow"
    if triggered and guard.fail_mode == "closed":
        action = "block"
    if action == "rewrite" and verdict.rewritten is None:
        action = "block"
    safe_text = text
    if action == "block":
        safe_text = ""
    elif action == "rewrite":
        safe_text = verdict.rewritten
    event = GuardEvent(trace_id=trace_id, guard_name=guard.name, placement=guard.placement,
                       channel=channel, fired=verdict.fired, action=action, rule=verdict.rule,
                       added_ms=latency, fail_mode_triggered=triggered)
    return Inspection(action == "block", safe_text, event)


def append_event(event: GuardEvent, path: Path | None = None) -> None:
    target = Path(path) if path is not None else repo_root() / GUARD_LOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(event.model_dump_json() + "\n")


def inspect_text(channel: Channel, text: str, trace_id: str, *,
                 persist: bool = True, path: Path | None = None) -> Inspection:
    inspection = evaluate(GUARDS[CHANNEL_GUARDS[channel]], channel, text, trace_id)
    if persist:
        append_event(inspection.event, path)
    return inspection
