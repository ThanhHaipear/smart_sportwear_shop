from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any
from app.graph.state import AgentState
from app.services.order_codes import extract_order_code as _extract_order_code
from app.retrieval.product.parser.query_parser import folded_text_with_positions, normalize_text
from app.memory import context_resolver
from app.observability.trace_logger import get_logger
from app.retrieval.product.parser.sku_parser import extract_sku
from app.services.knowledge_search_service import PAYMENT_METHOD_PATTERN, policy_sections

logger = get_logger(__name__)

_INTENT_TO_TOOL: dict[str, str] = {
    'PRODUCT_COMPARE':'compare_products',
    "SKU_LOOKUP":        "lookup_product_by_sku",
    "PRODUCT_SEARCH":    "search_products",
    "PRODUCT_DETAIL":    "get_product_detail",
    "RECOMMEND_PRODUCTS": "recommend_products",
    "SIZE_ADVISOR":      "size_advisor",
    "KNOWLEDGE_QA":      "answer_knowledge",
    "ORDER_STATUS":      "get_order_status",
    "ADD_TO_CART":       "add_to_cart",
    "CANCEL_ORDER":      "cancel_order",
    "UNKNOWN":           "none",
}

# Compound-query detection: run a second READ-only tool in parallel when the
# message clearly asks for both a product result and a policy/FAQ answer.
_KNOWLEDGE_KW = frozenset({
    "chính sách", "đổi trả", "đổi hàng", "trả hàng", "hoàn tiền", "giao hàng",
    "vận chuyển", "ship", "phí ship", "phí giao hàng", "phí vận chuyển",
    "tiền ship", "tiền giao hàng", "tiền vận chuyển", "bảo hành", "bảo quản", "thanh toán",
    "bao lâu", "khuyến mãi", "quy định", "điều khoản",
})
_POLICY_TERMS = '|'.join(re.escape(normalize_text(phrase))
                         for phrase in sorted(_KNOWLEDGE_KW, key=lambda phrase: (-len(phrase), phrase)))
_POLICY_CUE = re.compile(
    r'\b(?:(?:cho(?: (?:minh|toi|em))? hoi|(?:(?:shop|ben minh) )?(?:tinh|thu)|co(?: the)?) )?'
    rf'(?:{PAYMENT_METHOD_PATTERN}|{_POLICY_TERMS}|'
    r'doi (?:sang )?(?:size|co|kich co)(?=.*\b(?:duoc|chinh sach|thu tuc|quy trinh|gui|phi|khong vua|mac chat|mac rong)\b))\b'
)
_PRODUCT_REQUEST_TERMS = r'tim|muon (?:mua|xem)|can mua|goi y|cho (?:minh|toi|em) xem'
_PRODUCT_REQUEST = re.compile(rf'\b(?:{_PRODUCT_REQUEST_TERMS}|co (?:hang )?khong|con hang(?: khong)?|shop co|co ban)\b')
_PRODUCT_AFTER_POLICY = re.compile(rf'\b(?:roi|sau do|dong thoi|con)\s+(?P<product>(?:{_PRODUCT_REQUEST_TERMS})\b.*)')
_PRODUCT_NOUNS = frozenset({
    "áo", "quần", "giày", "dép", "phụ kiện", "balo", "túi", "tất", "vớ", "bóng", "vợt",
})
_PRODUCT_TOOLS = frozenset({
    "search_products", "get_product_detail", "recommend_products", "size_advisor",
})


def _compound_product_query(message: str) -> str | None:
    """Extract the shopping clauses from a combined product and policy question."""
    # Keep decimal prices such as 1,3 triệu intact.
    clauses = [part.strip() for part in re.split(r'[;!?]\s*|,(?!\d)\s*|\s+(?:và|va)\s+', message, flags=re.I) if part.strip()]
    product_clauses = []
    has_policy = False
    for clause in clauses:
        folded, positions = folded_text_with_positions(clause)
        cue = _POLICY_CUE.search(folded)
        if cue or policy_sections(folded):
            has_policy = True
            if cue and _PRODUCT_REQUEST.search(folded[:cue.start()]):
                product_clauses.append(clause[:positions[cue.start()]].rstrip(' ,.;:'))
            # Only an explicit request after a connector starts a new clause.
            suffix = _PRODUCT_AFTER_POLICY.search(folded, cue.end()) if cue else None
            if suffix:
                product_clauses.append(clause[positions[suffix.start('product')]:])
        else:
            product_clauses.append(clause)
    query = ', '.join(product_clauses)
    if has_policy and _PRODUCT_REQUEST.search(normalize_text(query)):
        return query
    return None


