from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-do-not-use-in-production-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "CORPORA AI"
    environment: str = "local"
    database_url: str = "postgresql://corpora:corpora@localhost:5433/corpora"
    jwt_secret: str = DEV_JWT_SECRET
    access_token_minutes: int = 60
    seed_password: str | None = None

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

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    @model_validator(mode="after")
    def require_real_secret_in_production(self) -> "Settings":
        if self.environment == "production" and (
            self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32
        ):
            raise ValueError("JWT_SECRET must be set to a random value of 32+ characters")
        return self


settings = Settings()
