# Báo cáo sẵn sàng triển khai FinResolve và FinShop

Ngày 03/12/2026 · mốc audit `35ef11fe45b1af932d2849143eeb957c3bcf296b`, cộng các thay đổi trong workspace.

**Kết luận hiện tại — CONDITIONAL READY cho demo LOCAL_MOCK trên EC2.** Bốn image Linux amd64, PostgreSQL, hai ứng dụng và luồng khôi phục có bằng chứng local. Việc mở public còn phụ thuộc kết quả phát hành GHCR, diễn tập vận hành với cấu hình host và quyết định của nhóm về cảnh báo secret lịch sử. Các thông số EC2 và Cloudflare do chủ dự án cung cấp. Phiên này chưa đăng nhập EC2, push Git, publish image hay gửi request live tới Gemini hoặc cổng thanh toán.

## 1. Kiến trúc triển khai

| Container | Số lượng | Phụ thuộc và chức năng |
| --- | ---: | --- |
| `db` | 1 | PostgreSQL 16 cho case, evidence, verified actions, queue, lease và Gemini ledger. Volume `finresolve_pgdata`. |
| `api` | 1 | Chạy Alembic sau khi `db` healthy, rồi phục vụ FinResolve port 8000. Connector gọi `commerce-api:8100`. |
| `worker` | 2 | Supervisor xử lý queue và CARO, điều phối qua PostgreSQL. Chờ hai API. Hai bản sao dùng chung image, mỗi container probe heartbeat của chính nó. |
| `monitor-worker` | 1 | Đọc FinShop, phát hiện bất thường và xếp case/job theo binding. Chờ hai API. |
| `web` | 1 | Next.js standalone FinResolve port 3000. Web server đọc policy qua `api:8000`. |
| `commerce-db` | 1 | PostgreSQL 16 cho catalog, đơn, thanh toán, Merchant session và outbox. Volume `finshop_commerce_pgdata`. |
| `commerce-api` | 1 | Alembic, seed catalog thử nghiệm và tài khoản Merchant được cấu hình, API port 8100. Mount `finshop_private_receipts` tách riêng. |
| `commerce-worker` | 1 | Đồng bộ đơn, giữ hàng và đối soát provider đã bật. Chờ Commerce API. |
| `commerce-web` | 1 | Next.js standalone chung của hai hostname FinShop port 3100. Chờ Commerce API. |
| **Tổng** | **10** | 9 service Compose, 4 image ứng dụng, 2 PostgreSQL cùng image đã ghim digest. |

Các container dùng bridge riêng của project. Chỉ bốn cổng web/API bind `127.0.0.1` trên EC2. Nginx nằm trên host, đứng sau Cloudflare. Browser dùng đường dẫn cùng origin. API-to-API dùng Docker DNS. FinShop Merchant và Customer dùng chung Next.js nhưng vào các khu vực và namespace API khác nhau.

| Domain | Route web | API |
| --- | --- | --- |
| `finresolve.online` | Landing, policy, `/demo` → 3000 | Allowlist riêng cho policy và demo → 8000 |
| `admin.finresolve.online` | `/experience` → 3000 | `/api/v1` → 8000, HTTP Basic cho host và quyền Backend hiện có |
| `shop.finresolve.online` | Storefront → 3100 | `/api/v1/store/` và ba tuyến callback → 8100 |
| `merchant.finresolve.online` | `/merchant` → 3100 | `/api/v1/merchant/` → 8100, quyền Merchant owner |

## 2. Phát hiện và thay đổi

