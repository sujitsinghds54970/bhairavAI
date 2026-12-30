import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_ROOT = Path(__file__).resolve().parents[2]
LOCAL_WEB_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3002",
    "http://127.0.0.1:3002",
)

class ModelPriority(BaseModel):
    provider: Literal["openai", "google", "deepseek", "groq", "openrouter"]
    model: str = Field(min_length=1)
    env_key: Literal[
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
    ]

    @model_validator(mode="after")
    def validate_provider_key(self) -> "ModelPriority":
        expected_keys = {
            "openai": "OPENAI_API_KEY",
            "google": "GEMINI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "groq": "GROQ_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
        }
        if self.env_key != expected_keys[self.provider]:
            raise ValueError(f"{self.provider} must use {expected_keys[self.provider]}")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=API_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_name: str = "Bhairav-AI API"
    environment: str = "development"
    log_level: str = "INFO"
    deployment_mode: Literal["personal", "saas"] = "personal"
    voice_model_warmup: bool = True
    saas_admin_emails: str = ""
    database_url: str = Field(
        default="postgresql+asyncpg://bhairav:bhairav@localhost:5432/bhairav",
        repr=False,
    )
    database_url_file: Path | None = Field(default=None, exclude=True, repr=False)
    redis_url: str = Field(default="redis://localhost:6379/0", repr=False)
    redis_url_file: Path | None = Field(default=None, exclude=True, repr=False)
    mock_mode: bool = True
    enable_pii_masking: bool = True
    llm_provider: Literal[
        "groq", "openai", "anthropic", "google", "deepseek", "openrouter"
    ] = "groq"
    groq_api_key: str = ""
    openai_api_key: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    gemini_api_key: str = ""
    deepseek_api_key: str = ""
    openrouter_api_key: str = ""
    model_priority_list: list[ModelPriority] = Field(
        default_factory=lambda: [
            ModelPriority(
                provider="openai", model="gpt-4o", env_key="OPENAI_API_KEY"
            ),
            ModelPriority(
                provider="google", model="gemini-2.5-flash", env_key="GEMINI_API_KEY"
            ),
            ModelPriority(
                provider="deepseek", model="deepseek-chat", env_key="DEEPSEEK_API_KEY"
            ),
            ModelPriority(
                provider="groq",
                model="openai/gpt-oss-120b",
                env_key="GROQ_API_KEY",
            ),
            ModelPriority(
                provider="openrouter",
                model="nvidia/nemotron-3.5-lightning:free",
                env_key="OPENROUTER_API_KEY",
            ),
        ]
    )
    openai_realtime_url: str = (
        "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1"
    )
    anthropic_api_key: str = ""
    e2b_api_key: str = ""
    e2b_template: str = "bhairav-content-pipeline"
    replicate_api_token: str = ""
    tavily_api_key: str = ""
    erp_api_base_url: str = "https://vaidyavihar.com"
    erp_patient_insights_path: str = "/api/v1/ai/patients"
    erp_patient_records_path: str = "/api/v1/ai/patients"
    erp_business_growth_path: str = "/api/ai/financials"
    erp_staff_attendance_path: str = "/api/ai-gateway/data/staff-attendance"
    erp_outlet_performance_path: str = "/api/ai/outlets"
    erp_inventory_supply_chain_path: str = "/api/ai/inventory-supply-chain"
    erp_compliance_legal_path: str = "/api/ai/compliance-legal"
    erp_create_branch_path: str = "/api/ai-gateway/branches"
    erp_add_staff_path: str = "/api/ai-gateway/staff"
    erp_remove_staff_path: str = "/api/ai-gateway/staff"
    erp_add_doctor_path: str = "/api/ai-gateway/doctors"
    erp_oauth_token_path: str = "/api/v1/oauth/token"
    erp_token_endpoint: str = "/api/v1/oauth/token"
    erp_oauth_refresh_path: str = "/api/v1/oauth/refresh"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_refresh_token: str = ""
    monitor_alert_email: str = ""
    whatsapp_mock_mode: bool = True
    meta_app_id: str = ""
    meta_verify_token: str = ""
    meta_app_secret: str = ""
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_tenant_id: str = ""
    whatsapp_user_id: str = ""
    linkedin_mcp_command: str = ""
    linkedin_mcp_args: str = "[]"
    linkedin_mcp_access_token: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    twilio_voice_url: str = ""
    twilio_webhook_url: str = ""
    twilio_tenant_id: str = ""
    twilio_user_id: str = ""
    plaid_client_id: str = ""
    plaid_secret: str = ""
    plaid_env: Literal["sandbox", "production"] = "sandbox"
    plaid_access_token: str = ""
    allow_live_finance: bool = False
    finance_tenant_id: str = ""
    finance_user_id: str = ""
    finance_alert_threshold_inr: float = Field(default=100_000, gt=0)
    supervisor_model: str = "gpt-4o-mini"
    assistant_model: str = "gpt-4o-mini"
    jwt_secret: str = Field(default="replace-with-a-long-random-secret", min_length=32)
    nextauth_secret: str = ""
    stripe_api_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_pro_price_id: str = ""
    public_web_url: str = "http://localhost:3000"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, gt=0)
    cors_origins: str = "http://localhost:3000"
    require_phone_otp: bool = False
    branding_asset_dir: str = str(API_ROOT / "data" / "branding")
    webauthn_rp_id: str = "localhost"
    webauthn_rp_name: str = "Bhairav"
    webauthn_origin: str = "http://localhost:3000"
    voice_similarity_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    voice_profile_encryption_key: str = ""
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "bhairav-api"

    @model_validator(mode="before")
    @classmethod
    def load_connection_url_files(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        for setting_name in ("database_url", "redis_url"):
            file_path = values.get(f"{setting_name}_file")
            if file_path is None:
                continue
            try:
                secret_value = Path(file_path).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ValueError(f"{setting_name.upper()}_FILE could not be read") from exc
            if not secret_value:
                raise ValueError(f"{setting_name.upper()}_FILE must not be empty")
            values[setting_name] = secret_value
        return values

    @field_validator("database_url", mode="before")
    @classmethod
    def use_async_postgres_driver(cls, value: str) -> str:
        if value.startswith("postgresql+psycopg://"):
            value = value.replace("postgresql+psycopg://", "postgresql+asyncpg://", 1)
        elif value.startswith("postgres://"):
            value = value.replace("postgres://", "postgresql+asyncpg://", 1)
        elif value.startswith("postgresql://"):
            value = value.replace("postgresql://", "postgresql+asyncpg://", 1)
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use PostgreSQL with the asyncpg driver.")
        return value

    @field_validator("redis_url", mode="before")
    @classmethod
    def validate_redis_url(cls, value: Any) -> str:
        normalized = str(value or "").strip()
        parsed = urlparse(normalized)
        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname or parsed.fragment:
            raise ValueError("REDIS_URL must use redis:// or rediss:// and include a hostname.")
        return normalized

    @field_validator("erp_api_base_url", mode="before")
    @classmethod
    def normalize_erp_api_base_url(cls, value: Any) -> str:
        normalized = str(value or "").strip().rstrip("/")
        if not normalized:
            return "https://vaidyavihar.com"
        parsed = urlparse(normalized)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("ERP_API_BASE_URL must use HTTPS and include a valid host.")
        return normalized

    @field_validator("openai_realtime_url", mode="before")
    @classmethod
    def validate_openai_realtime_url(cls, value: Any) -> str:
        normalized = str(value or "").strip()
        parsed = urlparse(normalized)
        if (
            parsed.scheme != "wss"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError(
                "OPENAI_REALTIME_URL must be a secure WebSocket URL with a hostname."
            )
        return normalized

    @field_validator(
        "erp_patient_insights_path",
        "erp_patient_records_path",
        "erp_business_growth_path",
        "erp_staff_attendance_path",
        "erp_outlet_performance_path",
        "erp_inventory_supply_chain_path",
        "erp_compliance_legal_path",
        "erp_create_branch_path",
        "erp_add_staff_path",
        "erp_remove_staff_path",
        "erp_add_doctor_path",
        "erp_oauth_token_path",
        "erp_oauth_refresh_path",
        mode="before",
    )
    @classmethod
    def validate_erp_endpoint_path(cls, value: Any) -> str:
        normalized = str(value or "").strip()
        parsed = urlparse(normalized)
        if not normalized.startswith("/") or parsed.scheme or parsed.netloc:
            raise ValueError("ERP endpoint paths must be absolute paths on the configured host.")
        return normalized

    @field_validator("jwt_secret")
    @classmethod
    def reject_default_secret_in_production(cls, value: str, info: Any) -> str:
        if (
            info.data.get("environment") == "production"
            and value == "replace-with-a-long-random-secret"
        ):
            raise ValueError("JWT_SECRET must be changed in production")
        return value

    @field_validator("voice_profile_encryption_key")
    @classmethod
    def require_voice_key_in_production(cls, value: str, info: Any) -> str:
        if info.data.get("environment") == "production" and len(value) < 32:
            raise ValueError(
                "VOICE_PROFILE_ENCRYPTION_KEY must be configured with at least 32 characters"
            )
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        raw_origins = self.cors_origins.strip()
        if raw_origins.startswith("["):
            parsed_origins = json.loads(raw_origins)
            if not isinstance(parsed_origins, list) or not all(
                isinstance(origin, str) for origin in parsed_origins
            ):
                raise ValueError("CORS_ORIGINS must be a list of origin strings.")
            origins = parsed_origins
        else:
            origins = raw_origins.split(",")
        configured_origins = [origin.strip() for origin in origins if origin.strip()]
        return list(dict.fromkeys([*configured_origins, *LOCAL_WEB_ORIGINS]))

    @property
    def saas_admin_email_list(self) -> set[str]:
        return {
            email.strip().casefold()
            for email in self.saas_admin_emails.split(",")
            if email.strip()
        }

    def is_saas_admin_email(self, email: str | None) -> bool:
        return (
            self.deployment_mode == "saas"
            and email is not None
            and email.casefold() in self.saas_admin_email_list
        )

    @property
    def webauthn_origin_candidates(self) -> list[str]:
        configured_origins = [
            origin.strip() for origin in self.webauthn_origin.split(",") if origin.strip()
        ]
        return list(dict.fromkeys([*configured_origins, *LOCAL_WEB_ORIGINS]))


@lru_cache
def get_settings() -> Settings:
    return Settings()
