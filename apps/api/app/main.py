import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.copilot.errors import CopilotError
from app.copilot.orchestrator.tasks import execute_c1_run, execute_mock_run
from app.copilot.services.recovery import find_recoverable_runs
from app.core.config import settings
from app.core.request_id import RequestIdMiddleware
from app.db.bootstrap import ensure_default_profile
from app.db.session import SessionLocal


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_default_profile()

    async def recovery_loop() -> None:
        executor = execute_mock_run if settings.copilot_auto_execute_mock else execute_c1_run
        while True:
            with SessionLocal() as session:
                recoverable_run_ids = [run.id for run in find_recoverable_runs(session)]
            if recoverable_run_ids:
                await asyncio.gather(
                    *(asyncio.to_thread(executor, run_id) for run_id in recoverable_run_ids),
                    return_exceptions=True,
                )
            await asyncio.sleep(30)

    recovery_task = asyncio.create_task(recovery_loop())
    try:
        yield
    finally:
        recovery_task.cancel()
        with suppress(asyncio.CancelledError):
            await recovery_task


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["ETag", "X-Request-ID"],
)
app.add_middleware(RequestIdMiddleware)
app.include_router(api_router, prefix=settings.api_prefix)


@app.exception_handler(CopilotError)
async def copilot_error_handler(request: Request, exc: CopilotError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "retryable": exc.retryable,
                "diagnostic_id": getattr(request.state, "request_id", None),
            }
        },
    )
