"""Reviewed phrase meanings and insert-only learning proposals; never business facts."""
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel,ConfigDict,Field,model_validator
from app.retrieval.product.parser.query_parser import normalize_text

ROOT=Path(__file__).resolve().parents[2]
DEFAULT=ROOT/'app/data/shopping_contexts.json'
KINDS=Literal['shortlist_preference','clear_budget','clear_price_min','clear_price_max','size_up']
FEATURE=Literal['breathable','wicking','long_sleeve','warmth','stretch','lightweight']


class Entry(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    id:str=Field(pattern=r'^[a-z][a-z0-9_]{0,79}$')
    kind:KINDS
    features:list[FEATURE]=Field(max_length=6)
    phrases:list[str]=Field(min_length=1,max_length=100)
    review:str=Field(min_length=1,max_length=200)

    @model_validator(mode='after')
    def coherent(self):
        if bool(self.features)!=(self.kind=='shortlist_preference'):
            raise ValueError('feature_kind_mismatch')
        if not all(safe_phrase(p) for p in self.phrases):raise ValueError('unsafe_phrase')
        return self


def safe_phrase(phrase):
    from app.policy.llm_privacy import prepare_messages
    from app.retrieval.product.facts import safe_text
    if not isinstance(phrase,str) or not 3<=len(phrase)<=120:return False
    if len(phrase.split())>18 or re.search(r'[\d@{}<>:/=\\]',phrase):return False
    if safe_text(phrase,120)!= ' '.join(phrase.split()):return False
    if prepare_messages([{'role':'user','content':phrase}],'block') is None:return False
    text=normalize_text(phrase)
    return not re.search(r'\b(?:ten toi|toi ten|minh ten|toi la|minh la|ten la|sdt|so tai khoan|dia chi|dien thoai|email|mat khau|token|key|don hang|huy don|gio hang|thanh toan)\b',text)


def validate_document(doc):
    if not isinstance(doc,dict) or set(doc)!={'version','entries'} or type(doc['version']) is not int or doc['version']<1:
        raise ValueError('invalid_dictionary_document')
    if not isinstance(doc['entries'],list) or len(doc['entries'])>1000:raise ValueError('dictionary_size')
    entries=[Entry.model_validate(e) for e in doc['entries']]
    ids=set();phrases=set()
    for e in entries:
        if e.id in ids:raise ValueError('duplicate_context_id')
        ids.add(e.id)
        for p in e.phrases:
            key=normalize_text(p).strip(' .!?')
            if key in phrases:raise ValueError('ambiguous_phrase')
            phrases.add(key)
    return entries


def entries():
    from app.config.settings import settings
    if not settings.SHOPPING_CONTEXT_DICTIONARY_ENABLED:return []
    path=Path(settings.SHOPPING_CONTEXT_DICTIONARY_PATH) if settings.SHOPPING_CONTEXT_DICTIONARY_PATH else DEFAULT
    try:return validate_document(json.loads(path.read_text(encoding='utf-8')))
    except (OSError,ValueError,TypeError):return []


def entry_for_message(message):
    key=normalize_text(message).strip(' .!?')
    for e in entries():
        if key in {normalize_text(p).strip(' .!?') for p in e.phrases}:return e
    return None


def relative_size_base(context):
    request=context.get('shopping_request') or {};previous=request.get('parsed') or {}
    size=previous.get('size')
    if size not in ('XS','S','M','L','XL'):return None
    if context.get('last_intent')=='PRODUCT_COMPARE':
        compared=set(context.get('last_product_ids') or [])
        if not compared or not compared.issubset(set(request.get('product_ids') or [])):return None
    selected=context.get('selected_product_id')
    if selected:
        owners=request.get('product_ids') or context.get('last_product_ids') or []
        if context.get('last_intent')=='PRODUCT_DETAIL' and owners and selected not in owners:return None
        hint=(context.get('selected_variant_hints') or {}).get('size')
        if hint:
            if hint not in ('XS','S','M','L','XL'):return None
            size=hint
        if context.get('last_intent')=='PRODUCT_DETAIL':
            from app.retrieval.product.parser.query_parser import parse_query
            kind=parse_query(context.get('selected_product_name') or '').product_type
            if kind and previous.get('product_type') and kind!=previous['product_type']:return None
    return size


def lookup(message,context):
    e=entry_for_message(message)
    if e:
        previous=(context.get('shopping_request') or {}).get('parsed') or {}
        shortlist=context.get('last_products_summary') or []
        if e.kind=='shortlist_preference' and context.get('last_intent') in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS','SHOPPING_CLARIFY','PRODUCT_COMPARE'} and 2<=len(shortlist)<=3:return e
        if e.kind in {'clear_budget','clear_price_min','clear_price_max'} and previous:return e
        if e.kind=='size_up' and relative_size_base(context):return e
    return None


def interpretation(entry,context):
    from app.services.shopping_understanding import Interpretation,Changes
    changes={k:None for k in Changes.model_fields};clear=[];intent='PRODUCT_SEARCH'
    if entry.kind=='shortlist_preference':intent='PRODUCT_COMPARE'
    elif entry.kind=='clear_budget':clear=['price_min','price_max']
    elif entry.kind=='clear_price_min':clear=['price_min']
    elif entry.kind=='clear_price_max':clear=['price_max']
    elif entry.kind=='size_up':
        sizes=('XS','S','M','L','XL','XXL');size=relative_size_base(context)
        if size is None:raise ValueError('size_context_not_current')
        changes['size']=sizes[sizes.index(size)+1]
    return Interpretation(intent=intent,confidence=1.,scope='current',product_index=None,keyword=None,
                          changes=Changes(**changes),clear_fields=clear,preferences=entry.features)


def propose(message,decision,state):
    """Save a phrase-only suggestion, not a transcript or executable model output."""
    from app.config.settings import settings
    if not settings.SHOPPING_CONTEXT_LEARNING_ENABLED or settings.CHATBOT_ENV=='production':return
    if not safe_phrase(message) or decision.confidence<.9 or decision.scope!='current' or decision.keyword or decision.product_index is not None:return
    context=state.get('session_context') or {}
    generic=set('ao quan giay chay bo nam nu the thao dai tay'.split())
    for product in context.get('last_products_summary',[]):
        tokens=set(normalize_text(product.get('name') or '').split())-generic
        if any(len(t)>=4 and re.search(r'\b'+re.escape(t)+r'\b',normalize_text(message)) for t in tokens):return
    changes={k:v for k,v in decision.changes.model_dump().items() if v is not None}
    if decision.intent=='PRODUCT_COMPARE' and decision.preferences and not changes and not decision.clear_fields:
        kind='shortlist_preference';features=decision.preferences
    elif decision.intent=='PRODUCT_SEARCH' and decision.clear_fields and not changes and not decision.preferences:
        kind={frozenset({'price_min'}):'clear_price_min',frozenset({'price_max'}):'clear_price_max',frozenset({'price_min','price_max'}):'clear_budget'}.get(frozenset(decision.clear_fields))
        if not kind:return
        features=[]
    elif decision.intent=='PRODUCT_SEARCH' and set(changes)=={'size'} and not decision.clear_fields and not decision.preferences:
        sizes=('XS','S','M','L','XL','XXL');old=relative_size_base(context)
        if old not in sizes[:-1] or changes['size']!=sizes[sizes.index(old)+1]:return
        kind='size_up';features=[]
    else:return
    phrase=' '.join(message.lower().split())
    record={'kind':kind,'features':sorted(set(features)),'phrase':phrase,'status':'proposed_not_active'}
    digest=hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    directory=Path(settings.SHOPPING_CONTEXT_CANDIDATE_DIR)
    if not directory.is_absolute():directory=ROOT/directory
    try:
        directory.mkdir(parents=True,exist_ok=True)
        if len(list(directory.glob('*.json')))>=1000:return
        # Temp+hardlink publishes a complete immutable record, atomically and
        # without overwriting an existing candidate, even across local workers.
        fd,temp=tempfile.mkstemp(dir=directory,suffix='.pending')
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(record,f,ensure_ascii=False,indent=2)
            try:os.link(temp,directory/(digest+'.json'))
            except FileExistsError:pass
        finally:Path(temp).unlink(missing_ok=True)
    except (OSError,UnicodeError):pass  # Learning storage failure must not break shopping.


@contextmanager
def _operator_lock(path):
    with path.open('x'):pass
    try:yield
    finally:path.unlink(missing_ok=True)


def promote(candidate_path,dictionary_path,review):
    """Operator-only local action; never exposed by the chatbot HTTP API."""
    candidate_path=Path(candidate_path);dictionary_path=Path(dictionary_path)
    data=json.loads(candidate_path.read_text(encoding='utf-8'))
    if set(data)!={'kind','features','phrase','status'} or data['status']!='proposed_not_active':raise ValueError('invalid_candidate')
    lock=dictionary_path.with_suffix('.lock')
    with _operator_lock(lock):
        try:
            doc=json.loads(dictionary_path.read_text(encoding='utf-8'));validate_document(doc)
            entry=Entry(id='learned_'+hashlib.sha256(candidate_path.read_bytes()).hexdigest()[:20],kind=data['kind'],features=data['features'],phrases=[data['phrase']],review=review)
            updated={'version':doc['version']+1,'entries':[*doc['entries'],entry.model_dump()]}
            validate_document(updated)
            # Caller retains the proposal and an exact original backup.
            backup=dictionary_path.with_suffix('.v'+str(doc['version'])+'.backup.json')
            with backup.open('xb') as f:f.write(dictionary_path.read_bytes())
            fd,temp=tempfile.mkstemp(dir=dictionary_path.parent,suffix='.pending')
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(updated,f,ensure_ascii=False,indent=2)
                os.replace(temp,dictionary_path)
            finally:Path(temp).unlink(missing_ok=True)
        finally:pass
