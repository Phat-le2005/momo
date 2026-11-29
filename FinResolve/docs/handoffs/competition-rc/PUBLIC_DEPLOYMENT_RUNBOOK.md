# Public deployment runbook

Trạng thái Internet `NOT_VERIFIED`. Chỉ thực hiện phần Cloudflare sau khi owner duyệt hostname và thời điểm công bố.

## Chuẩn bị project riêng trong WSL

Từ repository root tại code đã review, dùng Docker Compose V2 có hỗ trợ `!reset`. Chỉ tạo env mới cho project RC.

```bash
umask 077
export RC_ENV="$HOME/.config/finresolve/competition-rc.env"
python3 - <<'PY'
import os
import secrets
from pathlib import Path
from FinResolve.infra.init_local_secrets import generate_local_env

env_path = Path(os.environ["RC_ENV"])
new_file = not env_path.exists()
generate_local_env(env_path)
if new_file:
    with env_path.open("a", encoding="utf-8") as stream:
        for name in ("POSTGRES_PASSWORD", "COMMERCE_POSTGRES_PASSWORD"):
            stream.write(f"{name}={secrets.token_hex(32)}\n")
PY
chmod 600 "$RC_ENV"
```

Trong file riêng này, đặt `FINRESOLVE_RC_HOST` và `FINSHOP_RC_HOST` thành hai hostname khác nhau được owner cấp, không gồm scheme, port hoặc path. Đặt `RC_INGRESS_PORT=8280` hoặc chọn cổng loopback trống. Giữ `MODEL_API_KEY` trống để chạy `DEMO_RULES`. Nếu đã nghiệm thu Live AI, nhập model/key được duyệt trực tiếp vào file riêng. Không in nội dung file hoặc truyền key qua build args. Giữ file env riêng của Limited Sandbox nguyên vẹn.

```bash
rc() {
  docker compose -p finresolve-competition-rc --env-file "$RC_ENV" \
    -f FinResolve/infra/docker-compose.yml \
    -f FinResolve/infra/docker-compose.competition-rc.yml "$@"
}
rc config --quiet
rc up -d --build --wait
rc ps
rc exec -T rc-ingress nginx -t
rc exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=4)"
rc exec -T commerce-api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/readyz', timeout=4)"
```

Hai frontend gọi API qua cùng origin. Policy Center lấy dữ liệu từ Next.js server với `FINRESOLVE_POLICY_API_ORIGIN=http://api:8000`. Overlay gỡ host ports khỏi hai PostgreSQL, hai API và frontend trực tiếp. Chỉ Nginx bind `127.0.0.1:8280`; FinShop đi qua storefront gateway hiện hữu. Ingress chặn operation operator, service, merchant, IPN trên demo LOCAL_MOCK và chặn mock-pay của FinShop. API FinResolve tiếp tục kiểm session và giới hạn lượt gọi; ingress giới hạn body 1 MiB và bỏ header operator trước khi chuyển tiếp. Với reverse proxy, giới hạn theo peer phía API được chia sẻ. Cấu hình rate limit theo visitor tại Cloudflare nếu gói của owner hỗ trợ, giữ nguyên giới hạn ứng dụng.

## Cloudflare và smoke test sau khi được phép

1. Owner cấu hình hai Published Application Routes, cùng origin `http://127.0.0.1:8280` trong WSL. Giữ hostname gốc để ingress phân luồng, bật HTTPS tại edge và tránh cache HTML/API demo. Cấu hình cũ của VNPAY/IPN giữ ở gateway riêng. [Cloudflare Published Applications](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/)
2. Nếu connector đã được cấp phép bắt đầu, chạy `cloudflared tunnel run --token-file "$RC_TUNNEL_TOKEN_FILE"` từ WSL với file riêng của tunnel đã được duyệt. Rà lại published route trước khi start.
3. Dùng trình duyệt mới từ ngoài mạng. Mở homepage, `/policies`, chi tiết pinned, Playground và `/demo`. Chạy ca guest synthetic và mở Case. `/experience` công khai là preview của shared workspace. Người trình diễn dùng đường vận hành riêng cho thao tác operator.
4. Mở FinShop, xem catalog, tạo guest và kiểm giỏ hàng/checkout với thông tin synthetic. Thanh toán `LOCAL_MOCK` dùng kịch bản FinResolve hoặc đường operator local. Public storefront giữ giới hạn mock-pay.
5. Kiểm HTTPS hợp lệ, mọi web request đi qua đúng origin và anonymous vào Case riêng bị từ chối. Kiểm /healthz, upload không hợp lệ hoặc vượt 1 MiB, session chéo và quota. Thử đường merchant/service, reset chung, OpenAPI và IPN trên hostname RC phải bị chặn. Không thử trên môi trường VNPAY đang nghiệm thu.

Nếu Gemini lỗi hoặc hết quota, làm trống key trong env riêng rồi chạy `rc up -d --force-recreate api worker`. Xác nhận nhãn `DEMO_RULES` trên API và trên lượt chạy. Dừng riêng RC bằng `rc stop` để giữ volumes và dữ liệu. Tắt routes/connector theo cửa sổ đã được owner cấp.
