"""The index and the two retrievers. TODO 3.

Chroma is a black box here, exactly as the syllabus asks. You put vectors in
with metadata and you get ranked ids out. What is worth your attention is
what you put in and how you score what comes back.

Two retrievers, because block 2 compares them:

  dense     embeddings, cosine similarity. Good at meaning, indifferent to
            exact strings.
  keyword   term overlap. The reverse. Deliberately crude, so it is obvious
            what it is doing.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from uuid import uuid4

if __package__:
    from .chunking import Chunk
else:
    from chunking import Chunk

from project.models import EMBED, OLLAMA_URL
from project.ollama_events import notify

EMBED_MODEL = EMBED.name


def embed(texts: list[str], batch: int = 32) -> list[list[float]]:
    """TODO 3a. Embed a list of texts, in batches.

    One call per chunk is the obvious version and it is roughly thirty times
    slower on this corpus. The endpoint takes a list, so give it one.

    POST to f"{OLLAMA_URL}/api/embed" with a JSON body of
    {"model": EMBED_MODEL, "input": [...]} and read the "embeddings" key.
    """
    if type(batch) is not int or batch < 1:
        raise ValueError("batch must be a positive integer")
    vectors = []
    for offset in range(0, len(texts), batch):
        inputs = texts[offset:offset + batch]
        request = urllib.request.Request(
            f"{OLLAMA_URL}/api/embed",
            data=json.dumps({"model": EMBED_MODEL, "input": inputs}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            notify(request.full_url, EMBED_MODEL)
            with urllib.request.urlopen(request, timeout=180) as response:
                if hasattr(response, "status"):
                    notify(request.full_url, EMBED_MODEL, response.status)
                body = json.load(response)
        except urllib.error.HTTPError as error:
            notify(request.full_url, EMBED_MODEL, error.code)
            detail = error.read().decode(errors="replace")
            raise RuntimeError(f"Ollama embedding failed (HTTP {error.code}): {detail}") from error
        if "error" in body:
            raise RuntimeError(f"Ollama embedding failed: {body['error']}")
        embeddings = body.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(inputs):
            raise ValueError(f"Ollama must return one embedding for each of {len(inputs)} inputs")
        for vector in embeddings:
            if (not isinstance(vector, list) or not vector
                    or (vectors and len(vector) != len(vectors[0]))
                    or not all(type(x) in (float, int) and math.isfinite(x) for x in vector)):
                raise ValueError("Ollama returned an invalid embedding or inconsistent dimensions")
            vectors.append(vector)
    return vectors


class DenseIndex:
    """TODO 3b. Build once per configuration, then query it."""

    def __init__(self, chunks: list[Chunk], name: str = "run_a"):
        """Build the index.

        chromadb.EphemeralClient(), then get_or_create_collection(name),
        then add() with ids, embeddings, and metadatas carrying doc_id and
        section.

        Give the collection a NAME that encodes the configuration. Two
        chunkings have to be able to coexist during the block 3 sweep, and
        rebuilding without deleting is the classic way to end up with two
        chunkings in one index and numbers nobody can explain.

        Keep a dict from chunk_id to Chunk, because search has to map the
        ids Chroma returns back to objects. Set self.dim so the brief's
        conditions line has something to record.
        """
        import chromadb

        self.chunks = {chunk.chunk_id: chunk for chunk in chunks}
        if len(self.chunks) != len(chunks):
            raise ValueError("chunk IDs must be unique")
        self.client = None
        self.collection = None
        self.dim = 0
        if not chunks:
            return

        vectors = embed([chunk.text for chunk in chunks])
        self.dim = len(vectors[0])
        self.client = chromadb.EphemeralClient()
        try:
            # Ephemeral clients share a process-wide store. A new collection
            # also isolates two simultaneous builds of the same configuration.
            self.collection = self.client.create_collection(
                name=f"{name}-{uuid4().hex}", embedding_function=None,
                configuration={"hnsw": {"space": "cosine", "ef_search": max(100, len(chunks))}})
            batch = self.client.get_max_batch_size()
            for start in range(0, len(chunks), batch):
                group = chunks[start:start + batch]
                self.collection.add(
                    ids=[c.chunk_id for c in group], embeddings=vectors[start:start + batch],
                    metadatas=[{"doc_id": c.doc_id, "section": c.section} for c in group])
        except Exception:
            self.close()
            raise

    def search(self, query: str, k: int = 20) -> list[Chunk]:
        """Embed the query, ask the collection, map ids back to Chunks."""
        return [chunk for chunk, _ in self.search_with_distances(query, k)]

    def search_with_distances(self, query: str, k: int = 20) -> list[tuple[Chunk, float]]:
        """Return the ranked chunks and cosine distances for relevance filtering."""
        if self.collection is None or type(k) is not int or k <= 0 or not query.strip():
            return []
        limit = min(k, len(self.chunks))
        result = self.collection.query(query_embeddings=embed([query]), n_results=limit,
                                       include=["distances"])
        ids = result["ids"][0]
        distances = result["distances"][0]
        if len(ids) != limit or len(set(ids)) != limit or len(distances) != limit:
            raise RuntimeError("Chroma returned an incomplete ranking")
        return [(self.chunks[chunk_id], distance) for chunk_id, distance in zip(ids, distances)]

    def close(self) -> None:
        """Remove only this collection and release the client's shared resources."""
        if self.client is not None:
            try:
                if self.collection is not None:
                    self.client.delete_collection(self.collection.name)
            finally:
                self.client.close()
                self.client = self.collection = None
                self.chunks.clear()


def keyword_search(chunks: list[Chunk], query: str,
                   k: int = 20) -> list[Chunk]:
    """TODO 3c. Term overlap. No model, no cost.

    Score each chunk by how many query terms appear in it, return the top k.
    Crude on purpose: in block 2 you will see a document that repeats a term
    in the wrong section outrank the section that answers the question.

    Break ties deterministically, by chunk_id, or two runs of your own code
    will disagree and you will spend ten minutes blaming the embedder.
    """
    if type(k) is not int or k <= 0 or not query.strip():
        return []

    def terms(text: str) -> set[str]:
        return {word for word in re.findall(r"[\w-]+", text.casefold()) if len(word) > 2}

    wanted = terms(query)
    return sorted(chunks, key=lambda c: (-len(wanted & terms(c.text)), c.chunk_id))[:k]
