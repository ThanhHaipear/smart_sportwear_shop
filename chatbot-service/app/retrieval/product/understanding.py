"""Deterministic query understanding. No catalog name cache, model or API calls."""
import re
import unicodedata
from dataclasses import replace
from app.retrieval.product.parser.query_parser import (
    normalize_text, normalize_color_text, _without_terms, _first, COLORS, GENDERS, MAX_RE, MIN_RE, RANGE_RE, SIZE_RE,
)

MATERIALS={'cotton':'COTTON','polyester':'POLYESTER','nylon':'NYLON','elastane':'ELASTANE','spandex':'ELASTANE'}
FEATURES={
 'breathable':('thoang khi',), 'wicking':('tham hut mo hoi','hut mo hoi'),
 'lightweight':('lightweight',), 'cushioned':('dem em',), 'stretch':('co gian',),
 'wind_resistant':('can gio',), 'long_sleeve':('dai tay',),
 'warmth':('giu am','giu nhiet','giu nhiet','am ap'),
}
_ENGLISH_COLORS={'blue','navy','green','black','white','red','pink','yellow','gray','grey','brown','orange','purple','violet','beige'}
_GENERIC=set('ao quan giay mau color shirt shoes shorts chay bo the thao nike adidas puma size tim toi muon xem shop co khong va voi duoi tren'.split())
_REQUEST_OPENING = re.compile(
    r"^(?:(?:(?:mình|minh|tôi|toi|em)\s+(?:muốn|muon)\s+)?"
    r"(?:tìm kiếm|tim kiem|tìm|tim|kiếm|kiem|gợi ý|goi y|mua)"
    r"(?:\s+(?:cho|giúp|giup))?(?:\s+(?:mình|minh|tôi|toi|em))?"
    r"|cho\s+(?:mình|minh|tôi|toi|em)(?:\s+xem)?)\s+",
    re.I,
)
_QUANTITY_BEFORE_PRODUCT = re.compile(
    r"^(?:vài|vai|mấy|may|một số|mot so)\s+(?:(?:đôi|doi|chiếc|chiec|cái|cai|mẫu|mau)\s+)?"
    r"(?=(?:giày|giay|dép|dep|áo|ao|quần|quan|phụ kiện|phu kien)\b)",
    re.I,
)
_VIETNAMESE_FOOTBALL = re.compile(r"\b(?:đá (?:banh|bóng)|da (?:banh|bong)|bong da)\b", re.I)
_AVAILABLE_STOCK = re.compile(r"\b(?:(?:còn|con|có|co|sẵn|san) (?:hàng|hang)|(?:còn|con|có|co) (?:sẵn|san)|in stock)\b", re.I)


def asks_for_available_stock(text: str) -> bool:
    return bool(_AVAILABLE_STOCK.search(unicodedata.normalize('NFC', text)))


def shopping_content(text):
    """Remove reviewed request wording without folding nhé into the feature nhẹ."""
    text=unicodedata.normalize('NFC',text)
    # Keep punctuation inside names (e.g. version 2.0), while removing separators.
    text = ' '.join(re.sub(r'[,;:!?]+', ' ', text).split()).strip(' .')
    # Conversational topic switches are not product-name tokens. Only strip
    # anchored request phrases; preserve names and negative constraints.
    text=re.sub(r'^(?:thôi|thoi)(?:\s*[.—–-]\s*|\s+)(?=(?:tìm|tim|cho|mình|minh|tôi|toi|xem|đổi|doi)\b)','',text,flags=re.I)
    text=re.sub(r'(?<!\w)(?:nhé|ạ|nha|cần)(?!\w)',' ',text,flags=re.I)
    text=_without_terms(text,['minh la','toi la','em la','minh can','toi can','em can',
        'va giai thich dua tren mo ta','giai thich dua tren mo ta'])
    text = ' '.join(text.split()).strip(' .')
    text, opening_removed = _REQUEST_OPENING.subn('', text, count=1)
    text = _QUANTITY_BEFORE_PRODUCT.sub('', text, count=1)
    if opening_removed:
        text = re.sub(r'\s+(?:đi|di)$', '', text, flags=re.I)
    text = _VIETNAMESE_FOOTBALL.sub('bóng đá', text)
    # Search already checks fresh stock on the matching Catalog variant. Stock
    # qualifiers should therefore never become mandatory product-name tokens.
    if not re.search(r'\b(?:(?:khong|chua) (?:co|con|san) (?:hang|san)|not in stock)\b', normalize_text(text)):
        text = ' '.join(_AVAILABLE_STOCK.sub(' ', text).split()) or text
    return 'giày bóng đá' if normalize_text(text) == 'giay bong da' else text


