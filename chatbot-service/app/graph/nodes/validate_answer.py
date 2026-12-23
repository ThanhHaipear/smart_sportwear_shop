"""Deterministic answer guard: typed price facts and budget provenance.

Each currency occurrence must be a verified price or an original customer
budget used in a bounded no-result/constraint sentence. This guard complements
structured same-variant validation; it does not certify all free-form claims.
Historical oracle helpers remain unchanged.
"""
from __future__ import annotations

import re
import math

from app.graph.state import AgentState
from app.observability.trace_logger import get_logger

logger = get_logger(__name__)

# Intents whose replies quote product/price data worth validating
_VALIDATED_INTENTS = frozenset({
    "PRODUCT_COMPARE",
    "SKU_LOOKUP",
    "PRODUCT_SEARCH",
    "PRODUCT_DETAIL",
    "RECOMMEND_PRODUCTS",
    "ORDER_STATUS",
    "ADD_TO_CART",
    "CANCEL_ORDER",
    "CONFIRM_ACTION",
})

# Deterministic-reply intents — never need validation
_SKIP_INTENTS = frozenset({"REJECT_ACTION", "EXPIRED_CONFIRMATION"})

# Amounts >= this are treated as money (prices); smaller numbers are counts/sizes.
_MONEY_MIN = 1000

_FALSE_NO_RESULT_PHRASES = (
    "không tìm thấy",
    "chưa tìm thấy",
    "không tìm được",
    "chưa tìm được",
    "không có sản phẩm",
    "chưa có sản phẩm",
    "không có thông tin",
    "chưa có thông tin",
)

# "3.500.000đ" / "650,000 đ" → capture the digit run immediately before đ
_PRICE_RE = re.compile(r"(?<![\w.,])(\d[\d.,]*)\s*(triệu|trieu|nghìn|nghin|ngàn|ngan|vnd|đồng|dong|tr|k|đ|₫)\b|(?<![\w.,])(\d[\d.,]*)\s*₫", re.IGNORECASE)


def _collect_amounts(obj) -> set[int]:
    """Recursively collect every numeric money amount (>= _MONEY_MIN) in a result."""
    found: set[int] = set()

    def walk(x) -> None:
        if isinstance(x, bool):
            return
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, (int, float)):
            n = int(round(x))
            if n >= _MONEY_MIN:
                found.add(n)

    walk(obj)
    return found


def _stated_prices(text: str) -> list[int]:
    """Every '…đ' price the reply states, normalized to int VND."""
    prices: list[int] = []
    for raw, unit, dong_symbol in _PRICE_RE.findall(text):
        raw = raw or dong_symbol
        if unit.casefold() in {"k", "nghìn", "nghin", "ngàn", "ngan", "tr", "triệu", "trieu"}:
            factor = 1_000 if unit.casefold() in {"k", "nghìn", "nghin", "ngàn", "ngan"} else 1_000_000
            try:
                n = round(float(raw.replace(",", ".")) * factor)
            except ValueError:
                continue
        else:
            n = int(raw.replace(".", "").replace(",", ""))
        if n >= _MONEY_MIN:
            prices.append(n)
    return prices


def _template_reply(intent: str, result: dict) -> str:
    """Deterministic reply from tool_result only — used when a price is ungrounded."""
    from app.graph.nodes.response_generator import _FALLBACK_BUILDERS

    builder = _FALLBACK_BUILDERS.get(intent) or _FALLBACK_BUILDERS["UNKNOWN"]
    return builder(result)


def _price_amounts(obj):
    """Price fields only: filters, stock counts, IDs and budgets are not prices."""
    fields={'price','priceMin','priceMax','unitPrice','totalAmount','subtotal','subTotal',
            'shippingFee','discountAmount','totalPrice','grandTotal'}
    amounts=set()
    if isinstance(obj,dict):
        for key,value in obj.items():
            if key in {'appliedFilters','parsed_query'}:continue
            if key in fields and isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0:
                amounts.add(round(value))
            elif isinstance(value,(dict,list)):amounts|=_price_amounts(value)
    elif isinstance(obj,list):
        for value in obj:amounts|=_price_amounts(value)
    return amounts


_BUDGET_PREFIX=re.compile(r'(?:dưới|tối đa|không quá|ngân sách(?: là| của bạn)?|giới hạn|tầm giá|từ|đến|tới)\s*$',re.I)


