# Public Policy & Knowledge Center P1

Mở **Chính sách & tri thức** trên trang chủ FinResolve hoặc trong Command Center. Kho tra cứu cung cấp danh sách, bộ lọc có URL chia sẻ, hồ sơ theo phiên bản, danh mục nguồn, đối chiếu các mốc khác nhau và năm tình huống mô phỏng. Khách xem kho công khai mà không cần tạo phiên làm việc. Đây là nghiên cứu độc lập của FinResolve.

Mã nguồn nghiệm thu `9b35519229532db839b299279829fa07f6cac362`. Cả bốn job FinResolve CI qua. Runtime Acceptance qua build, HTTP, OCR và volume. Playwright của Policy Center qua. Artifact ghi một lỗi locator trong bài workspace đã có trên P0, dù workflow báo thành công. Lượt LOCAL_MOCK cô lập xác minh FinResolve thực thi lệnh recovery và kiểm hậu điều kiện. [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46289096801) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46289096718)

## Phạm vi

- Nhánh `feat/public-policy-center` bắt đầu tại P0 `267285d783c57486eaef703f85eddd08b301d689`. Tại thời điểm tạo nhánh, `main` là `e89a728d1652192c14013291e9e4663b899a1c48` và chưa chứa P0.
- Agent và Playground chỉ dùng snapshot P0. Bản xem trước V2 được đánh dấu ứng viên, gồm 12 bản bổ sung và ba bản hiệu chỉnh có ref mới. Quyết định chấp thuận công bố và kích hoạt chính thức thuộc owner. [Kiểm kê corpus](AUDIT.md)
- Case Workspace, Agent Console và chi tiết sự cố dùng panel chung. Chỉ ghép lookup và citation trong cùng lượt chạy và epoch đã truy cập được. Liên kết công khai được ghim theo ref và revision. Hiệu lực giao dịch vẫn lấy từ Policy Engine và nhật ký thực thi.

## Mở bản chạy

Trong Compose, Next.js gọi API read-only theo `FINRESOLVE_POLICY_API_ORIGIN=http://api:8000`. Khi chạy riêng frontend, đặt biến **phía server Next.js** này thành origin nội bộ có thể truy cập được. Mở `/policies` trên origin đã phục vụ website FinResolve. Trình duyệt không cần gọi backend trực tiếp, gửi token hoặc bật CORS cho kho này.

Triển khai ngoài máy local cần owner phê duyệt và cấu hình web HTTPS với backend nội bộ, ví dụ thông qua mạng Compose hiện có. **PUBLIC_DEPLOYMENT_NOT_VERIFIED**. Không có Tunnel hoặc lần deploy mới trong nghiệm thu P1.

## Ảnh Chromium local

[Thư viện](evidence/policy-library.png) · [Chi tiết](evidence/policy-detail.png) · [Đối chiếu Lazada](evidence/policy-compare.png) · [Mô phỏng](evidence/policy-playground.png) · [Bản xem trước V2 trên mobile](evidence/policy-mobile.png)

[Ma trận nghiệm thu](ACCEPTANCE_MATRIX.md) · [GitHub Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpublic-policy-center)
