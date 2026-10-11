from app.core.config import settings


def test_default_database_url_targets_local_compose_database() -> None:
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert "localhost:54329/careertrace" in settings.database_url
