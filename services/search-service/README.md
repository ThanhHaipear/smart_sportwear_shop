# Search Service

Phase 3 unified service for attribute/keyword, semantic, and image search. It owns
only derived data in `ai_search`. Catalog state enters through
`GET /internal/v1/products/{id}/index-document` and durable catalog events; this
codebase contains no SQL against catalog-owned tables.

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-test.txt
Copy-Item .env.example .env
.\.venv\Scripts\python run.py
.\.venv\Scripts\python -m app.worker
```

Apply `migrations/V1__create_ai_search.sql` with the migration role first. Set
`search_app` as the runtime database user and use the same internal token in the
backend and this service.

## Contracts

- `POST /internal/v1/search`: canonical JSON text/hybrid search API.
- `POST /internal/v1/search/image`: canonical multipart image search API.
- `GET /internal/v1/search/image/status`: availability of the evaluated v4 pilot.
- `GET /health/live`, `GET /health/ready`, `GET /metrics`.

All search endpoints require `X-Internal-Service-Token`. Query images are never
persisted.

The default image profile uses the locked DEV v2.2 category-consensus weight and similarity
threshold. Changing either value requires a new DEV/independent TEST cycle; do
not retune against TEST v2.

## TEST v4 pilot

Set `SEARCH_ENABLED=true`, `VISUAL_SEARCH_ENABLED=true`,
`VISUAL_SEARCH_PILOT_V4_ENABLED=true` and `VISUAL_EMBEDDING_DEVICE=cpu` in the
isolated pilot deployment. Install `requirements-embeddings.txt` and make the
pinned SigLIP2 revision available in the model cache. For Compose, build Search
with `SEARCH_INSTALL_LOCAL_EMBEDDINGS=true`.

Search applies the evaluated ranking profile to live, READY vectors for active
products. The experiment's four reference vectors participate only while their
products still have indexed catalog images in the same product group.

Enable `CATALOG_EVENTS_ENABLED=true` on Catalog and run RabbitMQ and
`search-worker` with `SEARCH_ENABLED=true` and `VISUAL_SEARCH_ENABLED=true`.
Adding or removing an image in Admin records a product reindex in the Catalog
transaction. The outbox relay publishes after commit. The worker loads local
uploads from the configured Catalog service and warms up SigLIP2 before
consuming messages. A new active product is
eligible for similar-image results as soon as its vector is READY. The target
is one minute from saving the image with a healthy worker and queue.

Set `VISUAL_SEARCH_PUBLIC_ENABLED=true` on Catalog in the isolated environment
to test through Storefront. Catalog uses `SEARCH_API_BASE_URL` and the same
`SEARCH_SERVICE_INTERNAL_TOKEN` as Search. It resolves the returned image and
product IDs against the current catalog before serving the cards. With the
Catalog flag off, its public POST returns 503.

[TEST v4 acceptance](../../evidence/image-search-v4/test-v4-final/final-report.md)

For an opt-in DEV preview, set `VISUAL_SEARCH_AUTO_REGION_ENABLED=true` on Search.
Catalog advertises the capability only when the v4 pilot is available. Storefront
sends the full frame in automatic mode. Search batches five overlapping
regions, a foreground proposal for images with a uniform border, and up to two
dark-object proposals for images with light backgrounds through the same
SigLIP2 model. A tight object proposal can replace an overlapping crop when
they match the same product with similar scores. A region must clear the
score threshold. When the full frame already has a match, a region must
either match the same product with a
similar score or improve the score within the same category. Catalog returns
the selected region's normalized coordinates in `meta.queryRegion` alongside
the results so Storefront can show
which part of the image produced them. The full frame remains the fallback.
Manual cropping continues to use the v4 request path.
In-flight region inference is limited to one batch per Search process.
When the top accessory matches a specific type and that type scores at least
1.5 times the next accessory type, automatic search shows only the matching
type. Ambiguous images keep the original ranking.

The original DEV evaluation kept the full-image ranking whenever it was nonempty.
On two sets of 24 original photos, Recall@5 changed from 57.50% to 62.50%
on the calibration set and stayed at 56.25% on the comparison set.
All eight out-of-catalog photos were rejected. CPU p95 was about 1.23 seconds
before HTTP and database overhead. Replacing nonempty full-image rankings
with the highest regional score regressed on the comparison set.
[DEV evidence](../../evidence/image-search-v4/auto-region-dev-2026-11-22.json)

### Shadow và rollback trên staging

Triển khai Search và Catalog với các cờ pilot ở trên trong môi trường staging
cô lập. Trỏ `HAI_SHADOW_GATEWAY_URL` và `HAI_SHADOW_SEARCH_URL` đến hai endpoint
staging. Đặt `HAI_SHADOW_SEARCH_TOKEN` thành token nội bộ của Search. Cấu hình
`HAI_SHADOW_RABBIT_URL`, `HAI_SHADOW_RABBIT_USER` và
`HAI_SHADOW_RABBIT_PASSWORD` cho RabbitMQ Management trên mạng nội bộ.
`HAI_SHADOW_RABBIT_VHOST` mặc định là `/`.

Chạy từ `services/search-service`. Shadow gửi 24 ảnh DEV đã khóa, so thứ tự
top-5 tại Search, kiểm tra kết quả Catalog qua Gateway và đo p95. Báo cáo ghi
độ sâu và số consumer của hàng đợi chính, retry và DLQ trước và sau.

```powershell
python -m scripts.verify_visual_shadow --scope staging --mode shadow --output ../../evidence/image-search-v4/staging-shadow.json
```

Tắt `VISUAL_SEARCH_PUBLIC_ENABLED` trên Catalog staging rồi triển khai lại
Catalog. Xác minh Gateway trả 503 khi tải ảnh, trong khi trang sản phẩm và
Search nội bộ vẫn hoạt động. Bật lại cờ trên staging và chạy shadow lần nữa
để xác nhận phục hồi. Dùng tên evidence khác cho lần phục hồi.

```powershell
python -m scripts.verify_visual_shadow --scope staging --mode rollback --output ../../evidence/image-search-v4/staging-rollback.json
```

`--scope local` dùng cho diễn tập qua loopback. Báo cáo local ghi rõ khi thiếu
RabbitMQ. Chạy staging và kiểm tra backlog chưa xử lý trước khi mở cohort.

### Thử nghiệm cho nhóm nhỏ

Đặt `GATEWAY_VISUAL_SEARCH_COHORT_ENABLED=true` và điền UUID các tài khoản
được duyệt vào `GATEWAY_VISUAL_SEARCH_COHORT_USERS`, phân cách bằng dấu phẩy.
Đặt cùng một `VISUAL_SEARCH_GATEWAY_TOKEN` ngẫu nhiên tối thiểu 32 ký tự
cho Gateway và Catalog. Với launcher Windows, dùng tệp cấu hình local
`.env.phase10.local`. Gateway phải dùng khóa JWT riêng đang được Identity
dùng để ký token truy cập. Danh sách trống sẽ từ chối mọi tài khoản.

Chỉ mở Storefront và Gateway cho nhóm thử. Để Catalog và Search trong mạng
nội bộ. Bật các cờ v4 ở phần trên rồi khởi động lại service áp dụng cấu hình.
Kiểm tra một tài khoản có trong danh sách, một tài khoản ngoài danh sách và
phiên ẩn danh. Khi cần đóng, tắt `VISUAL_SEARCH_PUBLIC_ENABLED` trên Catalog.

Dùng token đăng nhập của tài khoản được phép trong
`HAI_SHADOW_GATEWAY_ACCESS_TOKEN` để chạy `verify_visual_shadow` với bộ DEV đã
khóa. Đo sổ tay phản hồi chất lượng trên ảnh người dùng theo số ca hữu ích và
số ca nhầm, cùng nhóm sản phẩm kỳ vọng. Replay DEV và phản hồi người dùng
là hai phép đo khác nhau.

Chạy monitor từ `services/search-service` sau khi kết thúc replay DEV để
thống kê riêng lượt thật của nhóm. Đặt các biến RabbitMQ Management như
phần shadow. Ví dụ chạy cửa sổ một giờ, lấy mẫu hàng đợi mỗi 15 giây.

```powershell
python -m scripts.monitor_visual_cohort --gateway-log ../../logs/local/gateway.log --seconds 3600 --interval 15 --output ../../evidence/image-search-v4/cohort-window.json
```

Báo cáo có số lượt thành viên, mã HTTP, p95, lượt ngoài danh sách bị chặn,
consumer và độ sâu DLQ. Giữ cohort ở quy mô hiện tại khi chưa đủ lượt đánh
giá. Tạm dừng khi có lỗi request, p95 trên 3 giây, DLQ có message hoặc worker
mất consumer. Kết quả vận hành đạt vẫn cần được đối chiếu với phản hồi chất
lượng trước khi mở rộng.

## Exact image search pilot

The image query scores all READY vectors for ACTIVE products before ranking.
It takes the closest image per product, using image ID for ties, then uses
product ID and image ID to order tied product scores. The final reranker uses
the same product/image tie-break. V3 drops only the HNSW index on the image
table. Deploy V3 with the migration role after backing up the image table or
capturing its current index definition.

Use a Search PostgreSQL DSN in `DATABASE_URL` and run from this service
directory. Omitting the manifest runs only the read-only SQL checks. With a
DEV manifest, the script starts a loopback-only Search API and measures two
requests per selected query after one warmup. The SigLIP2 revision must already
be in the local cache.

```powershell
python -m scripts.verify_exact_image_search ../../datasets/image-search/dev-v2/manifest.json --output exact-search-report.json
```

To restore the index for a release that requires it, use the migration role
and allow time for index creation to lock the image table. Restoring this index
leaves the current pilot query exact.

```sql
set role search_owner;
create index if not exists idx_ai_search_image_embedding
    on ai_search.image_embeddings using hnsw (embedding extensions.vector_cosine_ops);
