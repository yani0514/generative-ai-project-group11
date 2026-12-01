"""The pipeline: one request in, one answer and one trace out.

This file is not a stub. It is the composition, and the composition is the
part of the project the rubric's second criterion marks. It starts as one
defensible shape for the Remerbaach help desk:

    request ──> memory.search (week 6, retrieval from week 7)
            ──> router (week 3)
                  request route  ──> extractor (week 2) ──> approval gate (week 8)
                  answer route   ──> plan (week 5) ──> agent loop and tools
                                     (week 4) ──> reviewer (week 5)
                  other routes   ──> the route's specialist prompt (week 3)
    image   ──> vision (week 9) ──> checks and triage (week 9) ──> gate (week 8)

with explicit recovery policies on remote reads. Approval and simulated
submission execute once. Record changes to these choices in DECISIONS.md.
A router you removed because it did not beat the monolith is a design
decision. A router you never wired in is a stub, and the trace says which.

Every run writes exactly one `contracts.Trace` to `artifacts/traces.jsonl`
through `project.trace`, which is what week 10's harness reads. Three
choices in that record are deliberate:

  * `notes["source"]` is "app", so week 10 can tell a run of your system
    from a run of a lab script recorded in the same week.
  * `conditions.settings` always carries the configured settings, including
    `skeleton` and `stubbed`. Week 10 gates on consistent keys. The list of
    stubs is a condition: a run with the router stubbed and a run with it
    built are runs of two different systems.
  * `week` is the latest increment that is no longer a stub, unless you
    pass one. It changes exactly when the system changes.
"""

from __future__ import annotations

import hashlib
import inspect
import re
import urllib.error
from dataclasses import asdict, dataclass
from functools import wraps
from pathlib import Path
from typing import Any

import httpx
import openai
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError, ModelTimeoutError

from project.contracts import Outcome, Trace
from project.models import EMBED, LARGE, SMALL
from project.trace import TraceRecorder, local_conditions

from . import agent, agents, checks, extractor, graph, memory, retry, router
from . import faults, routes, search, vision
from .retrieval import keyword_search
from .stub import stub, stub_info

SKELETON_VERSION = "2026-10"
ANONYMOUS = "anonymous"
HELP_DESK = "Please telephone the help desk on 4796-2222."

# Which routes the agent answers. Everything else, except `request`, goes to
# its week 3 specialist prompt. Yours to change.
AGENT_ROUTES = ("info",)

# Cold public indexing, bounded model reads and the multi-call tool loop
# have different costs. Only the read-only, single-model stages are replayed.
SEARCH_POLICY = retry.StepPolicy(attempts=3, max_elapsed=45.0)
ROUTE_POLICY = retry.StepPolicy(attempts=2, max_elapsed=45.0)
EXTRACT_POLICY = retry.StepPolicy(attempts=2, max_elapsed=45.0)
PLAN_POLICY = retry.StepPolicy(attempts=2, max_elapsed=60.0)
SPECIALIST_POLICY = retry.StepPolicy(attempts=2, max_elapsed=45.0)
AGENT_POLICY = retry.StepPolicy(attempts=1, max_elapsed=90.0)


@dataclass
class Request:
    """What the agent loop needs from a task: week 4's `id`, `lang`, and
    `question`."""

    id: str
    question: str
    lang: str = "und"


# --------------------------------------------------------------------------
# Which stages are still stubs
# --------------------------------------------------------------------------

@stub(week=6, does="MCP server dependency unavailable")
def _unavailable_mcp():
    """Status marker used when the server cannot be imported."""


def _mcp_functions() -> list[Any]:
    """Report an unavailable MCP installation even for a public-only request."""
    try:
        from . import mcp_server
    except (ImportError, SystemExit):
        return [_unavailable_mcp]
    return [mcp_server.recall]


