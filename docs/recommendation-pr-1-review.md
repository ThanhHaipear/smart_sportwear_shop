# Các việc Quyền cần sửa trong PR Recommendation #1

**Người thực hiện** Quyền (`QuyenNDD`)  
**Người duyệt** Một thành viên khác do nhóm phân công  
**Nhánh đích** `main`  
**Bản đã review** `0876f28` trên `main` tại `d083652`, ngày 23/11/2026. [PR #1](https://github.com/ThanhHaipear/smart_sportwear_shop/pull/1)

## Bảng công việc

| Mã | Khi nào cần xong | Quyền cần sửa | Tiêu chí nghiệm thu |
| --- | --- | --- | --- |
| R1 | Trước khi merge | Trong `docker-compose.yml`, cấu hình `RECOMMENDATION_API_BASE_URL=http://recommendation-service:8091` cho `chatbot-service`. Giữ URL loopback cho cách chạy trực tiếp trên máy. | Khi bật cả hai Compose profile, Chatbot lấy kết quả từ Recommendation service. Khi Recommendation tắt hoặc gặp lỗi, Chatbot dùng fallback Catalog như hiện tại. Đính kèm kết quả smoke test chứng minh cả hai trường hợp. |
| R2 | Trước khi merge | Sửa `CartRecommendations.tsx` và cách ghim danh sách trong `RecommendationSection.tsx`. Gắn mỗi phản hồi với tập product ID đã dùng để gửi request. Chỉ hiển thị danh sách và gửi tracking khi khóa của phản hồi khớp với giỏ hiện tại. | Test giỏ A đã có gợi ý → đổi sang giỏ B → API B trả chậm. Trong lúc chờ, danh sách A không hiện dưới giỏ B. Khi B trả kết quả, UI hiện danh sách B, impression và click mang `requestId` của B. Phản hồi A đến muộn không ghi đè B. Có thêm ca đổi số lượng và xóa hết giỏ. |
| R3 | Runbook trước khi merge. Áp dụng migration trước khi triển khai code mới. | Bổ sung hướng dẫn nâng cấp cho `V3__extend_evaluation_runs.sql`, chỉ định vai trò migration, thứ tự kiểm tra trước triển khai và cách quay về phiên bản ứng dụng cũ. | Trên PostgreSQL kiểm thử, chạy V1–V3 từ database sạch và thử nâng V2 có dữ liệu lên V3. Kiểm tra dữ liệu đánh giá cũ còn nguyên và `/internal/v1/evaluations` ghi thành công bằng runtime role. Khi triển khai, một người được giao áp dụng V3 và xác nhận đủ bảy cột trước khi bật phiên bản mới. |
| R4 | Validation trước khi merge. Retention và ẩn danh trước khi bật tracking thật. | Trong `recommendation-service/app/interactions.py`, dùng cùng một danh sách field và quy tắc kiểu dữ liệu cho endpoint đơn và batch. Chỉ lưu những field phục vụ đo lường đã thống nhất, ví dụ `position`, `algorithm`, `modelVersion`, `sourceProductId` hoặc `sourceProductIds`. Phối hợp với người phụ trách DB để xác định cách dọn hoặc ẩn danh interaction đang có trigger append-only. | Test metadata hợp lệ được lưu và field ngoài danh sách bị từ chối hoặc loại trước khi ghi. Batch có event bị từ chối không ghi một phần. Trước khi bật dữ liệu `REAL`, có bằng chứng kiểm thử retention 180 ngày và xử lý yêu cầu xóa tài khoản theo O01. |
| R5 | Trước khi demo luật kết hợp bằng dữ liệu live | Phối hợp với Sales để kiểm tra luồng `ORDER_CREATED` → RabbitMQ → Recommendation worker → `order_baskets`. Nếu cần backfill dữ liệu cũ, ghi rõ nguồn, phạm vi và cách chạy lại an toàn. | Kiểm chứng bằng đơn kiểm thử trên môi trường cô lập. Giỏ có product ID đúng sau khi chuyển từ variant ID. Phát lại cùng sự kiện không tạo giỏ trùng. Báo cáo demo phân biệt kết quả offline `synthetic-v1` với dữ liệu live. |
| R6 | Trước khi yêu cầu review lại | Cập nhật mô tả PR với issue liên quan, bảng trạng thái R1–R5, ảnh hoặc video UI, kết quả test, migration note, rủi ro và rollback. Ghi rõ phần nào sẽ được xử lý ở issue follow-up và điều kiện bật tương ứng. | Reviewer có thể chạy lại các kiểm thử từ hướng dẫn trong PR. PR cập nhật từ `main`, các check bắt buộc đạt và có ít nhất một approval độc lập theo quy trình nhóm. |

Tại thời điểm review, Supabase chưa có bảy cột của V3. Recommendation có 36 sản phẩm trong bảng bản sao, 0 `order_baskets`, 0 model và 0 luật kết hợp, trong khi Sales có 4 đơn. Đây là số liệu để điều tra R3 và R5. Các kiểm thử ghi dữ liệu nên chạy trên PostgreSQL cô lập. [Quyết định O01 và O03](database-implementation-plan.md) · [Quy trình nhóm](../plan.md#10-quy-trình-phát-triển-nhóm)

## Cách nộp lại

- [ ] Push các commit sửa lên nhánh nguồn của **PR #1** để giữ lịch sử review. Nếu nhóm quyết định mở PR thay thế theo quy ước `fix/<issue>-<name>`, liên kết hai PR và đóng PR cũ sau khi PR thay thế đã mở.
- [ ] Chạy test Recommendation, Gateway và Chatbot. Chạy lint, typecheck và build Storefront. Đính kèm smoke test Docker cho R1, kiểm thử đổi giỏ cho R2 và kết quả migration cho R3. Cập nhật OpenAPI hoặc event contract nếu hành vi tích hợp thay đổi.
- [ ] Ghi rõ rollback cho ứng dụng và feature flag. Ghi ai chạy V3, bước nào xác minh schema và mốc nào cho phép triển khai. [Hướng dẫn Recommendation hiện tại](../recommendation-service/README.md)
- [ ] Yêu cầu review lại sau khi cập nhật PR. Người có quyền quản trị repo cấu hình bảo vệ `main`, bắt buộc approval và bật các CI check theo `plan.md`. Đây là việc của người quản trị repo và có thể thực hiện song song với phần sửa code của Quyền. [Quy trình PR và CI](../plan.md#10-quy-trình-phát-triển-nhóm)
