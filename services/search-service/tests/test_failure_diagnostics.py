import logging
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from app.api.search import TextSearchRequest,search_text
from app.config import Settings


@pytest.mark.asyncio
@pytest.mark.parametrize('stage',['embedding','retrieval'])
@pytest.mark.parametrize('sqlstate,expected',[('26000','26000'),('synthetic-token','unknown'),(None,'unknown')])
async def test_failure_logs_metadata_without_payload_or_exception_message(stage,sqlstate,expected,monkeypatch,caplog):
    from app.api import search
    class SyntheticFailure(RuntimeError):pass
    error=SyntheticFailure('private-query password=synthetic-password token=synthetic-token')
    error.sqlstate=sqlstate
    monkeypatch.setattr(search.TextEmbedder,'embed',AsyncMock(side_effect=error) if stage=='embedding' else AsyncMock(return_value=None))
    monkeypatch.setattr(search.SearchRepository,'text_search',AsyncMock(side_effect=error))
    config=Settings(_env_file=None,search_enabled=False)
    config.search_enabled=True
    with caplog.at_level(logging.WARNING),pytest.raises(HTTPException) as caught:
        await search_text(TextSearchRequest(query='private-query'),config)
    assert caught.value.status_code==503
    assert f'stage={stage}' in caplog.text and f'sqlstate={expected}' in caplog.text and 'SyntheticFailure' in caplog.text
    assert not any(secret in caplog.text for secret in ('private-query','synthetic-password','synthetic-token'))
