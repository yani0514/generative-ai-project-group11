"""Offline retriever contracts. Dense tests use real in-memory Chroma with fixed vectors."""

import io
import json
import random

import pytest

from labs.week07.starter import retrieval
from labs.week07.starter.chunking import Chunk


def test_embed_preserves_batch_order(monkeypatch):
    calls = []

    def endpoint(request, timeout):
        body = json.loads(request.data)
        assert request.full_url == f"{retrieval.OLLAMA_URL}/api/embed"
        assert body["model"] == retrieval.EMBED_MODEL
        assert timeout > 0
        calls.append(body["input"])
        return io.BytesIO(json.dumps({"embeddings": [[int(t), 1] for t in body["input"]]}).encode())

    monkeypatch.setattr(retrieval.urllib.request, "urlopen", endpoint)
    assert retrieval.embed([]) == []
    assert retrieval.embed(["0", "1", "2"], batch=2) == [[0, 1], [1, 1], [2, 1]]
    assert calls == [["0", "1"], ["2"]]
    with pytest.raises(ValueError, match="batch"):
        retrieval.embed(["0"], batch=0)


@pytest.mark.parametrize("body", [
    {"embeddings": [[1]]},
    {"embeddings": [[], []]},
    {"embeddings": [[1, 2], [3]]},
    {"embeddings": [[1, 2], [3, "bad"]]},
])
def test_embed_rejects_bad_response(monkeypatch, body):
    monkeypatch.setattr(retrieval.urllib.request, "urlopen",
                        lambda *args, **kwargs: io.BytesIO(json.dumps(body).encode()))
    with pytest.raises(ValueError, match="embedding"):
        retrieval.embed(["one", "two"])


def test_keyword_ranks_distinct_terms_then_ids():
    chunks = [Chunk("c", "one", "C", "CAR car car"), Chunk("b", "two", "B", "car"),
              Chunk("a", "two", "A", "A parking permit for a car"), Chunk("d", "one", "D", "garden")]
    assert retrieval.keyword_search(chunks, "CAR, parking!", 9) == [chunks[i] for i in (2, 1, 0, 3)]
    assert retrieval.keyword_search(chunks[::-1], "car", 2) == [chunks[2], chunks[1]]
    for k in (0, -1, 1.5, True):
        assert retrieval.keyword_search(chunks, "car", k) == []
    assert retrieval.keyword_search(chunks, " ", 3) == []


def test_cosine_ranking_metadata_and_index_lifetime(monkeypatch):
    # L2 ranks the short diagonal vector first; cosine ranks the long parallel vector first.
    vectors = {"parallel": [10, 0], "diagonal": [1, 1], "ask": [1, 0], "opposite": [-1, 0]}
    monkeypatch.setattr(retrieval, "embed", lambda texts: [vectors[t] for t in texts])
    first = Chunk("shared-id", "public", "section one", "parallel")
    second = Chunk("another-id", "public", "section two", "diagonal")
    private = Chunk("shared-id", "owner", "fact-handle", "opposite")
    original = retrieval.DenseIndex([first, second], "same-name")
    try:
        isolated = retrieval.DenseIndex([private], "same-name")
        try:
            assert original.dim == isolated.dim == 2
            assert original.search("ask", 8) == [first, second]
            assert original.search_with_distances("ask", 1)[0][1] == pytest.approx(0)
            assert isolated.search("ask") == [private]
            assert isolated.collection.get(include=["metadatas"])["metadatas"] == [
                {"doc_id": "owner", "section": "fact-handle"}]
            collection_name = isolated.collection.name
        finally:
            isolated.close()
        assert collection_name not in [c.name for c in original.client.list_collections()]
        assert original.search("ask", 1) == [first]
        for k in (0, -1, 1.5, True):
            assert original.search("ask", k) == []
        assert original.search(" ") == []
    finally:
        original.close()
    empty = retrieval.DenseIndex([])
    assert empty.dim == 0 and empty.search("ask") == []
    empty.close()
    with pytest.raises(ValueError, match="unique"):
        retrieval.DenseIndex([first, first])


def test_full_dense_ranking_over_one_hundred_chunks(monkeypatch):
    rng = random.Random(7)
    vectors = {str(i): [rng.random() for _ in range(12)] for i in range(180)}
    chunks = [Chunk(key, "doc", key, key) for key in vectors]
    monkeypatch.setattr(retrieval, "embed", lambda texts: [vectors[t] for t in texts])
    index = retrieval.DenseIndex(chunks, "full-ranking")
    try:
        result = index.search("14", k=len(chunks))
        assert result[0] == chunks[14]
        assert len(result) == len(chunks) and set(result) == set(chunks)
    finally:
        index.close()
