"""Order identifiers shared by routing and SKU parsing (not bank payment references)."""
import re

ORDER_CODE_RE = re.compile(r"\b(?:ORD-[0-9A-F]{8}|DH-?\d+)\b", re.I)


def extract_order_code(message: str) -> str | None:
    codes = set(code.upper() for code in ORDER_CODE_RE.findall(message))
    return next(iter(codes)) if len(codes) == 1 else None
