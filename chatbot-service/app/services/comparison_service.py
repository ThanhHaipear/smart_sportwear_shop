"""Resolve separate references concurrently; hydrate one deduplicated batch."""
import asyncio,re
from dataclasses import replace
from app.clients import catalog_api_client
from app.retrieval.product.parser.query_parser import normalize_text,parse_query
from app.services.product_search_service import intelligent_candidates,verified_item


def references(message,context=None):
    from app.services.shopping_clarification import shortlist_preference
    if shortlist_preference(message,context or {}):
        return [p['name'] for p in context['last_products_summary']]
    quoted=re.findall(r'["“]([^"”]+)["”]',message)
    if len(quoted)>=2:return quoted if len(quoted)<=3 else []
    text=re.sub(r'^.*?\b(?:so sánh|so sanh|compare)\s*','',message,flags=re.I)
    # Keep decimal/model versions and the abbreviation vs. inside the clause.
    text=re.split(r'(?<!\bvs)\.(?=\s)|[!?;\n]',text,maxsplit=1,flags=re.I)[0]
    # Advice/criteria after the names are not additional product references.
    text=re.split(r'[,;:]\s*(?:(?:mình|minh|tôi|toi|em|bạn|ban)\s+)?(?:nên|nen|ưu tiên|uu tien|công dụng|cong dung|giá|gia|loại nào|loai nao|mẫu nào|mau nao)',text,maxsplit=1,flags=re.I)[0]
    text=re.split(r'\s+(?:(?:mình|minh|tôi|toi)\s+)?(?:nên chọn|nen chon|cái nào|cai nao)\b',text,maxsplit=1,flags=re.I)[0]
    parts=re.split(r'\s+(?:so với|so voi|với|voi|và|va|vs\.?)\s+',text,flags=re.I)
    if len(parts)>=2:return [p.strip(' ?!.') for p in parts] if len(parts)<=3 else []
    summaries=(context or {}).get('last_products_summary') or []
    if re.search(r'\b(?:hai|2|mau nao|cai nao)\b',normalize_text(message)) and len(summaries)==2:
        return [p['name'] for p in summaries]
    return []


async def compare_shortlist(shortlist_ids, variant_filters=None):
    """Refresh the already-resolved comparison directly from Catalog."""
    product_ids = list(dict.fromkeys(shortlist_ids))
    documents = await catalog_api_client.get_index_documents(product_ids)
    by_id = {str(document['productId']): document for document in documents}
    parsed = replace(parse_query(''), **(variant_filters or {}))
    items = [item.model_dump() for product_id in product_ids if product_id in by_id
             and (item := verified_item(by_id[product_id], parsed)) is not None]
    complete = len(items) == len(product_ids)
    clarification = None if complete else 'Mình chưa xác nhận đủ các mẫu vừa xem còn biến thể phù hợp. Bạn muốn xem mẫu còn phù hợp hay tìm thêm lựa chọn?'
    return {'items': items, 'comparisonStatus': 'complete' if complete else 'partial' if items else 'clarify',
            'missingReferences': [], 'ambiguousReferences': [], 'clarification': clarification}


async def compare(message,context=None,*,shortlist_ids=None,variant_filters=None,product_references=None):
    if shortlist_ids:
        return await compare_shortlist(shortlist_ids, variant_filters)
    refs=product_references or references(message,context)
    if len(refs)<2:return {'items':[],'comparisonStatus':'clarify','clarification':'Bạn muốn so sánh những mẫu nào? Hãy cho biết 2 hoặc 3 tên mẫu riêng biệt.','missingReferences':[]}
    constraints=[parse_query(ref) for ref in refs]
    if any(0<sum(getattr(p,field) is not None for p in constraints)<len(refs) for field in ('size','price_min','price_max')):
        return {'items':[],'comparisonStatus':'clarify','clarification':'Điều kiện size/giá áp dụng cho mẫu nào hay cho tất cả các mẫu?','missingReferences':[]}
    semaphore=asyncio.Semaphore(2)
    async def resolve(ref):
        async with semaphore:return await intelligent_candidates(ref,10)
    candidates=await asyncio.gather(*(resolve(ref) for ref in refs),return_exceptions=True)
    if any(isinstance(value,Exception) for value in candidates):
        return {'items':[],'comparisonStatus':'unavailable','error':'dependency_unavailable',
                'clarification':'Mình chưa kết nối được dữ liệu sản phẩm để so sánh. Bạn thử lại sau nhé.','missingReferences':[]}
    ids=list(dict.fromkeys(pid for value in candidates if not isinstance(value,Exception) for pid in value[0]))
    documents=await catalog_api_client.get_index_documents(ids)
    by_id={str(d['productId']):d for d in documents}
    items=[];missing=[];ambiguous=[]
    for ref,value in zip(refs,candidates):
        if isinstance(value,Exception):
            missing.append(ref);continue
        pids,parsed=value
        eligible=[item for pid in pids if pid in by_id and (item:=verified_item(by_id[pid],parsed)) is not None]
        if len(eligible)>1:
            ambiguous.append({'reference':ref,'candidates':[i.name for i in eligible[:3]]});continue
        if not eligible:missing.append(ref)
        elif eligible[0].productId not in {i['productId'] for i in items}:items.append(eligible[0].model_dump())
    complete=len(items)==len(refs) and not missing and not ambiguous
    clarification=None if complete else 'Chưa xác định đủ các mẫu riêng biệt. Bạn hãy làm rõ: '+', '.join(missing or [a['reference'] for a in ambiguous] or refs)
    return {'items':items,'comparisonStatus':'complete' if complete else 'partial' if items else 'clarify',
            'missingReferences':missing,'ambiguousReferences':ambiguous,'clarification':clarification}
