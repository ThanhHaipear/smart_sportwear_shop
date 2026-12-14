# Chatbot Service

Chatbot độc lập cho Smart Sportswear Shop. Service sở hữu lịch sử hội thoại trong
schema `chatbot` và không đọc/ghi trực tiếp dữ liệu Catalog hoặc Search.

## Phụ thuộc runtime

- Search API: `http://localhost:8090`
- Catalog API: `http://localhost:8092`
- Redis: `redis://localhost:6379`
- PostgreSQL: role `chatbot_app`, schema `chatbot`

Chatbot gọi Search qua `POST /internal/v1/search`, sau đó lấy tài liệu sản phẩm
hiện hành từ Catalog API. Việc index, embedding và RabbitMQ consumer thuộc
`search-service`, không thuộc Chatbot.

## Chạy local

Từ thư mục gốc repository:

```powershell
.\scripts\run\start-chatbot-service.cmd
```

Hoặc chạy trực tiếp trong `chatbot-service`:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-test.txt
Copy-Item .env.example .env
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8002
```

## API

- `POST /chat`
- `POST /chat/stream`
- `GET /health/live`
- `GET /health/ready`

Các API public được truy cập qua Gateway. Token nội bộ và DSN được nạp từ
`.env.phase10.local` khi chạy bằng launcher của repository.

## Hành vi hội thoại

- Hỗ trợ mã đơn `ORD-xxxxxxxx` và mã `DH` dạng số cũ; không coi mã đơn là SKU. Tra cứu chỉ dùng các đơn của tài khoản đã đăng nhập.
- Hủy đơn cần một mã đơn và một câu xác nhận riêng. Câu phủ định không được thực thi; chuyển chủ đề xóa thao tác đang chờ, xác nhận hết hạn sau 5 phút.
- Size, màu và khoảng giá là bộ lọc tìm kiếm. Kết quả được đối chiếu lại với Catalog, gồm thương hiệu, loại hàng và tồn kho của cùng biến thể.
- Hỏi tiếp về size/màu dùng sản phẩm đang chọn. Thêm giỏ chỉ thực hiện khi xác định được một biến thể, đủ hàng và số lượng nguyên; thông tin thiếu hoặc mơ hồ sẽ được hỏi lại.
- Khi API model chưa cấu hình hoặc lỗi, chi tiết sản phẩm, size, gợi ý và chính sách vẫn trả lời bằng dữ liệu thật. Kết quả thêm giỏ/hủy đơn luôn dùng mẫu xác định.
- Nội dung trong `knowledge/` phải phản ánh chức năng đang hỗ trợ; không tự cam kết phí ship, thời gian giao/hoàn tiền hay phương thức thanh toán chưa tích hợp.

## Kiểm thử

LangGraph vẫn là orchestrator chính. Các node được đo riêng và `model_router` dùng conditional edges để chọn `generate_template` hoặc `generate_answer`. Policy chặn thao tác sẽ bỏ qua node thực thi tool. Chào hỏi, FAQ, giá/tồn kho và kết quả nghiệp vụ có thể trả trực tiếp; tư vấn dùng fast route, yêu cầu so sánh nhiều tiêu chí có thể dùng advanced route được cấu hình. Chưa triển khai local LLM, local embedding hay checkpointer mới; Redis và lịch sử hội thoại hiện tại vẫn được sử dụng.

### Provider, ngân sách và dữ liệu

`app/providers/base_provider.py` định nghĩa giao diện completion, tool selection, streaming và usage. Adapter OpenAI/Anthropic dùng HTTP client không có retry ẩn. `app/services/llm_client.py` giữ giao diện cho graph hiện tại; `app/routing/` chỉ xử lý chọn model và gọi provider, không thay thế LangGraph.

- `MODEL_PROVIDER/MODEL_NAME` tương thích cấu hình cũ; `LLM_FAST_PROVIDER/LLM_FAST_MODEL` ghi đè route fast. Advanced chỉ bật khi đặt cả provider/model; chưa cấu hình thì dùng fast.
- `LLM_APPROVED_FALLBACKS` là JSON array `provider:model`; mặc định rỗng. Chỉ các target có key và được cấp phép mới được gọi. Local LLM sẽ được bổ sung bằng adapter riêng ở phase sau.
- Mỗi lượt graph dùng chung `LLM_REQUEST_BUDGET_SECONDS` và `LLM_MAX_ATTEMPTS`, kể cả rewrite, tool selection, generation. Timeout mỗi attempt, thời gian đến token đầu và stream idle có giới hạn riêng. Các giá trị mặc định là cấu hình khởi điểm, không phải cam kết SLA.
- Chỉ retry/fallback lỗi kết nối, timeout, rate limit và lỗi server phù hợp. Lỗi xác thực/quyền/request không được tự chuyển provider. Không retry công cụ ghi nghiệp vụ ở lớp LLM.
- Stream chỉ đổi provider trước token đầu. Nếu đã có token mà stream lỗi, dừng và gửi câu trả lời cuối bằng dữ liệu thật; frontend thay phần tạm bằng `reply` cuối. Client ngắt kết nối thì task graph được hủy để đóng stream upstream.
- `LLM_EXTERNAL_ENABLED=false` cấm gọi cloud. `LLM_SENSITIVE_DATA_POLICY=block` chặn prompt có các mẫu dữ liệu nhạy cảm được nhận diện; `redact` là lựa chọn chủ động để che trước mọi provider/fallback. Đây là lớp lọc theo mẫu, không phải bộ nhận diện PII toàn diện; nghiệp vụ đơn hàng và token xác thực luôn ở tools/template. Không bật cloud cho dữ liệu riêng của tổ chức nếu chưa có chính sách phù hợp.
- Không ghi prompt, key hoặc response body upstream vào log/traces của lớp provider. `LLM_PRICING` chỉ tạo ước tính khi có đủ đơn giá input/output; không có usage hoặc giá thì để trống, không báo miễn phí. Chưa tính chính xác cache pricing và billing của nhà cung cấp.

### Đo hiệu năng graph

`GET /admin/performance` cần JWT ADMIN, trả thống kê node và tối đa 256 lượt gần nhất, không chứa nội dung hội thoại. `/metrics` có histogram thời gian node/LLM/toàn lượt, TTFT, số attempt, route và token usage. Histogram hỗ trợ tính P95 qua hệ thống giám sát.

Log `graph_node`, `graph_completed` và `llm_attempt` dùng correlation ID. `OTEL_ENABLED=true` bật spans cho workflow, node và provider; đặt `OTEL_EXPORTER_OTLP_ENDPOINT` đến OTLP HTTP collector (ví dụ collector cục bộ cổng 4318). Export mặc định tắt. Lớp OpenTelemetry này có thể nối hệ thống quan sát tương thích OTLP; chưa tích hợp hay cấu hình tài khoản Langfuse.

Từ thư mục gốc, sau khi nạp cấu hình local và bật Search/Catalog:

```powershell
. .\scripts\run\common-local.ps1
Initialize-LocalServiceEnvironment -ServiceEnvFile '.\chatbot-service\.env'
.\.tools\python-runtime\Scripts\python.exe .\scripts\qa\benchmark-chatbot-graph.py --repeats 2 --concurrency 2
```

Benchmark giữ cloud tắt, không mở database pool ghi, dùng session memory riêng và chỉ gọi Search/Catalog để đọc. Kết quả ở `tmp/hybrid-graph-benchmark.json`, sơ đồ graph ở file `.mmd` bên cạnh. Đây là baseline graph/retrieval; không dùng nó để kết luận latency/chất lượng model cloud, Recall@K hay năng lực tải production. So sánh model và thay embedding cần bộ dữ liệu đánh giá riêng ở các phase tiếp theo.

```powershell
.\.venv\Scripts\python -m pytest -q
```
# Phase 4: restricted Anthropic benchmark

The Phase 4 harness is `../scripts/qa/benchmark-anthropic-phase4.py`. Its default
mode prepares and validates public/synthetic payloads with **zero API calls**.
The user authorized Anthropic for this benchmark, then explicitly deferred API
calls while completing preparation. Do not automatically resume cloud inference
when a key appears. Do not use the older unrestricted `--cloud` graph benchmark
for this restricted workload.

From the repository root, after securely loading local service environment:

```powershell
.tools/python-runtime/Scripts/python.exe scripts/qa/benchmark-anthropic-phase4.py `
  --output tmp/phase4/cloud-prepared.json
.tools/python-runtime/Scripts/python.exe scripts/qa/evaluate-phase4-offline-graph.py
.tools/python-runtime/Scripts/python.exe scripts/qa/audit-retrieval-phase4.py
```

