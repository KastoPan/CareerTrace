from time import perf_counter

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.session import engine

router = APIRouter()


@router.get("/health")
def health_check() -> JSONResponse:
    """Report API, database, and pgvector readiness without exposing credentials."""
    started_at = perf_counter()

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            vector_enabled = connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
    except SQLAlchemyError:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "data": {
                    "status": "degraded",
                    "services": {"api": "ok", "database": "unavailable", "pgvector": "unknown"},
                },
                "meta": {"schema_version": "v1"},
                "warnings": ["数据库不可用，请检查 Docker Compose 与 CAREERTRACE_DATABASE_URL。"],
            },
        )

    service_status = "ok" if vector_enabled else "degraded"
    response_status = status.HTTP_200_OK if vector_enabled else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=response_status,
        content={
            "data": {
                "status": service_status,
                "services": {
                    "api": "ok",
                    "database": "ok",
                    "pgvector": "ok" if vector_enabled else "extension_not_enabled",
                },
                "database_latency_ms": round((perf_counter() - started_at) * 1000, 2),
            },
            "meta": {"schema_version": "v1", "environment": settings.environment},
            "warnings": [],
        },
    )
