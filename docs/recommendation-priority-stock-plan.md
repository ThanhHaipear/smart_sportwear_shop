# Kế hoạch: Recommendation dùng danh sách "Ưu tiên bán hàng" của admin

> Lập ngày 07/12/2026, **sửa lại ngày 08/12/2026**. Chưa viết code.
> Tiếp nối đề xuất ở `docs/session-2026-12-04-recommendation.md` mục 3.

## 0. Vì sao sửa kế hoạch

Bản ngày 07/12 định tự làm bảng cấu hình, ô tick và công thức chấm điểm hàng tồn
(tuổi hàng, bán chậm, tồn kho, hệ số β). Sau khi pull `main` ngày 08/12, nhóm đã có sẵn tính năng
**"Ưu tiên bán hàng"** (sales priorities):

- Bảng `catalog.sales_priority_settings` (migration Catalog V12), lưu dạng JSON một dòng duy nhất, có `revision`.
- `SalesPriorities.java`: admin chọn tối đa 60 sản phẩm, mỗi sản phẩm gắn với một hoặc nhiều kênh
  `PROMOTION`, `CHATBOT`, `RECOMMENDATION`, `VISUAL_SEARCH`. Có sẵn hàm `productIdsForChannel(channel)`.
- Trang admin "Hệ thống" có khung `SalesPrioritySettings.tsx`. Ô tìm sản phẩm hiện tồn kho và
  `oldestReceivedAt` (ngày nhập của lô cũ nhất còn hàng), nên admin chọn được đúng hàng tồn lâu.
- Tìm bằng ảnh (`VisualSearchApi.java`) đã dùng kênh `VISUAL_SEARCH`. **Recommendation chưa dùng kênh `RECOMMENDATION`.**

Vì vậy kế hoạch mới **không làm lại** phần cấu hình. Recommendation chỉ đọc danh sách của kênh
`RECOMMENDATION` rồi đẩy các sản phẩm đó lên khi xếp hạng. Admin chỉ dùng một chỗ.

| Kế hoạch cũ | Kế hoạch mới |
|---|---|
| Catalog trả thêm `createdAt`, backfill snapshot | **Bỏ.** Admin chọn hàng tồn dựa trên `oldestReceivedAt` có sẵn |
| Bảng `recommendation_settings`, API GET/PUT, ô tick riêng | **Bỏ.** Danh sách có sản phẩm cho kênh `RECOMMENDATION` thì chế độ ưu tiên bật, danh sách rỗng thì tắt |
| Công thức điểm cần đẩy và hệ số β | **Bỏ.** Admin đã quyết định sản phẩm nào cần đẩy; service chỉ xếp lại có ràng buộc |
| Cột `ranking_mode` trong log | **Giữ** |

## 1. Mục tiêu

- **Không có sản phẩm nào gắn kênh "Gợi ý sản phẩm" (mặc định):** gợi ý chạy y như hiện nay
  (luật kết hợp → content → popularity). Kết quả đánh giá offline đã báo cáo vẫn giữ nguyên giá trị.
- **Có sản phẩm gắn kênh này:** các sản phẩm đó được đưa lên đầu, **nhưng chỉ khi chúng vẫn liên quan**
  đến sản phẩm đang xem hoặc giỏ hàng.

## 2. Phương pháp xếp lại

Gọi `P` là tập sản phẩm ưu tiên của kênh `RECOMMENDATION`, `K` là số gợi ý cần trả.

1. Nếu `P` rỗng: trả kết quả như cũ, không làm gì thêm.
2. Nếu `P` khác rỗng: chạy các tầng như cũ nhưng lấy **dư** ứng viên (`candidate_pool = 30`) thay vì `K`.
3. Chia ứng viên thành hai nhóm, giữ nguyên thứ tự liên quan trong từng nhóm:
   - **Liên quan:** đến từ tầng luật kết hợp hoặc tầng content (điểm > 0).
   - **Lấp chỗ:** đến từ tầng popularity.
