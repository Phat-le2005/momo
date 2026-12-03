# MoMo / FinResolve Monorepo

## Chạy Development trên Windows hoặc Ubuntu

Cần Docker Compose V2 và Python 3.12. Chạy các lệnh từ gốc repo. Script khởi tạo tạo `FinResolve/infra/.env` riêng trên từng máy, sinh credential cục bộ và giữ cấu hình đã có.

```powershell
python FinResolve/infra/init_local_secrets.py
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml up -d --build --wait
```

Mở FinShop ở `http://localhost:3100`, Merchant ở `http://localhost:3100/merchant` và FinResolve ở `http://localhost:3000/experience`. Compose mặc định có 9 service, 10 container và database riêng trên từng máy. Dùng tài khoản Merchant thử nghiệm trong `FinResolve/infra/.env`. `FinResolve/infra/.env.example` liệt kê các tùy chỉnh như cổng và các giới hạn dev.

| Công việc | Tham số sau `docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml` |
| --- | --- |
| Update sau khi pull, rebuild và chạy | `up -d --build --wait` |
| Dừng, giữ dữ liệu | `stop` |
| Xem log API và worker | `logs --tail 100 -f api worker commerce-api` |
| Kiểm tra health | `ps` |
| Kiểm tra migration | `exec -T api alembic current` và `exec -T commerce-api alembic current` |

Hai API chạy migration khi khởi động. Development có luồng LOCAL_MOCK và D01 để kiểm thử với dữ liệu giả lập. Merchant Operations và Platform Admin dùng profile UOI bảo vệ qua HTTPS trong cấu hình production.

Production dùng cùng Compose base và [overlay EC2](FinResolve/infra/docker-compose.production.yml). Các profile bổ sung của nhóm hỗ trợ test provider, UOI pilot, ADC và nghiệm thu lịch sử. Dùng [runbook EC2](DEPLOYMENT.md) để build qua CI, cấp workspace, sao lưu và rollback.

## Tài liệu dự án

- **FinResolve Product:** [`FinResolve/`](FinResolve/README.md)
- **MiniStore Commerce Sandbox:** [`MiniStore/`](MiniStore/README.md)
- **FinResolve Unified 728-Task Benchmark (`v3.7.6`):**
  - **Quickstart (EN):** [`Phuc/finresolve_benchmark_v3/README.md`](Phuc/finresolve_benchmark_v3/README.md)
  - **Quickstart (VI):** [`Phuc/finresolve_benchmark_v3/QUICKSTART_VI.md`](Phuc/finresolve_benchmark_v3/QUICKSTART_VI.md)
  - **Complete 23-Section AI Agent & Teammate Handoff Guide:** [`Phuc/finresolve_benchmark_v3/README_AGENT_HANDOFF.md`](Phuc/finresolve_benchmark_v3/README_AGENT_HANDOFF.md)
  - **Final Handoff Report:** [`Phuc/finresolve_benchmark_v3/reports/V376_FINAL_HANDOFF.md`](Phuc/finresolve_benchmark_v3/reports/V376_FINAL_HANDOFF.md)
  - **Judge-Ready Evaluation Report:** [`Phuc/finresolve_benchmark_v3/reports/FINRESOLVE_FINAL_EVALUATION.md`](Phuc/finresolve_benchmark_v3/reports/FINRESOLVE_FINAL_EVALUATION.md)
