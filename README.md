# MoMo / FinResolve Monorepo

## Chạy Development trên Windows hoặc Ubuntu

Cần Docker Compose từ v2.24.4 và Python 3.12. Chạy từ gốc repo. Trên máy mới, tạo file env theo mẫu rồi sinh credential cục bộ. Nếu máy đã có database, giữ file env và mật khẩu đang được PostgreSQL sử dụng.

```powershell
if (!(Test-Path FinResolve/infra/.env)) { Copy-Item FinResolve/infra/.env.example FinResolve/infra/.env }
python FinResolve/infra/init_local_secrets.py
python FinResolve/infra/preflight_env.py l
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml up -d --build --wait
```

Trên Ubuntu, dùng `test -f FinResolve/infra/.env || cp FinResolve/infra/.env.example FinResolve/infra/.env` cho bước sao chép và `python3` cho hai lệnh Python.

Mở FinShop ở `http://localhost:3100`, Merchant ở `http://localhost:3100/merchant` và FinResolve ở `http://localhost:3000/experience`. Compose mặc định có 9 service, 10 container và database riêng trên từng máy. Dùng tài khoản Merchant thử nghiệm trong `FinResolve/infra/.env`. `FinResolve/infra/.env.example` liệt kê các tùy chỉnh như cổng và các giới hạn dev.

| Công việc | Tham số sau `docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml` |
| --- | --- |
| Update sau khi pull, rebuild và chạy | `up -d --build --wait` |
| Dừng, giữ dữ liệu | `stop` |
| Xem log API và worker | `logs --tail 100 -f api worker commerce-api` |
| Kiểm tra health | `ps` |
| Chạy lại migration trên image Development đang dùng | `exec -T api alembic upgrade head` và `exec -T commerce-api alembic upgrade head` |
| Kiểm tra migration | `exec -T api alembic current` và `exec -T commerce-api alembic current` |

Hai API chạy migration khi khởi động. Development có luồng LOCAL_MOCK và D01 để kiểm thử với dữ liệu giả lập. Merchant Operations và Platform Admin dùng profile UOI bảo vệ qua HTTPS trong cấu hình production.

Production chỉ bật Stripe Sandbox. Thành viên được cấp ZIP bàn giao có thể đọc `START_HERE.md` và dùng profile Payment Sandbox trên loopback với tài khoản nhóm. Giữ ZIP và file env riêng bên ngoài repository. Cấu hình Checkout, Query và signing secret HTTPS cho EC2 có trong [runbook production](DEPLOYMENT.md#stripe-sandbox).

Production dùng Compose base và overlay EC2. Các profile test provider, UOI pilot, ADC và nghiệm thu chuyên biệt có hướng dẫn riêng. [Runbook EC2](DEPLOYMENT.md) · [Cấu hình các profile thử nghiệm](FinResolve/infra/TEAM_SETUP.md)

## Tài liệu dự án

- **FinResolve Product:** [`FinResolve/`](FinResolve/README.md)
- **MiniStore Commerce Sandbox:** [`MiniStore/`](MiniStore/README.md)
- **FinResolve Unified 728-Task Benchmark (`v3.7.6`):**
  - **Quickstart (EN):** [`Phuc/finresolve_benchmark_v3/README.md`](Phuc/finresolve_benchmark_v3/README.md)
  - **Quickstart (VI):** [`Phuc/finresolve_benchmark_v3/QUICKSTART_VI.md`](Phuc/finresolve_benchmark_v3/QUICKSTART_VI.md)
  - **Complete 23-Section AI Agent & Teammate Handoff Guide:** [`Phuc/finresolve_benchmark_v3/README_AGENT_HANDOFF.md`](Phuc/finresolve_benchmark_v3/README_AGENT_HANDOFF.md)
  - **Final Handoff Report:** [`Phuc/finresolve_benchmark_v3/reports/V376_FINAL_HANDOFF.md`](Phuc/finresolve_benchmark_v3/reports/V376_FINAL_HANDOFF.md)
  - **Judge-Ready Evaluation Report:** [`Phuc/finresolve_benchmark_v3/reports/FINRESOLVE_FINAL_EVALUATION.md`](Phuc/finresolve_benchmark_v3/reports/FINRESOLVE_FINAL_EVALUATION.md)
