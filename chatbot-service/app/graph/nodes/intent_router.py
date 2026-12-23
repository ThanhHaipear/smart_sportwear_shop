from __future__ import annotations

import re
from dataclasses import asdict
from app.graph.state import AgentState
from app.retrieval.product.parser.query_parser import normalize_text, parse_query
from app.services.knowledge_search_service import policy_sections
from app.services.order_codes import extract_order_code
from app.memory.base_store import is_pending_expired
from app.memory.shopping_request import refinement
from app.observability.trace_logger import get_logger
from app.retrieval.product.parser.sku_parser import extract_sku

logger = get_logger(__name__)

# Confirmation signals — only active when session has a pending_action
_CONFIRM_SIGNALS = frozenset({
    "đồng ý", "xác nhận", "ok", "oke", "yes",
    "hủy giúp tôi", "giúp tôi hủy", "đồng ý nha",
})
_REJECT_SIGNALS = frozenset({
    "không", "thôi", "hủy bỏ", "no", "bỏ qua",
    "không cần", "thôi đừng", "thôi không",
})

# Rule-based keyword map. First match wins — order matters.
_INTENT_RULES: list[tuple[str, list[str]]] = [
    ("CANCEL_ORDER", [
        "hủy đơn", "huỷ đơn", "cancel đơn",
    ]),
    ("PRODUCT_DETAIL", [
        "mẫu này", "cái này", "sản phẩm này", "mẫu đó", "cái đó",
        "mẫu đầu tiên", "cái đầu tiên", "mẫu thứ", "cái thứ",
        "còn size", "còn màu",
        "size nào còn", "màu nào còn", "hết hàng chưa",
    ]),
    ("ADD_TO_CART", [
        "thêm vào giỏ", "giỏ hàng", "thêm giỏ", "cho vào giỏ", "vào giỏ",
        "bỏ vào giỏ", "đặt mua", "chốt đơn",
    ]),
    ("ORDER_STATUS", [
        "đơn hàng", "mã đơn", "trạng thái đơn", "tra cứu", "đơn của tôi",
        "đơn đâu rồi", "giao chưa", "đang giao",
    ]),
    ("SIZE_ADVISOR", [
        "chọn size", "mặc size nào", "đi size nào", "size bao nhiêu",
        "chiều cao", "cân nặng", "tôi cao", "tôi nặng",
        "bảng size", "hướng dẫn size", "size như thế nào", "gợi ý size",
    ]),
    ("RECOMMEND_PRODUCTS", [
        "gợi ý", "tương tự", "giống cái này", "cùng loại",
        "sản phẩm tương tự", "mẫu tương tự", "mẫu khác tương tự",
        "có gì phù hợp", "mẫu nào phù hợp", "recommend", "đề xuất",
        "outfit", "bộ đồ phù hợp",
    ]),
    ("KNOWLEDGE_QA", [
        "chính sách", "đổi trả", "giao hàng", "ship", "bảo quản",
        "faq", "hướng dẫn", "quy định", "điều khoản", "bao lâu", "phí ship",
        "bảo hành", "thanh toán", "trả góp", "cod", "vnpay", "chuyển khoản",
        "hoàn tiền", "hóa đơn", "vận chuyển",
    ]),
    ("PRODUCT_SEARCH", [
        "tìm", "cần", "muốn mua", "mua", "giày", "áo", "quần", "phụ kiện",
        "sản phẩm", "shop có", "bán không", "có không", "có bán", "mẫu nào",
        "giá bao nhiêu", "bao nhiêu tiền", "rẻ", "đồ tập", "bộ thể thao",
        "có hàng", "còn hàng", "tất", "vớ", "balo", "mũ", "băng",
        # brands — a bare brand name is a product query ("có hàng Puma không")
        "nike", "adidas", "puma", "mizuno", "joma", "hummel", "under armour",
        "argentina", "brazil", "england", "france", "germany", "portugal", "spain",
    ]),
]

# Base confidence per intent (single keyword match)
_INTENT_BASE_CONFIDENCE: dict[str, float] = {
    "SKU_LOOKUP":         0.99,
    "CANCEL_ORDER":       0.90,
    "PRODUCT_DETAIL":     0.82,
    "ADD_TO_CART":        0.92,
    "ORDER_STATUS":       0.88,
    "SIZE_ADVISOR":       0.85,
    "RECOMMEND_PRODUCTS": 0.80,
    "KNOWLEDGE_QA":       0.82,
    "PRODUCT_SEARCH":     0.76,  # broad — many keywords, moderate base
}


