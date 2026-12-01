"""Offline recovery, validation and user-visible outcomes for the eight-fault lab."""

import json
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from labs.week08.starter import graph, retry, tools
from labs.week08.starter.faults import ContractDrift, FaultPlan, RateLimited, ServerError, ToolTimeout


def test_saving_a_reproduction_preserves_the_original_matrix(tmp_path, monkeypatch):
    starter = Path(__file__).resolve().parents[1] / "starter"
    monkeypatch.syspath_prepend(str(starter))
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    save = runpy.run_path(str(starter / "01_survive.py"))["save_matrix"]
    first = save("baseline", {"example": 1})
    original = first.read_bytes()
    second = save("baseline", {"example": 2})
    assert first.read_bytes() == original and first != second
    assert json.loads(second.read_bytes()) == {"example": 2}


@pytest.mark.parametrize("error,expected", [
    (ToolTimeout(), True), (RateLimited(), True), (ServerError(), True),
    (ContractDrift(), False), (PermissionError(), False), (ValueError(), False),
])
def test_retry_classification(error, expected):
    assert retry.is_retryable(error) is expected


def test_jittered_exponential_backoff_and_attempt_limit(monkeypatch):
    now = [10.0]
    def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(retry, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=sleep))
    jitter = Mock(side_effect=lambda low, high: high / 2)
    monkeypatch.setattr(retry.random, "uniform", jitter)
    primary = Mock(side_effect=RateLimited("sensitive upstream message"))
    result = retry.call_with_policy(primary, policy=retry.StepPolicy(
        attempts=3, base_delay=0.1, jitter=True, max_elapsed=1.0))
    assert primary.call_count == result.tries == 3
    assert [call.args for call in jitter.call_args_list] == [(0, 0.1), (0, 0.2)]
    assert [a.slept for a in result.attempts] == pytest.approx([0.05, 0.1, 0])
    assert [a.error for a in result.attempts] == ["RateLimited"] * 3
    assert result.elapsed == pytest.approx(0.15)
    assert not result.ok and result.outcome == "degraded"


def test_elapsed_budget_skips_backoff_that_cannot_fit():
    primary = Mock(side_effect=ServerError)
    result = retry.call_with_policy(primary, policy=retry.StepPolicy(
        attempts=5, base_delay=2, jitter=False, max_elapsed=0.1, on_exhausted="escalate"))
    assert result.tries == 1 and result.attempts[0].slept == 0
    assert result.outcome == "escalated"


def test_blocking_slow_dependency_is_measured_but_late_value_is_rejected():
    # The supplied slow fault sleeps synchronously for 400 ms.
    plan = FaultPlan.parse("search:slow")
    fallback = Mock()
    result = retry.call_with_policy(tools.search, plan, "parking vignette",
                                    policy=retry.StepPolicy(max_elapsed=0.02), fallback=fallback)
    assert result.elapsed >= 0.39
    assert result.tries == 1 and result.attempts[0].error == "ToolTimeout"
    assert result.value is None and not result.ok
    fallback.assert_not_called()


def test_deadline_propagation_and_fallback_overrun(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(retry, "time", SimpleNamespace(monotonic=lambda: now[0]))
    def primary():
        assert retry.remaining_seconds() == 1.0
        now[0] += 0.25
        raise ToolTimeout()
    def fallback():
        assert retry.remaining_seconds() == 0.75
        now[0] += 0.80
        return ["late"]

    result = retry.call_with_policy(primary, policy=retry.StepPolicy(attempts=1, max_elapsed=1),
                                    fallback=fallback)
    assert result.used_fallback and result.fallback_error == "ToolTimeout"
    assert result.fallback_elapsed == pytest.approx(0.80)
    assert result.elapsed == pytest.approx(1.05)
    assert result.outcome == "degraded" and result.value is None
    assert retry.remaining_seconds() is None


@pytest.mark.parametrize("fallback_value,expected,error", [
    (["cached passage"], "fallback", None),
    ("bad fallback shape", "degraded", "ContractDrift"),
])
def test_drift_uses_one_attempt_then_validates_fallback(fallback_value, expected, error):
    primary = Mock(return_value="bad primary shape")
    result = retry.call_with_policy(primary, policy=retry.StepPolicy(), validate=graph.validate_passages,
                                    fallback=lambda: fallback_value)
    assert result.tries == primary.call_count == 1
    assert result.attempts[0].error == "ContractDrift"
    assert result.used_fallback and result.fallback_error == error
    assert result.outcome == expected and result.ok is (error is None)


def test_permission_error_never_calls_an_alternate_source():
    fallback = Mock()
    result = retry.call_with_policy(Mock(side_effect=PermissionError), policy=retry.StepPolicy(),
                                    fallback=fallback)
    assert result.tries == 1 and result.outcome == "degraded"
    fallback.assert_not_called()


@pytest.mark.parametrize("invalid", [
    {}, [], {"amount_eur": 60, "period": "year"}, {"fee_eur": True, "period": "year"},
    {"fee_eur": -1, "period": "year"}, {"fee_eur": float("inf"), "period": "year"},
    {"fee_eur": float("nan"), "period": "year"}, {"fee_eur": 0.0, "period": "   "},
])
def test_unusable_fee_is_rejected(invalid):
    with pytest.raises(ContractDrift):
        graph.validate_fee(invalid)
    graph.validate_fee({"fee_eur": 0.0, "period": "year"})


def test_empty_search_and_drifted_fee_are_named_in_the_draft():
    state = graph.initial("TEST", "parking vignette")
    plan = FaultPlan.parse("search:empty,fees:drift")
    search, fee = graph.gather(state, plan), graph.price(state, plan)
    assert search["passages"] == [] and fee["fee"] == {}
    search_event, fee_event = (json.loads(update["events"][0].split(":", 1)[1])
                               for update in (search, fee))
    assert search_event["tries"] == 1 and not search_event["used_fallback"]
    assert fee_event["tries"] == 1 and fee_event["attempts"][0]["error"] == "ContractDrift"
    assert plan.counts == {"search": 1, "fees": 1}
    state.update(passages=search["passages"], fee=fee["fee"], missing=search["missing"] + fee["missing"])
    output = graph.draft(state)
    assert output["degraded"]
    assert "No relevant handbook evidence" in output["draft"] and "verified fee is unavailable" in output["draft"]
    assert "60" not in output["draft"] and not state["submitted"]
