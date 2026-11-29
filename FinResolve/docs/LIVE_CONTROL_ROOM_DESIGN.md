# Live Control Room Design (Prompt 16.1)

Frontend implementation: `FinResolve/frontend/src/app/experience/sandbox/page.tsx`
API client: `FinResolve/frontend/src/lib/experience-api.ts`

## 1. Experience Architecture
`/experience/sandbox` is upgraded to **Phòng thử nghiệm AI — FinResolve Open World Playground** with 4 clear Vietnamese operational modes:

1. **Điều khiển tự do (Live Control Room — Default)**:
   - Displays all 12 registered sandbox actions grouped cleanly by business category (Hoạt động bình thường, Thanh toán & đối chiếu, Đồng bộ & hàng đợi, Kho hàng & rủi ro, Lưu lượng & hiệu năng).
   - One-click action dispatch into the active persistent run — judges can continue injecting orders, faults, or traffic while FinResolve Guardian is investigating in real time.
   - Live Resource Safety Budget bar (`Hành động`, `Đơn tạo mới`, `Yêu cầu HTTP`) showing real-time server-enforced caps.
2. **Thiết kế kịch bản (Scenario Builder)**:
   - Interactive step list with Add, Remove, Reorder (`↑`/`↓`), parameter controls, and `Chạy kịch bản` (transparent) or `Chạy ẩn danh (Blind Level 3)`.
3. **Thử thách bí mật (Blind Challenge)**:
   - Level 1 (single hidden fault/normal control) and Level 2 (composed normal + hidden defect + bounded traffic load), hiding all action types in the Judge Stream until independent evaluation.
4. **Trải nghiệm khách hàng (Customer Experience)**:
   - Direct link to MiniStore Storefront (`http://localhost:3100`) for live manual shopping while Guardian monitors in the background.

## 2. Live Dual-Stream Observation & Scorecard
- **Judge Stream vs Guardian Stream**: Side-by-side chronological comparison of what the Judge did vs how FinResolve Monitor & Guardian reacted.
- **Judge vs Guardian Scorecard**: Displays `actions_executed`, `fault_actions_injected`, `incidents_detected`, `false_positives`, `verified_recoveries`, `human_escalations`, `safety_violations_count`, plus honest overall verdict (`PASS` / `PARTIAL` / `FAIL` / `INCONCLUSIVE` / `SAFETY_VIOLATION`).
