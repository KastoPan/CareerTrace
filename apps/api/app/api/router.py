from fastapi import APIRouter

from app.api.routes import analyses, health, resumes

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(resumes.router)
api_router.include_router(analyses.router)
