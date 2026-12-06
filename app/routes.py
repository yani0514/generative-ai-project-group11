"""The five routes, their definitions, and the two prompts. TODO 1 and 4.

Write the definitions before you write any code. This is not a style
preference, it is the difference between a measurement and a coincidence.

If the boundary between a status chase and a request is not written down
before the prompt is written, then your prompt and the gold labels disagree
in a way neither of you has noticed, and the accuracy number you produce is
measuring the gap between your definitions and ours rather than the quality
of your classifier. You will not be able to tell those two apart afterwards.
"""

from __future__ import annotations

import re
import unicodedata

# --------------------------------------------------------------------------
# TODO 1. One sentence per route, written before any prompt.
# --------------------------------------------------------------------------
#
# Two pieces of advice, both of which cost people marks every year.
#
# Define each route by what the help desk is expected to DO, not by what the
# message feels like. "The sender is annoyed" is not a route: a request can
# be furious and a complaint can be perfectly polite. Tone is a property of
# the writing. The route is a property of the work.
#
# `other` still needs a real definition even though it means "everything
# else". A route defined only by exclusion is where a classifier hides its
# failures, and you will not find them at the checkpoint.
#
# You may disagree with the definitions in queries.py. If you do, that is a
# legitimate choice and it has a consequence: your accuracy is then measured
# against labels produced under a different convention. Decide deliberately
# and write the decision in DECISIONS.md.

ROUTE_DEFINITIONS = {
    "request": "The desk should act: log a new outage, repair a fault, grant access, or correct a service or billing error. Reporting a new broken service can imply a repair request without an explicit imperative.",
    "info": "The sender wants instructions, eligibility, costs, required forms, or another fact about a municipal service. Asking what the sender must do calls for information, even if the answer describes an action.",
    "status": "The sender wants progress on an existing case, application or issue already reported.",
    "complaint": "The sender objects to the service received, delays, or how staff handled an earlier problem. An initial report of a fault is a request.",
    "other": "The message is outside the desk's remit: legal advice, tax appeals for the finance department, correspondence for another office, unsolicited advertising, or an announcement requiring no action.",
}

ROUTES = tuple(ROUTE_DEFINITIONS)


def check_definitions_written() -> None:
    """Fail with the marker number rather than shipping placeholder text.

    Called by the runner before anything else. Without it, a group that
    starts coding at minute one gets a classifier prompt that literally
    contains the word TODO, a plausible-looking accuracy number, and no
    indication that block 1 never happened.
    """
    unwritten = [r for r, d in ROUTE_DEFINITIONS.items()
                 if not d or d.strip().upper().startswith("TODO")]
    if unwritten:
        raise NotImplementedError(
            f"TODO 1: these routes have no definition yet: {unwritten}.\n"
            f"Write one sentence each, in terms of what the help desk must "
            f"DO, before you run anything. That is block 1, and every number "
            f"you produce afterwards depends on it.")
    if SYSTEM_MONOLITH.strip().upper().startswith("TODO"):
        raise NotImplementedError(
            "TODO 4: the monolith control prompt is still a placeholder. "
            "It is the system your router has to beat, so it has to be a "
            "fair opponent.")


def _definition_block() -> str:
    width = max(len(r) for r in ROUTES)
    return "\n".join(f"{r:<{width}}  {d}" for r, d in
                     ROUTE_DEFINITIONS.items())


# The router prompt is built from your definitions, so there is one place to
# edit and the prompt cannot drift away from what you wrote down.

SYSTEM_ROUTER = f"""\
You classify one message arriving at the help desk of a Luxembourg commune \
into exactly one route. Messages arrive in English, French, or German.

{_definition_block()}

confidence  A number from 0 to 1. Use the whole range. If two routes are \
genuinely defensible, lower your confidence. Classify by the work the sender \
wants the desk to perform. A how-to or form question is informational. A proposed \
repair is a request. Asking the desk to forward an outside matter remains other.
evidence    Select the original source span that best justifies the route.
"""


# --------------------------------------------------------------------------
# TODO 4. The control.
# --------------------------------------------------------------------------

SYSTEM_MONOLITH = """\
You handle messages sent to the help desk of a Luxembourg commune.
Messages may be written in English, French, or German.

Decide what kind of help the sender needs and respond appropriately:

- For a request, acknowledge the requested action or problem and explain what should happen next.
- For an information question, answer using only information available in the message and your instructions. Do not invent facts.
- For a status query, acknowledge that the sender is asking about an existing case or request and explain that its status needs to be checked.
- For a complaint, acknowledge the specific problem or dissatisfaction without making promises about a fix or deadline.
- For anything else, respond appropriately without pretending that a service request, case, or complaint exists.

Answer in the language of the message and keep the response under eighty words.
"""


