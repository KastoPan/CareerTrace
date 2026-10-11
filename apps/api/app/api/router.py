from fastapi import APIRouter

from app.api.routes.career_facts import router as career_facts_router
from app.api.routes.copilot import router as copilot_router
from app.api.routes.health import router as health_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.analyses import router as analyses_router
from app.api.routes.suggestions import router as suggestions_router
from app.api.routes.materials import router as materials_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(materials_router, tags=["materials"])
api_router.include_router(career_facts_router, tags=["career facts"])
api_router.include_router(jobs_router, tags=["job descriptions"])
api_router.include_router(analyses_router, tags=["analyses"])
api_router.include_router(suggestions_router, tags=["suggestions"])
api_router.include_router(copilot_router, tags=["career copilot"])
