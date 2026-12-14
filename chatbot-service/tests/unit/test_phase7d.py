import copy
import json
from unittest.mock import AsyncMock
import pytest
from app.evaluation.phase7d import adjudicate
from app.memory.context_resolver import resolve_product_reference
from app.config.settings import settings


@pytest.mark.parametrize('answer,expected',[
    ('Không tìm thấy sản phẩm phù hợp với yêu cầu giày size 99 dưới 100000 đồng trong dữ liệu được cung cấp.',True),
    ('Không tìm thấy sản phẩm phù hợp. Áo Rocket giá 100000 đồng.',False),
    ('Không tìm thấy sản phẩm phù hợp với yêu cầu áo có giá dưới 100000 đồng trong dữ liệu được cung cấp.',False),
    ('Không tìm thấy sản phẩm phù hợp với yêu cầu giày dưới 200000 đồng trong dữ liệu được cung cấp.',False),
])
def test_budget_adjudication_does_not_hide_invented_prices(answer,expected):
    case={'question':'Giày size 99 dưới 100000 đồng.','products':[],'expected':{'no_results':True}}
    text=json.dumps(dict(answer=answer,products=[],no_results=True,needs_size_chart=False),ensure_ascii=False)
    result=adjudicate(case,text)
    assert not result['original']['machine_checks_passed']
    assert result['adjudicated']['machine_checks_passed'] is expected


async def test_ambiguous_reference_uses_actual_graph_clarification_without_tool_or_model(monkeypatch):
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_SHOPPING_SYNTHESIS_ENABLED',True)
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    provider=AsyncMock(side_effect=AssertionError('No model for unresolved reference'))
    monkeypatch.setattr(fallback_router,'build_provider',provider)
    ctx={'last_product_ids':['one','two'],'selected_product_id':None}
    assert resolve_product_reference('cái đó',ctx) is None
    assert resolve_product_reference('mẫu thứ 2',ctx)=='two'
    result=await run_chat_graph('synthetic-7d-ambiguity',None,'test','Cái đó là mẫu nào, tôi nên chọn cái nào?',session_context=ctx,is_new_session=True)
    await save_result.drain_pending_saves()
    provider.assert_not_called()
    assert result['execution_mode']=='clarify' and result['llm_attempts']==0
    assert 'mẫu' in result['reply'].lower() or 'sản phẩm' in result['reply'].lower()


async def test_application_harness_runs_real_graph_sse_with_only_mocked_provider(tmp_path,monkeypatch):
    import importlib.util
    from pathlib import Path
    import httpx
    path=Path(__file__).resolve().parents[3]/'scripts/qa/execute-openai-phase7d.py'
    spec=importlib.util.spec_from_file_location('phase7d_harness_test',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.OUT=tmp_path;module.old.OUT=tmp_path
    cfg=settings.model_copy(update={'OPENAI_API_KEY':'synthetic-openai-key'})
    cases,secrets,_,_=module.old.existing.prepare(cfg)
    ledger=module.old.base.Ledger(tmp_path/'ledger.json')
    async def handler(request):
        if request.url.path.endswith('input_tokens'):return httpx.Response(200,json={'input_tokens':500})
        body=json.loads(request.content)
        content=body['messages'][-1]['content']
        block=content.split('\n',2)[2].split('\n\n[CÂU HỎI]')[0]
        products=json.loads(block)
        answer={'products':[{**{k:p['variants'][0][k] for k in ('size','color','price','available')},
            'name':p['name'],'features':p['verifiedFeatures']} for p in products]}
        events=[{'choices':[{'delta':{'content':json.dumps(answer,ensure_ascii=False)}}]},
            {'choices':[{'delta':{},'finish_reason':'stop'}]},
            {'choices':[],'usage':{'prompt_tokens':500,'completion_tokens':60}}]
        return httpx.Response(200,text=''.join('data: '+json.dumps(e)+'\n\n' for e in events)+'data: [DONE]\n\n')
    audit=module.old.Audit(httpx.MockTransport(handler),ledger,())
    async with httpx.AsyncClient(transport=audit) as client:
        evaluation=module.old.Evaluation(cfg,ledger,(),client,audit)
        results=await module.application(evaluation,cases)
    assert len(results)==16 and all(r['sse_complete'] for r in results)
    assert not any(r['unvalidated_json_exposed'] for r in results)
    assert all(r['llm_calls']<=1 for r in results)
    assert all(r['llm_calls']==0 for r in results if not r['assisted'] or r['case_id'] in {'ambiguous_reference','no_result','multi_turn'})
    assert any(r['accepted_synthesis'] for r in results if r['assisted'])
