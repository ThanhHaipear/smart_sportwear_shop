"""Keep a bounded shopping request across filter-only follow-ups, including outages."""
from dataclasses import asdict,fields,replace
import re
from app.retrieval.product.parser.query_parser import ParsedQuery,parse_query,normalize_text
from app.memory.filter_updates import explicit_releases, update_search_filters


def footwear_size_reply(message, ctx):
    """Interpret a short answer to the size question for the current shoe list."""
    ctx = ctx or {}
    request = ctx.get('shopping_request') or {}
    if (ctx.get('last_intent') != 'PRODUCT_SEARCH' or not ctx.get('product_list_presented')
        or (request.get('parsed') or {}).get('product_type') != 'FOOTWEAR'):
        return None
    text = normalize_text(message).strip(' .!?')
    match = re.fullmatch(r'(?:(?:minh|toi|em) (?:di|mang) )?(?:(?:size|co) )?(\d{2}(?:[.,]5)?)(?: (?:nhe|nha|a))?', text)
    return 'size ' + match[1].replace(',', '.') if match else None


def price_rank_followup(message, ctx):
    from app.config.settings import settings
    from app.services.shopping_clarification import catalog_category, price_only_request, price_rank_category

    if not settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        return False
    ctx = ctx or {}
    request = ctx.get('shopping_request') or {}
    previous = request.get('parsed') or {}
    previous_query = previous.get('raw') or ''
    if not price_only_request(message) or not catalog_category(previous_query):
        return False
    last_intent = ctx.get('last_intent')
    # A ranked response contains only one result, but the original category
    # and constraints remain the scope of a second price-ranking request.
    return last_intent in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS', 'SHOPPING_CLARIFY'} or (
        last_intent == 'PRODUCT_DETAIL' and (
            bool(price_rank_category(previous_query))
            or ctx.get('selected_product_id') in (request.get('product_ids') or [])
        )
    )


def refinement(message,ctx):
    previous=(ctx or {}).get('shopping_request') or {}
    if not previous.get('parsed'):return False
    if price_rank_followup(message, ctx):return True
    if footwear_size_reply(message, ctx):return True
    releases, remainder = explicit_releases(message)
    p=parse_query(remainder);text=normalize_text(message)
    if ctx.get('last_intent')=='SHOPPING_CLARIFY' and re.fullmatch(r'(?:ao|quan|giay)(?: (?:nhe|a|nha))?[.!?]*',text):return True
    if (ctx.get('last_intent') == 'SHOPPING_CLARIFY' and previous.get('category_prompt')
        and p.sport_type_hint and not p.product_type and not p.brand):
        return True
    if len(message)>180 or p.product_type or p.brand or p.sport_type_hint:return False
    if re.search(r'\b(?:don hang|gio|doi tra|doi size|cao|nang|vua|so sanh|mau dau|mau nay|mau do|cai dau)\b',text):return False
    if releases:
        # A release while inspecting one product is a detail question, except
        # for search-wide constraints such as a budget.
        return ctx.get('last_intent') != 'PRODUCT_DETAIL' or bool(releases - {'color_family', 'size'})
    if not (p.size or p.color_family or p.price_min is not None or p.price_max is not None or p.excluded_colors or p.excluded_brands):return False
    if (
        ctx.get('last_intent') in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS'}
        and (p.price_min is not None or p.price_max is not None)
        and re.match(r'^(?:duoi|tren|khong qua|toi da|toi thieu|tu|ngan sach)\b', text)
    ):
        # A list may set its first result as the implicit selection. A budget
        # follow-up still applies to the current search until the user opens a detail.
        return True
    explicit=bool(re.match(r'^(?:uu tien|chi|loc|bo|loai|doi sang|chuyen sang|them dieu kien)\b',text))
    # With an existing category request, "similar but white" refines that
    # request rather than treating conversational words as a product name.
    explicit |= bool(previous['parsed'].get('product_type') and p.color_family and
                     re.search(r'\b(?:mau nao tuong tu|tuong tu nhung)\b',text))
    return explicit or (not ctx.get('selected_product_id') and bool(re.match(r'^(?:mau|size|co|gia|duoi|tren|khong qua|toi da|ngan sach)\b',text)))

