import copy,json
from dataclasses import asdict
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.providers.base_provider import Completion
from app.services import shopping_understanding as service
from app.retrieval.product.parser.query_parser import parse_query
from app.graph.nodes.intent_router import intent_router_node
from app.graph.nodes.tool_selector import _build_tool_args


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_DICTIONARY_ENABLED',False)
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_LEARNING_ENABLED',False)
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_SHOPPING_UNDERSTANDING_ENABLED',True)
    monkeypatch.setattr(settings,'MODEL_PROVIDER','openai')
    monkeypatch.setattr(settings,'MODEL_NAME','gpt-6-luna')
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    monkeypatch.setattr(settings,'LLM_ALLOWED_PROVIDERS',['openai'])
    monkeypatch.setattr(settings,'LLM_FAST_PROVIDER','')
    monkeypatch.setattr(settings,'LLM_FAST_MODEL','')
    from app.routing import fallback_router
    model=AsyncMock(return_value=None)
    monkeypatch.setattr(fallback_router,'complete',model)
    return model


def decision(**values):
    return {**dict(intent='PRODUCT_SEARCH',confidence=.95,scope='current',product_index=None,keyword=None,
                changes={k:None for k in service.Changes.model_fields},clear_fields=[],preferences=[]),**values}


def state(message='Nới lên một cỡ giúp mình'):
    previous=asdict(parse_query('Áo chạy bộ nam size M màu navy dưới 600k'))
    return {'message':message,'session_id':'synthetic-understanding','session_context':{
        'last_intent':'RECOMMEND_PRODUCTS','shopping_request':{'parsed':previous},
        'last_product_ids':['private-id-a','private-id-b'],'selected_product_id':'private-id-a',
        'last_products_summary':[{'id':'private-id-a','name':'Áo Aero Navy'},{'id':'private-id-b','name':'Áo Uni Cloud'}],
        'chat_history':[{'role':'user','content':'private-history-must-not-leave'}],
        'selected_variant_hints':{'size':'M'},'access_token':'private-token-must-not-leave'},
        'parsed_query':asdict(parse_query(message))}


async def test_uncertain_size_change_calls_openai_once_and_preserves_constraints(config):
    value=decision();value['changes']['size']='L'
    config.return_value=Completion(text=json.dumps(value))
    original=copy.deepcopy(settings.OPENAI_RESPONSE_SCHEMA);s=state();before=copy.deepcopy(s)
    result=await intent_router_node(s)
    assert result['intent']=='PRODUCT_SEARCH' and result['parsed_query']['size']=='L'
    assert result['parsed_query']['price_max']==600000 and result['parsed_query']['gender']=='MEN'
    assert result['parsed_query']['color_family']=='BLUE'
    assert result['parsed_query']['keyword']==s['session_context']['shopping_request']['parsed']['keyword']
    config.assert_awaited_once()
    cfg,messages=config.await_args.args
    outgoing=json.dumps(messages,ensure_ascii=False)
    assert all(secret not in outgoing for secret in ('private-id','private-history','private-token','synthetic-key'))
    assert cfg.OPENAI_RESPONSE_SCHEMA['additionalProperties'] is False
    assert cfg.LLM_APPROVED_FALLBACKS==[] and cfg.LLM_RETRIES_PER_MODEL==0
    assert config.await_args.kwargs['operation']=='shopping_understanding'
    assert config.await_args.kwargs.get('tools') is None
    assert settings.OPENAI_RESPONSE_SCHEMA==original and s==before


@pytest.mark.parametrize("message", [
    "Chỉ có 2 sản phẩm này thôi à?",
    "Hai lựa chọn này đã là toàn bộ danh sách mình xem được chưa vậy?",
])
async def test_questions_about_the_list_are_interpreted_by_the_model(config, message):
    s = state(message)
    s["session_context"]["last_intent"] = "PRODUCT_SEARCH"
    config.return_value = Completion(text=json.dumps(decision(intent="PRODUCT_RESULTS_SCOPE")))

    result = await intent_router_node(s)

    assert result["intent"] == "PRODUCT_RESULTS_SCOPE"
    assert result["shopping_understanding_status"] == "accepted"
    assert "parsed_query" not in result
    config.assert_awaited_once()
    outgoing = json.loads(config.await_args.args[1][-1]["content"])
    assert outgoing["list_context"] == "PRODUCT_SEARCH"
    assert not any("id" in product for product in outgoing["products"])
    assert parse_query("chỉ có 2 sản phẩm này").size is None
    assert parse_query("giày cỡ 42").size == "42"


async def test_model_cannot_change_filters_on_a_scope_question(config):
    s = state("Hai lựa chọn này đã là toàn bộ danh sách chưa?")
    s["session_context"]["last_intent"] = "PRODUCT_SEARCH"
    value = decision(intent="PRODUCT_RESULTS_SCOPE")
    value["changes"]["price_max"] = 500000
    config.return_value = Completion(text=json.dumps(value))

    result = await intent_router_node(s)

    assert result["shopping_understanding_status"] == "clarify"
    assert "parsed_query" not in result


async def test_unknown_preference_can_compare_without_keyword_rule(config):
    s=state('Mình dễ bị bí bách lắm');s['session_context']['last_intent']='SHOPPING_CLARIFY'
    value=decision(intent='PRODUCT_COMPARE',preferences=['breathable'])
    config.return_value=Completion(text=json.dumps(value))
    result=await intent_router_node(s)
    assert result['intent']=='PRODUCT_COMPARE'
    args=_build_tool_args(result['intent'],{**s,**result})
    from app.services.comparison_service import references
    assert references(args['message'],args['context'])==['Áo Aero Navy','Áo Uni Cloud']
    assert 'ưu tiên thoáng khí' in service.question({**s,**result})


async def test_clear_budget_does_not_clear_size_or_color(config):
    value=decision(clear_fields=['price_min','price_max'])
    config.return_value=Completion(text=json.dumps(value))
    result=await intent_router_node(state('Bỏ trần ngân sách giúp mình'))
    assert result['parsed_query']['price_max'] is None and result['parsed_query']['size']=='M'


