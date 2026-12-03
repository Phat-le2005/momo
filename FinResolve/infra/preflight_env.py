"""Validate a supported team profile and print only statuses and variable names."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

INFRA = Path(__file__).resolve().parent
BASE = "docker-compose.yml"
PRODUCT = (
    BASE,
    "docker-compose.dual-provider.yml",
    "docker-compose.product-payment.yml",
)
PROFILES = {"l": (BASE,), "p": PRODUCT, "uoi": (*PRODUCT, "uoi01/docker-compose.yml")}
HOSTED_PREFIXES = ("COMMERCE_HOSTED_", "COMMERCE_STRIPE_", "COMMERCE_ZALOPAY_")


def interpolation_keys(files: tuple[str, ...]) -> set[str]:
    return {
        key
        for name in files
        for key in re.findall(
            r"(?<!\$)\$\{([A-Z][A-Z_0-9]*)", (INFRA / name).read_text()
        )
    }


def enabled(env: dict[str, str], key: str) -> bool:
    return str(env.get(key, "")).lower() in {"true", "1", "yes", "on"}


def validate(profile: str, services: dict) -> list[str]:
    api = services["commerce-api"]["environment"]
    worker = services["commerce-worker"]["environment"]
    problems = []
    env_keys = (api.keys() | worker.keys()) if profile != "l" else ()
    if any(
        api.get(k) != worker.get(k) for k in env_keys if k.startswith(HOSTED_PREFIXES)
    ):
        problems.append("Commerce API/worker hosted configuration differs.")
    if profile == "l":
        if enabled(api, "COMMERCE_VNPAY_ENABLED"):
            problems.append("Profile L requires COMMERCE_VNPAY_ENABLED=false.")
        return problems

    merchant = services["api"]["environment"]["COMMERCE_MERCHANT_ID"]
    if api["COMMERCE_HOSTED_SANDBOX_MERCHANT_ID"] != merchant:
        problems.append("Hosted merchant must match COMMERCE_MERCHANT_ID.")
    scope = api["COMMERCE_ZALOPAY_CREDENTIAL_SCOPE"]
    demo = enabled(api, "COMMERCE_PAYMENT_PRODUCT_DEMO_ENABLED")
    if scope not in {"NONE", "OWNED_SANDBOX"} and not (
        profile == "uoi" and demo and scope == "SHARED_SANDBOX"
    ):
        problems.append(
            "Shared credentials require an authorized UOI demo or the dedicated Z profile."
        )
    if demo and (
        profile != "uoi"
        or len(api.get("COMMERCE_PAYMENT_PRODUCT_DEMO_PASSWORD", "")) < 32
        or any(
            api.get(k) != worker.get(k)
            for k in (
                "COMMERCE_PAYMENT_PRODUCT_DEMO_ENABLED",
                "COMMERCE_PAYMENT_PRODUCT_DEMO_PASSWORD",
                "COMMERCE_PAYMENT_PRODUCT_DEMO_EPOCH",
            )
        )
    ):
        problems.append(
            "The controlled demo requires matching private API/worker admission."
        )
    if scope == "SHARED_SANDBOX" and (
        api["COMMERCE_ZALOPAY_APP_ID"] != "2554"
        or enabled(api, "COMMERCE_ZALOPAY_CALLBACK_ENABLED")
        or api["COMMERCE_ZALOPAY_CALLBACK_URL"]
    ):
        problems.append("ZaloPay Shared requires App 2554 and Query-only operation.")
    if enabled(api, "COMMERCE_STRIPE_CALLBACK_ENABLED") and not api[
        "COMMERCE_STRIPE_WEBHOOK_SECRET"
    ].startswith("whsec_"):
        problems.append(
            "Stripe callback requires the correct COMMERCE_STRIPE_WEBHOOK_SECRET."
        )
    if profile == "p" and enabled(api, "COMMERCE_ZALOPAY_CALLBACK_ENABLED"):
        problems.append("The ZaloPay HTTPS callback requires the UOI profile.")

    if profile == "uoi":
        gateway = services["uoi-gateway"]["environment"]
        hosts = services["uoi-ingress"]["environment"]
        names = [
            hosts[f"UOI_{name}_HOST"]
            for name in ("SHOP", "MERCHANT", "ADMIN", "CALLBACK")
        ]
        dns_name = re.compile(
            r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+"
        )
        if len(set(names)) != len(names) or not all(
            dns_name.fullmatch(name) for name in names
        ):
            problems.append(
                "Set distinct lowercase UOI DNS hostnames without schemes or ports."
            )
        callback_flags = (
            "COMMERCE_HOSTED_CALLBACK_GATEWAY_ENABLED",
            "COMMERCE_STRIPE_CALLBACK_ENABLED",
            "COMMERCE_ZALOPAY_CALLBACK_ENABLED",
        )
        if any(api[key] != gateway[key] for key in callback_flags):
            problems.append("Provider and gateway callback flags differ.")
        if any(enabled(api, key) for key in callback_flags[1:]) and (
            not enabled(gateway, callback_flags[0])
            or names[-1] == "callback-disabled.invalid"
        ):
            problems.append("HTTPS callback requires its own enabled UOI host.")
        expected = f"https://{names[-1]}/api/v1/payments/zalopay/callback"
        if enabled(api, "COMMERCE_ZALOPAY_CALLBACK_ENABLED") and (
            api["COMMERCE_ZALOPAY_CALLBACK_URL"] != expected
        ):
            problems.append(
                "COMMERCE_ZALOPAY_CALLBACK_URL does not match the UOI callback route."
            )
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--env-file", type=Path, default=INFRA / ".env")
    args = parser.parse_args()
    files = PROFILES[args.profile]
    overrides = sorted(interpolation_keys(files) & os.environ.keys())
    if overrides:
        parser.exit(1, f"Unset Compose shell overrides first: {', '.join(overrides)}\n")
    if not args.env_file.is_file():
        parser.exit(
            1, "Private env file is missing. Copy and initialize the template first.\n"
        )
    command = ["docker", "compose", "--env-file", str(args.env_file.resolve())]
    for file in files:
        command.extend(("-f", str(INFRA / file)))
    try:
        result = subprocess.run(
            [*command, "config", "--format", "json"],
            cwd=INFRA,
            capture_output=True,
            check=True,
        )
        services = json.loads(result.stdout)["services"]
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError):
        parser.exit(
            1,
            "Compose config failed. Check plugin version and required template fields.\n",
        )
    if problems := validate(args.profile, services):
        parser.exit(1, "\n".join(problems) + "\n")
    print(
        f"ENV preflight {args.profile}: PASS ({len(services)} services, values redacted)"
    )


if __name__ == "__main__":
    main()