def enhance(parsed, overrides=None):
    raw=unicodedata.normalize('NFC',parsed.raw);folded=normalize_text(raw)
    sport=parsed.sport_type_hint
    surface=parsed.surface
    if re.search(r'\btrong nha\b',folded) and (sport=='bóng đá' or 'futsal' in folded):surface='IC'
    protected=set()
    words=re.findall(r'[\w-]+',raw)
    for index,word in enumerate(words):
        if word.casefold() not in _ENGLISH_COLORS:continue
        before=words[index-1].casefold() if index else ''
        after=words[index+1].casefold() if index+1<len(words) else ''
        if normalize_text(before) in {'mau','color'}:continue
        if any(w.isascii() and w.isalpha() and normalize_text(w) not in _GENERIC|_ENGLISH_COLORS
               for w in (before,after) if w):protected.add(word.casefold())
    # mẫu (model) and màu (color) collapse to the same ASCII spelling.
    # Preserve the known accented distinction before recognizing a color facet.
    color_text=normalize_color_text(raw)
    explicit=re.search(r'\b(?:mau|color)\s+(?!nao\b|nay\b|gi\b)([\w ]+)',color_text)
    explicit_unknown=False
    if explicit:
        from app.retrieval.product.facts import COLORS as taxonomy
        prefixes=sorted(((normalize_text(alias),code) for code,aliases in taxonomy.items() for alias in aliases),key=lambda pair:len(pair[0]),reverse=True)
        match=next(((alias,code) for alias,code in prefixes if re.match(rf'^{re.escape(alias)}\b',explicit[1])),None)
        family,term=(match[1],match[0]) if match else (None,None)
        explicit_unknown=match is None
    else:family,term=parsed.color_family,None
    if not explicit and any(re.search(rf'\b{re.escape(p)}\b',folded) for p in protected):
        # Re-run color recognition with identity tokens masked, so another
        # explicit Vietnamese color remains effective.
        masked=color_text
        for p in protected:masked=re.sub(rf'\b{re.escape(p)}\b',' ',masked)
        family,term=_first(masked,COLORS)
    if not explicit and 'tím' in raw.casefold().split():family,term='PURPLE','tim'
    if not explicit and 'đỏ' in raw.casefold().split():family,term='RED','do'
    remove=[]
    price_min,price_max=parsed.price_min,parsed.price_max
    number=r'\d+tr\d+|(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)(?:\s*(?:trieu|nghin|ngan|tr|k))?'
    def money(value,borrowed=''):
        value=value.strip().replace(' ','')
        mixed=re.fullmatch(r'(\d+)tr(\d+)',value)
        if mixed:return float(mixed[1]+'.'+mixed[2])*1e6
        suffix=re.search(r'(trieu|nghin|ngan|tr|k)$',value)
        unit=suffix[0] if suffix else borrowed
        digits=value[:suffix.start()] if suffix else value
        digits=re.sub(r'[.,]','',digits) if re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+',digits) else digits.replace(',','.')
        return float(digits)*({'trieu':1e6,'tr':1e6,'nghin':1e3,'ngan':1e3,'k':1e3}.get(unit,1))
    range_value=re.search(rf'\btu\s+({number})\s+(?:den|toi|-)\s+({number})\b',folded)
    if range_value:
        suffix=re.search(r'(trieu|nghin|ngan|tr|k)$',range_value[2])
        price_min=money(range_value[1],suffix[0] if suffix else '');price_max=money(range_value[2]);remove.append(range_value[0])
    else:
        for pattern,field in ((rf'\b(?:duoi|khong qua|toi da|max)\s+({number})(?:\s*(?:dong|vnd|d))?\b','max'),(rf'\b(?:tren|toi thieu|min)\s+({number})(?:\s*(?:dong|vnd|d))?\b','min')):
            match=re.search(pattern,folded)
            if match:
                if field=='max':price_max=money(match[1])
                else:price_min=money(match[1])
                remove.append(match[0])
    for expression in (RANGE_RE,MAX_RE,MIN_RE):
        remove.extend(m.group(0) for m in expression.finditer(folded))
    remove.extend(normalize_text(match.group(0)) for match in SIZE_RE.finditer(raw))
    if not explicit:
        # Price connectors (đến -> den) are not black color requirements.
        # Recognize colors only in the text left after complete numeric facets.
        color_text=_without_terms(raw,remove)
        masked=normalize_color_text(color_text)
        for token in protected:masked=re.sub(rf'\b{re.escape(token)}\b',' ',masked)
        family,term=_first(masked,COLORS)
        if 'tím' in color_text.casefold().split():family,term='PURPLE','tim'
        if 'đỏ' in color_text.casefold().split():family,term='RED','do'
    _,gender_term=_first(folded,GENDERS)
    if gender_term:remove.append(gender_term)
    if family:
        color_term=term or _first(explicit.group(1) if explicit else folded,COLORS)[1]
        if color_term and color_term not in protected:remove.extend([color_term,'mau '+color_term,'color '+color_term])
        elif color_term and explicit:remove.extend(['mau '+color_term,'color '+color_term])
    excluded=[]
    for aliases,value in COLORS:
        for alias in aliases:
            if re.search(rf'\b(?:khong|tru|ngoai tru)\s+(?:mau\s+)?{re.escape(alias)}\b',folded):
                excluded.append(value);remove.extend(['khong mau '+alias,'khong '+alias,'tru '+alias,'ngoai tru '+alias])
                if value==family:family=None
    excluded_brands=[];brand=parsed.brand
    if brand and re.search(rf'\b(?:khong|tru)\s+{re.escape(normalize_text(brand))}\b',folded):
        excluded_brands=[brand];remove.extend(['khong '+normalize_text(brand),'tru '+normalize_text(brand)]);brand=None
    material=next((value for alias,value in MATERIALS.items() if re.search(rf'\b{alias}\b',folded)),None)
    fit_match=re.search(r'\b(?:fit|phom)\s+(regular|athletic|fitted|relaxed|tapered|compression|slim)\b',folded)
    fit=fit_match[1].upper() if fit_match else None
    if fit_match:remove.append(fit_match[0])
    if material:
        remove.extend(alias for alias,value in MATERIALS.items() if value==material)
        remove.extend(['chat lieu','vai'])
    features=[key for key,terms in FEATURES.items() if any(re.search(rf'\b{t}\b',folded) for t in terms)]
    if 'nhẹ' in raw.casefold() or re.search(r'\b(?:ao|quan|giay) nhe\b',folded):features.append('lightweight')
    if re.search(r'\b(?:troi nong|mua he)\b',folded):features.append('breathable')
    if re.search(r'\b(?:khong co tay|khong tay|sat nach)\b',folded):features.append('sleeveless')
    if re.search(r'\bkhong (?:phai )?(?:ao )?tank\b',folded):features.append('not_sleeveless')
    unsupported=[]
    if overrides and overrides.get('minPrice') is not None:price_min=overrides['minPrice']
    if overrides and overrides.get('maxPrice') is not None:price_max=overrides['maxPrice']
    if explicit_unknown:unsupported.append('Cần làm rõ màu được yêu cầu')
    if price_min is not None and price_max is not None and price_min>price_max:
        unsupported.append('Khoảng giá tối thiểu lớn hơn tối đa')
    # Do not reinterpret unknown negations as positive keyword matches.
    if 'khong' in folded.split() and not (excluded or excluded_brands or 'sleeveless' in features or 'not_sleeveless' in features
        or re.search(r'\b(?:co|con)\b.*\bkhong\s*[?!.]*$',folded) or 'khong qua' in folded):
        unsupported.append('Cần làm rõ điều kiện phủ định')
    text=_without_terms(raw,remove)
    if overrides and overrides.get('color') is not None:family=overrides['color']
    return replace(parsed,raw=raw,semantic_text=text,keyword=normalize_text(text),color=family,color_family=family,brand=brand,
        price_min=price_min,price_max=price_max,sport_type_hint=sport,surface=surface,
        material=material,fit=fit,required_features=list(dict.fromkeys(features)),excluded_colors=list(dict.fromkeys(excluded)),
        excluded_brands=excluded_brands,unsupported_constraints=unsupported)


