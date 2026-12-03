#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

set_release "${1:?Usage: check-environment.sh COMMIT_SHA}"
command -v docker curl python3 flock openssl >/dev/null
test -r "$env_file"
[[ $(stat -c '%a' "$env_file") == 600 ]] || { echo "Set mode 600 on $env_file" >&2; exit 1; }
docker info --format 'Docker server {{.ServerVersion}} · {{.Architecture}} · {{.NCPU}} CPUs'
compose version
compose config --format json | python3 -c '
import json, re, sys
config = json.load(sys.stdin)
services = config["services"]
expected_ports = {"api": 8000, "web": 3000, "commerce-api": 8100, "commerce-web": 3100}
for name, service in services.items():
    ports = service.get("ports", [])
    if name not in expected_ports:
        if ports:
            sys.exit(f"{name}: internal service publishes a port")
        continue
    if len(ports) != 1 or ports[0]["host_ip"] != "127.0.0.1" or ports[0]["target"] != expected_ports[name]:
        sys.exit(f"{name}: expected a single IPv4 loopback binding")
if not all(re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._/-]*:[0-9a-f]{40}", services[n]["image"]) for n in expected_ports):
    sys.exit("Release images must use the GHCR repository and the selected commit SHA")
if int(services["worker"].get("scale", 1)) != 2 or len(services) != 9:
    sys.exit("Expected nine services with two Supervisor replicas")
if [services[n]["environment"]["POSTGRES_PASSWORD"] for n in ("db", "commerce-db")].count(
    services["db"]["environment"]["POSTGRES_PASSWORD"]
) != 1:
    sys.exit("Use different passwords for the two databases")
for name in ("db", "commerce-db"):
    value = services[name]["environment"]["POSTGRES_PASSWORD"]
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        sys.exit(f"{name}: set PostgreSQL password using openssl rand -hex 32")
api = services["api"]["environment"]
shop = services["commerce-api"]["environment"]
required = {
    "DEMO_APPROVAL_SECRET": api.get("DEMO_APPROVAL_SECRET", ""),
    "JUDGE_ADMIN_SECRET": api.get("JUDGE_ADMIN_SECRET", ""),
    "EXPERIENCE_OPERATOR_TOKEN": api.get("EXPERIENCE_OPERATOR_TOKEN", ""),
    "UOI_DELEGATION_SECRET": api.get("MERCHANT_DELEGATION_SECRET", ""),
    "UOI_PLATFORM_PASSWORD": api.get("PLATFORM_ADMIN_PASSWORD", ""),
    **{name: shop.get(name, "") for name in (
        "COMMERCE_AUTH_SECRET", "COMMERCE_SERVICE_API_KEY", "COMMERCE_MOCK_PROVIDER_SECRET",
        "COMMERCE_TEST_MERCHANT_PASSWORD",
    )},
}
for name, value in required.items():
    if len(value) < 32 or re.search(r"change.me|default|example|local.only|placeholder", value, re.I):
        sys.exit(f"{name}: set a strong unique value")
if len(set(required.values())) != len(required):
    sys.exit("Use separate secrets for each purpose")
if shop.get("COMMERCE_MERCHANT_DELEGATION_SECRET") != required["UOI_DELEGATION_SECRET"]:
    sys.exit("Delegation credentials must match in the two APIs")
for name in ("api", "worker", "monitor-worker"):
    env = services[name]["environment"]
    if env.get("MERCHANT_OPERATIONS_ENABLED") != "true" or env.get("AUTONOMOUS_RECOVERY_ENABLED") != "false" or env.get("COMMERCE_WRITE_KEY") or env.get("COMMAND_AUTH_SIGNING_SECRET"):
        sys.exit(f"{name}: production requires the UOI read-only profile")
