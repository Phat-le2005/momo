"""Create LOCAL_MOCK records exclusively in a separately named B1 benchmark database."""

from __future__ import annotations

import secrets

from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.entities import Customer, Order, OrderItem, Payment
from app.services.seed import DEFAULT_MERCHANT_ID, DEFAULT_SESSION_ID, seed_commerce_data


def main() -> None:
    settings = get_settings()
    name = make_url(settings.database_url).database or ""
    if not name.endswith("_b11_bench") or settings.vnpay_enabled:
        raise SystemExit("Use an isolated *_b11_bench PostgreSQL database with VNPAY disabled")
    with get_sessionmaker()() as db:
        seed_commerce_data(db)
        if db.get(Order, "ORD-B11-BENCH"):
            print("B1 benchmark fixture already exists")
            return
        db.add(
            Customer(
                id="CUS-B11-BENCH",
                merchant_id=DEFAULT_MERCHANT_ID,
                commerce_session_id=DEFAULT_SESSION_ID,
                display_name="MOCK B1 benchmark",
                session_token=secrets.token_hex(32),
                phone="0900000000",
            )
        )
        db.flush()
        db.add(
            Order(
                id="ORD-B11-BENCH",
                order_code="B11-BENCH",
                merchant_id=DEFAULT_MERCHANT_ID,
                commerce_session_id=DEFAULT_SESSION_ID,
                customer_id="CUS-B11-BENCH",
                idempotency_key="b11-fixture",
                correlation_id="b11",
                subtotal_vnd=100000,
                total_vnd=100000,
                recipient_name="MOCK B1",
                recipient_phone="0900000000",
                shipping_address="Synthetic benchmark address",
            )
        )
        db.flush()
        db.add(
            OrderItem(
                id="ITEM-B11-BENCH",
                order_id="ORD-B11-BENCH",
                product_id="PROD-TECH-01",
                variant_id="VAR-TECH-01-WHT",
                sku_snapshot="B11-MOCK",
                product_title_snapshot="MOCK B1",
                variant_title_snapshot="MOCK",
                unit_price_vnd=100000,
                original_price_vnd=100000,
                quantity=1,
                line_total_vnd=100000,
            )
        )
        db.add(
            Payment(
                id="PAY-B11-BENCH",
                order_id="ORD-B11-BENCH",
                merchant_id=DEFAULT_MERCHANT_ID,
                commerce_session_id=DEFAULT_SESSION_ID,
                provider="LOCAL_MOCK",
                provider_environment="LOCAL_MOCK",
                provider_ref="TX-B11-BENCH",
                correlation_id="b11",
                amount_vnd=100000,
            )
        )
        db.commit()
    print("Created isolated LOCAL_MOCK B1 benchmark fixture; no provider calls")


if __name__ == "__main__":
    main()