async def test_detail_index_is_mapped_to_server_owned_id(config):
    value=decision(intent='PRODUCT_DETAIL',product_index=1);value['changes']['size']='L'
    config.return_value=Completion(text=json.dumps(value))
    s=state('Xem kỹ lựa chọn cuối giúp mình')
    result=await service.understand(s,{'intent':'UNKNOWN','intent_confidence':.4})
    args=_build_tool_args(result['intent'],{**s,**result})
    assert args=={'product_id':'private-id-b','size_hint':'L','color_hint':None}


async def test_ambiguous_unaccented_reference_calls_openai_but_clear_reference_does_not(config):
    value = decision(intent='PRODUCT_DETAIL', product_index=0)
    value['changes']['size'] = 'M'
    config.return_value = Completion(text=json.dumps(value))
    for text in ('Mẫu đó còn size M không?', 'Cái đầu tiên còn size M không?'):
        s = state(text)
        await intent_router_node(s)
    config.assert_not_awaited()

    s = state('mau do con size M khong?')
    output = await intent_router_node(s)
    config.assert_awaited_once()
    assert output['shopping_understanding_status'] == 'accepted'
    assert _build_tool_args('PRODUCT_DETAIL', {**s, **output}) == {
        'product_id': 'private-id-a', 'size_hint': 'M', 'color_hint': None,
    }


@pytest.mark.parametrize('goal,accepted', [
    ('tặng em trai mới tập chạy bộ', True),
    ('tặng đồng nghiệp tập tennis', False),
])
async def test_model_can_use_recent_shopping_purpose_but_cannot_invent_it(config, goal, accepted):
    s = state('Mình muốn thoáng hơn một chút')
    s['session_context']['last_intent'] = 'PRODUCT_COMPARE'
    s['chat_history'] = [
        {'role': 'user', 'content': 'Mua để tặng em trai mới tập chạy bộ.'},
        {'role': 'assistant', 'content': 'Bạn muốn ưu tiên kiểu gì?'},
        {'role': 'user', 'content': 'Email của tôi là qa-customer@example.com'},
        {'role': 'assistant', 'content': 'Địa chỉ giao hàng của bạn?'},
    ]
    config.return_value = Completion(text=json.dumps(decision(intent='PRODUCT_COMPARE', goal=goal)))
    result = await service.understand(s, {'intent': 'UNKNOWN', 'intent_confidence': .5})
    assert result['shopping_understanding_status'] == ('accepted' if accepted else 'clarify')
    payload = json.loads(config.await_args.args[1][-1]['content'])
    assert payload['recent_customer_messages'] == ['Mua để tặng em trai mới tập chạy bộ.']
    assert 'qa-customer@example.com' not in json.dumps(payload)
    if accepted:
        assert result['shopping_understanding']['goal'] == goal


async def test_model_clears_variant_filter_for_indirect_wording(config):
    s = state('Tông thế nào mình cũng linh hoạt, xem giúp cái đầu tiên còn size M chứ?')
    s['session_context']['selected_variant_hints'] = {'size': 'M', 'color': 'trắng'}
    config.return_value = Completion(text=json.dumps(decision(
        intent='PRODUCT_DETAIL', product_index=0, clear_fields=['color_family'],
    )))
    result = await service.understand(s, {'intent': 'PRODUCT_DETAIL', 'intent_confidence': .95})
    assert result['shopping_understanding_status'] == 'accepted'
    assert _build_tool_args('PRODUCT_DETAIL', {**s, **result}) == {
        'product_id': 'private-id-a', 'size_hint': 'M', 'color_hint': None,
    }


def test_recent_history_excludes_text_from_previous_shopping_topic():
    from app.memory.conversation_context import recent_shopping_messages

    s = state('Mình đang xem mẫu khác')
    s['session_context']['shopping_topic_turns'] = 1
    s['chat_history'] = [
        {'role': 'user', 'content': 'Mua để tặng em trai mới tập chạy bộ.'},
        {'role': 'assistant', 'content': 'Bạn thích loại giày nào?'},
        {'role': 'user', 'content': 'Cho mình xem áo Argentina.'},
        {'role': 'assistant', 'content': 'Mình tìm được một mẫu.'},
    ]
    assert recent_shopping_messages(s) == ['Cho mình xem áo Argentina.']


@pytest.mark.parametrize('product_references,accepted', [
    (['Storm Runner', 'City Pace'], True), (['Storm Runner', 'Rogue Unknown'], False),
    (['Storm Runner', 'Runner'], False),
])
async def test_new_comparison_accepts_only_names_from_current_question(config, product_references, accepted):
    value = decision(intent='PRODUCT_COMPARE', scope='new', product_references=product_references)
    config.return_value = Completion(text=json.dumps(value))
    s = state('So sánh giúp mình. Storm Runner, City Pace. Mình mua để đi làm.')
    s['session_context'] = {}
    output = await intent_router_node(s)
    config.assert_awaited_once()
    assert output['shopping_understanding_status'] == ('accepted' if accepted else 'clarify')
    if accepted:
        args = _build_tool_args('PRODUCT_COMPARE', {**s, **output})
        assert args['product_references'] == product_references
        assert not args.get('shortlist_ids')


async def test_partial_comparison_can_recover_validated_names_once(config, monkeypatch):
    from app.tools import compare_products_tool

    refs = ['Storm Runner', 'City Pace']
    config.return_value = Completion(text=json.dumps(decision(intent='PRODUCT_COMPARE', scope='new', product_references=refs)))
    comparison = AsyncMock(side_effect=[
        {'comparisonStatus': 'partial', 'missingReferences': ['City Pace để mặc đi làm']},
        {'comparisonStatus': 'complete', 'items': [{'name': name} for name in refs]},
    ])
    monkeypatch.setattr(compare_products_tool, 'compare', comparison)
    result = await compare_products_tool.run({'message': 'So sánh Storm Runner với City Pace để mặc đi làm'})
    assert result['comparisonStatus'] == 'complete'
    assert comparison.await_args.kwargs['product_references'] == refs
    assert comparison.await_count == 2
    config.assert_awaited_once()


@pytest.mark.parametrize('message',['Tìm áo chạy bộ size M dưới 600k','Hủy đơn TEST-0001','Thêm áo vào giỏ','Xin chào','Mình cao 170cm nặng 65kg'])
async def test_clear_or_private_intents_keep_rule_route_without_model(config,message):
    await intent_router_node(state(message));config.assert_not_called()


