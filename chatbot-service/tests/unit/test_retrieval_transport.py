import httpx
import pytest
from app.clients import catalog_api_client as catalog
from app.clients import retrieval_http


async def test_keepalive_client_is_reused_and_closed():
    first=retrieval_http.get_client('test')
    assert first is retrieval_http.get_client('test')
    await retrieval_http.close_clients()
    assert first.is_closed


async def test_batch_deduplicates_ids_and_keeps_fresh_documents(monkeypatch):
    seen=[]
    async def handle(request):
        import json
        body=json.loads(request.content);seen.append(body)
        assert request.headers.get('x-internal-service-token')
        return httpx.Response(200,json=[{'productId':pid,'variants':[{'availableQuantity':7-len(seen)}]} for pid in body['productIds']])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        monkeypatch.setattr(catalog,'get_client',lambda _:client)
        first=await catalog.get_index_documents(['a','a','b'])
        second=await catalog.get_index_documents(['a'])
    assert seen==[{'productIds':['a','b']},{'productIds':['a']}]
    assert first[0]['variants'][0]['availableQuantity']!=second[0]['variants'][0]['availableQuantity']


async def test_old_catalog_404_uses_deduplicated_single_fallback(monkeypatch):
    from unittest.mock import AsyncMock
    get=AsyncMock(return_value={'productId':'a'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(404))) as client:
        monkeypatch.setattr(catalog,'get_client',lambda _:client)
        monkeypatch.setattr(catalog,'get_index_document',get)
        assert await catalog.get_index_documents(['a','a'])==[{'productId':'a'}]
    get.assert_awaited_once_with('a')


async def test_auth_failure_never_falls_back_or_returns_stale_data(monkeypatch):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(401))) as client:
        monkeypatch.setattr(catalog,'get_client',lambda _:client)
        with pytest.raises(catalog.CatalogApiError):await catalog.get_index_documents(['a'])
