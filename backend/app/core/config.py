from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-do-not-use-in-production-0123456789"
LOCAL_DATABASE_URL = "postgresql://corpora:corpora@localhost:5433/corpora"
LOCAL_COMPOSE_DATABASE_URL = "postgresql://corpora:corpora@db:5432/corpora"
SUPPORTED_ENVIRONMENTS = {"local", "production"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "CORPORA AI"
    environment: str = "local"
    database_url: str = LOCAL_DATABASE_URL
    jwt_secret: str = DEV_JWT_SECRET
    access_token_minutes: int = 60
    seed_password: str | None = None
    cors_origins: str = ""
    login_account_limit: int = 10
    login_ip_limit: int = 60
    login_window_seconds: int = 900
    ai_request_limit: int = 60
    ai_window_seconds: int = 60

    # Models and providers. Change these in .env to swap providers without touching code.
    chat_providers: str = "gemini,groq"  # tried in this order
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    groq_chat_model: str = "openai/gpt-oss-120b"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1536
    embedding_query_template: str = "task: search result | query: {text}"
    retrieval_limit: int = 5
    pending_action_minutes: int = 15
    # Similarity alone cannot tell answerable from unanswerable questions (see P2.4), so this
    # floor stays off by default and the model decides whether the sources contain the answer.
    min_retrieval_score: float = 0.0
    embedding_document_template: str = "title: none | text: {text}"

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, value: object) -> str:
        if not isinstance(value, str):
            raise TypeError("ENVIRONMENT must be local or production")
        normalized = value.strip().lower()
        if normalized not in SUPPORTED_ENVIRONMENTS:
            raise ValueError("ENVIRONMENT must be local or production")
        return normalized

    @field_validator("gemini_api_key", "groq_api_key", mode="before")
    @classmethod
    def normalize_provider_credentials(cls, value: object) -> object:
        # Provider keys are tokens; surrounding whitespace is never meaningful.
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        if value and not normalized:
            raise ValueError("Provider credentials must not contain only whitespace")
        return normalized

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def require_real_secret_in_production(self) -> "Settings":
        if self.environment == "production":
            if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be set to a random value of 32+ characters")
            try:
                database_url = urlsplit(self.database_url)
                database_is_production = (
                    database_url.scheme in {"postgresql", "postgresql+psycopg"}
                    and database_url.hostname not in {None, "localhost", "127.0.0.1", "::1"}
                    and bool(database_url.path.strip("/"))
                )
            except ValueError:
                database_is_production = False
            if (
                self.database_url in {LOCAL_DATABASE_URL, LOCAL_COMPOSE_DATABASE_URL}
                or not database_is_production
            ):
                raise ValueError("DATABASE_URL must point to a configured PostgreSQL database")
            providers = tuple(
                name.strip() for name in self.chat_providers.split(",") if name.strip()
            )
            if not providers or any(name not in {"gemini", "groq"} for name in providers):
                raise ValueError("CHAT_PROVIDERS must contain gemini and/or groq")
            if not self.gemini_api_key:
                raise ValueError("GEMINI_API_KEY is required for embeddings in production")
            if "groq" in providers and not self.groq_api_key:
                raise ValueError("GROQ_API_KEY is required by the configured chat providers")
        return self


settings = Settings()
