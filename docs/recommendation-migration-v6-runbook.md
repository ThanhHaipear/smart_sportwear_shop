# Runbook: áp dụng migration V6 của Recommendation

> Thuộc bước 3 của `docs/recommendation-priority-stock-plan.md`. Migration: `recommendation-service/migrations/V6__recommendation_ranking_mode.sql`.
> **Quy tắc O03:** mỗi lần triển khai chỉ **một người được giao** chạy migration đã duyệt lên Supabase; không sửa schema bằng Table Editor; lưu bằng chứng.

| Vai trò | Người |
|---|---|
| Người chạy V6 trên Supabase | _(nhóm điền khi phân công)_ |
| Người xác nhận schema và cho phép triển khai | _(nhóm điền; khác người chạy)_ |

## 1. V6 làm gì

- Thêm cột `ranking_mode varchar(20) not null default 'NORMAL'` vào `recommendation.recommendation_requests`.
  - `NORMAL`: gợi ý chạy theo luật kết hợp → content → popularity như trước.
  - `PRIORITY`: admin đã chọn sản phẩm cho kênh "Gợi ý sản phẩm" và bước xếp lại đã chạy.
- Thêm ràng buộc `chk_recommendation_requests_ranking_mode` chỉ cho hai giá trị trên.
- Các dòng cũ tự nhận `NORMAL`, đúng với cách chúng đã được phục vụ. Không sửa hay xóa dữ liệu.
- Chạy lại nhiều lần không lỗi (`add column if not exists`, ràng buộc chỉ tạo khi chưa có).
- Role runtime `recommendation_app` đã có quyền ở mức bảng từ V1, không cần cấp thêm.

**Thứ tự triển khai:** chạy V6 **trước** khi triển khai code bước 4 (code đó ghi cột `ranking_mode`).
Trên schema V5, câu lệnh mới lỗi, kéo theo API gợi ý lỗi. Ngược lại, code cũ vẫn chạy bình thường trên V6, nên chạy V6 sớm là an toàn.

## 2. Bằng chứng kiểm thử trên PostgreSQL cô lập

Đã kiểm thử bằng `recommendation-service/scripts/verify_migration_v6.py` trên PostgreSQL 15.20 và 17.10 chạy trong Docker.
Script từ chối mọi host không phải localhost. Kết quả: 10/10 kiểm tra đạt trên cả hai bản:

- `evidence/recommendation/migration-v6-rehearsal-pg15-20261208.json`
- `evidence/recommendation/migration-v6-rehearsal-pg17-20261208.json`

| Kịch bản | Kiểm tra |
|---|---|
| DB sạch | V1 → V6 tạo đúng cột (kiểu, `not null`, mặc định `'NORMAL'`) và ràng buộc |
| Nâng V5 có dữ liệu lên V6 | Câu lệnh mới lỗi trên V5 (lý do phải chạy V6 trước); V6 chạy hai lần vẫn đúng; các dòng cũ giữ nguyên và nhận `NORMAL`; số dòng mọi bảng không đổi; role runtime ghi được dòng `PRIORITY`; ràng buộc từ chối giá trị lạ; permission probe đạt |
| Quay về ứng dụng cũ | Câu lệnh ghi của code cũ vẫn chạy trên V6 (cột có mặc định), nên quay về ứng dụng cũ **không cần** quay về schema |

Chạy lại kiểm thử:

```powershell
docker run -d --name rec-v6-pg17 -e POSTGRES_PASSWORD=rehearsal -p 55417:5432 postgres:17-alpine
cd recommendation-service
.\.venv\Scripts\python.exe scripts\verify_migration_v6.py `
  --admin-url postgresql://postgres:rehearsal@127.0.0.1:55417/postgres `
  --evidence ..\evidence\recommendation\migration-v6-rehearsal-pg17-<ngày>.json
docker rm -f rec-v6-pg17
```

## 3. Áp dụng lên Supabase (người được giao)

1. Kiểm tra trạng thái trước (chỉ đọc, trả mã 1 vì chưa có V6):
   `python scripts/verify_migration_v6.py --check-only "<DSN>"`
2. Chạy nội dung `V6__recommendation_ranking_mode.sql` bằng role quản trị có quyền `set role recommendation_owner`
   (giống V1, V3), trong SQL Editor của Supabase hoặc `psql`.
3. Kiểm tra lại: lệnh ở bước 1 phải in `"v6Applied": true` và trả mã 0. Lưu kết quả vào `evidence/recommendation/`.
4. Sau đó mới triển khai code bước 4.

**Quay lui:** không cần. Nếu bắt buộc phải gỡ: `alter table recommendation.recommendation_requests drop column ranking_mode;`
(mất thông tin chế độ của các lần gợi ý đã ghi; phải quay code về trước bước 4 trước khi gỡ).
