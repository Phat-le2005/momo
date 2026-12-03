"""Independent runtime configuration for FinShop LIVE Commerce API."""

from __future__ import annotations

import re
from functools import lru_cache
from ipaddress import ip_address
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_ENVS: frozenset[str] = frozenset({"local", "test", "dev", "development"})
APPROVED_VNPAY_SANDBOX_HOSTS = frozenset({"sandbox.vnpayment.vn", "sandbox.vnpaytest.vn"})
TEST_ONLY_VNPAY_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "vnpay.test"})


class CommerceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COMMERCE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_env: str = "local"
    app_name: str = "finshop-commerce-api"
    database_url: str = "postgresql+psycopg://finshop:finshop@localhost:5434/finshop_commerce"
    db_connect_timeout_seconds: int = Field(default=3, ge=1, le=30)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)
    web_origin: str = "http://localhost:3100"
    source_mode: str = "MOCK"

    auth_secret: SecretStr = SecretStr("finshop-local-only-dev-hmac-secret-key-2026-change-me")
    service_api_key: SecretStr = SecretStr(
        "finshop-local-only-service-connector-key-2026-change-me"
    )
    recovery_write_enabled: bool = True
    service_write_api_key: SecretStr = SecretStr("")
    command_auth_signing_secret: SecretStr = SecretStr("")
    command_auth_key_id: str = "finresolve-policy-hmac-v1"
    chaos_enabled: bool = False
    chaos_admin_key: SecretStr = SecretStr("finshop-local-only-chaos-admin-key-2026-change-me")
    mock_provider_secret: SecretStr = SecretStr(
        "finshop-local-only-mock-provider-secret-2026-change-me"
    )
    enable_mock_payment_test_api: bool = True
    product_payment_profile: bool = False
    merchant_portal_origin: str = ""
    merchant_delegation_secret: SecretStr = SecretStr("")

    # Configurable initial test merchant account (hashed with scrypt in DB)
    test_merchant_username: str = "merchant_owner"
    test_merchant_password: SecretStr = SecretStr("FinShopLocal!2026")
    merchant_session_ttl_seconds: int = Field(default=28800, ge=60, le=604800)
    customer_session_ttl_seconds: int = Field(default=604800, ge=60, le=2592000)

    # VNPAY Sandbox config (disabled by default; missing creds never block MOCK startup)
    vnpay_enabled: bool = False
    vnpay_tmn_code: str = ""
    vnpay_hash_secret: SecretStr = SecretStr("")
    vnpay_version: str = "2.1.0"
    vnpay_payment_url: str = "https://sandbox.vnpayment.vn/paymentv2/vpcpay.html"
    vnpay_api_url: str = "https://sandbox.vnpayment.vn/merchant_webapi/api/transaction"
    vnpay_return_url: str = "http://localhost:3100/payment/vnpay/return"
    vnpay_ipn_public_url: str = ""
    vnpay_refund_enabled: bool = False
    vnpay_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    vnpay_payment_expiry_minutes: int = Field(default=15, ge=5, le=120)
    vnpay_querydr_enabled: bool = True
    vnpay_querydr_max_attempts: int = Field(default=5, ge=1, le=20)
    vnpay_querydr_min_age_seconds: int = Field(default=30, ge=0, le=3600)
    vnpay_querydr_server_ip: str = "127.0.0.1"

    hosted_sandbox_merchant_id: str = ""
    hosted_sandbox_return_origin: str = "http://127.0.0.1:3100"
    hosted_callback_gateway_enabled: bool = False
    hosted_callback_gateway_host: str = ""
    stripe_checkout_enabled: bool = False
    stripe_query_enabled: bool = False
    stripe_callback_enabled: bool = False
    stripe_account_id: str = ""
    stripe_secret_key: SecretStr = SecretStr("")
    stripe_webhook_secret: SecretStr = SecretStr("")
    stripe_callback_transport: str = "SANDBOX_HTTPS"
    zalopay_checkout_enabled: bool = False
    zalopay_query_enabled: bool = False
    zalopay_callback_enabled: bool = False
    zalopay_shared_demo_enabled: bool = False
    payment_product_demo_enabled: bool = False
    payment_product_demo_password: SecretStr = SecretStr("")
    payment_product_demo_epoch: int = Field(default=1, ge=1)
    zalopay_credential_scope: str = "NONE"
    zalopay_app_id: int = 0
    zalopay_key1: SecretStr = SecretStr("")
    zalopay_key2: SecretStr = SecretStr("")
    zalopay_callback_url: str = ""

    # Public HTTPS gateway configuration (explicitly disabled by default)
    public_gateway_enabled: bool = False
    public_base_url: str = ""
    public_ipn_host: str = ""
    vnpay_only_checkout: bool = False

    # Optional FinResolve integration (Commerce must work cleanly when empty/offline)
    finresolve_api_base_url: str = ""
    finresolve_session_token: SecretStr = SecretStr("")
    finresolve_service_token: SecretStr = SecretStr("")
    finresolve_target_world_epoch: int | None = None

    reservation_ttl_seconds: int = Field(default=900, ge=5, le=86400)
    worker_poll_seconds: float = Field(default=1.5, gt=0.1, le=60.0)
    outbox_poll_seconds: float = Field(default=2.0, gt=0.1, le=60.0)
    outbox_lease_seconds: int = Field(default=30, ge=5, le=300)
    outbox_max_attempts: int = Field(default=10, ge=1, le=50)
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    receipt_storage_dir: str = ""
    rate_limit_checkout_per_minute: int = Field(default=120, ge=1, le=10_000)
    rate_limit_auth_per_minute: int = Field(default=60, ge=1, le=10_000)
    rate_limit_payment_per_minute: int = Field(default=120, ge=1, le=10_000)

    @field_validator("web_origin")
    @classmethod
    def _no_wildcard_origin(cls, value: str) -> str:
        if "*" in value:
            raise ValueError("COMMERCE_WEB_ORIGIN must list explicit origins; wildcard not allowed")
        return value

    @field_validator("vnpay_querydr_server_ip")
    @classmethod
    def _validate_vnpay_querydr_server_ip(cls, value: str) -> str:
        if "%" in value:
            raise ValueError("QueryDR server IP must not include a zone identifier")
        return str(ip_address(value.strip()))

    @field_validator("source_mode")
    @classmethod
    def _only_mock_or_sandbox_supported(cls, value: str) -> str:
        norm = value.strip().upper()
        if norm not in {"MOCK", "SANDBOX"}:
            raise ValueError("Only COMMERCE_SOURCE_MODE=MOCK or SANDBOX is supported")
        return norm

    @model_validator(mode="after")
    def _validate_vnpay_sandbox_hosts(self) -> CommerceSettings:
        for label, raw_url, path in (
            ("COMMERCE_VNPAY_PAYMENT_URL", self.vnpay_payment_url, "/paymentv2/vpcpay.html"),
            ("COMMERCE_VNPAY_API_URL", self.vnpay_api_url, "/merchant_webapi/api/transaction"),
        ):
            parsed = urlparse(raw_url)
            test_endpoint = (
                self.app_env.strip().lower() == "test"
                and parsed.hostname in TEST_ONLY_VNPAY_HOSTS
                and parsed.scheme in {"http", "https"}
            )
            approved = raw_url in {f"https://{host}{path}" for host in APPROVED_VNPAY_SANDBOX_HOSTS}
            if not approved and not test_endpoint:
                raise ValueError(f"{label} must be an approved VNPAY Sandbox endpoint")
        if self.vnpay_enabled and self.vnpay_version != "2.1.0":
            raise ValueError("VNPAY Sandbox requires protocol version 2.1.0")
        if self.vnpay_only_checkout:
            shop = urlparse(self.vnpay_return_url)
            ipn = urlparse(self.vnpay_ipn_public_url)
            if (
                not shop.hostname
                or not ipn.hostname
                or shop.hostname == ipn.hostname
                or self.vnpay_return_url != f"https://{shop.hostname}/payment/vnpay/return"
                or self.vnpay_ipn_public_url != f"https://{ipn.hostname}/api/v1/payments/vnpay/ipn"
            ):
                raise ValueError("Sandbox checkout requires distinct HTTPS Return and IPN routes")
        return self

    @model_validator(mode="after")
    def _validate_secrets(self) -> CommerceSettings:
        forbidden_rotated = {
            "finresolve-local-only-command-auth-hmac-secret-2026-change-me",
            "finshop-local-only-service-write-key-2026-change-me",
        }
        sign_sec = self.command_auth_signing_secret.get_secret_value().strip()
        write_key = self.service_write_api_key.get_secret_value().strip()
        read_key = self.service_api_key.get_secret_value().strip()

        for name, val in (
            ("COMMERCE_COMMAND_AUTH_SIGNING_SECRET", sign_sec),
            ("COMMERCE_SERVICE_WRITE_API_KEY", write_key),
        ):
            if val and val.lower() in forbidden_rotated:
                raise ValueError(
                    f"{name} cannot use a rotated publicly known repository default secret"
                )
        if sign_sec and write_key and sign_sec == write_key:
            raise ValueError(
                "COMMERCE_COMMAND_AUTH_SIGNING_SECRET must be separate from "
                "COMMERCE_SERVICE_WRITE_API_KEY"
            )
        if sign_sec and read_key and sign_sec == read_key:
            raise ValueError(
                "COMMERCE_COMMAND_AUTH_SIGNING_SECRET must be separate from "
                "COMMERCE_SERVICE_API_KEY"
            )

        if self.app_env.strip().lower() not in LOCAL_ENVS:
            required_pairs = [
                ("COMMERCE_AUTH_SECRET", self.auth_secret.get_secret_value().strip()),
                ("COMMERCE_SERVICE_API_KEY", read_key),
                (
                    "COMMERCE_MOCK_PROVIDER_SECRET",
                    self.mock_provider_secret.get_secret_value().strip(),
                ),
            ]
            if self.recovery_write_enabled:
                required_pairs.extend(
                    [
                        ("COMMERCE_SERVICE_WRITE_API_KEY", write_key),
                        ("COMMERCE_COMMAND_AUTH_SIGNING_SECRET", sign_sec),
                    ]
                )
            for name, secret in required_pairs:
                if (
                    len(secret) < 32
                    or "local-only" in secret.lower()
                    or "change-me" in secret.lower()
                ):
                    raise ValueError(
                        f"{name} must be a strong >= 32-char secret in deployed environments"
                    )
            mpw = self.test_merchant_password.get_secret_value().strip()
            if len(mpw) < 12 or "finshoplocal" in mpw.lower():
                raise ValueError(
                    "COMMERCE_TEST_MERCHANT_PASSWORD must be overridden with a strong "
                    ">= 12-char password in deployed environments"
                )
        return self

    @model_validator(mode="after")
    def _validate_merchant_portal(self) -> CommerceSettings:
        if self.merchant_portal_origin:
            origin = urlparse(self.merchant_portal_origin)
            if (
                origin.scheme != "https"
                or not origin.hostname
                or origin.username is not None
                or origin.password is not None
                or origin.path
                or origin.query
                or origin.fragment
                or origin.netloc != origin.netloc.lower()
                or len(self.merchant_delegation_secret.get_secret_value()) < 32
                or self.recovery_write_enabled
                or self.chaos_enabled
                or self.enable_mock_payment_test_api
            ):
                raise ValueError(
                    "Merchant portal requires HTTPS, isolated delegation and no test writes"
                )
        return self

    @model_validator(mode="after")
    def _validate_product_payment_profile(self) -> CommerceSettings:
        if self.product_payment_profile and (
            self.source_mode != "SANDBOX"
            or self.enable_mock_payment_test_api
            or self.chaos_enabled
            or self.vnpay_only_checkout
            or self.vnpay_refund_enabled
        ):
            raise ValueError(
                "Product payments require Sandbox source mode without local test mutations"
            )
        return self

    @property
    def production_stripe_only(self) -> bool:
        return (
            self.browser_cookie_only
            and self.product_payment_profile
            and not self.payment_product_demo_enabled
        )

    @model_validator(mode="after")
    def _validate_production_stripe(self) -> CommerceSettings:
        if not self.production_stripe_only:
            return self
        if (
            self.vnpay_enabled
            or self.vnpay_querydr_enabled
            or self.zalopay_checkout_enabled
            or self.zalopay_query_enabled
            or self.zalopay_callback_enabled
            or self.zalopay_shared_demo_enabled
            or self.zalopay_credential_scope != "NONE"
        ):
            raise ValueError("The production payment profile supports Stripe Sandbox only")
        if (
            not self.stripe_checkout_enabled
            or not self.stripe_query_enabled
            or not re.fullmatch(r"acct_[A-Za-z0-9]{8,64}", self.stripe_account_id)
            or not re.fullmatch(
                r"(?:sk|rk|rkcs)_test_[A-Za-z0-9_]+", self.stripe_secret_key.get_secret_value()
            )
            or not self.hosted_sandbox_merchant_id
            or urlparse(self.hosted_sandbox_return_origin).scheme != "https"
        ):
            raise ValueError("Production Checkout and Query need a bound Stripe test account")
        if self.stripe_callback_enabled and (
            self.stripe_callback_transport != "SANDBOX_HTTPS"
            or not re.fullmatch(
                r"whsec_[A-Za-z0-9_]{20,}", self.stripe_webhook_secret.get_secret_value()
            )
        ):
            raise ValueError("Stripe HTTPS webhook requires its endpoint signing secret")
        return self

    @model_validator(mode="after")
    def _validate_product_demo(self) -> CommerceSettings:
        if not self.payment_product_demo_enabled:
            return self
        origin = urlparse(self.hosted_sandbox_return_origin)
        if (
            not self.product_payment_profile
            or urlparse(self.database_url).path
            != ("/finshop_commerce_test" if self.app_env == "test" else "/finshop_payment_demo")
            or origin.scheme != "https"
            or not origin.hostname
            or self.hosted_sandbox_return_origin != f"https://{origin.netloc}"
            or origin.username is not None
            or origin.password is not None
            or len(self.payment_product_demo_password.get_secret_value().strip()) < 32
            or self.hosted_sandbox_merchant_id != "MERCHANT_FINSHOP_01"
            or self.recovery_write_enabled
            or self.service_write_api_key.get_secret_value()
            or self.command_auth_signing_secret.get_secret_value()
            or self.finresolve_api_base_url
            or self.finresolve_service_token.get_secret_value()
            or self.finresolve_session_token.get_secret_value()
            or self.vnpay_enabled
            or self.zalopay_shared_demo_enabled
        ):
            raise ValueError("Payment demo requires HTTPS, admission and read-only integration")
        return self

    @model_validator(mode="after")
    def _validate_shared_deployment(self) -> CommerceSettings:
        if (
            not self.zalopay_shared_demo_enabled
            and self.zalopay_credential_scope != "SHARED_SANDBOX"
        ):
            return self
        if self.payment_product_demo_enabled:
            from app.payments.hosted_protocol import SHARED_APP_ID, shared_trial_keys_match

            if (
                self.zalopay_app_id != SHARED_APP_ID
                or not shared_trial_keys_match(self)
                or self.zalopay_callback_enabled
                or self.zalopay_callback_url
            ):
                raise ValueError(
                    "Shared trial app and keys must match the documented Query-only binding"
                )
            return self

        database = urlparse(self.database_url).path
        isolated_database = database == "/finshop_zalopay_shared" or (
            self.app_env == "test" and database == "/finshop_commerce_test"
        )
        if (
            not self.zalopay_shared_demo_enabled
            or self.zalopay_credential_scope != "SHARED_SANDBOX"
            or self.product_payment_profile
            or self.app_env not in {"local", "test"}
            or self.source_mode != "SANDBOX"
            or not isolated_database
            or self.hosted_sandbox_merchant_id != "MERCHANT_FINSHOP_01"
            or self.public_gateway_enabled
            or self.hosted_callback_gateway_enabled
            or self.zalopay_callback_enabled
            or self.zalopay_callback_url
            or self.zalopay_key2.get_secret_value()
            or self.stripe_checkout_enabled
            or self.stripe_query_enabled
            or self.stripe_callback_enabled
            or self.vnpay_enabled
            or self.vnpay_refund_enabled
            or self.vnpay_only_checkout
            or self.recovery_write_enabled
            or self.chaos_enabled
            or self.enable_mock_payment_test_api
            or self.service_write_api_key.get_secret_value()
            or self.command_auth_signing_secret.get_secret_value()
            or self.finresolve_api_base_url
            or self.finresolve_service_token.get_secret_value()
            or self.finresolve_session_token.get_secret_value()
        ):
            raise ValueError("Shared ZaloPay requires an isolated local demo deployment")
        for origin in [*self.cors_origins, self.hosted_sandbox_return_origin]:
            parsed = urlparse(origin)
            if (
                parsed.scheme != "http"
                or parsed.hostname not in {"localhost", "127.0.0.1"}
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Shared ZaloPay requires loopback origins")
        return self

    @property
    def is_local_env(self) -> bool:
        return self.app_env.strip().lower() in LOCAL_ENVS

    @property
    def browser_cookie_only(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def customer_mock_payment_available(self) -> bool:
        return (
            not self.product_payment_profile
            and not self.vnpay_only_checkout
            and not self.zalopay_shared_demo_enabled
            and self.source_mode == "MOCK"
            and self.enable_mock_payment_test_api
        )

    @property
    def is_vnpay_configured(self) -> bool:
        return bool(
            self.vnpay_enabled
            and self.vnpay_tmn_code.strip()
            and self.vnpay_hash_secret.get_secret_value().strip()
            and self.vnpay_return_url.strip()
        )

    @property
    def cors_origins(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.web_origin.split(",") if o.strip()]
        pub = self.public_base_url.strip().rstrip("/")
        if self.public_gateway_enabled and pub and pub not in origins:
            origins.append(pub)
        return origins


@lru_cache
def get_settings() -> CommerceSettings:
    return CommerceSettings()
