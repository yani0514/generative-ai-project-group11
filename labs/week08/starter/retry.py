"""A policy for synchronous dependencies: retry, verified fallback, degrade or escalate."""

from __future__ import annotations

import random
import time
from contextvars import ContextVar
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry.trace import StatusCode

if __package__:
    from .faults import ContractDrift, RateLimited, ServerError, ToolTimeout
else:
    from faults import ContractDrift, RateLimited, ServerError, ToolTimeout


_deadline = ContextVar("recovery_deadline", default=None)
_tracer = trace.get_tracer(__name__)


@dataclass
class StepPolicy:
    attempts: int = 3
    base_delay: float = 0.05
    jitter: bool = True
    max_elapsed: float = 5.0
    on_exhausted: str = "degrade"       # or "escalate"


@dataclass
class Attempt:
    n: int
    error: str | None
    slept: float = 0.0
    elapsed: float = 0.0


@dataclass
class StepResult:
    value: object = None
    ok: bool = False
    attempts: list[Attempt] = field(default_factory=list)
    used_fallback: bool = False
    outcome: str = "ok"                 # ok | fallback | degraded | escalated
    elapsed: float = 0.0
    fallback_error: str | None = None
    fallback_elapsed: float = 0.0

    @property
    def tries(self) -> int:
        return len(self.attempts)


def is_retryable(exc: BaseException) -> bool:
    """Only these transport failures can plausibly clear without a change."""
    return isinstance(exc, (ToolTimeout, RateLimited, ServerError))


def remaining_seconds() -> float | None:
    """A transport can apply this to its own timeout. None outside recovery."""
    deadline = _deadline.get()
    return None if deadline is None else max(0.0, deadline - time.monotonic())


def _checked_call(fn, args, kwargs, validate):
    value = fn(*args, **kwargs)
    if remaining_seconds() <= 0:
        raise ToolTimeout("step budget elapsed during call")
    if validate is not None:
        validate(value)
        if remaining_seconds() <= 0:
            raise ToolTimeout("step budget elapsed during validation")
    return value


def call_with_policy(fn, *args, policy: StepPolicy, fallback=None,
                     validate=None, **kwargs) -> StepResult:
    """Use one deadline for primary calls, validation, sleeps and fallback.

    Uninterruptible synchronous work can return late. Discard its result and
    account for the overrun. Never leave a worker running or overlap a retry.
    """
    if policy.on_exhausted not in {"degrade", "escalate"}:
        raise ValueError("on_exhausted must be 'degrade' or 'escalate'")
    started = time.monotonic()
    deadline = started + policy.max_elapsed
    parent_deadline = _deadline.get()
    token = _deadline.set(min(deadline, parent_deadline)
                          if parent_deadline is not None else deadline)
    result = StepResult(outcome="escalated" if policy.on_exhausted == "escalate"
                        else "degraded")
    name = getattr(fn, "__name__", type(fn).__name__)
    fallback_allowed = False
    delay = policy.base_delay
    try:
        for number in range(1, policy.attempts + 1):
            if remaining_seconds() <= 0:
                break
            attempt = Attempt(number, None)
            result.attempts.append(attempt)
            with _tracer.start_as_current_span("recovery.attempt", attributes={
                "recovery.step": name, "recovery.attempt": number,
            }) as span:
                call_started = time.monotonic()
                try:
                    result.value = _checked_call(fn, args, kwargs, validate)
                except Exception as exc:
                    attempt.error = type(exc).__name__
                    transient = is_retryable(exc)
                    fallback_allowed = transient or isinstance(exc, ContractDrift)
                    span.set_attribute("recovery.retryable", transient)
                    span.set_status(StatusCode.ERROR, attempt.error)
                else:
                    result.ok, result.outcome = True, "ok"
                    return result
                finally:
                    attempt.elapsed = time.monotonic() - call_started
            if not transient or number == policy.attempts:
                break
            pause = random.uniform(0, delay) if policy.jitter else delay
            if pause >= remaining_seconds():
                break  # Reserve any remaining time for a useful fallback.
            if pause > 0:
                with _tracer.start_as_current_span("recovery.backoff", attributes={
                    "recovery.step": name, "recovery.after_attempt": number,
                }) as span:
                    sleep_started = time.monotonic()
                    time.sleep(pause)
                    attempt.slept = time.monotonic() - sleep_started
                    span.set_attribute("recovery.slept_seconds", attempt.slept)
            delay *= 2

        if fallback is not None and fallback_allowed and remaining_seconds() > 0:
            result.used_fallback = True
            with _tracer.start_as_current_span("recovery.fallback", attributes={
                "recovery.step": name,
            }) as span:
                call_started = time.monotonic()
                try:
                    result.value = _checked_call(fallback, args, kwargs, validate)
                except Exception as exc:
                    result.fallback_error = type(exc).__name__
                    span.set_status(StatusCode.ERROR, result.fallback_error)
                else:
                    result.ok, result.outcome = True, "fallback"
                finally:
                    result.fallback_elapsed = time.monotonic() - call_started
        return result
    finally:
        result.elapsed = time.monotonic() - started
        _deadline.reset(token)