def _occurrence_value(match):
    # Explicit currency units disambiguate small prices from counts/sizes.
    # Keep _stated_prices unchanged because historical oracle versions import it.
    raw,unit,symbol=match.groups();raw=raw or symbol
    try:
        if (unit or '').casefold() in {'k','nghìn','nghin','ngàn','ngan','tr','triệu','trieu'}:
            factor=1000 if unit.casefold() in {'k','nghìn','nghin','ngàn','ngan'} else 1000000
            value=float(raw.replace(',','.'))*factor
            return round(value) if math.isfinite(value) else None
        return int(raw.replace('.','').replace(',',''))
    except (ValueError,OverflowError):return None


def _budget_occurrence(state,answer,match):
    """An occurrence must retain budget provenance; never whitelist its value."""
    amount=_occurrence_value(match)
    if amount is None:return False
    question=state.get('message') or ''
    budgets={_occurrence_value(m) for m in _PRICE_RE.finditer(question) if _BUDGET_PREFIX.search(question[max(0,m.start()-35):m.start()])}
    # A fully reconstructed constraint confirmation is a trusted statement about
    # the query limit. Follow-ups can retain a limit from the saved request.
    from app.services.product_answers import constraint_result
    _,confirmation,_=constraint_result(state)
    pos=answer.rfind(confirmation) if confirmation else -1
    if pos>=0 and (pos==0 or answer[pos-1]=='\n') and (pos+len(confirmation)==len(answer) or answer[pos+len(confirmation)]=='\n') and pos<=match.start()<pos+len(confirmation):
        context=state.get('session_context') or {}
        saved=(context.get('shopping_request') or {}).get('parsed') or {}
        current=state.get('parsed_query') or {}
        carried=state.get('intent') in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS'} and any(
            amount==saved.get(field)==current.get(field) for field in ('price_min','price_max')
        )
        if amount in budgets or carried:return True
    if amount not in budgets:return False
    result=state.get('tool_result') or {}
    if result.get('items') or result.get('found'):return False
    if not _BUDGET_PREFIX.search(answer[max(0,match.start()-35):match.start()]):return False
    left=max([0]+[pos+len(sep) for sep in ('\n',';','!','?','. ') if (pos:=answer.rfind(sep,0,match.start()))>=0])
    clause=answer[left:match.end()]
    if not re.match(r"\s*(?:(?:tôi|mình)\s+)?(?:không|chưa)\s+(?:tìm thấy|tìm được|có sản phẩm)",clause,re.I):return False
    if re.search(r'\b(?:có giá|giá bán|bán với|niêm yết|chỉ còn|ưu đãi)\b',clause,re.I):return False
    return bool(re.search(r'yêu cầu|phù hợp|ngân sách',clause,re.I))


async def validate_answer_node(state: AgentState) -> dict:
    answer  = state.get("reply") or ""
    blocked = state.get("execution_blocked", False)
    intent  = state.get("intent") or ""

    # Skip blocked/deterministic replies and non-data intents
    if not answer or blocked or intent in _SKIP_INTENTS:
        return {}
    if intent not in _VALIDATED_INTENTS:
        return {}

    result = state.get("tool_result") or {}
    if not result:
        return {}

    # Product cards and prose must never contradict one another. If retrieval
    # returned products but the model claims otherwise, use grounded output.
    if intent in {"PRODUCT_SEARCH", "RECOMMEND_PRODUCTS", "SKU_LOOKUP"}:
        items = result.get("items") or []
        normalized_answer = answer.casefold()
        if items and any(phrase in normalized_answer for phrase in _FALSE_NO_RESULT_PHRASES):
            safe = _template_reply(intent, result)
            logger.warning(
                f"[{state['session_id']}] validate_answer | false_no_result -> template fallback intent={intent}"
            )
            return {"reply": safe}

    # Include amounts from any parallel secondary tool results (compound queries)
    valid = _price_amounts(result)
    for sres in (state.get("secondary_results") or {}).values():
        valid |= _price_amounts(sres)

    # Deterministic occurrence-level grounding; no LLM.
    if all((_occurrence_value(match) in valid or _budget_occurrence(state,answer,match))
           and not (match.start()>0 and answer[match.start()-1]=='-')
           for match in _PRICE_RE.finditer(answer)):
        return {}  # every stated price is real → keep the reply as-is

    # A price was invented → replace with the deterministic template from DB data
    safe = _template_reply(intent, result)
    logger.warning(
        f"[{state['session_id']}] validate_answer | ungrounded_price → template fallback intent={intent}"
    )
    return {"reply": safe}
