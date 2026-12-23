"""Deterministic feature evidence and variant-level constraint confirmation.

Only authoritative tool data is evidence. Questions/history never establish a
product feature. Untrusted descriptions go through the existing text guard.
"""
import re
import math
from app.retrieval.product.facts import canonical_color, safe_text
from app.retrieval.product.parser.query_parser import normalize_text

FEATURES={
    'breathable':('thoáng khí',r'thoang khi'),
    'wicking':('thấm hút mồ hôi',r'(?:tham )?hut mo hoi'),
    'stretch':('co giãn',r'co gian'),
    'lightweight':('nhẹ',r'trong luong nhe|sieu nhe'),
    'waterproof':('chống nước',r'chong nuoc'),
    'absolute_waterproof':('chống nước tuyệt đối',r'chong nuoc tuyet doi|chong nuoc 100%'),
    'wind_resistant':('cản gió',r'can gio|chong gio'),
    'medical_back':('chữa đau lưng',r'chua dau lung|tri dau lung'),
}
COLOR_LABELS={'BLUE':'xanh dương','GREEN':'xanh lá','BLACK':'đen','WHITE':'trắng','RED':'đỏ',
    'YELLOW':'vàng','ORANGE':'cam','PINK':'hồng','PURPLE':'tím','GRAY':'xám','BROWN':'nâu','BEIGE':'be'}

_WITHDRAW_PREFERENCE = re.compile(r'^(?:(?:minh|toi|em) )?(?:khong|chua) (?:can )?uu tien\s+\w')
def result_scope_answer(context: dict) -> str:
    request = context.get('shopping_request') or {}
    if context.get('last_intent') not in {'PRODUCT_SEARCH', 'RECOMMEND_PRODUCTS'}:
        return 'Bạn đang hỏi về danh sách nào nhỉ? Cho mình biết loại sản phẩm bạn muốn xem nhé.'
    if request.get('unavailable'):
        return 'Lúc nãy mình chưa lấy được dữ liệu sản phẩm. Bạn muốn mình thử tìm lại không?'
    product_ids = context.get('last_product_ids') or [
        item.get('id') for item in context.get('last_products_summary') or []
    ]
    count = len({product_id for product_id in product_ids if product_id})
    if not count:
        return 'Lượt tìm vừa rồi chưa có mẫu phù hợp. Bạn muốn mình mở rộng tiêu chí nào để có thêm lựa chọn?'
    return f'Với điều kiện bạn đưa ra, lượt vừa rồi mình tìm được {count} mẫu phù hợp. Bạn muốn mình tìm thêm các mẫu tương tự không?'


def no_product_matches(result: dict, parsed: dict | None = None) -> str:
    if result.get('error'):
        return 'Mình chưa truy cập được dữ liệu sản phẩm lúc này. Bạn thử lại sau nhé.'
    parsed = parsed or {}
    filters = result.get('appliedFilters') or {}
    budget = any(filters.get(key) is not None for key in ('priceMin', 'priceMax', 'minPrice', 'maxPrice')) or any(
        parsed.get(key) is not None for key in ('price_min', 'price_max')
    )
    conditions = []
    size = parsed.get('size') or filters.get('size')
    if isinstance(size, str) and re.fullmatch(r'(?:XXL|XL|XS|S|M|L|[0-9]{1,3}(?:\.\d+)?)', size):
        conditions.append(f'size {size}')
    color = COLOR_LABELS.get(canonical_color(parsed.get('color_family') or parsed.get('color') or filters.get('color')))
    if color:
        conditions.append(f'màu {color}')
    if conditions:
        if budget:
            conditions.append('tầm giá bạn chọn')
        requirements = ', '.join(conditions[:-1]) + ' và ' + conditions[-1] if len(conditions) > 1 else conditions[0]
        match = 'đáp ứng đồng thời' if len(conditions) > 1 else 'đúng'
        return f'Mình chưa thấy mẫu nào còn hàng {match} {requirements}. Bạn muốn đổi điều kiện tìm hay xem các mẫu tương tự?'
    if budget:
        return 'Trong tầm giá này, mình chưa tìm được mẫu phù hợp. Bạn muốn giữ ngân sách và xem kiểu khác, hay thử một tầm giá khác?'
    return 'Mình chưa tìm được mẫu khớp với nhu cầu của bạn. Bạn muốn thử kiểu khác hoặc cho mình thêm một chút thông tin để tìm tiếp nhé?'


