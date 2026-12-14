"""One bounded async connection pool per settings/database and event loop."""
import asyncio
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

_pools={}
_locks={}


async def get_pool(settings):
    key=(asyncio.get_running_loop(),settings.database_url)
    pool=_pools.get(key)
    if pool is None:
        lock=_locks.setdefault(key,asyncio.Lock())
        async with lock:
            pool=_pools.get(key)
            if pool is None:
                pool=AsyncConnectionPool(settings.database_url,open=False,min_size=settings.database_pool_min,
                    max_size=settings.database_pool_max,timeout=settings.database_pool_timeout_seconds,
                    max_waiting=100,kwargs={'row_factory':dict_row,'connect_timeout':5},name='search-read-model')
                await pool.open()
                _pools[key]=pool
    return pool


async def close_pools():
    loop=asyncio.get_running_loop()
    for key in list(_pools):
        if key[0] is loop:
            await _pools.pop(key).close()
            _locks.pop(key,None)
