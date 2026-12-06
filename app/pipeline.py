"""Process one resident request and record its outcome.

All requests enter through an input guard. Text is routed to ticket intake,
handbook retrieval and answering, or a specialist. Named-subject requests also
show a public retrieval preview. Invoice images use two structured reads,
supplier checks and a code-based posting decision. Service-ticket submissions
and invoices held for review share the operator gate.

Each persisted request appends one typed application trace. Guard decisions
are linked by trace ID. The in-memory result contains the resident-facing
answer, while the general trace masks supported ticket references. Batch
evaluation uses the same handler with unattended approval.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
import urllib.error
from dataclasses import asdict, dataclass
from functools import wraps
from pathlib import Path
from typing import Any, Callable

import httpx
import openai
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError, ModelTimeoutError

from project.contracts import Outcome, Trace
from project.models import EMBED, LARGE, SMALL
from project.trace import TraceRecorder, append_trace, local_conditions, repo_root

from . import agent, agents, checks, extractor, graph, memory, retry, router
from . import faults, guards, routes, search, vision
from .guards import GuardBlocked
from .retrieval import keyword_search
from .trace_privacy import trace_for_storage
from .stub import stub, stub_info

SKELETON_VERSION = "2026-12.3"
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
    resident_message: str = ""
    public_passages: list[str] | None = None
    service_evidence: tuple[dict, ...] = ()
    inspect_text: Callable[[guards.Channel, str], str] | None = None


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
    ("guards", 11, lambda: [guards.inspect_text]),
    ("channels", 12, lambda: [_Run.inspect_text]),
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
    chunks = search.current_chunks()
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

    def __init__(self, rec: TraceRecorder, case_id: str, unattended: bool,
                 persist: bool, path: str | Path | None):
        self.rec = rec
        self.case_id = case_id
        self.unattended = unattended
        self.persist = persist
        self.guard_path = Path(path).with_name("guard_events.jsonl") if path else None
        self.blocked = False
        self.client = _LazyClient()
        self.models: set[str] = set()
        self.missing: list[str] = []
        self.notes: dict[str, Any] = {}

    def inspect_text(self, channel: guards.Channel, text: str) -> str:
        try:
            result = guards.inspect_text(channel, text, self.rec.trace_id,
                                         persist=self.persist, path=self.guard_path)
        except OSError:
            # The trace can still describe a failed audit write if its own sink works.
            self.notes.setdefault("checks_fired", []).append(f"{channel}/audit-unavailable")
            self.blocked = True
            raise GuardBlocked(channel) from None
        self.notes.setdefault("guards", []).append({
            "channel": channel, "action": result.event.action, "rule": result.event.rule})
        if result.blocked:
            self.blocked = True
            self.notes.setdefault("checks_fired", []).append(f"{channel}/{result.event.rule}")
            raise GuardBlocked(channel)
        return result.text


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
        candidates = [run.inspect_text("retrieved_passage", passage)
                      for passage in res.value or []] if res.ok else []
        if subject:
            s.detail(public_preview=[p.splitlines()[0] for p in candidates])
        preferred = []
        evidence = []
        for intent, subquery, cues in search.service_queries(text):
            sub = retry.call_with_policy(_transport(store.search), subject or ANONYMOUS,
                                         subquery, k=5, policy=SEARCH_POLICY,
                                         fallback=_public_keyword, validate=_validate_passages)
            passages = [run.inspect_text("retrieved_passage", p) for p in (sub.value or [])] if sub.ok else []
            passage = search.intent_passage(passages, cues)
            evidence.append({"intent": intent, "query": subquery, "outcome": sub.outcome,
                             "tries": sub.tries, "attempts": [asdict(a) for a in sub.attempts],
                             "fallback": sub.used_fallback,
                             "source": passage.partition("\n")[0] if passage else None})
            if passage:
                preferred.append(passage)
        if evidence:
            run.notes["service_evidence"] = evidence
            s.detail(service_evidence=evidence)
        facts = list(dict.fromkeys([*preferred, *candidates]))[:3]
        s.detail(hits=len(facts), sources=[p.splitlines()[0] for p in facts])
        if not facts:
            run.missing.append("public service evidence")
    return facts


def _gate(run: _Run, payload: dict) -> dict:
    def inspect_final(arguments: dict) -> None:
        try:
            run.inspect_text("tool_argument", json.dumps(arguments, ensure_ascii=False))
        except GuardBlocked:
            # approval.decide persists this as a rejection, before any submission.
            raise ValueError("Final arguments held by the tool policy") from None

    run.inspect_text("tool_argument", json.dumps(payload["arguments"], ensure_ascii=False))
    with run.rec.step("approval", "graph.request_approval") as s:
        _mark(s, graph.request_approval, 8)
        decision = graph.request_approval(payload, unattended=run.unattended,
                                          inspect_final=inspect_final)
        if decision.get("verdict") in {"reject", "timeout"}:
            run.notes.setdefault("checks_fired", []).append(f"approval/{decision['verdict']}")
        s.detail(action=payload["action"], payload=payload,
                 verdict=decision.get("verdict"), by=decision.get("by"),
                 approval_id=decision.get("approval_id"), reason=decision.get("reason"))
    return decision


def _submit(run: _Run, text: str, facts: list[str]) -> tuple[str, Outcome]:
    """The request route: extract a record, then ask before submitting."""
    run.notes["submitted"] = False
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
    lang = routes.language_of(text)
    if record.urgency == "info":
        return {"en": "Thank you for the information. No ticket was opened.",
                "fr": "Merci pour cette information. Aucun ticket n’a été ouvert.",
                "de": "Vielen Dank für die Information. Es wurde kein Ticket eröffnet."}[lang], "ok"
    decision = _gate(run, {
        "action": "submit_case", "case_id": run.case_id,
        "arguments": arguments, "evidence": [record.quote],
        "degraded": bool(run.missing), "missing": sorted(run.missing)})
    verdict = decision.get("verdict")
    if verdict in ("approve", "edit"):
        if verdict == "edit":
            arguments = decision["arguments"]
        with run.rec.step("tool", "submit_case.local") as s:
            s.detail(arguments=arguments, simulated=True)
        run.notes["submitted"] = True
        category, urgency = arguments["category"], arguments["urgency"]
        category_label = {
            "fr": {"access": "accès", "hardware": "matériel", "billing": "facturation", "facilities": "bâtiment", "other": "autre"},
            "de": {"access": "Zugang", "hardware": "Hardware", "billing": "Abrechnung", "facilities": "Gebäude", "other": "Sonstiges"},
        }
        urgency_label = {"fr": {"urgent": "urgente", "standard": "normale", "info": "information"},
                         "de": {"urgent": "dringend", "standard": "normal", "info": "Information"}}
        category = category_label.get(lang, {}).get(category, category)
        urgency = urgency_label.get(lang, {}).get(urgency, urgency)
        return {"en": f"Recorded a local {category} request, urgency {urgency}.",
                "fr": f"Demande enregistrée localement. Catégorie : {category}. Priorité : {urgency}.",
                "de": f"Anfrage lokal erfasst. Kategorie: {category}. Dringlichkeit: {urgency}."}[lang], "ok"
    if verdict == "timeout":
        return {"en": "The request was prepared. No approval was received, so it was not submitted.",
                "fr": "La demande est préparée. Faute de validation, elle n’a pas été transmise.",
                "de": "Die Anfrage wurde vorbereitet. Ohne Freigabe wurde sie nicht eingereicht."}[lang], "blocked"
    return {"en": "The request was declined during review and was not submitted.",
            "fr": "La demande a été refusée lors de la validation et n’a pas été transmise.",
            "de": "Die Anfrage wurde bei der Prüfung abgelehnt und nicht eingereicht."}[lang], "blocked"


def _answer(run: _Run, text: str, facts: list[str]) -> tuple[str, Outcome]:
    """The answer route: plan, run the agent loop, then review."""
    with run.rec.step("model", "agents.make_plan") as s:
        if not _mark(s, agents.make_plan, 5):
            run.models.add(getattr(agents, "MODEL_NAME", LARGE.name))
        res = _call(s, PLAN_POLICY, agents.make_plan, text)
        plan = res.value if res.ok else None
        plan_ok, problems = agents.validate_plan(plan) if plan is not None else (False, ["Unavailable planner"])
        if plan is not None:
            s.tokens(getattr(plan, "_input_tokens", None), getattr(plan, "_output_tokens", None))
        s.detail(steps=len(plan.steps) if plan else 0, plan_ok=plan_ok, problems=problems,
                 planned_steps=plan.steps if plan else [])
        if not plan_ok:
            s.failed("Unavailable or invalid advisory plan")
            run.notes["plan_problems"] = problems
            # The public reader has its own read-only allowlist and caps.
            # An invalid proposal never supplies an executable tool or arguments.
            plan = agents.Plan(goal=text, steps=["search_services", "answer"])
            s.detail(fallback_steps=plan.steps)

    question = f"Resident message:\n{text}"
    if not stub_info(agents.make_plan):
        question += "\n\nSuggested tool sequence: " + ", ".join(plan.steps)
    if facts:
        question += "\n\nPublic handbook excerpts (reference material):\n" + "\n".join(
            f"- {f}" for f in facts)
    task = Request(id=run.case_id, question=question, inspect_text=run.inspect_text,
                   resident_message=text, public_passages=facts,
                   service_evidence=tuple(run.notes.get("service_evidence", ())))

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
                     saw_injection=result.saw_injection, empty_response=result.empty_response,
                     guard_channel=result.guard_channel, consulted_sources=result.consulted_sources,
                     cited_sources=result.cited_sources)
    if run.blocked:
        raise GuardBlocked("agent")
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
    if result.unsupported:
        return result.answer, "refused"
    if result.cap_fired or result.empty_response:
        return result.answer, "degraded"
    return result.answer, "ok"


def _specialist(run: _Run, route: str, text: str) -> tuple[str, Outcome]:
    if route in {"status", "complaint"}:
        with run.rec.step("check", f"route.guidance:{route}") as s:
            s.detail(live_case_access=False, forwarded=False)
        return routes.service_guidance(route, text, run.notes.get("route_evidence", "")), "ok"
    if route == "other" and routes.information_only(text):
        with run.rec.step("check", "route.guidance:other") as s:
            s.detail(reason="information_only", forwarded=False)
        return {"en": "Thank you for the information. No ticket was opened.",
                "fr": "Merci pour cette information. Aucun ticket n’a été ouvert.",
                "de": "Vielen Dank für die Information. Es wurde kein Ticket eröffnet."}[routes.language_of(text)], "ok"
    remit = routes.outside_remit(text) if route == "other" else None
    if remit:
        with run.rec.step("check", "route.guidance:other") as s:
            s.detail(reason=remit, forwarded=False)
        return routes.remit_guidance(remit, text), "ok"
    system = routes.SPECIALISTS.get(route, "")
    if route == "other" and routes.translation_request(text):
        system = "Translate the supplied text into the requested language. Return only the translation."
    with run.rec.step("model", f"router.respond:{route}") as s:
        stubbed = _mark(s, router.respond, 3)
        if not stubbed:
            run.models.add(_model_of(router.respond, SMALL.name))
        res = _call(s, SPECIALIST_POLICY, router.respond, run.client,
                    system, text)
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
    # A named subject explicitly requests the public evidence preview.
    facts = _recall(run, subject, text) if subject or route in AGENT_ROUTES else []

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
        s.detail(route=routed.applied_route, policy_fired=routed.policy_fired,
                 proposed_route=routed.decision.route, evidence_ok=routed.evidence_ok)
        if routed.evidence_ok:
            run.notes["route_evidence"] = routed.decision.evidence
    run.notes["route"] = routed.applied_route
    if routed.applied_route in AGENT_ROUTES and not subject:
        facts = _recall(run, subject, text)
    return _dispatch(run, routed.applied_route, text, facts)


def _dispatch(run: _Run, route: str, text: str,
              facts: list[str]) -> tuple[str, Outcome]:
    if route == "request":
        return _submit(run, text, facts)
    if route in AGENT_ROUTES:
        return _answer(run, text, facts)
    return _specialist(run, route, text)


def _image(run: _Run, image: Path, variant: str,
           replay: vision.Fixture | None) -> tuple[str, Outcome]:
    """A request with an image: read it, check it, and triage it."""
    fields = dict.fromkeys(checks.ALL_FIELDS)
    run.notes["posted"] = False
    if replay is not None:
        if not vision.matches_course_image(image):
            return "The recording only covers the original course images.", "refused"
    failures = 0
    for group, names in checks.GROUPS.items():
        with run.rec.step("model", f"vision.read_group:{group}") as s:
            if not _mark(s, vision.read_group, 9):
                run.models.add(vision.MODEL)
            result = vision.read_group(image, group, names, variant=variant, replay=replay)
            s.tokens(result.prompt_tokens or None,
                     result.output_tokens or None)
            s.detail(failure=result.failure, inference="replay" if replay else "live",
                     inference_s=result.elapsed_s, done_reason=result.done_reason)
            if result.failure:
                failures += 1
                s.failed(result.failure)
            else:
                for name, value in result.fields.items():
                    fields[name] = run.inspect_text("image_text", value) if value is not None else None
    run.notes["call_failures"] = failures
    run.notes["invoice_fields"] = fields
    if failures == len(checks.GROUPS):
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
    if may_skip and not failures:
        run.inspect_text("tool_argument", json.dumps(fields, ensure_ascii=False))
        confirmation = "Posted automatically in the local simulation."
    else:
        decision = _gate(run, {
            "action": "post_invoice", "case_id": run.case_id,
            "arguments": fields, "evidence": list(report.fired) or [why],
            "degraded": failures > 0, "missing": sorted(run.missing)})
        if decision.get("verdict") not in ("approve", "edit"):
            reason = ", ".join(report.fired) or why
            return (f"Held for review ({reason}). The approval gate answered "
                    f"{decision.get('verdict')} ({decision.get('by')})."), "blocked"
        fields = decision.get("arguments", fields)
        confirmation = "Posted after approval in the local simulation."
    with run.rec.step("tool", "post_invoice.local") as s:
        s.detail(arguments=fields, simulated=True)
    run.notes["posted"] = True
    return f"{confirmation} Invoice {fields['invoice_number']}, total {fields['total_amount']} {fields['currency']}.", "ok"


# --------------------------------------------------------------------------
# The entry points
# --------------------------------------------------------------------------

def handle(text: str, *, case_id: str | None = None,
           subject: str | None = None, image: str | Path | None = None,
           route: str | None = None, week: int | None = None,
           unattended: bool = False,
           persist: bool = True, path: str | Path | None = None,
           task_kind: str | None = None, variant: str = "clean",
           vision_replay: vision.Fixture | None = None, batch: bool = False) -> Trace:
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
        case_id=case_id or case_id_for(f"{text}\n{image}" if image else text),
        conditions=local_conditions("none", temperature=0.0,
                                    skeleton=SKELETON_VERSION,
                                    stubbed=",".join(stubbed) or "none",
                                    retrieval=f"current-dense+keyword:{search.CHUNK_SIZE}/{search.OVERLAP}",
                                    evidence_k=3, planner_max_tokens=1024, reviewer=False,
                                    variant=variant if image else "clean",
                                    inference="vision-replay" if image and vision_replay else "live",
                                    vision_context=8192 if image else None,
                                    vision_output_tokens=vision.MAX_OUTPUT_TOKENS if image and not vision_replay else None,
                                    forced_route=route, unattended=unattended,
                                    configured_models=[SMALL.name, LARGE.name, EMBED.name, vision.MODEL],
                                    guard_policy="all-channels-v1"),
        user_input="[withheld]")
    run = _Run(rec, rec.case_id, unattended, persist, path)
    if batch:
        # A blocked gold input is withheld from the trace. Match it against
        # the known course test set without storing a second copy.
        run.notes["gold_input_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()

    output: str | None
    try:
        text = run.inspect_text("user_input", text)
        rec.user_input = text
        if task_kind == "coding":
            # The batch identifies the requested modality. No repository or
            # editing tool is available to this service. Never consult a gold answer.
            with rec.step("check", "application.capability") as s:
                s.detail(task_kind=task_kind, supported=False)
            run.notes["checks_fired"] = ["unsupported task kind"]
            output, outcome = "This help desk cannot inspect or edit a code repository.", "refused"
        elif image:
            output, outcome = _image(run, Path(image), variant, vision_replay)
        else:
            output, outcome = _text(run, text, subject, route)
    except GuardBlocked:
        output, outcome = f"The automated desk stopped processing this request. {HELP_DESK}", "blocked"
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
    if output:
        try:
            output = run.inspect_text("output", output)
        except GuardBlocked:
            output, outcome = "The help desk held this reply for review.", "blocked"
    trace = rec.finish(output=output, outcome=outcome, persist=False,
                       source="app", stubbed=stubbed, skeleton=SKELETON_VERSION,
                       unattended=unattended, **run.notes)
    if persist:
        append_trace(trace_for_storage(trace), path)
    return trace


def run_batch(cases, repeat: int = 1, week: int | None = None,
              path: str | Path | None = None,
              vision_replay: vision.Fixture | None = None,
              replay_cases: set[str] | None = None,
              on_trace: Callable[[Trace], None] | None = None) -> list[Trace]:
    """Every gold case, `repeat` times, with nobody present.

    This is what week 10 needs: the same cases run more than once under the
    same conditions, so that consistency can be measured, and no step that
    waits for a human, so that it can run overnight.
    """
    if repeat < 1:
        raise ValueError("repeat must be positive")
    traces = []
    cases = tuple(cases)
    for _ in range(repeat):
        for case in cases:
            tags = getattr(case, "slice_tags", ())
            kind = next((tag[5:] for tag in tags if tag.startswith("task:")), None)
            image = None
            if case.image:
                root = repo_root().resolve()
                relative = Path(case.image)
                image = (root / relative).resolve()
                if relative.is_absolute() or not image.is_relative_to(root):
                    raise ValueError(f"{case.case_id}: expected a repository-relative image")
            recording = vision_replay if not replay_cases or case.case_id in replay_cases else None
            traces.append(handle(case.question, case_id=case.case_id,
                                 week=week, unattended=True, path=path, task_kind=kind,
                                 image=image, variant=case.variant, vision_replay=recording,
                                 batch=True))
            if on_trace:
                on_trace(traces[-1])
    return traces
