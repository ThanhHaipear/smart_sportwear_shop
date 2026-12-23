"""One bounded clarification decision, without generating unsupported facts."""
import json,re
from app.retrieval.product.parser.query_parser import normalize_text
from app.retrieval.product.facts import safe_text

INTENT='SHOPPING_CLARIFY'
_CATEGORY=r'\b(?:ao|quan|giay|vot|binh nuoc|gang tay)\b'
_FOCUS_PATTERNS = {
    'price': (r'gia(?: ca| re)?|muc gia|ngan sach|re (?:hon|nhat)|'
              r'(?:mau|cai|doi|chiec) nao (?:re (?:hon|nhat)|gia tot hon|gia thap (?:hon|nhat))'),
    'style': r'kieu dang|dang ao|kieu ao|phom|form',
    'feature': r'tinh nang|cong nang|cong dung',
}

_BROAD_CATEGORY = re.compile(
    r'(?:(?:to+i|minh|em|anh|chi) )?'
    r'(?:(?:muo+n (?:mua|xem)|can(?: mua)?|tim(?: mua)?|goi y|cho (?:minh|toi|em) xem) )?'
    r'(?:(?:mot|1|vai|may) )?(?:(?:doi|chiec|cai|mau) )?'
    r'(?P<category>g+iay|giafy|giayf|ao|quan)(?: the thao)?(?: (?:nhe|nha|a|di))?'
)
_CATEGORY_QUESTIONS = {
    'giày': 'Bạn mua giày để đá bóng, chạy bộ, chơi cầu lông hay tập môn khác nhỉ?',
    'áo': 'Bạn muốn tìm áo để tập môn nào, hay mặc hằng ngày?',
    'quần': 'Bạn muốn tìm quần để tập môn nào, hay mặc hằng ngày?',
}

LOWEST_PRICE_TERMS = ('muc gia thap nhat', 'muc gia re nhat', 'muc gia tot nhat',
                      'gia thap nhat', 'gia re nhat', 'gia tot nhat', 're nhat')
HIGHEST_PRICE_TERMS = ('muc gia cao nhat', 'muc gia dat nhat', 'gia cao nhat', 'gia dat nhat', 'dat nhat')
PRICE_RANK_TERMS = (*LOWEST_PRICE_TERMS, *HIGHEST_PRICE_TERMS)


def price_rank_order(message: str) -> str | None:
    text = normalize_text(message)
    if re.search(r'\bkhong (?:can|muon|phai|uu tien)\b', text):
        return None
    low = any(re.search(rf'\b{term}\b', text) for term in LOWEST_PRICE_TERMS)
    high = any(re.search(rf'\b{term}\b', text) for term in HIGHEST_PRICE_TERMS)
    if low == high:
        return None
    return 'asc' if low else 'desc'


def catalog_category(message: str) -> str | None:
    """Resolve a single explicit canonical storefront category."""
    text = normalize_text(message)
    categories = {
        'giay-the-thao': r'\b(?:giay|dep)\b',
        'ao-the-thao': r'\bao\b',
        'quan-the-thao': r'\bquan\b',
        'dong-phuc-the-thao': r'\bdong phuc\b',
        'phu-kien-the-thao': r'\b(?:phu kien|balo|tui|tat|vo|vot|binh nuoc|gang tay|cau long)\b',
    }
    # A sport such as cầu lông can qualify shoes or clothing rather than denote
    # a separate accessory category.
    matches = [slug for slug, pattern in categories.items() if re.search(pattern, text)]
    if len(matches) > 1 and 'phu-kien-the-thao' in matches and re.search(r'\bcau long\b', text):
        matches.remove('phu-kien-the-thao')
    return matches[0] if len(matches) == 1 else None


def price_rank_category(message: str) -> str | None:
    return catalog_category(message) if price_rank_order(message) else None


def broad_category_need(message: str) -> str | None:
    """Recognize a category-only request, including common repeated-key typos."""
    match = _BROAD_CATEGORY.fullmatch(normalize_text(message).strip(' .!?'))
    if not match:
        return None
    category = match['category']
    return {'ao': 'áo', 'quan': 'quần'}.get(category, 'giày')


def vague_need(message):
    text=normalize_text(message)
    if re.search(_CATEGORY,text):return False
    return bool(re.search(r'\b(?:tu van giup|tu van cho|chua biet chon|muon mua do|can mua do|do tap|do the thao)\b',text))