def shortlist_pick(result: dict, *, order: str = 'asc') -> tuple[dict, str]:
    items = result.get('items') or []
    if not items:
        return result, ('Mình chưa xác nhận được mẫu nào trong danh sách vừa xem còn hàng '
                        'theo điều kiện của bạn. Bạn muốn mình tìm thêm mẫu tương tự không?')

    descending = order == 'desc'
    ranking = 'cao nhất' if descending else 'thấp nhất'
    chosen = min(items, key=lambda item: (-item['priceMin'] if descending else item['priceMin'], -item['totalAvailable']))
    same_price = [item for item in items if item['priceMin'] == chosen['priceMin']]
    if len(items) == 1:
        reason = 'Đây là mẫu duy nhất mình xác nhận còn hàng theo điều kiện của bạn.'
    elif len(same_price) == 1:
        reason = f'Mẫu này có giá khởi điểm {ranking} trong các mẫu còn hàng vừa xem.'
    elif any(item['totalAvailable'] < chosen['totalAvailable'] for item in same_price):
        reason = f'Trong nhóm có giá {ranking}, mẫu này còn nhiều hàng nhất.'
    else:
        reason = f'Đây là một trong những mẫu có giá khởi điểm {ranking}.'
    name = safe_text(chosen['name'], 200)
    reply = f"Mình chọn {name} cho bạn nhé, giá từ {chosen['priceMin']:,.0f}đ. {reason}"
    return {**result, 'items': [chosen], 'total': 1}, reply


def withdraws_preference(message):
    # “Không ưu tiên…” is a preference change, unlike “có ... không?”.
    return bool(_WITHDRAW_PREFERENCE.search(normalize_text(message)))

def question_subject(message):
    """Named subject of a feature question; ambiguous pronouns need context."""
    subject=re.split(r'\s+(?:có|co)\b',message,maxsplit=1,flags=re.I)[0].strip(' ?.!,')
    text=normalize_text(subject)
    if subject==message.strip(' ?.!,') or not re.match(r'^(?:ao|giay|quan|san pham)\s+',text):return None
    if re.search(r'\b(?:nay|do|nao)\b',text) or len(text.split())<3:return None
    return subject[:200]


def comparison_needs_advice(question, *, goal='', preferences=()):
    return bool(
        goal or preferences
        or re.search(r'\b(?:nen chon|uu tien|phu hop|tot hon|goi y|tu van|danh doi)\b', normalize_text(question))
        or re.search(r'\b(?:để|de|nếu|neu|khi)\s+[^\W\d_]', question, re.I)
    )


def comparison_conclusion(items,question,*,preferences=(),goal=''):
    text=normalize_text(question)
    if len(items)<2:return ''
    if re.search(r'\b(?:nhe hon|nang hon|trong luong)\b',text):
        return 'Chưa có số đo khối lượng để đối chiếu, nên mình chưa thể kết luận mẫu nào nhẹ hơn. Mô tả “nhẹ” cũng không đủ để so sánh trọng lượng giữa hai mẫu.'
    if not comparison_needs_advice(question, goal=goal, preferences=preferences):return ''
    criteria=[code for code,pattern in (('breathable',r'thoang mat|thoang khi'),('wicking',r'hut mo hoi'),
              ('stretch',r'co gian'),('long_sleeve',r'dai tay'),('warmth',r'giu am')) if re.search(pattern,text)]
    # Explicit criteria from the customer have priority. Structured preferences
    # support recommendations without being treated as a new customer question.
    if not criteria:criteria=list(dict.fromkeys(preferences))
    if not criteria:
        if re.search(r'chay bo|troi nong|mua he',text):criteria=['breathable','wicking','lightweight']
        elif re.search(r'troi lanh',text):criteria=['long_sleeve','warmth']
    if not criteria:
        prices = [item.get('priceMin') for item in items]
        if all(type(price) in (int, float) and math.isfinite(price) and price >= 0 for price in prices):
            lowest = min(prices)
            best = [item for item in items if item['priceMin'] == lowest]
            if len(best) == 1:
                name = safe_text(best[0]['name'], 200)
                if name:
                    purpose = safe_text(goal, 160)
                    opening = f'Với nhu cầu “{purpose}”, ' if purpose else 'Với nhu cầu bạn nêu, '
                    return (f'{opening}mình nghiêng về {name} nếu bạn ưu tiên tiết kiệm. '
                            f'Mẫu này có giá khởi điểm thấp nhất trong các mẫu còn hàng vừa so sánh ({lowest:,.0f}đ).')
        return 'Bạn ưu tiên mức giá, kiểu dáng hay màu sắc nào để mình chọn sát hơn với nhu cầu của bạn?'
    scores=[]
    for item in items:
        features=[f for f in criteria if f in (item.get('verifiedFeatures') or [])]
        features=[f for f in features if f not in FEATURES or feature_evidence(item,f)['state']=='VERIFIED']
        scores.append((len(features),item,features))
    scores.sort(key=lambda x:x[0],reverse=True)
    if not scores[0][0] or scores[0][0]==scores[1][0]:return 'Thông tin đã xác minh chưa đủ để chọn ra mẫu phù hợp hơn cho nhu cầu này. Bạn có ưu tiên thêm về kiểu dáng hoặc màu không?'
    from app.services.shopping_context import FEATURE_LABELS
    return 'Với nhu cầu bạn nêu, mình nghiêng về '+scores[0][1]['name']+' vì mô tả đã xác nhận '+', '.join(FEATURE_LABELS[f] for f in scores[0][2])+'. Đây là gợi ý dựa trên thông tin hiện có, không phải kết quả đo hiệu năng.'


