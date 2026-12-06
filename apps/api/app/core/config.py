from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_prefix="CAREERTRACE_",
        extra="ignore",
    )

    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    web_origin: str = "http://127.0.0.1:5173"

    database_url: str = (
        "postgresql+psycopg://careertrace:careertrace_dev_only@localhost:54330/"
        "careertrace_multiagent"
    )

    llm_provider: str = "chatanywhere"
    llm_base_url: str = "https://api.chatanywhere.tech/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "gpt-6.1-terra"
    llm_api_style: str = "responses"
    llm_timeout_seconds: float = 90
    llm_max_retries: int = 2

    max_review_retries: int = 2
    task_stale_after_seconds: int = 900

    upload_storage_path: Path = PROJECT_ROOT / "data/uploads"
    upload_max_bytes: int = 10 * 1024 * 1024
    pdf_max_pages: int = 50
    extracted_text_max_chars: int = 1_000_000
    jd_max_chars: int = 100_000

    @field_validator("upload_storage_path", mode="after")
    @classmethod
    def resolve_storage_path(cls, value: Path) -> Path:
        return value if value.is_absolute() else PROJECT_ROOT / value

    @property
    def api_key_value(self) -> str:
        if self.llm_api_key is None or not self.llm_api_key.get_secret_value():
            raise RuntimeError("CAREERTRACE_LLM_API_KEY is not configured")
        return self.llm_api_key.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()
