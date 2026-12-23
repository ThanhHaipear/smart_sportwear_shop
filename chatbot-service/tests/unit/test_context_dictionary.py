import copy,json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.services import context_dictionary as d
from app.services.shopping_understanding import Interpretation,Changes
from app.graph.nodes.intent_router import intent_router_node
from app.providers.base_provider import Completion
from app.retrieval.product.parser.query_parser import parse_query


@pytest.fixture
def setup(monkeypatch,tmp_path):
    dictionary=tmp_path/'approved.json';dictionary.write_bytes(d.DEFAULT.read_bytes())
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_DICTIONARY_ENABLED',True)
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_DICTIONARY_PATH',str(dictionary))
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_LEARNING_ENABLED',True)
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_CANDIDATE_DIR',str(tmp_path/'candidates'))
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'MODEL_PROVIDER','openai')
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-model-key')
    monkeypatch.setattr(settings,'LLM_ALLOWED_PROVIDERS',['openai'])
    monkeypatch.setattr(settings,'LLM_FAST_PROVIDER','')
    monkeypatch.setattr(settings,'CHATBOT_ENV','test')
    from app.routing import fallback_router
    model=AsyncMock(return_value=Completion(text=decision().model_dump_json()))
    monkeypatch.setattr(fallback_router,'complete',model)
    return dictionary,tmp_path/'candidates',model


def context():
    return {'last_intent':'SHOPPING_CLARIFY','last_products_summary':[{'id':'private-a','name':'Áo Aero Navy'},{'id':'private-b','name':'Áo Uni Cloud'}]}


def decision():
    return Interpretation(intent='PRODUCT_COMPARE',confidence=.96,scope='current',product_index=None,keyword=None,
        changes=Changes(**{k:None for k in Changes.model_fields}),clear_fields=[],preferences=['breathable'])


def state(message='Mặc mát dễ chịu hơn nhé'):
    return {'session_id':'synthetic-learn','message':message,'session_context':context()}


async def test_reviewed_phrase_works_without_external_api(setup,monkeypatch):
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)
    result=await intent_router_node(state('Đỡ bí'))
    assert result['intent']=='PRODUCT_COMPARE' and result['context_dictionary_match']=='prefer_breathable'
    assert result['shopping_understanding']['preferences']==['breathable']
    setup[2].assert_not_called()


async def test_unknown_meaning_is_proposed_but_not_active_until_operator_review(setup):
    dictionary,candidates,model=setup
    original=dictionary.read_bytes()
    result=await intent_router_node(state())
    assert result['intent']=='PRODUCT_COMPARE';model.assert_awaited_once()
    files=list(candidates.glob('*.json'));assert len(files)==1
    data=json.loads(files[0].read_text(encoding='utf-8'))
    assert data['phrase']=='mặc mát dễ chịu hơn nhé' and data['status']=='proposed_not_active'
    assert 'private-a' not in files[0].read_text() and 'message' not in data
    assert dictionary.read_bytes()==original and d.lookup(state()['message'],context()) is None
    d.promote(files[0],dictionary,'Reviewed positive phrase and negated/context-free negative regressions')
    assert dictionary.with_suffix('.v'+str(json.loads(original)['version'])+'.backup.json').read_bytes()==original
    model.reset_mock()
    after=await intent_router_node(state())
    assert after['context_dictionary_match'].startswith('learned_');model.assert_not_called()
    assert d.lookup('Không '+state()['message'],context()) is None
    assert d.lookup(state()['message'],{}) is None


@pytest.mark.parametrize('message',['Không ưu tiên thoáng khí','Ưu tiên thoáng khí nhưng dài tay','Đỡ bí và thêm vào giỏ'])
def test_not_substring_matching(setup,message):
    assert d.lookup(message,context()) is None