def shortlist_preference(message,context):
    from app.services.context_dictionary import lookup
    entry=lookup(message,context)
    return bool(entry and entry.kind=='shortlist_preference')


def asks_about_result_extent(message: str) -> bool:
    """Separate a question about a visible list from a request to extend it."""
    text = normalize_text(message)
    result_noun = r'\b(?:mau|san pham|lua chon|ket qua|danh sach|doi|chiec)\b'
    quantity = r'(?:\d+|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi)'
    limited_count = re.search(rf'\bco (?:dung |chinh xac )?{quantity} {result_noun}.*\bthoi\b', text)
    list_exhausted = (
        re.search(r'\b(?:danh sach|ket qua)\b', text)
        and re.search(r'\b(?:het (?:chua|roi(?: (?:a|ha|sao))?)|con (?:nua|them) khong|da du chua)\b', text)
    )
    return bool(
        re.search(result_noun, text)
        and (limited_count or list_exhausted or re.search(r'\b(?:(?:chi|moi) (?:co|thay|tim duoc|hien thi|goi y)|toan bo|tat ca)\b', text))
        and re.search(r'\b(?:nay|do|vua (?:tim|xem|goi y)|danh sach|ket qua|thoi)\b', text)
        and (message.rstrip().endswith('?') or re.search(r'\b(?:thoi|a|ha|sao|khong|chua)[.!?]*$', text))
        and not re.search(r'\b(?:tim|goi y|de xuat|xem) them\b', text)
        and not re.match(r'^(?:(?:ban|shop) (?:co the )?)?(?:tim|goi y|de xuat|cho (?:minh|toi|em) xem)\b', text)
    )


def needs_comparison_preference(message, context):
    if context.get('last_intent') != 'PRODUCT_COMPARE' or not 2 <= len(context.get('last_products_summary') or []) <= 3:
        return False
    text = ' '.join(re.sub(r'[^\w\s]', ' ', normalize_text(message)).split())
    # Match an open-ended choice over the shortlist. A stated criterion, use,
    # model name or filter leaves additional text and goes to normal routing.
    return bool(re.fullmatch(
        r'(?:(?:minh|toi|em) (?:dang )?phan van )?'
        r'(?:(?:giua )?(?:hai|ba|2|3) mau (?:nay|do) )?'
        r'(?:nen chon (?:mau|cai|doi|chiec) nao|'
        r'(?:mau|cai|doi|chiec) nao (?:nen chon|(?:on|tot|hop|phu hop|dang mua) hon|hop voi (?:minh|toi|em)))'
        r'(?: cho (?:minh|toi|em))?(?: (?:nhi|nhe|nha|a|vay))?', text,
    ))


def delegates_shortlist_choice(message: str) -> bool:
    """Recognize an explicit request to choose without adding preferences."""
    text = normalize_text(message).strip(' .!?')
    return bool(re.fullmatch(
        r'(?:(?:ban|shop) )?'
        r'(?:chon (?:giup|cho) (?:minh|toi|em) (?:mot|1) (?:mau|cai|doi|chiec)|'
        r'(?:tu )?chon dai|tu chon)'
        r'(?: (?:di|nhe|nha|a))?', text,
    ))


def price_only_request(message: str) -> bool:
    """A price-ranking request that does not name a product or category."""
    text = normalize_text(message).strip(' .!?')
    terms = '|'.join(PRICE_RANK_TERMS)
    return bool(re.fullmatch(
        r'(?:(?:tim|chon|goi y|cho (?:minh|toi|em) xem)(?: (?:giup|cho) (?:minh|toi|em))? )?'
        r'(?:(?:mau|cai|doi|chiec|san pham)(?: nao)? )?'
        rf'(?:{terms})'
        r'(?: (?:nhe|nha|a|di|vay))?', text,
    ))


def comparison_focus(message, context):
    """Recognize a standalone criterion for the products already compared."""
    if context.get('last_intent') != 'PRODUCT_COMPARE':
        return None
    shortlist = context.get('last_products_summary') or []
    ids = [product.get('id') for product in shortlist]
    if not 2 <= len(ids) <= 3 or not all(isinstance(product_id, str) and product_id for product_id in ids):
        return None
    if len(set(ids)) != len(ids):
        return None
    text = ' '.join(re.sub(r'[^\w\s]', ' ', normalize_text(message)).split())
    for focus, pattern in _FOCUS_PATTERNS.items():
        if re.fullmatch(rf'(?:(?:minh |toi |em )?uu tien )?(?:ve )?(?:{pattern})(?: (?:nhe|nha|a|vay))?', text):
            return focus
    return None