The latter two commands read the existing local Search/Catalog tools. The graph
benchmark disables external LLMs, uses synthetic new sessions in an isolated
memory store, excludes customer/order/write tools and blocks DB history writes.
It does not initialize a production DB pool or restart any service. Local Search
must retain its current disabled text-embedding provider during these runs.
Offline graph latencies are not cloud LLM measurements.

The cloud workload has ten synthetic cases: greeting, search, recommendation,
comparison, size, multiple conditions, supplied conversation history, no results,
streaming and read-only tool selection. It uses an oracle public context to
isolate generation from retrieval, with a structured JSON answer for checking
facts. This differs from the storefront's production prose prompt. Public
product projection excludes IDs, numeric stock, customer/order fields and all
attributes except material/fit. Availability is explicitly synthetic. No source
code or production prompt file is sent. Exact sanitized messages and hashes are
reviewable in the prepared report. Pattern checks do not replace source review.

When the user resumes API benchmarking, opt in with `--run-cloud` and supply
reviewed `--input-usd-per-million`, `--output-usd-per-million` and an official
`--pricing-source` URL. No pricing/model availability is assumed. A missing key,
missing pricing, rejected payload or failed authenticated model lookup blocks
inference. The API key is used in the auth header only and is never recorded.
Only `https://api.anthropic.com/v1` is permitted; the harness disables environment
proxies, redirects and all other provider/model fallbacks in its process copy of
the configuration. The egress body must exactly match an independently built
allowlisted fixture before it can reach the network.

