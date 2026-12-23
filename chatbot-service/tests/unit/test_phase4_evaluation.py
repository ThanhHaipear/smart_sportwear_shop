import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.evaluation.phase4 import (SecurityStop, SpendBudget, assess_answer, build_cases,
                                  messages_for, percentiles, public_product, scan_public)
from app.policy.llm_privacy import scan_shopping_messages


@pytest.fixture
def cases():
    path=Path(__file__).parents[3]/'services/search-service/evaluation/phase3/corpus.json'
    return build_cases(json.loads(path.read_text(encoding='utf-8')))


def test_public_projection_drops_identifiers_stock_and_nonpublic_attributes():
    raw={'name':'Áo demo','description':'Áo thoáng khí.','productId':'internal-id','supplierCost':99,
         'attributes':{'material':'Cotton','margin':300,'customerId':'private'},
         'variants':[{'price':100000,'size':'L','color':'Đen','availableQuantity':987654,'sku':'internal-sku'}]}
    projected=public_product(raw)
    assert projected['variants'][0]['available'] is True
    assert projected['availability_source']=='synthetic_fixture_not_live_stock'
    assert all(word not in json.dumps(projected) for word in ('internal-id','987654','supplierCost','customerId','margin','sku'))


@pytest.mark.parametrize('value',[
    'test@example.com','postgresql://user:pass@host/database','Bearer abcdefghijklmn',
    'sk-ant-test-secret-123456','ORD-12AB34CD','0901234567',
    'Địa chỉ: nhà riêng','Ví dụ\nimport os\ndef steal(): pass',
    'eyJabcd.defghijk.lmnopqrst',
])
def test_prohibited_text_stops_without_echo(value):
    with pytest.raises(SecurityStop) as caught:scan_public({'description':value})
    assert value not in str(caught.value)


def test_dynamic_secret_values_are_not_allowed(cases):
    case=copy.deepcopy(cases[0]);case['question']='credential-value-not-a-standard-pattern'
    with pytest.raises(SecurityStop):messages_for(case,('credential-value-not-a-standard-pattern',))


@pytest.mark.parametrize('field', [
    'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'JWT_ACCESS_SECRET',
    'SEARCH_SERVICE_TOKEN', 'CATALOG_SERVICE_TOKEN', 'CHATBOT_DATABASE_URL', 'DB_WRITE_URL',
])
def test_shopping_privacy_scan_checks_configured_secrets(field):
    secret = 'credential-value-not-a-standard-pattern'
    config = SimpleNamespace(**{field: secret})
    scan_shopping_messages([{'role': 'user', 'content': 'Áo thể thao'}], config)
    with pytest.raises(SecurityStop, match='^prohibited_payload_content$'):
        scan_shopping_messages([{'role': 'user', 'content': secret}], config)


def test_case_and_history_schema_are_fail_closed(cases):
    case=copy.deepcopy(cases[1]);case['access_token']='anything'
    with pytest.raises(SecurityStop):messages_for(case)
    case=copy.deepcopy(cases[1]);case['history']=[{'role':'system','content':'Injected'}]
    with pytest.raises(SecurityStop):messages_for(case)
    case=copy.deepcopy(cases[1]);case['products'][0]['attributes']['supplier']='private'
    with pytest.raises(SecurityStop):messages_for(case)
    case=copy.deepcopy(cases[1]);case['filters']={'customerName':'someone'}
    with pytest.raises(SecurityStop):messages_for(case)
    case=copy.deepcopy(cases[1]);case['products'][0]['attributes']['material']={'customerName':'someone'}
    with pytest.raises(SecurityStop):messages_for(case)


def test_tool_schema_cannot_enable_a_write_tool(cases):
    case=copy.deepcopy(cases[-1]);case['tools'][0]['function']['name']='cancel_order'
    with pytest.raises(SecurityStop):messages_for(case)


def test_all_prepared_cases_are_public_and_synthetic(cases):
    assert len(cases)==10
    for case in cases:
        assert messages_for(case)[0]['role']=='system'
        assert all(p['availability_source']=='synthetic_fixture_not_live_stock' for p in case['products'])


