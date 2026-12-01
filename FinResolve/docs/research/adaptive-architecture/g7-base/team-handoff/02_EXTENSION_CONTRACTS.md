# 02 — Source map và hợp đồng mở rộng

Tất cả đường dẫn code dưới đây tính từ `FinResolve/backend/`. Các ví dụ chỉ minh họa API/contract đang tồn tại tại a06b3cd, không phải feature hoàn chỉnh hoặc quyền bật live.

## 1. Source map

| File/module | Điểm vào / trách nhiệm |
|---|---|
| app/monitoring/detectors.py, app/monitoring/recovery_planner.py | Detector/known pattern và điều kiện recovery trước đây |
| app/incidents/taskforce.py | Incident membership, role/grant, compatibility taskforce cũ |
| app/supervisor/service.py | process_next_supervisor_job(), enqueue/claim/retry/heartbeat/cancel, execution context, material continuation |
| app/models/incidents.py | AgentTask và trạng thái; adaptive_contract, adaptive_receipt và handoff_json |
| app/ai_core/adaptive_integration.py | enabled_for_case(), investigate(), run_cooperative_task(), enqueue_material_continuations(), proposal publication |
| app/ai_core/adaptive_tasks.py | InvestigationContract, claim/checkpoint/complete, CooperativeRead, plan_order(), canonical receipt validation |
| app/ai_core/adaptive_objectives.py | Objective, ObjectiveRule, ObjectiveRegistry, DEFAULT_OBJECTIVES, domain workflow, DELIVERY_REVIEW_TASKS |
| app/ai_core/adaptive_coordinator.py | Coordinator/workflow deterministic và báo cáo investigation |
| app/ai_core/agents/definitions.py, registry.py | Immutable AgentDefinition, registry, activation, prompt version/domain hooks |
| app/ai_core/agents/runtime.py, schemas.py | reason_once(), AgentStepDecision, bounded legacy runtime và typed output |
| app/ai_core/shadow_safety.py | PinnedShadowScope, scoped grants, safe aliases, managed reasoning/projection, B1 bridge |
| app/ai_core/task_graph.py, task_scheduler.py, schemas.py | ReadTaskSpec/TaskOutputRef, validate_read_task_graph(), ReadTaskScheduler |
| app/ai_core/shared_reads.py, observation.py, context_packet.py | Durable read admission/settlement, consumer, observation classification, sanitized context |
| app/ai_core/gemini_gateway.py, gemini_budget.py, gemini_store.py, gemini_types.py, gemini_provider.py, pricebook.py | Managed inference, profiles, quota, attempt reservation/intent/settlement, reference price |
| app/ai_core/telemetry.py, app/models/gemini.py, app/models/shared_reads.py | Execution scope và persistent accounting/receipts |
| app/connectors/read_tools.py, commerce.py, tool_contracts.py | Read tool allowlist, normalized source contracts |
| app/policy/recovery_skills.py, contracts.py, engine.py, executor.py | Skill selection, deterministic authorization và approved action execution |
| app/agent_console.py và CaseEvent | Product read model và trace; không giả lập thành công |
| tests/test_adaptive_base.py | Executable reference cho extension, reasoning handoff, concurrency, resume, stale/cancel, skill |

