"""Privacy checks for model prompts and public shopping payloads."""
import json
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

_PUBLIC_PAYLOAD_FORBIDDEN = re.compile(
    r'\bAIza[A-Za-z0-9_-]{25,}(?![A-Za-z0-9_-])|'
    r'\bAQ\.[A-Za-z0-9._-]{25,}(?![A-Za-z0-9._-])|'
    r'postgres(?:ql)?://|amqps?://|redis://|\b(?:sk-ant-|sk-)[\w-]{8,}|'
    r'\beyJ[\w-]+\.[\w-]+\.[\w-]+|\bBearer\s+\S+|'
    r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|'
    r'(?<!\w)(?:\+84|0)(?:[ .-]?\d){9,10}(?!\d)|'
    r'\bORD-[A-Z0-9]{8}\b|\b(?:api[_ -]?key|password|jwt|access[_ -]?token|'
    r'customer[_ -]?id|user[_ -]?id|order[_ -]?history|database[_ -]?url)\s*[:=]|'
    r'\b(?:địa chỉ|số tài khoản|account number)\s*[:=]|'
    r'(?:^|\n)\s*(?:from \w+ import |import \w+|def \w+\(|class \w+[:(]|'
    r'SELECT .+ FROM |CREATE TABLE |```)', re.I)

_SHOPPING_SECRET_FIELDS = (
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "JWT_ACCESS_SECRET",
    "SEARCH_SERVICE_TOKEN", "CATALOG_SERVICE_TOKEN", "CHATBOT_DATABASE_URL", "DB_WRITE_URL",
)


class SecurityStop(ValueError):
    """Contains only a safe category, without the rejected input."""


def scan_public(value, secrets=()):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)

    def strings(item):
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            for key, child in item.items():
                yield str(key)
                yield from strings(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                yield from strings(child)

    plain = '\n'.join(strings(value))
    if _PUBLIC_PAYLOAD_FORBIDDEN.search(plain) or any(
        secret and len(secret) >= 6 and (secret in text or secret in plain) for secret in secrets
    ):
        raise SecurityStop('prohibited_payload_content')
    if len(text.encode('utf-8')) > 24000:
        raise SecurityStop('payload_too_large')


def scan_shopping_messages(messages: list[dict], settings) -> None:
    """Check the public projection against the application's configured secrets."""
    scan_public(messages, (getattr(settings, key, "") for key in _SHOPPING_SECRET_FIELDS))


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
