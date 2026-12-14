"""Run the application. One request, or the whole gold set.

From the root of your repository:

    python -m app.run "My heating has been broken for three weeks."
    python -m app.run --subject "A. Muller" "When is my bin collected?"
    python -m app.run --route request "The badge reader is broken."
    python -m app.run --image labs/week09/images/INV-001.png "Post this."
    python -m app.run --batch                 # every gold case, unattended
    python -m app.run --batch --repeat 2      # twice, for consistency
    python -m app.run --stages                # installed stages and their status

Every request appends exactly one trace to `artifacts/traces.jsonl`, and the
command reads it back before it reports success. Run
`python -m project.verify` to validate the saved artifacts.

A run that ends in "error" or loses its trace exits 1. Intentional holds,
refusals and degraded results have their own trace outcomes and exit 0.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from project.contracts import GoldSet
from project.fixtures import load_or_reference
from project.trace import read_traces, utc_now

from . import pipeline
from . import vision

# Where a missing gold set falls back to, newest first. Each of these labs
# ships a reference copy in fixtures/reference/.
REFERENCE_LABS = ("week08_robustness_hitl", "week07_rag_pipeline",
                  "week06_memory_mcp_a2a", "week05_planner_multi_agent",
                  "week04_react_tool_use", "week03_routing_and_composition")


def print_stages() -> None:
    print(f"{'stage':<8}{'week':>5}   status")
    for name, s in pipeline.status().items():
        state = "STUB, " + s["does"] if s["stub"] else "built"
        if name == "plan" and not s["stub"]:
            state += " (planner active, reviewer disabled)"
        print(f"{name:<8}{s['week']:>5}   {state}")


def print_result(trace) -> None:
    """Display a single application run before reporting where its trace was saved."""
    print_stages()
    print()
    for step in trace.steps:
        tag = "stub" if step.detail.get("stub") else "    "
        ok = "ok " if step.ok else "ERR"
        hits = (f"   hits {step.detail['hits']}"
                if "hits" in step.detail else "")
        print(f"  {step.index:>2} {ok} {tag} {step.kind:<9} {step.name:<28}"
              f"{step.latency_ms:>8.1f} ms{hits}")
        if "public_preview" in step.detail:
            preview = step.detail["public_preview"]
            print(f"     memory.search (public synthetic corpus) hits={len(preview)}")
            for heading in preview:
                print(f"     {heading}")
    for event in trace.notes.get("guards", []):
        if event["action"] != "allow":
            print(f"  guard {event['channel']}  {event['action']}  {event['rule']}")
    print(f"\n{trace.output}\n")
    print(f"outcome  {trace.outcome}")
    print(f"case     {trace.case_id}   week {trace.week}   "
          f"model {trace.conditions.model}")
    print(f"mode     {trace.conditions.settings['inference']}")
    if trace.notes.get("error"):
        print(f"error    {trace.notes['error']}")


def load_goldset(path: str | None) -> tuple[GoldSet, str]:
    """Your own gold set, or the newest reference copy you have unpacked."""
    if path:
        return GoldSet.model_validate_json(
            Path(path).read_text(encoding="utf-8")), path
    for lab in REFERENCE_LABS:
        try:
            data, source = load_or_reference("goldset.json", lab=lab)
        except FileNotFoundError:
            continue
        return GoldSet.model_validate(data), (
            "own" if source == "own" else f"reference copy from {lab}")
    raise SystemExit(
        "No gold set found: artifacts/goldset.json is missing and no lab "
        "with a reference copy is unpacked under labs/. Pass --goldset.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.run",
                                 description=__doc__.splitlines()[0])
    ap.add_argument("request", nargs="?", help="the request text")
    ap.add_argument("--subject", help="include the public evidence preview for a named subject")
    ap.add_argument("--image", help="an image that comes with the request")
    recordings = ap.add_mutually_exclusive_group()
    recordings.add_argument("--vision-replay", action="store_true",
                            help="use course recordings for invoice images")
    recordings.add_argument("--recorded-invoice", action="append", metavar="CASE-ID",
                            help="batch only: replay this invoice and run the others live")
    ap.add_argument("--variant", type=vision.validate_variant, default="clean",
                    help="image transformation, e.g. scale=0.4")
    ap.add_argument("--route", choices=("request", "info", "status",
                                        "complaint", "other"),
                    help="skip the router and force this route")
    ap.add_argument("--case-id", help="the case this request answers")
    ap.add_argument("--week", type=int,
                    help="the week to record, default: the latest built stage")
    ap.add_argument("--unattended", action="store_true",
                    help="nobody answers the approval gate")
    ap.add_argument("--batch", action="store_true",
                    help="run every gold case, unattended")
    ap.add_argument("--goldset", help="a gold set file, default: your own")
    ap.add_argument("--repeat", type=int, default=1,
                    help="batch only: how many times to run each case")
    ap.add_argument("--batch-report", type=Path, metavar="FILE",
                    help="write the IDs and outcomes of this batch to a new JSON file")
    ap.add_argument("--stages", action="store_true",
                    help="list the stages and stop")
    args = ap.parse_args(argv)

    if args.stages:
        print_stages()
        return 0

    if args.repeat < 1:
        ap.error("--repeat must be positive")
    if not args.batch and (args.batch_report or args.goldset or args.repeat != 1):
        ap.error("--batch-report, --goldset and --repeat require --batch")
    if args.batch and any((args.request, args.subject, args.image, args.route, args.case_id)):
        ap.error("--batch reads requests from the gold set; single-request arguments do not apply")
    if args.image and (args.subject or args.route):
        ap.error("--subject and --route apply to text requests")
    if args.batch_report and (args.batch_report.exists() or not args.batch_report.parent.is_dir()):
        ap.error("--batch-report requires a new file in an existing directory")
    if args.variant != "clean" and not args.image:
        ap.error("--variant requires --image (batch cases declare their own variant)")
    if args.vision_replay and not (args.batch or args.image):
        ap.error("--vision-replay requires --image or --batch")
    if args.recorded_invoice and not args.batch:
        ap.error("--recorded-invoice requires --batch")
    replay = vision.Fixture(vision.find_fixture()) if args.vision_replay or args.recorded_invoice else None
    if args.batch:
        goldset, source = load_goldset(args.goldset)
        if args.recorded_invoice:
            known = {case.case_id for case in goldset.cases if case.image}
            unknown = set(args.recorded_invoice) - known
            if unknown:
                ap.error("no invoice case for " + ", ".join(sorted(unknown)))
        print(f"gold set: {len(goldset.cases)} cases, {source}, "
              f"run {args.repeat} time(s), unattended\n", flush=True)
        total = len(goldset.cases) * args.repeat
        indices = iter(range(1, total + 1))

        def progress(trace):
            print(f"{next(indices):>{len(str(total))}}/{total}  {trace.case_id:<16} "
                  f"{trace.outcome:<9} {trace.conditions.settings['inference']}", flush=True)

        started = time.monotonic()
        traces = pipeline.run_batch(goldset.cases, repeat=args.repeat,
                                    week=args.week, vision_replay=replay,
                                    replay_cases=set(args.recorded_invoice or ()), on_trace=progress)
        on_disk = {t.trace_id for t in read_traces()}
        lost = [t.trace_id for t in traces if t.trace_id not in on_disk]
        counts = Counter(t.outcome for t in traces)
        print("  ".join(f"{o} {n}" for o, n in sorted(counts.items())))
        stubbed = traces[0].notes["stubbed"] if traces else []
        print(f"stubs: {', '.join(stubbed) or 'none'}")
        print(f"{len(traces)} traces appended to artifacts/traces.jsonl")
        if lost:
            print(f"FAIL: {len(lost)} traces were not read back")
            return 1
        if args.batch_report:
            size = len(goldset.cases)
            report = {"completed_at": utc_now(), "revision": pipeline.SKELETON_VERSION,
                      "elapsed_s": round(time.monotonic() - started, 2),
                      "cases_per_pass": size, "passes": args.repeat,
                      "trace_ids": [t.trace_id for t in traces], "counts": dict(counts),
                      "pass_outcomes": [dict(Counter(t.outcome for t in traces[i*size:(i+1)*size]))
                                        for i in range(args.repeat)]}
            with args.batch_report.open("x", encoding="utf-8") as file:
                json.dump(report, file, indent=2)
                file.write("\n")
            print(f"Batch report written to {args.batch_report}")
        return 1 if counts.get("error") else 0

    if not args.request:
        ap.error("give a request, or --batch, or --stages")

    trace = pipeline.handle(args.request, case_id=args.case_id,
                            subject=args.subject, image=args.image,
                            route=args.route, week=args.week,
                            unattended=args.unattended, variant=args.variant, vision_replay=replay)
    print_result(trace)

    if trace.trace_id not in {t.trace_id for t in read_traces()}:
        print("FAIL: the trace was not read back from artifacts/traces.jsonl")
        return 1
    print(f"trace    {trace.trace_id}, appended to artifacts/traces.jsonl")
    return 1 if trace.outcome == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
