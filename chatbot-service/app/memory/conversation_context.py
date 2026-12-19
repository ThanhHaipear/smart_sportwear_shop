"""Bounded shopping context for model interpretation and session recovery."""
import re

from app.retrieval.product.facts import safe_text
from app.retrieval.product.parser.query_parser import normalize_text


_PRIVATE_TURN = re.compile(
    r'\b(?:don hang|gio hang|thanh toan|hoan tien|mat khau|tai khoan|dia chi|'
    r'so dien thoai|(?:toi|minh|em) ten|ten (?:toi|minh|em) la|email)\b'
)


def public_excerpt(text, limit=160):
    """Exclude transactional and contact details from the shopping projection."""
    from app.evaluation.phase4 import SecurityStop, scan_public
    from app.policy.llm_privacy import prepare_messages

    if not isinstance(text, str) or len(text) > 500 or _PRIVATE_TURN.search(normalize_text(text)):
        return ''
    try:
        scan_public(text)
    except SecurityStop:
        return ''
    if prepare_messages([{'content': text}], 'block') is None:
        return ''
    return safe_text(text, limit)


def recent_shopping_messages(state):
    """Use recent customer text, excluding replies and data outside shopping."""
    turns = [
        turn for turn in (state.get('chat_history') or [])[-10:]
        if turn.get('role') == 'user'
    ]
    topic_turns = (state.get('session_context') or {}).get('shopping_topic_turns')
    if type(topic_turns) is int:
        turns = turns[max(0, len(turns) - max(0, topic_turns)):]
    excerpts = (
        public_excerpt(turn.get('content'))
        for turn in turns
    )
    return [text for text in excerpts if text][-3:]


def active_shopping_goal(state):
    """Keep the accepted purpose with its products or an explicit follow-up."""
    decision = state.get('shopping_understanding') or {}
    context = state.get('session_context') or {}
    goal = decision.get('goal')
    if not goal and decision.get('scope') != 'new':
        previous_ids = context.get('last_product_ids') or []
        items = (state.get('tool_result') or {}).get('items') or []
        if decision.get('scope') == 'current' or any(item.get('productId') in previous_ids for item in items):
            goal = context.get('shopping_goal')
    return public_excerpt(goal)


def shopping_checkpoint(context):
    """Keep only shopping data needed to resume; product facts are fetched again."""
    from app.memory.shopping_request import snapshot

    request = context.get('shopping_request') or {}
    parsed = request.get('parsed') or {}
    saved = snapshot({'parsed_query': parsed}) if parsed.get('raw') and public_excerpt(parsed['raw'], 500) else None
    if saved:
        saved.update({key: request[key] for key in ('category_prompt', 'unavailable', 'product_ids') if key in request})
    hints = context.get('selected_variant_hints') or {}
    return {
        'last_intent': context.get('last_intent') or '',
        'last_product_ids': (context.get('last_product_ids') or [])[:6],
        'last_products_summary': [
            {key: row[key] for key in ('id', 'name', 'slug') if key in row}
            for row in (context.get('last_products_summary') or [])[:6]
        ],
        'product_list_presented': bool(context.get('product_list_presented')),
        'selected_product_id': context.get('selected_product_id'),
        'selected_product_name': context.get('selected_product_name'),
        'selected_variant_hints': {key: hints[key] for key in ('size', 'color') if hints.get(key)},
        'shopping_request': saved or {},
        'shopping_goal': public_excerpt(context.get('shopping_goal')),
        'shopping_topic_turns': context.get('shopping_topic_turns'),
    }