def merged_query(message,ctx):
    if price_rank_followup(message, ctx):
        from app.retrieval.product.parser.query_parser import _without_terms
        from app.services.shopping_clarification import PRICE_RANK_TERMS, price_rank_order

        previous = ctx['shopping_request']['parsed']
        names = {field.name for field in fields(ParsedQuery)}
        old = ParsedQuery(**{key: value for key, value in previous.items() if key in names})
        direction = 'giá cao nhất' if price_rank_order(message) == 'desc' else 'giá thấp nhất'
        raw = f'{_without_terms(old.raw, list(PRICE_RANK_TERMS))} {direction}'
        semantic = _without_terms(old.semantic_text or old.keyword or old.raw, list(PRICE_RANK_TERMS))
        return replace(old, raw=raw, normalized=normalize_text(raw), semantic_text=semantic,
                       keyword=normalize_text(semantic))
    message = footwear_size_reply(message, ctx) or message
    releases, remainder = explicit_releases(message)
    new=parse_query(remainder)
    if not refinement(message,ctx):
        return replace(new, raw=message, normalized=normalize_text(message)) if releases else new
    category = ctx['shopping_request'].get('category_prompt')
    if category and ctx.get('last_intent') == 'SHOPPING_CLARIFY' and not new.product_type:
        return parse_query(f'{category} {message}')
    data=ctx['shopping_request']['parsed'];names={f.name for f in fields(ParsedQuery)}
    old=ParsedQuery(**{k:v for k,v in data.items() if k in names})
    if not old.semantic_text and old.raw:
        old = replace(old, semantic_text=parse_query(old.raw).semantic_text)
    changes={k:getattr(new,k) for k in names-{'raw','normalized','keyword','semantic_text'}
             if getattr(new,k) is not None and not isinstance(getattr(new,k),list)}
    for key in ('excluded_colors','excluded_brands','required_features','feature_hints','unsupported_constraints'):
        changes[key]=list(dict.fromkeys([*getattr(old,key),*getattr(new,key)]))
    if new.color_family:
        changes['excluded_colors']=[v for v in changes['excluded_colors'] if v!=new.color_family]
    elif old.color_family in new.excluded_colors:changes.update(color=None,color_family=None)
    explicitly_set = set(changes)
    if new.color_family is None:
        explicitly_set -= {'color_family', 'color'}
    releases -= explicitly_set
    update_search_filters(changes, {}, releases)
    if 'color_family' in releases:
        changes['excluded_colors'] = new.excluded_colors
    changes.update(raw=(old.raw+'; '+message)[-4000:],normalized=normalize_text(old.raw+'; '+message)[-4000:])
    if ctx.get('last_intent')=='SHOPPING_CLARIFY':
        changes.update(keyword=new.keyword,semantic_text=new.semantic_text)
    return replace(old,**changes)

def snapshot(state):
    data=state.get('parsed_query') or {}
    if not data:return None
    # Parsed user constraints only; no tool records, tokens or product facts.
    names={f.name for f in fields(ParsedQuery)}
    saved={k:v for k,v in data.items() if k in names}
    saved.setdefault('raw',state.get('message') or '')
    saved.setdefault('normalized',normalize_text(saved['raw']))
    saved.setdefault('keyword',saved['raw'])
    request = {'parsed':saved,
            'query':str(data.get('keyword') or state.get('message') or '')[:300],
            'unavailable':bool(state.get('errors') or (state.get('tool_result') or {}).get('error'))}
    if state.get('category_clarification'):
        request['category_prompt'] = state['category_clarification']
    return request
