#!/usr/bin/env bash
# One-time EC2 host bootstrap for FinResolve & FinShop Production.
# Reads credentials from environment variables (never hardcoded in Git).
set -Eeuo pipefail
umask 077

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run with sudo: sudo -E bash $0" >&2
  exit 1
fi

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
env_file=${FINRESOLVE_ENV_FILE:-/etc/finresolve/production.env}
htpasswd_file=${FINRESOLVE_HTPASSWD_FILE:-/etc/nginx/finresolve-admin.htpasswd}

if ! command -v htpasswd >/dev/null; then
  apt-get update -qq && apt-get install -y -qq apache2-utils
fi
for cmd in openssl htpasswd nginx python3 docker; do
  command -v "$cmd" >/dev/null || { echo "Missing required command: $cmd" >&2; exit 1; }
done

: "${MERCHANT_USERNAME:?Set MERCHANT_USERNAME (e.g. merchant@finresolve.online)}"
: "${MERCHANT_PASSWORD:?Set MERCHANT_PASSWORD (>= 12 chars)}"
: "${OPERATOR_TOKEN:?Set OPERATOR_TOKEN (>= 12 chars)}"
: "${ADMIN_BASIC_USER:?Set ADMIN_BASIC_USER (e.g. admin@finresolve.online)}"
: "${ADMIN_BASIC_PASS:?Set ADMIN_BASIC_PASS}"
: "${JUDGE_BASIC_USER:?Set JUDGE_BASIC_USER (e.g. judge)}"
: "${JUDGE_BASIC_PASS:?Set JUDGE_BASIC_PASS}"
: "${STRIPE_ACCOUNT_ID:?Set STRIPE_ACCOUNT_ID (acct_...)}"
: "${STRIPE_SECRET_KEY:?Set STRIPE_SECRET_KEY (sk_test_... or rk_test_...)}"

install -d -m 700 /etc/finresolve /var/lib/finresolve-deploy
install -d -m 755 /var/lib/finresolve-metrics /var/www/letsencrypt/.well-known/acme-challenge

# 1. Create/update Nginx Basic Auth credentials for Admin & Judge portals.
htpasswd -cbB "$htpasswd_file" "$JUDGE_BASIC_USER" "$JUDGE_BASIC_PASS"
htpasswd -bB "$htpasswd_file" "$ADMIN_BASIC_USER" "$ADMIN_BASIC_PASS"
chown root:www-data "$htpasswd_file"
chmod 640 "$htpasswd_file"
echo "Configured Basic Auth users in $htpasswd_file: $JUDGE_BASIC_USER, $ADMIN_BASIC_USER"

# 2. Initialize /etc/finresolve/production.env (preserve existing DB passwords if file exists).
if [[ ! -f "$env_file" ]]; then
  install -m 600 "$repo_dir/FinResolve/infra/.env.production.example" "$env_file"
fi

python3 - "$env_file" <<'PY'
import os
import secrets
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
values: dict[str, str] = {}
order: list[str] = []
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()
        order.append(k.strip())

def ensure_hex32(key: str) -> None:
    if not values.get(key) or len(values[key]) < 32:
        values[key] = secrets.token_hex(32)

for secret_key in (
    "POSTGRES_PASSWORD",
    "COMMERCE_POSTGRES_PASSWORD",
    "DEMO_APPROVAL_SECRET",
    "JUDGE_ADMIN_SECRET",
    "COMMERCE_AUTH_SECRET",
    "COMMERCE_SERVICE_API_KEY",
    "COMMERCE_MOCK_PROVIDER_SECRET",
    "UOI_DELEGATION_SECRET",
    "UOI_PLATFORM_PASSWORD",
):
    ensure_hex32(secret_key)

values["COMMERCE_TEST_MERCHANT_USERNAME"] = os.environ["MERCHANT_USERNAME"].strip()
values["COMMERCE_TEST_MERCHANT_PASSWORD"] = os.environ["MERCHANT_PASSWORD"].strip()
values["EXPERIENCE_OPERATOR_TOKEN"] = os.environ["OPERATOR_TOKEN"].strip()
values["COMMERCE_STRIPE_ACCOUNT_ID"] = os.environ["STRIPE_ACCOUNT_ID"].strip()
values["COMMERCE_STRIPE_SECRET_KEY"] = os.environ["STRIPE_SECRET_KEY"].strip()
if os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip():
    values["COMMERCE_STRIPE_WEBHOOK_SECRET"] = os.environ["STRIPE_WEBHOOK_SECRET"].strip()
    values["COMMERCE_STRIPE_CALLBACK_ENABLED"] = "true"
if os.environ.get("IMAGE_REPOSITORY", "").strip():
    values["IMAGE_REPOSITORY"] = os.environ["IMAGE_REPOSITORY"].strip().lower()

out: list[str] = []
written: set[str] = set()
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith("#") and "=" in line:
        k = line.split("=", 1)[0].strip()
        out.append(f"{k}={values.get(k, '')}")
        written.add(k)
    else:
        out.append(line)
for k, v in values.items():
    if k not in written:
        out.append(f"{k}={v}")

path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
chmod 600 "$env_file"
echo "Updated $env_file (mode 600, values redacted)"

# 3. Install Cloudflare Real-IP list + Nginx production site config.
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
install -m 644 "$realip" /etc/nginx/conf.d/finresolve-cloudflare-realip.conf
rm -f -- "$realip"
install -m 644 "$repo_dir/FinResolve/infra/nginx-production-proxy.conf" /etc/nginx/snippets/finresolve-proxy.conf
install -m 644 "$repo_dir/FinResolve/infra/nginx-production.conf" /etc/nginx/sites-available/finresolve
rm -f /etc/nginx/sites-enabled/default
ln -sfn /etc/nginx/sites-available/finresolve /etc/nginx/sites-enabled/finresolve
nginx -t
systemctl reload nginx

# 4. Install host metrics collector timer + GitOps Auto-CD timer.
install -m 644 "$repo_dir/FinResolve/infra/production/finresolve-metrics.service" /etc/systemd/system/
install -m 644 "$repo_dir/FinResolve/infra/production/finresolve-metrics.timer" /etc/systemd/system/
install -m 644 "$repo_dir/FinResolve/infra/production/finresolve-cd.service" /etc/systemd/system/
install -m 644 "$repo_dir/FinResolve/infra/production/finresolve-cd.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now finresolve-metrics.timer
systemctl start finresolve-metrics.service || true
systemctl enable --now finresolve-cd.timer

echo "EC2 host setup complete. Auto-CD timer enabled (polls integration/finresolve-three-hosts every 60s)."
echo "Platform admin username: platform (password stored in UOI_PLATFORM_PASSWORD inside $env_file)."
