# FinResolve và FinShop — Báo cáo tích hợp cho EC2

Ngày 03/12/2026 · nhánh `integration/finresolve-three-hosts`

## Đồng bộ và phạm vi thay đổi

| Nguồn | Revision đã tích hợp | Chức năng |
| --- | --- | --- |
| Phát · FinShop LIVE immersive redesign | `c4c9d65`, `e3d1f61`, merge `f424e4c` | Stage video HTML5 9:16, bố cục LIVE ba cột, chat/spotlight và thao tác mua nhanh. |
| Tri · `feat/unified-operations-integration-uoi01` | `59f767b`, PR #15 merge `faefd6b` vào main | Merchant Operations, cấp và thu hồi grant, xác thực actor và scope, tiếp nhận work item, Platform Admin, migration `0029_product_workspace`. |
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

## Nghiệm thu

| Phạm vi | Bằng chứng |
| --- | --- |
| FinResolve Backend | Full suite qua **724 test** trên 88 tệp, chia 6 shard dùng database PostgreSQL 16 riêng. Mỗi shard chạy Alembic lên `0029_product_workspace`. Mạng test cô lập. |

## Ngân sách EC2 đề xuất

| Nhóm | RAM dự trù | CPU dự trù |
| --- | ---: | ---: |
| FinResolve API và Web | 1.000 MiB | 0,95 vCPU |
| Hai Supervisor và Monitor | 1.350 MiB | 1,10 vCPU |
| Hai PostgreSQL | 1.350 MiB | 0,65 vCPU |
| Commerce API, Worker và Web | 1.400 MiB | 0,90 vCPU |
| OS, Docker, Nginx và dự phòng | Khoảng 2,6 GiB | 0,40 vCPU |

Đây là phân bổ cho 4 vCPU và 7,6 GiB, chưa đặt hard memory limit. Pool và giới hạn PostgreSQL giữ khoảng đệm cho migration, kiểm tra và worker. Build Linux amd64 ở CI và dùng SHA qua GHCR để dành tài nguyên EC2 cho runtime.

## Bàn giao

[Lệnh chạy cho đồng đội](README.md) · [Deploy, cấp workspace, backup và rollback](DEPLOYMENT.md)

GitHub Actions dùng CI hiện có và workflow build GHCR theo SHA. Việc mở công khai còn phụ thuộc kiểm tra trên EC2, TLS Full (strict) qua Cloudflare và lựa chọn provider Sandbox. Hạ tầng EC2, chứng chỉ, Gemini Live và thanh toán Sandbox giữ nguyên trong đợt tích hợp này.