Default ceilings are **24 inference attempts, 50 HTTP requests including model
lookup/token-count requests, 2,500 input tokens, 384 output tokens and USD 1 in
conservative reservations**. Input is checked with Anthropic's token-count API;
each attempt reserves the full input/output allowance at the supplied rates.
Failed-attempt reservations are retained. This is an estimated spending guard,
not a guarantee about provider billing; unknown usage remains unknown. Existing
per-attempt/total/TTFT/idle timeouts and retries still run through the provider
abstraction. A failed smoke check stops the run. Concurrency 1 precedes 2; errors,
rate-limit exhaustion, budget/security stops prevent escalation. Concurrency 5
and 10 are intentionally unavailable pending stability/cost evidence.

Reports include per-request attempts/retries, token usage for all observed
attempts (including streaming), reserved versus usage-based cost, errors,
throughput and latency percentiles. Provider first-text timing excludes token
count preflight; pipeline first-text timing includes it. Neither is the
production browser/SSE TTFT. A real full-stack SSE measurement remains a separate
gate. Small samples do not establish production P95/P99.

Exact checks flag unknown products, unsupported price/size/color/availability,
same-variant and supplied-filter violations, ungrounded currency amounts in prose,
numeric stock claims, missing no-result/size-chart warnings and wrong tool
selection/arguments. Every answer still requires human review for Vietnamese
quality, recommendation relevance, comparative claims, context retention and
unsupported prose. Passing these checks is not proof that every claim is true.
Mock HTTP tests cover timeout/401/429/503/partial streams and payload tampering;
they are never used as real cloud performance or quality results.

See `../docs/cloud-phase4-report.json` for measured offline results, deferred
cloud measurements, label-review findings and the next-phase recommendation.

## Phase 5: deterministic retrieval and business accuracy

`RETRIEVAL_INTELLIGENCE_ENABLED=false` is the default and the rollback switch.
The new path has been evaluated in separate local processes; the running Chatbot
has not been restarted or switched. Enable it in a reviewed deployment/canary
only after accepting the evaluation limits and performance tradeoffs. Keep
`LLM_EXTERNAL_ENABLED=false` for this phase. Restoring the retrieval flag to
false and restarting that Chatbot instance restores the legacy route; no index
or Catalog rollback is needed. Existing services are not stopped automatically.

The enabled parser separates size, price, material, fit and explicit colors
from searchable text. It preserves color words in names such as Swift Black,
Aero Navy and Black Flow. Explicit `màu đen` remains a hard predicate. Unknown
colors/unsupported negations and conflicting budgets request clarification.
Sleeveless/long-sleeve, excluded colors/brands and verified feature constraints
are deterministic. This is a bounded vocabulary, not general natural-language
understanding or fuzzy spelling correction.

