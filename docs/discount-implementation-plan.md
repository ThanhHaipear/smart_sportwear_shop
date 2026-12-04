# Kế hoạch triển khai giảm giá theo lịch

Smart Sportswear Shop sẽ có mục **Giảm giá** riêng trong Admin. Người quản trị chọn danh mục hoặc sản phẩm, nhập mức giảm, xem trước các SKU bị ảnh hưởng và đặt lịch. Storefront, giỏ hàng và checkout dùng cùng giá hiệu lực. Khi chương trình kết thúc, giá được tính lại theo các chương trình còn hiệu lực hoặc theo giá bán hiện tại của SKU.

## 1. Phạm vi và quy tắc nghiệp vụ

| Hạng mục | Quy tắc bản đầu |
| --- | --- |
| Phạm vi | Mỗi chương trình chọn một hoặc nhiều **danh mục** hoặc một danh sách **sản phẩm**. Danh mục có tùy chọn bao gồm danh mục con. Phạm vi danh mục cập nhật theo vị trí hiện tại của sản phẩm. Chương trình áp dụng cho SKU đang hoạt động của sản phẩm đang hoạt động. |
| Mức giảm | Giảm theo phần trăm, trừ số tiền trên mỗi đơn vị hoặc đặt giá bán ưu đãi cố định. Dùng `product_variants.price` làm giá trước chương trình. Nếu giá tính ra bằng hoặc cao hơn giá này, SKU giữ giá hiện tại. |
| Giá hợp lệ | Tiền VND dùng số nguyên đồng cho mức giảm cố định và giá bán cố định. Giảm phần trăm dùng số thập phân và làm tròn giá sau giảm đến đồng gần nhất theo quy tắc half-up. Backend bác cấu hình sai và xem trước phải chỉ ra SKU cho kết quả dưới 1 ₫. Chặn kích hoạt khi có SKU như vậy tại thời điểm kiểm tra. Nếu giá hoặc phạm vi đổi sau đó, bỏ qua quy tắc không hợp lệ cho SKU bị ảnh hưởng. |
| Lịch | Chạy ngay, chạy cả ngày hoặc chạy trong khoảng ngày giờ. Cả ba đều có mốc kết thúc. Admin nhập giờ Việt Nam (UTC+7), backend lưu `timestamptz` và tính theo khoảng bắt đầu bao gồm, kết thúc loại trừ. Chương trình cả ngày kết thúc lúc 00:00 ngày kế tiếp theo giờ Việt Nam. |
| Trùng lịch | Nếu bật **Cho phép cộng dồn** ở nhiều chương trình đủ điều kiện, áp lần lượt các mức giảm phần trăm rồi trừ tiền, với giá tối thiểu 1 ₫. So sánh kết quả cộng dồn với từng giá riêng và lấy mức thấp nhất. Giá bán cố định áp dụng riêng. Khi hai giá bằng nhau, chọn ít chương trình hơn, rồi ưu tiên chương trình chọn sản phẩm trực tiếp. |
| Trạng thái | Lưu trạng thái nháp, đã bật hoặc tạm dừng. Từ chương trình đã bật, suy ra đã lên lịch, đang chạy hoặc đã kết thúc theo giờ server. Cho phép sửa và bật lại chương trình tạm dừng khi lịch còn hiệu lực. |
| Giá gạch ngang | Khi có chương trình thắng, giá gạch ngang là giá bán SKU trước chương trình. Giá và phần trăm trên mỗi thẻ cùng lấy từ một SKU. Bộ lọc chiết khấu chỉ nhận SKU có chương trình đang áp dụng. Cột `compare_at_price` cũ được giữ trong cơ sở dữ liệu để lưu giá trị lịch sử. |

Ví dụ với SKU giá **399.000 ₫**, chương trình giảm **15%** cho danh mục Áo bóng đá chạy cả ngày 12/12. Chương trình đặt giá **299.000 ₫** cho một mẫu áo chạy từ 19:00 đến 22:00 cùng ngày. Các mốc giá lần lượt là **339.150 ₫**, **299.000 ₫**, **339.150 ₫**, rồi **399.000 ₫** vào 00:00 ngày 13/12.

