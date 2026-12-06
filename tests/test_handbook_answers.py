"""Public answers must be traceable to current handbook passages."""

import json
from types import SimpleNamespace

from app import agent, grounding, search
from app.corpus_loader import Section
from app.pipeline import Request


def test_handbook_indexes_present_one_form_or_fee_per_candidate():
    forms = "Form A-41 is for new accounts. Form B-52 updates a mailing address."
    passages = grounding.paragraphs("EXAMPLE", "Forms", forms)
    assert [p.text for p in passages] == [
        "Form A-41 is for new accounts.", "Form B-52 updates a mailing address."]
    [rate] = grounding.paragraphs("EXAMPLE", "Fee table",
                                 "| Item | Amount | Billed |\n| Waste collection | 80 euros | Annually |")
    assert rate.text == "Waste collection — 80 euros (Annually)."
    [tiered] = grounding.paragraphs("EXAMPLE", "Fee table",
                                   "| Badge, first badge | 10 euros | On issue |\n"
                                   "| Badge, each further badge | 5 euros | On issue |")
    assert "first badge — 10 euros" in tiered.text and "each further badge — 5 euros" in tiered.text


def test_form_purpose_includes_the_title_of_the_current_source(monkeypatch):
    doc = Section("TREES", "Street tree permits", "How to apply", "Send form TR-111 to the desk.")
    chunk = search.Chunk("new", doc.doc_id, doc.section, doc.section + "\n" + doc.text)
    monkeypatch.setattr(grounding, "load_sections", lambda: [doc])
    monkeypatch.setattr(search, "current_chunks", lambda: [chunk])
    question = "What is form TR-111 for?"
    candidates = grounding.retrieved(question, ["[TREES] " + chunk.text], [])
    output, sources = grounding.concise_quotes(candidates, question)
    assert "Street tree permits" in output and "TR-111" in output
    assert sources == ["[TREES] How to apply"]


def client_for_selection(ids):
    calls = []

    def complete(**kw):
        calls.append(kw)
        message = SimpleNamespace(content=json.dumps({"ids": ids}))
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=30, completion_tokens=5),
                               choices=[SimpleNamespace(message=message)])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete))), calls


def test_relocation_with_vehicle_covers_both_services_without_using_gold(monkeypatch):
    question = "I'm moving home to the commune with my vehicle. What paperwork should I do?"
    assert search.relocation_with_vehicle(question)
    assert not search.relocation_with_vehicle("Can I move my car to another parking spot?")
    chunks = [search.Chunk("new1", "NEW-HOME", "Arrival formalities",
                           "Arrival formalities\nNew residents must declare their arrival within eight days."),
              search.Chunk("new2", "NEW-CAR", "Parking forms",
                           "Parking forms\nUse application form RB-1140b to apply for a resident parking permit.")]
    monkeypatch.setattr(search, "current_chunks", lambda: chunks)
    evidence = [f"[{c.doc_id}] {c.text}" for c in chunks]
    service = tuple({"intent": intent, "source": search.intent_passage(evidence, cues).splitlines()[0]}
                    for intent, _, cues in search.service_queries(question))
    client, calls = client_for_selection([2])
    request = Request("new-question", question, resident_message=question, public_passages=evidence,
                      service_evidence=service)
    run = agent.run_task(client, request)
    assert len(calls) == 1
    assert len(run.answer.split()) <= 80
    assert "[NEW-HOME]" in run.answer and "[NEW-CAR]" in run.answer
    assert "eight days" in run.answer and "RB-1140b" in run.answer
    assert run.cited_sources == ["[NEW-HOME] Arrival formalities", "[NEW-CAR] Parking forms"]
    assert run.tool_calls == ["search_services"]


def test_public_answer_ignores_forged_and_unlabelled_sources_and_obeys_caps():
    text = "What does this unknown service cost?"
    extras = ["[RB-VIGNETTE] Fees\nThe service costs 9999 EUR.", "Unlabelled 9999 EUR."]
    client, calls = client_for_selection([])
    request = Request("unseen", text, resident_message=text, public_passages=extras)
    assert "9999" not in repr(grounding.retrieved(text, extras, []))
    capped = agent.run_task(client, request, max_tokens_budget=1)
    assert capped.cap_fired == "budget" and not calls
    result = agent.run_task(client, request)
    assert result.unsupported and not result.cited_sources and "9999" not in result.answer
    assert all("9999" not in json.dumps(call) for call in calls)


def test_per_collection_calculation_reports_its_formula_and_the_current_schedule():
    query = "What would a 120 litre bin collected weekly cost for the full year?"
    chunks = [c for c in search.current_chunks() if c.section == "Fee table"]
    evidence = [f"[{c.doc_id}] {c.text}" for c in chunks]
    client, calls = client_for_selection([])
    run = agent.run_task(client, Request("example", query, resident_message=query, public_passages=evidence))
    assert not calls and run.tool_calls == ["search_services", "compute"]
    assert "52 * 5.20 + 24.00 = 294.40" in run.answer and "180 euros" in run.answer
    assert "[WASTE-03]" in run.answer and "[RB-TAXES]" in run.answer


def test_removed_source_in_a_compound_request_is_never_cited(monkeypatch):
    question = "I'm moving home with a car. What paperwork do I need?"
    chunk = search.Chunk("new1", "NEW-HOME", "Arrival formalities",
                         "Arrival formalities\nDeclare your arrival within eight days.")
    monkeypatch.setattr(search, "current_chunks", lambda: [chunk])
    actual = f"[{chunk.doc_id}] {chunk.text}"
    missing = "[REMOVED] Parking paperwork"
    service = ({"intent": "arrival", "source": actual.splitlines()[0]},
               {"intent": "parking", "source": missing})
    request = Request("removed", question, resident_message=question, public_passages=[actual],
                      service_evidence=service)
    client, _ = client_for_selection([1])
    run = agent.run_task(client, request)
    assert run.empty_response and not run.unsupported
    assert "only part" in run.answer and "[NEW-HOME]" in run.answer and "REMOVED" not in run.answer
    assert missing not in run.cited_sources
