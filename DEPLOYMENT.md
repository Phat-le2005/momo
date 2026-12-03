# Triển khai FinResolve và FinShop trên EC2

Môi trường đích là Ubuntu 24.04 amd64, EC2 tại `ap-southeast-2`, Nginx 1.24 trên host. Production bật Merchant Operations và Platform Admin theo profile UOI. FinShop chỉ dùng Stripe Sandbox cho Checkout và Query. Luồng LOCAL_MOCK và phục hồi D01 dùng dữ liệu giả lập trong Development.

## 1. Phát hành image

Pull Request vào `main` chạy CI và build bốn image amd64 để kiểm tra readiness với secret dùng một lần. Sau khi nhóm review và merge, chạy thủ công workflow **Production images** trên `main` với tùy chọn **Publish the tested commit to GHCR**. Lượt phát hành chạy lại CI và kiểm tra image trước khi publish theo SHA. Kiểm tra đủ bốn image ở GHCR trước khi chọn release. Khi registry private, dùng token chỉ đọc package qua stdin của `sudo docker login ghcr.io --username GITHUB_USER --password-stdin`. GitHub Actions không cần SSH vào EC2.

## 2. Chuẩn bị host và credential

Đăng nhập bằng SSH quản trị hiện có. Ví dụ dưới đây dùng checkout `/opt/momo`. Xác định project nào đang chạy trước khi bind port hoặc tạo release state. Với máy có dữ liệu từ Compose cũ, xuất bản sao và diễn tập khôi phục độc lập trước khi chuyển qua project `finresolve-production`.

```bash
cd /opt/momo
sudo install -d -m 700 /etc/finresolve /var/lib/finresolve-deploy
sudo install -d -m 755 /var/lib/finresolve-metrics
sudo install -m 600 FinResolve/infra/.env.production.example /etc/finresolve/production.env
sudoedit /etc/finresolve/production.env
```

Chạy bước cài file env một lần cho host mới. Tạo từng mật khẩu DB và từng secret độc lập bằng `openssl rand -hex 32`, nhập vào file qua editor và chọn username merchant riêng. Seed tạo tài khoản khi database thử nghiệm mới được khởi tạo. Đổi giá trị mật khẩu trong env không đổi mật khẩu tài khoản đã tạo. Giữ secret DB, mã ký lệnh, và secret phiên cùng bản sao mã hóa của cấu hình để có thể khôi phục. Thay đổi secret xác thực có thể làm hết hiệu lực phiên cũ.

Giữ `GEMINI_GATEWAY_ENABLED=false` khi kiểm tra lần đầu. Nếu bật Gemini, cấu hình project và model được cấp quyền qua các trường trong [env mẫu local](FinResolve/infra/.env.example), giữ quota cấp project và đặt ngân sách app phù hợp với tài khoản. Cấp riêng quyền quản trị Gateway bằng `GEMINI_GATEWAY_ADMIN_TOKEN`. Hồ sơ EC2 tắt discovery của key chưa map và research admission. Không đưa key ADC cá nhân hoặc dữ liệu thanh toán thật vào bản demo.

`UOI_DELEGATION_SECRET` được dùng chung cho hai API nội bộ. `UOI_PLATFORM_PASSWORD` dành riêng cho tài khoản `platform` của Backend. Dùng credential `htpasswd` riêng cho FinResolve Experience, Demo và Policy. Mục **Quản trị hệ thống** tại `/experience/operations` đọc số liệu qua API cùng origin bằng vai trò `platform`. Màn hình cấu hình Gateway và phê duyệt dùng quyền thao tác riêng.

### Stripe Sandbox

Đọc `START_HERE.md` trong ZIP nội bộ. Từ file `.env.payment-sandbox`, lấy **`COMMERCE_STRIPE_ACCOUNT_ID`** và **`COMMERCE_STRIPE_SECRET_KEY`** của tài khoản Stripe Sandbox đã cấp. Nhập hai trường đó vào `/etc/finresolve/production.env` qua editor. Dùng template production để tạo các secret DB, phiên và UOI riêng cho EC2. Giữ ZIP và env có giá trị thực ngoài checkout, ngoài build context và ngoài GitHub.

Lần deploy đầu để `COMMERCE_STRIPE_CALLBACK_ENABLED=false`. Stripe trả trình duyệt về `https://shop.finresolve.online/payment/stripe/return`. Commerce worker đọc trạng thái qua Stripe Query và hiện trạng thái đã xác minh trong Shop và Merchant.

