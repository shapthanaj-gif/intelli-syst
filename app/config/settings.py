import json
import os
from functools import lru_cache
from typing import List, Optional
from pydantic import BaseModel, Field


class RegionalAccessPolicy(BaseModel):
    enabled: bool = True
    allowed_countries: List[str] = Field(default_factory=lambda: ["AU"])
    developer_ip_allowlist: List[dict] = Field(default_factory=list)
    default_action: str = "deny"
    trusted_proxies: List[str] = Field(default_factory=lambda: ["127.0.0.1/32", "::1/128"])
    geolite2_db_path: Optional[str] = None
    allow_loopback_in_dev: bool = True


class RateLimitConfig(BaseModel):
    enabled: bool = True
    public_per_ip_per_minute: int = 60
    public_burst: int = 15
    global_per_minute: int = 5000
    auth_user_per_minute: int = 120
    tenant_daily_research_quota: int = 500
    max_concurrent_jobs_per_user: int = 5
    max_request_body_bytes: int = 1_048_576  # 1 MB
    fail_policy: str = "fail_closed"  # fail_closed | degraded_local


class ResearchBudgetConfig(BaseModel):
    max_verification_iterations: int = 4
    max_search_queries: int = 50
    max_follow_up_queries: int = 25
    max_sources: int = 100
    max_execution_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_MAX_EXECUTION_SECONDS", "3600")), ge=60)
    max_concurrent_searches: int = 5
    max_token_budget: int = Field(default_factory=lambda: int(os.getenv("AXIO_MAX_TOKEN_BUDGET", "60000")), ge=1000)
    report_token_fraction: float = Field(default_factory=lambda: float(os.getenv("AXIO_REPORT_TOKEN_FRACTION", "0.25")), ge=0.0, le=0.8)
    max_financial_budget: float = 0.0


class Settings(BaseModel):
    app_name: str = "Axio360 Universal Deep Research System"
    environment: str = Field(default_factory=lambda: os.getenv("AXIO_ENV", "development"))
    debug: bool = Field(default_factory=lambda: os.getenv("AXIO_DEBUG", "false").lower() == "true")

    # Database & Storage
    database_url: str = Field(
        default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./data/knowledge.db")
    )
    object_store_dir: str = Field(
        default_factory=lambda: os.getenv("OBJECT_STORE_DIR", "data/originals")
    )
    s3_endpoint_url: Optional[str] = Field(default_factory=lambda: os.getenv("S3_ENDPOINT_URL"))
    s3_bucket: Optional[str] = Field(default_factory=lambda: os.getenv("S3_BUCKET"))

    # Cache / Broker
    valkey_url: Optional[str] = Field(default_factory=lambda: os.getenv("VALKEY_URL"))
    celery_broker_url: Optional[str] = Field(default_factory=lambda: os.getenv("CELERY_BROKER_URL"))
    celery_result_backend: Optional[str] = Field(default_factory=lambda: os.getenv("CELERY_RESULT_BACKEND"))

    # LLM & Embeddings (Free/Local Ollama)
    ollama_base_url: str = Field(
        default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    )
    ollama_model: str = Field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen3:4b"))
    ollama_embed_model: str = Field(
        default_factory=lambda: os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    )
    llm_timeout_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_LLM_TIMEOUT_SECONDS", "180")), ge=1)
    llm_max_concurrency: int = 1
    verification_requirement_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_VERIFICATION_REQUIREMENT_SECONDS", "120")), ge=1)
    verification_candidates: int = Field(default_factory=lambda: int(os.getenv("AXIO_VERIFICATION_CANDIDATES", "4")), ge=2, le=5)
    verification_output_tokens: int = Field(default_factory=lambda: int(os.getenv("AXIO_VERIFICATION_OUTPUT_TOKENS", "512")), ge=256, le=768)
    report_model_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_REPORT_MODEL_SECONDS", "300")), ge=1)

    report_section_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_REPORT_SECTION_SECONDS", "300")), ge=1)
    report_audit_seconds: int = Field(default_factory=lambda: int(os.getenv("AXIO_REPORT_AUDIT_SECONDS", "180")), ge=1)

    # Search Providers
    searxng_url: Optional[str] = Field(default_factory=lambda: os.getenv("SEARXNG_URL"))
    search_concurrency: int = Field(default_factory=lambda: int(os.getenv("AXIO_SEARCH_CONCURRENCY", "3")), ge=1, le=5)

    # Security
    jwt_secret_key: str = Field(
        default_factory=lambda: os.getenv("JWT_SECRET_KEY", "dev-only-insecure-secret-change-in-prod")
    )
    jwt_algorithm: str = "HS256"
    require_auth: bool = Field(
        default_factory=lambda: os.getenv("AXIO_REQUIRE_AUTH", "false").lower() == "true"
    )
    allowed_cors_origins: List[str] = Field(
        default_factory=lambda: json.loads(os.getenv("ALLOWED_CORS_ORIGINS", '["http://localhost:3000"]'))
    )
    disable_docs_in_prod: bool = True

    regional_access: RegionalAccessPolicy = Field(default_factory=RegionalAccessPolicy)
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    budgets: ResearchBudgetConfig = Field(default_factory=ResearchBudgetConfig)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @classmethod
    def from_env(cls) -> "Settings":
        s = cls()
        reg_json = os.getenv("REGIONAL_ACCESS_POLICY")
        if reg_json:
            s.regional_access = RegionalAccessPolicy(**json.loads(reg_json))
        dev_ips = os.getenv("DEVELOPER_IP_ALLOWLIST")
        if dev_ips:
            parsed = json.loads(dev_ips)
            s.regional_access.developer_ip_allowlist = [
                {"cidr": item} if isinstance(item, str) else item for item in parsed
            ]
        return s


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
