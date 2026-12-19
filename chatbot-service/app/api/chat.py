from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Header
from app.schemas.chat import ChatRequest, ChatResponse, SessionState, ToolCallRecord
from app.graph.chat_graph import run_chat_graph
from app.memory import session_store
from app.observability.trace_logger import get_logger, log_chat_request, log_pending_event
from app.observability import tool_call_logger, evaluation_logger
from app.services.auth_identity import session_storage_id, verify_access_token

router = APIRouter()
logger = get_logger(__name__)


def _extract_products(state: dict) -> list[dict]:
    """Select the result items presented to the customer, in reply order."""
    results = [state.get("tool_result") or {}]
    secondary_results = state.get("secondary_results") or {}
    if isinstance(secondary_results, dict):
        results.extend(secondary_results.values())

    products: list[dict] = []
    seen_slugs: set[str] = set()
    for result in results:
        if not isinstance(result, dict):
            continue
        for item in result.get("items") or []:
            if not isinstance(item, dict):
                continue
            slug = item.get("slug")
            if not slug or not item.get("name") or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            products.append(item)

    reply = str(state.get("reply") or "").casefold()
    mentioned = []
    for index, product in enumerate(products):
        position = reply.find(str(product["name"]).casefold())
        if position >= 0:
            mentioned.append((position, index, product))

    if mentioned:
        mentioned.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in mentioned[:6]]

    return products[:6]


async def _update_normal_session(
    session_id: str, intent: str, result: dict, previous_context: dict | None = None,
    *, clear_products: bool = False, cleared_variant_fields: frozenset[str] = frozenset(),
) -> None:
    """Persist product context to session after a normal (non-blocked) turn."""
    ctx_update: dict = {"last_intent": intent}
    if clear_products or intent in {"PRODUCT_SEARCH", "SKU_LOOKUP", "RECOMMEND_PRODUCTS", "PRODUCT_COMPARE"}:
        ctx_update.update(last_product_ids=[], last_products_summary=[], product_list_presented=False, selected_product_id=None,
                          selected_product_name=None, selected_variant_hints={})

    if intent in {"PRODUCT_SEARCH", "RECOMMEND_PRODUCTS", "PRODUCT_COMPARE"} and result:
        items = result.get("items") or []
        if intent == 'PRODUCT_COMPARE':
            previous = previous_context if previous_context is not None else await session_store.get_context(session_id)
            request = previous.get('shopping_request') or {}
            owners = set(request.get('product_ids') or [])
            compared = {item['productId'] for item in items}
            if request and (not compared or not compared.issubset(owners)):
                ctx_update['shopping_request'] = {}
        if items:
            ctx_update.update({
                "product_list_presented": True,
                "last_product_ids": [it["productId"] for it in items],
                "last_products_summary": [
                    {"id": it["productId"], "name": it["name"], "slug": it["slug"]}
                    for it in items
                ],
                "selected_product_id": items[0]["productId"],
                "selected_product_name": items[0]["name"],
                "selected_variant_hints": {},
            })

    elif intent == "SKU_LOOKUP" and result:
        items = result.get("items") or []
        if items:
            first = items[0]
            ctx_update.update({
                "last_product_ids": list(dict.fromkeys(it["productId"] for it in items)),
                "last_products_summary": [
                    {"id": first["productId"], "name": first["name"], "slug": first["slug"]}
                ],
                "selected_product_id": first["productId"],
                "selected_product_name": first["name"],
                "selected_variant_hints": {
                    "variant_id": first["variantId"],
                    "sku": first["sku"],
                    "size": first.get("size"),
                    "color": first.get("color"),
                },
            })

    elif intent == "PRODUCT_DETAIL" and result.get("found"):
        previous=previous_context if previous_context is not None else await session_store.get_context(session_id)
        product_id=result.get('productId')
        old_ids=previous.get('last_product_ids') or []
        request=previous.get('shopping_request') or {}
        owners=request.get('product_ids',old_ids)
        if request and product_id not in owners:
            ctx_update['shopping_request']={}
        if product_id not in old_ids:
            ctx_update.update(product_list_presented=False, last_product_ids=[product_id],last_products_summary=[{
                'id':product_id,'name':result.get('name'),'slug':result.get('slug') or product_id}])
        hints = {
            k: v for k, v in {
                "size": result.get("sizeHint"),
                "color": result.get("colorHint"),
            }.items() if v
        }
        if hints:
            from app.retrieval.product.parser.query_parser import normalize_text
            from app.services.product_search_service import _color_matches

            def available(selection):
                return any(
                    variant.get('available', 0) > 0
                    and (not selection.get('size') or normalize_text(variant.get('size') or '') == normalize_text(selection['size']))
                    and (not selection.get('color') or _color_matches(variant.get('color') or '', selection['color']))
                    for variant in result.get('variants') or []
                )

            if not available(hints):
                # A failed check is not a selected variant. Retain only the
                # previous hints if fresh Catalog data still supports them.
                prior_hints = {
                    key: value for key, value in (previous.get('selected_variant_hints') or {}).items()
                    if key not in cleared_variant_fields
                }
                hints = prior_hints if product_id == previous.get('selected_product_id') and available(prior_hints) else {}
        ctx_update.update({
            "selected_product_id": result.get("productId"),
            "selected_product_name": result.get("name"),
            "selected_variant_hints": hints,
        })

    await session_store.update_context(session_id, **ctx_update)