Sau khi Shop đã phục vụ HTTPS, tạo **Snapshot event destination trong Stripe Sandbox** cho `https://payment.finresolve.online/api/v1/payments/stripe/webhook`. Chọn `checkout.session.completed` và API version `2026-09-30.endive` hoặc `2026-11-18.endive` mà adapter hỗ trợ. Lấy signing secret của đúng đích HTTPS từ Stripe Dashboard, điền `COMMERCE_STRIPE_WEBHOOK_SECRET`, đặt `COMMERCE_STRIPE_CALLBACK_ENABLED=true` rồi chạy lại lệnh deploy cùng SHA. Stripe CLI cấp secret riêng cho listener local. Giữ nút callback tắt nếu chưa có signing secret của endpoint này. Kiểm tra giao dịch thử bằng thẻ test Stripe và kiểm tra sự kiện gửi thành công trên Dashboard. [Stripe webhook signatures](https://docs.stripe.com/webhooks/signature) · [Stripe testing](https://docs.stripe.com/testing)

```bash
sudo python3 FinResolve/infra/uoi01/collect_host.py \
  --mount "$(sudo docker info --format '{{.DockerRootDir}}')" \
  --output-dir /var/lib/finresolve-metrics
```

### ZaloPay Sandbox

L?y App ID v? Key1 ?? ???c c?p cho Sandbox t? ZIP n?i b?. Th?m c?c bi?n sau v?o ENV hi?n c? b?ng editor.

```dotenv
COMMERCE_ZALOPAY_CHECKOUT_ENABLED=true
COMMERCE_ZALOPAY_QUERY_ENABLED=true
COMMERCE_ZALOPAY_APP_ID=
COMMERCE_ZALOPAY_KEY1=
```

Gi? Stripe ho?t ??ng v? d?ng Query cho ZaloPay. Hosted Checkout quay v? shop host hi?n c?. Ch?y production preflight v? ki?m tra c? hai ph??ng th?c trong payload bootstrap. V?i App 2554 c?ng khai, ledger gi? provenance c?a m?i tr??ng Shared Sandbox v? FinResolve ch? hi?n th? b?ng ch?ng demo.

### System Health

Lệnh lấy mẫu phía trên có thể dùng để chẩn đoán. Cài timer sau khi triển khai code tại `/opt/momo`. Nếu dùng checkout, project Docker hoặc thư mục metrics khác, sửa `ExecStart`, `ReadWritePaths` và `UOI_HOST_METRICS_DIR` theo cùng cấu hình trước khi bật timer. Đặt `--mount` tại filesystem chứa Docker data nếu Docker dùng đĩa riêng.

```bash
sudo install -d -m 755 /var/lib/finresolve-metrics
sudo install -m 644 FinResolve/infra/production/finresolve-metrics.service /etc/systemd/system/
sudo install -m 644 FinResolve/infra/production/finresolve-metrics.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now finresolve-metrics.timer
sudo systemctl start finresolve-metrics.service
sudo systemctl status finresolve-metrics.timer --no-pager
sudo journalctl -u finresolve-metrics.service -n 15 --no-pager
```

Mỗi 15 giây, collector chạy trên host và ghi vào thư mục mount read-only của FinResolve API. Lịch sử giữ tối đa 240 mẫu trong một giờ. Docker CLI chạy trên host và giới hạn theo project Compose. GPU/VRAM có số liệu khi `nvidia-smi` hoạt động. Cảnh báo xuất hiện khi CPU, RAM hoặc filesystem đạt 90%.

Mở `https://admin.finresolve.online/experience/operations#health` với thông tin đăng nhập platform. Kiểm tra thời điểm cập nhật, danh sách container và trạng thái dịch vụ. Tắt collector bằng `sudo systemctl disable --now finresolve-metrics.timer`. Snapshot hết hiệu lực sau 45 giây.

KPI Tổng quan dùng hồ sơ thuộc managed workspace theo ngày UTC. P95 đo từ lúc nhận hồ sơ đến lần xác minh thành công đầu tiên của hồ sơ đã giải quyết. Benchmark trích từ báo cáo đã ghim Git SHA. Chi phí ước tính lấy từ lượt sinh model có giá. Hóa đơn project hiển thị theo tháng và tiền tệ gốc.

## 3. Cài Nginx và kiểm tra TLS

Các lệnh dưới đây giả định site `/etc/nginx/sites-enabled/finresolve` trỏ đến file được nêu trong yêu cầu. Kiểm tra cấu hình đang chạy và cơ chế renewal trước khi đổi site.

```bash
sudo readlink -f /etc/nginx/sites-enabled/finresolve
sudo certbot certificates
sudo nginx -V 2>&1 | tr ' ' '\n' | grep http_realip_module
sudo nginx -V 2>&1 | tr ' ' '\n' | grep http_auth_request_module
sudo openssl x509 -in /etc/letsencrypt/live/finresolve.online/fullchain.pem \
  -noout -ext subjectAltName
sudo install -d -m 755 /var/www/letsencrypt/.well-known/acme-challenge
sudo htpasswd -cB /etc/nginx/finresolve-admin.htpasswd ten_quan_tri
sudo chown root:www-data /etc/nginx/finresolve-admin.htpasswd
sudo chmod 640 /etc/nginx/finresolve-admin.htpasswd
```

`htpasswd` thuộc `apache2-utils`. Dùng `-c` khi tạo file lần đầu. Nhập mật khẩu tại prompt. Thêm tài khoản sau đó bằng `htpasswd -B`. Bốn hostname phải nằm trong SAN và đầy đủ chuỗi chứng chỉ. Giữ file Let's Encrypt và renewal hiện có. Nếu Certbot dùng webroot riêng, đặt `root` của location ACME theo webroot đã cấu hình.

Tạo danh sách Cloudflare đáng tin cậy từ danh sách CIDR chính thức. Nginx chỉ tin `CF-Connecting-IP` từ các mạng này. Kết nối trực tiếp dùng địa chỉ TCP của khách. Trong dashboard Cloudflare, kiểm tra Full (strict) và các Cache Rule không ghi đè `no-store` cho HTML, API và callback. [Khôi phục IP khách](https://developers.cloudflare.com/support/troubleshooting/restoring-visitor-ips/restoring-original-visitor-ips/), [dải mạng Cloudflare](https://www.cloudflare.com/ips/).

```bash
realip=$(mktemp)
python3 - > "$realip" <<'PY'
import ipaddress
import urllib.request

print("real_ip_header CF-Connecting-IP;")
for version in (4, 6):
    with urllib.request.urlopen(f"https://www.cloudflare.com/ips-v{version}", timeout=10) as response:
        networks = [ipaddress.ip_network(line) for line in response.read().decode().splitlines()]
    assert networks and all(network.version == version and network.is_global for network in networks)
    for network in networks:
        print(f"set_real_ip_from {network};")
PY
test -s "$realip"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
sudo cp -a /etc/nginx/sites-available/finresolve "/etc/nginx/finresolve-site.$stamp.bak"
sudo install -m 644 "$realip" /etc/nginx/conf.d/finresolve-cloudflare-realip.conf
sudo install -m 644 FinResolve/infra/nginx-production-proxy.conf /etc/nginx/snippets/finresolve-proxy.conf
sudo install -m 644 FinResolve/infra/nginx-production.conf /etc/nginx/sites-available/finresolve
if sudo nginx -t; then
  sudo systemctl reload nginx
else
  sudo cp -a "/etc/nginx/finresolve-site.$stamp.bak" /etc/nginx/sites-available/finresolve
fi
rm -f -- "$realip"
```

Chạy khối cài đặt với `set -e`. Nếu để Nginx cấu hình/Certbot ở file khác, giữ bản sao và điều chỉnh chính xác path đó. Refresh danh sách CIDR theo cách tương tự và chạy `nginx -t` trước khi reload. Có thể diễn tập `sudo certbot renew --dry-run` sau khi nhóm duyệt thay đổi host. Các điểm vào sau khi reload:

| Domain | Web | API cùng origin |
| --- | --- | --- |
| `finresolve.online` | Redirect 308 sang `https://shop.finresolve.online/` | Redirect tại Nginx |
| `admin.finresolve.online` | `/experience` (gồm mục quản trị), `/demo` và `/policies` trên 3000 | `/api/v1` tại 8000, khóa route nội bộ. Platform dùng xác thực riêng |
| `shop.finresolve.online` | Storefront tại 3100 | `/api/v1/store/` tại 8100 |
| `payment.finresolve.online` | HTTPS callback Stripe Sandbox | `POST /api/v1/payments/stripe/webhook` tại 8100 |
| `merchant.finresolve.online` | `/merchant` tại 3100 với Merchant Operations | Allowlist Merchant và `GET /api/v1/store/live` trên 8100. Cookie `__Host-finshop_merchant` |

Nginx đến Docker qua loopback với 3000, 3100, 8000 và 8100. Bridge gateway được Uvicorn tin phải đúng với danh sách IPAM trong Compose. Nếu đổi port hoặc CIDR để tránh xung đột host, cập nhật phần tương ứng và kiểm tra lại proxy. PostgreSQL, Supervisor, monitor và Commerce worker chạy nội bộ. Giữ 22 giới hạn IP quản trị. Kiểm tra từ ngoài host chỉ 80/443 truy cập công khai. Đường webhook Stripe chỉ nhận POST và ứng dụng trả 404 khi callback tắt. Cloudflare cần chuyển nguyên body cùng header `Stripe-Signature` đến Nginx. Nginx trả 404 cho các callback và đường return cũ của VNPAY và ZaloPay.

## 4. Deploy và smoke

Lấy SHA 40 ký tự từ lần phát hành đã đưa đủ bốn image lên GHCR. Thay giá trị `RELEASE_SHA_DA_PUBLISH` bằng SHA đó.

```bash
(
  set -e
  cd /opt/momo
  release=RELEASE_SHA_DA_PUBLISH
  git fetch origin main
  git merge-base --is-ancestor "$release" FETCH_HEAD
  git switch --detach "$release"
  sudo bash FinResolve/infra/production/deploy.sh "$release"
)
```

Lệnh deploy kiểm tra cấu hình và lấy image trước khi dừng ứng dụng. Với một release đã ghi trạng thái, script tạm dừng các tiến trình ứng dụng, sao lưu hai DB và biên lai, khởi động image mới, chạy migration rồi kiểm tra 10 container và các route Nginx. Dự kiến có gián đoạn trong thời gian backup, migrate và startup. Smoke dùng SNI trên loopback. Từ ngoài EC2, kiểm tra ba portal, redirect domain gốc, LIVE, workspace Merchant và Stripe Sandbox Checkout qua Cloudflare.

Chạy lại healthcheck bằng `sudo bash FinResolve/infra/production/smoke.sh "$release"`. Đọc revision sau migration bằng các lệnh sau.

```bash
sudo bash -c '
  source FinResolve/infra/production/common.sh
  set_release "$(cat "$state_dir/current")"
  compose exec -T api alembic current
  compose exec -T commerce-api alembic current
'
```

### Cấp workspace Merchant

Lấy merchant ID, Commerce session ID và epoch từ phiên Merchant đã xác thực. Xác nhận service credential của FinResolve có quyền đọc đúng scope. Sau đó mới chạy CLI trên host.

```bash
sudo bash -c '
  source FinResolve/infra/production/common.sh
  set_release "$(cat "$state_dir/current")"
  compose exec -T api python -m app.product_operations.cli install "$1" "$2" "$3"
' _ "$MERCHANT_ID" "$COMMERCE_SESSION_ID" "$COMMERCE_EPOCH"
```

Giữ ID và revision mà CLI trả về để gia hạn hoặc thu hồi đúng grant. Trạng thái kết nối có thể chưa mới trong khoảng thời gian chờ monitor đọc nguồn lần đầu. [Vòng đời workspace UOI](FinResolve/docs/handoffs/uoi01/WORKSPACE_LIFECYCLE.md).

## 5. Backup, restore và rollback

```bash
release=$(sudo cat /var/lib/finresolve-deploy/current)
sudo bash FinResolve/infra/production/database.sh backup "$release" \
  "/var/lib/finresolve-deploy/backups/manual-$(date -u +%Y%m%dT%H%M%SZ)"
sudo bash FinResolve/infra/production/rollback.sh
```

Backup chứa hai dump custom-format của PostgreSQL, archive biên lai riêng tư, SHA release và checksum. Giữ bản sao đã mã hóa ngoài EC2 theo lịch sao lưu của nhóm, giới hạn quyền đọc và diễn tập restore. Backup trước deploy nằm dưới `/var/lib/finresolve-deploy/backups`.

Rollback ứng dụng chỉ khởi động release cũ khi cả hai revision Alembic hiện tại khớp đúng với image cũ. Deploy lỗi tự thực hiện cùng kiểm tra và thử khởi động release trước. Nếu schema không tương thích, giữ ứng dụng dừng và phục hồi vào project mới. Sao chép file env sang file recovery mode 600 với bridge riêng và port thay thế. Giữ các secret cũ cần để đọc dữ liệu khôi phục. Ví dụ, dùng subnet `172.30.99.0/24`, gateway `172.30.99.1` và bốn host port 3001, 3101, 8001, 8101 nếu khả dụng.

```bash
backup=/var/lib/finresolve-deploy/backups/DUONG_DAN_BACKUP_DA_CHON
release=$(sudo cat "$backup/release")
sudo env FINRESOLVE_ENV_FILE=/etc/finresolve/recovery.env \
  FINRESOLVE_STATE_DIR=/var/lib/finresolve-recovery \
  FINRESOLVE_PROJECT=finresolve-recovery-drill \
  bash FinResolve/infra/production/database.sh restore "$release" "$backup"
```

Restore từ chối project có volume/container sẵn. Sau khi kiểm tra schema, xác minh đơn hàng, số lượng case và biên lai ở project phục hồi. Cutover sang project phục hồi cần người quản trị chọn thời điểm, thống nhất các thay đổi kể từ snapshot và chỉnh upstream tương ứng. Giữ volume cũ để đối chiếu. Khôi phục site Nginx khi cần bằng bản `.bak` tương ứng, chạy `nginx -t` rồi reload.