reset role;
```

## Backfill and rollback

### Retrieval performance changes

Search reuses a bounded Psycopg async pool (`DATABASE_POOL_MIN=1`, `DATABASE_POOL_MAX=6`, acquire timeout 3 seconds). Connections are returned after rollback of any uncommitted read transaction. Worker writes still retain their existing explicit commit/rollback boundaries. Shutdown closes the pools. `DATABASE_POOL_ENABLED=false` restores per-operation connections for troubleshooting without changing data.

The Search JSON API remains unchanged. `Server-Timing` headers expose embedding, pool acquisition, the combined database search function, fetch, response ranking/filtering and serialization timings. The database function combines keyword/vector/filter/ranking work; do not interpret its elapsed time as vector-only latency. The saved EXPLAIN plan can be used to inspect inclusive server plan stages. Vector latency was not exercised while text embeddings were disabled and the vector table empty.

Chatbot uses bounded keep-alive HTTP clients and the additive protected Catalog endpoint `POST /internal/v1/products/index-documents` (`productIds`, at most 20 UUIDs). Catalog performs three queries for the whole batch. Duplicate IDs are removed. Current prices, stock and authorization remain validated; product responses are not cached. An older Catalog node returning 404 uses the old single-document path. Set `CATALOG_BATCH_INDEX_ENABLED=false` in Chatbot to roll back batch use, then restart that service. Authentication errors do not trigger that fallback.

### Local text embedding evaluation and migration gate

Local models have **not** been promoted on the current machine. Phase 3 admission checks on 2026-11-24 blocked all three model workers at approximately 1.8 GiB free RAM. OpenAI text embedding was also unavailable (provider disabled, no key); the observed active runtime was keyword-only. No claim about comparative embedding quality or CPU inference speed can be made from the keyword benchmark. See `../../docs/retrieval-phase3-report.json` for measured results and remaining gates.

`scripts/evaluate_text_embeddings.py` prepares comparison reports for multilingual-e5-small (384), multilingual-e5-base (768), and BGE-M3 (1024). It performs no active database writes. Install `requirements-text-evaluation.txt` in an isolated evaluation environment only when enough RAM is available. Supply a fixed corpus, provisional qrels, a pinned model commit via `--revision`, and explicitly pass `--run-model` to load a model. Without that flag, only a prepared/not-run report is written. Conservative RAM reserves are evaluation guards, not measured model footprints.

E5 uses distinct `query: ` and `passage: ` prefixes. Reports record model/revision, dense dimension, L2 normalization, sequence length and canonical document text version. Compatibility checks reject missing or mismatched manifests. Evaluate candidate dense ranking and end-to-end structured filtering separately; offline scores alone cannot authorize cutover. The initial developer labels require independent review and a held-out test set before applying acceptance thresholds.

No embedding schema migration was applied. The existing active schema expects vector(1536); local 384/768/1024-dimensional vectors must not be written into it. When a model passes quality, filtering, latency and memory gates:

1. Record a reviewed manifest and backup the current routing/configuration and index metadata.
2. Create a separate versioned table/index of the new dimension using the migration role. Retain the current table and indexes.
3. Rebuild documents from Catalog using the same versioned canonical text, document preprocessing and model revision; use corresponding query preprocessing.
4. Validate dimensions, finite/normalized vectors, document hashes, coverage and source versions; evaluate relevance and filters on the reviewed held-out set.
5. Run shadow queries, then explicitly route a canary to the new version. Never combine scores/vectors from incompatible versions.
6. Roll back by restoring the old provider/query routing and configuration. Preserve both indexes for investigation; do not delete the old index as part of cutover.

Cloud-enabled benchmark requires a configured approved provider/key and records a not-run result when absent. `scripts/qa/benchmark-chatbot-graph.py` accepts `--cloud`, optional `--warmup-repeats`, and a separate output path. Keep cloud-disabled results separate. Resource fields describe the benchmark process only; TTFT must be measured via SSE, and missing token/cost measurements must not be interpreted as free inference.

For the restricted Phase 4 Anthropic authorization, use the dedicated
`scripts/qa/benchmark-anthropic-phase4.py` from the repository root; its default
mode makes zero API calls. The older generic `--cloud` script does not enforce
the Phase 4 public-data allowlist and spending limits. Cloud inference is
currently deferred by the user. See `chatbot-service/README.md` for its gates.

The developer before/after artifacts use identical 104-query mixed workloads at concurrency 1/5/10, including direct, search, size, private-auth-blocked and advice branches. The first pass was not independently warmed; baseline throughput/CPU/RAM were not recorded. Report latency percentiles with that limitation instead of inventing comparisons. The current provisional relevance evaluation leaves failures for feature-oriented and some structured-color queries; local embedding migration remains blocked pending real evaluation.

### Phase 3 reproducible resource-aware benchmark

The frozen `evaluation/phase3/corpus.json` contains 36 public product documents, including demo metadata. `queries.json` contains 30 retrieval cases (26 answerable and four negative cases), two cases with explicitly supplied conversation context, and separate proposed answer-evaluation cases. Labels are provisional, partly non-exhaustive developer judgments. Review them independently and create a held-out set before selecting a model. Context-supplied cases do not measure LangGraph context resolution. Prepared answer cases have not been scored.

Run `scripts/benchmark_local_embeddings.py` with a lightweight Python parent and an isolated model environment. Do not install Torch into the running service environment. `requirements-text-evaluation-windows-cpu.lock.txt` records the Windows/Python 3.10 evaluation environment; installation and import were checked, but real model inference remains unverified while admission is blocked. The optional broad requirements file remains suitable for other platforms. An additional `pydantic-settings` dependency is needed to import Search's canonical document representation.

From the repository root, the current prepared environment can run the first candidate with:

```powershell
.tools/python-runtime/Scripts/python.exe services/search-service/scripts/benchmark_local_embeddings.py `
  --corpus services/search-service/evaluation/phase3/corpus.json `
  --queries services/search-service/evaluation/phase3/queries.json `
  --model intfloat/multilingual-e5-small `
  --revision 614241f622f53c4eeff9890bdc4f31cfecc418b3 `
  --python .tools/text-evaluation/Scripts/python.exe `
  --cache tmp/phase3-hf-cache --output tmp/phase3/e5-small.json
