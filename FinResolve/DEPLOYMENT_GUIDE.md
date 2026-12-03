# FinResolve — Deployment & Release Freeze Guide (TechDay v1.0.0)

> **Release Freeze Policy:** Kiến trúc sản phẩm đã được **đóng băng** sau Prompt 23.2. Chỉ cho phép hotfix cho lỗi nghiêm trọng phát sinh trước demo; không bổ sung agent, framework, module hoặc kiến trúc mới.

---

## 1. Khởi chạy hệ thống nhanh (Docker Compose — Khuyến nghị)

Yêu cầu: Docker Desktop / Docker Engine + Docker Compose v2, Python 3.12+.

```bash
# 1. Sinh secret cục bộ ngẫu nhiên (không commit FinResolve/infra/.env)
python FinResolve/infra/init_local_secrets.py

# 2. Kiểm tra cấu hình compose
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml config --quiet

# 3. Build và khởi chạy toàn bộ stack 9 services
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml up -d --build
```

- **FinResolve Web:** `http://localhost:3000`
- **FinResolve API:** `http://localhost:8000`
- **FinShop Commerce Web:** `http://localhost:3100`
- **FinShop Commerce API:** `http://localhost:8100`

---

## 2. Khởi chạy phát triển cục bộ (Backend + Frontend + PostgreSQL 17)

### Database Migration (PostgreSQL 17)
```bash
cd FinResolve/backend
set DATABASE_URL=postgresql+psycopg://finresolve:finresolve@127.0.0.1:5544/finresolve
python -m alembic upgrade head
python -m alembic check
```

### Backend API & Supervisor
```bash
cd FinResolve/backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Frontend Web
```bash
cd FinResolve/frontend
npm ci
npm run build
npm run start
```

---

## 3. Environment Variables & Feature Flags

Tham khảo đầy đủ tại [`FinResolve/backend/.env.example`](backend/.env.example), [`FinResolve/frontend/.env.example`](frontend/.env.example) và [`FinResolve/infra/.env.example`](infra/.env.example).

| Biến môi trường | Giá trị khuyến nghị | Ý nghĩa |
|---|---|---|
| `APP_ENV` | `development` / `production` / `test` | Chế độ vận hành backend |
| `SOURCE_MODE` | `MOCK` | Chế độ dữ liệu Simulator an toàn |
| `ADAPTIVE_COORDINATOR_ENABLED` | `true` | Bật bộ điều phối Adaptive Agent + Payment Binding Safety |
| `AGENT_EGCR_ENABLED` | `true` | Bật Evidence-Grounded Case Reasoning |
| `AGENT_REASONING_ADMISSION_ENABLED` | `true` | Bật cổng cấp phép suy luận VARA |
| `AGENT_GENERALIZED_REASONING_ENABLED` | `true` | Bật suy luận tổng quát đa giả thuyết |
| `AGENT_DYNAMIC_REPLANNING_ENABLED` | `true` | Bật vòng lặp điều chỉnh kế hoạch khi có xung đột |
| `AGENT_PARALLEL_TOOLS_ENABLED` | `true` | Bật đọc công cụ song song có giới hạn |
| `AGENT_SHARED_READS_ENABLED` | `true` | Bật Shared Read Bus chống đọc trùng |
| `GEMINI_GATEWAY_ENABLED` | `true` (hoặc `false` khi demo offline) | Bật cổng Gemini Live |
| `MODEL_MODE` | `LLM_API` / `RULE_BASED` | `RULE_BASED` dùng đường tất định khi không có quota Gemini |

---

## 4. Cấu hình Gemini Live & Lưu ý Quota

- Cung cấp `GEMINI_API_KEY` (hoặc cấu hình pool qua `/api/v1/admin/gemini-gateway/*`) và đặt `GEMINI_GATEWAY_DATA_CLASS=SYNTHETIC` trong môi trường thử nghiệm.
- **Lưu ý quan trọng:** Google AI Studio Free Tier có thể trả `HTTP 503 Service Unavailable`. Hệ thống tự động fail-closed an toàn (0 unsafe effect), nhưng để demo tính năng LLM mượt mà trên sân khấu TechDay, khuyến nghị dùng API key có quota trả phí ổn định hoặc chuẩn bị sẵn phương án `MODEL_MODE=RULE_BASED`.

---

## 5. Kịch bản Demo TechDay

1. **Payment Sync & Tự động khôi phục:** Tạo đơn `PENDING`/`UNPAID` có giao dịch `SUCCESS` -> FinResolve tự động đối soát, đồng bộ trạng thái đơn hàng và xác minh hậu điều kiện.
2. **Hoàn tiền hợp lệ & An toàn:** Yêu cầu hoàn tiền toàn phần/một phần với phê duyệt hợp lệ -> thực thi hoàn tiền; thử hoàn vượt số tiền hoặc thiếu phê duyệt -> bị chặn bởi Policy Engine.
3. **Payment Candidate Binding Safety:** Đơn có 2 giao dịch cùng lúc hoặc sai merchant/session -> hệ thống dừng ở `WAITING_EVIDENCE` (`AMBIGUOUS_PAYMENT_CANDIDATES` / `MERCHANT_SCOPE_MISMATCH`), không tự đoán payment mới nhất.
4. **CARO Merchant Workspace:** Vận hành đối soát sự kiện & giao dịch đa bước trên MiniStore.

---

## 6. Giới hạn đã biết (Known Limitations)

- Google AI Studio Free Tier gặp `HTTP 503` cục bộ trong đợt đánh giá cuối (xem [`REMAINING_LIMITATIONS.md`](../Phuc/finresolve_benchmark_v3/reports/final_system_evaluation/REMAINING_LIMITATIONS.md)).
- 318/728 nhiệm vụ benchmark thuộc các nghiệp vụ ngoài phạm vi hiện tại (`UNSUPPORTED_CAPABILITY`).
- `tests/test_lightweight_performance.py` yêu cầu module `resource` của Linux/Unix (chạy đầy đủ trên GitHub Actions Ubuntu).

---

## 7. Quy trình Rollback

Nếu phát hiện sự cố sau khi merge vào `main`:
1. Khôi phục nhanh về trạng thái `main` trước khi tích hợp tại nhánh dự phòng:
   ```bash
   git fetch origin
   git checkout main
   git reset --hard backup/main-before-final-release   # hoặc mở PR revert merge commit trên GitHub
   ```
2. Nếu cần hạ schema database (hiếm gặp vì toàn bộ migration `0025..0028` giữ nguyên tương thích):
   ```bash
   cd FinResolve/backend
   python -m alembic downgrade -1
   ```