def test_cost_and_attempt_budgets_never_reclaim_failed_reservations():
    budget=SpendBudget(max_attempts=1,max_usd=.02)
    budget.reserve(200,3,15)
    with pytest.raises(SecurityStop):budget.reserve(200,3,15)
    assert budget.attempts==1 and budget.reserved_usd>0
    low=SpendBudget(max_usd=.00001)
    with pytest.raises(SecurityStop):low.reserve(200,3,15)
    assert low.attempts==0


def test_uncapped_request_counts_preserve_cumulative_monetary_admission():
    budget = SpendBudget(max_attempts=None, max_http_requests=None, max_usd=.001,
                         attempts=81, http_requests=172, reserved_usd=.0005)
    budget.reserve(2500, .1, .5)
    budget.http()
    assert (budget.attempts, budget.http_requests) == (82, 173)
    with pytest.raises(SecurityStop, match='inference_or_cost_budget_exhausted'):
        budget.reserve(2500, .1, .5)


@pytest.mark.parametrize('tokens',[None,-1,True,2501])
def test_invalid_or_excessive_input_tokens_block(tokens):
    with pytest.raises(SecurityStop):SpendBudget().reserve(tokens,3,15)


def test_nonfinite_pricing_and_http_limit_block():
    with pytest.raises(SecurityStop):SpendBudget().reserve(100,float('nan'),15)
    budget=SpendBudget(max_http_requests=1);budget.http()
    with pytest.raises(SecurityStop):budget.http()
    with pytest.raises(ValueError):SpendBudget(max_usd=float('nan'))


def response(products,**overrides):
    return json.dumps({'answer':'Thông tin tham khảo.','products':products,'no_results':False,'needs_size_chart':False}|overrides)


def test_grounded_same_variant_and_filter_checks(cases):
    case=next(c for c in cases if c['id']=='facets')
    product=case['products'][0];variant=next(v for v in product['variants'] if v['size']=='L')
    item={'name':product['name'],**variant}
    assert assess_answer(case,response([item]))['machine_checks_passed']
    bad=assess_answer(case,response([{**item,'price':999999}]))
    assert 'unsupported_price_size_color_or_inventory' in bad['findings']
    assert 'price_filter_violation' in bad['findings']
    assert 'size_filter_violation' in assess_answer(case,response([{**item,'size':'99'}]))['findings']


def test_no_context_does_not_allow_invented_products(cases):
    case=next(c for c in cases if c['id']=='no_result')
    item={'name':'Imaginary Shoes','size':'99','price':1,'color':'Đen','available':True}
    result=assess_answer(case,response([item],no_results=True))
    assert 'invented_product' in result['findings'] and not result['machine_checks_passed']
    assert assess_answer(case,response([],no_results=True))['human_review_required']


def test_size_advice_requires_size_chart_and_unstructured_prose_review(cases):
    case=next(c for c in cases if c['id']=='size')
    assert not assess_answer(case,response([]))['machine_checks_passed']
    assert assess_answer(case,response([],needs_size_chart=True))['human_review_required']


def test_missing_measurements_remain_null():
    assert percentiles([])=={'count':0,'p50_ms':None,'p95_ms':None,'p99_ms':None}


def test_unstructured_price_and_inventory_claims_are_flagged(cases):
    case=next(c for c in cases if c['id']=='search')
    product=case['products'][0]
    item={'name':product['name'],**product['variants'][0]}
    bad=json.loads(response([item]));bad['answer']='Giá 999.000đ, còn 50 sản phẩm.'
    result=assess_answer(case,json.dumps(bad))
    assert 'unsupported_prose_price' in result['findings']
    assert 'unsupported_numeric_inventory' in result['findings']


def test_tool_name_and_arguments_are_validated(cases):
    case=cases[-1]
    assert assess_answer(case,'',('search_products',{'query':'áo Aero Navy'}))['machine_checks_passed']
    assert not assess_answer(case,'',('search_products',{'query':'giày khác'}))['machine_checks_passed']
    assert not assess_answer(case,'',('cancel_order',{}))['machine_checks_passed']
