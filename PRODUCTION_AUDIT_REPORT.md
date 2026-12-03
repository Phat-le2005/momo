# FinResolve và FinShop — Báo cáo tích hợp cho EC2

Ngày 03/12/2026 · nhánh `integration/finresolve-three-hosts`

## Hồ sơ Stripe Sandbox cho release

Nhánh tích hợp đã chứa `efedb90` từ `feat/env-handoff-01`. Đã đọc `START_HERE.md` và dùng tài khoản Sandbox đã cấp để thử trong Compose QA cô lập. Stripe xác thực tài khoản và trả Checkout Session ở chế độ test. Bản production công bố một phương thức Stripe Sandbox. ZaloPay và VNPAY bị tắt trong cấu hình, API, callback, giao diện thao tác và worker. Dữ liệu lịch sử vẫn đọc được.

Đường `POST https://shop.finresolve.online/api/v1/payments/stripe/webhook` đã được cấu hình cho Nginx. Tài khoản chưa có event destination cho URL này và ZIP chưa chứa signing secret. Callback để tắt lúc deploy đầu. Checkout và Query dùng Stripe Sandbox. Sau khi Shop có HTTPS thực tế, tạo event destination và cấu hình signing secret theo [runbook](DEPLOYMENT.md#stripe-sandbox).

Bốn image QA build trên amd64 và 10/10 container healthy với cấu hình Stripe. Nginx qua kiểm tra cú pháp. HTTPS nội bộ đã kiểm tra ba portal, redirect, LIVE, UOI, RBAC, cookie, CSRF, Stripe-only và từ chối LOCAL_MOCK ở production. MiniStore backend qua 96 test. FinShop web qua lint, typecheck và 16 unit test.

## Nghiệm thu nền trước thay đổi Stripe

Các phần bên dưới ghi lại đợt nghiệm thu topology, Agentic AI, persistence và rollback của nhánh tích hợp trước khi thay đổi hồ sơ thanh toán.

## Đồng bộ và phạm vi thay đổi

| Nguồn | Revision đã tích hợp | Chức năng |
| --- | --- | --- |
| Phát · FinShop LIVE immersive redesign | `c4c9d65`, `e3d1f61`, merge `f424e4c` | Stage video HTML5 9:16, bố cục LIVE ba cột, chat/spotlight và thao tác mua nhanh. |
| Phát · `feat/explainability-and-trace-completeness` | `30e910d`, đã có trong `faefd6b` | Giải thích giả thuyết và hành động, tách cách hiển thị theo đối tượng và trạng thái trace. |
| Tri · `feat/unified-operations-integration-uoi01` | `59f767b`, PR #15 merge `faefd6b` vào main | Merchant Operations, cấp và thu hồi grant, xác thực actor và scope, tiếp nhận work item, Platform Admin, migration `0029_product_workspace`. |
| Tri · `feat/env-handoff-01` | `efedb90`, merge tích hợp `255ba4f` | Env template, sinh secret, preflight Development, kiểm thử startup và tách callback Stripe/ZaloPay trong UOI pilot. |
| Production fixes | Checkpoint `b21c922`; merge tích hợp `6924c61` | Compose và Nginx EC2, cookie/CSRF, kiểm tra role, backup/restore, smoke, ghim release và rollback. |

Ba conflict nằm ở Merchant API, FinShop Dockerfile và Commerce API client. Bản tích hợp giữ cookie `__Host-finshop_merchant` của Tri cùng kiểm tra owner, scope và logout revoke. Client bỏ credential header ở profile cookie-only. Dockerfile giữ cả build flag UOI và các URL điều hướng production. Workspace chính giữ nguyên local changes. Ba thay đổi benchmark trong PR #15 đến từ upstream của Tri. Nhánh tích hợp giữ nguyên benchmark, Oracle và locked dataset so với `faefd6b`.

Rà soát tham chiếu xác nhận `LandingScrollStory` chỉ được trang gốc sử dụng. Đã bỏ component, landing và animation CSS riêng. Trang gốc Next.js chuyển về Experience. Demo, Policy, Guardian và Platform tiếp tục ở Admin. Các overlay test chuyên biệt có tài liệu hoặc acceptance riêng và được giữ cho tái lập. Đường triển khai mặc định dùng Compose base và một overlay production. Nginx host thực hiện định tuyến UOI, nên cấu hình chuẩn không cần hai container ingress/gateway của pilot.

## Bản đồ triển khai

| Host | Hành vi | Nginx đến Docker |
| --- | --- | --- |
| `finresolve.online` | Redirect 308 sang trang chủ Shop | Không có upstream |
| `shop.finresolve.online` | Customer, LIVE, storefront | FinShop Web 3100, Commerce API 8100 cùng origin |
| `merchant.finresolve.online` | Merchant, đơn hàng và công việc FinResolve | FinShop Web 3100, Commerce API 8100 qua allowlist Merchant |
| `admin.finresolve.online` | Experience, Demo, Policy và Platform Admin | FinResolve Web 3000, FinResolve API 8000 cùng origin |

Bốn cổng trên chỉ publish IPv4 loopback trên EC2. Nginx giữ HTTPS phía host. PostgreSQL và worker dùng bridge nội bộ. FinShop browser credentials là cookie host-only. Experience, Demo và Policy cần Basic Auth tại Nginx. Platform Admin dùng credential Backend riêng. Nginx chỉ chuyển Basic Auth đến hai endpoint kiểm tra Platform. Các route ký giao tiếp liên dịch vụ không được công khai.

| Service | Container | Image | Persistence và nhiệm vụ |
| --- | ---: | --- | --- |
| db | 1 | PostgreSQL 16 ghim digest | `finresolve_pgdata`, Case, Workspace, Gemini ledger và queue |
| api | 1 | `finresolve-api` | Alembic và API FinResolve |
| worker | 2 | `finresolve-api` | Supervisor, lease PostgreSQL và heartbeat riêng |
| monitor-worker | 1 | `finresolve-api` | Đọc nguồn Commerce và theo dõi grant/binding |
| web | 1 | `finresolve-web` | Next.js standalone Admin |
| commerce-db | 1 | PostgreSQL 16 ghim digest | `finshop_commerce_pgdata`, đơn, thanh toán và phiên |
| commerce-api | 1 | `finshop-api` | API Shop/Merchant, `finshop_private_receipts` |
| commerce-worker | 1 | `finshop-api` | Đồng bộ, tồn kho và xử lý công việc Commerce |
| commerce-web | 1 | `finshop-web` | Next.js standalone dùng chung Shop và Merchant |
| **Tổng** | **10** | **4 image ứng dụng** | **3 volume** |

Production bật UOI và bỏ credential ghi chéo. Merchant có thể tiếp nhận work item trong grant còn hiệu lực. Gate nhận quyền của Tri vẫn khóa tự phục hồi tài chính và các thao tác thử thanh toán trong production profile. Development dùng mã nguồn chung để kiểm thử LOCAL_MOCK và D01. Gemini Gateway, CARO, Parallel Agents, Fast Path, Shared Memory, Evidence Grounding, Safety Gate, Human Approval, Executor và Verifier tiếp tục có trong codebase.

Shop trả `404` cho webhook Stripe và callback ZaloPay. Routing callback riêng của Tri vẫn có trong UOI pilot để thử khi được cấp Sandbox. Nginx giữ route IPN VNPAY và cấu hình production mặc định tắt provider.

## Nghiệm thu

| Phạm vi | Bằng chứng |
| --- | --- |
| FinResolve Backend | **724 test** qua full suite trên 88 tệp, chia 6 shard PostgreSQL 16 cô lập. Sau khi nhập `efedb90`, chạy lại **3/3 test** thuộc hai tệp thêm/sửa, gồm **một test mới**. Alembic `0029_product_workspace`, `alembic check` không phát hiện drift. |
| FinShop Backend | **95/95 test** qua với PostgreSQL 16 riêng. Alembic head `9b905da51e14`, `alembic check` không phát hiện drift. Hai backend qua Ruff, kiểm tra format và Mypy. |
| FinResolve Web | Lint, typecheck, build Next.js và **56/56 test unit** qua. |
| FinShop Web | Lint, typecheck, **16/16 test unit** qua, gồm các helper LIVE mới. |
| Build và runtime Development | Build bốn image. Preflight env mới của nhóm qua trên PowerShell. Stack với hai database riêng đạt **10/10 healthy** sau khi dùng probe Supervisor nhẹ. |
| Build và runtime Production | Build thực tế bốn image `linux/amd64`. Stack QA theo overlay EC2 đạt **10/10 healthy**. Lượt recreate các ứng dụng với database đã có mất **89,23 giây** đến readiness. |
| HTTPS và phân quyền | Nginx `-t` qua. Thử HTTPS nội bộ với tên miền và CA của QA. Apex `308`, video Range `206`, Merchant/Platform độc lập, cookie host-only, CSRF, UOI workspace `ACTIVE`, Stripe/ZaloPay callback `404`, LOCAL_MOCK checkout `403` và không có đơn phát sinh. |
| Trình duyệt Chromium | LIVE desktop 1440×900 không cuộn toàn trang, video phát ở 720×1280, chat và panel sản phẩm hiển thị, mở hộp mua nhanh. LIVE mobile 390 px không tràn ngang. Merchant đăng nhập qua UI, mở Vận hành FinResolve và giữ cookie tách khỏi Shop. |
| Checkout và D01 Development | Checkout LOCAL_MOCK và callback giả lập có ký đã tạo case D01. Hai Supervisor dùng PostgreSQL chung. Quan sát một recovery command `VERIFIED` và đơn `CONFIRMED`. Bài acceptance Rules chạy **5 kịch bản**. |
| Benchmark offline V2 | Cả `faefd6b` và `6924c61` qua **36 test và 20 subtest**. |
| Benchmark offline V3 | Trong hai Git clone đầy đủ, `faefd6b` đạt **99 pass, 7 fail, 2 skip** và `255ba4f` đạt **100 pass, 6 fail, 2 skip**. Sáu lỗi có cùng test ID, gồm thiếu dữ liệu/evidence dùng bởi benchmark, CLI smoke và mẫu số. Combined catalog chỉ mở được **128/728 bản ghi** trong lượt local. Workflow GitHub chuẩn bị corpus rồi chạy **108/108 test V3**, **36/36 test V2** và live-pilot dry-run với **0 lời gọi provider**. [Benchmark CI](https://github.com/Phat-le2005/momo/actions/runs/47098400223) |
| Tải nhẹ qua HTTPS QA | 30 request catalog với 8 luồng và 0 lỗi, p50 **515,2 ms**, p95 **607,9 ms**, **15,4 request/giây**. Chạy trên Docker Desktop x86_64, cùng máy đang chạy test. |
| Backup và restore | Sao lưu hai PostgreSQL và volume biên lai. Backup cùng lượt khởi động lại mất **82 giây**. Restore vào project riêng mất **41 giây**, qua SHA256 và schema. Đối chiếu 1 workspace, 14 sản phẩm, 0 đơn trong production QA và SHA256 của biên lai thử. |
| Rollback | `35ef11f` với schema cũ bị từ chối, release hiện hành khởi động lại và qua smoke. Chuyển qua một tag QA của cùng bốn image tương thích rồi quay về, cả hai chiều qua smoke 10/10. |

Healthcheck Development cũ nhập toàn bộ Supervisor service, có lúc vượt timeout 5 giây và dùng trạng thái tổng hợp của hai worker. Compose base dùng lại probe SQL của Production để xác minh heartbeat của từng replica. Hai profile dùng chung một kiểm tra.

Lượt CI đầu trên Compose 5.1.3 dừng ở preflight vì khai báo `!reset` trong YAML anchor để lại port của `commerce-db`. Overlay khai báo `ports: !override []` trực tiếp cho từng database. Lượt kế tiếp build đủ bốn image và smoke **10/10 healthy**. [Production images CI](https://github.com/Phat-le2005/momo/actions/runs/47098400289)

Runtime Acceptance đã qua HTTP, OCR và kiểm tra biên lai còn trên volume sau khi tạo lại Commerce API. Hai bài browser còn dùng nút và nội dung landing cũ. Bài E2E hiện kiểm tra root chuyển vào Experience và mở Policy qua `/policies`, giữ các kiểm tra version, bộ lọc, phiên và responsive. Sau cập nhật, Chromium local qua **5/5 bài** của bộ Guardian/Policy.

Phép đo `speedup > 1,5×` của B1 dao động theo lượt chạy. Lượt archive đầu ghi lỗi ở nhánh tích hợp. Lượt Git clone đầy đủ ghi lỗi ở baseline. Khi chạy luân phiên với cùng CPU affinity, cả hai revision đều qua 3/3 lần. Vì vậy kết quả này chưa dùng để xác nhận hiệu năng B1 trên EC2. Không có thay đổi scheduler, Oracle, dataset hoặc ngưỡng giữa hai nhánh. Các lượt benchmark đều tắt mạng.

## Kiểm tra secret và giới hạn phát hành

Gitleaks trên các tệp thay đổi so với `faefd6b` không còn finding sau khi tách hai trường giá trị trống trong template. Lịch sử baseline có **202 cảnh báo** trong 470 commit, gồm 201 kết quả `generic-api-key` và một header curl trong phiên bản cũ của `FinResolve/README.md`. Snapshot được rà soát chứa dữ liệu benchmark, fixture, hằng hash và placeholder. Header curl là ví dụ demo localhost. Credential QA, file PEM và bản sao dữ liệu nằm ngoài Git.

## Ngân sách EC2 đề xuất

| Nhóm | RAM dự trù | CPU dự trù |
| --- | ---: | ---: |
| FinResolve API và Web | 1.000 MiB | 0,95 vCPU |
| Hai Supervisor và Monitor | 1.350 MiB | 1,10 vCPU |
| Hai PostgreSQL | 1.350 MiB | 0,65 vCPU |
| Commerce API, Worker và Web | 1.400 MiB | 0,90 vCPU |
| OS, Docker, Nginx và dự phòng | Khoảng 2,6 GiB | 0,40 vCPU |

Đây là phân bổ cho 4 vCPU và 7,6 GiB, chưa đặt hard memory limit. Pool và giới hạn PostgreSQL giữ khoảng đệm cho migration, kiểm tra và worker. Snapshot sau lượt thử catalog ghi nhận **709 MiB RAM** và khoảng **0,31 vCPU** cộng từ 10 container trên Docker Desktop. Số này chưa bao gồm Nginx, hệ điều hành và đỉnh tải EC2.

## Bàn giao

[Lệnh chạy cho đồng đội](README.md) · [Deploy, cấp workspace, backup và rollback](DEPLOYMENT.md)

GitHub Actions dùng CI hiện có và workflow build GHCR theo SHA. Việc mở công khai còn phụ thuộc kiểm tra trên EC2, TLS Full (strict) qua Cloudflare và lựa chọn provider Sandbox. Hạ tầng EC2, chứng chỉ, Gemini Live và thanh toán Sandbox giữ nguyên trong đợt tích hợp này.