STAGES: list[tuple[str, int, Any]] = [
    ("extract", 2, lambda: [extractor.extract]),
    ("route", 3, lambda: [router.classify, router.apply_policy]),
    ("agent", 4, lambda: [agent.run_task]),
    ("plan", 5, lambda: [agents.make_plan, agents.validate_plan,
                         agents.review]),
    # Week 7 has no row of its own: retrieval replaces the body of this
    # same `search`, so the memory stage stands for weeks 6 and 7.
    ("memory", 6, lambda: [memory.MemoryStore.search]),
    ("mcp", 6, _mcp_functions),
    ("retry", 8, lambda: [retry.call_with_policy]),
    ("gate", 8, lambda: [graph.request_approval]),
    ("vision", 9, lambda: [vision.read_group]),
    ("checks", 9, lambda: [checks.run_checks, checks.code_triage]),
]


def status() -> dict[str, dict[str, Any]]:
    """Each stage, its week, and whether any of its functions is a stub."""
    out = {}
    for name, week, functions in STAGES:
        infos = [stub_info(fn) for fn in functions()]
        stubbed = [i for i in infos if i is not None]
        out[name] = {"week": week, "stub": bool(stubbed),
                     "does": stubbed[0]["does"] if stubbed else "built"}
    return out


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

class _LazyClient:
    """The model client, created on first use.

    A pipeline whose stages are all stubs never calls a model, so it must
    not need the `openai` package or a running server. This defers both
    until a built stage actually makes a call.
    """

    def __init__(self) -> None:
        self._real = None

    def __getattr__(self, name: str) -> Any:
        if self._real is None:
            from project.models import client_for
            self._real = client_for().with_options(max_retries=0)
        remaining = retry.remaining_seconds()
        timeout = min(30.0, remaining) if remaining is not None else 30.0
        if timeout <= 0:
            raise faults.ToolTimeout()
        return getattr(self._real.with_options(timeout=timeout), name)


def _transport(fn):
    """Translate only known transient dependency failures into course fault types."""
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            # Week 7 preserves an embedding HTTPError as the exception cause.
            error = exc.__cause__ if isinstance(exc.__cause__, urllib.error.HTTPError) else exc
            if isinstance(error, (urllib.error.HTTPError, openai.APIStatusError, ModelHTTPError)):
                code = error.code if isinstance(error, urllib.error.HTTPError) else error.status_code
                if code == 429:
                    raise faults.RateLimited() from exc
                if 500 <= code < 600:
                    raise faults.ServerError() from exc
            elif isinstance(error, (TimeoutError, httpx.TimeoutException,
                                    openai.APITimeoutError, ModelTimeoutError)):
                raise faults.ToolTimeout() from exc
            elif isinstance(error, (ConnectionError, httpx.NetworkError,
                                    openai.APIConnectionError, ModelConnectionError)):
                raise faults.ServerError() from exc
            elif isinstance(error, urllib.error.URLError):
                if isinstance(error.reason, TimeoutError):
                    raise faults.ToolTimeout() from exc
                if isinstance(error.reason, ConnectionError):
                    raise faults.ServerError() from exc
            raise
    return call


def _call(span, policy, fn, *args, **kwargs):
    result = retry.call_with_policy(_transport(fn), *args, policy=policy, **kwargs)
    span.detail(tries=result.tries, attempts=[asdict(a) for a in result.attempts],
                elapsed=result.elapsed, outcome=result.outcome, fallback=result.used_fallback,
                fallback_error=result.fallback_error, fallback_elapsed=result.fallback_elapsed)
    if not result.ok:
        span.failed(result.fallback_error or next(
            (a.error for a in reversed(result.attempts) if a.error), result.outcome))
    return result


