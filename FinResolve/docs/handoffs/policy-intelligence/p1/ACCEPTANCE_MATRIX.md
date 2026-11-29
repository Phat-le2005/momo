# Nghiệm thu P1

Mã nguồn kiểm tra `9b35519229532db839b299279829fa07f6cac362`. FinResolve CI qua bốn job. Runtime Acceptance qua build, HTTP, OCR, volume và bài Playwright mới. Kết quả Playwright đầy đủ là 3 qua, 1 lỗi. Bài workspace cũ dùng locator khớp đồng thời tiêu đề và thông báo danh sách giao dịch trống. Artifact P0 đã ghi cùng lỗi. Pipeline qua `tee` báo thành công dù artifact có lỗi. Assertion cũ được giữ để reviewer thấy tình trạng baseline. [CI P1](https://github.com/Phat-le2005/momo/actions/runs/46289096801) · [Runtime P1](https://github.com/Phat-le2005/momo/actions/runs/46289096718) · [Runtime P0](https://github.com/Phat-le2005/momo/actions/runs/46283199318)

| Gate | Kết quả | Bằng chứng |
|---|---|---|
| A01 · Load corpus | PASS | Validator bundle và loader ứng dụng đọc 60/40, 72/44. Đối chiếu dữ liệu P0, 75 digest/citation, unique ref và source FK. |
| A02 · Dữ liệu bị sửa | PASS | Regression từ chối digest, nguồn luật trong decision row, URL có userinfo và owner state tự nâng. |
| A03 · Tokenization | PASS advisory | Ref cũ trả notice, ref mới giữ hai citation M03 và M08. Candidate luôn tách khỏi active resolver. |
| A04 · 1080/1081/1088 | PASS advisory | Correction lineage giữ ref cũ, V2 diễn giải theo mã. Không có endpoint mutation. |
| A05 · Pending/unknown | PASS regression | Policy execution, xét approval và recovery LOCAL_MOCK qua CI. Bản diễn giải mới còn pending owner review. |
| A06 · Luật/chỉ mục | PASS | L01 hiện metadata, không có policy quyết định tham chiếu. Trạng thái nguồn và owner được chiếu độc lập. |
| A07 · Anonymous | PASS | Chromium qua từ trang chủ. API meta 200 trên tiến trình có database URL không khả dụng. |
| A08 · Điều hướng | PASS local | Trang chủ, direct link/reload, back và URL bộ lọc qua Chromium. Command Center và SiteHeader có link; lượt Chromium P1 kiểm luồng từ trang chủ. |
| A09 · Nguồn dưới bản ghi | PASS | Test API duyệt cả hai snapshot và kiểm nguồn từng bản ghi. Chromium thấy external link với target/rel đúng. |
| A10 · Citation nhiều nguồn | PASS data | M04 và M07 có locator và claim mapping riêng. Detail tách diễn giải nguồn khỏi hướng dẫn. |
| A11 · Phiên bản M01 | PASS data | Giữ nhãn phiên bản quan sát và sự không chắc chắn. Các ngày quan sát không trở thành ngày hiệu lực. |
| A12 · Lazada | PASS | Chromium mở đối chiếu cả ref 24h và 48h. Cùng resolver trả `REVIEW_CONFLICT`. |
| A13 · Ghi nhận FinShop | PASS | V03 ẩn URL nội bộ. DTO bỏ binding selector. Ghi nhận lịch sử chỉ dùng trong phạm vi đã quan sát. |
| A14 · D01 | PASS | Test ref 1.0 có biên trước 20/11/2026 và liên kết 2.0. Loại nguồn mô phỏng và URL nội bộ null. |
| A15 · URL | PASS | HTTPS theo issuer host, từ chối URL có userinfo, fragment hoặc query redirect; rel an toàn trong Chromium. |
| A16 · Tìm kiếm/giới hạn | PASS | Hai truy vấn có và không dấu cùng thứ tự. 161 ký tự, page 0, size 51 và tham số merchant bị từ chối. Có màn hình empty/loading/error. |
| A17 · 7002/9000 | PASS | Hai tình huống trả chờ quan sát/chờ bằng chứng capture bằng fixture; cùng revision active. |
| A18 · Lịch sử mô phỏng | PASS | Hai phiên bản return cho khuyến nghị khác nhau và Lazada giữ conflict. |
| A19 · Input ngoài phạm vi | PASS | 404 scenario/ref/source không tồn tại, 422 input vượt giới hạn, POST trả 405. |
| A20 · Quyền private | PASS regression | Case, Incident và Agent Console từ chối anonymous. Approval và operator guard thuộc suite CI. |
| A21 · Context giả | PASS scoped regression | Chữ ký false không đáp ứng required fact. Resolver dùng phương thức từ context server và loại scope sai. |
| A22 · Run và lịch sử | PASS scoped regression | Test projection loại session, case, epoch và run khác. Liên kết chi tiết mang ref và revision đã lưu. |
| A23 · Private UI | PASS scoped regression | Ba bề mặt dùng cùng panel. CI chạy bộ Agent Console authorization và test projection incident. Chưa trình diễn trace live Gemini. |
| A24 · Responsive | PASS Chromium | 1440, 768 và 360 px, kiểm chiều ngang, ô tìm kiếm qua phím và accessible source link. |
| A25 · Internet HTTPS | NOT_VERIFIED | Chưa triển khai. Đã chứng minh browser local dùng cùng origin và không gọi API backend trực tiếp. |
| A26 · Causal recovery | PASS local | Stack cô lập dùng script nguyên bản với Commerce Worker poll 60 giây. App ghi `FINRESOLVE_RECOVERY_COMMAND`, `COMMAND_EXECUTION_VERIFIED`, `causal_chain_verified=true`. CI ghi `NATURAL_COMMERCE_WORKER`, causal chain false. |
| A27 · Provider | PASS scoped regression | Kiểm flags VNPAY/Refund false trước lượt Compose cô lập, chỉ dùng LOCAL_MOCK. |
| A28 · Live Gemini | NOT_VERIFIED | Không gọi live model trong P1. |
| A29 · Build/package | PASS | Next.js production, Docker API/Web/DB, Ruff, mypy, ESLint, TypeScript và CI bốn job. Corpus và sidecar có trong image phục vụ P1. |
| A30 · Snapshot/count | PASS | Meta và Chromium lấy số bản ghi/nguồn từ backend. Revision P0 và V2 khác nhau. Không có owner approval. |

Lượt test Windows đầu chạy từ thư mục backend đọc `.env` local, ảnh hưởng ca kiểm default secret. Chạy ca đó từ thư mục gốc cùng test public trên PostgreSQL riêng cho kết quả 10/10. CI chạy suite đầy đủ qua. 48 fixture phát triển P0 chỉ là bằng chứng độ phủ truy xuất. [Kiểm kê corpus](AUDIT.md)
