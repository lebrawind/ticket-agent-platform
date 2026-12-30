from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.agent.runtime import (
    build_agent_deps,
    build_chat_model,
    build_rag_service,
    build_ticketing_client,
)
from app.api.routes.after_sales import router as after_sales_router
from app.api.routes.ask import router as ask_router
from app.api.routes.auth import router as auth_router
from app.api.routes.metrics import router as metrics_router
from app.core.config import settings
from app.services.auth_service import AuthService
from app.services.errors import (
    ConflictError,
    DownstreamError,
    ForbiddenError,
    NotFoundError,
)
from app.services.rate_limit import RateLimiter
from app.services.task_service import TaskService


def create_app(
    task_service: TaskService | None = None,
    rag_service=None,
    auth_service: AuthService | None = None,
) -> FastAPI:
    chat_model = build_chat_model(settings) if settings.agent_mode.lower() == "live" else None
    rag = rag_service or build_rag_service(settings, chat_model=chat_model)
    if task_service is None:
        ticketing = build_ticketing_client(settings)
        task_service = TaskService(
            db_url=settings.database_url,
            checkpointer_path=settings.checkpointer_path,
            deps=build_agent_deps(settings, rag, ticketing),
            # In fake mode the graph never touches a booking, so there is nothing to verify against.
            ticketing=ticketing if settings.agent_mode.lower() == "live" else None,
            approval_ttl_hours=settings.approval_ttl_hours,
        )
    service = task_service
    auth = auth_service or AuthService(db_url=settings.database_url)
    limiter = RateLimiter(redis_url=settings.redis_url if settings.redis_url.startswith("redis") else None)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            summary = app.state.task_service.recover()
            logging.getLogger(__name__).info("[recovery] %s", summary)
        except Exception:
            logging.getLogger(__name__).exception("[recovery] startup recovery failed")
        yield

    app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
    app.state.task_service = service
    app.state.rag_service = rag
    app.state.auth_service = auth
    app.state.rate_limiter = limiter
    app.include_router(after_sales_router)
    app.include_router(auth_router)
    app.include_router(ask_router)
    app.include_router(metrics_router)

    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError):
        return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": str(exc)}})

    @app.exception_handler(ForbiddenError)
    async def forbidden_handler(request: Request, exc: ForbiddenError):
        return JSONResponse(status_code=403, content={"error": {"code": "FORBIDDEN", "message": str(exc)}})

    @app.exception_handler(DownstreamError)
    async def downstream_handler(request: Request, exc: DownstreamError):
        return JSONResponse(status_code=502, content={"error": {"code": "DOWNSTREAM", "message": str(exc)}})

    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError):
        return JSONResponse(status_code=409, content={"error": {"code": "CONFLICT", "message": str(exc)}})

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"error": {"code": "BAD_REQUEST", "message": str(exc)}})

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        """Prometheus scrape endpoint (counters only, no task data). Keep it off the public ingress."""
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name, "version": settings.app_version}

    return app


app = create_app()
