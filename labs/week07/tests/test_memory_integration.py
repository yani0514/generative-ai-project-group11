"""Offline tests for public retrieval and the private Week 6 search contract."""

import sys
from pathlib import Path

from app import chunking, corpus_loader, run, search
from app.retrieval import DenseIndex
from labs.week06.starter.memory import MemoryStore
from labs.week07.starter import retrieval


def test_application_uses_the_root_corpus_and_shared_algorithms():
    root = Path(__file__).resolve().parents[3]
    assert corpus_loader.CORPUS == root / "corpus"
    originals = {p.name: p.read_bytes() for p in (root / "labs/week07/corpus").glob("*.md")}
    assert len(originals) == 10
    assert {p.name: p.read_bytes() for p in corpus_loader.CORPUS.glob("*.md")} == originals
    assert DenseIndex is retrieval.DenseIndex
    assert search.load_chunks is chunking.load_chunks
    sections = corpus_loader.load_sections()
    assert chunking.load_chunks(600, 80) == chunking.chunk_sections(sections, 600, 80)


def test_private_semantic_scope_replacement_and_deletion(tmp_path, monkeypatch):
    embedded = []

    def embed(texts):
        embedded.extend(texts)
        return [[1., 0.] if "bicycle" in t or "bike" in t else [0., 1.] for t in texts]

    monkeypatch.setattr(retrieval, "embed", embed)
    store = MemoryStore(tmp_path / "memory.json")
    bike = "My bicycle is in the garage."
    old = store.write("Alice", "transport", bike)
    store.write("Bob", "transport", "Another resident's bicycle is by the canal.")
    store.write("Alice", "appointment", "The appointment is on Monday.")
    query = "Where do I park my bike?"
    assert store.search("Alice", query) == [bike]
    assert query in embedded
    assert all("canal" not in text for text in embedded)

    updated = "My bicycle is now in the shed."
    current = store.write("Alice", "transport", updated)
    reloaded = MemoryStore.load(store.path)
    assert reloaded.forget(old) is False
    assert reloaded.search("Alice", query) == [updated]
    assert reloaded.forget(current)
    assert MemoryStore.load(store.path).search("Alice", query) == []


def test_public_cli_queries_only_a_reused_public_index(tmp_path, monkeypatch, capsys):
    indexed = []
    queries = []
    public = search.Chunk("public1", "RB-ARRIVEE", "Deadline", "Deadline\nPublic information")

    class Index:
        def __init__(self, chunks, name):
            indexed.append(chunks)

        def search(self, query, k):
            queries.append((query, k))
            return [public]

    def reject_private_read(*args):
        raise AssertionError("The public CLI opened the resident store.")

    monkeypatch.setattr(MemoryStore, "load", reject_private_read)
    monkeypatch.setattr(search, "load_chunks", lambda size, overlap: [public])
    monkeypatch.setattr(search, "DenseIndex", Index)
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(run.pipeline.router, "respond", lambda *args: ("OK", {}))
    monkeypatch.setattr(sys, "argv", ["app.run", "--subject", "Alice", "--route", "other", "address"])
    search.public_index.cache_clear()
    try:
        run.main()
        run.main()
        assert indexed == [[public]]
        assert queries == [("address", 5), ("address", 5)]
        output = capsys.readouterr().out
        assert output.count("hits=1") == 2 and output.count("[RB-ARRIVEE]") == 2
    finally:
        search.public_index.cache_clear()
