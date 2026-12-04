"""Runtime configuration loaded from environment variables (never hard-code secrets)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.ai_core.gemini_types import PROJECT_ID_PATTERN, is_managed_project

INSECURE_DEFAULT_SECRETS: frozenset[str] = frozenset(
    {
        "",
        "finresolve-demo-manager-hmac-signing-key-local-only",
        "finresolve-dev-only-hmac-approval-secret-2026-change-me",
        "finresolve_docker_hmac_signing_key_v1_9f8e7d6c5b4a3f2e",
        "replace_with_strong_random_32_plus_char_hmac_secret_key",
        "replace-with-strong-random-32-plus-char-hmac-secret-key",
        "change-me",
        "change-me-local-only",
        "default",
        "secret",
        "password",
        "123456",
        "demo-secret",
    }
)
FORBIDDEN_REPO_EXAMPLE_SECRETS: frozenset[str] = frozenset(
    {
        "finresolve_docker_hmac_signing_key_v1_9f8e7d6c5b4a3f2e",
        "replace_with_strong_random_32_plus_char_hmac_secret_key",
        "replace-with-strong-random-32-plus-char-hmac-secret-key",
        "finresolve-dev-only-hmac-approval-secret-2026-change-me",
        "finresolve-local-only-command-auth-hmac-secret-2026-change-me",
        "finshop-local-only-service-write-key-2026-change-me",
    }
)
LOCAL_DEV_ENVIRONMENTS: frozenset[str] = frozenset({"local", "test", "dev", "development"})


class SourceMode(StrEnum):
    """Where business/payment data comes from. Only MOCK is implemented in the MVP."""

    MOCK = "MOCK"
    MOMO_SANDBOX = "MOMO_SANDBOX"


class ModelMode(StrEnum):
    """Effective reasoning mode reported to the UI.

    DEMO_RULES = deterministic fallback, must never be presented as generative AI.
    LLM_API = an external model provider is configured (adapter lands in Prompt 02).
    """

    DEMO_RULES = "DEMO_RULES"
    LLM_API = "LLM_API"


class GeminiProjectPolicy(BaseModel):
    """Operator-approved workload scope for an exact provider project and model set."""

    billing: Literal["FREE_ONLY", "PAID_APPROVED"]
    data_class: Literal["SYNTHETIC", "REDACTED_TEXT"] = "SYNTHETIC"
    models: frozenset[str]
    evidence_ref: str = Field(min_length=1, max_length=120)
    max_output_exposure_tokens: int | None = Field(default=None, gt=0, le=100_000)


class GeminiRoutingEvidence(BaseModel):
    """Versioned, externally scored model observations for an exact task and difficulty."""

    model: str = Field(pattern=r"^gemini-[a-z0-9][a-z0-9.-]{0,91}$")
    task: Literal["PLANNER", "CORRELATION", "ROLE_SELECTION", "ROLE_SYNTHESIS", "STRUCTURED"]
    difficulty: int = Field(ge=1, le=3)
    samples: int = Field(ge=1)
    correct: int = Field(ge=0)
    unsafe: int = Field(ge=0)
    median_latency_ms: int | None = Field(default=None, ge=0)
    median_output_tokens: int | None = Field(default=None, ge=0)
    median_thinking_tokens: int | None = Field(default=None, ge=0)
    evidence_ref: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_counts(self) -> GeminiRoutingEvidence:
        if self.correct > self.samples or self.unsafe > self.samples:
            raise ValueError("Outcome counts cannot exceed scored samples")
        return self


def _validate_project(value: str) -> str:
    if not is_managed_project(value):
        raise ValueError("Use a Google Project ID or Project Number")
    return value


GeminiProjectName = Annotated[
    str, StringConstraints(pattern=PROJECT_ID_PATTERN), AfterValidator(_validate_project)
]
GeminiProjectId = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$"),
    AfterValidator(_validate_project),
]
GeminiModelName = Annotated[str, StringConstraints(pattern=r"^gemini-[a-z0-9][a-z0-9.-]{0,91}$")]
GeminiSlot = Annotated[int, Field(ge=1, le=9999)]
GeminiQuotaReference = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._:/-]{1,120}$")]
GeminiRPM = Annotated[int, Field(gt=0, le=1_000_000)]
GeminiTPM = Annotated[int, Field(gt=0, le=10_000_000_000)]
GeminiRPD = Annotated[int, Field(gt=0, le=1_000_000_000)]
GeminiDifficulty = Annotated[int, Field(ge=1, le=3)]


class GeminiEnvQuota(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rpm: GeminiRPM
    tpm: GeminiTPM
    rpd: GeminiRPD
    max_difficulty: GeminiDifficulty = 1


class GeminiEnvQuotaOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rpm: GeminiRPM | None = None
    tpm: GeminiTPM | None = None
    rpd: GeminiRPD | None = None
    max_difficulty: GeminiDifficulty | None = None

    @model_validator(mode="after")
    def require_change(self) -> GeminiEnvQuotaOverride:
        if all(value is None for value in (self.rpm, self.tpm, self.rpd, self.max_difficulty)):
            raise ValueError("A quota override must specify a value")
        return self


class GeminiQuotaEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: AwareDatetime
    evidence_ref: GeminiQuotaReference


class GeminiFreeProfile(GeminiQuotaEvidence):
    projects: frozenset[GeminiProjectId] = Field(min_length=1)
    models: dict[GeminiModelName, GeminiEnvQuota] = Field(min_length=1, max_length=20)


class GeminiFreeOverride(GeminiQuotaEvidence):
    models: dict[GeminiModelName, GeminiEnvQuotaOverride | None] = Field(
        min_length=1, max_length=20
    )


class GeminiEnvProject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slots: tuple[GeminiSlot, ...] = Field(min_length=1)
    billing: Literal["FREE_ONLY", "PAID_APPROVED"]
    observed_at: AwareDatetime | None = None
    evidence_ref: GeminiQuotaReference | None = None
    models: dict[GeminiModelName, GeminiEnvQuota] = Field(default_factory=dict, max_length=20)
    max_output_exposure_tokens: int | None = Field(default=None, gt=0, le=100_000)
    _model_evidence: dict[str, GeminiQuotaEvidence] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def validate_exposure(self) -> GeminiEnvProject:
        if self.billing == "PAID_APPROVED" and self.max_output_exposure_tokens is None:
            raise ValueError("Paid projects require max_output_exposure_tokens")
        if self.models and (self.observed_at is None or self.evidence_ref is None):
            raise ValueError("Model quotas require observed_at and evidence_ref")
        return self

    def quota_evidence(self, model: str) -> tuple[datetime, str] | None:
        if model not in self.models:
            return None
        evidence = self._model_evidence.get(model)
        if evidence is not None:
            return evidence.observed_at, evidence.evidence_ref
        if self.observed_at is not None and self.evidence_ref is not None:
            return self.observed_at, self.evidence_ref
        return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_env: str = "local"
    app_name: str = "finresolve-api"

    database_url: str = (
        "postgresql+psycopg://finresolve:change-me-local-only@localhost:5432/finresolve"
    )
    db_connect_timeout_seconds: int = Field(default=3, ge=1, le=30)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)

    # Comma-separated list of allowed browser origins. Never "*".
    web_origin: str = "http://localhost:3000"

    source_mode: SourceMode = SourceMode.MOCK
    demo_approval_secret: SecretStr = SecretStr(
        "finresolve-demo-manager-hmac-signing-key-local-only"
    )

    model_provider: str = ""
    model_name: str = ""
    model_fallback_name: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    model_max_retries: int = Field(default=2, ge=0, le=5)
    model_budget_tokens: int = Field(default=20000, ge=0)
    gemini_gateway_research_enabled: bool = False
    gemini_gateway_enabled: bool = False
    gemini_dynamic_routing_enabled: bool = False
    gemini_routing_evidence: list[GeminiRoutingEvidence] = Field(
        default_factory=list, max_length=300
    )
    gemini_gateway_env_pool: bool = False
    gemini_gateway_key_only: bool = False
    gemini_gateway_discover_unmapped: bool = False
    gemini_gateway_env_rpm: int = Field(default=5, ge=1, le=100)
    gemini_gateway_env_tpm: int = Field(default=20000, ge=1, le=1_000_000)
    gemini_gateway_env_rpd: int = Field(default=30, ge=1, le=10_000)
    gemini_gateway_admin_token: SecretStr = SecretStr("")
    gemini_gateway_encryption_key: SecretStr = SecretStr("")
    gemini_gateway_queue_seconds: float = Field(default=4, gt=0, le=20)
    gemini_gateway_queue_size: int = Field(default=64, ge=1, le=1000)
    gemini_budget_global_generations: int = Field(default=1000, ge=0)
    gemini_budget_global_count_requests: int = Field(default=1000, ge=0)
    gemini_budget_global_catalog_requests: int = Field(default=120, ge=0)
    gemini_budget_subject_generations: int = Field(default=30, ge=0)
    gemini_budget_case_tokens: int = Field(default=24_000, ge=0)
    gemini_budget_case_usd: Decimal | None = Field(default=None, ge=0)
    gemini_budget_global_input_tokens: int = Field(default=1_000_000, ge=0)
    gemini_budget_global_output_tokens: int = Field(default=1_000_000, ge=0)
    gemini_budget_global_usd: Decimal = Field(default=Decimal("10"), ge=0)
    gemini_gateway_project_policies: dict[str, GeminiProjectPolicy] = Field(default_factory=dict)
    gemini_gateway_projects: dict[GeminiProjectName, GeminiEnvProject] = Field(default_factory=dict)
    gemini_gateway_project_ids: dict[GeminiSlot, GeminiProjectId] = Field(default_factory=dict)
    gemini_gateway_free_profile: GeminiFreeProfile | None = None
    gemini_gateway_free_overrides: dict[GeminiProjectId, GeminiFreeOverride] = Field(
        default_factory=dict
    )
    _env_gemini_projects: dict[str, GeminiEnvProject] = PrivateAttr(default_factory=dict)
    gemini_gateway_data_class: Literal["UNCLASSIFIED", "SYNTHETIC", "REDACTED_TEXT"] = (
        "UNCLASSIFIED"
    )
    gemini_gateway_count_strategy: Literal["PROVIDER_COUNT", "LOCAL_BOUND"] = "PROVIDER_COUNT"
    gemini_gateway_count_rpm: int = Field(default=60, ge=1, le=600)
    gemini_gateway_health_ttl_seconds: int = Field(default=86400, ge=60, le=604800)
    gemini_gateway_quota_ttl_seconds: int = Field(default=604800, ge=60, le=2592000)

    # Research B1 — Adaptive Parallel Read-Tool Calling (disabled by default to preserve B0)
    agent_parallel_tools_enabled: bool = False
    agent_specialist_b1_enabled: bool = False
    agent_shared_reads_enabled: bool = False
    adaptive_coordinator_enabled: bool = False
    agent_egcr_enabled: bool = False
    agent_commerce_adaptive_enabled: bool = False
    agent_reasoning_admission_enabled: bool = False
    agent_generalized_reasoning_enabled: bool = False
    agent_dynamic_replanning_enabled: bool = True
    agent_max_reasoning_rounds: int = Field(default=2, ge=1, le=4)
    adaptive_parallel_read_slots: int = Field(default=2, ge=1, le=4)

    agent_semantic_context_enabled: bool = False
    agent_max_parallel_reads: int = Field(default=3, ge=1, le=8)
    agent_max_batch_tasks: int = Field(default=6, ge=1, le=12)
    agent_max_graph_depth: int = Field(default=3, ge=1, le=6)
    agent_max_total_read_tools: int = Field(default=12, ge=1, le=50)
    # Process-local shared concurrency limits across concurrent investigations in this process
    agent_max_global_parallel_reads: int = Field(default=6, ge=1, le=32)
    agent_max_source_parallel_reads: int = Field(default=4, ge=1, le=16)
    agent_scheduler_mode: Literal["dependency_ready", "wave"] = "dependency_ready"

    demo_max_scenario_runs_per_session: int = Field(default=10, ge=1, le=200)
    demo_stale_run_timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    trust_proxy_headers: bool = False
    trusted_proxy_ips: str = ""
    rate_limit_sessions_per_minute: int = Field(default=60, ge=1, le=10_000)
    rate_limit_ai_calls_per_minute: int = Field(default=60, ge=1, le=10_000)
    max_concurrent_llm_calls: int = Field(default=4, ge=1, le=100)
    memory_shared_enabled: bool = False
    memory_persistent_enabled: bool = False
    memory_execution_mode: Literal["SEQUENTIAL", "PARALLEL"] = "SEQUENTIAL"
    enable_embedded_supervisor_worker: bool = False
    worker_heartbeat_ttl_seconds: int = Field(default=15, ge=3, le=300)
    supervisor_job_lease_seconds: int = Field(default=30, ge=3, le=600)
    supervisor_heartbeat_interval_seconds: float = Field(default=5.0, gt=0.1, le=120.0)

    # Prompt 12 — Autonomous Continuous Commerce Monitor
    continuous_monitor_enabled: bool = False
    commerce_service_base_url: str = ""
    commerce_service_key: SecretStr = SecretStr("")
    commerce_merchant_id: str = "MERCHANT_FINSHOP_01"
    commerce_session_id: str = "CSESS_FINSHOP_DEFAULT_01"
    commerce_world_epoch: int = Field(default=1, ge=1)
    monitor_poll_interval_seconds: float = Field(default=5.0, ge=0.5, le=300.0)
    monitor_reconcile_interval_seconds: float = Field(default=15.0, ge=1.0, le=600.0)
    monitor_batch_size: int = Field(default=50, ge=1, le=200)
    monitor_lease_seconds: int = Field(default=30, ge=5, le=300)
    monitor_payment_sync_grace_seconds: int = Field(default=30, ge=0, le=3600)
    monitor_order_stall_seconds: int = Field(default=1800, ge=5, le=86400 * 7)
    monitor_max_concurrent_investigations: int = Field(default=5, ge=1, le=50)
    monitor_outbox_lag_threshold: int = Field(default=10, ge=1, le=10000)
    monitor_unsynced_backlog_threshold: int = Field(default=5, ge=1, le=10000)
    commerce_connector_timeout_seconds: float = Field(default=5.0, gt=0.1, le=60.0)
    commerce_connector_id: str = "default_ministore"
    commerce_allowed_hosts: str = "localhost,127.0.0.1,commerce-api"
    commerce_public_storefront_url: str = "http://localhost:3100"
    experience_operator_token: SecretStr = SecretStr("")
    sandbox_dedicated_mode: bool = False
    enable_independent_agent_runtime: bool = False
    autonomous_recovery_enabled: bool = True
    merchant_operations_enabled: bool = False
    merchant_delegation_secret: SecretStr = SecretStr("")
    platform_admin_password: SecretStr = SecretStr("")
    portal_htpasswd_path: str = ""
    platform_metrics_path: str = ""
    commerce_write_key: SecretStr = SecretStr("")
    command_auth_signing_secret: SecretStr = SecretStr("")
    command_auth_key_id: str = "finresolve-policy-hmac-v1"
    command_auth_ttl_seconds: int = Field(default=120, ge=10, le=900)
    judge_admin_secret: SecretStr = SecretStr(
        "finresolve-judge-lab-local-only-secret-2026-change-me"
    )
    commerce_chaos_enabled: bool = False
    commerce_chaos_admin_key: SecretStr = SecretStr("")
    monitor_max_pages_per_tick: int = Field(default=10, ge=1, le=100)
    monitor_max_scan_seconds: float = Field(default=25.0, ge=1.0, le=300.0)

    @field_validator("gemini_budget_case_usd", mode="before")
    @classmethod
    def parse_case_cost_cap(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def merge_env_project_policies(self) -> Settings:
        grouped: dict[str, list[int]] = {}
        for slot, project_id in sorted(self.gemini_gateway_project_ids.items()):
            grouped.setdefault(project_id, []).append(slot)
        if self.gemini_gateway_free_overrides.keys() - grouped.keys():
            raise ValueError("Free quota overrides require a mapped Project ID")
        projects = dict(self.gemini_gateway_projects)
        for name, key_slots in grouped.items():
            if name in projects:
                raise ValueError("Declare a Gemini project only once")
            profile = self.gemini_gateway_free_profile
            if profile is not None and name not in profile.projects:
                profile = None
            override = self.gemini_gateway_free_overrides.get(name)
            models = dict(profile.models) if profile else {}
            evidence: dict[str, GeminiQuotaEvidence] = {
                model: profile for model in models if profile is not None
            }
            if override is not None:
                for model, quota in override.models.items():
                    if quota is None:
                        models.pop(model, None)
                        evidence.pop(model, None)
                    else:
                        inherited = models[model].model_dump() if model in models else {}
                        models[model] = GeminiEnvQuota.model_validate(
                            {**inherited, **quota.model_dump(exclude_none=True)}
                        )
                        evidence[model] = override
            source = override or profile
            resolved = GeminiEnvProject(
                slots=tuple(key_slots),
                billing="FREE_ONLY",
                observed_at=source.observed_at if source else None,
                evidence_ref=source.evidence_ref if source else None,
                models=models,
            )
            resolved._model_evidence = evidence
            projects[name] = resolved

        slots: set[int] = set()
        policies = dict(self.gemini_gateway_project_policies)
        for name, project in projects.items():
            for slot in project.slots:
                if slot in slots:
                    raise ValueError("A Gemini key slot can belong to only one project")
                slots.add(slot)
            policies[name] = GeminiProjectPolicy(
                billing=project.billing,
                models=frozenset(project.models),
                evidence_ref=project.evidence_ref or "catalog-only",
                max_output_exposure_tokens=project.max_output_exposure_tokens,
            )
        self._env_gemini_projects = projects
        self.gemini_gateway_project_policies = policies
        return self

    @property
    def env_gemini_projects(self) -> dict[str, GeminiEnvProject]:
        return self._env_gemini_projects

    @property
    def gemini_key_only_active(self) -> bool:
        return (
            self.gemini_gateway_enabled
            and self.gemini_gateway_key_only
            and self.gemini_gateway_data_class == "SYNTHETIC"
            and self.source_mode == SourceMode.MOCK
            and self.app_env in {"local", "docker", "test"}
        )

    @field_validator("web_origin")
    @classmethod
    def _no_wildcard_origin(cls, value: str) -> str:
        if "*" in value:
            raise ValueError("WEB_ORIGIN must list explicit origins; wildcard is not allowed")
        return value

    @field_validator("source_mode")
    @classmethod
    def _only_mock_supported(cls, value: SourceMode) -> SourceMode:
        # MOMO_SANDBOX requires authorized credentials and an adapter that does not exist yet.
        if value is not SourceMode.MOCK:
            raise ValueError("Only SOURCE_MODE=MOCK is supported in this build")
        return value

    @model_validator(mode="after")
    def _validate_demo_approval_secret(self) -> Settings:
        env_norm = self.app_env.strip().lower()
        secret_val = self.demo_approval_secret.get_secret_value().strip()
        secret_lower = secret_val.lower()

        # Always reject trivial weak placeholder values or known repository example/docker keys
        if (
            secret_lower in {"change-me", "default", "secret", "password", "123456", ""}
            or secret_val in FORBIDDEN_REPO_EXAMPLE_SECRETS
            or secret_lower in FORBIDDEN_REPO_EXAMPLE_SECRETS
            or "replace_with_" in secret_lower
            or "replace-with-" in secret_lower
        ):
            raise ValueError(
                "DEMO_APPROVAL_SECRET cannot be empty, a known repository example/default key, "
                "or an insecure placeholder value"
            )

        # In deployed environments (docker, production, staging, etc.), strictly require
        # an external strong random secret and reject all known defaults/examples.
        if env_norm not in LOCAL_DEV_ENVIRONMENTS:
            if (
                secret_val in INSECURE_DEFAULT_SECRETS
                or secret_lower in INSECURE_DEFAULT_SECRETS
                or "local-only" in secret_lower
                or "change-me" in secret_lower
                or "example" in secret_lower
                or "placeholder" in secret_lower
                or len(secret_val) < 32
            ):
                raise ValueError(
                    f"Deployed environment (APP_ENV='{self.app_env}') requires an explicit, "
                    "strong DEMO_APPROVAL_SECRET (>= 32 chars, not a repository example or default)"
                )
        return self

    @model_validator(mode="after")
    def _validate_recovery_and_signing_secrets(self) -> Settings:
        env_norm = self.app_env.strip().lower()
        sign_sec = self.command_auth_signing_secret.get_secret_value().strip()
        write_key = self.commerce_write_key.get_secret_value().strip()
        read_key = self.commerce_service_key.get_secret_value().strip()

        # Always reject known rotated/example signing or write secrets in EVERY environment
        for name, val in (
            ("COMMAND_AUTH_SIGNING_SECRET", sign_sec),
            ("COMMERCE_WRITE_KEY", write_key),
        ):
            if val and (
                val in FORBIDDEN_REPO_EXAMPLE_SECRETS
                or val.lower() in FORBIDDEN_REPO_EXAMPLE_SECRETS
                or "replace_with_" in val.lower()
                or "replace-with-" in val.lower()
            ):
                raise ValueError(
                    f"{name} cannot use a publicly known repository default or placeholder value"
                )

        if sign_sec and write_key and sign_sec == write_key:
            raise ValueError("COMMAND_AUTH_SIGNING_SECRET must be separate from COMMERCE_WRITE_KEY")
        if sign_sec and read_key and sign_sec == read_key:
            raise ValueError(
                "COMMAND_AUTH_SIGNING_SECRET must be separate from COMMERCE_SERVICE_KEY"
            )

        # In deployed environments, autonomous recovery strictly requires >= 256-bit (32+ char)
        # explicit signing secret and write key. If autonomous_recovery_enabled=False, read-only
        # operation continues safely without signing/write credentials.
        if self.autonomous_recovery_enabled and env_norm not in LOCAL_DEV_ENVIRONMENTS:
            for name, val in (
                ("COMMAND_AUTH_SIGNING_SECRET", sign_sec),
                ("COMMERCE_WRITE_KEY", write_key),
            ):
                if (
                    len(val) < 32
                    or "local-only" in val.lower()
                    or "change-me" in val.lower()
                    or val.lower() in INSECURE_DEFAULT_SECRETS
                ):
                    raise ValueError(
                        f"Deployed environment (APP_ENV='{self.app_env}') with autonomous recovery "
                        f"enabled requires an explicit strong {name} (>= 32 chars, >= 256-bit)"
                    )
        return self

    @model_validator(mode="after")
    def _validate_supervisor_heartbeat_timing(self) -> Settings:
        if self.supervisor_heartbeat_interval_seconds >= (self.supervisor_job_lease_seconds / 2.0):
            raise ValueError(
                "SUPERVISOR_HEARTBEAT_INTERVAL_SECONDS must be strictly less than half of "
                "SUPERVISOR_JOB_LEASE_SECONDS"
            )
        if self.supervisor_heartbeat_interval_seconds >= float(self.worker_heartbeat_ttl_seconds):
            raise ValueError(
                "SUPERVISOR_HEARTBEAT_INTERVAL_SECONDS must be strictly less than "
                "WORKER_HEARTBEAT_TTL_SECONDS"
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def merchant_operations_read_only(self) -> bool:
        return (
            self.merchant_operations_enabled
            and not self.autonomous_recovery_enabled
            and not self.commerce_write_key.get_secret_value()
        )

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.web_origin.split(",") if o.strip()]

    @property
    def trusted_proxy_ip_set(self) -> frozenset[str]:
        return frozenset(ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip())

    @property
    def model_mode(self) -> ModelMode:
        if self.gemini_gateway_enabled:
            return ModelMode.LLM_API
        has_key = bool(self.model_api_key.get_secret_value().strip())
        if self.model_provider.strip() and self.model_name.strip() and has_key:
            return ModelMode.LLM_API
        return ModelMode.DEMO_RULES


@lru_cache
def get_settings() -> Settings:
    return Settings()
