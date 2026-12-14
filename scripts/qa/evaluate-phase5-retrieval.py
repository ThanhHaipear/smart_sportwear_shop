"""Actual retrieval K=10, separated reviewed semantic/eligible qrels; no LLM."""
import argparse,asyncio,importlib.util,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
from app.config.settings import settings


async def main(args):
    settings.RETRIEVAL_INTELLIGENCE_ENABLED=args.enhanced;settings.LLM_EXTERNAL_ENABLED=False
    from app.services.product_search_service import search
    from app.clients.retrieval_http import close_clients
    rows=[]
    try:
        cases=json.loads((ROOT/'services/search-service/evaluation/phase5/dataset.json').read_text(encoding='utf-8'))['cases']
        if args.original_review:
            bundle=json.loads((ROOT/'services/search-service/evaluation/phase3/queries.json').read_text(encoding='utf-8'))
            cases=[]
            for q in bundle['queries']:
                if q.get('evaluation_scope','retrieval')!='retrieval' or q['id']=='gym':continue
                labels=dict(q['relevant'])
                if q['id']=='soft_shoes':labels.pop('36f7387d-1f6e-42cb-b284-0dd6cf6d04b5',None)
                cases.append({'id':q['id'],'split':'original_reviewed','question':q['query'],'kind':'search',
                              'eligible_relevance':labels,'semantic_relevance':dict(q['relevant'])})
        for case in cases:
            if case['kind'] in {'comparison','partial_comparison'}:continue
            result=await search(case['question'],limit=10)
            rows.append({'id':case['id'],'split':case['split'],'relevant':case['eligible_relevance'],
                         'semantic_relevance':case['semantic_relevance'],'ranked':[i.productId for i in result.items],
                         'items':[i.model_dump() for i in result.items]})
    finally:await close_clients()
    spec=importlib.util.spec_from_file_location('quality',ROOT/'services/search-service/scripts/evaluate_text_embeddings.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    splits=('original_reviewed',) if args.original_review else ('development','held_out')
    report={'enhanced':args.enhanced,'cloud_llm_calls':0,'limit':10,'rows':rows,
      'scores':{split:{**m.quality([r for r in rows if r['split']==split]),
                      'recall@5':m.quality([r for r in rows if r['split']==split],5)['recall@5']} for split in splits},
      'review_note':'Original review excludes unresolved gym suitability, removes unsupported Coral cushioning label, and excludes supplied-context cases; labels still need independent review.' if args.original_review else None,
      'note':'Ranked after structured filters against fresh Catalog. Empty eligibility labels are not raw semantic no-match labels.'}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'enhanced':args.enhanced,'scores':report['scores']}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--enhanced',action='store_true');p.add_argument('--output',type=Path,required=True);p.add_argument('--original-review',action='store_true')
    asyncio.run(main(p.parse_args()))
