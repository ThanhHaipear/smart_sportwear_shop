"""Shadow query-normalization study; reads Search only, no index/config changes."""
import argparse
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
import unicodedata

import httpx
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.retrieval.product.parser.query_parser import parse_query

spec=importlib.util.spec_from_file_location('embedding_metrics',ROOT/'services/search-service/scripts/evaluate_text_embeddings.py')
metrics=importlib.util.module_from_spec(spec);spec.loader.exec_module(metrics)


def candidate(query):
    # Facets remain the original supplied facets. This only experiments with text.
    value=unicodedata.normalize('NFC',parse_query(query).semantic_text)
    value=' '.join(value.split())
    words=value.split()
    if len(words)==2 and words[0].casefold() in {'áo','ao','giày','giay','quần','quan'}:
        value=words[1]
    return value or query


async def run(args):
    bundle=json.loads((ROOT/'services/search-service/evaluation/phase3/queries.json').read_text(encoding='utf-8'))
    token=os.environ.get('SEARCH_SERVICE_INTERNAL_TOKEN','')
    if not token:raise SystemExit('Search internal token unavailable')
    rows=[];modes=set();errors=[]
    async with httpx.AsyncClient(trust_env=False,timeout=30) as client:
        for q in bundle['queries']:
            if q.get('evaluation_scope','retrieval')!='retrieval':continue
            for variant,text in [('original',q['query']),('shadow_facet_text',candidate(q['query']))]:
                for filtered in (False,True):
                    response=await client.post('http://127.0.0.1:8090/internal/v1/search',
                        headers={'X-Internal-Service-Token':token},
                        json={'query':text,'limit':10,'filters':q['filters'] if filtered else {}})
                    if response.status_code!=200:
                        errors.append({'case':q['id'],'status':response.status_code});continue
                    body=response.json();modes.add(body['searchMode'])
                    rows.append({'id':q['id'],'variant':variant,'filtered':filtered,'group':q['group'],'query':text,
                                 'relevant':q['relevant'],'ranked':[i['productId'] for i in body['items']]})
    report={'status':'evaluated_shadow_normalization','requests':120,'errors':errors,'search_modes':sorted(modes),
      'active_query_logic_changed':False,'index_changed':False,'ground_truth_status':bundle['label_status'],
      'scores':{variant:{'raw':metrics.quality([r for r in rows if r['variant']==variant and not r['filtered']]),
                       'supplied_facets':metrics.quality([r for r in rows if r['variant']==variant and r['filtered']])}
                for variant in ('original','shadow_facet_text')},
      'label_review':[
        {'case':'soft_shoes','issue':'Coral Cloud description supports a light mesh upper, not cushioning; proposed removal of this qrel pending human review.'},
        {'case':'gym','issue':'Uni Motion tapered fit/material does not explicitly establish elasticity/gym suitability; relevance is uncertain.'},
        {'case':'hot','issue':'Hot-weather suitability inferred from breathability; mark graded relevance rather than a verified temperature claim.'},
        {'case':'no_price','issue':'No relevant products under the supplied budget, but Argentina is relevant to text alone. Do not reuse empty filtered qrels to score dense abstention.'},
        {'case':'black','issue':'Semantic bottle relevance and canonical BLACK facet eligibility differ because legacy colorFamily is missing.'}],
      'findings':[
        'simple PostgreSQL FTS preserves accents and conjunctively requires tokens; it does not stem Vietnamese or tolerate arbitrary spelling errors.',
        'The current <=2-word shortcut retains generic product nouns; áo Argentina/ao argentina can differ from Tìm áo Argentina.',
        'Full price and size text should not become mandatory keywords once corresponding structured facets are supplied.',
        'Query-side accent removal alone is incompatible with the existing accent-sensitive index; changing index normalization requires evaluation/migration approval.',
        'Negation needs explicit support: token removal or a semantic neighbor cannot establish sleeveless compliance.',
        'Synonyms require reviewed product facts and constraint preservation; no broad expansion or ranking-weight change was deployed.',
        'Canonical text indexes attributes, but missing classification and legacy color metadata remain separate data-quality issues.',
        'Hybrid retrieval remains disabled; this study measures keyword normalization only.'],
      'limitations':['Same provisional, partly non-exhaustive qrels; no final ground truth or held-out score.',
                     'Shadow normalization is an experiment, not a deployed fix or embedding improvement.',
                     'Facet-level qrels and text-only qrels need independent labeling before a production acceptance decision.'],
      'rows':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('status','requests','errors','scores')},ensure_ascii=True))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT/'tmp/phase4/retrieval-shadow.json')
    asyncio.run(run(p.parse_args()))