Search API contracts and indexes are unchanged. Search generates at most 40
candidates using stable stock/price/size/brand facets. Incomplete legacy color
and classification metadata is checked after batched, fresh Catalog hydration.
All requested size/color/price/availability constraints must match the same
active stocked variant. Unknown or conflicting colors fail closed for color
constraints. Only exact confirmed legacy aliases are normalized in memory;
no record is rewritten. Feature/material/sport suitability must have explicit
description or attribute evidence; mesh/ELASTANE alone does not assert cushioning
or stretch. Hot-weather wording selects documented breathability without
claiming verified temperature performance. Gym suitability without evidence
returns no supported recommendation.

`PRODUCT_COMPARE` uses the existing graph/tool executor. It resolves 2–3 named
references with at most two concurrent searches, deduplicates IDs and hydrates
Catalog in batches. Missing/ambiguous references are shown as partial results
or clarification, not invented products. Ambiguous shared size/budget scope is
clarified. More than three references asks the user to narrow the request.
Comparison is deterministic, retains product context for follow-ups, and works
with the existing SSE product-card extraction.

Need-based recommendations reuse verified retrieval. Existing selected-product
context triggers related recommendations only on explicit similarity wording;
new customer constraints are not silently replaced by the previous selection.
Related candidates are rehydrated for current prices, stock and user constraints.

Public context includes bounded descriptions, material, fit, evidence-backed
features, matched variants, current prices and allowlisted product-specific size
charts when present. Prompt-like descriptions are quarantined, facts are grouped
per product, and JSON context is capped at 5,500 characters (a size bound, not an
exact model-token count). No size fit is guaranteed without sufficient evidence.
The enabled search/recommendation/comparison branches use templates; no extra
LLM calls are introduced. Context builders remain available for later approved
generation evaluation.

Reproducible commands, from repository root after securely loading local env:

```powershell
.tools/python-runtime/Scripts/python.exe scripts/qa/benchmark-phase5.py --output tmp/phase5/before.json
.tools/python-runtime/Scripts/python.exe scripts/qa/benchmark-phase5.py --enhanced --output tmp/phase5/after.json
.tools/python-runtime/Scripts/python.exe scripts/qa/evaluate-phase5-retrieval.py --output tmp/phase5/retrieval-before.json
.tools/python-runtime/Scripts/python.exe scripts/qa/evaluate-phase5-retrieval.py --enhanced --output tmp/phase5/retrieval-after.json
```

The graph benchmark uses identical workloads at concurrency 1/5/10, in-memory
synthetic sessions, no DB history writes and a local-only HTTP guard. It records
node/request timings, HTTP counts, process CPU/RAM, throughput and errors.
First request means a fresh benchmark process, not a cold database/Search service
or evicted OS cache. The direct retrieval evaluation requests K=10 separately
from the graph's 4/5-product tool limits. `--original-review` evaluates the older
question set with documented provisional-label corrections, separate from the
new development and held-out questions.

See `../docs/retrieval-phase5-report.json`. Development and held-out scores are
small same-catalog developer evaluations, not independent production gold.
P95 improved in the measured comparison, while median latency and throughput
regressed; both results are reported. No cloud/model benchmark, destructive
migration, semantic cache or automatic service rollout occurred.

## Phase 6: validation and isolated rollout preparation

Default production behavior remains `RETRIEVAL_INTELLIGENCE_ENABLED=false`.
No running Chatbot was restarted or switched. The user authorized starting
stopped dependencies, then selected fixture-only completion after RAM fell
below a safe live-test budget. Those two newly owned read-only dependency
processes were cleaned up; pre-existing processes were not stopped. Live load
testing and canary activation remain deferred even if RAM later recovers.

The enabled path adds reviewed query aliases for indoor football/futsal,
keep-warm/thermal wording and accentless bottle queries. Exact product names
are retained; arbitrary misspelled model names are not fuzzily guessed. Source
facts must explicitly support warmth, and futsal is recognized by the existing
football taxonomy. Material alone does not prove a performance feature.

Search price/size are candidate pushdowns, not final authority. Stock eligibility
is checked against current Catalog. One bounded recovery lookup can discover
price/size-stale candidates; all original constraints are still applied to the
same fresh stocked variant. Recovery is capped at 80 candidates. Missing/inactive
index records or eligible products beyond that cap remain possible false
negatives; no index or schema change was performed to hide them.

Fresh Catalog batch documents and parsed queries are reused only inside one
Graph request via ContextVar. Concurrent requests and subsequent conversation
turns get new facts. Returned objects are copied to prevent accidental poisoning.
No TTL cache or semantic cache was added. Transactional single-record/checkout
validation retains its existing fresh reads. Template routes skip unused LLM
context/history assembly; approved generation paths retain their existing code.