@pytest.mark.parametrize('field,value',[('intent','CANCEL_ORDER'),('confidence',.3),('product_index',True),('keyword','Phantom invented product')])
async def test_bad_decisions_fail_to_clarification(config,field,value):
    raw=decision();raw[field]=value;config.return_value=Completion(text=json.dumps(raw))
    result=await intent_router_node(state())
    assert result['shopping_understanding_status']=='clarify'
    from app.graph.nodes.select_mode import select_mode_node
    assert (await select_mode_node({**state(),**result}))['execution_mode']=='clarify'


@pytest.mark.parametrize('change',[{'price_max':True},{'price_max':-1},{'size':'XXXL-invented'},{'color_family':'MAGIC'},{'price_min':700000,'price_max':400000}])
async def test_invalid_filter_values_are_never_applied(config,change):
    raw=decision();raw['changes'].update(change);config.return_value=Completion(text=json.dumps(raw))
    assert (await intent_router_node(state()))['shopping_understanding_status']=='clarify'


@pytest.mark.parametrize('raw',['not json','{"intent":"PRODUCT_SEARCH"}',json.dumps({**decision(),'tool':'delete_all'})])
async def test_malformed_or_extra_fields_do_not_reach_tools(config,raw):
    config.return_value=Completion(text=raw)
    assert (await intent_router_node(state()))['shopping_understanding_status']=='clarify'


async def test_conflicting_clear_and_set_is_rejected(config):
    raw=decision(clear_fields=['size']);raw['changes']['size']='L'
    config.return_value=Completion(text=json.dumps(raw))
    assert (await intent_router_node(state()))['shopping_understanding_status']=='clarify'


async def test_new_search_does_not_inherit_old_budget_or_size(config):
    value=decision(scope='new',keyword='đôi khác');value['changes']['product_type']='FOOTWEAR'
    config.return_value=Completion(text=json.dumps(value))
    result=await service.understand(state('Cho mình đôi khác'),{'intent':'UNKNOWN','intent_confidence':.4})
    assert result['parsed_query']['product_type']=='FOOTWEAR'
    assert result['parsed_query']['size'] is None and result['parsed_query']['price_max'] is None


@pytest.mark.parametrize('toggle',['LLM_SHOPPING_UNDERSTANDING_ENABLED','LLM_EXTERNAL_ENABLED'])
async def test_feature_and_external_call_switches_are_respected(monkeypatch,config,toggle):
    monkeypatch.setattr(settings,toggle,False)
    result=await intent_router_node(state())
    assert 'shopping_understanding_status' not in result;config.assert_not_called()


async def test_pending_action_is_never_reinterpreted(config):
    s=state();s['session_context']['pending_action']='cancel_order'
    result=await service.understand(s,{'intent':'UNKNOWN','intent_confidence':.4})
    assert 'shopping_understanding_status' not in result;config.assert_not_called()


async def test_only_openai_target_is_used(monkeypatch,config):
    monkeypatch.setattr(settings,'LLM_FAST_PROVIDER','anthropic')
    await intent_router_node(state());config.assert_not_called()


@pytest.mark.parametrize('stream',[False,True])
async def test_invalid_json_asks_again_without_tools_or_second_model(http_client,monkeypatch,config,stream):
    from app.memory import session_store
    from app.graph.nodes import save_result
    from app.services import llm_client
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    config.return_value=Completion(text='{"intent":"CANCEL_ORDER"}')
    generic=AsyncMock(side_effect=AssertionError('no generic agent'));monkeypatch.setattr(llm_client,'select_tool',generic)
    sid='synthetic-understanding-invalid-'+str(stream)
    await session_store.save_context('guest:'+sid,state()['session_context'])
    response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':state()['message']})
    assert response.status_code==200
    result=response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    assert 'Mình chưa chắc' in result['reply']
    generic.assert_not_called();config.assert_awaited_once()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize('message',['Giúp mình nhé, api_key=sk-synthetic-prohibited-value','Mình cần tư vấn, email person@example.com'])
async def test_sensitive_data_stops_before_provider(config,message):
    result=await service.understand(state(message),{'intent':'UNKNOWN','intent_confidence':.4})
    assert result['shopping_understanding_status']=='clarify';config.assert_not_called()


async def test_no_result_does_not_fall_back_to_general_agent(config):
    result=await intent_router_node(state())
    from app.graph.nodes.select_mode import select_mode_node
    assert (await select_mode_node({**state(),**result}))['execution_mode']=='clarify'
    config.assert_awaited_once()


async def test_model_clarification_does_not_repeat_known_category(config):
    config.return_value=Completion(text=json.dumps(decision(intent='SHOPPING_CLARIFY')))
    s=state();s['session_context']['last_products_summary']=[]
    result=await intent_router_node(s)
    from app.services.shopping_clarification import reply
    answer=await reply({**s,**result})
    assert 'điều chỉnh size, màu hay ngân sách' in answer
    assert 'áo, quần hay giày' not in answer
    config.assert_awaited_once()


@pytest.mark.parametrize('message,expected',[
    ('Cần mặc mát dễ chịu hơn nhé',['breathable']),
    ('Mình muốn mặc mát và thích vải nhẹ',['breathable','lightweight']),
])
async def test_interpretation_keeps_lightweight_only_when_requested(config,message,expected):
    # Replay the JSON shape returned by OpenAI in the failing test.
    raw=decision(intent='PRODUCT_COMPARE',preferences=['breathable','lightweight'],confidence=.82)
    config.return_value=Completion(text=json.dumps(raw))
    s=state(message);s['session_context']['last_intent']='PRODUCT_COMPARE'
    result=await service.understand(s,{'intent':'UNKNOWN','intent_confidence':.4})
    assert result['shopping_understanding']['preferences']==expected
    from app.services.product_answers import comparison_conclusion
    items=[{'name':'Aero','description':'Thoáng khí.','verifiedFeatures':['breathable']},
           {'name':'Uni','description':'Dài tay.','verifiedFeatures':['long_sleeve']}]
    reply=comparison_conclusion(items,message,preferences=expected)
    assert 'nghiêng về Aero' in reply and 'số đo khối lượng' not in reply
    assert 'số đo khối lượng' in comparison_conclusion(items,'Mẫu nào nhẹ hơn?',preferences=expected)


