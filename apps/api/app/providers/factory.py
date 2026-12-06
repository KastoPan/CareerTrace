from app.core.config import Settings
from app.providers.base import ModelProvider
from app.providers.openai_compatible import OpenAICompatibleProvider


def create_provider(settings: Settings) -> ModelProvider:
    if settings.llm_provider == "chatanywhere":
        return OpenAICompatibleProvider(settings)
    raise ValueError(f"Unsupported LLM provider: {settings.llm_provider}")