```

Run candidates sequentially, waiting for each parent to exit. The pinned base revision is `d128750597153bb5987e10b1c3493a34e5a4502a`; BGE-M3 is `5617a9f61b028005a4858fdac845db406aefb181`. Admission requires 2.5/3.5/5 GiB free RAM for small/base/BGE respectively. These are conservative reserves, not measured model memory requirements. The parent samples its owned worker every 100 ms, stops it if system free memory drops below 0.75 GiB or RSS exceeds `min(starting free - 1 GiB, 4.5 GiB)`, and records the block. Existing applications/services are never stopped. CPU inference uses two Torch threads and document batch size two; GPU capacity does not imply it was used.

On successful runs, each candidate saves an isolated `.vectors.npy` file and a `.manifest.json` containing ordered IDs, snapshot hash, revision, preprocessing and dimensions. It imports the same classification enrichment and canonical text as Search's indexer. E5 query/passage prefixes and normalized dense vectors are checked. Do not mix these files or write them into the existing vector(1536) table. Downloads/cache access, imports, model load and first encode are timed separately. A fresh worker does not imply an evicted operating-system filesystem cache. Warm workloads repeat the identical queries at concurrency 1/2/4, recording P50/P95/P99, throughput and CPU core percentage (100% means one logical CPU). Peak worker RSS and system free memory come from the external sampler. Network downloads may require network permission.

For the live read-only keyword baseline, run `scripts/benchmark_search_baseline.py` with the same `--corpus`, `--queries`, and an `--output`, after setting `SEARCH_SERVICE_INTERNAL_TOKEN` securely in the environment. Optional `--managed-pid tmp/local-runtime/search-service.managed.pid` adds local Search process-tree resource measurements. The script compares raw versus explicitly supplied facets, makes three passes by default, records HTTP errors and checks returned IDs against the frozen same-variant facet oracle. Empty results are reported separately: zero filter violations does not establish completeness. The active service is already warm, so the first observed request is not a controlled cold start. Remote database CPU and memory are excluded.

The 180-request Phase 3 baseline uses a different dataset and K from earlier Chatbot-level measurements; do not describe the score difference as a regression. Direct Search receives the full query plus supplied structured facets, while Chatbot parsing and tool orchestration remain separate gates. Legacy `colorFamily=null` with Vietnamese `color=Đen` remains visible in the fixtures; the oracle does not silently translate it into `BLACK`. Dense top-K always returns neighbors, so negative queries require a separately calibrated relevance/abstention gate before production use.

`scripts/qa/check-cloud-benchmark-readiness.py --output tmp/phase3/cloud-readiness.json` (repository root) only reads Chatbot configuration and records key presence, adapter/model and missing measurement fields. It makes zero network/inference requests and never prints keys. A present key is not proof of validity. The current check is blocked by a missing Anthropic key; OpenAI embedding also has no key. Actual `--cloud` inference requires an approved destination/payload and must remain separate from configuration checks and mocked tests. No local LLM, semantic cache, active index migration or service configuration change is part of this evaluation.

### Phase 4 retrieval investigation

`scripts/qa/audit-retrieval-phase4.py` sends original and shadow-normalized text
to the existing Search API with identical raw/supplied-facet workloads. It does
not change active query logic, ranking weights, schema or embeddings. In the
120-request study, provisional raw Recall@10 was 0.49359 for original text and
0.64744 for the candidate; supplied-facet scores were 0.45513 and 0.60897. This
is a keyword preprocessing experiment on the same provisional labels, not a
deployed or held-out improvement. In particular, the candidate does not resolve
legacy BLACK facet metadata or all negations/product-name ambiguities.

The 49.4% baseline is reproducible but is not final ground truth. Review qrels
separately for text relevance and eligibility after filters. A budget-excluded
Argentina jersey remains textually relevant to Argentina; missing size 99
does not mean no shoe is related to the text. Coral Cloud's light mesh upper
does not explicitly support a cushioning label, and Uni Motion's tapered fit
does not establish elasticity/gym suitability. The label audit records these
issues for independent review; original Phase 3 fixtures are preserved.

PostgreSQL `simple` FTS is accent sensitive and conjunctive. Query-side accent
folding cannot fix an unchanged accented index. Size/budget words can become
unnecessary mandatory tokens, and the current two-word shortcut can retain
generic nouns before a named product. Attribute indexing already exists;
missing/ambiguous data and synonyms need reviewed evidence. No active index or
provider migration is justified by this preliminary study. See
`../../docs/cloud-phase4-report.json` for the failure analysis and remaining
acceptance gates.

### Phase 5 datasets and metadata review

`evaluation/phase5/original-label-review.json` reviews all 32 original cases
against the 36-product snapshot and records unresolved evidence. The revised
dataset separates semantic relevance, structured eligibility, product identity,
recommendation evidence and eligible variant IDs. `development.json` and
`held-out.json` are separate question files; held-out wording is different but
uses the same product corpus and still needs independent human review. Earlier
Phase 3 labels and the active Search index are preserved.

The Phase 5 Chatbot path uses the existing Search endpoint for bounded candidate
generation, followed by current Catalog validation. No Search SQL, embedding
provider/dimension, ranking weight or index migration is part of this rollout.
Canonical legacy colors are derived at read time in Chatbot. The dry-run audit
found Catalog explicitly emits null `colorFamily`; null API metadata should not
be described as proof of missing database values. Derived Search classification
and raw Catalog classification intentionally differ.

See `../../docs/retrieval-phase5-report.json` and the Phase 5 section in
`../../chatbot-service/README.md` for evaluation, risks, feature flag and rollback.

### Phase 6 validation boundary

`evaluation/phase6` contains a separately frozen 108-case developer proposal
dataset (72 development / 36 held-out) and an independent-review worksheet.
Its corpus remains the same 36 public products. No one has completed an
independent human review yet. Do not compare its fixture scores directly with
the live Phase 5 36%-to-86% original-set result.

The Phase 6 client retains all final fresh Catalog constraints while allowing
bounded candidate recovery from stale Search price/size/stock metadata. Search
API/SQL and active embeddings remain unchanged. Product status/coverage missing
from the index and candidates beyond the recovery cap remain explicit false
negatives. Real event delivery lag was not measured; simulated versions are
not synchronization latency evidence.

Read-only schema inspection confirmed Catalog has `color_label` but no stored
`color_family` column. Both repository projections emit null; Search DTO mapping
preserves that value, and all 178 derived variant families were null at audit.
A future source-level fix can derive exact canonical aliases in the projection,
with contract tests for batch/single readers and ambiguous labels left null.
No schema write or backfill is implicitly authorized by that proposal.

Broader accent-insensitive FTS would require a separate reviewed migration:
keep the current index, add a versioned normalized keyword representation,
backfill only with approval, normalize document/query identically, evaluate
shadow queries and retain old routing for rollback. No such migration was
executed. Current changes only use evidence-supported aliases at query/read
time. See `../../docs/retrieval-phase6-report.json` for limits and readiness.

Use `scripts/backfill.py --ids products.txt` to rebuild from the Catalog API.
It is dry-run by default and requires `--execute` to write. Rollback is routing
only: stop routing traffic to this service while preserving `ai_search` for
investigation. The index is derived and can be rebuilt from Catalog after the
incident is resolved.
