"""Build the configured providers. The only place that knows which implementations exist."""

from app.adapters.embeddings.gemini import GeminiEmbedder
from app.adapters.llm.fallback import FallbackChat
from app.adapters.llm.gemini import GeminiChat
from app.adapters.llm.groq import GroqChat
from app.core.config import Settings
from app.core.config import settings as default_settings
from app.domain.ports import ChatModel, Embedder


class ConfigError(Exception):
    pass


def _require(value: str | None, name: str) -> str:
    if not value:
        raise ConfigError(f"{name} is not set in backend/.env")
    return value


def build_chat_model(settings: Settings = default_settings) -> ChatModel:
    models: list[ChatModel] = []
    for name in (n.strip() for n in settings.chat_providers.split(",") if n.strip()):
        if name == "gemini":
            key = _require(settings.gemini_api_key, "GEMINI_API_KEY")
            models.append(GeminiChat(key, settings.gemini_chat_model))
        elif name == "groq":
            key = _require(settings.groq_api_key, "GROQ_API_KEY")
            models.append(GroqChat(key, settings.groq_chat_model))
        else:
            raise ConfigError(f"Unknown chat provider '{name}' (use gemini or groq)")
    if not models:
        raise ConfigError("CHAT_PROVIDERS is empty")
    return models[0] if len(models) == 1 else FallbackChat(models)


def build_embedder(settings: Settings = default_settings) -> Embedder:
    return GeminiEmbedder(
        _require(settings.gemini_api_key, "GEMINI_API_KEY"),
        settings.embedding_model,
        settings.embedding_dimensions,
        query_template=settings.embedding_query_template,
        document_template=settings.embedding_document_template,
    )
