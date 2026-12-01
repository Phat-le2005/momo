# 01 — Kiến trúc, các luồng và nguyên lý thiết kế

## 1. Bài toán và định hướng

Budget-Aware Evidence-Driven Adaptive Multi-Agent Architecture nhằm xử lý Information Failure (thiếu/mâu thuẫn bằng chứng), Decision Failure (quyết định sai chính sách) và Execution Failure (thao tác không đạt trạng thái thật). Mục tiêu là đạt kết quả nghiệp vụ được kiểm chứng với tài nguyên hợp lý, không tối đa hóa số lượng Agent. Chưa có kết quả thực nghiệm chứng minh phương pháp luôn tốt hơn baseline.

Nguyên lý: Quiet When Healthy, Intelligent When Uncertain, Proactive When Necessary. Deterministic fast path khi bằng chứng đầy đủ; LLM chỉ tham gia khi cần. Coordinator điều phối bằng trạng thái, không thêm một LLM Supervisor gọi sau mỗi bước.

## 2. Luồng kiến trúc mục tiêu và hiện trạng

| Khâu | Trách nhiệm | Trạng thái tại a06b3cd |
|---|---|---|
| MiniStore / provider / telemetry | Nguồn trạng thái, sự kiện, ledger | Các nguồn hiện hữu; G7 active chỉ simulator |
| Continuous Monitor / detectors | Phát hiện ngoại lệ, dedup, correlation, triage | Có từ nền tảng trước |
| Known pattern + sufficient evidence | Kiểm tra điều kiện tất định | Có trong workflow Fast Path đã đăng ký |
| Verified Skill | Đề xuất recovery từ bằng chứng đúng scope | Đã kiểm chứng hai descriptor; chưa mở rộng quyền tài chính |
| Budget-aware Coordinator | Quyết định bước kế tiếp từ state và receipt | Durable READ/REASON graph đã hoạt động trong các workflow đã đăng ký |
| Lead | Bounded planning; tạo typed ReadTaskSpec và arg refs | Đã có test model qua managed G1, B1 typed dependency |
| B1 | Validate DAG, thực thi dependency-ready các reads | Dùng scheduler sẵn có, không có scheduler đọc thứ hai |
| Evidence state | Canonical physical attempts, consumer links, fact validity | Same-case scoped handoff hoạt động; cross-source reuse/revoke còn mở |
| Sufficiency / contradiction | Đánh giá nghĩa vụ, mâu thuẫn, không nhầm thành công HTTP với fact | Predicate cụ thể order/payment và refund; chưa phải engine tổng quát cho mọi nghiệp vụ |
| Specialist / Critic | Suy luận giới hạn trên evidence hợp lệ | Finance hoặc Critic theo điều kiện; không phải mọi role/workflow đều đã tích hợp |
| Wait / Review / Resume | Tạm dừng an toàn, khôi phục từ receipt đủ điều kiện | Material wakeup và một điểm resume đã có; provider-capacity wakeup và full crash matrix còn mở |
| Policy → Approval → Executor → Independent Verifier | Quyền hành động và kiểm tra effect | Giữ pipeline cũ; reasoning lane đang review-only |

**Luồng fast path:** Guardian/Case → ObjectiveRegistry → checks về exact scope, payment, amount/currency/version, refund/delivery → RecoverySkillRegistry → proposal → Policy → explicit Approval → Executor → Independent Verifier. Chỉ kết luận VERIFIED_RECOVERY khi kiểm chứng độc lập PASSED, không vì model nói thành công hoặc command HTTP 200.

**Luồng adaptive đã thực thi:** Objective được đăng ký → chạy workflow xác định ban đầu → nếu WAITING_EVIDENCE và có managed reasoning plan + flags → root AgentTask checkpoint các child READ/REASON → SupervisorJob claim → Lead reasoning qua G1 → validated B1 graph → canonical scoped receipts → Finance khi consistent hoặc Critic khi conflict → evaluator/Coordinator → review/wait. Test chính là Lead tạo graph payment-to-order, hai job claim khác nhau, model nhận aliases/flags được kiểm tra. Đây là đường investigation, chưa chứng minh mọi reasoning có thể tiến tới tự động proposal.

**Luồng refund review:** Objective REFUND_REVIEW sinh read graph: Lead đọc order và Finance đọc payment độc lập, Risk đọc refund history khi dependency hợp lệ. Không cấp quyền refund. 

**Chú ý:** adaptive_integration.investigate() vẫn gọi AdaptiveShadowCoordinator.run() để chạy workflow ban đầu/fast path; khi đủ điều kiện mới queue reasoning tasks. Không tuyên bố đã loại bỏ toàn bộ direct workflow hay tất cả tình huống đều đi qua một graph động tổng quát. Đường legacy giữ tương thích khi flag tắt.