| Mức | Phát hiện | Xử lý và giới hạn |
| --- | --- | --- |
| Cao | Compose local có public bind cho web, mật khẩu DB mẫu và API mặc định trên localhost cho browser. | Overlay production, bind loopback, secret bắt buộc, CORS HTTPS cụ thể, build browser cùng origin. Giữ Compose local cho quy trình phát triển. |
| Cao | JSON đăng nhập FinShop chứa bearer token và JS lưu token. Cookie sibling-domain có thể đi cùng yêu cầu trình duyệt. | Production trả mã nhận diện phiên cho UI, gửi credential bằng cookie host-only, `Secure`, `HttpOnly`, `SameSite=Lax`. Lưu HMAC cho các phiên khách mới. Nginx và Commerce kiểm tra origin. Token dạng cũ còn tương thích với khách đã tạo và hết hiệu lực theo TTL hoặc revoke. |
| Cao | Workspace Merchant dùng role snapshot mà chưa khóa vai trò owner ở dependency chung. | Khi cấp và dùng phiên, Backend kiểm tra Merchant owner hiện hành và scope DB của account, merchant, session. Regression kiểm tra phiên bị từ chối sau khi đổi role. Customer khác bị từ chối đọc đơn. |
| Cao | Route nội bộ, thử nghiệm và quyền quản trị cần phân vùng trên edge. | Nginx giới hạn namespace Shop/Merchant, chặn các route service, chaos và mock callback nội bộ. Admin yêu cầu HTTP Basic. Gateway/Controller tiếp tục dùng token Backend. Shop chỉ cho khách thao tác LOCAL_MOCK trên đơn của chính phiên. |
| Cao | Thành công của redeploy cần chốt theo schema, ứng dụng và dữ liệu thực. | Theo dõi SHA release, khóa deploy bằng `flock`, sao lưu hai DB/biên lai khi quiesce, smoke sau deploy. Rollback kiểm tra đúng hai revision trước khi khởi động image cũ. Restore kiểm tra checksum và yêu cầu project mới. |
| Trung bình | Checkout đọc forwarded IP trực tiếp. Log mặc định có thể ghi query callback. | Dùng client IP do Uvicorn xác thực từ bridge gateway. Nginx thay forwarded headers, chỉ tin CIDR Cloudflare đã cấu hình, bỏ query khỏi access log. Tắt access log của hai ASGI server production. |
| Trung bình | Healthcheck Supervisor từng báo theo heartbeat của cụm, và probe import cả runtime. | Probe đọc heartbeat theo hostname/PID với truy vấn nhỏ. Monitor/Commerce probe liveness và DB. FinShop readiness trả 503 nếu OCR hoặc private receipt storage chưa sẵn sàng. |
| Trung bình | API nhạy cảm và HTML có thể bị cache nhầm khi áp dụng quy tắc edge rộng. | Trả `Cache-Control: no-store`. Chỉ cho phép cache immutable với response thành công cho tài nguyên Next.js đã băm và không có cookie. Kiểm tra Cache Rules khi mở qua Cloudflare. |
| Trung bình | Commerce outbox có nhánh push cũ tới `/api/v1/events/ingest` chưa được mount trong router hiện tại. | Giữ FinResolve dùng connector poll có scope. Không cấu hình đích push cũ. Theo dõi backlog/retention ở môi trường chạy dài ngày, đã xác minh đường poll qua ca D01. |
| Trung bình | Phần lớn truy vấn nghiệp vụ dùng SQLAlchemy bound parameters và render bằng React. Trường hợp chạy production cần giới hạn input, URL và rate. | Giữ approved host/sandbox registries và scoped connector. Nginx giới hạn payload API 1 MiB, không replay upstream, rate limit API và login. Chưa có pentest, dependency CVE triage đầy đủ, kiểm thử nhiều tenant thực hoặc kiểm thử tải kéo dài. |
| Thấp | Tag nền Node/Python và dải phiên bản dependency Python có thể đổi giữa hai lần build. | Deploy đi qua bộ image SHA đã qua CI. Mỗi lần build lại cần chạy gates tương ứng. PostgreSQL production ghim digest riêng. |

