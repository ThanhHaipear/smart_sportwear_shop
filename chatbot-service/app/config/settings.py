from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Literal
from decimal import Decimal


class Settings(BaseSettings):
    CHATBOT_ENV: str = "development"
    CHATBOT_HOST: str = "0.0.0.0"
    CHATBOT_PORT: int = 8002
    CHATBOT_RELOAD: bool = False

    MODEL_PROVIDER: str = "openai"
    MODEL_NAME: str = "gpt-6-luna"
    # Server-owned egress policy. Credentials and fallback entries alone never
    # authorize another provider. Legacy adapters remain for historical tests.
    LLM_ALLOWED_PROVIDERS: list[Literal["openai", "anthropic", "gemini"]] = ["openai"]
    # Existing MODEL_* remain the default fast route; advanced/fallback are opt-in.
    LLM_EXTERNAL_ENABLED: bool = True
    LLM_FAST_PROVIDER: str = ""
    LLM_FAST_MODEL: str = ""
    LLM_ADVANCED_PROVIDER: str = ""
    LLM_ADVANCED_MODEL: str = ""
    LLM_APPROVED_FALLBACKS: list[str] = []  # JSON array of provider:model entries
    LLM_SENSITIVE_DATA_POLICY: Literal["block", "redact"] = "block"
    LLM_REQUEST_BUDGET_SECONDS: float = Field(default=12, gt=0, le=120)
    LLM_ATTEMPT_TIMEOUT_SECONDS: float = Field(default=5, gt=0, le=60)
    LLM_TTFT_TIMEOUT_SECONDS: float = Field(default=3, gt=0, le=30)
    LLM_STREAM_IDLE_TIMEOUT_SECONDS: float = Field(default=3, gt=0, le=30)
    LLM_MAX_ATTEMPTS: int = Field(default=3, ge=0, le=6)  # 0 disables only the attempt-count cap.
    LLM_RETRIES_PER_MODEL: int = Field(default=1, ge=0, le=2)
    LLM_RETRY_BACKOFF_SECONDS: float = Field(default=0.15, ge=0, le=2)
    LLM_MAX_OUTPUT_TOKENS: int = Field(default=600, ge=32, le=4096)
    LLM_PRICING: dict[str, dict[str, float]] = {}  # optional USD / million tokens
    # Offline-prepared protection. Production external inference requires this
    # switch AND a separately provisioned shared Redis policy/wallet.
    LLM_PROTECTION_ENABLED: bool = False
    LLM_PROTECTION_REDIS_URL: str = ""  # Empty reuses REDIS_URL, never its memory fallback.
    LLM_PROTECTION_NAMESPACE: str = "chatbot:{llm-cost}:production-v1"
    LLM_PROTECTION_EPOCH: str = "production-v1"
    LLM_PROTECTION_IDENTITY_SECRET: str = ""
    LLM_PROTECTION_DAILY_USD: Decimal = Field(default=Decimal('0'), ge=0, le=1000, decimal_places=9)
    LLM_PROTECTION_REQUEST_USD: Decimal = Field(default=Decimal('0'), ge=0, le=10, decimal_places=9)
    LLM_PROTECTION_MAX_INPUT_TOKENS: int = Field(default=2500, ge=256, le=32768)
    LLM_PROTECTION_USER_RPM: int = Field(default=10, ge=1, le=1000)
    LLM_PROTECTION_GUEST_RPM: int = Field(default=3, ge=1, le=1000)
    LLM_PROTECTION_ALL_GUESTS_RPM: int = Field(default=30, ge=1, le=10000)
    LLM_PROTECTION_IDEMPOTENCY_SECONDS: int = Field(default=86400, ge=60, le=604800)
    LLM_PROTECTION_ALERT_FRACTION: float = Field(default=.8, gt=0, le=1)
    OPENAI_API_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_REASONING_EFFORT: Literal["", "none", "low", "medium", "high", "xhigh", "max"] = "none"
    OPENAI_RESPONSE_SCHEMA: dict = {}  # Opt-in strict JSON schema; per evaluation stage.
    ANTHROPIC_API_BASE_URL: str = "https://api.anthropic.com/v1"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = ""
    GEMINI_API_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"
    GEMINI_JSON_OUTPUT: bool = True
    GEMINI_RESPONSE_SCHEMA: dict = {}
    GEMINI_THINKING_LEVEL: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    GEMINI_FREE_TIER_ONLY: bool = True
    OTEL_ENABLED: bool = False
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""

    # CHATBOT_DATABASE_URL is the only runtime database and must use chatbot_app.
    # DB_WRITE_URL remains a temporary compatibility alias during cut-over.
    CHATBOT_DATABASE_URL: str = ""
    DB_WRITE_URL: str = ""
    SEARCH_API_BASE_URL: str = "http://localhost:8090"
    SEARCH_SERVICE_TOKEN: str = ""
    SEARCH_API_TIMEOUT_SECONDS: float = 5.0
    CATALOG_API_BASE_URL: str = "http://localhost:8092"
    CATALOG_SERVICE_TOKEN: str = ""
    CATALOG_API_TIMEOUT_SECONDS: float = 5.0
    CATALOG_BATCH_INDEX_ENABLED: bool = True
    # Opt-in, evaluated in isolated/shadow runs before changing running services.
    RETRIEVAL_INTELLIGENCE_ENABLED: bool = False
    # Experimental synthesis after verified retrieval; opt-in evaluation only.
    LLM_SHOPPING_SYNTHESIS_ENABLED: bool = False
    LLM_SHOPPING_UNDERSTANDING_ENABLED: bool = True
    SHOPPING_CONTEXT_DICTIONARY_ENABLED: bool = True
    SHOPPING_CONTEXT_DICTIONARY_PATH: str = ""
    SHOPPING_CONTEXT_LEARNING_ENABLED: bool = True
    SHOPPING_CONTEXT_CANDIDATE_DIR: str = ".runtime/shopping-context-candidates"
    BACKEND_API_BASE_URL: str = "http://localhost:8085"
    # recommendation-service public API (layered hybrid); "related" mode falls back to Catalog if it fails.
    RECOMMENDATION_API_BASE_URL: str = "http://localhost:8091"
    RECOMMENDATION_API_TIMEOUT_SECONDS: float = 3.0
    JWT_ACCESS_SECRET: str = ""
    REDIS_URL: str = "redis://localhost:6379"
    SESSION_TTL_SECONDS: int = 3600          # Phase 9: Redis session TTL
    OBSERVABILITY_ENABLED: bool = True       # Phase 9: structured trace/tool logging
    EVALUATION_LOGGING_ENABLED: bool = True  # Phase 9: evaluation event logging
    CHATBOT_METRICS_ENABLED: bool = True

    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:3001"
    LOG_LEVEL: str = "INFO"
    ANTHROPIC_API_KEY: str = ""
    OPENAI_API_KEY: str = ""        # Used for LLM (when MODEL_PROVIDER=openai) AND embeddings

    # Vector search — OpenAI embeddings (independent of MODEL_PROVIDER)
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIMS: int = 1536
    PRODUCT_SEARCH_QUERY_CACHE_TTL_SECONDS: int = 604800

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
