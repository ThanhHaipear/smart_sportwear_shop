"""Isolated CPU evaluation with an external memory watchdog; no database writes.

Run this parent with a lightweight Python and pass an isolated --python runtime.
Artifacts contain frozen-product identifiers, never credentials or customer data.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from evaluate_text_embeddings import MODELS, manifest, preprocessing, quality


def distribution(values):
    ordered = sorted(values)
    def percentile(p):
        index = (len(ordered) - 1) * p
        low = int(index)
        high = min(low + 1, len(ordered) - 1)
        return ordered[low] + (ordered[high] - ordered[low]) * (index - low)
    return {f'p{p}_ms': percentile(p / 100) for p in (50, 95, 99)} if ordered else {}


def memory_limits(available_gib, model):
    """Conservative admission; reserve 1 GiB outside the worker at all times."""
    if available_gib < MODELS[model]['reserve_gb']:
        return None
    return {'worker_rss_limit_gib': min(available_gib - 1, 4.5), 'system_free_floor_gib': 0.75}


def eligible(doc, filters):
    """Frozen-data facet oracle, not a replacement for live business validation.

    Missing colorFamily is deliberately not inferred from color names. All
    variant constraints must be satisfied by the SAME active stocked variant.
    """
    if doc.get('status') != 'ACTIVE':
        return False
    for field in ('categorySlug', 'brandSlug'):
        if filters.get(field) and doc.get(field) != filters[field]:
            return False
    return any(
        v.get('status') == 'ACTIVE' and v.get('availableQuantity', 0) > 0
        and (not filters.get('size') or v.get('size') == filters['size'])
        and (not filters.get('color') or (v.get('colorFamily') or v.get('color')) == filters['color'])
        and (filters.get('maxPrice') is None or v['price'] <= filters['maxPrice'])
        and (filters.get('minPrice') is None or v['price'] >= filters['minPrice'])
        for v in doc.get('variants', [])
    )


def summarize(rows, queries):
    by_id = {q['id']: q for q in queries}
    answerable = [r for r in rows if by_id[r['id']].get('evaluation_scope', 'retrieval') == 'retrieval']
    groups = {}
    for row in answerable:
        group = by_id[row['id']].get('group', 'legacy')
        groups.setdefault(group, []).append(row)
    return {'raw_dense_relevance': quality(answerable),
            'by_group': {key: quality(value) for key, value in groups.items()},
            'no_relevant_cases': [r['id'] for r in answerable if not r['relevant']],
            'abstention': 'Not inferred from top-K cosine ranking; requires a separately calibrated relevance gate',
            'filtered_rows': [{'id': r['id'], 'ranked': r['filtered_ranked']} for r in rows],
            'filter_note': 'Offline supplied facets only; parser/context resolution and fresh stock are separate integration gates'}


def worker(args):
    import psutil
    start = time.perf_counter()
    import numpy as np
    import torch
    from huggingface_hub import snapshot_download
    from sentence_transformers import SentenceTransformer
    imports = time.perf_counter() - start
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    docs = json.loads(args.corpus.read_text(encoding='utf-8'))
    queries = json.loads(args.queries.read_text(encoding='utf-8'))['queries']
    # Search owns the canonical representation. No Chatbot app is imported.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.catalog.client import CatalogIndexDocument
    from app.services.documents import canonical_text, enrich_search_classification
    started = time.perf_counter()
    weights = 'pytorch_model.bin' if args.model == 'BAAI/bge-m3' else 'model.safetensors'
    snapshot = snapshot_download(args.model, revision=args.revision, cache_dir=str(args.cache),
        allow_patterns=[weights, '*.json', '*.txt', '*.model', '1_Pooling/*'],
        ignore_patterns=['onnx/*', 'openvino/*'])
    download = time.perf_counter() - started
    started = time.perf_counter()
    model = SentenceTransformer(snapshot, device='cpu', trust_remote_code=False, local_files_only=True)
    model.max_seq_length = 512
    load = time.perf_counter() - started
    started = time.perf_counter()
    model.encode([preprocessing(args.model, queries[0]['query'], True)], normalize_embeddings=True)
    cold_ms = (time.perf_counter() - started) * 1000
    texts = [preprocessing(args.model, canonical_text(enrich_search_classification(CatalogIndexDocument.model_validate(doc))), False) for doc in docs]
    started = time.perf_counter()
    vectors = model.encode(texts, batch_size=2, normalize_embeddings=True, show_progress_bar=False)
    corpus_seconds = time.perf_counter() - started
    if vectors.shape != (len(docs), MODELS[args.model]['dims']) or not np.isfinite(vectors).all():
        raise ValueError('Unexpected/non-finite corpus vectors')
    if not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4):
        raise ValueError('Corpus vectors must be L2 normalized')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.save(args.output.with_suffix('.vectors.npy'), vectors)
    args.output.with_suffix('.manifest.json').write_text(json.dumps({**manifest(args.model, args.revision),
        'product_ids': [d['productId'] for d in docs], 'corpus_sha256': hashlib.sha256(args.corpus.read_bytes()).hexdigest()}, indent=2), encoding='utf-8')
    rows = []
    def infer(query):
        began = time.perf_counter()
        vector = model.encode([preprocessing(args.model, query.get('resolved_query', query['query']), True)],
                              normalize_embeddings=True, show_progress_bar=False)[0]
        order = np.argsort(-(vectors @ vector))
        return (time.perf_counter() - began) * 1000, order
    for query in queries:
        _, order = infer(query)
        rows.append({'id': query['id'], 'relevant': query['relevant'],
                     'ranked': [docs[i]['productId'] for i in order[:10]],
                     'filtered_ranked': [docs[i]['productId'] for i in order if eligible(docs[i], query.get('filters', {}))][:10]})
    process = psutil.Process()
    performance = []
    workload = queries * args.repeats
    for concurrency in (1, 2, 4):
        cpu_start = sum(process.cpu_times()[:2])
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            results = list(executor.map(infer, workload))
        seconds = time.perf_counter() - started
        performance.append({'concurrency': concurrency, 'requests': len(workload),
            **distribution([r[0] for r in results]), 'throughput_requests_s': len(workload) / seconds,
            'process_cpu_core_percent': 100 * (sum(process.cpu_times()[:2]) - cpu_start) / seconds})
    return {'status': 'evaluated_offline', 'manifest': manifest(args.model, args.revision),
            'imports_seconds': imports, 'download_or_cache_seconds': download, 'model_load_seconds': load,
            'first_encode_ms': cold_ms, 'cold_start_note': 'Fresh worker; filesystem cache was not evicted',
            'corpus_encode_seconds': corpus_seconds, 'warm_inference': performance,
            'versions': {p: importlib.metadata.version(p) for p in ('torch', 'sentence-transformers', 'transformers', 'numpy')},
            'quality': summarize(rows, queries), 'rows': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--queries', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model', choices=list(MODELS), required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9a-f]{40}', args.revision):
        parser.error('--revision must be an immutable 40-character commit SHA')
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    import psutil
    if args.worker:
        result = worker(args)
    else:
        available = psutil.virtual_memory().available / 2**30
        limits = memory_limits(available, args.model)
        result = {'status': 'blocked_resources', 'model': args.model, 'revision': args.revision,
                  'available_ram_gib': available, 'required_available_gib': MODELS[args.model]['reserve_gb'],
                  'corpus_sha256': hashlib.sha256(args.corpus.read_bytes()).hexdigest(),
                  'queries_sha256': hashlib.sha256(args.queries.read_bytes()).hexdigest(),
                  'reason': 'Conservative free-memory admission threshold; model not imported or downloaded'}
        if limits:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            child_output = args.output.with_suffix('.worker.json')
            command = [args.python, str(Path(__file__).resolve()), '--worker', '--corpus', str(args.corpus.resolve()),
                       '--queries', str(args.queries.resolve()), '--output', str(child_output.resolve()),
                       '--model', args.model, '--revision', args.revision, '--cache', str(args.cache.resolve()),
                       '--repeats', str(args.repeats)]
            env = {**os.environ, 'HF_HUB_DISABLE_XET': '1', 'TOKENIZERS_PARALLELISM': 'false', 'PYTHONIOENCODING': 'utf-8'}
            child_output.unlink(missing_ok=True)
            peak = 0
            min_free = available
            with args.output.with_suffix('.log').open('w', encoding='utf-8') as log:
                child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
                sampled = psutil.Process(child.pid)
                reason = None
                try:
                    while child.poll() is None:
                        try:
                            rss = sampled.memory_info().rss / 2**30
                        except psutil.NoSuchProcess:
                            break
                        free = psutil.virtual_memory().available / 2**30
                        peak, min_free = max(peak, rss), min(min_free, free)
                        if rss > limits['worker_rss_limit_gib'] or free < limits['system_free_floor_gib']:
                            reason = 'Memory watchdog stopped owned benchmark worker'
                            child.terminate()
                            break
                        time.sleep(0.1)
                finally:
                    if child.poll() is None and reason:
                        child.wait(timeout=15)
                code = child.wait()
            if code == 0 and child_output.exists():
                measured = json.loads(child_output.read_text(encoding='utf-8'))
                result.update(measured)
                result.pop('reason', None)
            else:
                result.update(status='blocked_resources' if reason else 'failed', reason=reason or 'Worker failed; inspect companion log')
            result.update(resource_limits=limits, peak_worker_rss_gib=peak, min_system_free_gib=min_free, worker_exit_code=code)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('rows', 'quality')}, ensure_ascii=True))


if __name__ == '__main__':
    main()
