from __future__ import annotations

from app.repositories.knowledge_repository import KnowledgeChunk, get_section, search
from app.observability.trace_logger import get_logger

logger = get_logger(__name__)


def retrieve(query: str, limit: int = 3, *, sections: list[tuple[str, str]] | None = None) -> list[KnowledgeChunk]:
    """
    Retrieve named sections when available, otherwise search the corpus by keyword.
    Returns top matching chunks with source attribution.
    """
    chunks = [chunk for source, section in (sections or [])[:limit] if (chunk := get_section(source, section))]
    if not chunks:
        chunks = search(query, limit=limit)
    sources = [f"{c.source}§{c.section}" for c in chunks]
    logger.info(f"knowledge_retriever | query={query!r} matched={sources}")
    return chunks
