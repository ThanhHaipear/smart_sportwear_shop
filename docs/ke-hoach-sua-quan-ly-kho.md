# Kế hoạch sửa quản lý kho cho shop đồ thể thao

## Mục tiêu và phạm vi

Quản lý số lượng theo từng SKU, ví dụ áo chạy bộ đen size M. Nhân viên biết đã nhập bao nhiêu, bán trực tiếp và bán online bao nhiêu, hàng nào được hoàn lại và hiện còn bao nhiêu. Mỗi lần nhập, xuất hoặc bán đều tra cứu được theo mã chứng từ và ngày giờ.

Bản đầu áp dụng cho một kho, gồm phiếu nhập, phiếu xuất bán trực tiếp, hai mẫu phiếu bán hàng, sổ kho và theo dõi tồn còn lại theo từng đợt nhập của SKU. Đơn online tiếp tục dùng luồng đặt hàng hiện có. Dữ liệu nhập và bán được ghi ngay từ bản đầu để dùng cho báo cáo tuổi tồn và ưu tiên bán hàng chậm ở giai đoạn sau. Giá nhập, giá vốn và phiên kiểm kê riêng để sau.

## Chứng từ và cách cập nhật tồn

| Chứng từ | Cách tạo | Ảnh hưởng đến kho |
| --- | --- | --- |
| **Phiếu nhập kho** | Nhân viên nhập ngày giờ nhận hàng, chọn một hoặc nhiều SKU, điền số lượng thực nhận và ghi chú nếu cần. Mỗi dòng lấy ngày giờ chung của phiếu làm mặc định và cho phép sửa nếu nhận khác giờ. | Chốt phiếu thì cộng tồn và tạo một đợt nhập cho từng dòng SKU, lưu ngày giờ thực nhận và số lượng của đợt đó. |
| **Phiếu xuất kho bán trực tiếp** | Nhân viên chọn ngày giờ bán và nhập các SKU cùng số lượng giao tại cửa hàng. | Chốt phiếu thì trừ tồn và tạo cùng lúc một phiếu bán hàng trực tiếp liên kết với phiếu xuất. |
| **Phiếu bán hàng trực tiếp** | Hệ thống lấy dữ liệu từ phiếu xuất đã chốt để nhân viên in hoặc xem lại. | Tồn được cập nhật qua phiếu xuất liên kết. In lại dùng cùng mã phiếu. |
| **Phiếu bán hàng online** | Hệ thống tạo từ đơn online sau khi đơn đã được ghi nhận trừ tồn thành công. Nhân viên xem và in từ chi tiết đơn. | Biến động kho phát sinh tại bước checkout đang trừ tồn. Dòng sổ kho tham chiếu mã đơn và từ đó tra được phiếu bán online. |
| **Hoàn hàng hoặc điều chỉnh** | Ghi nhận theo đơn, phiếu gốc và lý do. Với hàng đã giao, xác nhận số lượng thực nhận lại đủ điều kiện bán. | Ghi dòng cộng hoặc trừ tương ứng và giữ nguyên lịch sử của chứng từ gốc. |

Phiếu nhập và phiếu xuất trực tiếp có trạng thái **Nháp** và **Đã chốt**. Nháp sửa được và chưa đổi tồn. Khi chốt, hệ thống kiểm tra SKU và số lượng nguyên dương, sau đó cập nhật toàn bộ phiếu. Nếu một dòng xuất vượt tồn khả dụng, cả phiếu ở lại trạng thái nháp và hệ thống chỉ rõ SKU thiếu hàng. Tồn khả dụng bằng tồn hệ thống trừ số lượng đang giữ.

Mỗi chứng từ có mã duy nhất, thời gian nghiệp vụ và thời gian hệ thống ghi nhận. Ví dụ, nếu nhận hàng lúc 09:00 và chốt phiếu lúc 10:30, phiếu hiển thị cả hai mốc. Ngày giờ hiển thị theo giờ Việt Nam. Lịch sử phiếu kho hiển thị người lập hoặc người chốt. Với đơn online, thời điểm đặt đơn và thời điểm xác nhận biến động kho được lưu theo sự kiện tương ứng.