## 3. Ba graph khác nhau

1. Evidence Graph: observation, fact, hypothesis, obligation, provenance, authority, validity. Quan hệ giữa bằng chứng và quyết định; có thể giữ lịch sử mâu thuẫn. Hiện thực hóa bằng scoped canonical records/receipts và context projection; không giả định đã có graph database hoặc đầy đủ cross-source graph.
2. Incident Task Graph: root/child AgentTask, logic dependency, role, kind, condition, status, receipt; SupervisorJob sở hữu queue/lease/cancel. Đây là graph điều phối công việc. Hiện tại bounded, đăng ký server-side, không phải arbitrary LLM-created multi-agent graph.
3. B1 Read Graph: ReadTaskSpec, TaskOutputRef, graph validation và ReadTaskScheduler. Chỉ phép đọc hợp lệ; typed dataflow tránh model tự bịa ID. Dependency-ready cho phép task C chạy khi A xong mà không chờ B độc lập. Không đưa acquisition có side effects hay financial write vào read graph.

Task SUCCESS != evidence SATISFIED != proposal authorized != verified recovery. LLM output là đề xuất, không là authority.

## 4. Model/G1 và tài nguyên

Luồng: Lead/Finance/Operations/Risk/Critic → model adapter/G1 Gateway → task profile → hierarchical budget admission → chọn project có quota/capability và key phù hợp → model/thinking/service tier → provider attempt → settle usage/cost → budget ledger + quota/health.

Mục đích là quản lý tài nguyên tập trung. Session/Incident/Task/Attempt cùng authority PostgreSQL. Logical turn khác physical request; retry, countTokens, thất bại và UNKNOWN phải được ghi nhận đúng loại. Không gán unknown cost thành zero hay trộn estimated/reference/billed usage. Model profile dựa trên task; managed path không cố định model theo tên Agent. Key trong cùng project không nhân quota; không tự chuyển sang paid fallback. Việc cấu hình các project/model/thinking/tier cụ thể phụ thuộc capability và quyền thật; các lựa chọn live chưa được nghiệm thu tại candidate.

Read budget qua G2 SharedReadAdmission và B1; model budget qua G1. Hai process đã được kiểm chứng overlap và last-slot admission. Không tạo semaphore local thay cho authority durable. Khi hết budget, dừng/chờ/review; resume không reset spend. Provider quota WAITING_CAPACITY tự thức dậy vẫn còn mở.

## 5. Lifecycle và an toàn

- Root pin session, incident link, case/version, objective version, world epoch, normalized intake fingerprint và source revision. Job ID/claim fence kiểm soát execution, không phải danh tính logic task.
- SupervisorJob claim bằng DB; không giữ transaction/row lock trong lúc chờ network/model. Root/children/checkpoint và queue đủ điều kiện được lưu durable.
- READ chạy trong phạm vi tool grant và B1/G2. REASON dùng registry, reason_once(), G1 và typed step. Lead có thể chọn read DAG đã validate. Kết quả được kiểm tra scope/current revision trước khi apply.
- Saved B1 plan được resume tại điểm đã chứng minh khi matching settled G1 attempt tồn tại và chưa có B1 admission của run. Không gọi lại model ở điểm đó. Nếu dispatch không xác định, lưu DISPATCH_UNKNOWN để review; không replay mù. Full post-receipt crash/apply vẫn chưa chứng minh.
- Evidence link kiểm tra canonical shared attempt và physical consumer same case/run/incident/epoch/tool; không dùng raw prompt hay ref do model tự chế. Handoff hiện dùng flags như payment_verified/conflicting_evidence, không truyền toàn bộ lịch sử.
- Material wakeup từ fingerprint simulator và Supervisor poll. Fingerprint không phải causal generation; ABA, read-set-sensitive invalidation, sibling exceptions còn mở.
- Tool scope, grant, source authority và currentness do backend xác minh. Shared/unsigned/untrusted receipt, Policy Intelligence hay critic opinion không được cấp quyền tài chính. Source binding/tenant/world không được suy ra từ model output.
- AEA có thể cập nhật ledger nên nằm ngoài B1 read-only và chưa bật. Không dùng provider thật để chứng minh simulator path.

Đọc thêm: [Architecture contract gốc](../ARCHITECTURE_CONTRACT.md), [G0 interface freeze](../../g0/INTERFACE_FREEZE.md), [G1](../../g1/HANDOFF.md), [G2 closure](../../g2/closure/HANDOFF.md), [source a06b3cd](https://github.com/Phat-le2005/momo/tree/a06b3cd1f52e180b71af68e0afd58069179b6986/FinResolve/backend/app).