Giả định bản đầu dùng danh mục Catalog cho các nhóm sản phẩm. Phạm vi mở rộng sau bản đầu gồm nhóm tự chọn tái sử dụng, chọn riêng SKU, lịch lặp, voucher và ưu đãi trên tổng đơn.

## 2. Đầu việc theo thứ tự triển khai

### Bước 1. Migration và hợp đồng API

- [ ] Tạo migration Flyway mới trong Catalog Service. Mở rộng `catalog.promotions` cho giá bán cố định, cấu hình Flash Sale và phiên bản chỉnh sửa. Tái sử dụng `catalog.promotion_products` và thêm `catalog.promotion_categories` với khóa ngoại, khóa chính ghép và tùy chọn bao gồm danh mục con.
- [ ] Thêm ràng buộc phù hợp cho từng loại mức giảm, khoảng thời gian và dữ liệu mục tiêu. Kiểm tra các ràng buộc trên bản sao có dữ liệu trước khi áp dụng. Giữ tương thích với dữ liệu được tạo trên phiên bản schema cũ. Lập chỉ mục tra chương trình theo sản phẩm và danh mục, rồi kiểm tra kế hoạch truy vấn lọc theo trạng thái và thời gian.
- [ ] Tạo migration Sales bổ sung mã tham chiếu chương trình và tên chương trình chụp tại lúc đặt hàng theo từng dòng, cho phép rỗng với đơn cũ. Tái sử dụng `discount_amount`, `discount_allocated` và `net_line_amount`. Mã tham chiếu chương trình là UUID, theo ranh giới dữ liệu giữa hai service.
- [ ] Cập nhật [hợp đồng Catalog](../contracts/rest/catalog-service-v1.yaml) và [hợp đồng Sales](../contracts/rest/sales-service-v1.yaml) cho các trường giá, endpoint quản trị và phản hồi khi giá thay đổi lúc đặt hàng.

**Điều kiện xong bước 1.** Chạy migration trên PostgreSQL mới và bản sao có dữ liệu. Xác nhận đơn cũ vẫn đọc được và giá SKU hiện tại vẫn tính đúng khi chưa có chương trình.

### Bước 2. Tính giá và cung cấp báo giá trong Catalog Service

- [ ] Viết một luồng tính giá dùng chung cho xem trước, chi tiết sản phẩm, danh sách và báo giá nội bộ. Nhận một thời điểm server cho cả truy vấn, lấy quy tắc hiệu lực rồi tính giá theo SKU. Kiểm tra hiệu năng truy vấn theo lô và dùng cùng điều kiện cho truy vấn đếm và phân trang.
- [ ] Cung cấp API nội bộ báo giá theo danh sách ID SKU, có xác thực service. Trả giá trước chương trình, giá hiệu lực, giá so sánh, chương trình thắng và thời điểm kết thúc để Sales Service sử dụng. Báo giá cả giỏ trong một lần gọi với cùng thời điểm.
- [ ] Thêm API quản trị dưới `/api/v1/admin/discounts` cho danh sách, chi tiết, tạo, sửa, xem trước, bật và tạm dừng. Thêm route vào Gateway, kiểm tra quyền theo cơ chế admin hiện có, ghi thông tin người thao tác và cập nhật phiên bản để phát hiện hai admin sửa cùng chương trình.
- [ ] Mở rộng API danh sách, tìm kiếm catalog và `/api/v1/promotions/active`. Áp bộ lọc chiết khấu trước phân trang. Trả sản phẩm của Flash Sale theo chương trình thắng trên SKU. Với thẻ trong kết quả lọc hoặc trong Flash Sale, chọn SKU đại diện trong tập SKU khớp bộ lọc. Rà các luồng tiêu thụ giá catalog như tìm kiếm ảnh và đề xuất để tránh hiển thị giá cũ.

**Điều kiện xong bước 2.** API xem trước và báo giá trả cùng kết quả với cùng dữ liệu và thời điểm. Kiểm thử các mốc bắt đầu, kết thúc, trùng lịch và tạm dừng bằng đồng hồ kiểm soát được trong test.

