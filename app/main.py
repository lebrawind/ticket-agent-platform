from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes.after_sales import router as after_sales_router
from app.core.config import settings
from app.services.errors import ConflictError, NotFoundError
from app.services.task_service import TaskService


def create_app(task_service: TaskService | None = None) -> FastAPI:
    service = task_service or TaskService(
        db_url=settings.database_url,
        checkpointer_path=settings.checkpointer_path,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            app.state.task_service.recover()
        except Exception:
            pass
        yield

    app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
    app.state.task_service = service
    app.include_router(after_sales_router)

    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError):
        return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": str(exc)}})

    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError):
        return JSONResponse(status_code=409, content={"error": {"code": "CONFLICT", "message": str(exc)}})

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"error": {"code": "BAD_REQUEST", "message": str(exc)}})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name, "version": settings.app_version}

    return app


app = create_app()