def test_budget_and_size_meanings_preserve_other_filters(setup):
    from app.services.shopping_understanding import apply
    ctx={'shopping_request':{'parsed':asdict(parse_query('Áo chạy bộ nam size M màu navy dưới 600k'))}}
    s={'message':'Tăng lên một cỡ','session_context':ctx}
    e=d.lookup(s['message'],ctx);result=apply(s,d.interpretation(e,ctx))
    assert result['parsed_query']['size']=='L' and result['parsed_query']['price_max']==600000
    s['message']='Bỏ giới hạn giá';e=d.lookup(s['message'],ctx);result=apply(s,d.interpretation(e,ctx))
    assert result['parsed_query']['price_max'] is None and result['parsed_query']['size']=='M'
    ctx['shopping_request']['parsed']['size']='XXL';assert d.lookup('Tăng lên một cỡ',ctx) is None


@pytest.mark.parametrize('phrase',['Tôi tên Nguyễn An muốn mặc mát','Email an@example.com muốn mát','Mát cho số 123456','api_key=sk-secret-value-for-test','Mình muốn xem Aero Navy mát hơn'])
def test_sensitive_or_product_specific_phrases_not_collected(setup,phrase):
    d.propose(phrase,decision(),state(phrase))
    assert not list(setup[1].glob('*.json'))


def test_concurrent_dedup_publishes_one_complete_record(setup):
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda _:d.propose(state()['message'],decision(),state()),range(24)))
    files=list(setup[1].glob('*.json'));assert len(files)==1
    assert json.loads(files[0].read_text(encoding='utf-8'))['status']=='proposed_not_active'
    assert not list(setup[1].glob('*.pending'))


def test_invalid_dictionary_fails_closed_and_collision_does_not_overwrite(setup):
    path,_,_=setup;doc=json.loads(path.read_text(encoding='utf-8'))
    doc['entries'].append({**doc['entries'][0],'id':'collision'})
    path.write_text(json.dumps(doc),encoding='utf-8')
    assert d.entries()==[]


def test_promotion_conflict_preserves_original_and_releases_owned_lock(setup):
    path,_,_=setup;original=path.read_bytes()
    candidate=path.parent/'proposal.json'
    candidate.write_text(json.dumps({'kind':'shortlist_preference','features':['breathable'],'phrase':'Đỡ bí','status':'proposed_not_active'}),encoding='utf-8')
    with pytest.raises(ValueError):d.promote(candidate,path,'collision test')
    assert path.read_bytes()==original and not path.with_suffix('.lock').exists()


def test_storage_outage_and_production_do_not_break_reply(setup,monkeypatch):
    blocked=setup[0].parent/'file-not-directory';blocked.write_text('not a directory')
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_CANDIDATE_DIR',str(blocked))
    d.propose(state()['message'],decision(),state())
    monkeypatch.setattr(settings,'SHOPPING_CONTEXT_CANDIDATE_DIR',str(setup[1]))
    monkeypatch.setattr(settings,'CHATBOT_ENV','production')
    d.propose(state()['message'],decision(),state());assert not setup[1].exists()


async def test_pending_and_private_actions_cannot_use_dictionary(setup):
    s=state('Đỡ bí');s['session_context']['pending_action']='cancel_order'
    result=await intent_router_node(s)
    assert 'context_dictionary_match' not in result


@pytest.mark.parametrize('stream',[False,True])
async def test_reviewed_dictionary_in_actual_graph_and_sse(http_client,monkeypatch,setup,stream):
    from app.memory import session_store
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    async def compare(args):
        return {'comparisonStatus':'complete','items':[
          {'productId':'private-a','slug':'a','name':'Áo Aero Navy','description':'Thoáng khí.','verifiedFeatures':['breathable'],'priceMin':429000,'priceMax':429000,'totalAvailable':1,'matchingVariants':[{'size':'M','color':'Xanh navy','price':429000,'available':1}]},
          {'productId':'private-b','slug':'b','name':'Áo Uni Cloud','description':'Dài tay.','verifiedFeatures':['long_sleeve'],'priceMin':499000,'priceMax':499000,'totalAvailable':1,'matchingVariants':[{'size':'M','color':'Trắng','price':499000,'available':1}]}]}
    definition,_=registry.get('compare_products');monkeypatch.setitem(registry._tools,'compare_products',(definition,compare))
    sid='synthetic-dictionary-http-'+str(stream)
    await session_store.save_context('guest:'+sid,context())
    response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':'Đỡ bí'})
    assert response.status_code==200
    value=response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    assert value['sessionState']['intent']=='PRODUCT_COMPARE'
    assert 'nghiêng về Áo Aero Navy' in value['reply']
    setup[2].assert_not_called()
    await save_result.drain_pending_saves()


