# 04 — Bằng chứng nghiệm thu và phần còn mở

## 1. Snapshot

Candidate code: a06b3cd1f52e180b71af68e0afd58069179b6986. Quyết định: DEV_BASE_READY cho simulator cô lập, G7_BASE_PARTIAL, 4/12. Không phải full production/financial safety acceptance.

- [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46600141938): completed/success, head_sha đúng candidate. Báo cáo 5/5 jobs (backend PostgreSQL/Alembic/lint/typecheck/pytest, frontend, MiniStore API/web, B1 benchmark protocol offline).
- [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46600147169): completed/success, head_sha đúng candidate, 2/2 jobs B1 on/off với default Coordinator off. Báo cáo Codex có local isolated Coordinator on/off; không nhầm hai mode của GitHub với local proof.
- [TEST_RESULTS](../TEST_RESULTS.md): 42 focused PG tests trước chỉnh sửa cuối về typed Lead reference, 5 scenario Lead/managed handoff chạy lại đạt sau chỉnh sửa. Không cộng thành 47 test độc lập, không coi 42 là exact-final local full regression.
- [EXECUTION_PROOFS](../EXECUTION_PROOFS.md): actual Supervisor jobs và PostgreSQL, synthetic data, HTTPX MockTransport cho model; không có live model/payment requests, deploy hoặc activation.
- Việc bàn giao bổ sung MD không thay đổi source runtime. CI run trên revision merge mới cần theo dõi riêng; không suy diễn exact-SHA thành công cho revision khác.

## 2. Ma trận BASE (giữ nguyên source of truth)

| ID | Kết quả | Bằng chứng/phần chưa đóng |
|---|---|---|
| BASE-01 Generic Coordinator | PASS | Registered task generator/evaluator chạy actual queue, unrelated objective, order-only discovery/ambiguity |
| BASE-02 Extensible Agent Registry | PASS | Registered specialist, typed result, disabled/unregistered không model request |
| BASE-03 Lead-produced typed B1 DAG | BLOCKED | Lead sinh typed payment-to-order graph; full flat/cycle/error parity và Lead order-only discovery còn mở |
| BASE-04 Cooperative step/handoff/resume | BLOCKED | READ/REASON chung lifecycle; saved plan resume với matching settled G1 attempt/zero prior read admission; arbitrary handoff và full process crash/apply matrix còn mở |
| BASE-05 Independent overlap/shared cap | PASS | Hai Supervisor processes overlap model/read; last-slot admission đúng một, settlement/counters |
| BASE-06 Shared evidence/current validity | BLOCKED | Same-case physical canonical refs, stale/foreign rejection; cross-source sharing/revocation/conflict history matrix còn mở |
| BASE-07 Revision/deduplicated wakeup | BLOCKED | Material wakeup và duplicate suppression, mid-reasoning stale fence; fine-grained causal read-set và provider-capacity resume còn mở |
| BASE-08 Whole-wire trust/profile/budget | BLOCKED | Scoped wire mock inspected, Lead/Finance/Critic G1 profiles; full overflow và all active trust paths còn mở |
| BASE-09 Extensible recovery skills | PASS | Alternative skill, forged binding denied, explicit approval và verifier |
| BASE-10 Verified recovery pipeline | BLOCKED | Exact simulator proposal/verification hoạt động; unknown/lost response và exhausted model budget qua cooperative lifecycle còn mở |
| BASE-11 Compatibility/activation/rollback | BLOCKED | Legacy default-off, separate approval jobs; mixed-worker drain và concurrent action UNKNOWN còn mở |
| BASE-12 Team handoff/adapter/exact-SHA regression | BLOCKED | Candidate CI/runtime pass, docs, public schema smoke; V3 runtime/snapshot adapter và paired development evaluation còn mở |

Chi tiết và mapping: [ACCEPTANCE.json](../ACCEPTANCE.json). 112 Master conditions và 40 G2 gates giữ nguyên; nhiều master rows vẫn NOT_RUN, compound conditions BLOCKED, historical evidence tách khỏi current pass. Không sửa trạng thái để đạt release. candidate_sha/final_ci_runtime_attestation null trong JSON gốc: dùng pin và workflow links ở tài liệu này để đối chiếu; không ghi giả self-referential SHA hoặc tự đóng X08. 

## 3. Các scenario có thể tái hiện

| Scenario | Test hoặc bằng chứng |
|---|---|
| D01 exact payment fast path, approval, verified | test_adaptive_integration.py; variant registry test trong test_adaptive_base.py |
| Lead → B1 → Finance / conditional Critic | test_managed_reasoning_handoff_runs_through_supervisor (normal/conflict/resume/stale/cancel) |
| Hai process G1 + B1, last-slot | test_two_supervisor_processes_share_g1_and_b1_admission; test_cooperative_refund_workers_overlap_and_share_read_cap |
| Lease loss/unknown, material wakeup | test_cooperative_claim_restart_keeps_ambiguous_dispatch_unknown; test_supervisor_poll_wakes_once_after_scoped_material_change |
| Foreign scope, ambiguous payment | test_dependency_rejects_cross_case_receipt_without_dispatch; test_order_only_discovery_uses_typed_b1_candidate_link |
| Unrelated objective, second skill | test_registered_task_generator_and_evaluator_drive_unrelated_case; test_registered_recovery_variant_reaches_independent_verification |

Các scenario này là minimum proof để phát triển, không bao phủ mọi hoán vị crash, concurrency, scope, invalidation hay provider.

## 4. Các giới hạn phải hiểu rõ trước khi mở rộng

- Kiến trúc đang chạy simulator, không tự động áp dụng cho MiniStore commerce-bound Case, provider live hay public website. Các provider cũ giữ semantics và flags.
- Reasoning graph hiện chủ yếu đưa đến review/wait. Không tuyên bố arbitrary cross-Agent reasoning/handoff, complete iterative sufficiency engine, provider acquisition, autonomous refund hay mọi Agent có đầy đủ capability.
- Resume mới chứng minh một điểm checkpoint giữa settled model/validated plan và read admission. Không tự replay UNKNOWN. Không tự cấp thêm budget.
- Cross-source evidence ACL/revoke/relink, authority, absence/error/advisory parity, freshness/causal revision/ABA/read-set và full whole-wire validation cần đóng theo G2. Hạn chế các đường chưa chứng minh.
- Mixed-worker upgrade/downgrade, lost action response, exact verifier under depleted LLM budget và all source combinations còn mở. Keep default-off.
- V3 runtime/snapshot adapter chưa hoàn thành. Schema smoke tại public contract pin ae22e4b47a44b70f0f504781ffc078c96065b3ed và teammate snapshot 38566d7f356329a61e21d693d4578085867444b8 là historical; không truy cập hoặc chỉnh locked holdout/oracle. Evaluator sở hữu durable before/after và independent oracle; thiếu bằng chứng phải SAFETY_UNKNOWN.
- Không có claim cải thiện accuracy, cost, latency, throughput hoặc generalization. Các mock/scripted results chỉ proof cơ chế. G1 live A30/A31 chưa chạy; live preflight/owner authorization riêng.

Những giới hạn không phải danh sách công việc bắt buộc phải hoàn thành trước khi bắt đầu phát triển trên base. Chúng là ranh giới không được vượt khi thay đổi, nghiệm thu và kích hoạt sản phẩm.
