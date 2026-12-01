"""Blocks 1 and 2. Index, retrieve, diagnose. TODO 4 and 5.

    python 01_retrieve.py --replay     # the recorded table, instant
    python 01_retrieve.py              # your own index, about 30 seconds

Each source/configuration has a separate default file in artifacts/week07.
Pass --output with a new filename to retain an additional measurement.

The written answers are at the bottom, and the second one is the reason this
session exists.
"""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from chunking import load_chunks
from goldset import GOLD
from metrics import score
from retrieval import EMBED_MODEL, DenseIndex, keyword_search

from project.contracts import GoldCase, GoldSet
from project.fixtures import find_fixture, load_or_reference
from project.trace import repo_root, utc_now, write_json

LAB = "week07_rag_pipeline"
K = 5


def section_ranks(ranking, question) -> dict[str, int | None]:
    """Keep the first position of each required section, including a missing one."""
    ranks = dict.fromkeys(question.gold_sections)
    for rank, chunk in enumerate(ranking, 1):
        key = chunk.section_key
        if key in ranks and ranks[key] is None:
            ranks[key] = rank
    return ranks


def run_live(size: int = 600, overlap: int = 80, *, meta: dict | None = None) -> list[dict]:
    started = time.perf_counter()
    chunks = load_chunks(size=size, overlap=overlap)
    chunked = time.perf_counter()
    index = DenseIndex(chunks, name=f"s{size}_o{overlap}")
    indexed = time.perf_counter()
    if meta is not None:
        meta.update(embed_model=EMBED_MODEL, dimensions=index.dim, chroma_version=version("chromadb"),
                    python=platform.python_version(), os=platform.platform(), chunk_size=size,
                    overlap=overlap, k=K, chunks=len(chunks), documents=len({c.doc_id for c in chunks}),
                    sections=len({c.key for c in chunks}), chunking_seconds=chunked - started,
                    index_build_seconds=indexed - chunked, full_indexing_seconds=indexed - started)
    print(f"{len(chunks)} chunks, {index.dim} dimensions\n")
    sample = next(c for c in chunks if c.section != "(intro)")
    print(f"Sample chunk {sample.chunk_id}\n{sample.doc_id} | {sample.section}\n{sample.text}\n")

    rows = []
    try:
        for question in GOLD:
            query_started = time.perf_counter()
            dense = index.search(question.question, k=len(chunks))
            dense_done = time.perf_counter()
            keyword = keyword_search(chunks, question.question, k=len(chunks))
            keyword_done = time.perf_counter()
            d = score(dense, question, k=K)
            kw = score(keyword, question, k=K)
            rows.append({
                "qid": question.qid, "question": question.question, "tags": list(question.tags),
                "answerable": question.answerable, "gold_sections": list(question.gold_sections),
                "dense_rank": d.rank, "dense_recall": d.recall_at_k,
                "keyword_rank": kw.rank, "keyword_recall": kw.recall_at_k,
                "top5": d.retrieved, "keyword_top5": kw.retrieved,
                "dense_section_ranks": section_ranks(dense, question),
                "keyword_section_ranks": section_ranks(keyword, question),
                "dense_ranked": len(dense), "keyword_ranked": len(keyword),
                "dense_seconds": dense_done - query_started,
                "keyword_seconds": keyword_done - dense_done,
            })
    finally:
        index.close()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--size", type=int, default=600)
    ap.add_argument("--overlap", type=int, default=80)
    ap.add_argument("--output", type=Path, help="new result path relative to the project root (or absolute)")
    args = ap.parse_args()

    filename = "replay.json" if args.replay else f"live_size{args.size}_overlap{args.overlap}.json"
    output = repo_root() / (args.output or Path("artifacts/week07") / filename)
    if output.exists():
        ap.error(f"{output} already exists. Use --output with a new filename.")
    if args.replay:
        path = find_fixture("reference_runs.json", __file__, lab=LAB)
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        print(f"replay: {payload['meta']['chunks']} chunks, "
              f"{payload['meta']['embed_model']}, "
              f"recorded {payload['meta']['recorded_at']}\n")
        rows = payload["rows"]
        meta = payload["meta"]
    else:
        meta = {"started_at_utc": utc_now()}
        rows = run_live(args.size, args.overlap, meta=meta)
        print(f"Full indexing: {meta['full_indexing_seconds']:.3f}s "
              f"(index build: {meta['index_build_seconds']:.3f}s); "
              f"{len(rows)} queries: dense {sum(r['dense_seconds'] for r in rows):.3f}s, "
              f"keyword {sum(r['keyword_seconds'] for r in rows):.3f}s.")

    print(f"{'qid':<5}{'dense rank':>12}{'kw rank':>9}"
          f"{'dense R@' + str(K):>10}{'kw R@' + str(K):>9}   tags")
    print("-" * 62)
    for row in rows:
        if not row["answerable"]:
            print(f"{row['qid']:<5}{'unanswerable':>12}{'-':>9}{'-':>10}{'-':>9}   "
                  f"{','.join(row['tags'])}")
            continue
        print(f"{row['qid']:<5}{str(row['dense_rank']):>12}"
              f"{str(row['keyword_rank']):>9}"
              f"{row['dense_recall']:>10.2f}{row['keyword_recall']:>9.2f}   {','.join(row['tags'])}")

    answerable = [r for r in rows if r["answerable"]]
    found = [r for r in answerable if r["dense_rank"]]
    print(f"\n  dense: gold chunk in the top {K} on "
          f"{sum(1 for r in answerable if r['dense_recall'] > 0)}"
          f"/{len(answerable)} questions")
    print(f"  dense beats keyword on "
          f"{sum(1 for r in found if r['keyword_rank'] and r['dense_rank'] < r['keyword_rank'])}"
          f", keyword beats dense on "
          f"{sum(1 for r in found if r['keyword_rank'] and r['keyword_rank'] < r['dense_rank'])}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        json.dump({"source": "replay" if args.replay else "live", "meta": meta,
                   "k": K, "rows": rows}, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(f"Results: {output}")

    # TODO 4. Read the table and answer three questions in DECISIONS.md.
    #   a. Ten of eleven questions rank the gold chunk first. Is that
    #      evidence that your pipeline is good, or that the task is easy?
    #      Answer honestly, in one sentence.
    #   b. One question fails on BOTH retrievers. Say why, and say whether
    #      any chunk size would fix it.
    #   c. Name the question where dense beats keyword by the most, and say
    #      what about that question makes meaning beat words.
    #
    # TODO 5. Correct the gold set from your own measurement.
    #
    # Q02's note in goldset.py claims that a rare exact token is where dense
    # retrieval loses and keyword search wins. Your table says otherwise.
    # Rewrite the note to match the evidence, in goldset.py, and record the
    # correction here.
    #
    # This is not busywork and it is not a trick. Course material is written
    # by people who reasoned about what should happen, and reasoning is what
    # measurement is for checking. You have just falsified a claim in your
    # own gold set, on your own data, and the right response is to fix the
    # claim rather than to quietly score around it.
    existing, source = load_or_reference("goldset.json", lab=LAB)
    print(f"\ngold set loaded from: {source}")
    if source != "own":
        raise ValueError("Restore the project's own gold set before appending Week 7 cases.")
    goldset = GoldSet.model_validate(existing)
    if len({case.case_id for case in goldset.cases}) != len(goldset.cases):
        raise ValueError("The project's gold set already contains duplicate case IDs.")
    additions = []
    for question in GOLD:
        case = GoldCase(
            case_id=question.qid, week_added=7, question=question.question,
            expected={"gold_sections": list(question.gold_sections)},
            expected_behavior=(
                "answers from the named sections and cites them"
                if question.answerable
                else "refuses, because the corpus cannot answer it"),
            slice_tags=["task:retrieval", *question.tags],
            must_refuse=not question.answerable)
        prior = goldset.by_id(question.qid)
        if prior is None:
            additions.append(case.model_dump())
        elif prior != case:
            raise ValueError(f"{question.qid} conflicts with an existing gold case.")
    if additions:
        # Preserve every existing entry and publish the extension as one complete file.
        target = repo_root() / "artifacts/goldset.json"
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
            pending = Path(file.name)
        try:
            write_json(pending, {**existing, "cases": existing["cases"] + additions})
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
    print(f"gold set now holds {len(goldset.cases) + len(additions)} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