def search_text(parsed):
    text=shopping_content(parsed.semantic_text)
    mapping={'sleeveless':'áo tank','long_sleeve':'dài tay','wind_resistant':'cản gió',
             'wicking':'thấm hút mồ hôi','breathable':'thoáng khí','cushioned':'êm','stretch':'co giãn','lightweight':'nhẹ','warmth':'giữ nhiệt'}
    # A verified feature query is a candidate generator. All original facets,
    # product identity and requested features are checked against fresh Catalog.
    if parsed.required_features:
        return next((mapping[f] for f in parsed.required_features if f in mapping),text)
    if parsed.surface=='IC':return 'futsal'
    text=_without_terms(text,['toi','minh','shop','tim','muon','mua','cho','giup','xem','goi y','tu van','co','khong','tot','phu hop','thoai mai','nao'])
    words=text.split()
    if normalize_text(text).startswith('binh nuoc'):
        tail=_without_terms(text,['binh nuoc','the thao'])
        text=tail if normalize_text(tail)!=normalize_text(text) and normalize_text(tail) not in {'binh nuoc','the thao'} else 'Bình nước'
    # Keep the existing aliases for reviewed category names. Search compares
    # folded text independently and can still prioritize the original spelling.
    aliases={'ao the thao':'áo thể thao','ao chay bo':'áo chạy bộ','giay chay bo':'giày chạy bộ','ao giu nhiet':'áo giữ nhiệt'}
    text=aliases.get(normalize_text(text),text)
    words=text.split()
    if len(words)==2 and normalize_text(words[0]) in {'ao','quan','giay'}:text=words[1]
    return ' '.join(text.split()) or parsed.raw