Tuyến callback giữ query/body và chữ ký gốc, cấu hình provider mặc định tắt. Hai ứng dụng dùng polling trong luồng hiện tại, không cần WebSocket/SSE cho nghiệm thu này. Runtime vẫn giữ fast path, evidence grounding, policy, phê duyệt, executor và verifier. Gateway giữ PostgreSQL cho quota/attempt ledger, giới hạn 2 LLM đồng thời ở cấu hình production và khóa discovery key chưa map. Live quota, HTTP 429/503 và timeout trên provider thật chưa được đo trong bản này.

## 3. Rà soát credential

- Gitleaks v8.30.0 quét snapshot Git-tracked của HEAD và lịch sử các ref cục bộ, che toàn bộ giá trị. Snapshot có 201 cảnh báo `generic-api-key`. Lịch sử có 484 cảnh báo qua 517 commit, gồm 483 generic và một cảnh báo `curl-auth-header`. Lượt quét riêng các tệp thay đổi của bản triển khai không có match.
- Phần lớn cảnh báo nằm ở corpus fixture và dữ liệu evaluator tổng hợp. Ngoài corpus, các vị trí tập trung ở test fixtures, `FinResolve/infra/caro_browser.cjs`, ghi chú kiến trúc, và giá trị fingerprint ở `MiniStore/backend/app/payments/hosted_protocol.py:34`. Cảnh báo mẫu lệnh cũ ở `FinResolve/README.md:155` thuộc commit `4139c06f`. Nếu bất kỳ credential mẫu nào từng được dùng trên host dùng chung, rotate trước khi public. Tổ chức cần đối chiếu với sổ credential của mình để chốt các cảnh báo lịch sử. Lịch sử Git vẫn được giữ để đối chiếu.
- `.dockerignore` loại `.env*`, PEM và key khỏi build context. `.env.production.example` dùng cấu hình mẫu. Nginx đọc chứng chỉ và htpasswd ngoài repo. File env thật giữ mode 600 trên host. Cả hai backend ẩn giá trị đầu vào trong lỗi validation cấu hình. Quyền quản trị Docker nằm trong vùng tin cậy của host.
- Tool scan bỏ qua file vượt 20 MB. Quét regex không kết luận toàn bộ lịch sử tuyệt đối không có secret. Không đưa giá trị ứng viên vào báo cáo hoặc gọi nhà cung cấp để kiểm tra.

## 4. Nghiệm thu local

