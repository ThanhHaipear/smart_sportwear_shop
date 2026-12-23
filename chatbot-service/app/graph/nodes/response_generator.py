"""
Response generator node — Phase 10: LLM writes the reply.

Flow:
  1. Blocked / transactional intents → deterministic template (no LLM, must be precise)
  2. All other intents → format tool result as [DỮ LIỆU] context, call LLM
  3. LLM failure (no key, timeout, error) → fall back to legacy template
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from app.graph.state import AgentState
from app.graph.stream_context import stream_sink
from app.retrieval.product.parser.query_parser import normalize_text
from app.observability.trace_logger import get_logger
from app.services import llm_client
from app.routing.model_router import generation_tier
from app.services.greetings import is_greeting

logger = get_logger(__name__)

_MAX_HISTORY = 10  # messages kept in LLM context (5 turns)

# ── System prompt ──────────────────────────────────────────────────────────────

def _load_system_prompt() -> str:
    path = Path(__file__).parent.parent / "system_prompt.txt"
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception:
        return (
            "Bạn là trợ lý tư vấn bán hàng thể thao. "
            "Trả lời bằng tiếng Việt, ngắn gọn, dựa trên dữ liệu được cung cấp."
        )


_SYSTEM_PROMPT = _load_system_prompt()


# ── Context formatters (tool result → text block for LLM) ─────────────────────

def _ctx_product_search(result: dict) -> str:
    from app.config.settings import settings
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.retrieval.product.facts import context_block
        return context_block(result.get('items') or [])
    items = result.get("items") or []
    total = result.get("total", 0)
    if not items:
        kw = (result.get("appliedFilters") or {}).get("keyword", "")
        return f"[Tìm kiếm] Không tìm thấy sản phẩm nào khớp với '{kw}'."
    lines = [f"[Kết quả tìm kiếm — {total} sản phẩm phù hợp, hiển thị {min(len(items), 5)} đầu]"]
    for i, item in enumerate(items[:5], 1):
        p_min = item.get("priceMin", 0)
        p_max = item.get("priceMax", 0)
        price = f"{p_min:,.0f}đ–{p_max:,.0f}đ" if p_max > p_min else f"{p_min:,.0f}đ"
        sizes  = ", ".join((item.get("availableSizes") or [])[:6]) or "đang cập nhật"
        colors = ", ".join((item.get("availableColors") or [])[:4]) or "đang cập nhật"
        stock  = item.get("totalAvailable", 0)
        lines.append(
            f"{i}. {item.get('name','')} | Giá: {price} | Size: {sizes} | Màu: {colors} | Còn: {stock} cái"
        )
    return "\n".join(lines)


def _ctx_sku_lookup(result: dict) -> str:
    items = result.get("items") or []
    sku = result.get("querySku", "")
    if not items:
        return f"[Tra cứu SKU] Không tìm thấy biến thể khớp với '{sku}'."
    lines = [f"[Tra cứu SKU — {result.get('matchType', 'none')}]" ]
    for item in items[:10]:
        lines.append(
            f"• {item.get('sku', '')} | {item.get('name', '')} | "
            f"Màu: {item.get('color') or 'N/A'} | Size: {item.get('size') or 'N/A'} | "
            f"Giá: {item.get('price', 0):,.0f}đ | Còn: {item.get('available', 0)} cái"
        )
    return "\n".join(lines)


def _ctx_product_detail(result: dict) -> str:
    from app.config.settings import settings
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and result.get('found'):
        from app.retrieval.product.facts import context_block
        return context_block([result])
    if not result.get("found"):
        pid = result.get("productId")
        return "[Chi tiết] Không tìm thấy sản phẩm." if pid else "[Chi tiết] Chưa xác định được sản phẩm."

    name     = result.get("name", "")
    p_min    = result.get("priceMin")
    p_max    = result.get("priceMax")
    price    = (
        f"{p_min:,.0f}đ–{p_max:,.0f}đ" if p_max and p_min and p_max > p_min
        else f"{p_min:,.0f}đ" if p_min else "đang cập nhật"
    )
    variants = result.get("variants") or []
    avail    = [v for v in variants if v.get("available", 0) > 0]
    colors   = sorted({v["color"] for v in avail if v.get("color")})
    sizes    = sorted({v["size"]  for v in avail if v.get("size")})
    total    = sum(v.get("available", 0) for v in avail)

    lines = [
        f"[Chi tiết sản phẩm: {name}]",
        f"Giá: {price}",
        f"Màu khả dụng: {', '.join(colors[:6]) or 'đang cập nhật'}",
        f"Size khả dụng: {', '.join(sizes[:8]) or 'đang cập nhật'}",
        f"Tồn kho: {total} cái" if total > 0 else "Tồn kho: tạm hết",
    ]
    if result.get("sportType"):
        lines.append(f"Môn thể thao: {result['sportType']}")
    if result.get("sizeHint") or result.get("colorHint"):
        lines.append(f"Khách hỏi về: size={result.get('sizeHint')} màu={result.get('colorHint')}")
    return "\n".join(lines)


def _ctx_knowledge(result: dict) -> str:
    answers = result.get("answers") or []
    if not answers:
        return "[Chính sách/FAQ] Không tìm thấy thông tin phù hợp."
    best = answers[0]
    lines = [f"[Chính sách/FAQ: {best.get('title', '')}]", best.get("content", "")]
    if len(answers) > 1:
        extras = [a.get("title", "") for a in answers[1:]]
        lines.append(f"Thông tin liên quan: {', '.join(extras)}")
    return "\n".join(lines)


def _ctx_recommend(result: dict) -> str:
    from app.config.settings import settings
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.retrieval.product.facts import context_block
        return context_block(result.get('items') or [])
    items = result.get("items") or []
    if not items:
        return "[Gợi ý] Không tìm thấy sản phẩm phù hợp."
    mode   = result.get("mode", "")
    header = "[Gợi ý tương tự]" if mode == "related" else "[Gợi ý theo nhu cầu]"
    lines  = [header]
    for item in items[:5]:
        price  = f"{item['priceMin']:,.0f}đ" if item.get("priceMin") is not None else "liên hệ"
        reason = f" ({item['reason']})" if item.get("reason") else ""
        lines.append(f"• {item.get('name', '')} — từ {price}{reason}")
    return "\n".join(lines)


def _ctx_size_advisor(result: dict) -> str:
    source = result.get("source", "unknown")
    if result.get("error"):
        return f"[Tư vấn size] {result['error']}"
    if source == "product_variants":
        sizes = result.get("availableSizes") or []
        return (
            f"[Size sản phẩm: {result.get('productName', '')}]\n"
            f"Size khả dụng: {', '.join(sizes) if sizes else 'tạm hết tất cả size'}"
        )
    if source == "rule_based":
        suggested = result.get("suggestedSize")
        caveat    = result.get("caveat", "")
        return (
            f"[Gợi ý size theo số đo]\n"
            f"Size tham khảo: {suggested or 'chưa xác định'}\n"
            f"Lưu ý: {caveat}"
        )
    if source == "knowledge":
        return f"[Hướng dẫn size]\n{result.get('knowledgeTitle', '')}\n{result.get('knowledgeContent', '')}"
    return "[Tư vấn size] Không tìm thấy hướng dẫn phù hợp."


def _ctx_order_status(result: dict) -> str:
    if not result.get("success"):
        return f"[Đơn hàng] Lỗi: {result.get('error', 'không lấy được thông tin')}"
    total = result.get("totalAmount")
    return "\n".join(filter(None, [
        f"[Đơn hàng: {result.get('orderCode', '')}]",
        f"Trạng thái: {result.get('orderStatusLabel') or result.get('orderStatus', '')}",
        f"Thanh toán: {result.get('paymentStatusLabel') or result.get('paymentStatus', '')}",
        f"Tổng tiền: {total:,.0f}đ" if total is not None else None,
    ]))


def _ctx_add_to_cart(result: dict) -> str:
    if not result.get("success"):
        return f"[Giỏ hàng] Lỗi: {result.get('error', 'không thêm được')}"
    count    = result.get("itemCount")
    subtotal = result.get("subtotal")
    parts    = ["[Giỏ hàng] Đã thêm sản phẩm thành công."]
    if count is not None:
        parts.append(f"Giỏ hàng: {count} sản phẩm.")
    if subtotal is not None:
        parts.append(f"Tạm tính: {subtotal:,.0f}đ.")
    return " ".join(parts)


def _ctx_cancel_order(result: dict) -> str:
    if not result.get("success"):
        return f"[Hủy đơn] Lỗi: {result.get('error', 'không hủy được')}"
    return (
        f"[Hủy đơn thành công: {result.get('orderCode', '')}]\n"
        f"Trạng thái: {result.get('orderStatusLabel') or result.get('orderStatus', '')}"
    )


_CTX_FORMATTERS: dict[str, Any] = {
    "SKU_LOOKUP":         _ctx_sku_lookup,
    "PRODUCT_SEARCH":     _ctx_product_search,
    "PRODUCT_DETAIL":     _ctx_product_detail,
    "RECOMMEND_PRODUCTS": _ctx_recommend,
    "SIZE_ADVISOR":       _ctx_size_advisor,
    "KNOWLEDGE_QA":       _ctx_knowledge,
    "ORDER_STATUS":       _ctx_order_status,
    "ADD_TO_CART":        _ctx_add_to_cart,
    "CANCEL_ORDER":       _ctx_cancel_order,
    "CONFIRM_ACTION":     _ctx_cancel_order,  # used after confirmed cancel/cart
}

# Formatters for parallel secondary tools (keyed by tool name, not intent)
_SECONDARY_TOOL_CTX: dict[str, Any] = {
    "answer_knowledge": _ctx_knowledge,
    "search_products":  _ctx_product_search,
}


# ── Legacy template fallbacks (used when LLM unavailable) ─────────────────────

def _fallback_product_search(result: dict, parsed: dict | None = None) -> str:
    if result.get('clarification'):return result['clarification']
    items = result.get("items") or []
    total = result.get("total") or len(items)
    if not items:
        from app.services.product_answers import no_product_matches
        return no_product_matches(result, parsed)
    if result.get('priceRank') in {'lowest', 'highest'}:
        item = items[0]
        ranking = 'thấp nhất' if result['priceRank'] == 'lowest' else 'cao nhất'
        return (f"Mẫu còn hàng có giá {ranking} phù hợp với yêu cầu của bạn là **{item['name']}**, "
                f"giá từ **{item['priceMin']:,.0f}đ**. Bạn muốn mình kiểm tra size hoặc màu cụ thể không?")
    footwear = (parsed or {}).get('product_type') == 'FOOTWEAR'
    if footwear and not (parsed or {}).get('size'):
        followup = 'Bạn thường mang size bao nhiêu? Mình kiểm tra size còn hàng giúp bạn nhé.'
    elif total == 1:
        followup = 'Bạn muốn xem kỹ hơn mẫu này không?'
    else:
        followup = 'Bạn thích mẫu nào? Mình xem kỹ thêm cho bạn nhé.'
    lines = [f"Mình tìm được {total} mẫu phù hợp nhé!", ""]
    if footwear and total == len(items) == 2 and items[0].get('priceMin') == items[1].get('priceMin'):
        price = items[0].get('priceMin')
        if price is not None:
            lines.extend(f"• {item['name']}" for item in items)
            availability = ' và đều còn hàng' if all((item.get('totalAvailable') or 0) > 0 for item in items) else ''
            lines.extend(["", f"Cả hai mẫu có giá từ {price:,.0f}đ{availability}.", "", followup])
            return '\n'.join(lines)
    for item in items[:3]:
        p = item.get("priceMin", 0)
        stock = item.get('totalAvailable')
        availability = f" (còn {stock} sản phẩm)" if isinstance(stock, int) and stock > 0 else ""
        lines.append(f"• {item.get('name','')} — từ {p:,.0f}đ{availability}")
    if total > 3:
        lines.extend(["", f"Ngoài ra còn {total-3} mẫu khác. Bạn muốn xem thêm hay xem kỹ mẫu nào trước?"])
    else:
        lines.extend(["", followup])
    return "\n".join(lines)


def _fallback_sku_lookup(result: dict) -> str:
    items = result.get("items") or []
    sku = result.get("querySku", "")
    if not items:
        return f"Tôi không tìm thấy biến thể có SKU **{sku}**."
    if result.get("matchType") == "exact":
        item = items[0]
        return (
            f"SKU **{item['sku']}** là {item['name']}, màu {item.get('color') or 'N/A'}, "
            f"size {item.get('size') or 'N/A'}, giá {item.get('price', 0):,.0f}đ, "
            f"hiện còn {item.get('available', 0)} sản phẩm."
        )
    lines = [f"Tôi tìm thấy {len(items)} SKU gần với **{sku}**:"]
    lines.extend(
        f"• {item['sku']} — {item['name']} ({item.get('color') or 'N/A'}, size {item.get('size') or 'N/A'})"
        for item in items[:10]
    )
    return "\n".join(lines)


def _fallback_knowledge(result: dict) -> str:
    if result.get('error'):
        return 'Mình chưa truy cập được thông tin chính sách lúc này. Bạn thử lại sau nhé.'
    answers = result.get("answers") or []
    if not answers:
        return "Tôi chưa tìm thấy thông tin. Bạn có thể liên hệ shop trực tiếp."
    return "\n\n".join(f"**{a.get('title','')}**\n{a.get('content','')}" for a in answers[:3])


def _fallback_order_status(result: dict) -> str:
    if not result.get("success"):
        return result.get("error") or "Không lấy được thông tin đơn hàng."
    total = result.get("totalAmount")
    parts = [f"Đơn **{result.get('orderCode','')}**: {result.get('orderStatusLabel','')}.",
             f"Thanh toán: {result.get('paymentStatusLabel','')}."]
    if total is not None:
        parts.append(f"Tổng: {total:,.0f}đ.")
    return " ".join(parts)


def _fallback_cancel(result: dict) -> str:
    if not result.get("success"):
        return result.get("error") or "Không thể hủy đơn hàng."
    return f"Đã gửi yêu cầu hủy đơn **{result.get('orderCode','')}**. Trạng thái: {result.get('orderStatusLabel','')}."


def _fallback_add_to_cart(result: dict) -> str:
    if not result.get("success"):
        return result.get("error") or "Không thể thêm vào giỏ."
    return f"Đã thêm vào giỏ. Giỏ hàng: {result.get('itemCount','')} sản phẩm."


def _fallback_detail(result: dict) -> str:
    if not result.get("found"):
        return "Bạn muốn xem sản phẩm nào? Hãy chọn một mẫu trong kết quả tìm kiếm." if not result.get("productId") else "Tôi chưa tìm thấy thông tin sản phẩm này."
    from app.retrieval.product.parser.query_parser import normalize_text
    from app.services.product_search_service import _color_matches
    variants = result.get("variants") or []
    size, color = result.get("sizeHint"), result.get("colorHint")
    matching = [v for v in variants if (not size or normalize_text(str(v.get("size") or "")) == normalize_text(size)) and (not color or _color_matches(v.get("color") or "", color))]
    available = [v for v in matching if v.get("available", 0) > 0]
    label = ", ".join(filter(None, [f"size {size}" if size else None, f"màu {color}" if color else None]))
    lines = [f"**{result.get('name', '')}**"]
    if label:
        lines.append(f"{label}: " + (f"còn {sum(v['available'] for v in available)} sản phẩm." if available else "hiện không có hàng khả dụng."))
    if available:
        prices = [v["price"] for v in available]
        lines.append(f"Giá từ {min(prices):,.0f}đ.")
        lines.append("Size còn hàng: " + ", ".join(sorted({str(v['size']) for v in available if v.get('size')})))
        lines.append("Màu còn hàng: " + ", ".join(sorted({str(v['color']) for v in available if v.get('color')})))
    elif not label:
        lines.append("Sản phẩm hiện hết hàng.")
    return "\n".join(lines)


def _fallback_recommend(result: dict) -> str:
    items = result.get("items") or []
    if not items:
        from app.services.product_answers import no_product_matches
        return result.get("error") or result.get("clarification") or no_product_matches(result)
    return "Các mẫu gợi ý:\n" + "\n".join(f"• {i.get('name', '')}" + (f" — từ {i['priceMin']:,.0f}đ" if i.get('priceMin') is not None else "") for i in items[:5])


def _fallback_size(result: dict) -> str:
    if result.get("source") == "rule_based":
        return (f"Size tham khảo: **{result['suggestedSize']}**.\n{result.get('caveat') or ''}" if result.get("suggestedSize") else "Số đo này chưa khớp bảng size tham khảo. Bạn hãy chọn sản phẩm để kiểm tra bảng size cụ thể.")
    if result.get("source") == "product_variants":
        sizes = result.get("availableSizes") or []
        return f"{result.get('productName') or 'Sản phẩm'}: " + ("size còn hàng " + ", ".join(sizes) + "." if sizes else "hiện hết các size.")
    if result.get("source") == "knowledge":
        return f"**{result.get('knowledgeTitle') or 'Hướng dẫn size'}**\n{result.get('knowledgeContent') or ''}"
    return result.get("error") or "Bạn cho mình biết chiều cao, cân nặng hoặc sản phẩm cần chọn size nhé."


_FALLBACK_BUILDERS: dict[str, Any] = {
    'PRODUCT_COMPARE': lambda result: _fallback_comparison(result),
    "SKU_LOOKUP":         _fallback_sku_lookup,
    "PRODUCT_SEARCH":     _fallback_product_search,
    "PRODUCT_DETAIL":     _fallback_detail,
    "RECOMMEND_PRODUCTS": _fallback_recommend,
    "SIZE_ADVISOR":       _fallback_size,
    "KNOWLEDGE_QA":       _fallback_knowledge,
    "ORDER_STATUS":       _fallback_order_status,
    "ADD_TO_CART":        _fallback_add_to_cart,
    "CANCEL_ORDER":       _fallback_cancel,
    "CONFIRM_ACTION":     _fallback_cancel,
    "UNKNOWN":            lambda r: "Tôi chưa hiểu rõ yêu cầu. Bạn có thể nói cụ thể hơn không?",
}


def _fallback_comparison(result,question='',*,preferences=(),focus=None,goal=''):
    if result.get('error'):
        return result.get('clarification') or 'Mình chưa lấy được dữ liệu sản phẩm để so sánh. Bạn thử lại sau nhé.'
    items = result.get('items') or []
    if focus and not items and result.get('clarification'):
        return result['clarification']
    if focus and len(items) >= 2 and result.get('comparisonStatus') == 'complete':
        from app.services.shopping_context import focused_comparison
        return focused_comparison(items, focus)
    lines=['So sánh theo dữ liệu sản phẩm hiện tại:']
    for item in items:
        lines.append(f"• {item['name']} — từ {item['priceMin']:,.0f}đ; size: {', '.join(item.get('availableSizes') or [])}; màu: {', '.join(item.get('availableColors') or [])}.")
        from app.services.shopping_context import comparison_details
        details=comparison_details(item,question,preferences=preferences)
        if details:lines.append('  '+details)
    if result.get('clarification'):lines.append(result['clarification'])
    from app.services.product_answers import comparison_conclusion
    conclusion = comparison_conclusion(items, question, preferences=preferences, goal=goal) if not focus and not result.get('clarification') else ''
    if conclusion:lines.append(conclusion)
    return '\n'.join(lines)

# Deterministic replies — never routed to LLM
_BLOCKED_REPLIES: dict[str, str] = {
    "capability_disabled": "Tính năng này hiện đang bị tắt. Vui lòng thử lại sau.",
    "order_code_required": "Vui lòng cung cấp một mã đơn cần hủy, ví dụ ORD-12AB34CD.",
    "auth_required":       "Bạn cần đăng nhập để sử dụng tính năng này.",
    "unknown_tool":        "Xin lỗi, tôi không thể xử lý yêu cầu này lúc này.",
}

def _capabilities_reply(state):
    from app.tools.registry import registry
    names=set(registry._tools)
    actions=[]
    if 'search_products' in names:actions.append('tìm và lọc sản phẩm theo nhu cầu')
    if 'compare_products' in names:actions.append('so sánh sản phẩm khi có dữ liệu')
    if 'size_advisor' in names:actions.append('hướng dẫn chọn size tham khảo')
    if 'answer_knowledge' in names:actions.append('tra cứu chính sách từ nguồn đã có')
    if 'get_order_status' in names:actions.append('tra cứu đơn hàng sau khi bạn đăng nhập')
    reply='Mình có thể '+', '.join(actions)+'.' if actions else 'Phiên chat hiện chưa có công cụ nghiệp vụ khả dụng.'
    if ((state.get('session_context') or {}).get('shopping_request') or {}).get('unavailable'):
        reply+=' Kết nối dữ liệu sản phẩm đang gián đoạn nên mình chưa xác nhận được mẫu, giá hoặc tồn kho.'
    return reply+' Bạn muốn tìm loại sản phẩm nào hoặc cần hướng dẫn size?'


# ── Main node ─────────────────────────────────────────────────────────────────

async def _response_generator_node(state: AgentState) -> dict:
    sid    = state["session_id"]
    intent = state["intent"] or "UNKNOWN"
    result = state.get("tool_result") or {}
    from app.services.greetings import unbound_confirmation
    if unbound_confirmation(state['message'],state.get('session_context') or {}):
        return {'reply':'Hiện chưa có thao tác nào đang chờ xác nhận nên mình chưa thêm giỏ hay đặt đơn. Bạn muốn thực hiện thao tác nào?'}
    if state.get('preference_withdrawn'):
        return {'reply':'Mình hiểu tiêu chí vừa nêu không còn là ưu tiên. Bạn muốn mình cân nhắc tiêu chí nào thay thế?'}
    if state.get('shopping_understanding_status')=='clarify':
        if state.get('context_dictionary_clarification'):
            from app.retrieval.product.facts import safe_text
            context=state.get('session_context') or {}
            if context.get('last_intent')=='PRODUCT_COMPARE' and len(context.get('last_product_ids') or [])>1:
                return {'reply':'Bạn muốn tăng một cỡ ở mẫu nào trong danh sách vừa so sánh? Cho mình biết mẫu và size hiện tại để kiểm tra size còn hàng nhé.'}
            name=safe_text(context.get('selected_product_name'),200)
            return {'reply':('Bạn đang xem '+name+'. ' if name else '')+'Bạn muốn đổi từ size nào sang size nào? Mình chưa có size hiện tại phù hợp để tăng một cỡ và sẽ không dùng size của mẫu đã xem trước đó.'}
        return {'reply':'Mình chưa chắc bạn muốn đổi điều kiện nào hoặc chọn mẫu nào. Bạn nói rõ hơn về sản phẩm, size, màu hay ngân sách nhé?'}
    if intent=='CAPABILITIES':return {'reply':_capabilities_reply(state)}
    if intent == 'PRODUCT_RESULTS_SCOPE':
        from app.services.product_answers import result_scope_answer
        return {'reply': result_scope_answer(state.get('session_context') or {})}
    if intent=='SHOPPING_CLARIFY':
        from app.services.shopping_clarification import reply
        return {'reply':await reply(state)}
    if intent=='UNKNOWN' and not (state.get('session_context') or {}).get('pending_action') and re.fullmatch(r'(?:minh |toi )?(?:dong y|xac nhan|ok|oke|yes)[.! ]*',normalize_text(state.get('message',''))):
        return {'reply':'Hiện chưa có thao tác nào đang chờ xác nhận nên mình chưa thêm giỏ hay đặt đơn. Bạn muốn thực hiện thao tác nào?'}

    # 1. Blocked by policy — deterministic, no LLM
    if state["execution_blocked"]:
        reason = state["policy_reason"]
        if reason == "confirmation_required":
            display = state.get("pending_action_display") or "thao tác này"
            reply = (
                f"Bạn có chắc muốn {display} không? "
                "Nhập **'đồng ý'** để tiếp tục hoặc **'không'** để hủy bỏ."
            )
        else:
            reply = _BLOCKED_REPLIES.get(reason, "Yêu cầu bị từ chối.")
            if reason == 'auth_required' and intent == 'ORDER_STATUS':
                reply = 'Bạn đăng nhập và mở mục Đơn hàng của tôi để xem trạng thái. Bạn cũng có thể gửi mã đơn để mình tra cứu sau khi đăng nhập.'
            if reason=='unknown_tool':
                reply={
                    'KNOWLEDGE_QA':'Phiên chat này chưa truy cập được chính sách của shop, nên mình chưa thể xác nhận phí giao hàng hay điều kiện đổi trả.',
                    'ORDER_STATUS':'Phiên chat này chưa hỗ trợ tra cứu đơn hàng. Bạn có thể kiểm tra trong mục Đơn hàng của tài khoản.',
                    'ADD_TO_CART':'Phiên chat này chưa hỗ trợ thêm vào giỏ. Bạn có thể chọn sản phẩm trên website để thêm vào giỏ hàng.',
                    'CANCEL_ORDER':'Phiên chat này chưa hỗ trợ hủy đơn. Bạn hãy kiểm tra mục Đơn hàng hoặc liên hệ shop.'
                }.get(intent,reply)
        logger.info(f"[{sid}] response_generated | blocked reason={reason}")
        return {"reply": reply}

    # 2. Transactional confirmation intents — deterministic, no LLM
    if intent == "REJECT_ACTION":
        return {"reply": "Mình sẽ không thực hiện thao tác đó. Bạn cần giúp gì thêm không?"}

    if intent == "EXPIRED_CONFIRMATION":
        return {"reply": "Thao tác đã hết hạn xác nhận. Bạn hãy gửi lại yêu cầu nếu muốn tiếp tục."}

    if intent in {"CANCEL_ORDER", "ADD_TO_CART", "CONFIRM_ACTION"}:
        builder = _fallback_add_to_cart if state.get("selected_tool") == "add_to_cart" else _fallback_cancel
        return {"reply": builder(result)}
    if state.get("errors") and not result:
        if intent in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS'}:
            return {'reply':'Mình đã ghi nhận yêu cầu và điều kiện tìm sản phẩm của bạn, nhưng hiện chưa lấy được dữ liệu sản phẩm để xác nhận mẫu, giá hoặc tồn kho. Bạn thử lại sau nhé.'}
        if state.get('comparison_focus'):
            return {'reply': _fallback_comparison({'error': True})}
        return {"reply": "Hiện không lấy được dữ liệu từ hệ thống. Bạn thử lại sau nhé."}
    if intent=='PRODUCT_DETAIL' and not (state.get('tool_args') or {}).get('product_id') and ((state.get('session_context') or {}).get('shopping_request') or {}).get('unavailable'):
        return {'reply':'Mình chưa lấy được danh sách sản phẩm ở lượt trước nên chưa xác định được mẫu bạn đang nhắc tới. Khi dữ liệu kết nối lại, mình sẽ tìm theo các điều kiện bạn đã đưa ra.'}
    if intent=='PRODUCT_DETAIL' and not result.get('found') and not (state.get('session_context') or {}).get('last_product_ids') and (state.get('session_context') or {}).get('last_intent') in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS'}:
        return {'reply':'Lượt tìm trước chưa có sản phẩm phù hợp nên chưa có “mẫu đầu tiên” để kiểm tra. Bạn muốn đổi điều kiện tìm hay cho mình tên mẫu cụ thể?'}
    if intent == "UNKNOWN" and is_greeting(state.get('message','')):
        return {"reply": "Chào bạn! Hôm nay bạn đang tìm đồ thể thao gì nhỉ? 😊"}

    # Empty retrieval results are deterministic. Letting the LLM elaborate here
    # can suggest product types that are not present in the current catalog.
    if intent in {"PRODUCT_SEARCH", "RECOMMEND_PRODUCTS", "SKU_LOOKUP"}:
        if result and not (result.get("items") or []):
            if intent == 'PRODUCT_SEARCH':
                return {"reply": _fallback_product_search(result, state.get('parsed_query'))}
            fallback = _FALLBACK_BUILDERS.get(intent, _FALLBACK_BUILDERS["UNKNOWN"])
            return {"reply": fallback(result)}

    # 3. LLM-generated reply
    reply = await _llm_reply(state, intent, result)
    logger.info(f"[{sid}] response_generated | intent={intent} len={len(reply)}")
    return {"reply": reply}


async def _llm_reply(state: AgentState, intent: str, result: dict) -> str:
    """Build LLM messages, call API, fall back to template on failure."""
    tier = state.get('model_tier') or generation_tier(intent, state['message'])
    # Deterministic routes do not need JSON context, prompt/history assembly or
    # token budgeting. Preserve the existing transactional special case below.
    if tier=='template' and intent!='CONFIRM_ACTION':
        return _fallback_reply(intent,result,state.get('secondary_results') or {},state.get('parsed_query'))

    from app.config.settings import settings
    shopping_synthesis=(settings.RETRIEVAL_INTELLIGENCE_ENABLED and settings.LLM_SHOPPING_SYNTHESIS_ENABLED
                        and intent in {'PRODUCT_SEARCH','PRODUCT_COMPARE','RECOMMEND_PRODUCTS'})
    goal = ''

    # Format tool result as context block
    fmt = _CTX_FORMATTERS.get(intent)
    context_block = fmt(result) if fmt and result else None
    if shopping_synthesis:
        from app.services.shopping_context import cloud_context
        from app.memory.conversation_context import active_shopping_goal

        context_block = cloud_context(result.get('items') or [])
        if goal := active_shopping_goal(state):
            context_block += f'\n[Mục đích khách đã nêu]\n{goal}'

    # Append context from any parallel read-only secondary tools (compound queries)
    secondary_results = state.get("secondary_results") or {}
    extra_blocks = [
        _SECONDARY_TOOL_CTX[name](sres)
        for name, sres in secondary_results.items()
        if name in _SECONDARY_TOOL_CTX and sres
    ]
    if extra_blocks and not shopping_synthesis:
        context_block = "\n\n".join(filter(None, [context_block, *extra_blocks])).strip()

    # For CONFIRM_ACTION: choose the right context formatter based on the tool
    if intent == "CONFIRM_ACTION":
        tool = state.get("selected_tool", "none")
        if tool == "add_to_cart":
            context_block = _ctx_add_to_cart(result)
        elif tool == "cancel_order":
            context_block = _ctx_cancel_order(result)
        elif not result:
            return "Tôi không còn thấy thao tác chờ xác nhận. Bạn hãy gửi lại yêu cầu."

    # Build user message content
    if context_block:
        user_content = f"[DỮ LIỆU]\n{context_block}\n\n[CÂU HỎI]\n{state['message']}"
    else:
        # No tool data for this turn (e.g. UNKNOWN intent). Tell the model explicitly
        # so it greets / asks a clarifying question instead of inventing products.
        user_content = (
            "[DỮ LIỆU]\n(Không có dữ liệu sản phẩm hay chính sách cho câu hỏi này.)\n\n"
            "[HƯỚNG DẪN]\nTUYỆT ĐỐI không liệt kê hay bịa tên sản phẩm, giá, tồn kho. "
            "Hãy trả lời ngắn gọn và hỏi khách cần tìm sản phẩm gì cụ thể.\n\n"
            f"[CÂU HỎI]\n{state['message']}"
        )

    # Assemble messages: system + trimmed history + current turn
    history = (state.get("chat_history") or [])[-_MAX_HISTORY:]
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        *history,
        {"role": "user", "content": user_content},
    ]
    if shopping_synthesis:
        from app.services.shopping_context import SYNTHESIS_CONTRACT
        messages[0]={'role':'system','content':messages[0]['content']+'\n\n'+SYNTHESIS_CONTRACT}
        # This is additional to the existing provider privacy policy. Internal
        # identifiers/quantities never belong to the public shopping projection.
        from app.policy.llm_privacy import SecurityStop, scan_shopping_messages
        try:scan_shopping_messages(messages, settings)
        except SecurityStop:
            return _fallback_reply(intent,result,secondary_results,state.get('parsed_query'))

    tier = state.get('model_tier') or generation_tier(intent, state["message"])
    if tier == "template":
        return _fallback_reply(intent, result, secondary_results,state.get('parsed_query'))

    # Streaming path: when a sink is set (SSE request), stream deltas into it and
    # accumulate the full text so validate/save downstream still see a real reply.
    sink = stream_sink.get()
    if sink is not None:
        parts: list[str] = []
        try:
            async for delta in llm_client.stream_once(messages, tier=tier):
                parts.append(delta)
                if not shopping_synthesis:await sink.put(delta)
        except Exception as exc:
            parts.clear()
            logger.warning(f"[{state['session_id']}] response_generator | stream_failed category={type(exc).__name__}")
        llm_reply = "".join(parts).strip()
        if shopping_synthesis:
            # Never publish a partial/ungrounded price before the existing
            # validator runs. Safe SSE delivery is a complete validated chunk;
            # provider TTFT and client first-visible-text time are distinct.
            from app.services.shopping_context import render_synthesis
            preferences=(state.get('shopping_understanding') or {}).get('preferences') or ()
            safe=render_synthesis(llm_reply,result.get('items') or [],intent,question=state['message'],preferences=preferences,goal=goal) or _fallback_reply(intent,result,secondary_results,state.get('parsed_query'))
            await sink.put(safe)
            return safe
        if llm_reply:
            return llm_reply
    else:
        llm_reply = await llm_client.chat_complete(messages, tier=tier)
        if llm_reply:
            if shopping_synthesis:
                from app.services.shopping_context import render_synthesis
                preferences=(state.get('shopping_understanding') or {}).get('preferences') or ()
                return render_synthesis(llm_reply,result.get('items') or [],intent,question=state['message'],preferences=preferences,goal=goal) or _fallback_reply(intent,result,secondary_results,state.get('parsed_query'))
            return llm_reply.strip()

    # Fallback to legacy template
    logger.info(f"[{state['session_id']}] response_generator | llm_failed intent={intent} using fallback")
    return _fallback_reply(intent,result,secondary_results,state.get('parsed_query'))


def _fallback_reply(intent, result, secondary_results, parsed_query=None):
    fallback = _FALLBACK_BUILDERS.get(intent, _FALLBACK_BUILDERS["UNKNOWN"])
    reply = fallback(result, parsed_query) if intent == 'PRODUCT_SEARCH' else fallback(result)
    builders = {"answer_knowledge": _fallback_knowledge, "search_products": _fallback_product_search}
    extra = [builders[name](value) for name, value in secondary_results.items() if name in builders and value]
    return "\n\n".join([reply, *extra])


async def _generate_response(state: AgentState) -> dict:
    from app.memory.conversation_context import active_shopping_goal
    from app.services.product_answers import constraint_result, feature_answer, shortlist_pick
    from app.config.settings import settings
    if state.get('execution_blocked') or state.get('errors'):
        return await _response_generator_node(state)
    prepared,confirmation,unmet=constraint_result(state) if settings.RETRIEVAL_INTELLIGENCE_ENABLED else (state.get('tool_result') or {},'',False)
    if state.get('constraint_confirmation'):
        confirmation=state['constraint_confirmation'];unmet=state.get('constraints_unmet',False)
    current={**state,'tool_result':prepared}
    if unmet:return {'reply':confirmation,'tool_result':prepared}
    if (state.get('shopping_understanding') or {}).get('intent') == 'PRODUCT_SHORTLIST_PICK':
        from app.services.shopping_clarification import price_rank_order
        selected, reply = shortlist_pick(prepared, order=price_rank_order(state['message']) or 'asc')
        known_slugs = {item['id']: item['slug'] for item in ((state.get('session_context') or {}).get('last_products_summary') or [])
                       if item.get('id') and item.get('slug')}
        selected['items'] = [
            {**item, 'slug': known_slugs.get(item.get('productId'), item.get('slug'))}
            if not item.get('slug') or item.get('slug') == item.get('productId') else item
            for item in selected.get('items', [])
        ]
        return {'reply': reply, 'tool_result': selected}
    direct=feature_answer(current)
    if direct is not None:
        return {'reply':direct+('\n'+confirmation if confirmation else ''),'tool_result':prepared}
    output=await _response_generator_node(current)
    shopping_question=state.get('message','')
    preferences=(state.get('shopping_understanding') or {}).get('preferences') or ()
    if state.get('intent')=='PRODUCT_COMPARE' and state.get('model_tier')=='template':
        output['reply']=_fallback_comparison(prepared,shopping_question,preferences=preferences,
                                            focus=state.get('comparison_focus'),goal=active_shopping_goal(current))
    elif state.get('intent')=='PRODUCT_COMPARE' and not prepared.get('clarification'):
        from app.services.product_answers import comparison_conclusion
        conclusion=comparison_conclusion(prepared.get('items') or [],shopping_question,preferences=preferences,
                                        goal=active_shopping_goal(current))
        if conclusion and conclusion not in output.get('reply',''):
            output['reply']=output.get('reply','')+'\n'+conclusion
            sink=stream_sink.get()
            if sink is not None:await sink.put('\n'+conclusion)
    if state.get('intent')=='RECOMMEND_PRODUCTS':
        from app.services.product_answers import recommendation_reasons
        reasons=recommendation_reasons(prepared.get('items') or [],state.get('message',''))
        if reasons:
            output['reply']=output.get('reply','')+'\n'+reasons
            sink=stream_sink.get()
            if sink is not None and state.get('model_tier')!='template':await sink.put('\n'+reasons)
    if confirmation:
        output['reply']=output.get('reply','')+'\n'+confirmation
        # Assisted stream already contains validated text. Emit the verified
        # constraint confirmation separately; deterministic SSE emits final reply.
        sink=stream_sink.get()
        if sink is not None and state.get('model_tier')!='template':await sink.put('\n'+confirmation)
    if confirmation:output['tool_result']=prepared
    return output


async def response_generator_node(state: AgentState) -> dict:
    output = await _generate_response(state)
    knowledge = (state.get('secondary_results') or {}).get('answer_knowledge')
    if knowledge and not state.get('execution_blocked'):
        # Early replies for unavailable products, constraints and features also
        # need to answer the independently executed policy question.
        policy_reply = _fallback_knowledge(knowledge)
        if policy_reply not in output['reply']:
            output['reply'] += '\n\n' + policy_reply
    return output
