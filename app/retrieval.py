"""The application and benchmark share the same retrieval implementation."""

from labs.week07.starter.retrieval import EMBED_MODEL, DenseIndex, embed, keyword_search

__all__ = ["EMBED_MODEL", "DenseIndex", "embed", "keyword_search"]