## Thời gian vòng đời hàng tồn

### Ghi nhận ngay từ bản đầu

- Mỗi đợt nhập lưu mã phiếu và dòng nhập, SKU, ngày giờ thực nhận, số lượng ban đầu và số lượng còn lại. Một SKU nhập nhiều lần có nhiều mốc ngày giờ riêng. Tuổi tồn được tính từ ngày giờ thực nhận đến thời điểm lập báo cáo.
- Khi bán trực tiếp hoặc online, hệ thống phân bổ số lượng bán vào các đợt còn hàng theo thứ tự nhập cũ trước (FIFO), rồi lưu số lượng đã trừ ở từng đợt cùng mã phiếu hoặc mã đơn. Nếu hai đợt cùng giờ, dùng thứ tự ghi nhận và mã đợt để chọn nhất quán. Bản đầu dùng FIFO để tính số dư theo đợt. Muốn số liệu khớp với hàng thực tế, nhân viên cần xếp và lấy hàng cũ trước.
- Khi hủy đơn đã trừ tồn trước bàn giao hoặc nhận lại hàng đủ điều kiện bán, hoàn về đợt xuất ban đầu nếu truy được và giữ ngày nhập gốc. Các khoản tăng tồn thiếu ngày nhập đáng tin cậy, gồm tồn khi mở sổ, vào nhóm **Chưa rõ ngày nhập**. Khi phân bổ xuất, dùng nhóm tồn mở sổ trước các đợt nhập mới để tránh đẩy phần tồn cũ về cuối. Nhóm này có số lượng riêng trong báo cáo và để trống tuổi tồn.
- Số dư của tất cả các đợt, kể cả nhóm chưa rõ ngày nhập, phải bằng tồn hệ thống của SKU. Phiếu kho, kết quả bán online và các dòng điều chỉnh phải cập nhật tổng tồn và số dư từng đợt cùng lúc. Điều chỉnh ghi lý do và đợt bị ảnh hưởng. Nếu điều chỉnh tăng và không xác định được đợt, dùng nhóm chưa rõ ngày nhập.

Ví dụ áo đen size M nhập **10 chiếc ngày 01/11** và **20 chiếc ngày 20/11**. Sau khi bán **6 chiếc**, báo cáo phải cho thấy còn **4 chiếc từ ngày 01/11** và **20 chiếc từ ngày 20/11**. Hai nhóm còn lại có tuổi tồn khác nhau dù chung SKU.

### Báo cáo và ưu tiên bán ở giai đoạn sau

| Chỉ số | Cách sử dụng |
| --- | --- |
| **Tuổi tồn theo đợt** | Hiển thị ngày nhập, tuổi tồn và lượng còn của mỗi đợt. Có thể nhóm theo 0–30, 31–60, 61–90 và trên 90 ngày. |
| **Tốc độ bán theo SKU** | Hiển thị số lượng bán ở cả hai kênh trong 30 ngày gần nhất, sau khi loại phần hủy hoặc trả của các giao dịch đó. Xem kèm tình trạng còn hàng trong kỳ để phân biệt bán chậm với hết hàng. |
| **Danh sách ưu tiên bán** | Lọc SKU còn khả dụng, có hàng tồn lâu và bán ít trong kỳ. Ngưỡng tuổi tồn và lượng bán đặt theo nhóm hàng. Nhân viên xem danh sách để ưu tiên trưng bày tại cửa hàng hoặc giới thiệu trên shop online. |

## Hai mẫu phiếu bán hàng

