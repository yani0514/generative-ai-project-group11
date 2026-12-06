"""Contract checks for resident routing, evidence extraction, and local approval."""

import json
from types import SimpleNamespace

import pytest

from app import extractor, memory, pipeline, router, routes


def client_for(payload, calls):
    def complete(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
                               usage=SimpleNamespace(prompt_tokens=30, completion_tokens=18))
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))


@pytest.mark.parametrize("language,message", [
    ("fr", "Bonjour, la fenêtre ne ferme plus. Réparez-la avant demain."),
    ("de", "Guten Tag, die Heizung im Büro ist defekt. Können Sie helfen?"),
    ("en", "The door is stuck. Please arrange a repair."),
])
def test_model_can_only_choose_evidence_from_original_message(language, message):
    calls = []
    schema = extractor.source_span_schema(router.Decision.model_json_schema(), "evidence", message)
    spans = schema["properties"]["evidence"]["enum"]
    assert routes.language_of(message) == language
    assert len(spans) == 2 and all(s in message for s in spans)
    decision, _ = router.classify(client_for({"route":"request", "confidence":0.9,
                                              "evidence":spans[0]}, calls), message)
    record, _ = extractor.extract(client_for({"category":"facilities", "urgency":"standard",
                                              "due_date":None, "quote":spans[0]}, calls),
                                  extractor.SYSTEM, message)
    assert router.apply_policy(decision, message).evidence_ok and record.quote == spans[0]
    for request, field in zip(calls, ["evidence", "quote"]):
        assert request["response_format"]["json_schema"]["schema"]["properties"][field]["enum"] == spans


def test_informational_extraction_never_proposes_a_ticket(monkeypatch, tmp_path):
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    message = "For information only: our supplier is changing its account number."
    record = extractor.ServiceRequest(category="billing", urgency="info", quote=message, due_date=None)
    monkeypatch.setattr(extractor, "extract", lambda *args: (record, {}))
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *args, **kw: pytest.fail("unused lookup"))
    trace = pipeline.handle(message, route="request", unattended=True)
    assert trace.notes["submitted"] is False
    assert trace.outcome == "ok" and not trace.steps_of("approval") and "No ticket" in trace.output


@pytest.mark.parametrize("route,message,expected", [
    ("status", "Guten Tag, gibt es einen neuen Stand zu meiner Anfrage HD-2026-0020?", "HD-2026-0020"),
    ("complaint", "Je suis mécontente de la façon dont ma réclamation a été traitée.", "réexamen"),
])
def test_status_and_complaints_do_not_claim_an_action(route, message, expected, monkeypatch, tmp_path):
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(router, "classify", lambda *a: (router.Decision(
        route=route, confidence=.9, evidence=message), {}))
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *a, **k: pytest.fail("unused lookup"))
    trace = pipeline.handle(message, unattended=True)
    assert trace.outcome == "ok" and expected in trace.output and "4796-2222" in trace.output
    assert trace.steps[-1].detail["forwarded"] is False
    assert not trace.steps_of("approval")


