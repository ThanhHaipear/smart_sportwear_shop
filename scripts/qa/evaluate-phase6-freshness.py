"""Isolated stale-index scenarios; no API/DB access and no invented live lag."""
import asyncio,copy,json,os,sys
from pathlib import Path
from unittest.mock import AsyncMock,patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
from app.config.settings import settings
from app.services import product_search_service as service
from app.retrieval.product.request_context import request_facts
from app.evaluation.phase6 import eligible


def doc(price=300000,size='L',stock=2,pid='p',status='ACTIVE'):
    return {'productId':pid,'status':status,'name':'Áo chạy bộ Aero Navy','category':'Áo thể thao','brand':'Nike',
       'description':'Áo chạy bộ thoáng khí.','attributes':{},'variants':[{'status':'ACTIVE','size':size,'color':'Đen',
        'colorFamily':None,'availableQuantity':stock,'price':price}]}


async def main():
    base='Áo Aero Navy size L dưới 400k'
    cases=[
      ('stale_price_high',doc(price=900000),doc(),base,{'size':'L','maxPrice':400000}),
      ('stale_size',doc(size='M'),doc(),base,{'size':'L','maxPrice':400000}),
      ('stale_stock_zero',doc(stock=0),doc(),'Áo Aero Navy',{}),
      ('missing_color_family',doc(),doc(),'Áo màu đen',{'color':'Đen'}),
      ('fresh_price_too_high',doc(price=200000),doc(price=900000),base,{'size':'L','maxPrice':400000}),
      ('fresh_stock_zero',doc(),doc(stock=0),'Áo Aero Navy',{}),
      ('split_variant',doc(),doc(price=900000),base,{'size':'L','maxPrice':400000}),
      ('missing_index_record',None,doc(),base,{'size':'L','maxPrice':400000}),
      ('stale_inactive_product',doc(status='INACTIVE'),doc(),base,{'size':'L','maxPrice':400000}),
      ('candidate_cap_80',doc(),doc(),'Áo size L dưới 400k',{'size':'L','maxPrice':400000}),
    ]
    rows=[]
    for name,index,current,question,filters in cases:
        current=copy.deepcopy(current)
        if name=='split_variant':current['variants'].append({'status':'ACTIVE','size':'M','color':'Đen','availableQuantity':5,'price':200000})
        for enhanced in (False,True):
            settings.RETRIEVAL_INTELLIGENCE_ENABLED=enhanced;settings.LLM_EXTERNAL_ENABLED=False
            calls=[]
            async def search(query,limit,filters):
                calls.append({'limit':limit,'filters':filters})
                if name=='candidate_cap_80':return {'items':[{'productId':str(i)} for i in range(min(limit,81))],'searchMode':'KEYWORD'}
                if index is None or index['status']!='ACTIVE':return {'items':[],'searchMode':'KEYWORD'}
                if filters.get('productType') or filters.get('sportType'):return {'items':[],'searchMode':'KEYWORD'}
                variants=[v for v in index['variants'] if v['status']=='ACTIVE'
                  and (not filters.get('size') or v['size']==filters['size'])
                  and (not filters.get('color') or v.get('colorFamily')==filters['color'] or v['color']==filters['color'])
                  and (not filters.get('inStockOnly',True) or v['availableQuantity']>0)
                  and (filters.get('maxPrice') is None or v['price']<=filters['maxPrice'])]
                return {'items':[{'productId':'p'}] if variants else [],'searchMode':'KEYWORD'}
            async def hydrate(ids):
                if name=='candidate_cap_80':return [doc(price=900000,pid=pid) for pid in ids]
                return [copy.deepcopy(current)] if 'p' in ids else []
            with patch.object(service.search_api_client,'search_products',search),patch.object(service.catalog_api_client,'get_index_documents',hydrate),patch.object(service.chat_history_repository,'save_retrieval_trace',new=AsyncMock()),request_facts(enhanced):
                result=await service.search(question)
            expected=eligible(current,filters);found=bool(result.items)
            rows.append({'scenario':name,'mode':'enhanced' if enhanced else 'baseline','eligible_in_fresh_catalog':expected,
              'found':found,'false_positive':found and not expected,'false_negative':expected and not found,'calls':calls})
    report={'status':'isolated_fixture_evaluated','live_requests':0,'database_writes':0,'live_sync_lag_ms':None,
      'rows':rows,'summary':{mode:{'scenarios':len([r for r in rows if r['mode']==mode]),
        'false_positives':sum(r['false_positive'] for r in rows if r['mode']==mode),
        'false_negatives':sum(r['false_negative'] for r in rows if r['mode']==mode)} for mode in ('baseline','enhanced')},
      'limits':['Missing/inactive Search records are not discoverable through the unchanged API.',
                'An eligible record beyond the bounded 80-candidate recovery window remains a false negative.',
                'Stale source fixtures are simulated states, not a measurement of real event delivery lag.']}
    (ROOT/'tmp/phase6/freshness.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report['summary']))
asyncio.run(main())
