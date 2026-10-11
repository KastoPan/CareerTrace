from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "CareerTrace API"
    api_prefix: str = "/api/v1"
    environment: str = "development"
    database_url: str = (
        "postgresql+psycopg://careertrace:careertrace_dev_only@localhost:54329/careertrace"
    )
    default_profile_slug: str = "default_profile"
    llm_provider: str = "moonshot"
    copilot_auto_execute_mock: bool = False
    moonshot_model: str = "kimi-k2.6"
    moonshot_timeout_seconds: float = 30.0
    moonshot_max_retries: int = 1
    moonshot_api_key: str | None = Field(default=None, validation_alias="MOONSHOT_API_KEY")
    material_upload_max_bytes: int = 10 * 1024 * 1024
    material_extracted_text_max_chars: int = 1_000_000
    material_pdf_max_pages: int = 50
    material_docx_max_entries: int = 2_000
    material_docx_max_uncompressed_bytes: int = 50 * 1024 * 1024

    model_config = SettingsConfigDict(
        env_prefix="CAREERTRACE_",
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
