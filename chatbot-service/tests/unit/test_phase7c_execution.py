"""Exercise execution admission locally; no provider requests leave MockTransport."""
import importlib.util
import json
from pathlib import Path

import httpx
import pytest
from app.config.settings import Settings


@pytest.mark.parametrize('count,allowed',[(100,True),(2400,False)])
async def test_count_preflight_shared_ledger_and_generation_gate(tmp_path,count,allowed):
    path=Path(__file__).resolve().parents[3]/'scripts/qa/execute-openai-phase7c.py'
    spec=importlib.util.spec_from_file_location('phase7c_execution_test',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.OUT=tmp_path
    cfg=Settings(_env_file=None,OPENAI_API_KEY='synthetic-openai-key')
    ledger=module.base.Ledger(tmp_path/'ledger.json')
    dispatched=[]
    async def handler(request):
        dispatched.append(request.url.path)
        if request.url.path.endswith('input_tokens'):
            return httpx.Response(200,json={'input_tokens':count})
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'OK'}}],
            'usage':{'prompt_tokens':100,'completion_tokens':4,'completion_tokens_details':{'reasoning_tokens':0}}})
    audit=module.Audit(httpx.MockTransport(handler),ledger,())
    async with httpx.AsyncClient(transport=audit) as client:
        evaluation=module.Evaluation(cfg,ledger,(),client,audit)
        if allowed:
            text,_=await evaluation.generation('direct',[{'role':'user','content':'synthetic'}])
            assert text=='OK' and ledger.budget.attempts==1 and ledger.budget.http_requests==2
            assert evaluation.current['provider_ttft_ms'] is None
            assert ledger.doc['unresolved_usage_attempts']==0
            assert evaluation.current['usage_based_cost_usd']==pytest.approx(.000012)
        else:
            with pytest.raises(module.SecurityStop,match='counted_input_plus_interface_margin_exceeds_limit'):
                await evaluation.generation('direct',[{'role':'user','content':'synthetic'}])
            assert ledger.budget.attempts==0 and ledger.budget.http_requests==1
            assert len(dispatched)==1
