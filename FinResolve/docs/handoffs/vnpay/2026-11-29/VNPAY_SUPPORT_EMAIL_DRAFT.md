# Dự thảo email hỗ trợ VNPAY

**Người nhận** `kythuatctt@vnpay.vn`

**Tiêu đề** Nhờ kiểm tra quyền QueryDR 2.1.0 trên Developer Sandbox và hỗ trợ nghiệm thu dự án sinh viên

Kính gửi Bộ phận Kỹ thuật Cổng thanh toán VNPAY,

Em đại diện nhóm sinh viên phát triển FinShop / FinResolve AI. Nhóm sử dụng Developer Sandbox đăng ký qua `https://pay.vnpaytest.vn/dev-registration`. Nhóm đã kiểm thử PAY, nhận IPN có chữ ký hợp lệ và nhận Return về cửa hàng. Nhóm cần QueryDR để đối chiếu những giao dịch thiếu IPN hoặc có dữ liệu mâu thuẫn.

Khi gửi POST JSON `vnp_Command=querydr` phiên bản 2.1.0 tới `https://sandbox.vnpayment.vn/merchant_webapi/api/transaction`, nhóm nhận HTTP 200 với `vnp_ResponseCode=99` và thông báo `Unexpected error`. Các lượt đối chứng có capture chỉ trả hai trường mã và thông báo, thiếu chữ ký. Nhóm đã đối chiếu mã tham chiếu và thời điểm tạo từ PAY gốc, kiểm tra HMAC-SHA512 trên JSON gửi đi và tái lập bằng mẫu Python chính thức của VNPAY cùng một client Node độc lập. Kết quả vẫn giống nhau.

Nhờ anh/chị hỗ trợ xác nhận các điểm sau.

1. Terminal tự đăng ký qua Developer Sandbox hiện có quyền QueryDR không? Quyền QueryDR có thể cấp riêng cho Terminal hiện tại hay cần Terminal hoặc tài khoản SIT khác? Nếu có quy trình kích hoạt hợp lệ chỉ trên Sandbox, nhờ anh/chị cho biết các bước và thông tin cần chuẩn bị.
2. Với giao dịch PAY thực hiện trên `sandbox.vnpaytest.vn`, endpoint POST QueryDR nêu trên có đúng môi trường giao dịch cho Terminal được cấp qua cổng đăng ký mới không? Có yêu cầu đăng ký IP outbound, giá trị `vnp_IpAddr` cụ thể hoặc giới hạn thời gian tra cứu không?
3. Khi phản hồi là 99 và thiếu chữ ký, anh/chị có thể đối chiếu log để xác định request vướng quyền Terminal, định tuyến môi trường, chính sách IP hay nguyên nhân khác không? Nhóm có thể cung cấp thời điểm gọi và mã request qua kênh phù hợp nếu anh/chị cần.
4. Nếu Developer Sandbox chưa hỗ trợ, VNPAY có thể cấp Terminal Sandbox/SIT có QueryDR cho dự án sinh viên chỉ để nghiệm thu với giao dịch thử không? Nhờ anh/chị cho biết hồ sơ, đầu mối và điều kiện cấp quyền.

Mục tiêu của nhóm là xác minh giao dịch bằng QueryDR trong môi trường thử nghiệm. Nhóm chưa có nhu cầu kích hoạt Refund hoặc Production.

Cảm ơn anh/chị.

Trân trọng,

Đại diện nhóm FinShop / FinResolve AI