The frozen Phase 6 dataset lives under
`services/search-service/evaluation/phase6` at the repository root: 108 cases,
72 development and 36 held-out, with evidence and a separate
`independent-review.csv`. Labels are developer proposals, not independent human
gold. Reviewers should create a reviewed version without overwriting frozen
held-out files. Phase 5 reports/artifacts are retained and hash-checked.

Fixture-only verification from the repository root:

```powershell
.tools/python-runtime/Scripts/python.exe scripts/qa/evaluate-phase6.py --mode fixture --rounds 3 --output tmp/phase6/fixture-evaluation.json
.tools/python-runtime/Scripts/python.exe scripts/qa/evaluate-phase6-freshness.py
.tools/python-runtime/Scripts/python.exe scripts/run/phase6-canary.py
```

The repeated fixture run interleaves AB/BA at concurrency 1/5/10, with equal
warmups/configuration/snapshot and separate successful-task/mixed cohorts.
It uses a Python lexical surrogate and HTTP MockTransport. Its timing/throughput
numbers **are not live Search, PostgreSQL, network, DB pool or production SLA
measurements**. First observations share one process and are not independently
controlled cold starts. The live mode writes a blocked/deferred report, rather
than silently running a load test or substituting fixture values.

Future isolated canary, only after the user explicitly resumes it:

1. Confirm healthy authorized local Search/Catalog dependencies, no migrations
   and at least 1.25 GiB free RAM. Confirm live latency/throughput thresholds with
   the deployment owner; these are not universal defaults.
2. Securely load the local environment, then run the canary preparation command
   above and review its plan. It prints no keys. Ports are restricted to
   8010–8019, leaving existing service ports unchanged.
3. Start explicitly with
   `.tools/python-runtime/Scripts/python.exe scripts/run/phase6-canary.py --serve --port 8012`.
   It binds loopback only, disables external LLMs, durable DB history and Redis,
   and exposes only product read tools. An outbound guard permits only local
   read operations; its memory watchdog can stop only its own new process.
4. Check `/health/live`, `/canary/config` and `/canary/ready`. The last route
   requires real Search/Catalog readiness. It does not pretend that the original
   `/health/ready` durable-DB check passes when persistence is intentionally off.
5. Send synthetic smoke questions for identity, constraints, comparison, partial
   comparison and a follow-up through `/chat` and `/chat/stream`; inspect product
   cards and authoritative facts. Then validate repeated live successful-task
   latency and throughput before any broader activation.
6. Roll back by stopping only that isolated foreground process. Existing
   Chatbot configuration remains untouched. An eventual approved production
   rollout must retain the false flag as its explicit rollback mechanism.

Monitoring reuses `/metrics`, node spans and existing OpenTelemetry. Added
metadata-only counters cover candidates, recovery, empty retrieval, validation
rejects, comparison resolution, recommendation result presence and flag state;
stage count/sum covers parsing, hydration, validation and context work.
`hydration_wait` is the request-local reuse lock, not an HTTP/DB pool wait.
Exact live network/pool waits remain unmeasured. Recommendation presence is a
proxy, not human relevance. Central request/tool/evaluation logs now record
lengths/counts and pseudonymous session references instead of raw queries,
nested arguments or user IDs; log consumers should use the metadata fields.

See `../docs/retrieval-phase6-report.json` for the activation gate decision,
source metadata findings, known limits, exact tested services and blocked live
measurements. Fixture regression results alone do not authorize activation.

### Phase 6B: authorized live validation

The separate evidence is in `../docs/retrieval-phase6b-report.json`; the Phase 6
report and frozen development/held-out/review files remain unchanged. The live
run used five alternating AB/BA repetitions at concurrency 1/5/10, real HTTP
Search/Catalog, synthetic in-memory sessions and no external AI. It consumed
1,064 of the authorized 1,500 chat turns including canary and diagnostic turns.
442 regression/harness tests passed. These are development measurements.

At concurrency 10 the enhanced workload reached 16.91 episodes/s, with Graph
episode P50/P95 of 509/662 ms. Read-tool wall-time P50/P95 was 373/605 ms;
episodes may include multiple turns. HTTP pool acquisition and Search
`Server-Timing` breakdowns are reported separately. Catalog DB pool time,
controlled cold starts and live event synchronization delay remain unmeasured.