Nguồn pin: [ai_core](https://github.com/Phat-le2005/momo/tree/a06b3cd1f52e180b71af68e0afd58069179b6986/FinResolve/backend/app/ai_core), [tests](https://github.com/Phat-le2005/momo/blob/a06b3cd1f52e180b71af68e0afd58069179b6986/FinResolve/backend/tests/test_adaptive_base.py). 

## 2. Objective contract

`ObjectiveRule(objective, supports)` gắn một selector tất định với versioned Objective. Selector phải match duy nhất; nếu ambiguity hoặc unsupported, không tự chọn. Objective có code/version/detector/kind/severity, optional planner_agent, workflow, recovery_skill, task_generator/evaluate_tasks, allow_order_only và reasoning_tasks. task_generator/evaluate_tasks là cặp. Default registry gồm PAYMENT_SYNC (D01), PAYMENT_DELIVERY (D08), REFUND_REVIEW (D02). Intake mới vẫn cần routing server-side phù hợp và scope có thật.

Ví dụ rút từ executable extension test (không tự cấp source authority):
```python
from app.ai_core.adaptive_objectives import Objective, ObjectiveRule, ObjectiveRegistry
from app.ai_core.adaptive_tasks import CooperativeRead

objective = Objective(
    "SYNTHETIC_IDENTITY", 1, "EXTENSION", "IDENTITY_REVIEW", "LOW",
    recovery_skill=None,
    task_generator=lambda case, targets: (
        CooperativeRead(name="identity", role="lead", tool="get_order"),
    ),
    evaluate_tasks=lambda outcomes: (
        "NO_ACTION" if outcomes == {"identity": "OBSERVED"} else "WAITING_EVIDENCE"
    ),
)
registry = ObjectiveRegistry((
    ObjectiveRule(objective, lambda case, targets: case.type == "IDENTITY_REVIEW"),
))
```
Inject registry như test `test_registered_task_generator_and_evaluator_drive_unrelated_case` để kiểm chứng qua actual queue. Production registration cần wiring server-side dùng cùng registry cho intake và worker; không thay global registry của hệ thống bằng fixture. Evaluator hiện có disposition NO_ACTION / WAITING_EVIDENCE / REVIEW_REQUIRED; không biến evaluator thành executor.

## 3. Agent contract

AgentDefinition frozen, read-only, versioned prompt, allowed tools subset ALLOWED_READ_TOOLS, activation ENABLED/EXPERIMENTAL/DISABLED, bounded steps/replans/requests/tokens/time/tools/cost, stop conditions, output schema. AgentRegistry.register(), enable(), resolve(), register_domain_hooks() và register_output_schema() là điểm mở rộng hiện hữu. Custom context/evidence/result builders phải giữ contract và scope. Prompt thực tế phải có frontmatter đúng version và các mục bắt buộc của SystemPromptLoader; bypass validation chỉ dành fixture có kiểm soát.

Trong cooperative graph, REASON node có thể chỉ định optional agent_id đã đăng ký/enable; role/tool vẫn chịu shadow scope grants. Việc đăng ký agent mới không đồng nghĩa thêm tool hoặc role mới tùy ý: ShadowRole/ShadowRead/allowlist vẫn giới hạn active simulator lane. Không mở rộng grant trong prompt hoặc hardcode credential/model. Registry support cho role/domain mới cần test ở server-side routing; không tuyên bố mọi Agent definition đã dùng được mọi đường thực thi.

## 4. Task, B1 và handoff

Tên class hiện hữu vẫn là CooperativeRead dù có hai kind. Fields thực tế:
```text
name, role, kind=READ|REASON, tool, alternative?, agent_id?,
depends_on=tuple[str,...], when=ALWAYS|CONFLICT|CONSISTENT
```
- Bounded tối đa 6 nodes; tên duy nhất, acyclic, dependencies hợp lệ. READ không có alternative hoặc agent_id; conditional node cần dependency. REASON tool/alternative phải khác nhau và được phép.
- AgentTask root/children, contract/receipt/handoff, SupervisorJob id/claim token và world/case scope do server cấp. Không tạo queue hoặc lease manager riêng.
- B1 ReadTaskSpec dùng task_id, tool_name, args, arg_refs. Ví dụ Lead model trả graph gồm payment đọc bằng alias payment, order lookup tham chiếu output_field order_id từ task payment. Backend kiểm tra bound refs/offer list trước scheduler; không cho model tự chọn raw identifier.
- Handoff trao canonical evidence references và bounded facts, không trao credential, raw persisted payload, complaint text, hidden oracle. Handoff Finance/conditional Critic hiện là workflow đã đăng ký, không phải một hệ thống arbitrary task delegation hoàn chỉnh.
- Khi thêm objective hoặc task, dùng cùng typed receipts/authority; tránh duplicate logical reads/reasoning, kiểm tra material revision trước apply. Cancellation retire children chưa chạy; receipt/usage đã phát sinh giữ lại.

Ví dụ graph hiện có: xem DELIVERY_REVIEW_TASKS trong adaptive_objectives.py và `test_managed_reasoning_handoff_runs_through_supervisor`. Các branch consistent/conflict chọn Finance/Critic. B1 là read subgraph bên trong một quantum, không thay thế graph logical Incident.

## 5. Evidence và model boundary

Canonical link không phải UUID tùy ý. Physical attempt đã COMPLETE, observation OBSERVED_FACT, correct tool; consumer phải cùng case/run/scope. Tool result, policy hit, observation absence/error, hypothesis và current authoritative fact khác nhau. Reuse chỉ khi hợp lệ; cross-source reuse/revocation chưa đủ proof nên fail-closed. Không suy diễn tiền đã nhận từ SUCCESS label của test hoặc từ advisory content. Không gửi raw identifier/history/secret vào managed model wire. Whole-wire cap, input/output/thinking/total/cost constraints phải đi qua G1; không chỉ cap đoạn prompt text. Chi tiết overflow và mọi path còn mở.

Dùng ManagedGeminiAdapter và gateway fixture hiện hữu để test; không gọi API bên ngoài để chứng minh runtime. Role planning/synthesis sử dụng server-selected task profile. Tài nguyên budget authority phải giữ nguyên khi chuyển claim/worker. Không dùng local counter thay thế PG, không mở key pool/paid fallback tự động.

## 6. Skill / proposal / verification

RecoverySkillRegistry chọn descriptor đã đăng ký (version/action/source/preconditions). Hiện chỉ simulator contract đủ điều kiện, ví dụ LOCAL_MOCK_ORDER_SYNC_V1. Đăng ký descriptor mới không tạo action quyền mới. Policy phải kiểm tra exact binding, evidence source, version, amount/currency/ownership, approval, stale state. Executor thực hiện action đã duyệt, Independent Verifier đọc lại effect. Binding giả, nguồn shared/untrusted hay expired approval phải bị từ chối. Kiểm chứng `test_registered_recovery_variant_reaches_independent_verification`. Không dùng model hoặc skill callback trực tiếp write. Refund và AEA không nằm trong base đã kích hoạt.

## 7. Quy tắc thay đổi contract

Giữ compatibility default-off. Interface hiện tại là mốc phối hợp, không cấm cải tiến; thay đổi breaking contract phải đồng bộ với các caller và migration. Mỗi extension nên có test focused đi qua queue/registry thật. Không thêm nhánh đặc biệt vào Coordinator cho mỗi nghiệp vụ nếu registry đủ dùng. Đối chiếu [G0 interface freeze](../../g0/INTERFACE_FREEZE.md) và [guide gốc](../TEAM_EXTENSION_GUIDE.md).