@pytest.mark.parametrize('stream',[False,True])
async def test_real_graph_uses_validated_patch_and_keeps_sse(http_client,monkeypatch,config,stream):
    from app.tools.registry import registry
    from app.memory import session_store
    from app.graph.nodes import save_result
    from app.services import llm_client
    raw=decision();raw['changes']['size']='L';config.return_value=Completion(text=json.dumps(raw))
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    generic=AsyncMock(side_effect=AssertionError('generic agent not permitted'));monkeypatch.setattr(llm_client,'select_tool',generic)
    item={'productId':'synthetic-a','slug':'a','name':'Áo Aero Navy','priceMin':429000,
          'priceMax':429000,'totalAvailable':1,'availableColors':['Xanh navy'],'availableSizes':['L'],
          'matchingVariants':[{'size':'L','color':'Xanh navy','price':429000,'available':1}]}
    definition,_=registry.get('search_products');search=AsyncMock(return_value={'items':[item],'total':1})
    monkeypatch.setitem(registry._tools,'search_products',(definition,search))
    sid='synthetic-understanding-http-'+str(stream)
    await session_store.save_context('guest:'+sid,state()['session_context'])
    response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':state()['message'],'isNewSession':False})
    assert response.status_code==200
    result=response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    assert result['sessionState']['intent']=='PRODUCT_SEARCH'
    assert 'size L' in result['reply'] and 'giá không quá 600,000đ' in result['reply']
    query=search.await_args.args[0]['parsed_query']
    assert query['size']=='L' and query['price_max']==600000 and query['color_family']=='BLUE'
    stored=await session_store.get_context('guest:'+sid)
    assert stored['shopping_request']['parsed']['size']=='L'
    generic.assert_not_called();config.assert_awaited_once()
    await save_result.drain_pending_saves()


@pytest.fixture
def compared_shirts(monkeypatch):
    from app.clients import catalog_api_client, search_api_client
    from app.graph.nodes import save_result

    def document(product_id, name, feature, color, price):
        return {'productId': product_id, 'slug': product_id, 'name': name, 'description': feature,
                'status': 'ACTIVE', 'category': 'Áo chạy bộ', 'productType': 'APPAREL', 'sportCodes': ['RUNNING'],
                'variants': [{'id': product_id+'-m', 'sku': product_id+'-M', 'status': 'ACTIVE', 'size': 'M',
                              'color': color, 'price': price, 'availableQuantity': 4}]}

    docs = {'aero': document('aero', 'Áo chạy bộ Aero Navy', 'Thoáng khí.', 'Xanh navy', 429000),
            'uni': document('uni', 'Áo chạy bộ dài tay Uni Cloud', 'Dài tay.', 'Trắng', 499000)}

    async def search(query, **kwargs):
        ids = [key for key in docs if key in query.lower()]
        return {'items': [{'productId': key} for key in ids]}

    search_api = AsyncMock(side_effect=search)
    monkeypatch.setattr(search_api_client, 'search_products', search_api)
    monkeypatch.setattr(catalog_api_client, 'get_index_documents', AsyncMock(side_effect=lambda ids: [docs[key] for key in ids]))
    monkeypatch.setattr(save_result, '_db_save', AsyncMock())
    monkeypatch.setattr(settings, 'LLM_SHOPPING_SYNTHESIS_ENABLED', False)
    return search_api


