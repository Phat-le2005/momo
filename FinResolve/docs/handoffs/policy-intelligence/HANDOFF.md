# Policy Intelligence của FinResolve

**P0 sẵn sàng review** tại commit mã nguồn `0959ab52c1eea54d9932135529f8574779116027`. Cả bốn job FinResolve CI và Runtime Acceptance đã qua. Trên cùng cây code, stack LOCAL_MOCK cô lập ghi `FINRESOLVE_RECOVERY_COMMAND` và xác minh chuỗi nhân quả. Artifact GitHub ghi Commerce Worker tự recovery trong Experiment D. [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46283199390) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46283199318)

P0 được review tại `96cab281c2df44c11d0ce510776ac6c4fd45466a`. Commit hardening `4e8162ed3bb36a25b3a25e3cf8a7ecb3ce8f6184` trên `feat/policy-intelligence` đã tích hợp `main` tại `e351e6f04f1e4101407e762045e69722e9c64385`. Cả hai workflow GitHub của commit hardening đã qua. Experiment D trong CI ghi nhận Commerce Worker tự khôi phục; causal recovery do FinResolve được xác minh ở lượt local có kiểm soát. [Commit hardening](https://github.com/Phat-le2005/momo/commit/4e8162ed3bb36a25b3a25e3cf8a7ecb3ce8f6184) · [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46255575403) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46255575405)

## Runtime hardening

Run CI cũ trả HTTP 500 ở `POST /api/v1/experience/scan`. Artifact của run chỉ có danh sách container. Trên stack cô lập lấy source đúng SHA cũ, kịch bản tuần tự qua. Với scan đồng thời trong lúc có đơn LOCAL_MOCK đã trả chưa đồng bộ, API trả 500 và backend log ghi `psycopg.errors.DeadlockDetected`. Khi xác minh recovery, `record_activity` giữ khóa `supervisor_states` rồi ghi `supervisor_activities`, cần khóa khóa ngoại `KEY SHARE` trên `demo_sessions`. Luồng tạo case giữ `FOR UPDATE` trên cùng session và chờ update supervisor state.

Đường khóa này đã tồn tại nguyên vẹn trên baseline trước tính năng và trên `e351e6f`. Đây là lỗi cạnh tranh baseline tái hiện được ở cùng endpoint. Traceback của chính request CI cũ không còn trong artifacts nên nguyên nhân của request đó chưa đối chiếu được tuyệt đối. Bản sửa dùng `FOR NO KEY UPDATE` cho kiểm quota tạo case ở cả scan pull và luồng nhận sự kiện push. Cả hai vẫn tuần tự hóa các lượt tạo case cùng session và cho phép kiểm FK đồng thời. Điều kiện recovery, causal proof và assertion dùng đúng Runtime Acceptance hiện có. [Run lỗi cũ](https://github.com/Phat-le2005/momo/actions/runs/46253427448)

Sau khi tích hợp Signature Experience qua main, Runtime Acceptance có thêm một HTTP 500 tại cùng endpoint. Stress LOCAL_MOCK trên commit `7293d6c` tái hiện một vòng khóa khác. Scan giữ khóa binding rồi chờ khóa case tại `_enqueue_reinvestigation_on_existing_case`. Worker giữ khóa case rồi chờ kiểm khóa ngoại từ `recovery_commands` tới binding. Bản sửa dùng `FOR NO KEY UPDATE` khi scan kiểm lease và world epoch của binding. Case lock, lease fencing và advisory lock theo binding vẫn được giữ. GitHub chạy lại commit trước bản sửa và qua, cho thấy lỗi phụ thuộc trình tự thực thi. [Lượt lỗi](https://github.com/Phat-le2005/momo/actions/runs/46282180494/attempts/1) · [Lượt chạy lại](https://github.com/Phat-le2005/momo/actions/runs/46282180494/attempts/2)

## Conflict resolution

- `ai_core/context.py` giữ tool schemas và quy tắc intent, requested reference, replan của main cùng dữ liệu policy advisory riêng.
- `ai_core/runtime.py` giữ `ERROR`/timeout ở `UNKNOWN`, giữ proposal guard và replan. Lookup thành công là `HYPOTHESIS`. Runtime dùng intent từ bộ phân tích nghiệp vụ để chọn operation tra cứu, giữ case type làm fallback khi intent chung. Provider, merchant, phiên và phạm vi vẫn đến từ nguồn đã được server xác thực.
- `connectors/read_tools.py` giữ dispatch validation, đưa `get_policy` qua cùng validator và model `PolicyLookupArgs`. `query`, `category`, `topic` và `top_k` là bốn input hợp lệ. Mọi trường tự khai authority hoặc scope bị từ chối, kể cả khi giá trị null.

## Tích hợp UI với Signature Experience

Main đã nhận Signature Experience tại `97dab32`. Bản feature cập nhật lấy main tại `e89a728d1652192c14013291e9e4663b899a1c48`, gồm Agent Console và Signature Experience đến `d27b337`. Conflict ở context giữ compact facts của main và bổ sung policy observation. Tool contract giữ schema PolicyLookupArgs và các tool mới. Supervisor giữ deterministic triage cùng fencing của main, truyền citation từ plan đã kiểm chứng vào lượt recovery sau điều tra. Hai quota lock hoạt động cùng advisory binding lock của main.

CasesWorkspace giữ panel **Căn cứ chính sách** với CaseEvent theo cùng run. Agent Console có envelope theo session, world epoch và run. Owner có thể dùng `metadata.policy_lookup` từ `TOOL_READ_COMPLETED` và `metadata.cited_policy_refs` từ `AI_PLAN_GENERATED` để nối component vào AgentDetailInspector. Ghép theo cùng `run_id` và hiển thị riêng phần enforcement hiện có. IncidentDetailDrawer có thể dùng projection khi API incident cung cấp dữ liệu theo đúng case và quyền. Việc render panel trong Agent Console và IncidentDetailDrawer còn mở.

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
