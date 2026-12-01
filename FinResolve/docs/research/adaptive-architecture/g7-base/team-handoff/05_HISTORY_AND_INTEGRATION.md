# 05 — Lịch sử kiến trúc, quyết định và tích hợp Git

## 1. Từ sản phẩm đến nghiên cứu

FinResolve phát triển từ SafeOps thành AI-native business risk/operations platform. Mục tiêu cạnh tranh không phải chatbot giải thích sự cố, mà thu thập bằng chứng, quyết định có kiểm soát và verify outcome độc lập. MiniStore cung cấp trạng thái/effects; Guardian continuous detection, Incident/Taskforce, Agent Console, Policy Intelligence và Playground đã tồn tại. Policy Intelligence là advisory retrieval có provenance; Policy Engine là deterministic authorization, không nhập hai tầng thành một.

Payment history: LOCAL_MOCK làm baseline; VNPAY PAY/IPN live sandbox nhưng QueryDR/refund còn hạn chế; Stripe sandbox có bằng chứng signed CLI webhook và listener-off Merchant Query độc lập, không đồng nhất query với signed callback; ZaloPay shared sandbox query-only product partial, không có owned merchant authority. Dual-provider merge bc40d7e, ZaloPay shared merge 617620e. Không tái mở provider work khi phát triển core. AEA (Agent-triggered external acquisition) đã được nghiên cứu, nhưng chưa kích hoạt; provider query có ledger effects, không thuộc B1 read-only.

## 2. G0–G7

| Giai đoạn | Mục đích / đóng góp | Checkpoint / tài liệu |
|---|---|---|
| G0 | Freeze interface và baseline; inventory model call paths, gaps | [G0 handoff](../../g0/HANDOFF.md), [interface freeze](../../g0/INTERFACE_FREEZE.md) |
| G1 | Unified managed gateway, durable attempts, budget/quota, usage/cost accounting | [G1](../../g1/HANDOFF.md), [hardening](../../g1/hardening/HANDOFF.md); historical 635bc348f1bbb4af0aa69e3841cafef948dba51b |
| G2 | Canonical evidence/read admission, provenance, scoped context, B1 bridge, causal/race checks | [G2](../../g2/HANDOFF.md), [closure](../../g2/closure/HANDOFF.md); historical 61479d007d2f591f856fad95a1b5a361e1509e48, 26/40 reported PASS, 14 open |
| G3–G4 | Isolated shadow vertical slice, deterministic fast path và bounded reasoning, safe stops | [vertical slice](../../vertical-slice/HANDOFF.md); historical 598799c811a10326db85ff97db3d19de1060d92c |
| G5–G6 | Actual Supervisor worker, product traces, scope fences, proposal/approval/verification | [product recovery](../../product-recovery/HANDOFF.md); 2635007ccaec43e4c3aa213b5437c35384deaec7 |
| G7 round 1 | AgentTask checkpoint/registry base, partial 1/12 | 19603ae6e9ae6f0cdffa9b0236542653af5fba82 |
| G7 round 2 | Durable cooperative read graph, concurrent read, wakeup, second skill, 3/12 | 1c81f58f1d8b6bf7fb300ae55c02c8e47534f46f |
| G7 dev base | Managed reasoning child, typed B1, conditional Finance/Critic, resume, model/read last-slot, 4/12 | a06b3cd1f52e180b71af68e0afd58069179b6986 |

G1 historical 42 required offline +6 hardening pass, A30/A31 deferred. G2 40 gates gồm B01–B18, C01–C14, X01–X08; 14 open được lưu trong matrix. Không tái-certify tất cả chỉ vì CI xanh. G7 dùng lại primitive đã có thay vì thêm scheduler/gateway/budget mới. Chốt development handoff khác full G7 acceptance.

## 3. Quyết định giữ nguyên

- Task-centric, evidence-driven, deterministic coordinator. Selective specialist/critic; không gọi LLM điều phối sau mọi bước.
- Ba graph tách semantics; read graph không có write hoặc provider acquisition. Context task-specific, scope, alias, whole-wire; không truyền toàn bộ chat, không đưa oracle.
- Budget hierarchical durable, logical vs physical accounting; same-project key không nhân quota, không hidden paid fallback. Causal resume không reset budget, uncertain outcomes giữ review.
- Registry mở rộng qua backend, typed grant/receipt; LLM không tự nâng quyền. Policy/Approval/Executor/Independent Verifier giữ authority.
- Default-off tương thích, additive migrations, không bypass scope/merchant/epoch/lease. Tài liệu và code là cùng contract; không tạo một runtime thứ hai.
- Nghiệm thu cơ chế trước chất lượng thuật toán; không tuyên bố hiệu năng/accuracy chưa đo. Benchmark V3 evaluator độc lập, không đụng holdout/oracle.

## 4. Git snapshot trước bàn giao

Repo Phat-le2005/momo. Nhánh research/adaptive-agent-g7-base HEAD a06b3cd; main d321538daafaa8dd6a8142df8d90d6b2d5abea17. GitHub compare ngày 01/12/2026: main là merge base, G7 ahead 55 / behind 0. Main đã chứa các thay đổi teammates về Agent Memory/Gemini/six-step trước đó. Không có PR mở tại thời điểm kiểm tra. Vì main là ancestor, không có divergent main commits cần hòa giải; phải kiểm tra lại khi merge thực tế nếu main/head thay đổi.

Nhánh research/benchmark-v3-source-backed vẫn riêng: compare với main cũ ahead 5 / behind 0; đối chiếu danh sách file compare trả về (300 mục, có thể bị giới hạn) không thấy giao với diff G7, **không phải chứng nhận không conflict toàn nhánh**. Không merge, chỉnh dataset/artifact hoặc thay thế branch đó trong lần bàn giao này. G7 đã có thay đổi benchmark V2 dùng chung và lịch sử nghiên cứu; V3 adapter vẫn mở. Các thay đổi local chưa push không thể kiểm tra từ GitHub.

Khi tích hợp tiếp: fetch main mới, kiểm tra merge-base/changed paths, xử lý conflict theo contract, không ghi đè teammate work. Chú ý shared files: adaptive_integration/tasks/objectives, agents/runtime/registry, G1 Gateway/budget, shared_reads, B1 scheduler, supervisor/service, migration, policy contracts, Compose và benchmark public interface. Chỉ đổi contract khi cần và test caller liên quan. Không force-push shared main; không xóa branch research hoặc rewrite history.

## 5. Filesystem, bảo mật và evidence

Tất cả code được phát triển trong canonical isolated checkout theo explicit write allowlist. 54 sentinel hashes theo handoff; Graphify incremental AST local, xác minh source/test, không commit generated graph. Sự cố filesystem ở G2 có containment nhưng phục hồi dữ liệu cũ chưa hoàn toàn chứng minh; giữ private recovery materials ngoài repo, không tự động restore hoặc quét/format đệ quy. Xem [G2 filesystem safety](../../g2/closure/FILESYSTEM_SAFETY_SUMMARY.md) và [G7](../FILESYSTEM_AND_GRAPHIFY.md). Không commit key, token, raw receipt nhạy cảm, env private, oracle/holdout hay chat transcript.

Bản bàn giao này chỉ bổ sung documentation cho code đã review. Quyết định gộp main không phải quyết định bật Coordinator hay deploy. Source baseline, 12 BASE gate, 112 Master conditions và 40 G2 gates tiếp tục là hồ sơ nghiệm thu. 
