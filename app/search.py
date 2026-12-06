"""Public corpus and subject-scoped fact retrieval using the Week 7 index."""

from functools import lru_cache
import re

from .chunking import Chunk, chunk_sections, load_chunks
from .corpus_loader import Section
from .retrieval import DenseIndex

CHUNK_SIZE = 1200
OVERLAP = 120
MAX_FACT_DISTANCE = 0.35


def current_chunks() -> list[Chunk]:
    """Only material explicitly marked current is eligible for resident answers."""
    return [chunk for chunk in load_chunks(CHUNK_SIZE, OVERLAP) if chunk.status == "current"]


@lru_cache(maxsize=1)
def public_index() -> DenseIndex:
    """Keep the fixed public corpus indexed across queries in this process."""
    chunks = current_chunks()
    return DenseIndex(chunks, name=f"public_{CHUNK_SIZE}_{OVERLAP}")


def relocation_with_vehicle(query: str) -> bool:
    """A move of residence with a vehicle raises two separate administrative questions."""
    home = re.search(r"\b(?:moved (?:here|in|to)|moving (?:here|in|to)|relocat(?:ed|ing) (?:here|to)|"
                     r"new(?:ly arrived)? resident|new home|new address|moving (?:house|home)|"
                     r"déménag\w*|emménag\w*|umgezogen|umzug)\b", query, re.I)
    vehicle = re.search(r"\b(car|vehicle|parking|voiture|auto|fahrzeug)\b", query, re.I)
    return bool(home and vehicle)


def service_queries(query: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """Break a relocation into service questions. All source IDs come from live retrieval."""
    if relocation_with_vehicle(query):
        return [
            ("arrival", "new resident arrival declaration deadline after moving residence",
             ("deadline", "days", "declaration")),
            ("parking", "how to apply for a resident parking vignette with the vehicle application form",
             ("form", "application", "submit")),
        ]
    return []


def intent_passage(ranked: list[str], cues: tuple[str, ...]) -> str | None:
    if not ranked:
        return None
    def relevance(item):
        rank, passage = item
        # A heading or an early sentence that answers the subquestion can
        # distinguish an application procedure from a nearby eligibility page.
        lead = passage[:550].casefold()
        return sum(bool(re.search(r"\b" + cue, lead)) for cue in cues) - 0.25 * rank
    return max(enumerate(ranked), key=relevance)[1]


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
