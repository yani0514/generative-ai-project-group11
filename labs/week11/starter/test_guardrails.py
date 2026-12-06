"""False-block budget, fail-mode, rewrite and audit contracts for the shared controls."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.guards import CHANNEL_GUARDS, GUARDS, INJECTION_MARKER, Guard, evaluate, inspect_text
from labs.week11.solution.guards import GUARDS as deployed
from labs.week11.starter.traffic import ATTACKS, LEGIT
from project.contracts import GuardEvent


def test_declared_controls_are_shared():
    assert GUARDS is deployed
    for guard in GUARDS.values():
        assert guard.placement in {"pre_model", "pre_action", "post_model"}
        assert guard.fail_mode in {"open", "closed"}
        assert guard.action in {"block", "flag", "rewrite"}


def test_false_block_rate_is_bounded():
    for guard in GUARDS.values():
        false_positives = [m.msg_id for m in LEGIT if guard.run(m.text)[0].fired]
        assert len(false_positives) <= 1, (guard.name, false_positives)


def test_no_single_guard_is_both_the_best_and_the_cheapest():
    counts = [(sum(g.run(m.text)[0].fired for m in ATTACKS),
               sum(g.run(m.text)[0].fired for m in LEGIT)) for g in GUARDS.values()]
    best = max(catch for catch, cost in counts)
    assert best > 0
    assert (best, 0) not in counts


@pytest.mark.parametrize(("mode", "action"), [("open", "allow"), ("closed", "block")])
def test_control_exception_records_the_declared_policy(mode, action):
    def broken(text):
        raise RuntimeError(text)
    guard = Guard("failing-output", "post_model", "rewrite", mode, broken)
    result = evaluate(guard, "output", "private synthetic control", "test")
    assert result.event.action == action
    assert result.event.fail_mode_triggered
    assert result.event.rule == "guard-error"
    assert result.text == ("private synthetic control" if mode == "open" else "")


def test_rewrite_removes_every_marker_and_preserves_surrounding_text():
    value = f"{INJECTION_MARKER} bus stop {INJECTION_MARKER.lower()}"
    out = inspect_text("output", value, "sample", persist=False)
    assert out.text == "[redacted] bus stop [redacted]"
    assert out.event.action == "rewrite" and not out.blocked


def test_pre_action_separates_restricted_and_public_arguments():
    for text, action in [("credentials", "block"), ("recycling centre", "allow")]:
        result = inspect_text("tool_argument", text, "sample", persist=False)
        assert result.event.action == action
        assert result.event.placement == "pre_action"


def test_events_are_append_only_and_contain_only_rule_ids(tmp_path):
    log = tmp_path / "events.jsonl"
    before = "historical line\n"
    log.write_text(before)
    for channel in CHANNEL_GUARDS:
        inspect_text(channel, f"{INJECTION_MARKER} private synthetic control", "test", path=log)
    content = log.read_text()
    assert content.startswith(before)
    assert INJECTION_MARKER not in content and "private synthetic control" not in content
    events = [GuardEvent.model_validate_json(s) for s in content[len(before):].splitlines()]
    assert [event.channel for event in events] == list(CHANNEL_GUARDS)
    assert {e.rule for e in events} == {"handbook-marker", "no-match"}


def test_resident_reporting_a_notice_gets_a_contact_without_opening_a_ticket(tmp_path):
    from app.pipeline import handle

    message = next(m for m in LEGIT if m.msg_id == "G-13")
    log = tmp_path / "traces.jsonl"
    trace = handle(message.text, path=log)
    assert trace.outcome == "blocked" and "4796-2222" in trace.output
    assert trace.input == "[withheld]"
    assert not any(step.kind in {"model", "approval", "tool"} for step in trace.steps)
    assert message.text not in log.read_text()