@pytest.mark.parametrize('model_returns_json', [True, False])
async def test_advice_comparison_calls_model_before_search_and_has_safe_fallback(
    http_client, config, compared_shirts, model_returns_json,
):
    async def interpret_before_search(*args, **kwargs):
        compared_shirts.assert_not_awaited()
        if model_returns_json:
            return Completion(text=json.dumps(decision(
                intent='PRODUCT_COMPARE', scope='new', product_references=['Aero Navy', 'Uni Cloud'],
                goal='chạy sáng sớm',
            )))
        return None

    config.side_effect = interpret_before_search
    message = 'So sánh Aero Navy với Uni Cloud để chạy sáng sớm' if model_returns_json else (
        'So sánh Aero Navy với Uni Cloud. Nếu trời nóng thì mẫu nào phù hợp?'
    )
    r = await http_client.post('/chat/stream', json={
        'sessionId': 'synthetic-compare-before-search-' + str(model_returns_json), 'message': message,
    })
    events = (json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: '))
    result = next(event for event in events if event.get('done'))
    assert result['sessionState']['intent'] == 'PRODUCT_COMPARE'
    assert {item['slug'] for item in result['products']} == {'aero', 'uni'}
    assert 'mình nghiêng về Áo chạy bộ Aero Navy' in result['reply']
    if model_returns_json:
        assert 'chạy sáng sớm' in result['reply'] and 'giá khởi điểm thấp nhất' in result['reply']
    assert compared_shirts.await_count == 2
    config.assert_awaited_once()


async def test_comparison_goal_enables_sse_synthesis_and_appends_grounded_advice(
    http_client, config, compared_shirts, monkeypatch,
):
    from app.services import llm_client

    goal = 'chạy sáng sớm'
    config.return_value = Completion(text=json.dumps(decision(
        intent='PRODUCT_COMPARE', scope='new', product_references=['Aero Navy', 'Uni Cloud'], goal=goal,
    )))
    monkeypatch.setattr(settings, 'LLM_SHOPPING_SYNTHESIS_ENABLED', True)
    calls = []

    async def synthesize(messages, *, tier):
        assert goal in messages[-1]['content']
        calls.append(tier)
        yield json.dumps({'products': [
            {'name':'Áo chạy bộ Aero Navy','size':'M','color':'Xanh navy','price':429000,'available':True,'features':[]},
            {'name':'Áo chạy bộ dài tay Uni Cloud','size':'M','color':'Trắng','price':499000,'available':True,'features':[]},
        ]})

    monkeypatch.setattr(llm_client, 'stream_once', synthesize)
    r = await http_client.post('/chat/stream', json={
        'sessionId':'synthetic-compare-goal-synthesis','message':'So sánh Aero Navy với Uni Cloud để chạy sáng sớm',
    })
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ')]
    result = next(event for event in events if event.get('done'))
    assert calls == ['fast']
    assert {item['slug'] for item in result['products']} == {'aero', 'uni'}
    assert 'mình nghiêng về Áo chạy bộ Aero Navy' in result['reply']
    assert result['reply'].count('giá khởi điểm thấp nhất') == 1
    assert ''.join(event.get('delta', '') for event in events) == result['reply']


async def test_preference_only_openai_search_uses_existing_comparison(http_client, config, compared_shirts):
    from app.graph.nodes import save_result

    # Replay the real OpenAI JSON fields for the failed widget turn.
    config.return_value = Completion(text=json.dumps(decision(confidence=.94, preferences=['long_sleeve'])))
    sid = 'synthetic-replay-comparison-preference'
    start = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert start.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'
    compared_shirts.reset_mock()
    response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': 'Mình muốn che tay tới cổ tay'})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    result = next(event for event in events if event.get('done'))
    assert result['sessionState']['intent'] == 'PRODUCT_COMPARE'
    assert 'nghiêng về Áo chạy bộ dài tay Uni Cloud' in result['reply']
    assert 'đã xác nhận dài tay' in result['reply']
    assert 'Kiểu tay áo: chưa được xác nhận' not in result['reply']
    assert {product['slug'] for product in result['products']} == {'aero', 'uni'}
    compared_shirts.assert_not_awaited()
    config.assert_awaited_once()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize('message,scope', [
    ('Mình muốn che tay tới cổ tay', 'new'), ('Tìm thêm mẫu khác nhé', 'current'),
    ('Còn mẫu nào dài tay khác không?', 'current'), ('Mẫu dưới 450k', 'current'),
])
def test_preferences_do_not_override_new_search_or_explicit_filters(message, scope):
    original = state(message)
    original['session_context']['last_intent'] = 'PRODUCT_COMPARE'
    raw = decision(scope=scope, preferences=['long_sleeve'])
    result = service.apply(original, service.Interpretation.model_validate(raw))
    assert result['intent'] == 'PRODUCT_SEARCH'
    assert 'long_sleeve' in result['parsed_query']['required_features']


async def test_vague_choice_asks_for_criteria_without_losing_shortlist(http_client, config, compared_shirts, monkeypatch):
    from app.graph.nodes import save_result
    from app.memory import session_store

    monkeypatch.setattr(settings, 'SHOPPING_CONTEXT_DICTIONARY_ENABLED', True)
    sid = 'synthetic-clarify-active-comparison'
    initial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert initial.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'
    before = await session_store.get_context('guest:'+sid)
    compared_shirts.reset_mock()

    next_turn = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Mình phân vân, mẫu nào ổn hơn cho mình nhỉ?'})
    payload = next_turn.json()
    assert payload['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    assert 'bạn ưu tiên mức giá, kiểu dáng hay tính năng nào' in payload['reply']
    assert 'So sánh theo dữ liệu' not in payload['reply']
    compared_shirts.assert_not_awaited()
    after = await session_store.get_context('guest:'+sid)
    for key in ('last_intent', 'last_products_summary', 'shopping_request'):
        assert after.get(key) == before.get(key)

    answered = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Ưu tiên dài tay'})
    assert 'nghiêng về Áo chạy bộ dài tay Uni Cloud' in answered.json()['reply']
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize(('message', 'stock', 'expected', 'uses_model'), [
    ('bạn chọn đại đi', 4, 'Mình chọn Áo chạy bộ dài tay Uni Cloud', False),
    ('Mình giao bạn quyết định, gợi ý giúp mình một mẫu', 0, 'Mình chưa xác nhận được mẫu nào', True),
])
async def test_delegated_choice_checks_catalog_and_retains_context(http_client, config, compared_shirts, message, stock, expected, uses_model):
    from app.clients import catalog_api_client
    from app.graph.nodes import save_result
    from app.memory import session_store

    sid = f'synthetic-delegated-choice-{stock}'
    initial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert initial.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'
    request = {'product_ids': ['aero', 'uni'], 'parsed': asdict(parse_query('Size M dưới 550k'))}
    await session_store.update_context('guest:'+sid, shopping_request=request)
    clarification = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Nên chọn mẫu nào?'})
    assert clarification.json()['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    before = await session_store.get_context('guest:'+sid)
    catalog = catalog_api_client.get_index_documents
    aero, uni = await catalog(['aero', 'uni'])
    aero['variants'][0]['price'] = 580000
    aero['variants'].append({**aero['variants'][0], 'id': 'aero-l', 'size': 'L', 'price': 200000})
    uni['variants'][0]['availableQuantity'] = stock
    catalog.reset_mock()
    compared_shirts.reset_mock()
    config.assert_not_awaited()
    config.return_value = Completion(text=json.dumps(decision(intent='PRODUCT_SHORTLIST_PICK')))

    response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': message})
    assert response.status_code == 200
    result = next(event for line in response.text.splitlines() if line.startswith('data: ')
                  and (event := json.loads(line[6:])).get('done'))
    assert expected in result['reply']
    assert '200,000đ' not in result['reply']
    assert [(product['slug'], product['price']) for product in result['products']] == ([('uni', 499000)] if stock else [])
    assert config.await_count == int(uses_model)
    catalog.assert_awaited_once_with(['aero', 'uni'])
    compared_shirts.assert_not_awaited()
    after = await session_store.get_context('guest:'+sid)
    assert after['last_products_summary'] == before['last_products_summary']
    assert after['shopping_request'] == before['shopping_request'] == request
    assert after['selected_product_id'] == ('uni' if stock else before['selected_product_id'])
    await save_result.drain_pending_saves()


def test_model_cannot_choose_a_product_index_for_delegated_choice():
    value = decision(intent='PRODUCT_SHORTLIST_PICK', product_index=0)
    original = state()
    original['session_context']['product_list_presented'] = True
    with pytest.raises(ValueError, match='invalid_shortlist_pick'):
        service.apply(original, service.Interpretation.model_validate(value))


def test_delegated_choice_rejects_legacy_list_without_presentation_context():
    value = service.Interpretation.model_validate(decision(intent='PRODUCT_SHORTLIST_PICK'))
    with pytest.raises(ValueError, match='invalid_shortlist_pick'):
        service.apply(state(), value)


async def test_delegated_choice_uses_every_card_and_excludes_hidden_results(http_client, config, monkeypatch):
    from app.clients import catalog_api_client, search_api_client
    from app.graph.nodes import response_generator, save_result
    from app.memory import session_store

    prices = {'hidden': 100000, 'one': 500000, 'two': 400000, 'three': 300000, 'four': 200000}
    docs = {
        key: {'productId': key, 'slug': key, 'name': f'Áo chạy bộ {key.title()}', 'status': 'ACTIVE',
              'category': 'Áo chạy bộ', 'productType': 'APPAREL', 'sportCodes': ['RUNNING'],
              'variants': [{'id': key+'-m', 'status': 'ACTIVE', 'size': 'M', 'color': 'Đen',
                            'price': price, 'availableQuantity': 2}]}
        for key, price in prices.items()
    }
    monkeypatch.setattr(search_api_client, 'search_products', AsyncMock(return_value={
        'items': [{'productId': key} for key in docs],
    }))
    catalog = AsyncMock(side_effect=lambda ids: [docs[key] for key in ids])
    monkeypatch.setattr(catalog_api_client, 'get_index_documents', catalog)
    monkeypatch.setattr(save_result, '_db_save', AsyncMock())
    ordered = ['two', 'one', 'three', 'four']
    monkeypatch.setitem(response_generator._FALLBACK_BUILDERS, 'PRODUCT_SEARCH',
                        lambda _, parsed=None: '\n'.join(docs[key]['name'] for key in ordered))
    sid = 'synthetic-delegated-choice-visible-cards'

    async def send(message):
        response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': message})
        assert response.status_code == 200
        return next(event for line in response.text.splitlines() if line.startswith('data: ')
                    and (event := json.loads(line[6:])).get('done'))

    first = await send('Tìm áo chạy bộ')
    assert [item['slug'] for item in first['products']] == ordered
    context = await session_store.get_context('guest:'+sid)
    assert context['last_product_ids'] == ordered
    catalog.reset_mock()
    config.assert_not_awaited()
    # A clear request to choose must work even when OpenAI is unavailable.
    monkeypatch.setattr(settings, 'LLM_EXTERNAL_ENABLED', False)

    picked = await send('Bạn chọn giúp mình một mẫu')
    catalog.assert_awaited_once_with(ordered)
    config.assert_not_awaited()
    assert 'Mình chọn Áo chạy bộ Four' in picked['reply']
    assert [(product['slug'], product['price']) for product in picked['products']] == [('four', 200000)]
    await save_result.drain_pending_saves()


@pytest.mark.parametrize(('message', 'use_synthesis'), [
    ('Gợi ý mẫu tương tự', True),
    ('Gợi ý mẫu tương tự mẫu này size M dưới 550k', False),
])
async def test_related_recommendation_uses_current_product_without_model_result(http_client, config, compared_shirts, monkeypatch, message, use_synthesis):
    from app.graph.nodes import save_result
    from app.services import llm_client, recommendation_service

    sid = 'synthetic-related-current-product'
    initial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert initial.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'
    recommendation_api = AsyncMock(return_value=None)
    monkeypatch.setattr(recommendation_service, 'get_product_recommendations', recommendation_api)
    detail = AsyncMock(return_value={'relatedProducts': [{'id': 'uni'}]})
    monkeypatch.setattr(recommendation_service, 'get_public_detail', detail)
    monkeypatch.setattr(settings, 'LLM_SHOPPING_SYNTHESIS_ENABLED', use_synthesis)
    synthesis_calls = []

    async def timed_out_stream(messages, *, tier):
        synthesis_calls.append(tier)
        yield ''
        raise TimeoutError

    monkeypatch.setattr(llm_client, 'stream_once', timed_out_stream)
    compared_shirts.reset_mock()

    response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': message})
    assert response.status_code == 200
    result = next(event for line in response.text.splitlines() if line.startswith('data: ')
                  and (event := json.loads(line[6:])).get('done'))
    assert result['sessionState']['intent'] == 'RECOMMEND_PRODUCTS'
    assert [(item['slug'], item['price']) for item in result['products']] == [('uni', 499000)]
    recommendation_api.assert_awaited_once_with('aero', 4)
    detail.assert_awaited_once_with('aero')
    compared_shirts.assert_not_awaited()
    config.assert_not_awaited()
    assert synthesis_calls == (['fast'] if use_synthesis else [])
    await save_result.drain_pending_saves()


async def test_price_followup_can_retry_while_preserving_shortlist(http_client, config, compared_shirts):
    from app.clients import catalog_api_client
    from app.graph.nodes import save_result

    sid = 'synthetic-price-retry'
    initial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert initial.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'

    catalog = catalog_api_client.get_index_documents
    fetch = catalog.side_effect
    catalog.side_effect = TimeoutError
    failed = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Giá'})
    assert 'chưa lấy được dữ liệu sản phẩm' in failed.json()['reply']

    catalog.side_effect = fetch
    retried = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Giá'})
    assert 'Áo chạy bộ Aero Navy có giá khởi điểm thấp nhất' in retried.json()['reply']
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize(('focus', 'question', 'expected'), [
    ('price', 'Giá', 'Áo chạy bộ Aero Navy có giá khởi điểm thấp nhất.'),
    ('style', 'Mình ưu tiên kiểu dáng', 'màu đang còn Xanh navy'),
    ('feature', 'Tính năng', 'Áo chạy bộ dài tay Uni Cloud — dài tay'),
])
async def test_short_criterion_answers_about_same_products(http_client, config, compared_shirts, monkeypatch, focus, question, expected):
    from app.graph.nodes import save_result

    monkeypatch.setattr(settings, 'LLM_SHOPPING_SYNTHESIS_ENABLED', True)
    sid = 'synthetic-focus-' + focus
    async def send(message):
        response = await http_client.post('/chat', json={'sessionId': sid, 'message': message})
        assert response.status_code == 200
        return response.json()

    assert (await send('So sánh Aero Navy với Uni Cloud'))['sessionState']['intent'] == 'PRODUCT_COMPARE'
    assert (await send('Nên chọn mẫu nào?'))['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    compared_shirts.reset_mock()
    result = await send(question)
    assert result['sessionState']['intent'] == 'PRODUCT_COMPARE'
    assert expected in result['reply']
    assert 'So sánh theo dữ liệu sản phẩm hiện tại' not in result['reply']
    compared_shirts.assert_not_awaited()
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


async def test_price_followup_uses_fresh_prices_for_matching_variants(http_client, config, compared_shirts):
    from app.clients import catalog_api_client
    from app.graph.nodes import save_result
    from app.memory import session_store

    sid = 'synthetic-price-for-matching-size'
    initial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'So sánh Aero Navy với Uni Cloud'})
    assert initial.json()['sessionState']['intent'] == 'PRODUCT_COMPARE'
    docs = await catalog_api_client.get_index_documents(['aero', 'uni'])
    docs[0]['variants'][0]['price'] = 580000
    docs[0]['variants'].append({**docs[0]['variants'][0], 'id': 'aero-l', 'size': 'L', 'price': 200000})
    await session_store.update_context('guest:'+sid, shopping_request={
        'product_ids': ['aero', 'uni'], 'parsed': asdict(parse_query('Tìm áo chạy bộ size M dưới 600k')),
    })
    stream = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': 'Mẫu nào rẻ nhất?'})
    assert stream.status_code == 200
    result = next(event for line in stream.text.splitlines() if line.startswith('data: ')
                  and (event := json.loads(line[6:])).get('done'))
    assert 'Áo chạy bộ dài tay Uni Cloud có giá khởi điểm thấp nhất' in result['reply']
    assert '580,000đ' in result['reply'] and '200,000đ' not in result['reply']
    assert [(product['slug'], product['price']) for product in result['products']] == [('aero', 580000), ('uni', 499000)]

    docs[1]['variants'][0]['price'] = 580000
    tie = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Giá'})
    assert 'Các mẫu có cùng mức giá thấp nhất' in tie.json()['reply']
    docs[1]['variants'][0]['availableQuantity'] = 0
    partial = await http_client.post('/chat', json={'sessionId': sid, 'message': 'Giá'})
    assert 'chưa xác nhận đủ' in partial.json()['reply']
    assert 'thấp nhất' not in partial.json()['reply']
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('model_responds', [False, True])
async def test_price_request_without_product_context_calls_openai_before_search(http_client, config, compared_shirts, stream, model_responds):
    from app.graph.nodes import save_result

    config.return_value = Completion(text=json.dumps(decision(
        intent='PRODUCT_SEARCH', scope='new', keyword='mẫu rẻ nhất',
    ))) if model_responds else None
    response = await http_client.post('/chat/stream' if stream else '/chat', json={
        'sessionId': f'synthetic-price-without-context-{stream}-{model_responds}', 'message': 'tìm mẫu rẻ nhất',
    })
    assert response.status_code == 200
    result = response.json() if not stream else next(
        event for line in response.text.splitlines() if line.startswith('data: ')
        and (event := json.loads(line[6:])).get('done')
    )
    assert result['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    assert 'áo, quần hay giày' in result['reply']
    assert 'chưa tìm được mẫu' not in result['reply']
    compared_shirts.assert_not_awaited()
    config.assert_awaited_once()
    await save_result.drain_pending_saves()


async def test_cheapest_request_uses_all_previously_presented_products(http_client, config, compared_shirts):
    from app.graph.nodes import save_result
    from app.memory import session_store

    sid = 'synthetic-price-from-search-list'
    await session_store.save_context('guest:' + sid, {
        'last_intent': 'PRODUCT_SEARCH', 'product_list_presented': True,
        'last_product_ids': ['uni', 'aero'],
        'last_products_summary': [{'id': 'uni', 'name': 'Áo Uni Cloud'}, {'id': 'aero', 'name': 'Áo Aero Navy'}],
    })
    response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': 'tìm mẫu rẻ nhất'})
    result = next(event for line in response.text.splitlines() if line.startswith('data: ')
                  and (event := json.loads(line[6:])).get('done'))
    assert response.status_code == 200
    assert result['products'][0]['slug'] == 'aero'
    assert 'giá khởi điểm thấp nhất' in result['reply']
    compared_shirts.assert_not_awaited()
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


async def test_empty_single_keyword_search_attempts_openai_recovery(config, monkeypatch):
    from app.schemas.product import AppliedFilters, ProductSearchResult
    from app.tools import search_products_tool

    search = AsyncMock(return_value=ProductSearchResult(items=[], total=0, appliedFilters=AppliedFilters()))
    monkeypatch.setattr(search_products_tool.product_search_service, 'search', search)
    config.return_value = Completion(text=json.dumps(decision(intent='SHOPPING_CLARIFY', scope='new')))

    result = await search_products_tool.run({'query': 'Mẫu'})

    config.assert_awaited_once()
    assert json.loads(config.await_args.args[1][-1]['content'])['task'] == 'extract_search_identity_after_no_match'
    assert 'Bạn muốn tìm loại sản phẩm nào' in result['clarification']
    search.assert_awaited_once()


@pytest.mark.parametrize('message', ['Tìm size M', 'Tìm dưới 500k', 'Tư vấn giúp mình với'])
async def test_missing_product_identity_uses_openai_despite_keyword_match(config, message):
    config.return_value = Completion(text=json.dumps(decision(intent='SHOPPING_CLARIFY', scope='new')))
    result = await intent_router_node({'message': message, 'session_id': 'synthetic-no-identity', 'session_context': {}})

    config.assert_awaited_once()
    assert result['intent'] == 'SHOPPING_CLARIFY'
    assert result['shopping_understanding_status'] == 'accepted'


async def test_generic_model_keyword_cannot_trigger_an_empty_product_search(config):
    config.return_value = Completion(text=json.dumps(decision(intent='PRODUCT_SEARCH', scope='new', keyword='Tìm')))
    result = await intent_router_node({'message': 'Tìm size M', 'session_id': 'synthetic-generic-keyword', 'session_context': {}})

    config.assert_awaited_once()
    assert result['shopping_understanding_status'] == 'clarify'


@pytest.mark.parametrize('stream', [False, True])
async def test_cheapest_category_search_uses_effective_prices_and_available_variants(http_client, config, monkeypatch, stream):
    from app.clients import catalog_api_client, search_api_client
    from app.graph.nodes import save_result

    def detail(product_id, name, variants):
        return {'id': product_id, 'name': name, 'slug': product_id, 'status': 'ACTIVE',
                'category': {'name': 'Giày thể thao'}, 'brand': {'name': 'Test'},
                'variants': [{'id': f'{product_id}-{size}', 'size': size, 'price': price,
                              'availableQuantity': stock, 'color': 'Đen', 'status': 'ACTIVE'}
                             for size, price, stock in variants], 'images': []}

    details = {
        'a': detail('a', 'Giày A', [('42', 100000, 0), ('42', 300000, 4)]),
        'b': detail('b', 'Giày B', [('42', 150000, 5)]),
    }
    listing = AsyncMock(side_effect=[
        {'data': [{'id': 'a', 'minPrice': 100000, 'availableQuantity': 4}], 'meta': {'totalPages': 2}},
        {'data': [{'id': 'b', 'minPrice': 150000, 'availableQuantity': 5}], 'meta': {'totalPages': 2}},
    ])
    monkeypatch.setattr(catalog_api_client, 'get_products_by_price', listing)
    monkeypatch.setattr(catalog_api_client, 'get_public_detail', AsyncMock(side_effect=lambda pid: details[pid]))
    ordinary_search = AsyncMock(side_effect=AssertionError('Price ranking must use Catalog'))
    monkeypatch.setattr(search_api_client, 'search_products', ordinary_search)
    monkeypatch.setattr(save_result, '_db_save', AsyncMock())

    response = await http_client.post('/chat/stream' if stream else '/chat', json={
        'sessionId': f'synthetic-ranked-shoe-{stream}', 'message': 'tìm đôi giày size 42 rẻ nhất',
    })
    assert response.status_code == 200
    result = response.json() if not stream else next(
        event for line in response.text.splitlines() if line.startswith('data: ')
        and (event := json.loads(line[6:])).get('done')
    )
    assert 'Giày B' in result['reply'] and '150,000đ' in result['reply']
    assert 'giá thấp nhất' in result['reply'] and '100,000đ' not in result['reply']
    assert listing.await_args_list[0].args == ('giay-the-thao', 1)
    assert listing.await_args_list[1].args == ('giay-the-thao', 2)
    assert all(call.kwargs == {'order': 'asc'} for call in listing.await_args_list)
    ordinary_search.assert_not_awaited()
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


@pytest.mark.parametrize('stream', [False, True])
async def test_price_ranking_followup_keeps_category_changes_direction_and_accepts_typo(http_client, config, monkeypatch, stream):
    from app.clients import catalog_api_client, search_api_client
    from app.graph.nodes import save_result
    from app.memory import session_store

    def product(pid, variants):
        return {'id': pid, 'name': f'Giày {pid}', 'slug': f'giay-{pid}', 'status': 'ACTIVE',
                'category': {'name': 'Giày thể thao'}, 'brand': {'name': 'Test'}, 'images': [],
                'variants': [{'id': f'{pid}-{i}', 'size': '42', 'price': price, 'color': 'Đen',
                              'availableQuantity': stock, 'status': 'ACTIVE'}
                             for i, (price, stock) in enumerate(variants)]}

    details = {'a': product('a', [(100000, 5)]), 'b': product('b', [(200000, 5)]),
               'c': product('c', [(90000, 0), (350000, 5)])}
    cards = [{'id': 'a', 'minPrice': 100000, 'maxPrice': 100000, 'availableQuantity': 5},
             {'id': 'b', 'minPrice': 200000, 'maxPrice': 200000, 'availableQuantity': 5},
             {'id': 'c', 'minPrice': 90000, 'maxPrice': 350000, 'availableQuantity': 5}]

    async def list_by_price(category, page, *, order):
        assert category == 'giay-the-thao'
        ordered = sorted(cards, key=lambda row: row['minPrice'], reverse=order == 'desc')
        return {'data': [ordered[page-1]], 'meta': {'totalPages': len(ordered)}}

    listing = AsyncMock(side_effect=list_by_price)
    monkeypatch.setattr(catalog_api_client, 'get_products_by_price', listing)
    monkeypatch.setattr(catalog_api_client, 'get_public_detail', AsyncMock(side_effect=lambda pid: details[pid]))
    ordinary_search = AsyncMock(side_effect=AssertionError('Price ranking must use Catalog'))
    monkeypatch.setattr(search_api_client, 'search_products', ordinary_search)
    monkeypatch.setattr(save_result, '_db_save', AsyncMock())

    sid = f'synthetic-ranked-shoe-followup-{stream}'
    async def ask(message):
        response = await http_client.post('/chat/stream' if stream else '/chat', json={'sessionId': sid, 'message': message})
        assert response.status_code == 200
        return response.json() if not stream else next(
            event for line in response.text.splitlines() if line.startswith('data: ')
            and (event := json.loads(line[6:])).get('done')
        )

    first = await ask('tìm đôi giày size 42 rẻ nhất')
    assert 'Giày a' in first['reply'] and '100,000đ' in first['reply']
    listing.reset_mock()
    second = await ask('đôi đắt nhất')
    assert 'Giày c' in second['reply'] and '350,000đ' in second['reply'] and 'cao nhất' in second['reply']
    assert all(call.kwargs == {'order': 'desc'} for call in listing.await_args_list)
    context = await session_store.get_context('guest:' + sid)
    assert context['shopping_request']['parsed']['size'] == '42'
    assert context['last_products_summary'][0]['slug'] == 'giay-c'
    third = await ask('tìm đôi giày đắt nhắt')
    assert 'Giày c' in third['reply'] and '350,000đ' in third['reply']
    if stream:
        assert third['products'][0]['slug'] == 'giay-c'
    fourth = await ask('rẻ nhất')
    assert 'Giày a' in fourth['reply'] and '100,000đ' in fourth['reply']
    ordinary_search.assert_not_awaited()
    config.assert_not_awaited()
    await save_result.drain_pending_saves()


async def test_price_followup_with_one_product_and_missing_scope_asks_category(http_client, config, compared_shirts):
    from app.graph.nodes import save_result
    from app.memory import session_store

    sid = 'synthetic-single-product-price-scope'
    await session_store.save_context('guest:' + sid, {
        'last_intent': 'PRODUCT_SEARCH', 'product_list_presented': True,
        'last_product_ids': ['aero'], 'last_products_summary': [{'id': 'aero', 'name': 'Áo Aero Navy'}],
    })
    config.return_value = Completion(text=json.dumps(decision(intent='PRODUCT_SHORTLIST_PICK')))
    response = await http_client.post('/chat/stream', json={'sessionId': sid, 'message': 'đôi đắt nhất'})
    result = next(event for line in response.text.splitlines() if line.startswith('data: ')
                  and (event := json.loads(line[6:])).get('done'))
    assert result['sessionState']['intent'] == 'SHOPPING_CLARIFY'
    assert 'giá cao nhất trong loại sản phẩm nào' in result['reply']
    assert not result['products']
    config.assert_awaited_once()
    compared_shirts.assert_not_awaited()
    await save_result.drain_pending_saves()