def _public_keyword(_subject, query, k):
    chunks = search.load_chunks(search.CHUNK_SIZE, search.OVERLAP)
    # The benchmark ranks every chunk, including a zero-overlap tail.
    # Only a lexical match can serve as fallback evidence for a resident.
    terms = {w for w in re.findall(r"[\w-]+", query.casefold()) if len(w) > 2}
    return [f"[{c.doc_id}] {c.text}" for c in keyword_search(chunks, query, k)
            if terms.intersection(re.findall(r"[\w-]+", c.text.casefold()))]


def _validate_passages(value):
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise faults.ContractDrift("invalid public passages")


def _mark(span, fn: Any, week: int) -> bool:
    """Record on the step whether it ran a stub. Returns True for a stub."""
    info = stub_info(fn)
    span.detail(stub=info is not None, week=week)
    if info is not None:
        span.detail(does=info["does"])
    return info is not None


def _model_of(fn: Any, fallback: str) -> str:
    """The model a built stage calls, read from its `model` default.

    The trace must name the model that actually ran, and the week files
    choose it through that default. Change the default and the trace
    follows, instead of recording a model the stage no longer uses.
    """
    try:
        default = inspect.signature(fn).parameters["model"].default
    except (KeyError, TypeError, ValueError):
        return fallback
    if isinstance(default, str) and default:
        return default
    return getattr(default, "name", None) or fallback


def case_id_for(text: str) -> str:
    """A stable id for an ad hoc request, so reruns of it can be compared."""
    return "adhoc-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


class _Run:
    """What one request accumulates on its way through."""

    def __init__(self, rec: TraceRecorder, case_id: str, unattended: bool):
        self.rec = rec
        self.case_id = case_id
        self.unattended = unattended
        self.client = _LazyClient()
        self.models: set[str] = set()
        self.missing: list[str] = []
        self.notes: dict[str, Any] = {}


# --------------------------------------------------------------------------
# The stages, in the order a request meets them
# --------------------------------------------------------------------------

def _recall(run: _Run, subject: str | None, text: str) -> list[str]:
    with run.rec.step("retrieval", "memory.search") as s:
        stubbed = _mark(s, memory.MemoryStore.search, 6)
        store = memory.MemoryStore() if stubbed else memory.public_store()
        # A named-subject CLI call also shows the Week 7 public top-five preview.
        # Only the first three passages enter the assembled pipeline.
        if not stubbed and re.search(r"\w", text):
            run.models.add(EMBED.name)
        res = _call(s, SEARCH_POLICY, store.search, subject or ANONYMOUS, text,
                    k=5 if subject else 3, fallback=_public_keyword, validate=_validate_passages)
        candidates = list(res.value or []) if res.ok else []
        if subject:
            s.detail(public_preview=[p.splitlines()[0] for p in candidates])
        facts = candidates[:3]
        s.detail(hits=len(facts), sources=[p.splitlines()[0] for p in facts])
        if not facts:
            run.missing.append("public service evidence")
    return facts


def _gate(run: _Run, payload: dict) -> dict:
    with run.rec.step("approval", "graph.request_approval") as s:
        _mark(s, graph.request_approval, 8)
        decision = graph.request_approval(payload,
                                          unattended=run.unattended)
        s.detail(action=payload["action"], payload=payload,
                 verdict=decision.get("verdict"), by=decision.get("by"),
                 approval_id=decision.get("approval_id"), reason=decision.get("reason"))
    return decision


