# FinResolve Adaptive Architecture — bàn giao nền tảng phát triển

**Ngày bàn giao:** 01/12/2026. **Code baseline đã nghiệm thu:** [a06b3cd1f52e180b71af68e0afd58069179b6986](https://github.com/Phat-le2005/momo/commit/a06b3cd1f52e180b71af68e0afd58069179b6986).

## Quyết định và phạm vi

- **DEV_BASE_READY:** nền tảng đủ để nhóm phát triển tiếp trong simulator cô lập, với các đường chưa được chứng minh giữ fail-closed.
- **G7_BASE_PARTIAL:** 4/12 BASE roll-ups đạt đầy đủ. Không phải 33% số dòng code hay 33% độ hoàn thiện hệ thống.
- Không phải release, production readiness, chứng nhận an toàn tài chính toàn diện hay kết luận hiệu năng nghiên cứu.
- Coordinator mặc định tắt. Không bật live model/payment, AEA, refund hoặc public deployment vì merge code. Không chuyển shared sandbox thành nguồn có financial authority.
- Quyết định dừng các vòng hardening trước bàn giao nhằm tránh chặn công việc phát triển song song. Giữ nguyên 112 Master conditions, 40 G2 gates và 12 BASE roll-ups; không hạ tiêu chuẩn.

FinResolve AI là nền tảng Agentic AI cho giám sát và xử lý ngoại lệ nghiệp vụ. Payment & Commerce là miền áp dụng đầu tiên. MiniStore/FinShop LIVE là hệ thống nghiệp vụ độc lập và môi trường kiểm thử, không phải Agent Runtime. Oracle của Playground/benchmark là phía đánh giá độc lập, không phải nguồn tri thức cho Agent.

## Đọc theo thứ tự

| Tài liệu | Mục đích |
|---|---|
| [01_ARCHITECTURE.md](01_ARCHITECTURE.md) | Mục tiêu, ba luồng kiến trúc, cơ chế thật và ranh giới hiện tại |
| [02_EXTENSION_CONTRACTS.md](02_EXTENSION_CONTRACTS.md) | Source map, hợp đồng mở rộng Objective/Agent/Task/Evidence/Skill, ví dụ |
| [03_DEVELOPMENT_RUNBOOK.md](03_DEVELOPMENT_RUNBOOK.md) | Checkout, chạy an toàn, cấu hình, test trọng điểm, debug, rollback |
| [04_ACCEPTANCE_AND_LIMITS.md](04_ACCEPTANCE_AND_LIMITS.md) | Bằng chứng, 12 gate, các giới hạn và điều kiện không được tuyên bố PASS |
| [05_HISTORY_AND_INTEGRATION.md](05_HISTORY_AND_INTEGRATION.md) | Lịch sử G0–G7, dependencies, baseline Git, tránh xung đột |

Tài liệu tiếng Anh gốc vẫn là bằng chứng kỹ thuật: [HANDOFF](../HANDOFF.md), [ARCHITECTURE_CONTRACT](../ARCHITECTURE_CONTRACT.md), [TEAM_EXTENSION_GUIDE](../TEAM_EXTENSION_GUIDE.md), [EXECUTION_PROOFS](../EXECUTION_PROOFS.md), [TEST_RESULTS](../TEST_RESULTS.md), [ACCEPTANCE.json](../ACCEPTANCE.json), [MIGRATION_ROLLBACK](../MIGRATION_ROLLBACK.md), [BENCHMARK_ADAPTER](../BENCHMARK_ADAPTER.md), [FILESYSTEM_AND_GRAPHIFY](../FILESYSTEM_AND_GRAPHIFY.md). Các file mới diễn giải và liên kết source, không thay thế hoặc sửa acceptance matrix.

## Điểm bắt đầu thực tế

Đọc `FinResolve/backend/app/ai_core/adaptive_integration.py`, `adaptive_tasks.py`, `adaptive_objectives.py` và `tests/test_adaptive_base.py` trước khi thay đổi. Những test ở đây minh họa chính xác luồng Supervisor → AgentTask → G1/B1 → typed handoff. Không viết một runtime riêng hoặc tự mở quyền gọi model/công cụ.

Bản code a06b3cd có CI [46600141938](https://github.com/Phat-le2005/momo/actions/runs/46600141938) và Runtime [46600147169](https://github.com/Phat-le2005/momo/actions/runs/46600147169) thành công. Đó là bằng chứng của code baseline, không tự động chứng nhận mọi thay đổi tiếp theo trên main. Các test mới dùng PostgreSQL và mock inference, không dùng model API live.

Không cần đọc toàn bộ cuộc hội thoại phát triển. Bộ tài liệu này cùng các file gốc và source đã pin là ngữ cảnh bàn giao; không đưa thông tin bí mật, raw prompt history hay filesystem recovery material vào Git.