async def test_generic_shopping_keyword_does_not_hide_unresolved_preference(setup):
    result=await intent_router_node(state('Cần mặc mát dễ chịu hơn'))
    assert result['intent']=='PRODUCT_COMPARE'
    setup[2].assert_awaited_once()


@pytest.mark.parametrize('phrase,minimum,maximum',[
    ('Bỏ trần ngân sách giúp mình',300000,None),('Bỏ giá sàn',None,600000),('Bỏ giới hạn giá',None,None)])
def test_price_bound_effects_are_independent(setup,phrase,minimum,maximum):
    from app.services.shopping_understanding import apply
    ctx={'shopping_request':{'parsed':asdict(parse_query('Áo size M từ 300k đến 600k'))}}
    entry=d.lookup(phrase,ctx)
    result=apply({'message':phrase,'session_context':ctx},d.interpretation(entry,ctx))['parsed_query']
    assert (result['price_min'],result['price_max'],result['size'])==(minimum,maximum,'M')


@pytest.mark.parametrize('clear,kind',[(['price_max'],'clear_price_max'),(['price_min'],'clear_price_min'),(['price_min','price_max'],'clear_budget')])
def test_partial_price_proposal_can_be_reviewed_and_reused(setup,clear,kind):
    dictionary,directory,model=setup
    value=decision().model_copy(update={'intent':'PRODUCT_SEARCH','preferences':[],'clear_fields':clear})
    s=state('Giá tùy ý hơn nhé');s['session_context']['shopping_request']={'parsed':asdict(parse_query('Áo size M từ 300k đến 600k'))}
    d.propose(s['message'],value,s)
    records=list(directory.glob('*.json'));assert len(records)==1
    assert json.loads(records[0].read_text(encoding='utf-8'))['kind']==kind
    d.promote(records[0],dictionary,'Verified partial-bound clearing regression')
    entry=d.lookup(s['message'],s['session_context'])
    assert set(d.interpretation(entry,s['session_context']).clear_fields)==set(clear)


async def test_stale_apparel_size_is_not_used_for_new_shoe(setup):
    ctx={'last_intent':'PRODUCT_DETAIL','selected_product_id':'shoe','selected_product_name':'Giày Cobalt Ride','selected_variant_hints':{'size':'42'},'last_product_ids':['shirt'],'last_products_summary':[{'id':'shoe','name':'Giày Cobalt Ride'}],'shopping_request':{'parsed':asdict(parse_query('Áo size M dưới 600k')),'product_ids':['shirt']}}
    assert d.lookup('Tăng lên một cỡ',ctx) is None
    result=await intent_router_node({'session_id':'s','message':'Tăng lên một cỡ','session_context':ctx})
    assert result['shopping_understanding_status']=='clarify'
    setup[2].assert_not_called()


def test_relative_size_uses_latest_hint_of_same_owned_product(setup):
    ctx={'last_intent':'PRODUCT_DETAIL','selected_product_id':'shirt','selected_variant_hints':{'size':'L'},'shopping_request':{'parsed':asdict(parse_query('Áo size M dưới 600k')),'product_ids':['shirt']}}
    e=d.lookup('Tăng lên một cỡ',ctx)
    assert d.interpretation(e,ctx).changes.size=='XL'


