"""Read the project evidence through its original contracts."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from project.contracts import GOLDSET_PATH, TRACES_PATH, GoldSet
from project.trace import read_traces, repo_root

REFERENCE_TRACES = Path(__file__).resolve().parents[1] / "fixtures" / "reference_traces.jsonl"


def traces_path() -> tuple[Path, bool]:
    own = repo_root() / TRACES_PATH
    if own.is_file() and own.read_text(encoding="utf-8").strip():
        return own, False
    return REFERENCE_TRACES, True


def source_of(trace: dict) -> str:
    return trace["notes"].get("source", "lab")


def load_traces(week: int | None = None, source: str | None = None) -> list[dict]:
    path, _ = traces_path()
    rows = []
    for record in read_traces(path=path, week=week):
        row = record.model_dump()
        if source is not None and source_of(row) != source:
            continue
        if (row["week"] == 5 and source_of(row) == "lab"
                and set(row["conditions"]["settings"]) == {"architecture"}
                and row["started_at"][:10] in {"2026-11-09", "2026-12-01"}):
            # The first batches predate max_tokens logging. Unknown stays unknown.
            row["conditions"]["settings"].setdefault("max_tokens", None)
        if (row["week"] == 9 and source_of(row) == "lab"
                and row["conditions"]["settings"].get("replay") is True
                and set(row["conditions"]["settings"]) == {"replay", "variant", "architecture", "context_length"}
                and row["started_at"] <= "2026-12-06T12:58:26+00:00"):
            # The course recording omitted its output budget; live runs log theirs.
            row["conditions"]["settings"].setdefault("max_output_tokens", None)
        rows.append(row)
    return rows


def load_goldset(path: Path | None = None) -> list[dict]:
    data = (path if path is not None else repo_root() / GOLDSET_PATH).read_bytes()
    return [case.model_dump() for case in GoldSet.model_validate_json(data).cases]


def forced_route(trace: dict) -> str | None:
    configured = trace["conditions"]["settings"].get("forced_route")
    if configured:
        return configured
    return trace["notes"].get("route") if trace["notes"].get("route_forced") else None


def by_case(traces: list[dict]) -> dict[tuple, list[dict]]:
    groups = defaultdict(list)
    for trace in traces:
        settings = trace["conditions"]["settings"]
        notes = trace["notes"]
        # Execution mode and role are cohort boundaries, including manual CLI tests.
        # The invoice writer embeds the perturbation in its display string.
        # The document ID is its stable input, while variant is a condition.
        content = None if trace["week"] == 9 and source_of(trace) == "lab" else trace["input"]
        if notes.get("gold_input_sha256"):
            content = notes["gold_input_sha256"]
        key = (trace["week"], source_of(trace), trace["case_id"], content,
               settings.get("replay"), settings.get("inference"),
               notes.get("unattended"), forced_route(trace))
        groups[key].append(trace)
    return groups


def condition_of(trace: dict) -> str:
    conditions = trace["conditions"].copy()
    # The timestamp identifies the observation, not an experimental setting.
    conditions.pop("run_date", None)
    if source_of(trace) == "app" and conditions["settings"].get("configured_models"):
        # Executed stages can differ as an outcome, even with identical configuration.
        conditions["model"] = conditions["settings"]["configured_models"]
    if forced_route(trace):
        conditions["forced_route"] = forced_route(trace)
    return json.dumps(conditions, sort_keys=True, ensure_ascii=False)
