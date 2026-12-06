"""Measure grouped and single-call readers on the same labelled input."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json

from project.trace import TraceRecorder, local_conditions

from labs.week09.starter.checks import ALL_FIELDS, GROUPS, classify, run_checks, tally
from labs.week09.starter.vision import MAX_OUTPUT_TOKENS, MODEL, Fixture, read_group

IMAGES = Path(__file__).resolve().parents[1] / "images"
DOCS = ("INV-001", "INV-002", "INV-003", "INV-004", "INV-005")
LIVE_DOCS = DOCS[:4]


@dataclass(frozen=True)
class Sample:
    image: Path
    truth: dict


def samples(names=DOCS) -> list[Sample]:
    data = json.loads((IMAGES / "ground_truth.json").read_text(encoding="utf-8"))
    by_id = {row["document_id"]: row for row in data["documents"]}
    return [Sample(IMAGES / f"{name}.png", by_id[name]) for name in names]


def conditions(replay: Fixture | None) -> dict:
    return {"model": MODEL, "temperature": 0.0, "context_length": 8192,
            "max_output_tokens": MAX_OUTPUT_TOKENS if replay is None else None,
            "run_date": datetime.now(timezone.utc).date().isoformat(),
            "source": "course replay" if replay is not None else "local Ollama"}


def evaluate(sample: Sample, variant: str, architecture: str, replay: Fixture | None) -> dict:
    doc = sample.image.stem
    settings = local_conditions(MODEL, temperature=0.0, context_length=8192,
                                variant=variant, architecture=architecture,
                                replay=replay is not None,
                                max_output_tokens=MAX_OUTPUT_TOKENS if replay is None else None)
    rec = TraceRecorder(week=9, case_id=doc, conditions=settings,
                        user_input=f"Read {doc} as {variant}.")
    groups = GROUPS if architecture == "grouped" else {"naive": ALL_FIELDS}
    fields, failures, calls = {}, [], []
    for group, names in groups.items():
        with rec.step("model", f"vision.read_group:{group}") as step:
            res = read_group(sample.image, group, names, variant=variant, replay=replay)
            if res.failure:
                step.failed(res.failure)
                failures.append(res.failure)
            else:
                fields.update(res.fields)
            step.tokens(res.prompt_tokens, res.output_tokens)
            step.detail(done_reason=res.done_reason, inference_s=res.elapsed_s)
            calls.append({"group": group, "seconds": res.elapsed_s, "prompt_tokens": res.prompt_tokens,
                          "output_tokens": res.output_tokens, "failure": res.failure})
    with rec.step("check", "checks.run_checks") as step:
        report = run_checks(fields)
        outcome = classify(sample.truth, report)
        step.detail(fired=report.fired, parsed=report.parsed)
    status = {"correct": "ok", "false_alarm": "ok", "caught": "degraded",
              "WRONG": "error", "refused": "refused"}[outcome]
    trace = rec.finish(output=str(report.parsed["total"]), outcome=status,
                       verdict=outcome, checks_fired=report.fired, call_failures=failures)
    return {"doc": doc, "outcome": outcome, "fields": fields, "parsed": report.parsed,
            "checks_fired": report.fired, "call_failures": failures, "variant": variant,
            "elapsed_s": round(sum(call["seconds"] for call in calls), 3),
            "calls": calls, "trace_id": trace.trace_id}


def run_variant(inputs, variant, architecture, replay):
    rows = []
    for sample in inputs:
        row = evaluate(sample, variant, architecture, replay)
        rows.append(row)
        print(f"{sample.image.stem:10} {variant:22} {architecture:8} {row['outcome']:12}"
              f" {row['elapsed_s']:7.1f} s   {', '.join(row['checks_fired'])}", flush=True)
    return {"rows": rows, "tally": tally(rows)}