4. Chọn `K` vị trí:
   - Sản phẩm ưu tiên thuộc nhóm **liên quan** được đưa lên đầu, tối đa `⌊0,6 × K⌋` vị trí (3/5 khi K = 5).
   - Các vị trí còn lại lấy theo thứ tự cũ.
   - Sản phẩm ưu tiên chỉ đến từ tầng popularity **không** được vượt qua ứng viên liên quan. Nó chỉ được
     xếp trước các sản phẩm popularity khác, tức là chỉ thay chỗ những vị trí vốn đã dành cho hàng phổ biến.
5. Vẫn giữ mọi bộ lọc cũ: `ACTIVE`, còn hàng, bỏ sản phẩm nguồn. Sản phẩm ưu tiên đã hết hàng hoặc ngừng bán
   tự bị loại vì không có trong `catalog_products` hợp lệ.

Giá trị cố định trong code (hằng số, có test):

| Tham số | Giá trị | Lý do |
|---|---|---|
| `candidate_pool` | 30 | Đủ rộng để tìm sản phẩm ưu tiên trong top liên quan, vẫn nhanh với 36 sản phẩm |
| `max_priority_share` | 0,6 | Không để toàn bộ khối gợi ý thành quảng cáo |
| Thời gian nhớ danh sách (cache) | 60 giây | Không gọi Catalog ở mỗi lần gợi ý; admin lưu xong thì tối đa 1 phút sau có hiệu lực |

Phạm vi: mọi lần gọi `RecommendationService.recommend` (khối "Thường mua cùng", khối gợi ý ở giỏ hàng,
và chatbot khi chatbot hỏi recommendation-service). Kênh `CHATBOT` trong admin do chatbot-service tự xử lý,
không thuộc kế hoạch này.

## 3. Các bước thực hiện

### Bước 1. Catalog mở API nội bộ trả danh sách theo kênh *(sửa sang catalog-service, báo Hải/Dũng)*

Recommendation không được đọc bảng của Catalog, nên phải hỏi qua HTTP như đang làm với `index-document`.

- [x] `catalog-service/.../api/SalesPriorityApi.java` (cạnh API admin của tính năng; `InternalSecurityFilter` kiểm token
      cho mọi đường dẫn `/internal/`): thêm `GET /internal/v1/sales-priorities/{channel}/product-ids`, dùng lại
      `SalesPriorities.productIdsForChannel`, không viết hàm mới. Trả `{"channel": "RECOMMENDATION", "productIds": [...]}`
      (sắp theo id). Bỏ `revision` vì hàm có sẵn không trả và recommendation không cần. Kênh sai thì 400.
- [x] Test `SalesPriorityInternalApiTest` (4 test): chỉ trả đúng kênh; kênh không có sản phẩm trả rỗng;
      thiếu/sai token → 401; kênh lạ → 400. Toàn bộ test Catalog: 13 passed.
- [x] Cập nhật `contracts/rest/catalog-service-v1.yaml`.
- [x] Chỉ thêm API đọc, không sửa bảng, `SalesPriorities.java` hay giao diện admin của nhóm.

### Bước 2. Recommendation đọc danh sách ưu tiên

- [x] `app/catalog.py`: `HttpCatalogClient.priority_product_ids(channel, timeout_seconds)`. Lỗi mạng, HTTP ≥ 400
      hoặc body sai đều thành `CatalogUnavailable`. Riêng lần gọi này chờ tối đa 1 giây (không phải 5 giây như mặc định).
- [x] Lớp `PriorityProducts`: cache 60 giây, có khóa để an toàn khi nhiều request chạy song song.
      **Catalog lỗi hoặc quá thời gian thì trả tập rỗng**, ghi log cảnh báo, và kết quả rỗng cũng được nhớ 60 giây,
      nên khi Catalog sập mỗi phút chỉ chờ một lần. Lỗi xảy ra sau khi đã có danh sách thì bỏ danh sách cũ, không đẩy hàng theo dữ liệu cũ.
- [x] `catalog_priority_products(settings)`: thiếu `CATALOG_SERVICE_TOKEN` thì trả bộ luôn rỗng, không làm hỏng API gợi ý.
- [x] `app/dependencies.py`: dependency `priority_products` dùng chung một cache cho cả tiến trình (giống `interaction_limiter`).
- [x] `tests/test_priority_products.py` (10 test): đọc đúng đường dẫn và token; lỗi/timeout/body sai; cache hết hạn đúng lúc;
      Catalog lỗi trả rỗng và không gọi lại liên tục; thiếu token. Toàn bộ `pytest -q`: 167 passed.
