"""No prompt content is included in telemetry; sensitive prompts fail closed by default."""
import re

_PATTERNS = [
    re.compile(r'\bAIza[A-Za-z0-9_-]{25,}(?![A-Za-z0-9_-])'),
    re.compile(r'\bAQ\.[A-Za-z0-9._-]{25,}(?![A-Za-z0-9._-])'),
    re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b',re.I),
    re.compile(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b'),
    re.compile(r'(?<!\w)(?:\+84|0)(?:[ .-]?\d){9,10}(?!\d)'),
    re.compile(r'\b(?:ORD-[A-F0-9]{8}|DH-?\d+)\b',re.I),
    re.compile(r'\b(?:stk|số tài khoản|so tai khoan|account number|địa chỉ|dia chi|address)\s*[:=]?[^\n]{1,160}',re.I),
    re.compile(r'\b(?:Bearer|sk-ant-|sk-)[A-Za-z0-9_ .-]{12,}',re.I),
]


def prepare_messages(messages: list[dict], policy: str) -> list[dict] | None:
    clean = []
    for message in messages:
        text = message.get('content') or ''
        if not isinstance(text,str):
            return None
        for pattern in _PATTERNS:
            if pattern.search(text):
                if policy == 'block':
                    return None
                text = pattern.sub('[REDACTED]',text)
        clean.append({**message,'content':text})
    return clean
