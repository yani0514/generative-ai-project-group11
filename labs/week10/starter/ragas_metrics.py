"""Measure reference-free faithfulness for three archived municipal app answers."""

from __future__ import annotations

import asyncio
from collections import Counter
import hashlib
from importlib.metadata import version
import json
import math
import os
import time

from loader import load_traces, repo_root
from labs.week07.starter.chunking import load_chunks
from project.trace import utc_now, write_json

MODEL = "qwen3:4b-instruct"
BASE_URL = "http://127.0.0.1:11434/v1"
RETRIEVAL = "artifacts/week07/live_size1200_overlap120.json"
# Real archived outputs with a superseded price, a disputed form and a short fee answer.
TRACE_IDS = {"d5d29ce471e6", "5424d9793471", "260ee59de3d8"}


def archived_examples() -> list[dict]:
    artifact = json.loads((repo_root() / RETRIEVAL).read_bytes())
    queries = {row["qid"]: row for row in artifact["rows"]}
    chunks = {c.chunk_id: c for c in load_chunks(artifact["meta"]["chunk_size"],
                                                  artifact["meta"]["overlap"])}
    section_counts = Counter(c.key for c in chunks.values())
    traces = [t for t in load_traces(week=8, source="app") if t["trace_id"] in TRACE_IDS]
    if {t["trace_id"] for t in traces} != TRACE_IDS:
        raise ValueError("The archived project answer traces for this comparison are missing")
    examples = []
    for t in traces:
        row = queries[t["case_id"]]
        step = next(s for s in t["steps"] if s["name"] == "memory.search")
        ids = row["top5"][:t["conditions"]["settings"]["evidence_k"]]
        texts = [chunks[key] for key in ids]
        headings = [f"[{c.doc_id}] {c.section}" for c in texts]
        if any(section_counts[c.key] != 1 for c in texts):
            raise ValueError(f"{t['case_id']}: a section heading identifies multiple chunks")
        if headings != step["detail"]["sources"] or row["question"] != t["input"]:
            raise ValueError(f"{t['case_id']}: retrieval recording no longer matches the app trace")
        contexts = [f"[{c.doc_id}] {c.text}" for c in texts]
        examples.append({"case_id": t["case_id"], "trace_id": t["trace_id"],
                         "question": t["input"], "answer": t["output"], "chunk_ids": ids,
                         "contexts": contexts, "additional_tool_calls": [
                             name for step in t["steps"] if step["name"] == "agent.run_task"
                             for name in step["detail"].get("tool_calls", [])]})
    return examples


async def main() -> int:
    os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")
    import httpx
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.metrics.collections import Faithfulness

    start = time.perf_counter()
    rows = []
    requests = 0

    async def count_chat(request):
        nonlocal requests
        if request.url.path == "/v1/chat/completions":
            requests += 1

    http = httpx.AsyncClient(timeout=httpx.Timeout(240.0, connect=10.0),
                             event_hooks={"request": [count_chat]})
    async with AsyncOpenAI(base_url=BASE_URL, api_key="ollama", http_client=http) as client:
        response = await http.get(BASE_URL.removesuffix("/v1") + "/api/tags")
        response.raise_for_status()
        installed = next(r for r in response.json()["models"] if r["name"] == MODEL)
        metric = Faithfulness(llm=llm_factory(MODEL, provider="openai", client=client,
                                               temperature=0.0))
        for row in archived_examples():
            before = time.perf_counter()
            initial_requests = requests
            contexts = row.pop("contexts")
            result = await metric.ascore(user_input=row["question"], response=row["answer"],
                                         retrieved_contexts=contexts)
            row["context_sha256"] = [hashlib.sha256(c.encode()).hexdigest() for c in contexts]
            row["score"] = float(result.value) if math.isfinite(result.value) else None
            row["model_requests"] = requests - initial_requests
            row["seconds"] = time.perf_counter() - before
            rows.append(row)
            print(f"{row['case_id']} {row['score']} ({row['seconds']:.1f} s)", flush=True)
    write_json("artifacts/week10_faithfulness.json", {
        "source": "live local judge on archived Week 8 answers and Week 7 retrieved chunks",
        "scope": "initial memory.search evidence only",
        "evaluated_at": utc_now(), "model": MODEL, "model_digest": installed["digest"],
        "model_requests": requests, "endpoint": BASE_URL, "temperature": 0.0,
        "ragas": version("ragas"), "retrieval_artifact": RETRIEVAL, "k": 3,
        "elapsed_seconds": time.perf_counter() - start, "rows": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
