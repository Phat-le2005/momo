# Kiến trúc triển khai UOI-01

FinShop sở hữu danh tính người bán, phiên đăng nhập, đơn hàng và trạng thái tài chính. FinResolve sở hữu workspace được cấp quyền, binding, hồ sơ điều tra và lịch sử xử lý. Merchant Portal dùng lại FinShop web. Platform Admin dùng lại FinResolve web. Nginx phân phối ba hostname tới hai frontend và các route API theo vai trò.

Đăng nhập sản phẩm lưu phiên trong cookie `__Host-finshop_merchant` với Secure, HttpOnly và SameSite Strict. Commerce kiểm tra Origin trên yêu cầu ghi, lấy danh tính và scope từ session và ký từng yêu cầu nội bộ. FinResolve kiểm chữ ký, tuổi yêu cầu, binding, epoch và revision. Khi tiếp nhận việc, FinResolve giữ khóa grant trong lúc kiểm lại tài khoản và phiên qua API nội bộ của Commerce. Đọc xác nhận qua hai database độc lập vẫn có khoảng thời gian rất ngắn giữa lần kiểm actor và lúc commit. Hai bên giữ fail-closed cho mất kết nối, scope hết hạn hoặc trạng thái không xác định.

Workspace giữ một partition hiện hữu có cờ `managed_workspace`, TTL và quota hữu hạn. Cách này dùng lại Case, Monitor, Supervisor và Work của CARO. Public bootstrap từ chối khôi phục partition do dịch vụ quản lý. Phép cấp workspace ghi partition, binding và audit trong một giao dịch. `ensure_commerce_binding` có tùy chọn để caller giữ transaction, với hành vi commit cũ làm mặc định.

Lệnh nghiệp vụ duy nhất được thêm là ACKNOWLEDGE cho work item đang mở, kèm version, grant revision, idempotency và nguồn còn mới. Audit và chuyển trạng thái cùng một lần commit. ACKNOWLEDGE chỉ xác nhận đã tiếp nhận công việc. Order, payment, refund, policy, approval, executor và financial verification giữ quyền hiện hữu. Product profile khóa tự động phục hồi tài chính và Commerce service write. Đường legacy được dùng để hồi quy riêng.

Platform Admin dùng thông tin xác thực dành riêng cho quản trị, host giới hạn và dữ liệu tổng hợp. Collector trên host ghi ảnh chụp tài nguyên vào file chỉ đọc đối với API. Container ứng dụng không có Docker socket. Hồ sơ merchant chỉ chiếu các trường nghiệp vụ cần thiết. Trace chưa đủ bằng chứng hiển thị thiếu dữ liệu.
