"""Use the Week 6 store for authenticated MCP calls and public application searches."""

from labs.week06.starter.memory import DEFAULT_PATH, Fact, MemoryStore

__all__ = ["DEFAULT_PATH", "Fact", "MemoryStore", "public_store"]


def public_store() -> MemoryStore:
    """An unverified CLI subject never grants access to the resident store."""
    return MemoryStore(public_corpus=True)
