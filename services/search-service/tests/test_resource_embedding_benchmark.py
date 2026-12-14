import importlib.util
from pathlib import Path
import sys

import pytest


@pytest.fixture
def benchmark(monkeypatch):
    scripts=Path(__file__).parents[1]/'scripts'
    monkeypatch.syspath_prepend(str(scripts))
    spec=importlib.util.spec_from_file_location('resource_benchmark',scripts/'benchmark_local_embeddings.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_admission_does_not_import_heavy_runtime(benchmark):
    before=set(sys.modules)
    assert benchmark.memory_limits(1.8,'intfloat/multilingual-e5-small') is None
    assert benchmark.memory_limits(3.4,'intfloat/multilingual-e5-base') is None
    assert benchmark.memory_limits(4.9,'BAAI/bge-m3') is None
    limits=benchmark.memory_limits(3,'intfloat/multilingual-e5-small')
    assert limits=={'worker_rss_limit_gib':2,'system_free_floor_gib':0.75}
    assert not {'torch','sentence_transformers'}.intersection(set(sys.modules)-before)


def test_same_variant_required_for_size_price_stock(benchmark):
    doc={'status':'ACTIVE','variants':[
        {'size':'L','price':600,'status':'ACTIVE','availableQuantity':2},
        {'size':'M','price':200,'status':'ACTIVE','availableQuantity':2},
        {'size':'L','price':200,'status':'ACTIVE','availableQuantity':0}]}
    assert not benchmark.eligible(doc,{'size':'L','maxPrice':300})
    assert benchmark.eligible(doc,{'size':'M','maxPrice':300})
    doc['status']='INACTIVE'
    assert not benchmark.eligible(doc,{})


def test_missing_color_family_is_exposed_not_silently_repaired(benchmark):
    doc={'status':'ACTIVE','variants':[{'color':'Đen','colorFamily':None,'price':200,'status':'ACTIVE','availableQuantity':1}]}
    assert not benchmark.eligible(doc,{'color':'BLACK'})
    doc['variants'][0]['colorFamily']='BLACK'
    assert benchmark.eligible(doc,{'color':'BLACK'})


def test_percentiles_include_tail(benchmark):
    assert benchmark.distribution([])=={}
    assert benchmark.distribution([10])=={'p50_ms':10,'p95_ms':10,'p99_ms':10}
    assert benchmark.distribution([0,100])['p95_ms']==95


def test_context_supplied_cases_do_not_inflate_relevance(benchmark):
    queries=[{'id':'a','group':'exact'},{'id':'b','evaluation_scope':'context_supplied'}]
    rows=[{'id':'a','relevant':{'p':2},'ranked':[],'filtered_ranked':[]},
          {'id':'b','relevant':{'p':2},'ranked':['p'],'filtered_ranked':['p']}]
    result=benchmark.summarize(rows,queries)
    assert result['raw_dense_relevance']['answerable_queries']==1
    assert result['raw_dense_relevance']['recall@10']==0


def test_rank_metrics_use_requested_k_and_ignore_zero_grades(benchmark):
    result=benchmark.quality([{'relevant':{'a':2,'b':0},'ranked':['x','a']}],k=1)
    assert result['recall@1']==0 and result['ndcg@1']==0
    assert 'recall@10' not in result


def test_frozen_evaluation_labels_reference_corpus():
    import json
    root=Path(__file__).parents[1]/'evaluation/phase3'
    docs=json.loads((root/'corpus.json').read_text(encoding='utf-8'))
    queries=json.loads((root/'queries.json').read_text(encoding='utf-8'))['queries']
    product_ids={d['productId'] for d in docs}
    assert len(product_ids)==len(docs)
    assert len({q['id'] for q in queries})==len(queries)
    for q in queries:
        assert set(q['relevant'])<=product_ids
        assert all(grade>0 for grade in q['relevant'].values())
        if q.get('evaluation_scope')=='context_supplied':
            assert q['context'] and q['resolved_query']
