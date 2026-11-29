# Policy Intelligence của FinResolve

Feature branch `feat/policy-intelligence` được triển khai và kiểm thử từ `8f4138d7740a19b6fdb33b02612702f9fae73487`. Dùng `git rev-parse HEAD` trên nhánh review để lấy SHA bàn giao.

Trong lúc triển khai, `origin/main` tiến tới `e351e6f04f1e4101407e762045e69722e9c64385`. Kiểm tra merge ba chiều chỉ đọc ghi nhận conflict ở `ai_core/context.py`, `ai_core/runtime.py` và `connectors/read_tools.py`. Khi tích hợp, giữ schema input tool và các guard mới của main về refund intent, requested source và error handling, rồi nối phần scope và trace của policy. Chưa chạy nghiệm thu trên cây đã giải conflict.

Nhánh Signature Experience tiến từ `13097f33` tới `aa61b3f2`. Chồng lấn ở ContextBuilder, model adapter, Supervisor và CasesWorkspace. Giữ renderer, giới hạn token và thiết kế workspace của nhánh đích, rồi nối lại component vào sự kiện tương ứng.

## Luồng triển khai

- `backend/app/knowledge/` giữ 60 policy research records, schema, 40 nguồn, loader kiểm toàn vẹn, bộ lọc ngữ cảnh và fixture server-side. Corpus được đóng gói cùng backend qua package-data.
- `get_policy` giữ `rules`, `policy_version` và source mode cũ, thêm `policy_lookup`. Runtime dùng kết quả đọc Order/Payment hiện tại để tìm nguồn, lưu lookup riêng và kiểm citation. Scope không lấy từ args. Với MiniStore VNPAY, runtime đọc cờ QueryDR từ endpoint capability nội bộ cùng binding.
- `Plan.policy_refs` là field tùy chọn giới hạn 4 phần tử. Trace được persist qua `TOOL_READ_COMPLETED.policy_lookup` và `AI_PLAN_GENERATED.cited_policy_refs`. Reference lạ bị bỏ khỏi trace và có bộ đếm; evidence policy dùng nhóm `HYPOTHESIS` để tương thích schema.
- RecoveryPlanner dùng chung bộ lọc và ghi phiên bản authority từ `app.policy.contracts`. Trace supervisor tách `retrieved_policy_refs` khỏi citation của Agent. CasesWorkspace dùng component riêng để hiện nguồn, phạm vi, phiên bản, mâu thuẫn và bước điều tra được đề nghị.

## Chạy demo

1. Khởi động FinResolve bằng môi trường local theo [Competition Demo Runbook](../../COMPETITION_DEMO_RUNBOOK.md). Giữ `DEMO_RULES` và `LOCAL_MOCK` cho lượt trình diễn mô phỏng.
2. Tạo demo session qua `POST /api/v1/demo/sessions`. Dùng token session trong header `X-Demo-Session` của các GET dưới đây.
3. Mở `/api/v1/demo/policy-reference/momo-capture` hoặc `momo-pending` để xem bước chờ xác minh. Hai tình huống dùng dữ liệu mô phỏng do backend chọn.
4. So sánh `/api/v1/demo/policy-reference/return-v1` và `return-v2`. Cùng tám ngày kể từ giao hàng nhưng ngày đặt hàng nằm ở hai phía ranh giới phiên bản nên kết quả gợi ý khác nhau. `lazada-conflict` trả cả hai FAQ và yêu cầu xem xét phạm vi.
5. Với hồ sơ có lượt điều tra, mở trang Cases rồi mở **Căn cứ chính sách** trong trace. Test tích hợp dùng cùng case VNPAY thiếu IPN với và không có policy trong planner context để đối chiếu lựa chọn bước kế tiếp. Xem tên test và kết quả tại [ma trận nghiệm thu](ACCEPTANCE_MATRIX.md).

Chạy riêng benchmark từ thư mục backend bằng `python -m scripts.benchmark_policy_intelligence`. [Bằng chứng benchmark](benchmark.json) ghi chỉ số truy xuất trên tập phát triển.

Đọc [kiểm tra nguồn](SOURCE_REVIEW.md), [quyết định thiết kế](DECISIONS.md) và [kết quả nghiệm thu](ACCEPTANCE_MATRIX.md).
