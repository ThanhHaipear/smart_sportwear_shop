"""Recognize standalone greetings without swallowing a shopping request."""
import re
from app.retrieval.product.parser.query_parser import normalize_text


def is_greeting(message: str) -> bool:
    return bool(re.fullmatch(r'(?:(?:xin\s+)?chao|hello|hi)(?:\s+(?:shop|ban))?[\s!.?]*',normalize_text(message).strip()))


def unbound_confirmation(message,context):
    return not context.get('pending_action') and bool(re.fullmatch(
        r'(?:(?:u|uh|vang)[, ]+)?(?:(?:minh|toi|ban) )?'
        r'(?:dong y|xac nhan(?: giup (?:minh|toi|em))?|ok|oke|okay|yes)'
        r'(?: (?:nhe|nha|a|di))*[.!? ]*',normalize_text(message).strip()))
