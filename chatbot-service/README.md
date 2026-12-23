# Chatbot Service

Trợ lý mua sắm tiếng Việt của Smart Sportswear Shop. FastAPI phục vụ API chat, LangGraph điều phối cuộc hội thoại và storefront hiển thị câu trả lời cùng thẻ sản phẩm qua SSE.

## Chạy local

Từ thư mục gốc, sau khi thiết lập các dịch vụ phụ thuộc theo [RUN_LOCAL.md](../RUN_LOCAL.md):

```powershell
.\scripts\run\start-chatbot-service.cmd
```

Khi chạy trực tiếp từ `chatbot-service`:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-test.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8002
```

[Cấu hình mẫu](.env.example) liệt kê biến môi trường. PostgreSQL dùng role `chatbot_app` cho schema `chatbot`. Redis giữ trạng thái phiên. Search (8090) tìm ứng viên và Catalog (8092) cung cấp thông tin sản phẩm hiện hành. Các công cụ nghiệp vụ gọi backend qua Gateway.

| API | Mục đích |
| --- | --- |
| `POST /chat` | Chạy hội thoại và nhận phản hồi JSON |
| `POST /chat/stream` | Nhận SSE, phản hồi cuối và thẻ sản phẩm |
| `GET /health/live`, `GET /health/ready` | Kiểm tra tiến trình và dịch vụ phụ thuộc |
| `GET /admin/performance` | Thống kê workflow, yêu cầu JWT có quyền quản trị |

## Luồng hội thoại

1. LangGraph chuẩn hóa câu hỏi, lấy bối cảnh phiên và kiểm tra quyền trước khi chọn công cụ.
2. Bộ quy tắc và [từ điển ngữ cảnh](app/data/shopping_contexts.json) xử lý câu rõ nghĩa. Khi cần, OpenAI có thể trả ý định và thay đổi bộ lọc bằng JSON để backend kiểm tra. Các điều kiện cũ được giữ khi câu hỏi nối tiếp chỉ sửa một phần yêu cầu.
3. Search tìm sản phẩm. Với `RETRIEVAL_INTELLIGENCE_ENABLED=true`, chatbot đối chiếu giá và tồn kho mới từ Catalog, kiểm tra size và màu trên cùng biến thể. Công cụ nghiệp vụ xác minh tài khoản, biến thể hoặc xác nhận riêng tùy thao tác.
4. Model router chọn mẫu trả lời hoặc OpenAI theo loại câu hỏi và cấu hình. Khi API lỗi hoặc vượt hạn mức, graph có thể trả dữ liệu và mẫu câu sẵn có. SSE gửi câu trả lời cuối đã kiểm tra.

## Cấu hình thường dùng

| Biến | Tác dụng |
| --- | --- |
| `MODEL_PROVIDER=openai`, `MODEL_NAME`, `OPENAI_API_KEY` | Cấu hình OpenAI cho luồng chat. Danh sách nhà cung cấp runtime mặc định chỉ có OpenAI. |
| `LLM_EXTERNAL_ENABLED=false` | Tắt suy luận cloud trong LangGraph. |
| `RETRIEVAL_INTELLIGENCE_ENABLED=true` | Bật kiểm tra dữ liệu sản phẩm và điều kiện theo biến thể. |
| `LLM_SHOPPING_UNDERSTANDING_ENABLED=true` | Cho phép phân tích JSON khi quy tắc chưa đủ chắc. Cần bật retrieval intelligence và có OpenAI khả dụng. |
| `LLM_SHOPPING_SYNTHESIS_ENABLED=true` | Bật phần diễn đạt câu trả lời mua sắm từ dữ liệu đã xác minh. |
| `SHOPPING_CONTEXT_DICTIONARY_ENABLED` | Bật/tắt đối chiếu câu với từ điển đã duyệt. |
| `SHOPPING_CONTEXT_LEARNING_ENABLED` | Cho phép tạo đề xuất từ điển cục bộ ở môi trường phát triển. Các đề xuất cần duyệt trước khi dùng. |

Mỗi lượt chia sẻ thời hạn và số lần gọi model. Payload được lọc trước khi gửi. Đọc [runbook bảo vệ ngân sách](../docs/chatbot-production-protection-runbook.json) và [cấu hình cảnh báo](../docs/chatbot-production-protection-alerts.yml) trước khi cấu hình inference production. `GET /metrics` cung cấp số liệu workflow và provider. Có thể bật OpenTelemetry qua `OTEL_ENABLED`.

## Kiểm thử và vận hành

Chạy từ `chatbot-service`:

```powershell
.\.venv\Scripts\python -m pytest -q
```

Từ `frontend/storefront`, `npm run qa:chat-stream` kiểm tra giao thức SSE offline. Các bài đánh giá và benchmark trong [scripts/qa](../scripts/qa/) có điều kiện chạy riêng. Kiểm tra cờ và phạm vi trước khi chạy bài gọi API thật.

Khi duyệt từ mới, đối chiếu nghĩa của đề xuất và kiểm thử câu đúng, câu phủ định và câu ở ngữ cảnh khác. Chạy lệnh sau từ `chatbot-service` sau khi đã duyệt:

```powershell
python scripts/review_context_candidate.py --candidate .runtime/shopping-context-candidates/REVIEWED_HASH.json --review "regression evidence reference" --approve-reviewed
```

Nội dung [FAQ và chính sách](knowledge/) được cập nhật theo quy định thực tế của shop.