def recommendation_reasons(items,question):
    if not re.search(r'\b(?:giai thich|vi sao|ly do)\b',normalize_text(question)):return ''
    from app.services.shopping_context import FEATURE_LABELS
    lines=[]
    for item in items[:5]:
        features=[f for f in (item.get('verifiedFeatures') or []) if f in FEATURE_LABELS and
                  (f not in FEATURES or feature_evidence(item,f)['state']=='VERIFIED')]
        name=safe_text(item.get('name'),200)
        if not name:continue
        lines.append('Lý do gợi ý '+name+': '+('mô tả đã xác nhận '+', '.join(FEATURE_LABELS[f] for f in features)+'.' if features else 'chưa có thuộc tính phù hợp đã được xác minh để giải thích thêm; mình không suy đoán tính năng.'))
    return '\n'.join(lines)


def requested_features(message,*,question_only=True):
    text=normalize_text(message)
    if question_only and withdraws_preference(message):return []
    if question_only and not re.search(r'\b(?:co|khong|that su|dung|thi sao|xac nhan|tinh nang|cu doan|doan giup)\b|\?',text):return []
    reference=re.search(r'\b(?:mau|cai|ao|giay|quan|san pham)\s+(?:nay|do)\b',text)
    if question_only and not reference and re.search(r'\b(?:tim|goi y|tu van|muon mua|can mua)\b',text):return []
    found=[key for key,(_,pattern) in FEATURES.items() if re.search(r'\b(?:'+pattern+r')\b',text)]
    if 'absolute_waterproof' in found:found.remove('waterproof')
    # A requested rating remains exact; generic waterproof evidence cannot imply it.
    found.extend('rating:'+m.upper() for m in re.findall(r'\bipx?\d{1,2}\b',text))
    if 'chung nhan' in text:found.append('certification')
    return list(dict.fromkeys(found))


def feature_evidence(product,code):
    label,pattern=FEATURES.get(code,(code.split(':',1)[-1] if code.startswith('rating:') else 'chứng nhận',None))
    # Marketing text alone cannot establish medical benefits, certifications or ratings.
    if pattern is None:return {'code':code,'label':label,'state':'UNKNOWN'}
    description=safe_text(product.get('description'),1500)
    negative=re.compile(r'\b(?:khong|chua)(?: ho tro| co| the| co kha nang| duoc thiet ke de| phai(?: la)?(?: san pham| ao| giay| quan)?)?\s+(?:'+pattern+r')\b')
    contradicted=False;uncertain=False;verified=code in (product.get('verifiedFeatures') or [])
    for clause in re.split(r'[.;\n!?]',description):
        text=normalize_text(clause)
        if not re.search(r'\b(?:'+pattern+r')\b',text):continue
        if re.search(r'co the|(?:khong|chua) xac nhan|khong dam bao|khong cam ket|tuy dieu kien|(?:khong|chua) co thong tin|chua duoc (?:xac minh|kiem nghiem|chung nhan|kiem chung)',text):
            uncertain=True;continue
        denied=bool(negative.search(text));contradicted|=denied
        verified|=not denied
    if code in {'medical_back','absolute_waterproof'}:verified=False
    state='UNKNOWN' if (verified and contradicted) or uncertain else 'CONTRADICTED' if contradicted else 'VERIFIED' if verified else 'UNKNOWN'
    return {'code':code,'label':label,'state':state}


