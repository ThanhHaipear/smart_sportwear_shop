"""
normalize node — parse query một lần duy nhất ở đầu pipeline.

Kết quả lưu vào state["parsed_query"] và state["normalized_query"].
Các node sau (tool_selector, search_service) dùng lại, tránh parse lại.
Giống DigiAI normalize_and_parse node.
"""
from __future__ import annotations

from dataclasses import asdict

from app.graph.state import AgentState
from app.memory.shopping_request import merged_query
from app.observability.trace_logger import get_logger

logger = get_logger(__name__)


async def normalize_node(state: AgentState) -> dict:
    message = state.get("message", "")

    try:
        parsed = merged_query(message, state.get("session_context") or {})
        return {
            "normalized_query": parsed.normalized,
            "parsed_query": asdict(parsed),
        }
    except Exception as exc:
        logger.warning(f"[{state.get('session_id')}] normalize | parse_error={exc!r}")
        return {
            "normalized_query": message.lower().strip(),
            "parsed_query":     {},
        }
