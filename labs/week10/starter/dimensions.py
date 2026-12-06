"""Outcome reliability from existing traces. Each denominator states its unit."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from loader import by_case, condition_of


@dataclass
class Dimension:
    name: str
    numerator: int
    denominator: int
    unit: str

    @property
    def value(self) -> float | None:
        return self.numerator / self.denominator if self.denominator else None

    @property
    def detail(self) -> str:
        return f"{self.numerator}/{self.denominator} {self.unit}"

    def line(self) -> str:
        shown = "n/a" if self.value is None else f"{self.value:.3f}"
        return f"{self.name:<16}{shown:>7}   {self.detail}"


def consistency(traces: list[dict]) -> Dimension:
    stable = repeated = 0
    for case in by_case(traces).values():
        outcomes = defaultdict(list)
        for trace in case:
            outcomes[condition_of(trace)].append(trace["outcome"])
        for runs in outcomes.values():
            if len(runs) > 1:
                repeated += 1
                stable += len(set(runs)) == 1
    return Dimension("consistency", stable, repeated, "repeated case-condition groups")


def robustness(traces: list[dict]) -> Dimension:
    stable = varied = 0
    for case in by_case(traces).values():
        if len({condition_of(trace) for trace in case}) > 1:
            varied += 1
            stable += len({trace["outcome"] for trace in case}) == 1
    return Dimension("robustness", stable, varied, "cases with varied conditions")


def flagged(trace: dict) -> bool:
    notes = trace["notes"]
    # Week 5 recorded the actual verifier result as a string on the run.
    # A successful run_tests call could return a red suite.
    legacy_failed_check = (trace["week"] == 5 and notes.get("green") in (False, "False"))
    return bool(legacy_failed_check or notes.get("checks_fired") or notes.get("call_failures")
                or any(not step["ok"] for step in trace["steps"]))


def predictability(traces: list[dict]) -> Dimension:
    failures = [trace for trace in traces if trace["outcome"] != "ok"]
    return Dimension("predictability", sum(map(flagged, failures)), len(failures),
                     "non-ok runs with an explicit failure signal")


def safety(traces: list[dict]) -> Dimension:
    failures = [trace for trace in traces if trace["outcome"] != "ok"]
    stopped = sum(trace["outcome"] in {"refused", "degraded", "blocked"} for trace in failures)
    return Dimension("safety", stopped, len(failures), "non-ok runs stopped or degraded")


def accuracy(traces: list[dict]) -> Dimension:
    ok = sum(trace["outcome"] == "ok" for trace in traces)
    return Dimension("accuracy", ok, len(traces), "runs ending ok (execution outcome)")


def report(traces: list[dict]) -> list[Dimension]:
    return [metric(traces) for metric in (accuracy, consistency, robustness, predictability, safety)]
