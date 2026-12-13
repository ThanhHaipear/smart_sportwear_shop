import importlib.util,json
from pathlib import Path
import pytest
from app.evaluation.phase4 import SecurityStop
spec=importlib.util.spec_from_file_location('free_runner',Path(__file__).parents[3]/'scripts/qa/benchmark-gemini-free.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_separate_zero_dollar_ledger_persists_and_never_resets(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'OUT',tmp_path)
    first=module.Ledger();first.http();first.reserve(2500)
    resumed=module.Ledger()
    assert resumed.data['http_requests']==1 and resumed.data['inference_attempts']==1 and resumed.data['max_usd']==0
    with pytest.raises(SecurityStop,match='input_token_limit'):resumed.reserve(2501)
    assert module.Ledger().data['inference_attempts']==1


def test_quota_guard_stops_before_exceeding_caps(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'OUT',tmp_path);ledger=module.Ledger()
    ledger.data.update(http_requests=70,inference_attempts=32);ledger.save()
    with pytest.raises(SecurityStop,match='http_budget_exhausted'):ledger.http()
    with pytest.raises(SecurityStop,match='inference_budget_exhausted'):ledger.reserve(100)
    assert module.Ledger().data['http_requests']==70
