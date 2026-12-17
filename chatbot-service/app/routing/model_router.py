import re
from app.providers.base_provider import ModelTarget
from app.retrieval.product.parser.query_parser import normalize_text

PRIVATE_INTENTS = {'ORDER_STATUS','ADD_TO_CART','CANCEL_ORDER','CONFIRM_ACTION','REJECT_ACTION','EXPIRED_CONFIRMATION'}


def generation_tier(intent: str, message: str) -> str:
    from app.services.greetings import is_greeting
    if is_greeting(message):
        return 'template'
    if intent in PRIVATE_INTENTS or intent in {'CAPABILITIES','SKU_LOOKUP','PRODUCT_DETAIL','PRODUCT_RESULTS_SCOPE','KNOWLEDGE_QA','SIZE_ADVISOR'}:
        return 'template'
    text = normalize_text(message)
    advanced = sum(bool(re.search(pattern,text)) for pattern in
        (r'\bso sanh\b',r'\b(?:uu nhuoc|danh doi|phan tich)\b',r'\b(?:chi tiet|nhieu tieu chi|ngan sach)\b'))
    if advanced >= 2:
        return 'advanced'
    if intent == 'PRODUCT_SEARCH' and not re.search(r'\b(?:tu van|goi y|phu hop|so sanh|cao|nang)\b',text):
        return 'template'
    return 'fast'


def configured_target(config, tier='fast') -> ModelTarget:
    primary=(config.LLM_FAST_PROVIDER or config.MODEL_PROVIDER).strip().lower()
    if primary=='gemini' and getattr(config,'GEMINI_FREE_TIER_ONLY',True):
        return ModelTarget('gemini',(config.LLM_FAST_MODEL or config.GEMINI_MODEL).strip())
    if tier == 'advanced' and config.LLM_ADVANCED_PROVIDER and config.LLM_ADVANCED_MODEL:
        return ModelTarget(config.LLM_ADVANCED_PROVIDER.strip().lower(),config.LLM_ADVANCED_MODEL.strip())
    provider=(config.LLM_FAST_PROVIDER or config.MODEL_PROVIDER).strip().lower()
    model=(config.LLM_FAST_MODEL or (config.GEMINI_MODEL if provider=='gemini' else config.MODEL_NAME)).strip()
    return ModelTarget(provider,model)


def provider_allowed(config, provider):
    return provider in getattr(config, 'LLM_ALLOWED_PROVIDERS', ['openai'])


def available(config, target):
    return bool(provider_allowed(config, target.provider) and config.LLM_EXTERNAL_ENABLED and target.model and
                {'openai':getattr(config,'OPENAI_API_KEY',''),
                 'anthropic':getattr(config,'ANTHROPIC_API_KEY',''),
                 'gemini':getattr(config,'GEMINI_API_KEY','')}.get(target.provider))


def targets(config, tier='fast'):
    candidates = [configured_target(config,tier)]
    if candidates[0].provider=='gemini' and config.GEMINI_FREE_TIER_ONLY:
        return [candidates[0]] if available(config,candidates[0]) else []
    for entry in config.LLM_APPROVED_FALLBACKS:
        provider, separator, model = entry.partition(':')
        if separator and model.strip():
            candidates.append(ModelTarget(provider.strip().lower(),model.strip()))
    return list(dict.fromkeys(t for t in candidates if available(config,t)))
