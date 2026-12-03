"""The team template covers base, Product, and UOI Compose inputs."""

import re
from pathlib import Path

INFRA = Path(__file__).resolve().parents[2] / "infra"
FILES = (
    "docker-compose.yml",
    "docker-compose.dual-provider.yml",
    "docker-compose.product-payment.yml",
    "uoi01/docker-compose.yml",
)


def test_team_template_covers_compose_interpolation():
    definitions = re.findall(
        r"^([A-Z][A-Z_0-9]*)=(.*)$", (INFRA / ".env.example").read_text(), re.MULTILINE
    )
    values = dict(definitions)
    assert len(definitions) == len(values)
    required = {
        key
        for name in FILES
        for key in re.findall(r"(?<!\$)\$\{([A-Z][A-Z_0-9]*)", (INFRA / name).read_text())
    }
    assert required <= values.keys(), sorted(required - values.keys())
    for key in (
        "MODEL_API_KEY",
        "COMMERCE_STRIPE_SECRET_KEY",
        "COMMERCE_STRIPE_WEBHOOK_SECRET",
        "COMMERCE_ZALOPAY_KEY1",
        "COMMERCE_ZALOPAY_KEY2",
        "COMMERCE_VNPAY_HASH_SECRET",
        "UOI_DELEGATION_SECRET",
        "UOI_PLATFORM_PASSWORD",
    ):
        assert values[key] == ""
    for key in (
        "COMMERCE_VNPAY_ENABLED",
        "COMMERCE_VNPAY_REFUND_ENABLED",
        "COMMERCE_STRIPE_CHECKOUT_ENABLED",
        "COMMERCE_ZALOPAY_CHECKOUT_ENABLED",
        "UOI_CALLBACK_GATEWAY_ENABLED",
    ):
        assert values[key] == "false"
