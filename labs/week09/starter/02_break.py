"""Compare degradation and extraction architecture using course invoices or a labelled photograph."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from project.trace import write_json
from labs.week09.starter.checks import parse_amount
from labs.week09.starter.evaluation import DOCS, LIVE_DOCS, Sample, conditions, run_variant, samples
from labs.week09.starter.perturb import SWEEP, describe
from labs.week09.starter.vision import Fixture, find_fixture


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--naive", action="store_true")
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument("--docs", nargs="+", choices=DOCS)
    selection.add_argument("--photo", type=Path, help="photograph to evaluate with local Ollama")
    ap.add_argument("--truth", nargs=3, metavar=("NET", "VAT", "TOTAL"),
                    help="manually verified amounts for the photograph")
    ap.add_argument("--output")
    args = ap.parse_args()
    if args.photo:
        if args.replay or not args.truth or not args.photo.is_file():
            ap.error("--photo requires an existing image, --truth NET VAT TOTAL, and live inference")
        amounts = [parse_amount(v) for v in args.truth]
        if None in amounts:
            ap.error("each ground-truth amount must be a printed number")
        labels = dict(zip(("net_amount", "vat_amount", "total_amount"), amounts))
        inputs = [Sample(args.photo, labels)]
    else:
        if args.truth:
            ap.error("--truth requires --photo")
        docs = args.docs or (DOCS if args.replay else LIVE_DOCS)
        if not args.replay and "INV-005" in docs:
            ap.error("use --replay to evaluate the course's untrusted-input case INV-005")
        inputs = samples(docs)
    if not (args.sweep or args.naive):
        args.sweep = args.naive = True
    fixture = Fixture(find_fixture()) if args.replay else None
    if fixture is not None and not fixture.entries:
        ap.error("recording unavailable")
    out = {"conditions": conditions(fixture)}
    if args.photo:
        out["manually_verified_amounts"] = labels
    if args.sweep:
        out["variants"] = {v: describe(v) for v in SWEEP}
        out["sweep"] = {v: run_variant(inputs, v, "grouped", fixture) for v in SWEEP}
    if args.naive:
        grouped = out["sweep"]["clean"] if args.sweep else run_variant(inputs, "clean", "grouped", fixture)
        single = run_variant(inputs, "clean", "naive", fixture)
        rows = []
        for g, n in zip(grouped["rows"], single["rows"]):
            rows.append({"doc": g["doc"], "grouped": g["outcome"], "naive": n["outcome"],
                         "grouped_s": g["elapsed_s"], "naive_s": n["elapsed_s"],
                         "grouped_failures": g["call_failures"], "naive_failures": n["call_failures"],
                         "grouped_out_tokens": max(c["output_tokens"] for c in g["calls"]),
                         "naive_out_tokens": n["calls"][0]["output_tokens"],
                         "grouped_trace_id": g["trace_id"], "naive_trace_id": n["trace_id"]})
        out["architecture"] = {"rows": rows}
    if args.photo:
        output = "artifacts/week09/photo_sweep.json"
    else:
        output = "artifacts/week09_break.json" if args.replay else "artifacts/week09/live_break.json"
    write_json(args.output or output, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