| Kiểm tra | Kết quả |
| --- | --- |
| Compose config, build và startup | Overlay hợp lệ. Bốn image Linux amd64 chạy, 10/10 container healthy và chỉ bốn port IPv4 loopback được publish. Chạy trên Docker 29.6.1 / Compose 5.2.0. |
| HTTPS và browser | Nginx 1.24 qua `nginx -t`, bốn hostname qua TLS local. Chromium dùng browser bundle production, bootstrap Shop cùng origin, cookie HttpOnly và điều hướng sang Merchant. Không dựa vào TLS/DNS thật của EC2. |
| Quyền truy cập và thanh toán | Edge acceptance xác nhận Admin edge 401 khi thiếu Basic Auth, Merchant backend 401 khi thiếu session, Shop từ chối Merchant API, cô lập hai khách, CSRF 403 và logout revoke. Checkout LOCAL_MOCK trả payment `SUCCEEDED`, đọc lại đơn `CONFIRMED`. |
| Agent, phê duyệt và hậu điều kiện | Script sáu bước chạy năm fixture DEMO_RULES trước và sau thay image, cả hai lần đều qua. Các outcome gồm `VERIFIED`, `NO_ACTION`, `WAITING_EVIDENCE`, `BLOCKED`, `UNKNOWN`. |
| Bất thường và Supervisor | Dừng Commerce worker và hai Supervisor sau khi tạo binding Controller. Payment mock chưa đồng bộ sinh D01 và case. Sau khi hai Supervisor chạy lại, ghi nhận đúng một recovery command `VERIFIED`, Shop đọc lại `CONFIRMED`. |
| Backup và restore | Dừng tiến trình ứng dụng trong project QA, sao lưu hai DB và private receipt volume, khởi động lại đạt 10/10. Khôi phục vào project mới, kiểm tra checksum và hai schema, đối chiếu 2 đơn, 11 case và nội dung biên lai thử nghiệm khớp. |
| Rollback | Chạy script với hai bộ image local. Rollback chỉ tiếp tục sau khi hai DB khớp revision, sau đó 10/10 healthy và vẫn còn 2 đơn trong DB. |
| Backend | 30 test tập trung của FinResolve cho trace, gateway durable attempts và Supervisor. Lượt FinResolve toàn bộ dừng sau khi kiểm tra phạm vi chính và runtime đã hoàn tất, nên full suite còn là gate CI trước publish. FinShop chạy 80 test thành công trong lượt chính. 14 lỗi setup tại Shared ZaloPay do tên DB QA không khớp profile. Chạy lại toàn bộ file với đúng DB `finshop_commerce_test` cho 25/25 thành công. Cả hai DB test chạy `alembic upgrade head` và `alembic check`, revision `0028_caro_gemini_merge` và `9b905da51e14`. |
| Frontend | Lint, typecheck và unit đều qua với 56 test FinResolve, 11 test FinShop. Production build chạy Next standalone. |
| Kiểm tra dependency | `npm audit --omit=dev` trả 0 advisory cho cả hai frontend tại thời điểm quét. `pip check` không báo yêu cầu package hỏng ở hai backend image. |
| Kiểm tra tĩnh và công cụ | Ruff, kiểm tra format và Mypy cho hai backend, `bash -n` cho script và actionlint cho workflow đã qua. Graphify rebuild có fingerprint hiện tại, còn cảnh báo AST đã có ở `LiveWorkspace.tsx`. |
| Benchmark V2 | 36 test và 20 subtest offline qua. Kiểm tra giao thức, không phải số đo task success. |
| Benchmark V3 | So sánh offline hai bản sao có Git, cùng image và tắt mạng. Baseline `35ef11f` có 100 pass, 6 fail, 2 skip. Bản sửa có 99 pass, 7 fail, 2 skip. Trong các lỗi chung, catalog ở checkout sạch chỉ có 128 mục V3 trong khi gate combined cần 728. Test đo tốc độ B1 có thêm một lỗi khi chạy đồng thời các suite, đạt 0,6092× với ngưỡng 1,5×. Chạy lại riêng test đó, mỗi bản đều 1/1 pass. Cần đo thêm để đánh giá độ ổn định B1 dưới tải. Oracle, locked dataset và mã benchmark trong workspace giữ nguyên. |

## 5. Hiệu năng và ngân sách EC2

Smoke hiệu năng local qua Nginx TLS, 30 GET catalog với 8 luồng đồng thời sau 3 request làm nóng. 30/30 trả 200, 23,9 request/s, p50 305,2 ms, p95 394,6 ms. Đây là phép đo ngắn ở máy local 12 vCPU với Docker cấp khoảng 35,2 GiB. Chưa có điểm đo trước/sau so sánh được trên cùng triển khai. Không ngoại suy thành SLA hoặc throughput EC2.

| Thành phần | RAM local tham chiếu | Ngân sách RAM EC2 | Ngân sách CPU |
| --- | ---: | ---: | ---: |
| FinResolve API | 115 MiB | 700 MiB | 0,75 vCPU |
| Supervisor, mỗi bản sao | 86–91 MiB | 500 MiB × 2 | 0,45 × 2 vCPU |
| FinResolve monitor | 96 MiB | 350 MiB | 0,20 vCPU |
| FinResolve web | 44 MiB | 300 MiB | 0,20 vCPU |
| FinResolve DB | 48 MiB | 750 MiB | 0,35 vCPU |
| FinShop API, gồm OCR | 85 MiB | 800 MiB | 0,55 vCPU |
| FinShop worker | 58 MiB | 300 MiB | 0,15 vCPU |
| FinShop web | 41 MiB | 300 MiB | 0,20 vCPU |
| FinShop DB | 35 MiB | 600 MiB | 0,30 vCPU |
| OS, Nginx, Docker và dự phòng | Nginx 14 MiB riêng | Phần còn lại, khoảng 2,6 GiB | 0,40 vCPU |