The unchanged provisional labels yield 100/108 enhanced task successes. Eight
cases need independent review or targeted fixes; the report distinguishes a
likely missing relevance label from parser, intent and fact-validation failures.
The full baseline quality pass also observed eleven Search HTTP 503s, outside
the error-free repeated load workload. Read-only SQL reproduction did not
establish their cause. Do not present this result as reviewed customer accuracy.

The isolated canary on 8012 completed real SSE and routable product-card checks,
read-only tool/auth boundaries and isolated timeout/error injection. It was then
stopped and its port verified closed. Port 8002 was already stopped before the
test and was left unchanged; original-instance health and runtime rollback flag
acceptance remain pending. No production flag was activated. Readiness: BLOCKED.

Safety detail: the existing DB pooler ignores the startup read-only option.
Protection in this validation came from allowlisted read endpoints, disabled
history/Redis, removed write tools, and disabled migrations/events/index workers.
Direct diagnostics explicitly use read-only transactions. Do not rely on the
startup URL option as database-enforced protection.

Reusable harnesses live in `scripts/qa` at the repository root:
`benchmark-phase6b-live.py`, `smoke-phase6b-canary.py`,
`diagnose-phase6b-freshness.py`, `trace-phase6b-failures.py`, and
`report-phase6b.py`. Live execution still needs healthy approved dependencies,
adequate RAM and an explicit execution scope. The persisted request budget is
not reset automatically. Canary fault headers and audit endpoints exist only in
the disposable loopback helper, not in the application service.

### Phase 6C: targeted correctness fixes

See `../docs/retrieval-phase6c-report.json`. Numeric price facets are removed
before implicit color recognition, so Vietnamese `đến` no longer implies BLACK.
Football validation accepts explicit `đá bóng` wording. Product-reference rules
distinguish `mẫu đó` from the color `màu đỏ`. Standalone shop greetings skip tool
selection/generation calls; greetings with shopping requests keep normal routing.
Fresh Catalog and same-variant validation remain mandatory.

457 tests passed across Chatbot, Search, Gateway and Recommendation. Repeated
fixture evaluation using the unchanged labels yields 106/108 enhanced successes
(previous fixture: 100/108), with zero filter-oracle violations in 614 runs.
These are developer-proposed labels and fixture results. Typo `Coblta Ride` and
the suspected missing relevance label for `Quần co giãn` remain unresolved.

Search 503 diagnostics now log only stage, exception class and validated
SQLSTATE, preserving the generic response. The cause of the historical live
503s is still unknown. No live replay or restart was performed after these
changes: dependencies were stopped, Docker was off and free RAM was about
2 GiB before starting the stack. Previous Phase 6B timings do not measure this
code revision. Production activation remains blocked pending reviewed labels,
live revalidation and original-instance rollback/health checks.

### Phase 7: prepared cloud integration, execution blocked

See `../docs/chatbot-phase7-report.json` and `../tmp/phase7` for per-stage
readiness. Live dependencies are stopped and preflight found about 2.34 GiB
free RAM, below the conservative startup reserve. Neither provider key was
present. No service was started, no cloud request was sent, no active index
was changed and no production flag was enabled.

`LLM_SHOPPING_SYNTHESIS_ENABLED=false` is a new opt-in setting. With enhanced
retrieval and that flag enabled in an approved isolated evaluation, complete
shopping tool results may use the configured fast provider for product
selection/order and evidence selection. Simple search, greetings, private
actions, missing facts and clarification remain deterministic. It uses the
existing provider abstraction and shared request budgets.

The experimental output contract is products-only JSON. Every selected product
and price/size/color/availability tuple must match the same verified variant;
feature codes must belong to that product's verified facts. Unrestricted model
prose is not displayed. Invalid output and provider failure use the existing
verified templates. This is bounded model-assisted selection, not evidence of
free-form conversational quality.

In this new branch, provider chunks are buffered until the structured assertions
validate; only then does the existing SSE endpoint publish safe text and cards.
Provider TTFT and customer first-visible-text latency are different metrics.
Their real values and the buffering tradeoff have not been measured. Existing
legacy generation paths retain their behavior.

The prepared cloud harness is
`scripts/qa/benchmark-phase7-cloud.py` at the repository root. Default execution
only prepares 14 public/synthetic cases. It reuses the existing Anthropic
adapter and guarded benchmark. Proposed ceilings are 32 inference attempts,
70 HTTP requests, 2,500 input / 384 output tokens per attempt, and USD 1 total.
These limits are **not approved**. Real execution additionally requires a valid
key, explicit Phase 7 provider/model/payload/budget authorization, and reviewed
official pricing. No additional provider is authorized. Never manufacture an
approval record to unblock execution.