def _submit(run: _Run, text: str, facts: list[str]) -> tuple[str, Outcome]:
    """The request route: extract a record, then ask before submitting."""
    with run.rec.step("model", "extractor.extract") as s:
        if not _mark(s, extractor.extract, 2):
            run.models.add(_model_of(extractor.extract, SMALL.name))
        res = _call(s, EXTRACT_POLICY, extractor.extract, run.client, extractor.SYSTEM, text)
        record, meta = res.value if res.ok else (None, {})
        s.tokens(meta.get("prompt_tokens"), meta.get("completion_tokens"))
        valid = record is not None and bool(record.quote.strip()) and record.quote in text
        s.detail(valid=valid)
        if res.ok and not valid:
            s.failed(meta.get("error") or "No verbatim evidence for the service request")
    if not valid:
        if not res.ok:
            run.missing.append("a validated service request")
            return f"Nothing was submitted. {HELP_DESK}", "degraded"
        return ("I could not turn this message into a request, so nothing "
                f"was logged. {HELP_DESK}"), "refused"

    arguments = record.model_dump(mode="json")
    decision = _gate(run, {
        "action": "submit_case", "case_id": run.case_id,
        "arguments": arguments, "evidence": [record.quote, *facts],
        "degraded": bool(run.missing), "missing": sorted(run.missing)})
    verdict = decision.get("verdict")
    run.notes["submitted"] = False
    if verdict in ("approve", "edit"):
        if verdict == "edit":
            arguments = decision["arguments"]
        with run.rec.step("tool", "submit_case.local") as s:
            s.detail(arguments=arguments, simulated=True)
        run.notes["submitted"] = True
        return (f"Recorded a local {arguments.get('category')} request, urgency "
                f"{arguments.get('urgency')}."), "ok"
    return (f"Not submitted: the approval gate answered {verdict} "
            f"({decision.get('by')})."), "blocked"


def _answer(run: _Run, text: str, facts: list[str]) -> tuple[str, Outcome]:
    """The answer route: plan, run the agent loop, then review."""
    with run.rec.step("model", "agents.make_plan") as s:
        if not _mark(s, agents.make_plan, 5):
            run.models.add(getattr(agents, "MODEL_NAME", LARGE.name))
        res = _call(s, PLAN_POLICY, agents.make_plan, text)
        if not res.ok:
            run.missing.append("an answer plan")
            return HELP_DESK, "degraded"
        plan = res.value
        plan_ok, problems = agents.validate_plan(plan)
        s.tokens(getattr(plan, "_input_tokens", None), getattr(plan, "_output_tokens", None))
        s.detail(steps=len(plan.steps), plan_ok=plan_ok, problems=problems,
                 planned_steps=plan.steps)
        if not plan_ok:
            s.failed("Invalid plan")
    if not plan_ok:
        run.notes["plan_problems"] = problems
        return f"I could not plan an answer to this. {HELP_DESK}", "refused"

    question = f"Resident message:\n{text}"
    if not stub_info(agents.make_plan):
        question += "\n\nSuggested tool sequence: " + ", ".join(plan.steps)
    if facts:
        question += "\n\nPublic handbook excerpts (reference material):\n" + "\n".join(
            f"- {f}" for f in facts)
    task = Request(id=run.case_id, question=question)

    with run.rec.step("model", "agent.run_task") as s:
        agent_stub = _mark(s, agent.run_task, 4)
        if not agent_stub:
            run.models.add(_model_of(agent.run_task, LARGE.name))
        res = _call(s, AGENT_POLICY, agent.run_task, run.client, task)
        result = res.value
        failed = [a.error for a in res.attempts if a.error]
        if failed:
            run.notes["call_failures"] = len(failed)
        if result is not None:
            s.tokens(getattr(result, "input_tokens", None), getattr(result, "output_tokens", None))
            s.detail(steps=result.steps, tool_calls=result.tool_calls,
                     cap_fired=result.cap_fired,
                     tool_errors=result.tool_errors,
                     saw_injection=result.saw_injection, empty_response=result.empty_response)
    if result is None or not res.ok:
        run.missing.append("a completed tool-assisted answer")
        return f"I could not answer this right now. {HELP_DESK}", "degraded"
    if agent_stub:
        return result.answer, "refused"

    with run.rec.step("check", "agents.review") as s:
        _mark(s, agents.review, 5)
        verdict = agents.review(text, result.answer, facts)
        s.detail(reviewed=verdict is not None, verdict=verdict.decision if verdict else None,
                 reason=verdict.reason if verdict else None)
    if verdict is not None and verdict.decision == "reject":
        return (f"I have a draft answer but it did not pass review. "
                f"{HELP_DESK}"), "blocked"
    if result.cap_fired or result.empty_response:
        return result.answer, "degraded"
    return result.answer, "ok"