def _detect_secondary_tools(primary_tool: str, state: AgentState) -> list[dict]:
    """Whitelist-only: pair a product tool with knowledge (or vice-versa) for compound queries."""
    message = state['message']
    text = normalize_text(message)
    if primary_tool in _PRODUCT_TOOLS and (policy_sections(text) or _POLICY_CUE.search(text)):
        return [{"tool": "answer_knowledge", "args": {"query": message}}]

    if primary_tool == "answer_knowledge":
        from app.memory.shopping_request import merged_query

        query = _compound_product_query(message)
        if query is None:
            return []
        parsed = merged_query(query, state.get('session_context') or {})
        if parsed.product_type or parsed.brand or any(re.search(rf'\b{noun}\b', query.lower()) for noun in _PRODUCT_NOUNS):
            return [{'tool': 'search_products', 'args': {'query': parsed.raw, 'parsed_query': asdict(parsed)}}]

    return []


def _build_tool_args(intent: str, state: AgentState) -> dict[str, Any]:
    message      = state["message"]
    access_token = state.get("access_token")
    if intent=='PRODUCT_COMPARE':
        context = state.get('session_context') or {}
        args = {'message':message, 'context':context}
        understanding=state.get('shopping_understanding') or {}
        delegated = understanding.get('intent') == 'PRODUCT_SHORTLIST_PICK'
        shortlist = context.get('last_products_summary') or []
        if not delegated:
            shortlist = shortlist[:3]
        focus = state.get('comparison_focus')
        if delegated or focus or understanding.get('intent') == 'PRODUCT_COMPARE':
            if not delegated:
                from app.services.shopping_understanding import question
                names = [p['name'] for p in shortlist]
                args['message'] = 'So sánh ' + ' với '.join('"'+name.replace('"','')+'"' for name in names) + ', ' + question(state)
            ids = [product.get('id') for product in shortlist]
            minimum = 1 if delegated else 2
            if all(isinstance(product_id, str) and product_id for product_id in ids) and minimum <= len(ids) == len(set(ids)):
                args['shortlist_ids'] = ids
                saved = context.get('shopping_request') or {}
                if (delegated or focus) and set(ids).issubset(saved.get('product_ids') or []):
                    parsed = saved.get('parsed') or {}
                    args['variant_filters'] = {key: parsed[key] for key in (
                        'size', 'color_family', 'color', 'price_min', 'price_max', 'excluded_colors',
                    ) if parsed.get(key) is not None}
        return args

    if intent in ("PRODUCT_SEARCH", "KNOWLEDGE_QA"):
        args = {"query": message}
        if intent == "PRODUCT_SEARCH" and state.get("parsed_query"):
            args["parsed_query"] = state["parsed_query"]
            if state.get('shopping_understanding_status')=='accepted':
                args['query']=str(state['parsed_query'].get('raw') or message)
            from app.memory.shopping_request import refinement
            if refinement(message,state.get('session_context') or {}):
                # Preserve the merged parse identity. A folded keyword here
                # makes search reparse it and lose the original semantic text.
                args['query']=str(state['parsed_query'].get('raw') or message)
        return args

    if intent == "SKU_LOOKUP":
        return {"sku": extract_sku(message) or ""}

    if intent == "PRODUCT_DETAIL":
        ctx = state.get("session_context") or {}
        understanding=state.get('shopping_understanding') or {}
        if understanding.get('intent')=='PRODUCT_DETAIL':
            product=ctx['last_products_summary'][understanding['product_index']]
            hints=dict(ctx.get('selected_variant_hints') or {}) if product['id']==ctx.get('selected_product_id') else {}
            hints.update(context_resolver.parse_variant_hints(message))
            changes=understanding['changes']
            for field,key in (('size','size'),('color_family','color')):
                if field in understanding['clear_fields']:hints.pop(key,None)
                if changes.get(field) is not None:hints[key]=changes[field]
            return {'product_id':product['id'],'size_hint':hints.get('size'),'color_hint':hints.get('color')}
        from app.services.product_answers import question_subject
        subject=question_subject(message)
        product_id = context_resolver.resolve_product_reference(message, ctx) or (ctx.get("selected_product_id") if not subject else None) or ""
        hints = dict(ctx.get("selected_variant_hints") or {}) if product_id == ctx.get("selected_product_id") else {}
        hints.update(context_resolver.parse_variant_hints(message))
        logger.info(
            f"[{state['session_id']}] product_detail_resolve | "
            f"product_id={product_id!r} size={hints.get('size')} color={hints.get('color')}"
        )
        args = {
            "product_id": product_id,
            "size_hint":  hints.get("size"),
            "color_hint": hints.get("color"),
        }
        if not product_id:
            if subject:args['query']=subject
        return args

    if intent == "RECOMMEND_PRODUCTS":
        ctx = state.get("session_context") or {}
        from app.config.settings import settings
        if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
            selected_id = context_resolver.resolve_related_product(message, ctx)
            mode = 'related' if context_resolver.asks_for_related_products(message) else 'need_based'
        else:
            selected_id = ctx.get('selected_product_id')
            mode = 'related' if selected_id else 'need_based'
        logger.info(
            f"[{state['session_id']}] recommend_mode={mode} product_id={selected_id!r}"
        )
        return {"mode": mode, "product_id": selected_id or "", "query": message}

    if intent == "SIZE_ADVISOR":
        ctx = state.get("session_context") or {}
        product_id = context_resolver.resolve_product_reference(message, ctx) or ctx.get('selected_product_id')
        logger.info(
            f"[{state['session_id']}] size_advisor | "
            f"product_id={product_id!r} used_context={product_id is not None}"
        )
        args={"message": message, "product_id": product_id}
        if ctx.get('last_intent')=='SIZE_ADVISOR' and ctx.get('size_measurements'):
            args['body']=ctx['size_measurements']
        return args

    if intent == "ORDER_STATUS":
        return {
            "order_code":   _extract_order_code(message) or "",
            "access_token": access_token,
        }

    if intent == "ADD_TO_CART":
        ctx = state.get("session_context") or {}
        referenced = context_resolver.resolve_product_reference(message, ctx)
        selected = referenced or (ctx.get("selected_product_id") if len(ctx.get("last_product_ids") or []) <= 1 or ctx.get("last_intent") in {"PRODUCT_DETAIL", "SKU_LOOKUP"} else None)
        hints = dict(ctx.get("selected_variant_hints") or {}) if selected == ctx.get("selected_product_id") else {}
        explicit_hints = context_resolver.parse_variant_hints(message)
        if explicit_hints:
            hints.pop("variant_id", None)  # A changed size/color must be resolved again.
        hints.update(explicit_hints)
        text = normalize_text(message)
        number = re.search(r"(?<!\w)([+-]?\d+(?:[.,]\d+)?)\s*(?:chiec|cai|doi|bo|san pham)\b", text)
        word = re.search(r"\b(mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi)\s+(?:chiec|cai|doi|bo|san pham)\b", text)
        quantity = float(number.group(1).replace(",", ".")) if number else ({"mot":1,"hai":2,"ba":3,"bon":4,"nam":5,"sau":6,"bay":7,"tam":8,"chin":9,"muoi":10}.get(word.group(1),1) if word else 1)
        sku = extract_sku(message)
        return {
            "variant_id": hints.get("variant_id") if not sku else None,
            "product_id": selected if not sku else None,
            "sku": sku,
            "size_hint": hints.get("size"),
            "color_hint": hints.get("color"),
            "quantity": quantity,
            "query":        message,
            "access_token": access_token,
        }

    if intent == "CANCEL_ORDER":
        return {
            "order_code":   _extract_order_code(message) or "",
            "reason":       None,
            "access_token": access_token,
        }

    return {}


