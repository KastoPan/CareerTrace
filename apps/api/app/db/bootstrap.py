from sqlalchemy import text

from app.core.config import settings
from app.db.models import DEFAULT_PROFILE_ID
from app.db.session import engine


def ensure_default_profile() -> None:
    """Create the local single-tenant profile once, after migrations are applied."""
    statement = text(
        """
        INSERT INTO profiles (id, slug, display_name, corpus_revision, preference_revision)
        VALUES (:id, :slug, :display_name, 0, 0)
        ON CONFLICT (slug) DO NOTHING
        """
    )
    with engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": DEFAULT_PROFILE_ID,
                "slug": settings.default_profile_slug,
                "display_name": "默认职业档案",
            },
        )