for name in ("commerce-api", "commerce-worker"):
    env = services[name]["environment"]
    if env.get("COMMERCE_RECOVERY_WRITE_ENABLED") != "false" or env.get("COMMERCE_ENABLE_MOCK_PAYMENT_TEST_API") != "false" or env.get("COMMERCE_SERVICE_WRITE_API_KEY") or env.get("COMMERCE_COMMAND_AUTH_SIGNING_SECRET"):
        sys.exit(f"{name}: production must fence Finance recovery and test writes")
    if env.get("COMMERCE_SOURCE_MODE") != "SANDBOX" or env.get("COMMERCE_PRODUCT_PAYMENT_PROFILE") != "true":
        sys.exit(f"{name}: production requires the Sandbox payment profile")
    if any(env.get(f"COMMERCE_{flag}") != "false" for flag in (
        "VNPAY_ENABLED", "VNPAY_QUERYDR_ENABLED", "VNPAY_REFUND_ENABLED",
        "ZALOPAY_CALLBACK_ENABLED", "ZALOPAY_SHARED_DEMO_ENABLED",
    )):
        sys.exit(f"{name}: VNPAY and ZaloPay callbacks must stay closed")
    if (
        env.get("COMMERCE_STRIPE_CHECKOUT_ENABLED") != "true"
        or env.get("COMMERCE_STRIPE_QUERY_ENABLED") != "true"
        or not re.fullmatch(r"acct_[A-Za-z0-9]{8,64}", env.get("COMMERCE_STRIPE_ACCOUNT_ID", ""))
        or not re.fullmatch(r"(sk|rk|rkcs)_test_[A-Za-z0-9_]+", env.get("COMMERCE_STRIPE_SECRET_KEY", ""))
    ):
        sys.exit(f"{name}: configure Stripe Sandbox Checkout and Query credentials")
    if env.get("COMMERCE_STRIPE_CALLBACK_ENABLED") == "true" and (
        env.get("COMMERCE_STRIPE_CALLBACK_TRANSPORT") != "SANDBOX_HTTPS"
        or env.get("COMMERCE_HOSTED_CALLBACK_GATEWAY_HOST") != "payment.finresolve.online"
        or not re.fullmatch(r"whsec_[A-Za-z0-9_]{20,}", env.get("COMMERCE_STRIPE_WEBHOOK_SECRET", ""))
    ):
        sys.exit(f"{name}: provide the signing secret for the Stripe HTTPS endpoint")
worker = services["commerce-worker"]["environment"]
prefixes = ("COMMERCE_STRIPE_", "COMMERCE_ZALOPAY_", "COMMERCE_HOSTED_", "COMMERCE_PAYMENT_PRODUCT_DEMO_")
if any(shop.get(k) != worker.get(k) for k in shop.keys() | worker.keys() if k.startswith(prefixes)):
    sys.exit("Commerce API and worker payment configuration differs")
if shop["COMMERCE_STRIPE_CALLBACK_ENABLED"] == "true" and (
    shop["COMMERCE_HOSTED_CALLBACK_GATEWAY_HOST"] != "payment.finresolve.online"
    or shop["COMMERCE_STRIPE_CALLBACK_TRANSPORT"] != "SANDBOX_HTTPS"
    or not shop["COMMERCE_STRIPE_WEBHOOK_SECRET"].startswith("whsec_")
):
    sys.exit("Stripe HTTPS needs the selected payment host and destination-specific signing secret")
demo = shop["COMMERCE_PAYMENT_PRODUCT_DEMO_ENABLED"] == "true"
if demo and (
    len(shop["COMMERCE_PAYMENT_PRODUCT_DEMO_PASSWORD"]) < 32
    or shop["COMMERCE_PAYMENT_PRODUCT_DEMO_PASSWORD"] in required.values()
    or not shop["COMMERCE_DATABASE_URL"].endswith("/finshop_payment_demo")
    or shop["COMMERCE_SOURCE_MODE"] != "SANDBOX"
    or shop["COMMERCE_PRODUCT_PAYMENT_PROFILE"] != "true"
):
    sys.exit("Controlled demo requires its own password, clean synthetic DB and Sandbox Product profile")
if not demo and any(shop.get(k) != "false" for k in (
    "COMMERCE_ZALOPAY_CHECKOUT_ENABLED", "COMMERCE_ZALOPAY_QUERY_ENABLED"
)):
    sys.exit("ZaloPay can only be enabled for the controlled payment demo")
if shop["COMMERCE_ZALOPAY_CREDENTIAL_SCOPE"] == "SHARED_SANDBOX" and (
    not demo or shop["COMMERCE_ZALOPAY_APP_ID"] != "2554"
    or shop["COMMERCE_ZALOPAY_CALLBACK_ENABLED"] != "false"
    or shop["COMMERCE_ZALOPAY_CALLBACK_URL"]
):
    sys.exit("Shared ZaloPay uses App 2554 in the admitted Query-only demo")
if not shop["COMMERCE_TEST_MERCHANT_USERNAME"].strip() or shop["COMMERCE_TEST_MERCHANT_USERNAME"] == "merchant_owner":
    sys.exit("Set a non-default merchant login")
if api.get("MODEL_PROVIDER") and api.get("GEMINI_GATEWAY_ENABLED", "").lower() != "true":
    sys.exit("Enable the shared PostgreSQL Gemini Gateway before enabling models")
print("Compose, loopback bindings, image identifiers and required credentials validated")
'
df -h "$state_dir"/.. 2>/dev/null || df -h /