### Bước 3. Màn hình Giảm giá trong Admin

- [ ] Thêm mục **Giảm giá** và trang `/discounts`. Danh sách hiển thị tên, phạm vi, mức giảm, thời gian chạy, trạng thái và bộ lọc trạng thái.
- [ ] Tạo form nhập thông tin, chọn danh mục hoặc tìm nhiều sản phẩm, chọn loại giảm và đặt lịch. Hiển thị múi giờ ngay cạnh bộ chọn thời gian. Cho phép đánh dấu chương trình dùng trên khu Flash Sale.
- [ ] Thêm màn hình xem trước có số sản phẩm và SKU bị ảnh hưởng, giá trước và sau, chương trình trùng lịch và SKU có mức giá không hợp lệ. Từ màn hình này admin có thể lưu nháp hoặc bật. Trang chi tiết có thao tác tạm dừng và bật lại.

**Điều kiện xong bước 3.** Admin có thể tạo, kiểm tra, lên lịch và tạm dừng một chương trình cho danh mục và một chương trình cho sản phẩm chỉ qua giao diện. Quản trị viên thứ hai nhận thông báo khi đang lưu một phiên bản đã cũ.

### Bước 4. Storefront, giỏ hàng và checkout

- [ ] Cập nhật thẻ sản phẩm, chi tiết và bộ lọc dùng giá mới. Hiện đúng giá của SKU khi khách đổi kích cỡ hoặc màu. Flash Sale chỉ hiện khi có chương trình được chọn và có sản phẩm khớp. Dùng mốc kết thúc từ API và tải lại dữ liệu khi ưu đãi kết thúc. Kiểm tra thời hạn cache của các bề mặt hiển thị giá.
- [ ] Đổi giỏ hàng, checkout preview và tạo đơn sang báo giá theo lô từ Catalog. Preview trả giá từng dòng và tổng tiền. Khi tạo đơn, nếu báo giá mới đổi giá từng dòng hoặc số tiền phải trả, trả phản hồi giá đã thay đổi kèm báo giá mới, trước khi giữ tồn hoặc tạo thanh toán. Storefront hiển thị giá mới để khách xác nhận.
- [ ] Chốt báo giá cho lần tạo đơn được chấp nhận. Lưu giá trước chương trình vào `unit_price_snapshot`, khoản giảm vào `discount_allocated` và tiền sau giảm vào `net_line_amount`. Tổng giảm của đơn bằng tổng các dòng. Tổng thanh toán bằng tiền hàng trước chương trình cộng phí giao hàng trừ tổng giảm. Dùng cùng số tiền cuối cho COD, chuyển khoản và đối soát callback.
- [ ] Cập nhật phần hiển thị khoản giảm, hóa đơn, phiếu in và tính tiền hoàn theo snapshot. Kiểm tra retry khi tạo đơn hoặc callback đến lặp. Đơn tạo thành công tiếp tục dùng số tiền đã chốt kể cả khi chương trình hết hạn.

**Điều kiện xong bước 4.** Đặt một đơn gồm sản phẩm áp dụng và sản phẩm nguyên giá. Giá trên giỏ, checkout, đơn hàng, thanh toán và hóa đơn khớp nhau. Khi giá tăng giữa preview và đặt hàng, khách nhận báo giá mới trước khi phát sinh đơn.

## 3. Kịch bản nghiệm thu

