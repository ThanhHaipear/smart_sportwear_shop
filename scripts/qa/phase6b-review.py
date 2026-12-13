"""Technical evidence review, not an independent human sign-off or label edit."""
import csv,hashlib,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
from app.config.settings import settings
settings.RETRIEVAL_INTELLIGENCE_ENABLED=True
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.understanding import search_text
from app.retrieval.product.facts import matches,evidence
from app.graph.nodes.intent_router import detect_intent
path=ROOT/'services/search-service/evaluation/phase6'
cases=sum([json.loads((path/name).read_text(encoding='utf-8'))['cases'] for name in ('development.json','held-out.json')],[])
docs={d['productId']:d for d in json.loads((ROOT/'services/search-service/evaluation/phase3/corpus.json').read_text(encoding='utf-8'))}
priority={'p6-020','p6-028','p6-046','p6-056','p6-060','p6-065','p6-066','p6-108'}
rows=[]
for case in cases:
    if case['id'] not in priority:continue
    parsed=parse_query(case['question'])
    rows.append({'id':case['id'],'split':case['split'],'question':case['question'],
      'proposed_labels_unchanged':True,'semantic_relevance':case['semantic_relevance'],'eligible_relevance':case['eligible_relevance'],
      'evidence':case['evidence'],'parsed':vars(parsed),'candidate_text':search_text(parsed),'intent':detect_intent(case['question']),
      'predicate_matches_expected':{pid:matches(docs[pid],parsed) for pid in case['eligible_relevance']},
      'verified_features':{pid:evidence(docs[pid]) for pid in case['eligible_relevance']},
      'reviewer_type':'agent_technical_review_not_independent','independent_decision':'pending'})
report={'version':'6B-review-proposals-v1','frozen_labels_modified':False,'independent_human_review_complete':False,
 'corrected_label_version':None,'rows':rows,
 'rescoring_policy':'Until a signed independent label version exists, any scores use the unchanged developer proposals equally for baseline and enhanced; never relabel to pass a gate.',
 'worksheet':'services/search-service/evaluation/phase6/independent-review.csv'}
(ROOT/'tmp/phase6b/review-proposals-v1.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
preserve={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [ROOT/'docs/retrieval-phase6-report.json',ROOT/'tmp/phase6/fixture-evaluation-final.json',path/'development.json',path/'held-out.json',path/'independent-review.csv']}
(ROOT/'tmp/phase6b/preserved.json').write_text(json.dumps(preserve,indent=2),encoding='utf-8')
print(json.dumps([{'id':r['id'],'intent':r['intent'],'candidate_text':r['candidate_text'],'predicates':r['predicate_matches_expected'],
                  'size':r['parsed']['size'],'min':r['parsed']['price_min'],'max':r['parsed']['price_max']} for r in rows],ensure_ascii=True))
