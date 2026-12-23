"""Frozen-corpus fixture backend and independent exact-fact QA helpers.

The lexical backend is a test surrogate, NOT PostgreSQL or live latency evidence.
"""
import copy,json,re,unicodedata
from pathlib import Path
import httpx


def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD',str(text).casefold()) if unicodedata.category(c)!='Mn').replace('đ','d')


def eligible(doc,filters):
    if doc.get('status')!='ACTIVE':return False
    if filters.get('material') and filters['material'] not in str(doc.get('attributes',{}).get('material','')):return False
    if filters.get('unsupported_feature'):return False
    return any(v.get('status')=='ACTIVE' and v.get('availableQuantity',0)>0
       and (not filters.get('size') or v.get('size')==filters['size'])
       and (not filters.get('color') or v.get('color')==filters['color'])
       and (filters.get('minPrice') is None or v['price']>=filters['minPrice'])
       and (filters.get('maxPrice') is None or v['price']<=filters['maxPrice']) for v in doc.get('variants',[]))


class FixtureBackend:
    def __init__(self,documents,keyword_query):
        self.documents={d['productId']:copy.deepcopy(d) for d in documents}
        self.keyword_query=keyword_query
        self.calls=[]

    def transport(self):return httpx.MockTransport(self.handle)

    async def handle(self,request):
        if request.url.host not in {'localhost','127.0.0.1'} or request.url.port not in {8090,8092}:
            raise AssertionError('Fixture rejected non-local destination')
        path=request.url.path;self.calls.append((request.url.port,path))
        if path.endswith('/index-documents'):
            ids=json.loads(request.content)['productIds']
            return httpx.Response(200,json=[copy.deepcopy(self.documents[i]) for i in dict.fromkeys(ids) if i in self.documents])
        if path.endswith('/index-document'):
            pid=path.split('/')[-2]
            return httpx.Response(200,json=copy.deepcopy(self.documents[pid])) if pid in self.documents else httpx.Response(404)
        if path=='/internal/v1/search':
            body=json.loads(request.content);filters=body.get('filters',{})
            # Accent-sensitive lexical AND candidates approximate only the FTS
            # boundary for deterministic QA; they are never live Search scores.
            tokens=re.findall(r'\w+',self.keyword_query(body['query']).casefold())
            ranked=[]
            for doc in self.documents.values():
                if doc['status']!='ACTIVE':continue
                if filters.get('brandSlug') and doc.get('brandSlug')!=filters['brandSlug']:continue
                if filters.get('productType') and doc.get('productType')!=filters['productType']:continue
                if filters.get('sportType') and filters['sportType'] not in doc.get('sportCodes',[]):continue
                if filters.get('gender') and doc.get('gender') not in {filters['gender'],'UNISEX'}:continue
                variants=[v for v in doc['variants'] if v['status']=='ACTIVE'
                    and (not filters.get('inStockOnly',True) or v['availableQuantity']>0)
                    and (not filters.get('size') or v['size']==filters['size'])
                    and (not filters.get('color') or v.get('colorFamily')==filters['color'] or v['color']==filters['color'])
                    and (filters.get('minPrice') is None or v['price']>=filters['minPrice'])
                    and (filters.get('maxPrice') is None or v['price']<=filters['maxPrice'])]
                if not variants:continue
                text=' '.join(str(doc.get(k) or '') for k in ('name','description','category','brand'))+' '+json.dumps(doc['attributes'],ensure_ascii=False)
                words=re.findall(r'\w+',text.casefold())
                if tokens and all(t in words for t in tokens):
                    score=sum(doc['name'].casefold().count(t)*3+words.count(t) for t in tokens)
                    ranked.append((score,doc['productId']))
            ranked.sort(key=lambda p:(-p[0],p[1]))
            page=body.get('page',1);limit=body.get('limit',20)
            selected=ranked[(page-1)*limit:page*limit]
            return httpx.Response(200,json={'items':[{'productId':pid,'fusionScore':score} for score,pid in selected],
                'total':len(ranked),'searchMode':'KEYWORD','processingTimeMs':0,'cacheHit':False,'parsedQuery':{}})
        if path.startswith('/api/v1/products/'):
            return httpx.Response(200,json={'data':{'relatedProducts':[]}})
        raise AssertionError('Unapproved fixture endpoint')


def task_judgment(case,state,documents):
    result=state.get('tool_result') or {}
    ranked=list(dict.fromkeys(i['productId'] for i in result.get('items',[])))
    if result.get('found') and result.get('productId'):ranked=[result['productId']]
    expected=set(case['eligible_relevance']);returned=set(ranked)
    violations=[pid for pid in ranked if pid not in documents or not eligible(documents[pid],case['filters'])]
    success=returned==expected and not state.get('errors') and not violations
    outcome=case.get('expected_outcome')
    if case['group']=='comparison':
        success=success and result.get('comparisonStatus')==outcome
    if case['group']=='direct':success=not ranked and bool(re.search(r'chào|hello',state.get('reply',''),re.I))
    return {'ranked':ranked,'task_success':bool(success),'filter_violations':violations,
            'comparison_status':result.get('comparisonStatus'),'clarification':bool(result.get('clarification'))}