async def tool_selector_node(state: AgentState) -> dict:
    intent = state["intent"]

    # Phase 9: rehydrate pending action from session when user confirmed
    if intent == "CONFIRM_ACTION":
        ctx = state.get("session_context") or {}
        payload = ctx.get("pending_action_payload") or {}
        tool_name = payload.get("tool", "none")
        # access_token is never stored in session — inject from current turn
        args = {**payload.get("args", {}), "access_token": state.get("access_token")}
        logger.info(f"[{state['session_id']}] confirm_action | tool={tool_name}")
        return {"selected_tool": tool_name, "tool_args": args}

    if intent in ("REJECT_ACTION", "EXPIRED_CONFIRMATION"):
        return {"selected_tool": "none", "tool_args": {}}

    tool = _INTENT_TO_TOOL.get(intent, "none")
    args = _build_tool_args(intent, state)

    secondary = _detect_secondary_tools(tool, state) if tool != "none" else []
    output = {"selected_tool": tool, "tool_args": args, "secondary_tools": secondary}
    if secondary and tool in {"search_products", "recommend_products"}:
        query = _compound_product_query(state["message"])
        if query is not None and state.get('shopping_understanding_status') != 'accepted':
            from app.memory.shopping_request import merged_query
            parsed = merged_query(query, state.get('session_context') or {})
            args['query'] = parsed.raw
            output['parsed_query'] = asdict(parsed)
            if tool == 'search_products':
                args['parsed_query'] = output['parsed_query']
    if secondary:
        logger.info(
            f"[{state['session_id']}] tool_selected | tool={tool} intent={intent} "
            f"+secondary={[s['tool'] for s in secondary]}"
        )
    else:
        logger.info(f"[{state['session_id']}] tool_selected | tool={tool} intent={intent}")

    return output