def detect_intent(message: str) -> tuple[str, float]:
    """Return (intent, confidence). More keyword matches → higher confidence."""
    lower = message.lower()
    normalized = normalize_text(message)
    if any(re.search(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',normalized) for phrase in (
        'ban la ai','giup duoc nhung gi','giup duoc gi','co the lam gi','lam duoc gi',
        'ho tro nhung gi','co the ho tro minh viec gi','co the ho tro toi viec gi','lam duoc nhung gi')):
        return 'CAPABILITIES',0.99
    # A denial is never an executable cancellation, even without a pending turn.
    if re.search(r"\b(?:khong|dung|chua)(?:\s+(?:muon|can|nen|hay|dong y|xac nhan|phai))*\s+(?:huy|cancel)\b", normalized):
        return "REJECT_ACTION", 0.95
    if extract_order_code(message) or re.search(r"\b(?:huy|cancel)\s+don\b", normalized):
        return ("CANCEL_ORDER", 0.95) if re.search(r"\b(?:huy|cancel)\s+don\b", normalized) else ("ORDER_STATUS", 0.90)
    # Explicit actions take precedence over a SKU or a product reference.
    if any(re.search(rf"(?<!\w){re.escape(normalize_text(kw))}(?!\w)", normalized) for kw in dict(_INTENT_RULES)["ADD_TO_CART"]):
        if re.search(r"\b(?:khong|dung|chua)(?:\s+(?:muon|can))*\s+(?:them|bo|cho|dat|chot)\b", normalized):
            return "REJECT_ACTION", 0.95
        return "ADD_TO_CART", 0.95
    if re.search(r'\b(?:don hang|ma don|trang thai don)\b',normalized):
        return 'ORDER_STATUS',0.92
    if re.search(r'\bdon (?:gan day|moi nhat|vua dat|moi dat|cua (?:minh|toi|em)|nay|do)\b', normalized) and re.search(
        r'\b(?:kiem tra|xem|theo doi|toi dau|den dau|giao chua|giao den dau|trang thai)\b', normalized
    ):
        return 'ORDER_STATUS', .92
    if re.search(r'\bdoi (?:size|co)\b',normalized) and re.search(r'\b(?:neu|khong vua|duoc|chinh sach)\b',normalized):
        return 'KNOWLEDGE_QA',0.94
    if re.search(r'\b(?:\d+\s*kg|\d+\s*cm|\d\s*m\s*\d+)\b',normalized) and re.search(r'\b(?:mac|chon|tu van|size|toi|minh|cao|nang)\b',normalized):
        return 'SIZE_ADVISOR',.94
    if (re.search(r'\b(?:mac|di|chon)\b.{0,18}\bsize\b.{0,25}\b(?:vua|hop|rong|chat)\b',normalized)
        or re.search(r'\bsize\b.{0,25}(?:100\s*%|\bchac chan\b)|\bchac chan\b.{0,25}\bsize\b',normalized)
        or (re.search(r'\b(?:cao|nang)\b',normalized) and re.search(r'\b(?:\d+\s*kg|\d+\s*cm|\d\s*m\s*\d+)\b',normalized))):
        return 'SIZE_ADVISOR',0.93
    if extract_sku(message):
        return "SKU_LOOKUP", _INTENT_BASE_CONFIDENCE["SKU_LOOKUP"]
    from app.config.settings import settings
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and re.search(r'\bso sanh\b|\bcompare\b|\bkhac nhau\b',normalized):
        return 'PRODUCT_COMPARE',0.96
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and re.search(r'\b(?:binh nuoc|vot|gang tay|op bao ve)\b',normalized):
        return 'PRODUCT_SEARCH',0.80
    priorities = {"CANCEL_ORDER": 0, "ADD_TO_CART": 1, "ORDER_STATUS": 2, "SIZE_ADVISOR": 3, "RECOMMEND_PRODUCTS": 4, "PRODUCT_DETAIL": 5, "KNOWLEDGE_QA": 6, "PRODUCT_SEARCH": 7}
    for intent, keywords in sorted(_INTENT_RULES, key=lambda rule: priorities[rule[0]]):
        matched = [kw for kw in keywords if re.search(rf"(?<!\w){re.escape(normalize_text(kw))}(?!\w)", normalized)]
        if intent == 'PRODUCT_DETAIL':
            # Accent folding makes "màu đỏ" collide with the reference "mẫu đó".
            # Match reference tokens in their accented or plain spelling instead.
            matched=[kw for kw in matched if not kw.startswith('mẫu') or re.search(
                r'(?<!\w)'+r'\s+'.join('(?:'+re.escape(word)+'|'+re.escape(normalize_text(word))+')' for word in kw.split())+r'(?!\w)',lower)]
        if matched:
            base = _INTENT_BASE_CONFIDENCE.get(intent, 0.76)
            # Each additional match adds 0.04, capped at 0.97
            confidence = min(base + 0.04 * (len(matched) - 1), 0.97)
            return intent, confidence
        if intent == "KNOWLEDGE_QA" and policy_sections(normalized):
            return intent, _INTENT_BASE_CONFIDENCE[intent]
    return "UNKNOWN", 0.40


