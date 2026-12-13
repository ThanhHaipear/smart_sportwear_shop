"""Offline, read-only model comparison. Never modifies the active Search index."""
import argparse,hashlib,json,math,os,time,sys
from pathlib import Path

MODELS={
    'intfloat/multilingual-e5-small':{'dims':384,'reserve_gb':2.5,'prefix':True},
    'intfloat/multilingual-e5-base':{'dims':768,'reserve_gb':3.5,'prefix':True},
    'BAAI/bge-m3':{'dims':1024,'reserve_gb':5,'prefix':False},
}


def quality(rows,k=10):
    values=[]
    for row in rows:
        qrels={pid:grade for pid,grade in row['relevant'].items() if grade>0};ranked=list(dict.fromkeys(row['ranked']))[:k]
        if not qrels:continue
        hits=[qrels.get(pid,0) for pid in ranked]
        recall=sum(value>0 for value in hits)/len(qrels)
        mrr=next((1/(i+1) for i,value in enumerate(hits) if value>0),0)
        dcg=sum((2**grade-1)/math.log2(i+2) for i,grade in enumerate(hits))
        ideal=sum((2**grade-1)/math.log2(i+2) for i,grade in enumerate(sorted(qrels.values(),reverse=True)[:k]))
        values.append((recall,mrr,dcg/ideal if ideal else 0))
    return {'answerable_queries':len(values),f'recall@{k}':sum(v[0] for v in values)/len(values) if values else None,
            'mrr':sum(v[1] for v in values)/len(values) if values else None,
            f'ndcg@{k}':sum(v[2] for v in values)/len(values) if values else None}


def preprocessing(name,text,query):
    return ('query: ' if query else 'passage: ')+text if MODELS[name]['prefix'] else text


def manifest(name,revision):
    return {'provider':'sentence-transformers','model':name,'revision':revision,'dimensions':MODELS[name]['dims'],
            'normalization':'l2','max_sequence_length':512,'document_text_version':'canonical_text-v1+enrich_search_classification-v1',
            'preprocessing':'e5-query-passage-v1' if MODELS[name]['prefix'] else 'bge-m3-dense-v1'}


def validate_compatible(document_manifest,query_manifest):
    keys=('provider','model','revision','dimensions','normalization','preprocessing','max_sequence_length','document_text_version')
    if any(not document_manifest.get(key) or not query_manifest.get(key) for key in keys):
        raise ValueError('A complete pinned embedding manifest is required')
    if any(document_manifest.get(key)!=query_manifest.get(key) for key in keys):
        raise ValueError('Embedding versions/preprocessing/dimensions differ; cutover refused')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--corpus',type=Path,required=True)
    parser.add_argument('--queries',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--model',choices=list(MODELS),default='intfloat/multilingual-e5-small')
    parser.add_argument('--revision',default='')
    parser.add_argument('--run-model',action='store_true')
    args=parser.parse_args()
    import psutil
    available=psutil.virtual_memory().available/2**30
    result={'model':args.model,'dimensions':MODELS[args.model]['dims'],'available_ram_gb':round(available,2),
            'status':'prepared_not_run','reason':'Model runs require --run-model and sufficient free RAM; no active index changes',
            'corpus_sha256':hashlib.sha256(args.corpus.read_bytes()).hexdigest(),'queries_sha256':hashlib.sha256(args.queries.read_bytes()).hexdigest()}
    if args.run_model:
        if available<MODELS[args.model]['reserve_gb']:
            result.update(status='blocked_resources',reason='Insufficient free RAM for this conservative evaluation reserve')
        elif not args.revision:
            raise SystemExit('Pin --revision to a model commit before downloading/running')
        else:
            import numpy as np
            from sentence_transformers import SentenceTransformer
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from app.services.documents import canonical_text, enrich_search_classification
            from app.catalog.client import CatalogIndexDocument
            docs=json.loads(args.corpus.read_text(encoding='utf-8'))
            queries=json.loads(args.queries.read_text(encoding='utf-8'))['queries']
            process=psutil.Process();started=time.perf_counter()
            model=SentenceTransformer(args.model,revision=args.revision,device='cpu',trust_remote_code=False)
            model.max_seq_length=512
            model_manifest=manifest(args.model,args.revision)
            model_manifest['max_sequence_length']=512
            texts=[canonical_text(enrich_search_classification(CatalogIndexDocument.model_validate(doc))) for doc in docs]
            vectors=model.encode([preprocessing(args.model,text,False) for text in texts],batch_size=4,normalize_embeddings=True)
            if vectors.shape[1]!=model_manifest['dimensions']:raise ValueError('Unexpected vector dimensions')
            rows=[];latencies=[]
            for query in queries:
                start=time.perf_counter()
                vector=model.encode([preprocessing(args.model,query['query'],True)],normalize_embeddings=True)[0]
                latencies.append((time.perf_counter()-start)*1000)
                ranked=np.argsort(-(vectors@vector))[:10]
                rows.append({'relevant':query['relevant'],'ranked':[docs[i]['productId'] for i in ranked]})
            result.update(status='evaluated_offline',reason='Candidate dense retrieval only; structured filter integration remains a separate gate',manifest=model_manifest,
                quality=quality(rows),load_and_encode_seconds=time.perf_counter()-started,query_latency_ms=latencies,
                final_rss_mb=process.memory_info().rss/2**20)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':main()
