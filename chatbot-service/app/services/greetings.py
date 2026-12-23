"""Recognize standalone greetings without swallowing a shopping request."""
import re
from app.retrieval.product.parser.query_parser import normalize_text


def is_greeting(message: str) -> bool:
    return bool(re.fullmatch(r'(?:(?:xin\s+)?chao|hello|hi)(?:\s+(?:shop|ban))?[\s!.?]*',normalize_text(message).strip()))


def unbound_confirmation(message,context):
    return not context.get('pending_action') and bool(re.fullmatch(
        r'(?:(?:minh|toi) )?(?:dong y|xac nhan|ok|oke|okay|yes)(?: (?:nhe|nha|a|di))*[.!? ]*',normalize_text(message).strip()))
