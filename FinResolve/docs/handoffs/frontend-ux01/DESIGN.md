# UX01 — Thiết kế

Baseline `e4679590c10e0604c480add1c035c7cd1ffe9ffb`. Chromium trên Compose riêng với hai PostgreSQL, LOCAL_MOCK và DEMO_RULES. Đã mở ảnh Tổng quan 1440, Work 390, cửa hàng 1440, checkout 390 và Merchant 1440.

## Vấn đề quan sát được

- Tổng quan dùng hơn 200 px đầu tiên cho six-step. Việc ưu tiên nằm sau demo và dải KPI. Lối vào vận hành cần đưa trạng thái và công việc lên trước.
- Work trên mobile chia một nhiệm vụ đọc thành nhiều khung và nhóm chữ nhỏ. Reset nằm cạnh Quét dù mức tác động khác nhau.
- Header cửa hàng 1440 làm nhiều nhãn điều hướng xuống hai dòng. Tại 390, nhãn môi trường và tên kênh bán tách dòng gây chiếm lề.
- Checkout mobile ghi chú demo dài và nút điều hướng cố định cạnh form. Tăng tương phản cho trường nhập và làm rõ điểm hành động.
- Merchant có chín mục đồng cấp và tám thẻ đồng cỡ. Nhóm theo công việc, đưa việc cần làm lên cạnh chỉ số nguồn.

## Hướng thiết kế

FinResolve dùng nền slate `#f5f7fa`, rail `#f9fafc`, chữ `#17243d`, hành động `#2056c8`, phân cách `#dce3ed`, chữ phụ `#4c5b70`. FinShop dùng nền `#f7f7f9`, chữ `#171825` và sắc mua hàng `#c51f48`. Giữ Be Vietnam Pro và ảnh fixture. Tiêu đề 24–30 px, nội dung 14 px, mục thao tác 38 px desktop và 44 px mobile. FinResolve dùng rail 226 px và drawer native. Bảng, danh sách và panel 12 px dẫn thứ bậc. FinShop giữ vùng LIVE đậm. Merchant dùng cùng nhận diện với mật độ cao hơn storefront.

## Kiến trúc thông tin

- Tổng quan, Việc cần xử lý, Sự cố, Giám sát, Giao dịch & đối soát, Báo cáo. Guardian có lối vào riêng. Kho chính sách, Demo và công cụ kỹ thuật nằm dưới tuyến vận hành.
- Work giữ nguồn đề xuất, Incident và công việc MiniStore riêng. Đề xuất dẫn vào đúng Case. CARO chia khung nhìn Work, Health và Settlement của cùng route.
- Demo có nơi riêng cho six-step. Tổng quan có `?case=` vẫn mở đúng hồ sơ. Nguồn trace và session tiếp tục do trang sở hữu.
- FinShop giữ năm điểm đến và trạng thái route con. Checkout, LIVE, order và return giữ URL, scope, idempotency và quyền. Merchant nhóm bán hàng, LIVE, tài chính/hỗ trợ, hệ thống.

Dùng hàng đợi từ Linear, thứ tự bằng chứng và hành động từ Stripe, list/detail từ Shopify và phân vai trace/inspector từ Langfuse. Giữ biểu mẫu native và nhận diện của dự án. [Linear](https://linear.app/docs/triage) · [Stripe](https://docs.stripe.com/disputes/responding) · [Shopify](https://help.shopify.com/en/manual/fulfillment/managing-orders/managing-order-details) · [Langfuse](https://langfuse.com/changelog/2025-03-19-new-trace-view)

## Điều chỉnh sau khi xem bản thử

Ảnh 390 cho thấy dải KPI có một nửa ô trống và tiêu đề ở thanh công cụ bị ngắt hai dòng. Ô cuối nay dùng toàn bộ hàng và tiêu đề chính nằm trong nội dung. Dossier vẫn bị cắt nút Bằng chứng ở 390 sau lượt thử đầu, nên cụm thao tác được cho phép xuống dòng theo chiều rộng của panel. Agent Console trên mobile rút header dùng chung còn một hàng, còn nguồn, run và thao tác trace vẫn ở trong console.