| Nội dung | Mẫu bán trực tiếp | Mẫu bán online |
| --- | --- | --- |
| Tiêu đề | **PHIẾU BÁN HÀNG TẠI CỬA HÀNG** | **PHIẾU BÁN HÀNG ONLINE** |
| Mã đối chiếu | Mã phiếu bán, mã phiếu xuất kho | Mã phiếu bán, mã đơn online |
| Thời gian và người liên quan | Ngày giờ bán, nhân viên lập phiếu. Tên khách có thể để trống. | Ngày giờ đặt đơn, tên người nhận và thông tin giao hàng lấy từ đơn. |
| Danh sách hàng | Tên sản phẩm, SKU, size, màu, số lượng giao tại quầy và tổng số sản phẩm. | Tên sản phẩm, SKU, size, màu, số lượng theo đơn và tổng số sản phẩm. |
| Nội dung riêng | Ghi chú giao tại quầy nếu có. | Phương thức thanh toán hoặc ghi chú giao hàng nếu đơn đã có dữ liệu. |
| Điểm xem và in | Chi tiết phiếu xuất trực tiếp hoặc danh sách phiếu bán. | Chi tiết đơn online hoặc danh sách phiếu bán. |

Phạm vi nghiệm thu của hai mẫu là thông tin hàng và số lượng. Nếu cần hiển thị số tiền trên mẫu online, dùng dữ liệu đã lưu trong đơn. Phần bán trực tiếp vẫn chốt được phiếu bằng SKU và số lượng. Phiếu bán online có mục đích đối chiếu giao dịch bán. Màn hình đóng gói và luồng hóa đơn hiện có tiếp tục phục vụ nghiệp vụ tương ứng.

## Sổ kho và báo cáo số lượng

- Lọc theo khoảng thời gian, SKU hoặc tên sản phẩm, loại biến động, mã phiếu hoặc mã đơn.
- Mỗi dòng hiển thị ngày giờ nghiệp vụ, ngày giờ ghi sổ, SKU, loại biến động, số lượng tăng hoặc giảm, tồn trước và sau, cùng mã tham chiếu có thể mở để xem chứng từ.
- Tổng hợp theo SKU gồm tồn đầu kỳ, nhập kho, bán trực tiếp, bán online, hoàn hàng, điều chỉnh và tồn cuối kỳ. Dùng thời điểm ghi sổ để tính theo kỳ và hiển thị ngày giờ nghiệp vụ để đối chiếu.
- Công thức: **Tồn cuối = Tồn đầu + Nhập − Bán trực tiếp − Bán online + Hoàn hàng ± Điều chỉnh.**

Ví dụ SKU áo đen size M có tồn đầu 20, nhập 30, bán trực tiếp 5, bán online 8 và nhận lại 2. Tồn cuối phải là **39**. Nhân viên có thể mở từng chứng từ để kiểm tra các số này.

## Thứ tự triển khai

