#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

if [[ $# -gt 0 ]]; then set_release "$1"; fi
: "${RELEASE_TAG:?Pass a release tag or export RELEASE_TAG}"
compose ps --format json | python3 -c '
import json, sys
raw = sys.stdin.read().strip()
containers = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines()]
if len(containers) != 10 or any(c["State"] != "running" or c["Health"] != "healthy" for c in containers):
    sys.exit("Expected 10 running and healthy containers")
print("10/10 Compose containers healthy")
'

# Resolve each published port from Compose, including a local QA override.
port() { compose port "$1" "$2" | cut -d: -f2; }
check() {
    local expected=$1 url=$2
    shift 2
    local observed
    observed=$(curl --silent --show-error --output /dev/null --max-time 15 \
        --write-out '%{http_code}' "$@" "$url")
    [[ $observed == "$expected" ]] || { echo "$url returned $observed, expected $expected" >&2; return 1; }
    printf '%s %s\n' "$observed" "$url"
}

check 200 "http://127.0.0.1:$(port api 8000)/readyz"
check 200 "http://127.0.0.1:$(port commerce-api 8100)/readyz"
stripe_callback=$(compose config --format json | python3 -c "
import json, sys
env = json.load(sys.stdin)['services']['commerce-api']['environment']
print(env['COMMERCE_STRIPE_CALLBACK_ENABLED'])
")
curl --silent --show-error --fail --max-time 15 \
    "http://127.0.0.1:$(port commerce-api 8100)/api/v1/store/bootstrap" | python3 -c '
import json, sys
bootstrap = json.load(sys.stdin)
expected = {"STRIPE_SANDBOX"}
methods = [method for method in bootstrap["payment_methods"] if method["available"]]
if (
    bootstrap["payment_context"]["data_source_mode"] != "SANDBOX"
    or bootstrap["payment_context"]["customer_test_controls"]
    or {method["id"] for method in methods} != expected
):
    sys.exit("Hosted Checkout methods do not match the selected payment profile")
print("Expected Checkout capability is ready")
'
check 200 "http://127.0.0.1:$(port web 3000)/"
check 200 "http://127.0.0.1:$(port web 3000)/experience"
check 200 "http://127.0.0.1:$(port web 3000)/demo"
check 200 "http://127.0.0.1:$(port commerce-web 3100)/merchant"

if [[ ${PRODUCTION_CHECK_EDGE:-true} == true ]]; then
    edge() {
        local expected=$1 host=$2 path=$3
        check "$expected" "https://$host$path" --resolve "$host:443:127.0.0.1"
    }
    edge 200 finresolve.online /
    edge 302 finresolve.online /experience
    edge 302 finresolve.online /demo
    edge 302 admin.finresolve.online /experience
    edge 302 admin.finresolve.online '/demo?tab=mission-control'
    edge 200 admin.finresolve.online /login
    edge 404 admin.finresolve.online /api/v1/portal/auth/session
    edge 308 admin.finresolve.online /platform
    edge 302 admin.finresolve.online /experience/operations
    edge 401 admin.finresolve.online /api/v1/platform/summary
    edge 401 admin.finresolve.online /api/v1/platform/commerce-overview
    edge 401 admin.finresolve.online /api/v1/platform/live-overview
    edge 401 admin.finresolve.online /api/v1/platform/monitoring
    curl -fsS --resolve admin.finresolve.online:443:127.0.0.1 \
        https://admin.finresolve.online/healthz | python3 -c 'import json,sys; s=json.load(sys.stdin); assert s["service"]=="finresolve-api" and s["status"]=="ok" and s["database"]["status"]=="ok"'
    edge 401 admin.finresolve.online /api/v1/platform/status
    edge 401 admin.finresolve.online /api/v1/experience/overview
    edge 404 admin.finresolve.online /api/v1/internal/merchant-operations
    edge 200 shop.finresolve.online /api/v1/store/bootstrap
    if [[ $stripe_callback == true ]]; then
        edge 405 payment.finresolve.online /api/v1/payments/stripe/webhook
        edge 404 payment.finresolve.online /api/v1/payments/zalopay/callback
        edge 404 payment.finresolve.online /api/v1/store/bootstrap
        check 400 "https://payment.finresolve.online/api/v1/payments/stripe/webhook" \
            --resolve payment.finresolve.online:443:127.0.0.1 -X POST -d '{}'
    fi
    edge 404 shop.finresolve.online /api/v1/merchant/overview
    edge 404 shop.finresolve.online /api/v1/payments/stripe/webhook
    edge 404 shop.finresolve.online /api/v1/payments/zalopay/callback
    edge 404 shop.finresolve.online /api/v1/payments/vnpay/ipn
    edge 404 shop.finresolve.online /payment/zalopay/return
    edge 404 shop.finresolve.online /payment/vnpay/return
    edge 200 merchant.finresolve.online /merchant
    edge 401 merchant.finresolve.online /api/v1/merchant/overview
    edge 401 merchant.finresolve.online /api/v1/merchant/operations/work
    edge 404 merchant.finresolve.online /api/v1/service/orders
fi
