from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import time
import hashlib
import hmac
import uuid


@dataclass
class Budget:
    deadline: float
    attempts: int = 0
    pending_attempts: int = 0
    principal: str | None = None
    guest: bool = True
    request_id: str = ""
    owner: str = ""

    def remaining(self):
        return max(0.0, self.deadline-time.perf_counter())

    def can_attempt(self, limit: int) -> bool:
        return self.remaining() > 0 and (limit == 0 or self.attempts + self.pending_attempts < limit)


current_budget: ContextVar[Budget | None] = ContextVar('llm_budget', default=None)


@contextmanager
def request_budget(config, *, user_id=None, session_id=None, request_id=None):
    # Rewrite, tool selection and answer generation consume one shared budget.
    existing = current_budget.get()
    if existing is not None:
        yield existing
        return
    value = Budget(time.perf_counter()+config.LLM_REQUEST_BUDGET_SECONDS)
    value.owner=uuid.uuid4().hex
    secret=getattr(config,'LLM_PROTECTION_IDENTITY_SECRET','')
    if len(secret)>=32 and (user_id or session_id):
        value.guest=not bool(user_id)
        identity=('user:' if user_id else 'guest:')+str(user_id or session_id)
        value.principal=hmac.new(secret.encode(),identity.encode(),hashlib.sha256).hexdigest()
        key=request_id if isinstance(request_id,str) and request_id else value.owner
        value.request_id=hmac.new(secret.encode(),(value.principal+':'+key).encode(),hashlib.sha256).hexdigest()
    token = current_budget.set(value)
    try:
        yield value
    finally:
        current_budget.reset(token)
