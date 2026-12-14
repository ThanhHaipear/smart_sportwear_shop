"""Read-only live Search baseline. Credentials come from environment, never artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

import httpx
import psutil
from benchmark_local_embeddings import distribution, eligible
from evaluate_text_embeddings import quality


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--corpus',type=Path,required=True)
    p.add_argument('--queries',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--url',default='http://127.0.0.1:8090')
    p.add_argument('--managed-pid',type=Path)
    p.add_argument('--repeats',type=int,default=3)
    args=p.parse_args()
    if args.repeats<1:p.error('--repeats must be positive')
    token=os.environ.get('SEARCH_SERVICE_INTERNAL_TOKEN') or os.environ.get('INTERNAL_SERVICE_TOKEN')
    if not token:p.error('Set SEARCH_SERVICE_INTERNAL_TOKEN without printing it')
    docs={d['productId']:d for d in json.loads(args.corpus.read_text(encoding='utf-8'))}
    queries=json.loads(args.queries.read_text(encoding='utf-8'))['queries']
    queries=[q for q in queries if q.get('evaluation_scope','retrieval')=='retrieval']
    processes=[]
    if args.managed_pid:
        launcher=psutil.Process(json.loads(args.managed_pid.read_text(encoding='utf-8-sig'))['pid'])
        processes=[launcher]+launcher.children(recursive=True)
    def resource():
        rss=cpu=0
        for process in processes:
            try:
                rss+=process.memory_info().rss
                cpu+=sum(process.cpu_times()[:2])
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        return rss,cpu
    start_rss,start_cpu=resource();peak=start_rss;rows=[];latencies=[];modes=set();errors=[]
    began=time.perf_counter();first_ms=None
    with httpx.Client(trust_env=False,timeout=30,headers={'X-Internal-Service-Token':token}) as client:
        for cycle in range(args.repeats):
            for query in queries:
                for filtered in (False,True):
                    payload={'query':query['query'],'limit':10,'filters':query.get('filters',{}) if filtered else {}}
                    started=time.perf_counter()
                    response=client.post(args.url.rstrip('/')+'/internal/v1/search',json=payload)
                    elapsed=(time.perf_counter()-started)*1000
                    if first_ms is None:first_ms=elapsed
                    else:latencies.append(elapsed)
                    peak=max(peak,resource()[0])
                    if response.status_code!=200:
                        errors.append({'id':query['id'],'status':response.status_code});continue
                    body=response.json();modes.add(body['searchMode'])
                    if cycle==0:
                        ranked=[item['productId'] for item in body['items']]
                        rows.append({'id':query['id'],'group':query['group'],'filtered':filtered,
                                     'relevant':query['relevant'],'ranked':ranked,
                                     'filter_violations':[pid for pid in ranked if pid not in docs or not eligible(docs[pid],payload['filters'])] if filtered else [],
                                     'server_timing':response.headers.get('server-timing')})
    seconds=time.perf_counter()-began;end_rss,end_cpu=resource();peak=max(peak,end_rss)
    raw=[r for r in rows if not r['filtered']]
    filtered=[r for r in rows if r['filtered']]
    groups={g:quality([r for r in raw if r['group']==g]) for g in sorted({r['group'] for r in raw})}
    negatives=[r for r in filtered if not r['relevant']]
    result={'status':'evaluated_live' if not errors else 'partial_errors','search_modes':sorted(modes),
      'embedding_provider_baseline':{'status':'not_available' if modes=={'KEYWORD'} else 'observed_runtime_mode','reason':'KEYWORD does not measure an embedding provider'},
      'corpus_sha256':hashlib.sha256(args.corpus.read_bytes()).hexdigest(),'queries_sha256':hashlib.sha256(args.queries.read_bytes()).hexdigest(),
      'raw_relevance':quality(raw),'by_group':groups,'filter_violations':sum(len(r['filter_violations']) for r in filtered),
      'filter_observations':{'queries':len(filtered),'returned_products':sum(len(r['ranked']) for r in filtered),
          'answerable_empty_queries':[r['id'] for r in filtered if r['relevant'] and not r['ranked']],
          'note':'Zero violations alone does not imply retrieval completeness or correct natural-language parsing'},
      'no_relevant_empty_fraction':sum(not r['ranked'] for r in negatives)/len(negatives) if negatives else None,
      'request_count':len(queries)*2*args.repeats,'errors':errors,'first_observed_request_ms':first_ms,
      'warm_mixed_raw_filtered':distribution(latencies),'throughput_requests_s':(len(latencies)+1)/seconds,
      'search_process_tree':{'sampled_peak_rss_mib':peak/2**20,'start_rss_mib':start_rss/2**20,'end_rss_mib':end_rss/2**20,
                             'cpu_core_percent':100*(end_cpu-start_cpu)/seconds,'pids':[p.pid for p in processes]},
      'limitations':['Existing service already warm; first observed request is not a controlled cold start.',
                     'CPU/latency affected by other applications; resource samples are at request boundaries.',
                     'Offline facet oracle does not assess parsing, live Catalog freshness or final answer quality.',
                     'Provisional non-exhaustive labels are unsuitable for production selection.'], 'rows':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('rows','by_group')},ensure_ascii=True))


if __name__=='__main__':main()
