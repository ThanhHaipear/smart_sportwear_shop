"""Conversation regressions with real graph and mocked external services; never writes shop data."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import uuid
import jwt
import pytest

from app.clients import catalog_api_client, search_api_client, backend_api_client
from app.services import llm_client, order_action_service
from app.schemas.action import CancelOrderResult


def token():
    return jwt.encode({"sub":"regression-user","role":"CUSTOMER","type":"access","exp":datetime.now(timezone.utc)+timedelta(minutes=10)}, "test-access-secret-that-is-at-least-32-bytes",algorithm="HS256")


async def send(client, message, session, authenticated=False, stream=False):
    response=await client.post('/chat/stream' if stream else '/chat',json={"sessionId":session,"message":message,"accessToken":token() if authenticated else None})
    assert response.status_code==200,response.text
    if stream:
        import json
        events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        return next(event for event in events if event.get('done'))
    return response.json()


@pytest.fixture
def products(monkeypatch):
    document={"productId":"product-jersey","name":"Argentina Home Jersey","slug":"argentina","status":"ACTIVE","brand":"Adidas","category":"Áo bóng đá","productType":"APPAREL","sportCodes":["FOOTBALL"],"variants":[
        {"id":"white-m","status":"ACTIVE","sku":"ARG-WHITE-M","size":"M","color":"Trắng","price":100000,"availableQuantity":4},
        {"id":"black-l","status":"ACTIVE","sku":"ARG-BLACK-L","size":"L","color":"Đen","price":150000,"availableQuantity":2}]}
    monkeypatch.setattr(search_api_client,'search_products',AsyncMock(return_value={"items":[{"productId":"product-jersey"}],"total":1}))
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[document]))
    monkeypatch.setattr(catalog_api_client,'get_index_document',AsyncMock(return_value=document))
    monkeypatch.setattr(llm_client,'chat_complete',AsyncMock(return_value=None))
    return document


@pytest.mark.parametrize('denial',['không đồng ý','không xác nhận','không ok','đừng hủy đơn ORD-12AB34CD'])
async def test_negation_never_executes_pending_cancellation(http_client,monkeypatch,denial):
    cancel=AsyncMock(return_value=CancelOrderResult(success=True,orderCode='ORD-12AB34CD'))
    monkeypatch.setattr(order_action_service,'cancel_order',cancel)
    sid=uuid.uuid4().hex
    initial=await send(http_client,'Hủy đơn ORD-12AB34CD',sid,True)
    assert initial['sessionState']['awaitingConfirmation']
    result=await send(http_client,denial,sid,True)
    assert result['sessionState']['intent']=='REJECT_ACTION'
    await send(http_client,'ok',sid,True)
    cancel.assert_not_awaited()


async def test_new_topic_cannot_confirm_old_action(http_client,monkeypatch,products):
    cancel=AsyncMock()
    monkeypatch.setattr(order_action_service,'cancel_order',cancel)
    sid=uuid.uuid4().hex
    await send(http_client,'Hủy đơn ORD-12AB34CD',sid,True)
    result=await send(http_client,'Tìm giày Reebok',sid,True)
    assert result['sessionState']['intent']=='PRODUCT_SEARCH'
    after=await send(http_client,'ok',sid,True)
    assert after['sessionState']['intent']!='CONFIRM_ACTION'
    cancel.assert_not_awaited()


async def test_real_order_code_and_single_explicit_confirmation(http_client,monkeypatch):
    cancel=AsyncMock(return_value=CancelOrderResult(success=True,orderCode='ORD-12AB34CD',orderStatus='CANCELLED',orderStatusLabel='Đã hủy'))
    monkeypatch.setattr(order_action_service,'cancel_order',cancel)
    sid=uuid.uuid4().hex
    initial=await send(http_client,'Hủy đơn ord-12ab34cd',sid,True)
    assert 'ORD-12AB34CD' in initial['reply']
    cancel.assert_not_awaited()
    result=await send(http_client,'đồng ý nhé!',sid,True)
    assert result['sessionState']['intent']=='CONFIRM_ACTION'
    assert cancel.await_args.args[0]=='ORD-12AB34CD'
    await send(http_client,'đồng ý',sid,True)
    assert cancel.await_count==1


async def test_missing_or_multiple_order_codes_do_not_create_pending(http_client):
    for message in ['Hủy đơn giúp tôi','Hủy đơn ORD-12AB34CD và ORD-22AB34CD']:
        result=await send(http_client,message,uuid.uuid4().hex,True)
        assert result['sessionState']['blockedReason']=='order_code_required'
        assert not result['sessionState']['awaitingConfirmation']


@pytest.mark.parametrize('message',['Tôi muốn mua áo size M','Tìm áo bóng đá Argentina size M dưới 500k'])
async def test_size_filter_stays_a_product_search(http_client,products,message):
    result=await send(http_client,message,uuid.uuid4().hex)
    assert result['sessionState']['intent']=='PRODUCT_SEARCH'
    items=result['toolCalls'][0]['result']['items']
    assert len(items)==1 and items[0]['availableSizes']==['M']
    assert '100,000' in result['reply']
    query=search_api_client.search_products.await_args.args[0]
    assert 'size' not in query and '500' not in query


@pytest.fixture
def scope_interpreter(monkeypatch):
    import json
    from app.config.settings import settings
    from app.providers.base_provider import Completion
    from app.routing import fallback_router
    from app.services.shopping_understanding import Changes

    monkeypatch.setattr(settings, "RETRIEVAL_INTELLIGENCE_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_EXTERNAL_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_SHOPPING_UNDERSTANDING_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_FAST_PROVIDER", "openai")
    monkeypatch.setattr(settings, "LLM_FAST_MODEL", "gpt-6-luna")
    monkeypatch.setattr(settings, "LLM_ALLOWED_PROVIDERS", ["openai"])
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-scope")
    interpretation = {
        "intent": "PRODUCT_RESULTS_SCOPE", "confidence": 0.95, "scope": "current",
        "keyword": None, "product_index": None,
        "changes": {name: None for name in Changes.model_fields},
        "clear_fields": [], "preferences": [],
    }
    model = AsyncMock(return_value=Completion(text=json.dumps(interpretation)))
    monkeypatch.setattr(fallback_router, "complete", model)
    return model


@pytest.mark.parametrize("stream", [False, True])
async def test_result_count_question_preserves_the_shopping_request(http_client, products, scope_interpreter, stream):
    sid = uuid.uuid4().hex
    await send(http_client, "Tìm áo Argentina", sid, stream=stream)
    scope_interpreter.assert_not_awaited()
    calls = search_api_client.search_products.await_count

    answer = await send(http_client, "Chỉ có 2 sản phẩm này thôi à?", sid, stream=stream)

    assert "lượt vừa rồi mình tìm được 1 mẫu phù hợp" in answer["reply"]
    assert "mẫu tương tự" in answer["reply"]
    assert search_api_client.search_products.await_count == calls
    scope_interpreter.assert_not_awaited()
    if stream:
        assert answer["products"] == []
    else:
        assert answer["toolCalls"] == []

    filtered = await send(http_client, "Dưới 90k", sid, stream=stream)
    assert filtered["sessionState"]["intent"] == "PRODUCT_SEARCH"
    assert "Trong tầm giá này" in filtered["reply"]
    assert "Tìm áo Argentina" not in filtered["reply"]
    scope_interpreter.assert_not_awaited()


async def test_scope_intent_without_a_list_asks_for_context(http_client, products, scope_interpreter):
    answer = await send(http_client, "Còn mẫu nào khác không?", uuid.uuid4().hex)

    assert "Mình chưa chắc" in answer["reply"]
    scope_interpreter.assert_awaited_once()
    search_api_client.search_products.assert_not_awaited()


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('sport_reply', ['giày đá banh', 'đá banh', 'đá banh size 42'])
async def test_shoe_shopping_conversation_understands_typos_and_short_followups(
    http_client, products, scope_interpreter, stream, sport_reply,
):
    from app.memory import session_store

    products.update(name='Giày đá bóng Turf Shadow', slug='turf-shadow',
                    productType='FOOTWEAR', category='Giày bóng đá', sportCodes=['FOOTBALL'])
    products['variants'][0].update(size='42')
    sid = uuid.uuid4().hex
    greeting = await send(http_client, 'hi', sid, stream=stream)
    assert 'Chào bạn' in greeting['reply'] and len(greeting['reply']) < 100

    typo = await send(http_client, 'tooi muon mua ggiay', sid, stream=stream)
    assert typo['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    assert 'đá bóng' in typo['reply'] and 'chạy bộ' in typo['reply']
    repeated = await send(http_client, 'tôi muốn mua giày', sid, stream=stream)
    assert repeated['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    assert typo['reply'] != repeated['reply']
    search_api_client.search_products.assert_not_awaited()
    scope_interpreter.assert_not_awaited()
    ctx = await session_store.get_context('guest:'+sid)
    assert ctx['shopping_request']['category_prompt'] == 'giày'

    result = await send(http_client, sport_reply, sid, stream=stream)
    assert result['sessionState']['intent'] == 'PRODUCT_SEARCH'
    assert 'Giày đá bóng Turf Shadow' in result['reply']
    assert 'Mình tìm được 1 mẫu' in result['reply']
    assert 'Còn:' not in result['reply']
    assert search_api_client.search_products.await_args.args[0] == 'giày bóng đá'
    ctx = await session_store.get_context('guest:'+sid)
    assert ctx['shopping_request']['parsed']['product_type'] == 'FOOTWEAR'
    assert ctx['shopping_request']['parsed']['sport_type_hint'] == 'bóng đá'
    assert ctx['shopping_request']['parsed']['size'] == ('42' if '42' in sport_reply else None)
    assert 'category_prompt' not in ctx['shopping_request']
    scope_interpreter.assert_not_awaited()
    if '42' not in sport_reply:
        assert 'Bạn thường mang size bao nhiêu' in result['reply']
        sized = await send(http_client, '42', sid, stream=stream)
        assert sized['sessionState']['intent'] == 'PRODUCT_SEARCH'
        assert search_api_client.search_products.await_args.kwargs['filters']['size'] == '42'
        assert 'Bạn thường mang size bao nhiêu' not in sized['reply']
        scope_interpreter.assert_not_awaited()


async def test_new_category_question_discards_previous_product_list(http_client, products, scope_interpreter):
    from app.memory import session_store

    sid = uuid.uuid4().hex
    await send(http_client, 'Tìm áo Argentina', sid, stream=True)
    assert (await session_store.get_context('guest:'+sid))['last_product_ids']
    answer = await send(http_client, 'Tôi muốn mua giày', sid, stream=True)
    assert answer['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    ctx = await session_store.get_context('guest:'+sid)
    assert ctx['last_product_ids'] == [] and ctx['selected_product_id'] is None
    assert ctx['shopping_request']['category_prompt'] == 'giày'


@pytest.mark.parametrize('stream',[False,True])
async def test_context_detail_and_color_followup_without_llm(http_client,products,stream):
    sid=uuid.uuid4().hex
    await send(http_client,'Tìm áo Argentina',sid,stream=stream)
    detail=await send(http_client,'Cái đầu tiên còn size M không?',sid,stream=stream)
    assert detail['sessionState']['intent']=='PRODUCT_DETAIL'
    assert 'còn 4' in detail['reply'] and '100,000' in detail['reply']
    color=await send(http_client,'Có màu đen không?',sid,stream=stream)
    assert color['sessionState']['intent']=='PRODUCT_DETAIL'
    assert 'không có hàng khả dụng' in color['reply']  # no black/M variant


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('first_detail', ['Mẫu đó còn size M không?', 'cho hoi mau do con size M khong?'])
async def test_variant_question_does_not_store_unavailable_color(http_client, products, first_detail, stream):
    sid = uuid.uuid4().hex
    await send(http_client, 'tim ao Argentina', sid, stream=stream)
    detail = await send(http_client, first_detail, sid, stream=stream)
    assert detail['sessionState']['intent'] == 'PRODUCT_DETAIL'
    assert 'còn 4' in detail['reply'] and 'màu RED' not in detail['reply']
    absent_color = await send(http_client, 'con mau do khong?', sid, stream=stream)
    assert 'màu RED' in absent_color['reply'] and 'không có hàng khả dụng' in absent_color['reply']
    next_size = await send(http_client, 'thế size L?', sid, stream=stream)
    assert 'size L: còn 2' in next_size['reply']


@pytest.mark.parametrize('release', [
    'Màu nào cũng được, mẫu đầu tiên còn size M không?',
    'mau sac khong thanh van de, cai dau tien con size M khong?',
])
@pytest.mark.parametrize('stream', [False, True])
async def test_release_variant_constraint_keeps_product_and_counts_all_colors(http_client, products, release, stream):
    products['variants'].append({**products['variants'][0], 'id': 'black-m', 'sku': 'ARG-BLACK-M',
                                 'color': 'Đen', 'availableQuantity': 7})
    sid = uuid.uuid4().hex
    await send(http_client, 'Tìm áo Argentina', sid, stream=stream)
    narrowed = await send(http_client, 'Mẫu này còn size M màu trắng không?', sid, stream=stream)
    assert 'còn 4' in narrowed['reply']
    broadened = await send(http_client, release, sid, stream=stream)
    assert 'size M: còn 11' in broadened['reply'] and 'Trắng, Đen' in broadened['reply']
    followup = await send(http_client, 'Cái đầu tiên size M giá bao nhiêu?', sid, stream=stream)
    assert 'size M: còn 11' in followup['reply']


async def test_release_budget_uses_same_search_without_loosening_size(http_client, products):
    sid = uuid.uuid4().hex
    await send(http_client, 'Tìm áo Argentina size M dưới 120k', sid)
    answer = await send(http_client, 'Không cần giới hạn ngân sách nữa', sid)
    assert answer['sessionState']['intent'] == 'PRODUCT_SEARCH'
    filters = search_api_client.search_products.await_args.kwargs['filters']
    assert filters['maxPrice'] is None and filters['size'] == 'M'
    assert answer['toolCalls'][0]['result']['items'][0]['availableSizes'] == ['M']


@pytest.mark.parametrize('stream', [False, True])
async def test_cold_resume_restores_selected_product_and_checks_fresh_catalog(http_client, products, monkeypatch, stream):
    from app.db import chat_history_repository
    from app.graph.nodes.save_result import drain_pending_saves
    from app.memory import store_factory
    from app.memory.in_memory_store import InMemorySessionStore

    checkpoints = {}

    async def persist(session_id, user_id, context, started_at):
        checkpoints[(session_id, user_id)] = context

    async def restore(session_id, user_id):
        return checkpoints.get((session_id, user_id), {})

    monkeypatch.setattr(chat_history_repository, 'save_shopping_context', persist)
    monkeypatch.setattr(chat_history_repository, 'load_shopping_context', restore)
    monkeypatch.setattr(chat_history_repository, 'load_last_messages', AsyncMock(return_value=[]))
    sid = uuid.uuid4().hex
    await send(http_client, 'Tìm áo Argentina size M', sid, stream=stream)
    await drain_pending_saves()
    assert checkpoints[('guest:' + sid, None)]['selected_product_id'] == products['productId']
    assert 'pending_action' not in checkpoints[('guest:' + sid, None)]
    assert 'chat_history' not in checkpoints[('guest:' + sid, None)]
    monkeypatch.setattr(store_factory, '_active_store', InMemorySessionStore())
    products['variants'][0]['availableQuantity'] = 6
    resumed = await send(http_client, 'Cái đầu tiên còn size M không?', sid, stream=stream)
    assert resumed['sessionState']['intent'] == 'PRODUCT_DETAIL' and 'còn 6' in resumed['reply']
    unrelated = await send(http_client, 'Cái đầu tiên còn size M không?', uuid.uuid4().hex, stream=stream)
    assert products['name'] not in unrelated['reply']
    await drain_pending_saves()


async def test_purchase_purpose_outlives_recent_messages_and_resets_with_category(http_client, products, scope_interpreter):
    import json
    from app.memory import session_store
    from app.providers.base_provider import Completion
    from app.services.shopping_understanding import Changes

    sid = uuid.uuid4().hex
    goal = 'mua tặng em trai mới tập chạy bộ'
    decision = {'intent': 'PRODUCT_DETAIL', 'confidence': .95, 'scope': 'current', 'product_index': 0,
                'keyword': None, 'changes': dict.fromkeys(Changes.model_fields), 'clear_fields': [],
                'preferences': [], 'goal': goal}
    scope_interpreter.return_value = Completion(text=json.dumps(decision))
    await send(http_client, 'Tìm áo Argentina size M', sid)
    await send(http_client, f'mau do con size M khong? Mình {goal}.', sid)
    context = await session_store.get_context('guest:' + sid)
    assert context['shopping_goal'] == goal
    for question in ('Chào shop', 'Phí ship bao nhiêu?', 'Có đổi size không?', 'Chào bạn', 'Phí giao hàng thế nào?'):
        await send(http_client, question, sid)
    context = await session_store.get_context('guest:' + sid)
    assert not any(goal in turn['content'] for turn in context['chat_history'])
    scope_interpreter.return_value = Completion(text=json.dumps({**decision, 'goal': None}))
    await send(http_client, 'mau do con size M khong?', sid)
    payload = json.loads(scope_interpreter.await_args.args[1][-1]['content'])
    assert payload['shopping_goal'] == goal
    await send(http_client, 'tooi muon mua ggiay', sid)
    context = await session_store.get_context('guest:' + sid)
    assert context['shopping_goal'] == '' and context['shopping_topic_turns'] == 1


@pytest.mark.parametrize('message,before_search', [
    ('Tìm giúp mình áo đấu Argentina còn hàng.', True),
    ('Kiếm áo đấu Argentina có sẵn size M nhé.', True),
    ('tim ao dau Argentina co san size M', True),
    ('tim ao dau Argentina', False),
])
@pytest.mark.parametrize('stream', [False, True])
async def test_extracts_product_identity_without_relaxing_stock(http_client, products, scope_interpreter, message, before_search, stream):
    import json
    from app.providers.base_provider import Completion
    from app.services.shopping_understanding import Changes

    products['variants'][1]['availableQuantity'] = 0
    scope_interpreter.return_value = Completion(text=json.dumps({
        'intent': 'PRODUCT_SEARCH', 'confidence': .95, 'scope': 'new', 'product_index': None,
        'keyword': 'Argentina', 'changes': dict.fromkeys(Changes.model_fields),
        'clear_fields': [], 'preferences': [], 'product_references': None,
    }))

    async def search_by_identity(query, **kwargs):
        items = [{'productId': 'product-jersey'}] if query == 'Argentina' else []
        return {'items': items, 'total': len(items)}

    search_api_client.search_products.side_effect = search_by_identity
    answer = await send(http_client, message, uuid.uuid4().hex, stream=stream)
    assert answer['sessionState']['intent'] == 'PRODUCT_SEARCH'
    assert search_api_client.search_products.await_args.args[0] == 'Argentina'
    scope_interpreter.assert_awaited_once()
    payload = json.loads(scope_interpreter.await_args.args[1][-1]['content'])
    actual_queries = [call.args[0] for call in search_api_client.search_products.await_args_list]
    if before_search:
        assert payload['task'] == 'extract_search_identity_before_search'
        assert actual_queries == ['Argentina']
    else:
        assert payload['task'] == 'extract_search_identity_after_no_match'
        assert actual_queries == ['ao dau Argentina', 'Argentina']
    result = answer['products'] if stream else answer['toolCalls'][0]['result']['items']
    assert len(result) == 1 and result[0]['name'] == products['name']
    if stream:
        assert result[0]['price'] == 100_000 and 'còn 4' in answer['reply']
    else:
        assert result[0]['availableSizes'] == ['M']


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('llm_enabled', [False, True])
async def test_release_color_carries_into_next_search(http_client, products, scope_interpreter, monkeypatch, stream, llm_enabled):
    import json
    from app.config.settings import settings
    from app.memory import session_store
    from app.providers.base_provider import Completion
    from app.services.shopping_understanding import Changes

    monkeypatch.setattr(settings, 'LLM_EXTERNAL_ENABLED', llm_enabled)
    products['variants'].append({**products['variants'][0], 'id': 'black-m', 'sku': 'ARG-BLACK-M',
                                 'color': 'Đen', 'availableQuantity': 7})
    sid = uuid.uuid4().hex
    await send(http_client, 'Tìm áo Argentina size M màu trắng', sid, stream=stream)
    decisions = {'intent': 'PRODUCT_DETAIL', 'confidence': .95, 'scope': 'current', 'product_index': 0,
                 'keyword': None, 'changes': {**dict.fromkeys(Changes.model_fields), 'size': 'M'},
                 'clear_fields': ['color_family'], 'preferences': []}
    scope_interpreter.return_value = Completion(text=json.dumps(decisions))
    broadened = await send(http_client, 'Từ giờ bỏ bộ lọc màu, mẫu đó còn size M không?', sid, stream=stream)
    assert 'size M: còn 11' in broadened['reply']
    saved = await session_store.get_context('guest:' + sid)
    assert saved['shopping_request']['parsed']['color_family'] is None

    search_api_client.search_products.reset_mock()
    change_size = {**decisions, 'intent': 'PRODUCT_SEARCH', 'product_index': None, 'clear_fields': [],
                   'changes': {**decisions['changes'], 'size': 'L'}}

    async def interpret_before_search(*args, **kwargs):
        search_api_client.search_products.assert_not_awaited()
        return Completion(text=json.dumps(change_size))

    scope_interpreter.side_effect = interpret_before_search
    next_size = await send(http_client, 'Đổi sang size L', sid, stream=stream)
    assert 'size L' in next_size['reply'] and '150,000' in next_size['reply']
    assert 'chưa thấy' not in next_size['reply']
    assert scope_interpreter.await_count == (2 if llm_enabled else 0)


async def test_add_context_variant_quantity_is_sent_to_backend(http_client,monkeypatch,products):
    post=AsyncMock(return_value={"data":{"id":"cart-test","items":[{"variantId":"white-m"}],"subtotal":200000}})
    monkeypatch.setattr(backend_api_client,'post',post)
    sid=uuid.uuid4().hex
    await send(http_client,'Tìm áo Argentina',sid,True)
    result=await send(http_client,'Thêm mẫu này size M màu trắng, hai chiếc vào giỏ',sid,True)
    assert result['toolCalls'][0]['result']['success']
    assert post.await_args.kwargs['json']=={'variantId':'white-m','quantity':2}
    assert post.await_args.args[0]=='/api/v1/cart/items'


async def test_ambiguous_variant_or_insufficient_stock_never_writes_cart(http_client,monkeypatch,products):
    post=AsyncMock()
    monkeypatch.setattr(backend_api_client,'post',post)
    for message in ['Thêm mẫu này vào giỏ','Thêm mẫu này size M màu trắng 5 chiếc vào giỏ','Thêm mẫu này size M màu trắng 1.5 chiếc vào giỏ','Thêm mẫu này size M màu trắng -2 chiếc vào giỏ']:
        sid=uuid.uuid4().hex
        await send(http_client,'Tìm áo Argentina',sid,True)
        result=await send(http_client,message,sid,True)
        assert not result['toolCalls'][0]['result']['success']
    post.assert_not_awaited()


async def test_size_advice_uses_computed_result(http_client):
    result=await send(http_client,'Tôi cao 1m70 nặng 65kg mặc size nào?',uuid.uuid4().hex)
    assert '**L**' in result['reply']
    assert 'tham khảo' in result['reply']


async def test_compound_policy_answer_and_supported_payment(http_client):
    result=await send(http_client,'Phí ship bao nhiêu và đổi trả trong mấy ngày?',uuid.uuid4().hex)
    assert '7 ngày' in result['reply'] and 'thanh toán' in result['reply']
    payment=await send(http_client,'Có thanh toán VNPAY không?',uuid.uuid4().hex)
    assert 'VietQR' in payment['reply'] and 'chưa' in payment['reply']


async def test_store_policy_questions_return_the_matching_section(http_client):
    cases = [
        ('Hotline của shop là gì?', 'Liên hệ hỗ trợ và hotline', '0243 834 1002'),
        ('Phi ship bao nhieu?', 'Phí giao hàng', 'bước thanh toán'),
        ('Giao hàng mất mấy ngày?', 'Thời gian giao hàng', 'phụ thuộc vào địa chỉ'),
        ('Lấy mã vận đơn ở đâu?', 'Kiểm tra trạng thái vận chuyển', 'Đơn hàng của tôi'),
        ('Có kiểm hàng trước khi thanh toán không?', 'Kiểm hàng và đơn vị vận chuyển', 'liên hệ shop'),
        ('Ai chịu phí gửi trả?', 'Quy trình trả hàng', 'bên chịu phí gửi trả'),
        ('Đổi trả được bao nhiêu ngày?', 'Thời hạn đổi trả', '7 ngày'),
        ('Thanh toán bằng cách nào?', 'Phương thức thanh toán', 'VietQR'),
        ('Mã VietQR hết hạn thì sao?', 'Thanh toán hết hạn hoặc chuyển sai', 'Không chuyển vào mã QR đã hết hạn'),
    ]
    for question, title, answer in cases:
        result = await send(http_client, question, uuid.uuid4().hex)
        assert result['sessionState']['intent'] == 'KNOWLEDGE_QA', question
        assert title in result['reply'] and answer in result['reply'], question
        assert len(result['toolCalls'][0]['result']['answers']) == 1, question


async def test_read_only_policy_paraphrases_cover_all_parts(http_client):
    session = uuid.uuid4().hex
    shipping = await send(http_client, 'Ship về Đà Nẵng mất mấy ngày? Tổng phí giao hàng là bao nhiêu?', session)
    assert 'bước thanh toán' in shipping['reply'] and 'phụ thuộc vào địa chỉ' in shipping['reply']
    returns = await send(http_client, 'Mặc chật có đổi size được không, phí gửi lại ai chịu?', session)
    assert 'Đổi size và các phương thức khác' in returns['reply'] and 'bên chịu phí gửi trả' in returns['reply']
    assert 'Chọn size cho từng môn thể thao' not in returns['reply']
    await send(http_client, 'Cho mình trả bằng MoMo hay thẻ được không?', session)
    payment = await send(http_client, 'Vậy trả tiền khi nhận được chứ?', session)
    assert payment['sessionState']['intent'] == 'KNOWLEDGE_QA' and 'COD' in payment['reply']


async def test_recent_order_paraphrase_is_private_and_no_confirmation_is_pending(http_client):
    session = uuid.uuid4().hex
    order = await send(http_client, 'Mình muốn xem đơn gần đây đã tới đâu rồi.', session)
    assert order['sessionState']['intent'] == 'ORDER_STATUS'
    assert 'đăng nhập' in order['reply'] and 'Đơn hàng của tôi' in order['reply']
    assert not order['toolCalls']
    confirm = await send(http_client, 'Ừ bạn xác nhận giúp mình.', session)
    assert 'chưa có thao tác nào đang chờ xác nhận' in confirm['reply']


async def test_related_request_without_a_source_asks_which_product(http_client, monkeypatch):
    from app.config.settings import settings

    monkeypatch.setattr(settings, 'RETRIEVAL_INTELLIGENCE_ENABLED', True)
    search = AsyncMock()
    monkeypatch.setattr(search_api_client, 'search_products', search)
    result = await send(http_client, 'Gợi ý mẫu tương tự nhé.', uuid.uuid4().hex, stream=True)
    assert 'tương tự sản phẩm nào' in result['reply']
    assert not result['products']
    search.assert_not_awaited()


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize(('question', 'size', 'policy_answer'), [
    ('Tôi tìm áo Argentina size M dưới 120k, cho hỏi đổi trả nếu mặc không vừa?', 'M', 'Điều kiện đổi trả'),
    ('Tìm áo Argentina dưới 120k phí ship bao nhiêu?', None, 'Phí giao hàng'),
    ('Cho mình xem áo Argentina size M dưới 120k phí vận chuyển thế nào?', 'M', 'Phí giao hàng'),
    ('Tìm áo Argentina size M dưới 120k cho mình hỏi phí ship bao nhiêu?', 'M', 'Phí giao hàng'),
    ('Tìm áo Argentina size M dưới 120k có trả tiền khi nhận hàng không?', 'M', 'Phương thức thanh toán'),
    ('Có trả tiền khi nhận hàng không rồi tìm áo Argentina size M dưới 120k giúp mình?', 'M', 'Phương thức thanh toán'),
    ('Áo Argentina size M dưới 120k có không, thanh toán COD được không?', 'M', 'Phương thức thanh toán'),
    ('Tìm áo Argentina size M dưới 120k có đổi size được không?', 'M', 'Đổi size và các phương thức khác'),
])
async def test_combined_policy_and_product_request_keeps_visible_products(http_client, products, monkeypatch, stream, question, size, policy_answer):
    from app.config.settings import settings
    from app.memory import session_store

    monkeypatch.setattr(settings, 'RETRIEVAL_INTELLIGENCE_ENABLED', True)
    session = uuid.uuid4().hex
    result = await send(http_client, question, session, stream=stream)
    assert result['sessionState']['intent'] == 'KNOWLEDGE_QA'
    if stream:
        assert [product['slug'] for product in result['products']] == ['argentina']
    assert policy_answer in result['reply'] and 'Argentina Home Jersey' in result['reply']
    assert '100,000' in result['reply']
    assert 'Cần làm rõ điều kiện phủ định' not in result['reply']
    ctx = await session_store.get_context('guest:'+session)
    assert ctx['last_product_ids'] == ['product-jersey']
    assert ctx['shopping_request']['parsed']['size'] == size
    assert ctx['shopping_request']['parsed']['price_max'] == 120000
    followup = await send(http_client, 'Mẫu đầu tiên giá bao nhiêu?', session, stream=stream)
    assert followup['sessionState']['intent'] == 'PRODUCT_DETAIL' and '100,000' in followup['reply']


async def test_shipping_question_about_a_named_item_does_not_start_a_search(http_client, products):
    answer = await send(http_client, 'Áo Argentina dưới 120k thì phí ship bao nhiêu?', uuid.uuid4().hex)
    assert 'Phí giao hàng' in answer['reply']
    search_api_client.search_products.assert_not_awaited()


@pytest.mark.parametrize('stream', [False, True])
async def test_payment_question_about_named_item_does_not_start_search(http_client, products, stream):
    answer = await send(http_client, 'Áo Argentina dưới 120k có trả tiền khi nhận hàng không?', uuid.uuid4().hex, stream=stream)
    assert 'COD' in answer['reply']
    search_api_client.search_products.assert_not_awaited()


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('budget', [90, 120])
async def test_recommendation_and_payment_answer_with_synthesis_enabled(
    http_client, products, scope_interpreter, monkeypatch, stream, budget,
):
    from app.config.settings import settings

    monkeypatch.setattr(settings, 'LLM_SHOPPING_SYNTHESIS_ENABLED', True)
    session = uuid.uuid4().hex
    answer = await send(http_client, f'Gợi ý áo Argentina size M dưới {budget}k có trả tiền khi nhận hàng không?', session, stream=stream)
    assert answer['sessionState']['intent'] == 'RECOMMEND_PRODUCTS'
    assert answer['reply'].count('Phương thức thanh toán') == 1
    assert 'COD' in answer['reply']
    if budget == 120:
        assert 'Argentina Home Jersey' in answer['reply']
        if stream:
            assert [product['slug'] for product in answer['products']] == ['argentina']
    else:
        assert 'chưa tìm được' in answer['reply']
    scope_interpreter.assert_not_awaited()
    llm_client.chat_complete.assert_not_awaited()


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('llm_enabled', [False, True])
@pytest.mark.parametrize('question', [
    'Chỉ có 2 mẫu tương tự này thôi à?',
    'Đây là toàn bộ danh sách gợi ý tương tự rồi sao?',
    'Có đúng 2 mẫu tương tự này thôi không?',
    'Mình thấy có ba lựa chọn này thôi hả?',
    'Co dung 4 doi tuong tu nay thoi khong',
    'Danh sách mẫu tương tự này đã hết chưa?',
    'Danh sách sản phẩm này đã hết chưa?',
    'Danh sách gợi ý này còn nữa không?',
])
async def test_suggestion_list_question_keeps_current_list(
    http_client, monkeypatch, scope_interpreter, stream, llm_enabled, question,
):
    from app.config.settings import settings
    from app.memory import session_store
    from app.schemas.product import RecommendationResult
    from app.tools import recommend_products_tool

    monkeypatch.setattr(settings, 'LLM_EXTERNAL_ENABLED', llm_enabled)
    search = AsyncMock()
    monkeypatch.setattr(search_api_client, 'search_products', search)
    recommend = AsyncMock(return_value=RecommendationResult(items=[], mode='related'))
    monkeypatch.setattr(recommend_products_tool, 'recommend_related', recommend)
    session = uuid.uuid4().hex
    ids = ['suggestion-a', 'suggestion-b']
    context = {
        'last_intent': 'RECOMMEND_PRODUCTS', 'last_product_ids': ids, 'product_list_presented': True,
        'last_products_summary': [{'id': i, 'name': i, 'slug': i} for i in ids],
        'selected_product_id': ids[0], 'selected_product_name': ids[0],
    }
    await session_store.update_context('guest:'+session, **context)
    answer = await send(http_client, question, session, stream=stream)
    assert answer['sessionState']['intent'] == 'PRODUCT_RESULTS_SCOPE'
    assert 'lượt vừa rồi mình tìm được 2 mẫu phù hợp' in answer['reply']
    assert answer['products' if stream else 'toolCalls'] == []
    recommend.assert_not_awaited()
    search.assert_not_awaited()
    scope_interpreter.assert_not_awaited()
    assert (await session_store.get_context('guest:'+session))['last_product_ids'] == ids

    next_turn = await send(http_client, 'Bạn có thể gợi ý thêm mẫu tương tự không?', session, stream=stream)
    assert next_turn['sessionState']['intent'] == 'RECOMMEND_PRODUCTS'
    recommend.assert_awaited_once()


async def test_choice_after_search_outage_offers_to_retry_without_a_new_search(http_client, monkeypatch):
    from app.config.settings import settings

    monkeypatch.setattr(settings, 'RETRIEVAL_INTELLIGENCE_ENABLED', True)
    search = AsyncMock(side_effect=search_api_client.SearchApiError('unavailable'))
    monkeypatch.setattr(search_api_client, 'search_products', search)
    session = uuid.uuid4().hex
    await send(http_client, 'Tìm áo chạy bộ size M', session, stream=True)
    search.reset_mock()
    result = await send(http_client, 'Giữa các mẫu vừa tìm, bạn chọn giúp mình một mẫu đi.', session, stream=True)
    assert 'chưa lấy được dữ liệu sản phẩm' in result['reply'] and 'thử tìm lại' in result['reply']
    assert not result['products']
    search.assert_not_awaited()