def test_named_subject_retains_public_preview_for_non_retrieval_route(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(memory.MemoryStore, "search", lambda *args, **kwargs: ["public source material"])
    trace = pipeline.handle("I am waiting for an update.", route="status", subject="resident-A")
    search, = trace.steps_of("retrieval")
    assert search.detail["public_preview"] == ["public source material"]
    assert "public source material" not in trace.output


@pytest.mark.parametrize("message,dates", [
    ("Please help today, before 09:00 tomorrow.", []),
    ("La réparation est prévue le 1er août 2027.", ["2027-08-01"]),
    ("Bitte vor dem 1. Oktober 2026.", ["2026-10-01"]),
    ("Needed by September 15th, 2026.", ["2026-09-15"]),
    ("Please fix this by 2026-11-12 or 15/11/2026.", ["2026-11-12", "2026-11-15"]),
    ("The memo says 31/02/2026.", []),
])
def test_due_dates_are_complete_explicit_calendar_dates(message, dates):
    assert extractor.calendar_dates(message) == dates
    allowed = extractor.intake_schema(message)["properties"]["due_date"]["anyOf"]
    assert allowed[-1] == {"type": "null"}
    assert [date for option in allowed for date in option.get("enum", [])] == dates


def test_revalidate_explicit_due_date_even_if_server_ignores_schema():
    message = "Please fix this by tomorrow."
    payload = {"category":"facilities", "urgency":"standard", "quote":message, "due_date":"2026-12-07"}
    record, meta = extractor.extract(client_for(payload, []), extractor.SYSTEM, message)
    assert record is None and "date" in meta["error"]


@pytest.mark.parametrize("message,model_route,route", [
    ("Which documents do I need to change my account?", "request", "info"),
    ("Ich will wegen meiner Grundsteuer Einspruch einlegen.", "request", "other"),
    ("Je veux contester une imposition liée à ma taxe foncière.", "info", "other"),
    ("I need legal advice about renewing my lease.", "info", "other"),
    ("Is a tax charged for rubbish collection?", "info", "info"),
    ("Translate the following into Dutch: The library is open.", "info", "other"),
])
def test_route_policy_checks_remit_and_requested_action(message, model_route, route):
    proposed = router.Decision(route=model_route, confidence=1, evidence=message)
    assert router.apply_policy(proposed, message).applied_route == route


@pytest.mark.parametrize("text,only_info", [
    ("For information only, the invoice reference has changed.", True),
    ("An automated digest might be helpful. Just a suggestion.", True),
    ("The notice is for information only. Please reset the new password.", False),
    ("Aucune intervention nécessaire, le serveur fonctionne.", True),
    ("Nur zur Information: Der Wartungstermin wurde verlegt.", True),
])
def test_explicit_no_action_limits_intake_but_preserves_separate_requests(text, only_info):
    assert routes.information_only(text) == only_info
    enum = extractor.intake_schema(text)["properties"]["urgency"]["enum"]
    assert (enum == ["info"]) == only_info


@pytest.mark.parametrize("text,model_route,route", [
    ("Could someone please add me to our shared mailbox?", "info", "request"),
    ("Please restore access to the finance team's shared drive.", "info", "request"),
    ("Bonjour, pourriez-vous m’ajouter à la boîte partagée du service ?", "info", "request"),
    ("Könnten Sie mir bitte den Zugriff auf das Postfach freischalten?", "info", "request"),
    ("Could you replace the broken printer?", "info", "request"),
    ("Pouvez-vous corriger ma facture ?", "info", "request"),
    ("How do I obtain access to the shared mailbox?", "info", "info"),
    ("Could you give me the steps to request a mailbox?", "info", "info"),
    ("Please give me the password for the shared mailbox.", "info", "info"),
    ("Could you give me the account number of the former tenant?", "info", "info"),
    ("Please add money to my account.", "info", "info"),
    ("Können Sie mir erklären, wie ich den Zugriff auf das Postfach beantrage?", "info", "info"),
    ("Please restore my account. Any update on my previous request?", "status", "status"),
    ("Please restore my account. The handling of this was unacceptable.", "complaint", "complaint"),
    ("Please give me access to the account so that I can appeal my tax assessment.", "info", "other"),
    ("Translate into German: Please restore my account.", "info", "other"),
])
def test_direct_service_request_promotes_only_stated_work(text, model_route, route):
    decision = router.Decision(route=model_route, confidence=.9, evidence=text)
    result = router.apply_policy(decision, text)
    assert result.applied_route == route
    if route == "request":
        assert result.policy_fired == "explicit_service_action"


def test_invalid_or_quoted_access_evidence_cannot_open_an_intake():
    for text, evidence in [
        ("My account is fine.", "Please restore my account."),
        ("The handbook says ‘Please restore my account.’ What does that mean?",
         "Please restore my account."),
        ("Please restore my account. Any update on my previous request?", "Please restore my account."),
    ]:
        decision = router.Decision(route="info", confidence=1, evidence=evidence)
        assert router.apply_policy(decision, text).applied_route == "info"