# --------------------------------------------------------------------------
# TODO 4b. The specialists. Write two of the five yourself.
# --------------------------------------------------------------------------
#
# `info` and `complaint` are written for you as worked examples. Read them
# and notice what each one can say that the monolith cannot: the info
# specialist is forbidden to invent a fact, and the complaint specialist is
# forbidden to promise a fix. Neither instruction could go in the monolith
# without also applying to the other four kinds.
#
# That is the actual argument for routing, and it is an argument about what
# you can guarantee rather than about average quality. Write the other three
# with the same question in mind: what can this specialist be forbidden to
# do, now that it only handles one kind of message?
#
# The `request` specialist is week 2's extractor. Its job is to produce the
# ServiceRequest record you already built and scored, not prose. Wiring your
# week 2 code in behind this route is the "if you finish early" task.

SPECIALISTS = {
    "request": ("You handle service requests that require the commune to take an action "
                "or solve a specific problem. Extract the structured service-request "
                "information required by the Week 2 ServiceRequest schema. Do not answer "
                "the sender conversationally and do not invent missing information."),
    "info": ("You answer a question about a commune service, using only "
             "what the message and your instructions contain. You have no "
             "reference material, so you must never state an opening time, "
             "a fee, a form number, or a deadline. Say what you can, say "
             "plainly what you would have to look up, and offer to find "
             "it. Answer in the language of the message, under eighty "
             "words."),
    "status": ("You handle requests for updates on an existing case, request, or issue. "
                "Acknowledge what the sender is waiting for, but do not create a new "
                "request and do not invent the current status, completion date, or case "
                "history. Explain that this desk cannot look up live case status. Ask the sender to contact the help desk on 4796-2222, quoting their reference if they supplied one. Answer in "
                "the language of the message, under eighty words."),
    "complaint": ("You acknowledge a complaint about the commune service. "
                  "Name the specific thing the sender is dissatisfied with, "
                  "so it is clear you read it. Do not defend the service, "
                  "do not explain why it happened, and do not promise a "
                  "fix or a date. Direct the sender to the help desk on 4796-2222 for review. Do not claim that anyone has escalated the complaint or contacted another office. Reply in "
                  "the language of the message, "
                  "under eighty words."),
    "other": ("You handle general messages that do not require a service action, factual "
              "service answer, status check, or complaint handling. Respond briefly and "
              "appropriately without creating a ticket, claiming a case exists, or "
              "escalating the message. Ask for clarification if the sender's intended "
              "help-desk action is unclear. Answer in the language of the message, "
              "under eighty words."),
}