@pytest.mark.parametrize('stream',[False,True])
async def test_subject_switch_invalidates_old_request_via_graph(http_client,monkeypatch,setup,stream):
    from app.memory import session_store
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    initial={'last_intent':'RECOMMEND_PRODUCTS','last_product_ids':['shirt'],'selected_product_id':'shirt','last_products_summary':[{'id':'shirt','name':'Áo Aero Navy'}],
      'shopping_request':{'parsed':asdict(parse_query('Áo chạy bộ size M dưới 600k')),'product_ids':['shirt']}}
    detail=AsyncMock(return_value={'found':True,'productId':'shoe','slug':'shoe','name':'Giày Cobalt Ride','variants':[],'verifiedFeatures':[]})
    definition,_=registry.get('get_product_detail');monkeypatch.setitem(registry._tools,'get_product_detail',(definition,detail))
    sid='synthetic-lineage-'+str(stream);await session_store.save_context('guest:'+sid,initial)
    async def ask(message):
        r=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':message});assert r.status_code==200
        return r.json() if not stream else next(json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    await ask('Giày Cobalt Ride có chống nước không?')
    stored=await session_store.get_context('guest:'+sid)
    assert stored['shopping_request']=={} and stored['selected_product_id']=='shoe'
    result=await ask('Tăng lên một cỡ')
    assert 'Giày Cobalt Ride' in result['reply'] and 'size nào' in result['reply']
    assert 'Áo Aero' not in result['reply']
    setup[2].assert_not_called();await save_result.drain_pending_saves()


@pytest.mark.parametrize('same_products',[False,True])
async def test_comparison_updates_shopping_request_ownership(setup,same_products):
    from app.api.chat import _update_normal_session
    from app.memory import session_store
    prior={'parsed':asdict(parse_query('Áo chạy bộ size M dưới 600k')),'product_ids':['a','b']}
    ids=['a','b'] if same_products else ['shoe-a','shoe-b']
    items=[{'productId':id,'name':id,'slug':id} for id in ids]
    sid='synthetic-compare-ownership-'+str(same_products)
    current={'shopping_request':prior,'last_product_ids':['a','b']}
    await session_store.save_context(sid,current)
    await _update_normal_session(sid,'PRODUCT_COMPARE',{'items':items},previous_context=current)
    stored=await session_store.get_context(sid)
    assert stored['last_product_ids']==ids
    assert stored['shopping_request']==(prior if same_products else {})
    # Verify old sessions created before the ownership fix are protected as well.
    if not same_products:stored['shopping_request']=prior
    route=await intent_router_node({'session_id':sid,'message':'Nới lên một cỡ giúp mình','session_context':stored})
    if same_products:
        assert route['parsed_query']['size']=='L'
    else:
        assert route['context_dictionary_clarification'] is True
    setup[2].assert_not_called()


@pytest.mark.parametrize('stream',[False,True])
async def test_preference_withdrawal_keeps_shortlist_and_saved_filters(http_client,monkeypatch,setup,stream):
    from app.memory import session_store
    from app.graph.nodes import save_result
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    sid='synthetic-withdraw-preference-'+str(stream)
    prior={'parsed':asdict(parse_query('Áo chạy bộ size M dưới 600k')),'product_ids':['private-a','private-b']}
    await session_store.save_context('guest:'+sid,{**context(),'shopping_request':prior,'selected_product_id':'private-a'})
    response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':'Không ưu tiên thoáng khí'})
    assert response.status_code==200
    result=response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    assert 'không còn là ưu tiên' in result['reply'] and 'thay thế' in result['reply']
    assert 'Thông tin sản phẩm xác nhận' not in result['reply']
    stored=await session_store.get_context('guest:'+sid)
    assert stored['shopping_request']==prior and stored['last_products_summary']==context()['last_products_summary']
    setup[2].assert_not_called()
    await save_result.drain_pending_saves()
