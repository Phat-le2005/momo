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
    **{name: shop.get(name, "") for name in (
        "COMMERCE_AUTH_SECRET", "COMMERCE_SERVICE_API_KEY", "COMMERCE_SERVICE_WRITE_API_KEY",
        "COMMERCE_COMMAND_AUTH_SIGNING_SECRET", "COMMERCE_MOCK_PROVIDER_SECRET",
        "COMMERCE_TEST_MERCHANT_PASSWORD",
    )},
}
for name, value in required.items():
    if len(value) < 32 or re.search(r"change.me|default|example|local.only|placeholder", value, re.I):
        sys.exit(f"{name}: set a strong unique value")
if len(set(required.values())) != len(required):
    sys.exit("Use separate secrets for each purpose")
if not shop["COMMERCE_TEST_MERCHANT_USERNAME"].strip() or shop["COMMERCE_TEST_MERCHANT_USERNAME"] == "merchant_owner":
    sys.exit("Set a non-default merchant login")
if api.get("MODEL_PROVIDER") and api.get("GEMINI_GATEWAY_ENABLED", "").lower() != "true":
    sys.exit("Enable the shared PostgreSQL Gemini Gateway before enabling models")
print("Compose, loopback bindings, image identifiers and required credentials validated")
'
df -h "$state_dir"/.. 2>/dev/null || df -h /
