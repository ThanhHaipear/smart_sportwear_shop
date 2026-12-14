"""Bounded keep-alive clients scoped to the current event loop; no response caching."""
import asyncio
import httpx

_clients = {}


def get_client(service: str) -> httpx.AsyncClient:
    key=(asyncio.get_running_loop(),service)
    client=_clients.get(key)
    if client is None or client.is_closed:
        client=httpx.AsyncClient(limits=httpx.Limits(max_connections=20,max_keepalive_connections=10,keepalive_expiry=30),
                                 timeout=httpx.Timeout(5,pool=2),trust_env=False)
        _clients[key]=client
    return client


async def close_clients():
    loop=asyncio.get_running_loop()
    clients=[_clients.pop(key) for key in list(_clients) if key[0] is loop]
    await asyncio.gather(*(client.aclose() for client in clients))