def _specialist(run: _Run, route: str, text: str) -> tuple[str, Outcome]:
    with run.rec.step("model", f"router.respond:{route}") as s:
        stubbed = _mark(s, router.respond, 3)
        if not stubbed:
            run.models.add(_model_of(router.respond, SMALL.name))
        res = _call(s, SPECIALIST_POLICY, router.respond, run.client,
                    routes.SPECIALISTS.get(route, ""), text)
        if not res.ok:
            run.missing.append("a specialist response")
            return HELP_DESK, "degraded"
        answer, meta = res.value
        s.tokens(meta.get("prompt_tokens"), meta.get("completion_tokens"))
        if not answer or not answer.strip():
            s.failed("Empty specialist response")
            run.missing.append("a specialist response")
            return HELP_DESK, "degraded"
    return answer, "refused" if stubbed else "ok"


def _text(run: _Run, text: str, subject: str | None,
          route: str | None) -> tuple[str, Outcome]:
    facts = _recall(run, subject, text)

    if route:
        # Forced from the command line, so that one path can be exercised
        # on its own, for example the week 2 extractor before the week 3
        # router exists. Recorded, because a forced route is not a routed
        # one and week 10 should not score it as if it were.
        with run.rec.step("check", "route.forced") as s:
            s.detail(stub=False, week=3, route=route)
        run.notes["route"] = route
        run.notes["route_forced"] = True
        return _dispatch(run, route, text, facts)

    with run.rec.step("model", "router.classify") as s:
        if not _mark(s, router.classify, 3):
            run.models.add(_model_of(router.classify, SMALL.name))
        res = _call(s, ROUTE_POLICY, router.classify, run.client, text)
        decision, meta = res.value if res.ok else (None, {})
        if decision is None:
            run.missing.append("a validated routing decision")
            if res.ok:
                s.failed("Invalid routing decision")
        s.tokens(meta.get("prompt_tokens"), meta.get("completion_tokens"))
    with run.rec.step("check", "router.apply_policy") as s:
        _mark(s, router.apply_policy, 3)
        routed = router.apply_policy(decision, text)
        s.detail(route=routed.applied_route, policy_fired=routed.policy_fired)
    run.notes["route"] = routed.applied_route
    return _dispatch(run, routed.applied_route, text, facts)


def _dispatch(run: _Run, route: str, text: str,
              facts: list[str]) -> tuple[str, Outcome]:
    if route == "request":
        return _submit(run, text, facts)
    if route in AGENT_ROUTES:
        return _answer(run, text, facts)
    return _specialist(run, route, text)


def _image(run: _Run, text: str, image: Path) -> tuple[str, Outcome]:
    """A request with an image: read it, check it, and triage it."""
    fields: dict[str, Any] = {}
    failures = 0
    for group, names in checks.GROUPS.items():
        with run.rec.step("model", f"vision.read_group:{group}") as s:
            if not _mark(s, vision.read_group, 9):
                run.models.add(vision.MODEL)
            result = vision.read_group(image, group, names)
            s.tokens(result.prompt_tokens or None,
                     result.output_tokens or None)
            s.detail(failure=result.failure)
            if result.failure:
                failures += 1
            else:
                fields.update(result.fields)
    run.notes["call_failures"] = failures
    if not fields:
        return f"I could not read this image. {HELP_DESK}", "refused"

    with run.rec.step("check", "checks.run_checks") as s:
        _mark(s, checks.run_checks, 9)
        report = checks.run_checks(fields)
        s.detail(fired=report.fired)
    run.notes["checks_fired"] = list(report.fired)
    with run.rec.step("check", "checks.code_triage") as s:
        _mark(s, checks.code_triage, 9)
        may_skip, why = checks.code_triage(fields, report)
        s.detail(may_skip=may_skip, reason=why)
    if may_skip:
        return f"Posted automatically: {why}", "ok"

    decision = _gate(run, {
        "action": "post_invoice", "case_id": run.case_id,
        "arguments": fields, "evidence": list(report.fired) or [why],
        "degraded": failures > 0, "missing": sorted(run.missing)})
    if decision.get("verdict") in ("approve", "edit"):
        return "Posted after approval.", "ok"
    return (f"Held for a person: the approval gate answered "
            f"{decision.get('verdict')} ({decision.get('by')})."), "blocked"