- Bản giả cho test của bước 4: truyền thẳng `PriorityProducts(lambda: {...})`, không cần Catalog thật.

### Bước 3. Migration V6: ghi chế độ xếp hạng vào log

- [x] `migrations/V6__recommendation_ranking_mode.sql`: thêm cột
      `ranking_mode varchar(20) not null default 'NORMAL'` và ràng buộc `chk_recommendation_requests_ranking_mode`
      (`NORMAL`/`PRIORITY`) vào `recommendation_requests`. Chạy lại nhiều lần không lỗi.
- [x] Không cần cấp quyền thêm: `recommendation_app` có quyền ở mức bảng từ V1.
- [x] `scripts/verify_migration_v6.py` (thử trên DB tạm, hoặc `--check-only` chỉ đọc trên Supabase):
      10/10 đạt trên PostgreSQL 15.20 và 17.10, bằng chứng trong `evidence/recommendation/migration-v6-rehearsal-pg{15,17}-20261208.json`.
- [x] Runbook `docs/recommendation-migration-v6-runbook.md`. **Phải chạy V6 lên Supabase trước khi triển khai code bước 4.**
- [ ] Chạy V6 lên Supabase (người được giao, cần role quản trị).

### Bước 4. Hàm xếp lại và nối vào service

- [x] `app/domain.py`: hàm thuần `priority_order(candidates, priority_ids, limit, max_share=0.6)` theo đúng mục 2,
      cùng `priority_slots` (⌊0,6 × K⌋) và hằng số `PRIORITY_CANDIDATE_POOL = 30`. Hàm nhận `(product id, có liên quan)`
      và trả thứ tự mới, nên không phụ thuộc schema. Sản phẩm popularity ưu tiên chỉ được tính vào quota khi nó
      thực sự hiện trong top K (không chiếm chỗ của sản phẩm liên quan).
- [x] `app/service.py` `recommend`: tách các tầng cũ thành `_layers` (giữ nguyên logic). Danh sách rỗng → `_layers(limit)`
      như trước; khác rỗng → `_layers(30)` rồi `priority_order`, cắt còn K.
- [x] Sản phẩm được đẩy lên: `algorithm = "PRIORITY"`, `reason = "Featured by the store"` (tiếng Anh như các reason khác;
      chatbot tự dịch), giữ điểm và số liệu luật gốc. Sản phẩm không bị đẩy giữ nguyên reason code cũ.
- [x] `ranking_mode`: `PRIORITY` khi danh sách của admin khác rỗng (chế độ đang bật), `NORMAL` khi rỗng.
      `PostgresRepository.record_response` ghi cột này (**cần V6**), `MemoryRepository` ghi vào `request_log`.
- [x] `app/dependencies.py`: `service` nhận `priority_products().ids`. Các script offline không truyền gì nên luôn chạy chế độ thường.
- [x] `app/interactions.py`: metadata `algorithm` nhận thêm `PRIORITY`. Nếu không sửa, IMPRESSION/CLICK của sản phẩm
      được đẩy lên sẽ bị API ghi hành vi từ chối.
- [x] Storefront chỉ chuyển tiếp `algorithm` (kiểu `string`), không cần sửa. Chatbot: thêm nhãn
      `"PRIORITY": "Cửa hàng đang ưu tiên giới thiệu"` trong `chatbot-service/app/services/recommendation_service.py`.
- [x] `contracts/rest/recommendation-service-v1.yaml`: liệt kê giá trị `algorithm`, thêm `PRIORITY` vào metadata phản hồi.

### Bước 5. Kiểm thử

- [x] `tests/test_priority_rerank.py` (27 test). Unit test `priority_order`:
      - `priority_ids` rỗng → giống hệt đầu vào.
      - Sản phẩm ưu tiên thuộc nhóm liên quan được đưa lên đầu, giữ thứ tự liên quan giữa chúng.
      - Không quá `⌊0,6 × K⌋` vị trí ưu tiên.
      - Sản phẩm ưu tiên chỉ từ popularity không vượt ứng viên liên quan.
      - Sản phẩm ưu tiên không có trong tập ứng viên thì không bị chèn vào.
