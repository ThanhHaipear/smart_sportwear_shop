"""Trim conversational wrappers without inventing product names or relaxing facets."""
from __future__ import annotations

import re
import unicodedata

_WRAPPERS = re.compile(
    r"\b(?:toi|minh|em|anh|chi|ban|shop|muon|can|tim|mua|cho|giup|voi|nhe|nha|xem|co|ban|khong|please|find|looking|for|i|want|to)\b",
    re.I,
)
_GENERIC = frozenset("ao quan giay dep bong da the thao chay bo trang phuc san pham jersey football soccer shoe shoes shirt".split())


def keyword_query(query: str) -> str:
    normalized = unicodedata.normalize("NFD", query.casefold())
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Mn").replace("đ", "d")
    # Keep literal short queries and SKUs, including the brand On and numeric model names.
    if len(normalized.split()) <= 2:
        return query.strip()
    # Match wrappers using folded tokens, but send the original Vietnamese
    # spelling to PostgreSQL: its existing simple text index retains accents.
    tokens = re.findall(r"[\w-]+", query.casefold())
    pairs = []
    for original in tokens:
        folded = unicodedata.normalize("NFD", original)
        folded = "".join(c for c in folded if unicodedata.category(c) != "Mn").replace("đ", "d")
        if not _WRAPPERS.fullmatch(folded):
            pairs.append((original, folded))
    specific = [original for original, folded in pairs if folded not in _GENERIC]
    return " ".join(specific or [original for original, _ in pairs]) or query.strip()