| Mã | Cách thử | Kết quả cần thấy |
| --- | --- | --- |
| GG-01 | Tạo giảm theo danh mục cha, thử cả hai trạng thái của tùy chọn danh mục con. | Chỉ SKU thuộc các danh mục đã chọn được giảm. Sản phẩm chuyển danh mục được tính lại theo phạm vi mới. |
| GG-02 | Chọn riêng một sản phẩm có hai SKU khác giá. Chạy lần lượt ba kiểu giảm. | Giá tính riêng từng SKU. UI báo trường hợp giá cố định cao hơn giá hiện tại hoặc quy tắc cho giá dưới 1 ₫. |
| GG-03 | Xem ngay trước, đúng lúc bắt đầu, ngay trước và đúng lúc kết thúc. Thử cả lịch cả ngày và lịch theo giờ. | Giá, bộ lọc và Flash Sale đổi đúng mốc giờ Việt Nam. |
| GG-04 | Chạy chương trình danh mục và sản phẩm chồng giờ. Tạm dừng chương trình đang thắng. | Mỗi SKU nhận một giá thấp nhất. Khi tạm dừng, hệ thống dùng chương trình còn hiệu lực hoặc giá SKU trước chương trình. |
| GG-05 | Lọc sản phẩm đang giảm qua nhiều trang và mở Flash Sale. | Tổng kết quả và phân trang khớp. Thẻ lấy giá giảm, giá gạch ngang và phần trăm từ cùng SKU. Flash Sale hiển thị đúng sản phẩm. |
| GG-06 | Để ưu đãi hết hạn hoặc thay đổi số lượng sau checkout preview rồi đặt hàng. | Báo giá được kiểm tra lại. Khi tiền thay đổi, cần xác nhận giá mới trước khi giữ tồn hoặc tạo thanh toán. |
| GG-07 | Tạo đơn thành công, cho chương trình hết hạn, rồi kiểm tra callback, hóa đơn và hoàn một phần. | Các số tiền dựa trên snapshot đã chốt. Callback lặp giữ nguyên kết quả, hoàn tiền dựa trên số lượng và giá thu thực tế của dòng. |
| GG-08 | Thử tài khoản khách truy cập API admin, hai admin cùng sửa, và đọc đơn cũ sau migration. | Khách bị từ chối. Phiên bản cũ bị báo xung đột. Đơn cũ vẫn đọc và hiển thị đúng. |

## 4. Triển khai và vận hành

Môi trường dùng `.env.phase10.local` đang tắt Flyway cho Catalog và Sales. Áp dụng các migration chưa chạy theo thứ tự của từng service, đến [Catalog V9](../catalog-service/src/main/resources/db/migration/V9__stack_scheduled_discounts.sql) và [Sales V5](../sales-service/src/main/resources/db/migration/V5__snapshot_stacked_discounts.sql), trước khi cập nhật ứng dụng. Trong **Admin → Giảm giá**, bật **Cho phép cộng dồn** ở từng chương trình muốn kết hợp và xem trước giá. Các chương trình hiện có mặc định áp dụng riêng.

- [ ] Chạy migration và luồng nghiệm thu trên môi trường thử nghiệm. Giữ bằng chứng của GG-01 đến GG-08 cùng cấu hình chương trình đã dùng.
- [ ] Triển khai migration tương thích trước, rồi Catalog, Sales, Gateway và hai frontend. Chỉ kích hoạt chương trình sau khi kiểm tra các phiên bản đang triển khai dùng cùng hợp đồng báo giá.
- [ ] Chạy thử một chương trình ngắn trên một sản phẩm đại diện. Kiểm tra storefront và đối chiếu một đơn thử từ báo giá đến thanh toán. Theo dõi lỗi tính giá, xung đột lúc đặt hàng và chênh lệch số tiền thanh toán.
- [ ] Nếu cần dừng giá ưu đãi mới, tạm dừng chương trình và kiểm tra storefront cùng báo giá giỏ đã cập nhật. Với lỗi ở bản triển khai, quay về phiên bản ứng dụng tương thích sau khi xác nhận phiên bản đó đọc đúng các đơn đã chốt có giảm giá. Giữ snapshot đơn và migration bổ sung để tiếp tục đối soát.

## 5. Tài liệu tham chiếu

- Mức giảm, phạm vi theo sản phẩm hoặc nhóm và lịch theo múi giờ cửa hàng. [Shopify Amount Off Discounts](https://help.shopify.com/en/manual/discounts/discount-types/percentage-fixed-amount)
- Quy tắc giá catalog, áp dụng theo điều kiện và các hình thức điều chỉnh giá. [Adobe Commerce Catalog Price Rules](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/catalog-rules/price-rules-catalog-create)
- Giá ưu đãi theo sản phẩm, lịch chạy và giá theo biến thể. [WooCommerce Product Editor](https://woocommerce.com/document/managing-products/product-editor-settings/)