def choices(state):
    ctx=state.get('session_context') or {}
    if price_only_request(state['message']) and len(ctx.get('last_products_summary') or []) == 1:
        direction = 'cao nhất' if price_rank_order(state['message']) == 'desc' else 'thấp nhất'
        return [{'kind': 'category', 'question': f'Bạn muốn tìm mẫu có giá {direction} trong loại sản phẩm nào?',
                 'options': ['Áo', 'Quần', 'Giày']}]
    category = state.get('category_clarification')
    if category in _CATEGORY_QUESTIONS:
        previous = (ctx.get('shopping_request') or {}).get('category_prompt')
        question = _CATEGORY_QUESTIONS[category]
        if previous == category:
            question = f'Bạn định dùng {category} cho môn thể thao nào? Nếu chưa chắc, bạn có thể cho mình biết mục đích sử dụng nhé.'
        return [{'kind': 'category', 'question': question, 'options': []}]
    names=list(dict.fromkeys(safe_text(p.get('name'),100) for p in (ctx.get('last_products_summary') or [])[:3]))
    names=[name for name in names if name]
    if names:
        product={'kind':'product','question':'Bạn muốn mình xem kỹ mẫu nào trước?','options':names}
        if len(names)==1:return [product]
        # A displayed shortlist already answers the category question. Keep
        # every allowed model choice (and the default) within that context.
        preference = {'kind':'preference','question':'Giữa các mẫu vừa xem, bạn ưu tiên mức giá, kiểu dáng hay tính năng nào để mình giúp chọn?','options':names}
        return [preference] if state.get('shortlist_choice_needs_preference') else [preference, product]
    previous=(ctx.get('shopping_request') or {}).get('parsed') or {}
    if previous.get('product_type'):
        return [{'kind':'constraints','question':'Bạn muốn điều chỉnh size, màu hay ngân sách cho nhu cầu vừa nêu?','options':['Size','Màu','Ngân sách']}]
    return [{'kind':'category','question':'Bạn đang cần áo, quần hay giày để tập?','options':['Áo','Quần','Giày']}]


async def reply(state):
    from app.config.settings import settings
    from app.routing import fallback_router
    from app.routing.model_router import targets
    from app.policy.llm_privacy import SecurityStop, scan_shopping_messages
    plans=choices(state);selected=0
    if len(plans)>1 and state.get('shopping_understanding_status')!='accepted' and targets(settings,'fast'):
        # The model chooses the most useful next question, never invents product
        # facts/options or dispatches a business operation. No raw history,
        # internal identifiers or stock quantities are projected.
        messages=[{'role':'system','content':'Chọn đúng một câu hỏi làm rõ nhu cầu mua hàng. Nếu khách chưa biết chọn giữa các mẫu vừa xem, ưu tiên hỏi tiêu chí còn phân vân; nếu muốn xem kỹ một mẫu, hỏi mẫu. Chỉ hỏi loại khi chưa có mẫu nào. Chỉ trả JSON {"question_index": số nguyên} theo các phương án được cung cấp. Không gọi công cụ hay tự thêm phương án.'},
                  {'role':'user','content':json.dumps({'question':state['message'][:500],'clarifications':plans},ensure_ascii=False)}]
        schema={'type':'object','properties':{'question_index':{'type':'integer','enum':list(range(len(plans)))}},'required':['question_index'],'additionalProperties':False}
        try:
            scan_shopping_messages(messages, settings)
            config=settings.model_copy(update={'OPENAI_RESPONSE_SCHEMA':schema})
            result=await fallback_router.complete(config,messages,tier='fast',operation='shopping_clarification',temperature=0,max_tokens=48)
            if result:
                data=json.loads(result.text)
                if isinstance(data,dict) and set(data)=={'question_index'} and type(data['question_index']) is int and data['question_index'] in range(len(plans)):
                    selected=data['question_index']
        except (SecurityStop,ValueError,TypeError):pass
    plan=plans[selected]
    options=', '.join(plan['options'])
    return plan['question']+(' Các mẫu vừa xem: '+options+'.' if plan['kind'] in {'product','preference'} else '')