async def apply_turn_session_updates(
    storage_session_id: str,
    intent: str,
    state: dict,
    session_context: dict,
    *,
    presented_items: list[dict] | None = None,
    started_at: datetime | None = None,
) -> str:
    """Persist per-turn session context (pending action, product context).

    Shared by the blocking /chat and the streaming /chat/stream endpoints so
    multi-turn follow-ups ("cái đầu tiên", confirmations) work the same way.
    Returns the pending_event string for logging.
    """
    session_context = state.get('session_context') or session_context
    result = state.get("tool_result") or {}
    blocked = state.get("execution_blocked", False)
    tool_name = state.get("selected_tool", "none")
    keep_comparison = state.get('shortlist_choice_needs_preference') or (
        state.get('comparison_focus') and (state.get('errors') or result.get('error'))
    )
    delegated_choice = (state.get('shopping_understanding') or {}).get('intent') == 'PRODUCT_SHORTLIST_PICK'
    decision = state.get('shopping_understanding') or {}
    new_topic = bool(decision.get('scope') == 'new' or state.get('category_clarification'))
    pending_event = ""
    try:
        if intent in ("CONFIRM_ACTION", "REJECT_ACTION", "EXPIRED_CONFIRMATION"):
            pending_event = "confirmed" if intent == "CONFIRM_ACTION" else (
                "rejected" if intent == "REJECT_ACTION" else "expired"
            )
            log_pending_event(logger, storage_session_id, event=pending_event,
                              tool=session_context.get("pending_action") or "")
            await session_store.clear_pending(storage_session_id)
            await session_store.update_context(storage_session_id, last_intent=intent)

        elif blocked and state.get("requires_confirmation"):
            pending_payload = {
                "tool": tool_name,
                "args": {
                    k: v for k, v in state.get("tool_args", {}).items()
                    if k != "access_token"
                },
                "display": state.get("pending_action_display") or "thao tác này",
            }
            pending_event = "created"
            log_pending_event(logger, storage_session_id, event="created",
                              tool=tool_name, display=pending_payload["display"])
            await session_store.update_context(
                storage_session_id,
                last_intent=intent,
                pending_action=tool_name,
                pending_action_payload=pending_payload,
                pending_action_created_at=session_store.now_iso(),
            )

        elif delegated_choice:
            items = result.get('items') or []
            if not blocked and not state.get('errors') and not result.get('error') and len(items) == 1:
                await _update_normal_session(storage_session_id, 'PRODUCT_DETAIL',
                                             {**items[0], 'found': True}, previous_context=session_context)

        elif not blocked and not keep_comparison and intent != 'PRODUCT_RESULTS_SCOPE':
            if session_context.get("pending_action"):
                await session_store.clear_pending(storage_session_id)
            session_intent = intent
            session_result = result
            request_state = state
            secondary_search = (state.get('secondary_results') or {}).get('search_products')
            if intent == 'KNOWLEDGE_QA' and secondary_search:
                session_intent = 'PRODUCT_SEARCH'
                session_result = secondary_search
                search_args = next((tool['args'] for tool in state.get('secondary_tools') or []
                                    if tool['tool'] == 'search_products'), {})
                request_state = {**state, 'tool_result': secondary_search, 'parsed_query': search_args.get('parsed_query')}
                if presented_items is None:
                    presented_items = _extract_products(state)
            if presented_items is not None and session_intent in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS', 'PRODUCT_COMPARE'}:
                session_result = {**session_result, 'items': [item for item in presented_items if item.get('productId')]}
            cleared_variant_fields = frozenset()
            cleared_search_fields = set()
            if session_intent == 'PRODUCT_DETAIL':
                from app.memory.filter_updates import explicit_releases
                releases, _ = explicit_releases(state['message'])
                cleared = releases.union(decision.get('clear_fields') or [])
                cleared_search_fields = {
                    field for field, hint in (('size', 'sizeHint'), ('color_family', 'colorHint'))
                    if field in cleared and not session_result.get(hint)
                }
                cleared_variant_fields = frozenset(
                    key for field, key in (('size', 'size'), ('color_family', 'color')) if field in cleared_search_fields
                )
            await _update_normal_session(storage_session_id, session_intent, session_result, previous_context=session_context,
                                         clear_products=bool(state.get('category_clarification')),
                                         cleared_variant_fields=cleared_variant_fields)
            if cleared_search_fields and session_result.get('found'):
                from app.memory.filter_updates import update_search_filters

                current = await session_store.get_context(storage_session_id)
                request = current.get('shopping_request') or {}
                owners = request.get('product_ids', session_context.get('last_product_ids') or [])
                if request.get('parsed') and session_result.get('productId') in owners:
                    parsed = dict(request['parsed'])
                    update_search_filters(parsed, {}, cleared_search_fields)
                    await session_store.update_context(storage_session_id, shopping_request={**request, 'parsed': parsed})
            if intent=='SIZE_ADVISOR':
                from app.services.size_advisor_service import _parse_height_cm,_parse_weight_kg
                previous=dict(session_context.get('size_measurements') or {}) if session_context.get('last_intent')=='SIZE_ADVISOR' else {}
                for key,value in (('height_cm',_parse_height_cm(state['message'])),('weight_kg',_parse_weight_kg(state['message']))):
                    if value is not None:previous[key]=value
                await session_store.update_context(storage_session_id,size_measurements=previous)
            if session_intent in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS','SHOPPING_CLARIFY'} and not state.get('preference_withdrawn'):
                from app.memory.shopping_request import refinement, snapshot
                request=snapshot(request_state)
                if request:
                    request['product_ids']=list(dict.fromkeys(i['productId'] for i in (session_result.get('items') or []) if i.get('productId')))
                    await session_store.update_context(storage_session_id,shopping_request=request)
                    if decision.get('scope') is None and not refinement(state['message'], session_context):
                        old_parsed = (session_context.get('shopping_request') or {}).get('parsed') or {}
                        new_parsed = request['parsed']
                        new_topic |= any(
                            old_parsed.get(field) and new_parsed.get(field) and old_parsed[field] != new_parsed[field]
                            for field in ('product_type', 'sport_type_hint')
                        )

        topic_turns = session_context.get('shopping_topic_turns')
        context_patch = {}
        if new_topic:
            context_patch.update(shopping_topic_turns=1, shopping_goal='')
        elif type(topic_turns) is int and topic_turns < 5:
            context_patch['shopping_topic_turns'] = topic_turns + 1
        if decision.get('goal'):
            context_patch['shopping_goal'] = decision['goal']
        if context_patch:
            await session_store.update_context(storage_session_id, **context_patch)

        if started_at is not None:
            from app.graph.nodes.save_result import schedule_shopping_context_save
            from app.memory.conversation_context import shopping_checkpoint

            previous = shopping_checkpoint(session_context)
            current = shopping_checkpoint(await session_store.get_context(storage_session_id))
            if current != previous and any(
                ctx['last_product_ids'] or ctx['shopping_request'] or ctx['shopping_goal']
                for ctx in (previous, current)
            ):
                schedule_shopping_context_save(storage_session_id, state.get('user_id'), current, started_at)

    except Exception as _sess_err:
        logger.warning(f"[{storage_session_id}] session_update failed — {_sess_err!r}")
    return pending_event


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, idempotency_key: str | None = Header(default=None,alias='Idempotency-Key',min_length=16,max_length=128,pattern=r'^[A-Za-z0-9_-]+$')) -> ChatResponse:
    t_start = time.perf_counter()
    started_at = datetime.now(timezone.utc)
    identity = verify_access_token(request.accessToken)
    verified_token = request.accessToken if identity is not None else None
    user_id = identity.user_id if identity is not None else None
    user_role = identity.role if identity is not None else None
    storage_session_id = session_storage_id(request.sessionId, identity)

    log_chat_request(
        logger,
        session_id=storage_session_id,
        user_id=user_id,
        channel=request.channel,
        message=request.message,
    )

    # Load session context (includes pending_action fields from Phase 9)
    try:
        session_context = await session_store.get_context(storage_session_id)
    except Exception as _ctx_err:
        logger.warning(f"[{storage_session_id}] session_get failed — {_ctx_err!r}")
        from app.memory.base_store import default_context
        session_context = default_context()

    # chat_history cold-start load is now handled inside the graph by load_context_node

    state = await run_chat_graph(
        request_id=idempotency_key if isinstance(idempotency_key,str) else None,
        session_id=storage_session_id,
        user_id=user_id,
        channel=request.channel,
        message=request.message,
        user_role=user_role,
        access_token=verified_token,
        session_context=session_context,
        is_new_session=request.isNewSession,
    )

    intent      = state["intent"]
    result      = state.get("tool_result") or {}
    blocked     = state.get("execution_blocked", False)
    tool_name   = state["selected_tool"]
    latency_ms  = (time.perf_counter() - t_start) * 1000
    from app.observability.llm_metrics import record_chat
    record_chat(latency_ms/1000)

    # ── Phase 9: session update based on turn outcome ──────────────────────
    pending_event = await apply_turn_session_updates(
        storage_session_id, intent, state, session_context, started_at=started_at,
    )

    # chat_history is now saved inside the graph by save_result_node

    # ── Tool-call log ──────────────────────────────────────────────────────
    if tool_name != "none":
        tool_call_logger.log_tool_call(
            session_id=storage_session_id,
            tool_name=tool_name,
            args=state.get("tool_args", {}),
            result=result if result else None,
            latency_ms=latency_ms,
            success=not blocked and bool(result),
        )

    # ── Evaluation log ────────────────────────────────────────────────────
    evaluation_logger.log_turn(
        session_id=storage_session_id,
        user_id=user_id,
        query=request.message,
        intent=intent,
        tool=tool_name,
        latency_ms=latency_ms,
        success=not blocked,
        reply=state["reply"],
        pending_event=pending_event,
    )

    # ── Build response ────────────────────────────────────────────────────
    tool_calls: list[ToolCallRecord] = []
    if tool_name != "none" and result and not blocked:
        tool_calls = [ToolCallRecord(tool=tool_name, result=result)]

    blocked_reason = state["policy_reason"] if blocked else None
    awaiting_confirmation = blocked and state.get("requires_confirmation", False)

    return ChatResponse(
        reply=state["reply"],
        toolCalls=tool_calls,
        suggestions=[],
        sessionState=SessionState(
            sessionId=request.sessionId,
            intent=intent,
            selectedTool=tool_name,
            blockedReason=blocked_reason,
            awaitingConfirmation=awaiting_confirmation,
            pendingAction=tool_name if awaiting_confirmation else None,
        ),
    )