The oracle cloud benchmark uses the existing four-field JSON evaluation schema;
the application products-only schema is a separate integration evaluation.
Passing either does not establish independent answer quality. Runtime retains
time/attempt/output caps and cost telemetry; the general application still has
no per-request USD admission control. The benchmark's spend reservation must
not be mistaken for production spend enforcement.

490 four-service tests passed, including mocked LangGraph generation, ASGI
SSE/cards, shared budgets, provider/business failures, privacy and flag rollback.
The unchanged fixture suite remains 106/108 (36/36 held-out) with zero filter
oracle violations across 614 runs. These results are offline. Independent label
review, actual Search503 diagnosis, live retrieval, cloud quality/cost/TTFT and
original-instance rollback remain pending; deployment readiness is BLOCKED.

### Phase 7B: Gemini Free Tier adapter

`GeminiProvider` implements the existing provider interface with native Gemini
REST, JSON/optional JSON Schema, business function declarations, SSE streaming,
token usage, existing timeout/cancellation and safe error categories. Usage output
tokens include candidate plus thinking tokens; cumulative streaming counts are
not added together. Thought text is never displayed. Set `GEMINI_API_KEY` and
`GEMINI_MODEL` securely; no real environment file or production provider selection
was rewritten. OpenAI/Anthropic adapters remain available as before.

`GEMINI_FREE_TIER_ONLY=true` defaults to one Gemini target in every tier and
ignores paid provider/advanced fallbacks. A429 is non-retryable. Existing fresh
Catalog, same-variant checks, session memory, SSE and product cards are retained.
Both legacy Google keys and new authorization keys are treated as secrets; keys
go only in `x-goog-api-key`, never URLs. Pytest clears the Gemini credential so
ordinary regression tests cannot accidentally use the local real key.

See `../docs/chatbot-gemini-free-report.json` for measured results and limits.
The owner approved Gemini3.8Flash with public/synthetic context and zero monetary
spend, and confirmed Free Tier/Cloud Billing disabled. Official pricing supports
free input/output; numeric project RPM/TPM/RPD still need AI Studio verification.
This owner confirmation is not an independent Cloud Billing API inspection.

The new `scripts/qa/benchmark-gemini-free.py` uses the existing14 cases and an
independent persistent ledger at `tmp/phase7b-gemini/cumulative-budget.json`.
Limits are32 inference attempts,70 HTTP requests,2500 input/384 output tokens,
and0 USD. Account quotas are separate from these benchmark ceilings. No billing
API, paid model fallback, Google Search/Maps tool or live microservice starts are
allowed. Do not reset this ledger when evaluating the application branch later.

Actual model and token-count preflights succeeded. Two generation smoke attempts
(one retry after over60seconds) returned HTTP503. No completion was produced;
the14-case batch and real application synthesis evaluation stopped. Gemini
TTFT, answer quality and value relative to deterministic output are unmeasured.
There is no Claude comparison because Anthropic inference never succeeded.

511 four-service regression tests passed (490 existing plus21 targeted tests).
Mocked adapter/Graph/SSE/card tests are recorded separately from real API calls.
All prior evaluation reports and the Anthropic ledger remain unchanged. No
production activation, embedding/index migration, semantic cache or local model
download was performed.

### Uncertain shopping turns: bounded OpenAI JSON interpretation

`LLM_SHOPPING_UNDERSTANDING_ENABLED=true` adds an interpretation step after
the rule intent router, only for supported shopping/unknown intents below
0.75 confidence. Clear rules, greetings, pending confirmations and private
business intents keep their existing routes. The step also requires
`LLM_EXTERNAL_ENABLED=true` and an available OpenAI target. It never enables
external calls, changes model, or starts dependencies by itself.

The model receives the current customer message, public shortlist names/indexes
and six prior filter values. Raw history, product identifiers, credentials,
orders and numeric inventory are not projected. Existing privacy guards run
before the provider. No prompt contents are added to telemetry.

The strict JSON contract in `app/services/shopping_understanding.py` contains
an allowlisted read-only shopping intent, confidence, current/new request scope,
optional shortlist index, an extracted keyword, filter changes, explicit filter
removals and preference codes. Null means unchanged; removal requires
`clear_fields`. A current request retains unaffected constraints, while a new
request starts from its own parse. Extracted keywords must occur in the current
message. Product indexes map to server-owned identifiers. Comparison patches
cannot silently carry unsupported search-filter changes.

