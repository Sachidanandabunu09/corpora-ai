import pytest
from pydantic import ValidationError

from app.core.config import (
    DEV_JWT_SECRET,
    LOCAL_COMPOSE_DATABASE_URL,
    LOCAL_DATABASE_URL,
    Settings,
)


def production_settings(**changes) -> Settings:
    values = {
        "environment": "production",
        "database_url": "postgresql://app:password@example.invalid/corpora",
        "jwt_secret": "a" * 48,
        "chat_providers": "gemini,groq",
        "gemini_api_key": "configured-gemini-key",
        "groq_api_key": "configured-groq-key",
    }
    return Settings(**(values | changes))


def test_production_configuration_requires_a_real_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        production_settings(jwt_secret=DEV_JWT_SECRET)


def test_environment_is_normalized_and_unsupported_values_are_rejected() -> None:
    assert production_settings(environment=" Production ").environment == "production"
    assert Settings(environment="LOCAL").environment == "local"
    with pytest.raises(ValidationError, match="ENVIRONMENT"):
        Settings(environment="prod")


def test_production_configuration_requires_a_non_local_postgres_url() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        production_settings(database_url=LOCAL_DATABASE_URL)
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        production_settings(database_url="postgresql://app:password@localhost/corpora")
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        production_settings(database_url=LOCAL_COMPOSE_DATABASE_URL)


def test_production_configuration_accepts_external_psycopg_urls() -> None:
    settings = production_settings(
        database_url="postgresql+psycopg://app:password@db.example.invalid/corpora?sslmode=require"
    )
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert production_settings(database_url="postgresql://app:password@db/corpora").environment == (
        "production"
    )


def test_production_configuration_requires_embedding_provider_credentials() -> None:
    with pytest.raises(ValidationError, match="GEMINI_API_KEY"):
        production_settings(gemini_api_key=None)


def test_production_configuration_requires_credentials_for_selected_chat_providers() -> None:
    with pytest.raises(ValidationError, match="GROQ_API_KEY"):
        production_settings(groq_api_key=None)
    with pytest.raises(ValidationError, match="gemini_api_key"):
        production_settings(gemini_api_key="   ")
    with pytest.raises(ValidationError, match="groq_api_key"):
        production_settings(groq_api_key="   ")


def test_whitespace_only_provider_credentials_are_rejected_in_local_configuration() -> None:
    with pytest.raises(ValidationError, match="gemini_api_key"):
        Settings(gemini_api_key="   ", _env_file=None)


def test_valid_production_configuration_is_accepted() -> None:
    assert production_settings().environment == "production"


def test_production_validation_errors_do_not_expose_credentials() -> None:
    credential = "never-log-this-test-credential"
    with pytest.raises(ValidationError) as error:
        production_settings(
            jwt_secret=credential,
            database_url=LOCAL_DATABASE_URL,
            gemini_api_key=credential,
            groq_api_key=credential,
        )
    assert credential not in str(error.value)
