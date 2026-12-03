# Triển khai FinResolve và FinShop trên EC2

Môi trường đích là Ubuntu 24.04 amd64, EC2 tại `ap-southeast-2`, Nginx 1.24 trên host. Production bật Merchant Operations và Platform Admin theo profile UOI. Merchant có quyền đọc nguồn và tiếp nhận việc trong scope đã cấp. Luồng LOCAL_MOCK hoàn tất và phục hồi D01 chạy trong Development với dữ liệu giả lập. Bật một provider Sandbox cần phê duyệt và nghiệm thu riêng.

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

`UOI_DELEGATION_SECRET` được dùng chung cho hai API nội bộ. `UOI_PLATFORM_PASSWORD` dành riêng cho tài khoản `platform` của Backend. Dùng credential `htpasswd` riêng cho FinResolve Experience, Demo và Policy. Có thể dùng collector UOI có sẵn để cập nhật số liệu host vào thư mục metrics chỉ đọc. Platform báo `UNAVAILABLE` khi chưa có snapshot hợp lệ. Không cấp Docker socket cho ứng dụng.

```bash
sudo python3 FinResolve/infra/uoi01/collect_host.py \
  --mount "$(sudo docker info --format '{{.DockerRootDir}}')" \
  --output-dir /var/lib/finresolve-metrics
```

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
| `admin.finresolve.online` | `/experience`, `/demo`, `/policies` và `/platform` trên 3000 | `/api/v1` tại 8000, khóa route nội bộ. Platform dùng xác thực riêng |
| `shop.finresolve.online` | Storefront tại 3100 | `/api/v1/store/` và route IPN VNPAY tại 8100, provider tắt theo mặc định |
| `merchant.finresolve.online` | `/merchant` tại 3100 với Merchant Operations | Allowlist Merchant và `GET /api/v1/store/live` trên 8100. Cookie `__Host-finshop_merchant` |

Nginx đến Docker qua loopback với 3000, 3100, 8000 và 8100. Bridge gateway được Uvicorn tin phải đúng với danh sách IPAM trong Compose. Nếu đổi port hoặc CIDR để tránh xung đột host, cập nhật phần tương ứng và kiểm tra lại proxy. PostgreSQL, Supervisor, monitor và Commerce worker chạy nội bộ. Giữ 22 giới hạn IP quản trị. Kiểm tra từ ngoài host chỉ 80/443 truy cập công khai. Hồ sơ mặc định tắt các provider thanh toán bên ngoài. Nginx trả 404 cho webhook Stripe và callback ZaloPay trên Shop. Hai callback này dùng gateway cô lập của UOI pilot khi có phê duyệt và thông tin Sandbox đúng. [Cấu hình callback UOI](FinResolve/infra/TEAM_SETUP.md#uoi--ba-giao-diện-https)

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
  sudo bash FinResolve/infra/production/check-environment.sh "$release"
  sudo bash FinResolve/infra/production/deploy.sh "$release"
  sudo bash FinResolve/infra/production/smoke.sh "$release"
)
```

Lệnh deploy lấy image trước khi dừng ứng dụng. Với một release đã ghi trạng thái, script tạm dừng các tiến trình ứng dụng, sao lưu hai DB và biên lai, khởi động image mới và kiểm tra 10 container cùng các route qua Nginx. Dự kiến có gián đoạn trong thời gian backup, migrate và startup. Smoke dùng SNI trên loopback. Từ ngoài EC2, kiểm tra ba portal và redirect domain gốc qua Cloudflare. Xác nhận video LIVE, đăng nhập Merchant, đọc kết nối workspace, Platform Admin và luồng Demo trong FinResolve. Checkout thanh toán cần provider Sandbox đã được duyệt.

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