Types, enums, size syntax, price bounds, price order and conflicting operations
are validated again in the application. These checks constrain the output;
they do not prove semantic accuracy. Search/Catalog and same-variant validation
remain authoritative for actual products, prices and availability. An output
below0.8 confidence, invalid JSON, privacy rejection or provider failure asks
for clarification without escalating to the generic tool-selection agent.

This call uses the existing provider adapter, request/spending budget, timeout,
privacy guards and telemetry under operation `shopping_understanding`.
Interpreter retries and provider fallbacks are disabled. A later answer
synthesis call still shares the same request budget. Unknown usage stays
reserved by the existing spending layer. Strict JSON does not establish a
tokenizer bound or verify Redis distributed enforcement.

Rollback: set `LLM_SHOPPING_UNDERSTANDING_ENABLED=false` and reload only the
owned chatbot process. It restores existing rule/workflow routing without
changing provider configuration, data, indexes or evaluation ledgers. The
current isolated8012 launcher explicitly disables external inference; adding
the interpretation feature does not override that launcher restriction.

### Reviewed context dictionary and learning proposals

Edit `app/data/shopping_contexts.json` to manage reviewed phrases outside Python
source. Each entry specifies a meaning and its phrases. Matching uses the whole
normalized utterance, not an arbitrary contained word. A negated/extended phrase
does not silently inherit a positive meaning. Supported effects are shortlist
preferences, whole-budget removal, separate minimum/maximum price removal and
a one-step alphabetic size increase. Conditions
are enforced in code: preferences require two/three current products; size
increase requires a known prior XS/S/M/L/XL, and never assumes availability.
Saved shopping requests record the product IDs they produced. Selecting a
different product invalidates unrelated filters and updates the active list.
Relative size changes check that ownership and current variant hints; an
incompatible or missing size asks for clarification instead of reusing an old
product request. Version2 separates price ceiling and floor effects. Custom
reviewed files using `clear_budget` for a ceiling-only phrase need operator
review and migration to `clear_price_max`; custom files are not rewritten.
Dictionary decisions still pass the same interpretation/filter validator.
Private business actions and pending confirmations retain precedence.

Unknown phrases continue through the existing bounded OpenAI JSON interpreter.
When interpretation is accepted, high-confidence and represents one supported
reusable effect, a phrase-only proposal may be written under
`.runtime/shopping-context-candidates/<hash>.json`. Proposals are never read as
active rules. No history, IDs, stock, prices or credentials are included. Length,
PII/secret patterns and product-name token checks conservatively reject unsafe
learning examples. These filters are not a general anonymization guarantee;
inspect proposals before promotion. Automatic collection is disabled when
`CHATBOT_ENV=production`, even if the learning flag is enabled.

`SHOPPING_CONTEXT_LEARNING_ENABLED=false` stops collection without affecting
shopping. `SHOPPING_CONTEXT_DICTIONARY_ENABLED=false` restores the existing
rules/API route. Override `SHOPPING_CONTEXT_DICTIONARY_PATH` only with an
operator-owned JSON path. Corrupt/ambiguous dictionaries fail closed to the
existing route; storage failures do not break the customer response.

To review a proposal, check its meaning and add positive, negated, wrong-context
and conflicting-intent regression cases. After those pass, an operator can run
from chatbot-service:

```powershell
python scripts/review_context_candidate.py --candidate .runtime/shopping-context-candidates/REVIEWED_HASH.json --review "regression evidence reference" --approve-reviewed
```

This is a local operator command, not a chatbot/admin HTTP endpoint. It validates
the complete dictionary, rejects conflicting phrases, uses an exclusive edit
lock, preserves an exact versioned backup and atomically publishes the update.
Workers read the reviewed file each turn, so they see the new version without
holding a stale per-process cache. Review is not automatic semantic verification.
Rollback uses the preserved backup through the normal operator file workflow;
disable dictionary matching first if emergency rollback is required.

Learning files use complete temp-file + no-overwrite hardlink publication and
content hashes for local concurrent-worker deduplication. The 1000-proposal
collection threshold is a best-effort local bound, not a strict distributed
quota. No claim is made about network-filesystem guarantees or multiple hosts.
Normal pytest disables collection; dedicated tests use isolated temporary files.