1. **Dữ liệu kho và phiếu.** Bổ sung phiếu nhập, phiếu xuất và các dòng SKU trong `catalog-service`. Dùng lại `inventory_transactions` và thêm tham chiếu đến dòng phiếu hoặc đơn online. Với phiếu đã chốt, số tồn, biến động sổ và dữ liệu đủ để in lại phiếu bán trực tiếp được ghi trong cùng một giao dịch cơ sở dữ liệu. Lần bấm chốt hoặc yêu cầu gửi lại dùng cùng định danh để tránh ghi trùng. [API kho](../catalog-service/src/main/java/com/dunghaiquyen/catalog/api/AdminCatalogApi.java#L18) · [Cập nhật tồn kho](../catalog-service/src/main/java/com/dunghaiquyen/catalog/persistence/PublicCatalogRepository.java#L381)
2. **Đơn online và hoàn hàng.** Ghi biến động online cùng giao dịch xác nhận trừ tồn trong `catalog-service`, có mã đơn và SKU. Cấp mã phiếu bán online duy nhất theo đơn để khi xem hoặc in lại vẫn dùng cùng chứng từ. Đơn hủy trước bàn giao chỉ hoàn tồn nếu trước đó đã trừ. Đơn đã bàn giao chỉ cộng lại theo số hàng thực tế được nhận về và đủ điều kiện nhập lại. Dùng tham chiếu đơn hoặc phiếu trả để xử lý lặp an toàn. Trạng thái hoàn tiền phục vụ luồng thanh toán. [Checkout](../sales-service/src/main/java/com/dunghaiquyen/sales/domain/SalesDomainService.java#L32) · [Xác nhận giữ hàng](../catalog-service/src/main/java/com/dunghaiquyen/catalog/domain/InventoryReservationService.java#L69) · [Hủy đơn và xử lý trả hàng](../sales-service/src/main/java/com/dunghaiquyen/sales/persistence/SalesWorkflowRepository.java)
3. **Giao diện Admin và mẫu in.** Thêm thao tác **Tạo phiếu nhập** và **Tạo phiếu xuất bán trực tiếp** vào trang Tồn kho. Tạo màn hình chi tiết phiếu, sổ kho và mẫu in bán trực tiếp. Thêm mục **Phiếu bán hàng online** tại chi tiết đơn, với mẫu in riêng. [Trang Tồn kho](../frontend/admin/src/app/inventory/page.tsx) · [Giao diện quản lý đơn](../frontend/admin/src/components/orders/AdminOrdersClient.tsx)
4. **Mở sổ và kiểm thử.** Dùng tồn hiện có của từng SKU làm số dư tại mốc mở sổ. Giữ lịch sử cũ để tra cứu và dùng mốc mở sổ làm giới hạn bắt đầu đối với báo cáo đối chiếu đầy đủ. Khi tạo SKU mới có tồn ban đầu, ghi thêm dòng đầu kỳ cho SKU đó. Kiểm tra trường hợp bán online và bán trực tiếp đồng thời cùng một SKU. [Luồng tạo SKU](../catalog-service/src/main/java/com/dunghaiquyen/catalog/persistence/PublicCatalogRepository.java#L252)

Triển khai dữ liệu đợt nhập ở bước 1. Hoàn thành phân bổ theo đợt cho bán trực tiếp, bán online và hoàn hàng trước khi mở sổ ở bước 4. Báo cáo tuổi tồn, tốc độ bán và danh sách ưu tiên bán dùng dữ liệu đã tích lũy sau khi mở sổ.

## Tiêu chí nghiệm thu

- Lập phiếu nhập nhiều SKU, chốt và tra lại đúng số lượng, thời gian, mã phiếu và người chốt.
- Cùng một SKU nhập vào hai ngày khác nhau tạo hai đợt có ngày giờ và số dư riêng. Bán hết phần của đợt cũ thì số lượng xuất còn lại được trừ sang đợt kế tiếp.
- Khi hoàn hàng truy được đợt gốc, số dư đợt tăng đúng số lượng và ngày nhập gốc vẫn được dùng để tính tuổi tồn. Hàng chưa rõ ngày nhập hiển thị trong nhóm riêng.
- Chốt bán trực tiếp tạo phiếu xuất và phiếu bán trực tiếp liên kết. In lại dùng cùng mã phiếu và tồn chỉ bị trừ một lần.
- Đơn online trừ tồn một lần và có phiếu bán online dùng đúng mẫu, mã đơn và danh sách SKU. Một đơn chỉ có một phiếu bán online cho dù tải hoặc in lại nhiều lần.
- Hai mẫu in hiển thị đúng tiêu đề, mã tham chiếu và thông tin của kênh bán tương ứng.
- Phiếu xuất có một dòng thiếu hàng được giữ ở trạng thái nháp. Tồn tất cả SKU trên phiếu giữ nguyên. Khi hai kênh cùng bán một SKU, hệ thống không chốt vượt số lượng khả dụng.
- Hủy đơn chưa trừ tồn không làm tăng số lượng. Hủy đơn đã trừ trước bàn giao hoặc nhận lại hàng đủ điều kiện cộng đúng số lượng một lần và có dòng đối ứng trong sổ kho.
- Với bộ số liệu mẫu ở trên, sổ kho và màn hình tồn cùng cho kết quả **39**. Từ mỗi dòng báo cáo mở được chứng từ tương ứng.
