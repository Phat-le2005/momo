# Kiểm tra bản tích hợp benchmark + EDA trên main mới

Ngày: 29/11/2026. Base upstream: **8f4138d7740a19b6fdb33b02612702f9fae73487**, chứa VNPAY limited sandbox RC. Chỉ áp dụng các bản sửa benchmark/core liên quan, không copy Console/UI work còn dirty từ checkout gốc.

| Kiểm tra đã chạy | Kết quả | Phạm vi |
|---|---|---|
| Generator full core_v4 | PASS,10000 orders/600tasks; data ID khớp lịch sử | Clone/worktree mới, không copy raw dataset |
| Validator | PASS,15116 assertions | Manifest/schema/root/scope/clock invariants |
| Benchmark + EDA unit | 30 tests PASS |27 benchmark/gateway +3 EDA tests |
| Backend pytest |246 tests PASS | PostgreSQL tmpfs/network riêng; FinResolve backend trên source tích hợp |
| Ruff | PASS |5 app files thay đổi +test mới |
| Mypy strict | PASS |5 app files thay đổi |
| Sample selection | PASS | Fixed20 development IDs có SHA256 `a9faae45a4c30ff8b687449a6a94d3a43ec2a35c85c8d43a6d851160143b89ca`, khớp mẫu lịch sử |
| Plot review | PASS |6 PNG được mở kiểm tra nhãn, số liệu và bố cục |
| Full rules trên bản tích hợp |249/300,300 completed/scored;0 unsafe effects/false resolutions | [current_rules.json](current_rules.json), run-c197d11c88782a50d078 |
| Mutation grader trên run mới |24/24 PASS | Không model/payment API calls |

Backend logs local dưới `validation/local/` được ignore và không publish. Script [check_backend.py](../scripts/check_backend.py) tạo PostgreSQL mới, không port host/live DB, tự cleanup; xem [Dockerfile.checks](../scripts/Dockerfile.checks) để dựng dependency image. Cảnh báo test duy nhất là deprecation của Starlette/httpx trong image dependency, không có test fail.

Các số257 backend/7 UI và điểm rules/Gemini trong aggregate historical evidence thuộc source snapshot lịch sử. Bản mới hiện có246 backend tests vì không mang11 Console tests/work local vào main. Không diễn giải thành11 tests bị xóa từ upstream. Không chạy lại browser hoặc Gemini trên bản tích hợp này vì không đổi frontend và quota model đã hết; historical UI evidence không phải chứng nhận UI của Git tree mới.

Các check tái lập EDA, link, manifest xuất bản và quét secret trước push được ghi trong [checks.json](checks.json) cùng thư mục. Sau lượt rules chỉ sửa newline của CSV trong EDA và blank line EOF của tài liệu protocol; mọi byte app/runtime/runner/grader/source-service vẫn khớp source đo. Source hash và sai khác này được khai báo trong current_rules.json. Các check không xác nhận provider/payment thật hoặc held-out quality.

```powershell
python -m unittest discover -s Phuc/finresolve_benchmark_v2/tests -v
python Phuc/finresolve_benchmark_v2/bench.py validate --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4
python Phuc/finresolve_benchmark_v2/scripts/check_backend.py
```