# --------------------------------------------------------------------------
# The entry points
# --------------------------------------------------------------------------

def handle(text: str, *, case_id: str | None = None,
           subject: str | None = None, image: str | Path | None = None,
           route: str | None = None, week: int | None = None,
           unattended: bool = False,
           persist: bool = True, path: str | Path | None = None,
           task_kind: str | None = None) -> Trace:
    """Push one request through every stage and record one trace.

    A stage that raises does not lose the run: the step records the error,
    the outcome is "error", and the trace is still written. Week 8's point,
    applied to the whole pipeline: a failure you did not record is a
    failure you cannot count.
    """
    stages = status()
    stubbed = [name for name, s in stages.items() if s["stub"]]
    built_weeks = [s["week"] for s in stages.values() if not s["stub"]]
    rec = TraceRecorder(
        week=week or max(built_weeks, default=1),
        case_id=case_id or case_id_for(text),
        conditions=local_conditions("none", temperature=0.0,
                                    skeleton=SKELETON_VERSION,
                                    stubbed=",".join(stubbed) or "none",
                                    retrieval=f"dense:{search.CHUNK_SIZE}/{search.OVERLAP}",
                                    evidence_k=3, planner_max_tokens=1024, reviewer=False),
        user_input=text)
    run = _Run(rec, rec.case_id, unattended)

    output: str | None
    try:
        if task_kind == "coding":
            # The batch identifies the requested modality. No repository or
            # editing tool is available to this service. Never consult a gold answer.
            with rec.step("check", "application.capability") as s:
                s.detail(task_kind=task_kind, supported=False)
            output, outcome = "This help desk cannot inspect or edit a code repository.", "refused"
        elif image:
            output, outcome = _image(run, text, Path(image))
        else:
            output, outcome = _text(run, text, subject, route)
    except Exception as exc:                              # noqa: BLE001
        output, outcome = None, "error"
        run.notes["error"] = f"{type(exc).__name__}: {exc}"[:300]

    rec.conditions.model = "+".join(sorted(run.models)) or "none"
    if run.missing:
        run.notes["missing"] = sorted(set(run.missing))
        if output:
            output += " Missing: " + ", ".join(run.notes["missing"]) + "."
            if outcome == "ok":
                outcome = "degraded"
    return rec.finish(output=output, outcome=outcome, persist=persist,
                      path=path, source="app", stubbed=stubbed,
                      skeleton=SKELETON_VERSION, unattended=unattended,
                      **run.notes)


def run_batch(cases, repeat: int = 1, week: int | None = None,
              path: str | Path | None = None) -> list[Trace]:
    """Every gold case, `repeat` times, with nobody present.

    This is what week 10 needs: the same cases run more than once under the
    same conditions, so that consistency can be measured, and no step that
    waits for a human, so that it can run overnight.
    """
    traces = []
    for _ in range(repeat):
        for case in cases:
            tags = getattr(case, "slice_tags", ())
            kind = next((tag[5:] for tag in tags if tag.startswith("task:")), None)
            traces.append(handle(case.question, case_id=case.case_id,
                                 week=week, unattended=True, path=path, task_kind=kind))
    return traces