Ở mẫu ổn định và ngắn, CPU mỗi container khoảng 0–3,1%, gồm probe. Bỏ import runtime nặng ra khỏi probe giúp tránh tải khởi tạo Python định kỳ. Ngân sách ở bảng là phân bổ theo đặc tính service, không phải giới hạn cứng. FinResolve có pool tối đa 32 kết nối (4 process × 8) với trần PostgreSQL 60. FinShop có tối đa 16 kết nối với trần 40. Bật log rotation 10 MB × 3 cho từng container. Bốn image ứng dụng có kích thước OCI khoảng 82,9 / 86,2 / 121,7 / 91,4 MB. Image được build trên CI để giữ CPU/RAM EC2 cho runtime. Đo lại OCR đồng thời, backup, I/O và worker latency trên EC2 trước khi đặt giới hạn hoặc quyết định thêm swap.

## 6. Tệp giao và điều kiện mở public

- [Compose production](FinResolve/infra/docker-compose.production.yml), [env mẫu](FinResolve/infra/.env.production.example), hai tệp Nginx và [workflow GHCR](.github/workflows/production-images.yml). Workflow dùng lại CI hiện có.
- [Thư mục script](FinResolve/infra/production/) có preflight, smoke, deploy, backup/restore, rollback và HTTPS acceptance. Bốn Dockerfile, bốn dockerignore, config/pool, probe worker và các module auth/routing frontend đã được cập nhật.
- [Runbook triển khai](DEPLOYMENT.md) có lệnh deploy, đổi Nginx an toàn, refresh trusted IP, backup và rollback. Nhóm duyệt release SHA, xác nhận tình trạng GHCR và chạy quy trình trên EC2. Sau đó kiểm tra TLS Full (strict), tên miền, origin IP thực, quyền người dùng và thời gian đáp ứng từ ngoài host. Chỉ bật Gemini hoặc payment Sandbox sau khi cấu hình đúng credential, quota và callback rồi chạy smoke riêng.

| Thư mục | Tệp tạo hoặc sửa |
| --- | --- |
| Gốc và CI | `DEPLOYMENT.md`, `PRODUCTION_AUDIT_REPORT.md`, `.github/workflows/ci.yml`, `.github/workflows/production-images.yml` |
| `FinResolve/` | `.gitignore` |
| `FinResolve/infra/` | `.env.production.example`, `docker-compose.production.yml`, `nginx-production.conf`, `nginx-production-proxy.conf` |
| `FinResolve/infra/production/` | `common.sh`, `check-environment.sh`, `database.sh`, `deploy.sh`, `rollback.sh`, `smoke.sh`, `edge_acceptance.py` |
| `FinResolve/backend/` | `.dockerignore`, `Dockerfile`, `app/core/config.py`, `app/db/session.py`, `app/supervisor/worker.py` |
| `FinResolve/frontend/` | `.dockerignore`, `Dockerfile`, `src/components/ExperienceCommandCenter.tsx`, `src/providers/ExperienceSessionProvider.tsx` |
| `MiniStore/backend/` | `Dockerfile`, `Dockerfile.dockerignore`, `app/api/merchant.py`, `app/api/storefront.py`, `app/core/auth.py`, `app/core/config.py`, `app/db/session.py`, `app/main.py`, `tests/test_commerce_acceptance.py` |
| `MiniStore/frontend/` | `Dockerfile`, `Dockerfile.dockerignore`, `src/app/merchant/page.tsx`, `src/components/StoreShell.tsx`, `src/lib/commerce-api.ts` |

Các tài liệu vận hành tham chiếu [Docker Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/), [Cloudflare visitor IP](https://developers.cloudflare.com/support/troubleshooting/restoring-visitor-ips/restoring-original-visitor-ips/) và [GHCR publishing](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images).
