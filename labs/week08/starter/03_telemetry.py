"""Export an offline retry, keyword fallback and resumed approval in one SDK trace."""

import argparse
import json
import tempfile
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from faults import FaultPlan
from graph import build, initial
from project.trace import repo_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=repo_root() / "artifacts/week08/telemetry.json")
    target = parser.parse_args().out
    if target.exists():
        parser.error("Choose a fresh --out path to preserve the previous trace.")
    provider = TracerProvider(resource=Resource.create({"service.name": "week08-local"}))
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    case = "synthetic-otel"
    cfg = {"configurable": {"thread_id": case}}
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "checkpoints.sqlite"
        with SqliteSaver.from_conn_string(str(db)) as saver:
            graph = build(FaultPlan.parse("search:timeout@1.0", seed=42), saver)
            with trace.get_tracer(__name__).start_as_current_span(
                "week08.case", attributes={"case.id": case}
            ):
                paused = graph.invoke(initial(case, "parking vignette"), cfg)
                assert paused["__interrupt__"] and not paused["submitted"]
                done = graph.invoke(Command(resume={"verdict": "approve", "by": "synthetic-otel"}), cfg)
                assert done["submitted"]
    provider.force_flush()
    spans = exporter.get_finished_spans()
    ids = {span.context.trace_id for span in spans}
    names = {span.name for span in spans}
    assert len(ids) == 1 and {"recovery.backoff", "recovery.fallback", "approval.gate"} <= names
    payload = {"trace_id": format(next(iter(ids)), "032x"), "scenario": "search:timeout@1.0",
               "seed": 42, "resume": "programmatic, same process", "submitted": done["submitted"],
               "spans": [json.loads(span.to_json()) for span in spans]}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as file:
        json.dump(payload, file, indent=2)
        file.write("\n")
    provider.shutdown()
    print(f"{len(spans)} spans in trace {payload['trace_id']}; wrote {target}")


if __name__ == "__main__":
    main()
