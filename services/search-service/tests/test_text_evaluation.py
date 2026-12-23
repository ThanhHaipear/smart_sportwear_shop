import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('text_evaluation',Path(__file__).parents[1]/'scripts/evaluate_text_embeddings.py')
evaluation=importlib.util.module_from_spec(spec);spec.loader.exec_module(evaluation)


def test_retrieval_metrics_deduplicate_and_skip_unanswerable_queries():
    metrics=evaluation.quality([{'relevant':{'a':2,'b':1},'ranked':['a','a','b']},{'relevant':{},'ranked':[]}])
    assert metrics['answerable_queries']==1 and metrics['recall@10']==1 and metrics['mrr']==1 and metrics['ndcg@10']==1


def test_embedding_prefix_and_manifest_migration_guards():
    model='intfloat/multilingual-e5-small'
    assert evaluation.preprocessing(model,'áo',True)=='query: áo'
    assert evaluation.preprocessing(model,'áo',False)=='passage: áo'
    manifest=evaluation.manifest(model,'pinned-test-revision')
    evaluation.validate_compatible(manifest,dict(manifest))
    for field,value in [('revision','other'),('dimensions',768),('preprocessing','wrong'),('model','BAAI/bge-m3')]:
        with pytest.raises(ValueError):evaluation.validate_compatible(manifest,{**manifest,field:value})
    with pytest.raises(ValueError):evaluation.validate_compatible({},{})