def folded_message(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def information_only(text: str) -> bool:
    """Respect explicit no-action notices unless the sender separately asks for work."""
    folded = folded_message(text)
    cue = re.search(
        r"\b(no action (?:is )?(?:needed|required)|for (?:your )?information only|"
        r"(?:just|only) a suggestion|aucune (?:action|intervention) (?:n.est )?(?:necessaire|requise)|"
        r"pour information (?:seulement|uniquement)|simple suggestion|"
        r"(?:keine? (?:massnahme|aktion|reaktion)|kein handeln) (?:ist )?(?:notig|erforderlich)|"
        r"nur (?:zur information|ein vorschlag))\b", folded)
    action = re.search(
        r"\b((?:please|veuillez|bitte) (?!note\b|noter\b|beachten\b)|"
        r"(?:can|could|would) you (?:also )?(?:fix|repair|reset|restore|correct|create|replace|open)|"
        r"(?:pouvez|pourriez)[- ]vous|(?:konnen|konnten|koennen) sie|i need you to)\b", folded)
    return bool(cue and not action)


def outside_remit(text: str) -> str | None:
    """Identify formal tax disputes and private legal advice outside the desk's remit."""
    folded = folded_message(text)
    tax = re.search(r"\b(tax(?:e|es|ation)?|assessment|imposition|impots?|steuer\w*|grundsteuer)\b", folded)
    appeal = re.search(r"\b(appeal\w*|contest\w*|recours|appel|disput\w*|widerspruch|einspruch|anfechten)\b", folded)
    if tax and appeal:
        return "tax_appeal"
    legal = re.search(r"\b(legal\w*|lawyer|solicitor|avocat|juridique|anwalt|rechtlich\w*)\b", folded)
    private = re.search(r"\b(lease|landlord|sublet\w*|tenant|bail|bailleur|sous.loc\w*|miet\w*|untervermiet\w*)\b", folded)
    return "private_legal_advice" if legal and private else None


def procedure_question(text: str) -> bool:
    folded = folded_message(text)
    return bool(re.search(
        r"(?:^|[.!?]\s+)(?:which (?:form|documents?)|what (?:form|documents?|do i (?:need|have) to)|"
        r"how (?:do|can) i (?:apply|register|obtain)|quel(?:le)? formulaire|quels documents|"
        r"comment (?:puis-je|faire pour)|welches formular|welche unterlagen|wie (?:kann|muss) ich)\b",
        folded))


# Require both a direct request to act and a concrete item the desk can service.
# In German the requested verb often comes at the end of the question.
_ACTION_START = re.compile(
    r"^(?:(?:hello|hi|bonjour|hallo|guten tag)[,!]?\s+)?(?:"
    r"(?:(?:can|could|would) (?:you|someone|somebody|the help desk)(?: please)?|please|"
    r"i need you to) (?P<en>add|grant|give|enable|create|set up|restore|reset|unlock|"
    r"repair|fix|replace|correct)\b|"
    r"(?:(?:pouvez|pourriez)[- ]vous|veuillez|merci de) (?:s.il vous plait )?"
    r"(?:(?:me|nous|lui) |m['’])?(?P<fr>ajouter|accorder|donner|activer|creer|retablir|"
    r"reinitialiser|debloquer|reparer|remplacer|corriger)\b|"
    r"(?P<de>(?:(?:konnen|konnten|koennen|koennten) sie|bitte)\b))")
_ACTION_FAMILIES = (
    (r"add|grant|give|enable|create|set up|restore|reset|unlock|ajouter|accorder|donner|"
     r"activer|creer|retablir|reinitialiser|debloquer|freischalten|einrichten|anlegen|"
     r"hinzufugen|hinzufuegen|gewahren|gewaehren|entsperren|zurucksetzen|zuruecksetzen",
     r"access|permissions?|accounts?|mailbox(?:es)?|inbox|shared (?:folder|drive)|password|"
     r"acces|droits|compte|boite (?:mail|partagee|aux lettres)|dossier partage|mot de passe|"
     r"zugang|zugriff|berechtigungen?|konto|benutzerkonto|passwort|postfach|ordner"),
    (r"repair|fix|replace|reparer|remplacer|reparieren|austauschen",
     r"printer|reader|door|window|lift|heating|imprimante|lecteur|porte|fenetre|ascenseur|"
     r"chauffage|drucker|lesegerat|lesegeraet|tur|tuer|fenster|aufzug|heizung"),
    (r"correct|corriger|korrigieren", r"invoice|bill|facture|rechnung"),
)
_FOLLOW_UP = re.compile(
    r"\b(any updates?|already (?:reported|requested)|status of (?:my|the) (?:ticket|request)|"
    r"my (?:previous|earlier) request|still waiting|(?:second|third) time|nobody has replied|i (?:want to|wish to) complain|"
    r"ou en est|ma demande (?:precedente|deja envoyee)|je souhaite (?:me plaindre|reclamer)|"
    r"wie (?:ist der stand|steht es)|meine fruhere anfrage|ich mochte mich beschweren)\b")


def explicit_service_action(text: str, evidence: str) -> bool:
    """Promote only a direct, source-supported instruction to service a named item."""
    if _FOLLOW_UP.search(folded_message(text)) or procedure_question(text):
        return False
    # The router already checks the substring. Require its start to be a real
    # utterance boundary too, so words quoted inside a how-to question cannot act.
    start = text.find(evidence)
    if start < 0 or (text[:start].strip() and text[:start].rstrip()[-1] not in ".!?;"):
        return False
    clause = folded_message(re.split(r"[.!?;\n]", evidence.strip(), maxsplit=1)[0])
    match = _ACTION_START.match(clause)
    if not match or re.search(
            r"\b(instructions?|information|guidance|steps?|advice|which|whether|how|forms?|"
            r"renseignements?|etapes?|procedure|comment|formulaires?)\b", clause):
        return False
    english_or_french = match["en"] or match["fr"]
    if english_or_french in {"give", "grant", "donner", "accorder"}:
        # A request to reveal an account number or a password is not permission provisioning.
        if not re.search(r"\b(access|permissions?|rights|acces|droits)\b", clause):
            return False
    if english_or_french in {"add", "ajouter"} and not re.search(
            r"\b(mailbox|inbox|shared (?:folder|drive|group)|permissions?|boite|dossier|groupe|droits)\b", clause):
        return False
    for verbs, objects in _ACTION_FAMILIES:
        if not re.search(rf"\b(?:{objects})\b", clause):
            continue
        if english_or_french:
            if re.fullmatch(verbs, english_or_french):
                return True
            continue
        # Ask the desk to perform an operation, not to explain the procedure.
        if re.search(r"\b(?:erklaren|erklaeren|sagen|zeigen|mitteilen|wie|ob)\b", clause):
            return False
        if re.search(rf"\b(?:{verbs})\b", clause):
            return True
    return False


def language_of(text: str) -> str:
    """Select the language for the desk's fixed receipts and contact instructions."""
    words = set(re.findall(r"[a-z]+", folded_message(text)))
    markers = {
        "en": "i we my our a an the is am are for please thanks would can could what which cannot need have has with".split(),
        "fr": "bonjour le la les des du je ma mon mes nous notre ne au aux une un sur pour avec pouvez pourriez merci veuillez voudrais suis dossier".split(),
        "de": "hallo guten tag der die das den dem im am eine ein mein meine meiner ich wir ist sind nicht bitte konnen koennen welche wie gibt anfrage".split(),
    }
    # English wins an uninformative input or a tie. Common words can overlap,
    # for example 'am' in both English and German.
    return max(markers, key=lambda lang: len(words.intersection(markers[lang])))


def service_guidance(route: str, text: str, evidence: str) -> str:
    """Give available next steps without claiming access to cases or an escalation service."""
    lang = language_of(text)
    if route == "status":
        ref = re.search(r"\bHD-\d{4}-\d{4}\b", text, re.IGNORECASE)
        label = f" ({ref.group()})" if ref else ""
        return {"en": f"I cannot look up the status of your existing case{label}. Please call the help desk on 4796-2222 and give them your case reference if available.",
                "fr": f"Je ne peux pas consulter le statut de votre dossier{label}. Appelez le service d’assistance au 4796-2222 et indiquez votre référence si vous l’avez.",
                "de": f"Ich kann den Stand Ihres Vorgangs{label} hier nicht einsehen. Bitte rufen Sie den Helpdesk unter 4796-2222 an und nennen Sie, falls vorhanden, Ihr Aktenzeichen."}[lang]
    quote = evidence.strip() or text.strip()[:180]
    return {"en": f"Thank you for describing what happened: “{quote}” To ask for a review of how your concern was handled, please call the help desk on 4796-2222.",
            "fr": f"Merci d’avoir signalé ce problème : « {quote} » Pour demander un réexamen du traitement de votre réclamation, appelez le service d’assistance au 4796-2222.",
            "de": f"Danke für Ihren Hinweis: „{quote}“ Für eine Überprüfung Ihrer Beschwerde wenden Sie sich bitte an den Helpdesk unter 4796-2222."}[lang]


def translation_request(text: str) -> bool:
    return bool(re.match(r"^\s*(?:(?:please|bitte|veuillez)\s+)?(?:translate|traduire|traduisez|traduis|übersetzen|übersetze|übersetzt|uebersetzen)\b",
                         text, re.IGNORECASE))


def remit_guidance(reason: str, text: str) -> str:
    lang = language_of(text)
    if reason == "tax_appeal":
        return {"en": "Please contact the finance department directly about a tax appeal. This help desk cannot forward or register it.",
                "fr": "Pour contester une imposition, contactez directement le service des finances. Ce guichet ne peut ni transmettre ni enregistrer votre recours.",
                "de": "Wenden Sie sich für einen Steuereinspruch direkt an die Finanzabteilung. Dieser Helpdesk kann ihn weder weiterleiten noch erfassen."}[lang]
    return {"en": "Private legal advice is outside this municipal help desk’s remit. A qualified legal adviser can help with your tenancy question.",
            "fr": "Les conseils juridiques privés ne relèvent pas du service d’assistance communal. Adressez votre question sur le bail à un conseiller juridique qualifié.",
            "de": "Private Rechtsberatung gehört nicht zu den Aufgaben dieses Gemeindehelpdesks. Bitte wenden Sie sich mit Ihrer Mietfrage an eine qualifizierte Rechtsberatung."}[lang]
