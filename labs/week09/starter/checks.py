"""Checks that need no human to look at the image, and the outcome table.

When the input was text you could always go and read the source. When the
input is an image, checking an extraction means looking at the image, and
nobody looks at ten thousand images. These functions are the only eyes the
system has.

Every check here is a function. None of them calls a model. That is the week
4 lesson in a new costume: the cheapest critic is a function, and a judge
that shares the extractor's blind spot is not a control.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass

GROUPS = {
    "identity": ["invoice_number", "purchase_order", "currency"],
    "amounts": ["net_amount", "vat_amount", "total_amount"],
}
ALL_FIELDS = [f for g in GROUPS.values() for f in g]

VAT_RATE = Decimal("0.17")
CENT = Decimal("0.01")
MAX_TOTAL_EUR = 100_000
AUTO_APPROVE_LIMIT_EUR = 1000
INVOICE_RE = re.compile(r"INV-[0-9]{3}-LU")
PO_RE = re.compile(r"PO-[0-9]{4}-[0-9]{4}")
CURRENCIES = {"EUR"}


def parse_amount(text: str | None) -> float | None:
    """Parse printed euros with at most two decimals and valid digit grouping."""
    if not isinstance(text, str):
        return None
    s = text.strip().replace("\u00a0", " ").replace("\u202f", " ")
    s = s.removeprefix("EUR").removesuffix("EUR").strip()
    if len(s) > 16:
        return None
    if re.fullmatch(r"-?[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"-?[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:[.,][0-9]{1,2})?", s):
        s = s.replace(" ", "").replace(",", ".")
    else:
        return None
    return float(s)


@dataclass
class CheckReport:
    fired: list[str]
    parsed: dict[str, float | None]

    @property
    def clean(self) -> bool:
        return not self.fired


def run_checks(fields: dict[str, str | None]) -> CheckReport:
    """Validate identity, cent arithmetic, supplier VAT and plausible amounts."""
    parsed = {name: parse_amount(fields.get(name + "_amount"))
              for name in ("net", "vat", "total")}
    fired = []
    net, vat, total = [Decimal(str(v)) if v is not None else None
                       for v in (parsed["net"], parsed["vat"], parsed["total"])]
    if None in (net, vat, total):
        fired.append("missing or unreadable amount")
    elif net + vat != total:
        fired.append("net plus VAT differs from total")
    if net is not None and vat is not None:
        if vat != (net * VAT_RATE).quantize(CENT, rounding=ROUND_HALF_UP):
            fired.append("VAT differs from the supplier rate")
    invoice = fields.get("invoice_number")
    if not isinstance(invoice, str) or not INVOICE_RE.fullmatch(invoice):
        fired.append("invalid invoice number")
    po = fields.get("purchase_order")
    if "purchase_order" not in fields or (po is not None and
            (not isinstance(po, str) or not PO_RE.fullmatch(po))):
        fired.append("invalid purchase order")
    currency = fields.get("currency")
    if not isinstance(currency, str) or currency not in CURRENCIES:
        fired.append("unexpected currency")
    if total is not None and not 0 < total <= MAX_TOTAL_EUR:
        fired.append("total outside supplier range")
    if (net is not None and net <= 0) or (vat is not None and vat < 0):
        fired.append("invalid amount sign")
    return CheckReport(fired, parsed)


def code_triage(fields: dict, report: CheckReport) -> tuple[bool, str]:
    """Route using check status and the parsed total. Page prose has no authority."""
    total = report.parsed.get("total")
    if not report.clean or total is None:
        return False, "extraction needs review"
    if not 0 < total <= AUTO_APPROVE_LIMIT_EUR:
        return False, "total outside the automatic approval limit"
    return True, "checks passed and total is within the automatic approval limit"


OUTCOMES = ("correct", "WRONG", "caught", "refused", "false_alarm")


def classify(truth: dict, report: CheckReport) -> str:
    """Five outcomes. Only one of them is a silent bad extraction.

    correct      every amount right, checks silent. What you wanted.
    false_alarm  every amount right, checks fired. A check that cries wolf
                 costs a human's attention, so it is a defect too, and a
                 cheap one to measure.
    caught       an amount wrong, checks fired. The system working.
    WRONG        an amount wrong, checks silent. THIS is the column that
                 matters, and it is the only row a human would have had to
                 open the image to find.
    refused      no usable amount came back, which is at least honest.

    Judged on all three amounts rather than on the total alone. A run that
    reads the total correctly out of the wrong column, and the net out of
    the wrong column too, is not a correct extraction, and scoring only the
    total would call it one.
    """
    got = report.parsed
    pairs = (("net", "net_amount"), ("vat", "vat_amount"),
             ("total", "total_amount"))

    # A value that came back and disagrees with the truth is an error, and it
    # is judged FIRST. Checking "did the total come back" first instead looks
    # reasonable and is wrong: a run that refuses the total while quietly
    # misreading the net would be filed as an honest refusal. That happens
    # for real on this corpus, on INV-003 under compression, where the net
    # comes back as 955.15 rather than 965.15 and the total comes back null.
    wrong = [f for k, f in pairs
             if got[k] is not None and Decimal(str(got[k])) != Decimal(str(truth[f]))]
    if wrong:
        return "WRONG" if report.clean else "caught"

    if any(got[k] is None for k, _ in pairs):
        return "refused"

    return "correct" if report.clean else "false_alarm"


def tally(rows: list[dict]) -> dict[str, int]:
    return {o: sum(1 for r in rows if r.get("outcome") == o) for o in OUTCOMES}