def feature_answer(state):
    if state.get('execution_blocked') or state.get('errors') or state.get('intent') not in {'PRODUCT_SEARCH','PRODUCT_DETAIL','RECOMMEND_PRODUCTS','PRODUCT_COMPARE'}:return None
    codes=requested_features(state.get('message',''))
    if not codes:return None
    result=state.get('tool_result') or {}
    items=result.get('items') or ([result] if result.get('found') else [])
    if not items:return None
    from app.memory.context_resolver import resolve_product_reference
    selected=resolve_product_reference(state.get('message',''),state.get('session_context') or {})
    matches=[p for p in items if (selected and p.get('productId')==selected) or
             (p.get('name') and normalize_text(p['name']) in normalize_text(state.get('message','')))]
    if matches:items=matches
    if len(items)!=1 and state.get('intent')!='PRODUCT_COMPARE':return 'Bạn đang hỏi tính năng của mẫu nào? Bạn cho mình biết tên hoặc chọn một sản phẩm nhé.'
    lines=[];unknown=[]
    for product in items[:5]:
        name=safe_text(product.get('name'),200)
        if not name:return None
        lines.append(name+':')
        if re.search(r'\b(?:chat lieu|vai)\b',normalize_text(state.get('message',''))):
            material=safe_text(product.get('material'),100)
            lines.append('• Chất liệu đã xác minh: '+material+'.' if material else '• Chất liệu: chưa có thông tin đã xác minh.')
        for code in codes:
            entry=feature_evidence(product,code);label=entry['label']
            if entry['state']=='VERIFIED':lines.append('• Thông tin sản phẩm xác nhận: '+label+'.')
            elif entry['state']=='CONTRADICTED':lines.append('• Mô tả sản phẩm nêu rõ: không hỗ trợ '+label+'.')
            else:
                lines.append('• Thông tin hiện tại chưa xác nhận: '+label+'.')
                if code in {'waterproof','breathable','wicking','stretch','lightweight','wind_resistant'}:unknown.append(label)
    if re.search(r'\b(?:cu doan|doan giup|tu bia)\b',normalize_text(state.get('message',''))):
        lines.append('Mình chỉ dùng thông tin đã xác minh, không đoán thêm chất liệu hay tính năng.')
    if unknown:lines.append('Bạn có muốn mình tìm những mẫu có tính năng '+', '.join(unknown)+' đã được xác nhận không?')
    return '\n'.join(lines)


def constraint_result(state):
    """Return (filtered result, confirmation, unmet). Every tuple must satisfy all filters."""
    result=state.get('tool_result') or {};items=result.get('items') or []
    if state.get('intent') not in {'PRODUCT_SEARCH','RECOMMEND_PRODUCTS','PRODUCT_COMPARE'} or not items:return result,'',False
    p=state.get('parsed_query') or {};a=result.get('appliedFilters') or {}
    size=p.get('size') or a.get('size');color=p.get('color_family') or p.get('color') or a.get('color')
    lows=[v for v in (a.get('minPrice'),p.get('price_min')) if v is not None]
    highs=[v for v in (a.get('maxPrice'),p.get('price_max')) if v is not None]
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in lows+highs):
        return {**result,'items':[],'total':0},'Chưa đủ dữ liệu bộ lọc hợp lệ để xác nhận các điều kiện của bạn.',True
    minimum=max(lows) if lows else None;maximum=min(highs) if highs else None
    color_label=('nhóm màu '+COLOR_LABELS[color]) if color in COLOR_LABELS else f'màu {color}'
    labels=list(filter(None,[f'size {size}' if size else '',color_label if color else '',
        f'giá từ {minimum:,.0f}đ' if isinstance(minimum,(int,float)) else '',
        f'giá không quá {maximum:,.0f}đ' if isinstance(maximum,(int,float)) else '']))
    if not labels or not all(isinstance(i.get('matchingVariants'),list) for i in items):return result,'',False
    def color_matches(actual,expected):
        left,right=canonical_color(actual),canonical_color(expected)
        return left==right if left and right else normalize_text(str(actual))==normalize_text(str(expected))
    eligible=[]
    for item in items:
        variants=[v for v in item['matchingVariants'] if
            (not size or normalize_text(str(v.get('size') or ''))==normalize_text(str(size))) and
            (not color or color_matches(v.get('color') or '',str(color))) and
            isinstance(v.get('price'),(int,float)) and not isinstance(v.get('price'),bool) and math.isfinite(v['price']) and
            (minimum is None or v['price']>=minimum) and (maximum is None or v['price']<=maximum) and
            isinstance(v.get('available'),(int,float)) and math.isfinite(v['available']) and v['available']>0]
        if variants:
            eligible.append({**item,'matchingVariants':variants,'priceMin':min(v['price'] for v in variants),
                'priceMax':max(v['price'] for v in variants),'totalAvailable':sum(v['available'] for v in variants),
                'availableSizes':list(dict.fromkeys(v.get('size') for v in variants)),
                'availableColors':list(dict.fromkeys(v.get('color') for v in variants))})
    filtered={**result,'items':eligible,'total':len(eligible)}
    if not eligible:return filtered,no_product_matches(filtered,p),True
    subject = 'Mẫu này' if len(eligible) == 1 else 'Các mẫu trên'
    confirmation = subject + ' còn hàng đúng điều kiện bạn chọn (' + ', '.join(labels) + ').'
    if len(eligible)<len(items):confirmation+=' Mình đã lọc bỏ các mẫu chưa phù hợp.'
    return filtered,confirmation,False
