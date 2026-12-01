"""Public corpus and subject-scoped fact retrieval using the Week 7 index."""

from functools import lru_cache

from .chunking import Chunk, chunk_sections, load_chunks
from .corpus_loader import Section
from .retrieval import DenseIndex

CHUNK_SIZE = 1200
OVERLAP = 120
MAX_FACT_DISTANCE = 0.35


@lru_cache(maxsize=1)
def public_index() -> DenseIndex:
    """Keep the fixed public corpus indexed across queries in this process."""
    chunks = load_chunks(size=CHUNK_SIZE, overlap=OVERLAP)
    return DenseIndex(chunks, name=f"public_{CHUNK_SIZE}_{OVERLAP}")


def public_search(query: str, k: int) -> list[str]:
    return [f"[{chunk.doc_id}] {chunk.text}" for chunk in public_index().search(query, k)]


def private_search(facts, query: str, k: int) -> list[str]:
    """The caller supplies only this resident's current facts, newest first."""
    by_handle = {fact.handle: fact for fact in facts}
    sections = [Section(f.handle, "", f.kind, f.text) for f in facts]
    # Embed the field heading and text. Keep the owner and deletion handle in metadata.
    chunks = [Chunk(c.chunk_id, by_handle[c.doc_id].subject, c.doc_id, c.text)
              for c in chunk_sections(sections, size=CHUNK_SIZE, overlap=OVERLAP)]
    if not chunks:
        return []
    index = DenseIndex(chunks, name="resident_facts")
    try:
        nearest = index.search_with_distances(query, k=len(chunks))
        distances = {}
        for chunk, distance in nearest:
            if distance <= MAX_FACT_DISTANCE:
                distances.setdefault(chunk.section, distance)
        # A long fact can occupy several chunks. Return each full fact only once.
        eligible = [f for f in facts if f.handle in distances]
        eligible.sort(key=lambda f: distances[f.handle])
        return [f.text for f in eligible[:k]]
    finally:
        index.close()