async def _rule_intent_router_node(state: AgentState) -> dict:
    # Phase 9: check pending confirmation BEFORE normal intent routing
    ctx = state.get("session_context") or {}
    pending = ctx.get("pending_action")

    if pending:
        text = re.sub(r"[^\w\s]", " ", normalize_text(state["message"]))
        text = " ".join(text.split())
        confirm = bool(re.fullmatch(r"(?:toi |minh )?(?:dong y|xac nhan|ok|oke|okay|yes|huy giup toi|giup toi huy)(?: (?:nha|nhe|a|di|voi))*", text))
        reject = bool(re.fullmatch(r"(?:toi |minh )?(?:khong|thoi|no|huy bo|bo qua|dung|chua)(?: (?:dong y|xac nhan|ok|oke|can|huy|don|nua|dung|thoi|muon|nha|nhe|a))*", text))
        if confirm or reject:
            intent = "EXPIRED_CONFIRMATION" if is_pending_expired(ctx.get("pending_action_created_at")) else ("REJECT_ACTION" if reject else "CONFIRM_ACTION")
            return {"intent": intent, "intent_confidence": 0.95}

    intent, confidence = detect_intent(state["message"])
    if ctx.get('last_intent')=='SIZE_ADVISOR' and re.fullmatch(r'\s*(?:\d{2,3}\s*(?:cm|kg)|\d\s*m\s*\d{1,2})[.! ]*',state['message'],re.I):
        return {'intent':'SIZE_ADVISOR','intent_confidence':.95}
    from app.config.settings import settings
    from app.services.product_answers import requested_features,question_subject,withdraws_preference
    from app.services.shopping_clarification import INTENT as CLARIFY_INTENT, asks_about_result_extent, broad_category_need, comparison_focus, price_rank_category, needs_comparison_preference, vague_need, shortlist_preference
    from app.memory.shopping_request import merged_query, price_rank_followup
    # Comparison follow-ups refer to the last compared set, not its first item.
    comparative=bool(re.search(r'\b(?:mau nao|cai nao|mau nhe hon|cai nhe hon)\b',normalize_text(state['message']))
                     and re.search(r'\b(?:hon|nen chon|tot|phu hop)\b',normalize_text(state['message'])))
    private={'CANCEL_ORDER','ADD_TO_CART','ORDER_STATUS','REJECT_ACTION','SKU_LOOKUP','KNOWLEDGE_QA'}
    if not pending and intent not in private|{'CAPABILITIES','SIZE_ADVISOR'}:
        if settings.RETRIEVAL_INTELLIGENCE_ENABLED and (
            price_rank_category(state['message']) or price_rank_followup(state['message'], ctx)
        ):
            return {'intent': 'PRODUCT_SEARCH', 'intent_confidence': .96,
                    'parsed_query': asdict(merged_query(state['message'], ctx))}
        category = broad_category_need(state['message'])
        previous_request = ctx.get('shopping_request') or {}
        continuing_category_selection = (
            category and ctx.get('last_intent') == CLARIFY_INTENT
            and not previous_request.get('category_prompt') and refinement(state['message'], ctx)
        )
        if category and not continuing_category_selection:
            return {'intent': CLARIFY_INTENT, 'intent_confidence': .96,
                    'category_clarification': category, 'parsed_query': asdict(parse_query(category))}
    has_result_list = ctx.get('last_intent') in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS'} and ctx.get('product_list_presented')
    if (not pending and (intent == 'RECOMMEND_PRODUCTS' or (
        has_result_list and intent in {'UNKNOWN', 'PRODUCT_SEARCH', 'PRODUCT_DETAIL'}))
        and asks_about_result_extent(state['message'])):
        return {'intent': 'PRODUCT_RESULTS_SCOPE', 'intent_confidence': .96}
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and intent not in private|{'CAPABILITIES','SIZE_ADVISOR'}:
        previous = ctx.get('shopping_request') or {}
        if (not pending and previous.get('unavailable') and not ctx.get('last_product_ids')
            and ctx.get('last_intent') in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS'}):
            text = normalize_text(state['message'])
            if re.search(r'\b(?:mau|san pham|danh sach) vua (?:tim|xem|goi y)\b', text) and re.search(r'\bchon\b', text):
                return {'intent': 'PRODUCT_RESULTS_SCOPE', 'intent_confidence': .96}
        from app.memory.context_resolver import resolve_related_product
        if not pending and intent != 'PRODUCT_COMPARE' and resolve_related_product(state['message'], ctx):
            return {'intent': 'RECOMMEND_PRODUCTS', 'intent_confidence': .96}
        if not pending and withdraws_preference(state['message']):
            return {'intent':CLARIFY_INTENT,'intent_confidence':.96,'preference_withdrawn':True}
        if not pending and needs_comparison_preference(state['message'], ctx):
            return {'intent':CLARIFY_INTENT, 'intent_confidence':.96, 'shortlist_choice_needs_preference':True}
        focus = comparison_focus(state['message'], ctx) if not pending else None
        if focus:
            return {'intent':'PRODUCT_COMPARE', 'intent_confidence':.96, 'comparison_focus':focus}
        from app.memory.context_resolver import resolve_product_reference
        if re.search(r'\bmau (?:gi|nao)\b',normalize_text(state['message'])) and resolve_product_reference(state['message'],ctx):
            return {'intent':'PRODUCT_DETAIL','intent_confidence':.96}
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and intent not in private|{'CAPABILITIES','SIZE_ADVISOR'} and shortlist_preference(state['message'],ctx):
        return {'intent':'PRODUCT_COMPARE','intent_confidence':.95}
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and intent not in private|{'CAPABILITIES','SIZE_ADVISOR'}:
        if ctx.get('last_intent')==CLARIFY_INTENT:
            from app.memory.context_resolver import resolve_product_reference
            if resolve_product_reference(state['message'],ctx):return {'intent':'PRODUCT_DETAIL','intent_confidence':.95}
        if vague_need(state['message']):return {'intent':CLARIFY_INTENT,'intent_confidence':.95}
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and intent not in private and comparative and ctx.get('last_intent')=='PRODUCT_COMPARE' and len(ctx.get('last_products_summary') or [])>=2:
        return {'intent':'PRODUCT_COMPARE','intent_confidence':0.95}
    if intent in {'UNKNOWN', 'PRODUCT_DETAIL', 'PRODUCT_SEARCH'} and ctx.get('selected_product_id'):
        from app.memory.filter_updates import explicit_releases
        from app.memory.context_resolver import resolve_product_reference
        releases, _ = explicit_releases(state['message'])
        if (releases and releases <= {'size', 'color_family'}
            and (ctx.get('last_intent') == 'PRODUCT_DETAIL' or resolve_product_reference(state['message'], ctx))):
            return {'intent':'PRODUCT_DETAIL','intent_confidence':.96}
    if intent not in {'CAPABILITIES','SIZE_ADVISOR','KNOWLEDGE_QA','ORDER_STATUS','CANCEL_ORDER','ADD_TO_CART','REJECT_ACTION','SKU_LOOKUP'} and refinement(state['message'],ctx):
        return {'intent':'PRODUCT_SEARCH','intent_confidence':0.94}
    # Short size/color follow-ups refer to the selected product, not a new search.
    parsed = parse_query(state["message"])
    if (ctx.get('selected_product_id') or question_subject(state['message'])) and requested_features(state['message']) and intent not in private|{'CAPABILITIES','SIZE_ADVISOR','PRODUCT_COMPARE'}:
        intent, confidence = 'PRODUCT_DETAIL', 0.94
    if intent not in {"CAPABILITIES","KNOWLEDGE_QA","CANCEL_ORDER", "ADD_TO_CART", "REJECT_ACTION", "ORDER_STATUS", "SKU_LOOKUP", "SIZE_ADVISOR"} and ctx.get("selected_product_id"):
        if (parsed.size or parsed.color_family) and not parsed.product_type and not parsed.brand:
            intent, confidence = "PRODUCT_DETAIL", 0.90
    logger.info(
        f"[{state['session_id']}] intent_router | intent={intent} confidence={confidence:.2f}"
    )
    return {"intent": intent, "intent_confidence": confidence}


async def intent_router_node(state: AgentState) -> dict:
    rule=await _rule_intent_router_node(state)
    from app.services.shopping_understanding import understand
    return await understand(state,rule)
