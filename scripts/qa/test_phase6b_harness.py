"""Safety checks for the live harness, without network access."""
import importlib.util,json
from pathlib import Path
import httpx,pytest
spec=importlib.util.spec_from_file_location('phase6b_harness',Path(__file__).with_name('benchmark-phase6b-live.py'))
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)


@pytest.mark.parametrize('method,url',[
    ('POST','https://api.anthropic.com/v1/messages'),('POST','http://127.0.0.1:8092/api/v1/orders'),
    ('DELETE','http://127.0.0.1:8092/internal/v1/products/x/index-document'),
    ('POST','http://evil.example:8090/internal/v1/search'),('GET','http://127.0.0.1:8085/admin')])
def test_reject_unapproved_destination_or_mutation(method,url):
    assert not h.allowed(httpx.Request(method,url))


@pytest.mark.parametrize('method,url',[
    ('POST','http://127.0.0.1:8090/internal/v1/search'),('POST','http://127.0.0.1:8092/internal/v1/products/index-documents'),
    ('GET','http://127.0.0.1:8092/internal/v1/products/x/index-document')])
def test_allow_existing_read_contracts(method,url):
    assert h.allowed(httpx.Request(method,url))


def test_budget_stops_before_exceeding_authorization(tmp_path,monkeypatch):
    monkeypatch.setattr(h,'OUT',tmp_path)
    file=tmp_path/'request-budget.json';file.write_text(json.dumps({'max_chat_turns':1500,'used_chat_turns':1499}))
    h.reserve_turn()
    with pytest.raises(RuntimeError,match='budget exhausted'):h.reserve_turn()
    assert json.loads(file.read_text())['used_chat_turns']==1500