- [x] Test service: **danh sách rỗng (cả `None` lẫn tập rỗng) cho kết quả trùng khớp từng vị trí với chế độ thường**,
      với K = 1, 3, 5, 8, 12, có luật và không có luật; có danh sách thì `ranking_mode = PRIORITY` được ghi;
      sản phẩm ưu tiên hết hàng hoặc là chính sản phẩm nguồn không bao giờ được gợi ý.
- [x] Test API: sản phẩm được đẩy lên trả `algorithm = PRIORITY`; IMPRESSION/CLICK với `algorithm = PRIORITY` được nhận (202).
- [x] Test client (bước 2, `tests/test_priority_products.py`): Catalog trả 500 hoặc quá thời gian → danh sách rỗng, gợi ý vẫn trả 200; cache không gọi lại trong 60 giây.
- [ ] Chạy lại toàn bộ `pytest -q` (trước khi sửa: 157 passed) và gate `scripts/verify-microservice-phase-5.ps1`.
- [ ] Thử bằng trình duyệt: ở trang Hệ thống, gắn kênh "Gợi ý sản phẩm" cho một sản phẩm cùng danh mục →
      sau tối đa 1 phút, trang chi tiết và giỏ hàng hiện sản phẩm đó ở đầu; bỏ chọn → trở lại như cũ.

### Bước 6. Đánh giá và tài liệu

- [ ] Chỉ số mới **Priority Share@5**: tỉ lệ vị trí trong top-5 là sản phẩm ưu tiên.
- [ ] Trên **DEV**: chọn giả lập một tập `P` (ví dụ 5 sản phẩm bán chậm nhất trong train, ghi rõ cách chọn và seed),
      so NDCG@5, HR@5 và Priority Share@5 giữa chế độ thường và chế độ ưu tiên để thấy cái giá về độ chính xác.
      Không dùng lại TEST (đã dùng một lần ngày 17/11).
- [ ] Cập nhật `docs/recommendation-design.md`, `docs/overview/Mission.md` (thêm giai đoạn mới),
      `docs/overview/WorkFlow.md` mục 11, `docs/recommendation-demo.md` và
      `contracts/rest/recommendation-service-v1.yaml` (giá trị `algorithm` mới).

## 4. Thứ tự và phụ thuộc

```
Bước 1 (Catalog API) ─→ Bước 2 (client + cache) ─┐
Bước 3 (V6) ─────────────────────────────────────┼→ Bước 4 (xếp lại) → Bước 5 (test) → Bước 6
```

Bước 3 và hàm `rerank_priority` ở bước 4 làm được ngay vì không phụ thuộc Catalog; test dùng `MemoryRepository` và catalog giả.

## 5. Rủi ro và giới hạn cần nêu khi bảo vệ

- Đẩy hàng ưu tiên **đổi một phần độ chính xác lấy mục tiêu kinh doanh**. Ràng buộc "phải liên quan" và "tối đa 3/5"
  giới hạn cái giá đó; Priority Share@5 cho thấy được gì đổi lại.
- Sản phẩm do người chọn, không tự động: nếu admin không chọn gì thì không có tác dụng. Đổi lại, hệ thống không đẩy nhầm
  sản phẩm mà cửa hàng không muốn đẩy.
- Danh sách có hiệu lực chậm tối đa 60 giây do cache; Catalog lỗi thì tạm quay về chế độ thường.
- Chưa có A/B test thật; `ranking_mode` trong log là để so CTR giữa hai chế độ sau này.
- Catalog vẫn thiếu `productType`, `gender`, `sportCodes`, `colorFamily`, nên "liên quan" theo tầng content trên web thật
  còn yếu; ràng buộc liên quan giúp hạn chế nhưng không khắc phục hết.
- Migration V6 cần role quản trị để áp dụng lên Supabase (giống V3).

## 6. Cần hỏi nhóm

- Hải/Dũng: đồng ý thêm API nội bộ `GET /internal/v1/sales-priorities/{channel}/product-ids` ở Catalog không?
- Chatbot gọi recommendation-service: dùng kênh `RECOMMENDATION` (như kế hoạch) hay nên theo kênh `CHATBOT`?
