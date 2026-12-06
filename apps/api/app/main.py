from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.services.analysis import recover_incomplete_tasks, schedule_analysis

settings = get_settings()
local_web_origins = {
    settings.web_origin,
    "http://127.0.0.1:5173",
    "http://localhost:5173",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        for task_id in recover_incomplete_tasks(settings):
            schedule_analysis(task_id, settings)
    except Exception:
        # Database may not be started yet; /health reports that state.
        pass
    yield


app = FastAPI(
    title="CareerTrace Multi-Agent API",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(local_web_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)


@app.get("/")
def root() -> dict:
    return {"name": "CareerTrace Multi-Agent API", "docs": "/docs"}
