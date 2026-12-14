import asyncio
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest
from app.persistence import pool as database


def test_pool_configuration_bounds():
    from app.config import Settings
    with pytest.raises(ValueError):Settings(_env_file=None,database_pool_min=5,database_pool_max=2)


def test_concurrent_bootstrap_creates_one_pool(monkeypatch):
    created=[]
    class Fake:
        def __init__(self,*args,**kwargs):created.append(self);self.close=AsyncMock()
        async def open(self):await asyncio.sleep(.005)
    monkeypatch.setattr(database,'AsyncConnectionPool',Fake)
    cfg=SimpleNamespace(database_url='test-only',database_pool_min=1,database_pool_max=2,database_pool_timeout_seconds=1)
    async def run():
        pools=await asyncio.gather(*(database.get_pool(cfg) for _ in range(10)))
        assert len({id(p) for p in pools})==1
        await database.close_pools()
        created[0].close.assert_awaited_once()
    asyncio.run(run())
    assert len(created)==1
