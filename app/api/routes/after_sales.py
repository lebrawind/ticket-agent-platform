from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_user, require_roles
from app.schemas import (
    ApprovalListOut,
    AuditOut,
    DecideRequest,
    SubmitRequest,
    TaskListOut,
    TaskOut,
)
from app.services.rate_limit import RateLimiter
from app.services.task_service import TaskService

# Every route here needs a valid token; write operations additionally need a role.
router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


def get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


@router.post("/after-sales", response_model=TaskOut, status_code=201)
def submit(
    request: SubmitRequest,
    service: TaskService = Depends(get_task_service),
    limiter: RateLimiter = Depends(get_rate_limiter),
    user: dict = Depends(get_current_user),
) -> dict:
    require_roles(user, {"ADMIN", "OPERATOR"})
    if not limiter.allow(f"submit:{request.user_id}", limit=30, window_seconds=60):
        raise HTTPException(status_code=429, detail="提交过于频繁，请稍后再试")
    return service.submit(
        booking_id=request.booking_id,
        user_id=request.user_id,
        request_type=request.request_type,
        reason=request.reason,
        trace_id=request.trace_id,
        target_session_id=request.target_session_id,
        submitted_by=user.get("sub", "unknown"),
    )


@router.get("/after-sales/{task_id}", response_model=TaskOut)
def get_task(task_id: str, service: TaskService = Depends(get_task_service)) -> dict:
    return service.get_task(task_id)


@router.get("/tasks", response_model=TaskListOut)
def list_tasks(
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: TaskService = Depends(get_task_service),
) -> dict:
    return service.list_tasks(status=status, page=page, page_size=page_size)


@router.get("/after-sales/{task_id}/audit", response_model=list[AuditOut])
def audit(task_id: str, service: TaskService = Depends(get_task_service)) -> list[dict]:
    return service.audit(task_id)


@router.get("/after-sales/{task_id}/events")
async def task_events(
    task_id: str,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    follow: bool = Query(default=True),
    service: TaskService = Depends(get_task_service),
):
    await asyncio.to_thread(service.get_task, task_id)
    after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0

    async def gen():
        nonlocal after
        if not follow:
            rows = await asyncio.to_thread(service.events, task_id, after)
            for event in rows:
                yield f"id: {event['id']}\nevent: task_event\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            return

        last_heartbeat = time.monotonic()
        while True:
            rows = await asyncio.to_thread(service.events, task_id, after)
            for event in rows:
                after = event["id"]
                yield f"id: {event['id']}\nevent: task_event\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            if not rows and time.monotonic() - last_heartbeat >= 15:
                last_heartbeat = time.monotonic()
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/approvals", response_model=ApprovalListOut)
def list_approvals(
    status: str | None = Query(default="PENDING"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: TaskService = Depends(get_task_service),
) -> dict:
    return service.list_approvals(status=status, page=page, page_size=page_size)


@router.post("/approvals/{approval_id}/decide", response_model=TaskOut)
def decide(
    approval_id: str,
    request: DecideRequest,
    service: TaskService = Depends(get_task_service),
    limiter: RateLimiter = Depends(get_rate_limiter),
    user: dict = Depends(get_current_user),
) -> dict:
    require_roles(user, {"ADMIN", "OPERATOR"})
    if not limiter.allow(f"decide:{user.get('sub', 'anon')}", limit=60, window_seconds=60):
        raise HTTPException(status_code=429, detail="审批操作过于频繁，请稍后再试")
    return service.decide(
        approval_id=approval_id,
        action=request.action,
        decision_override=request.decision,
        operator=user.get("sub", "unknown"),  # from the token, never from the request body
        comment=request.comment,
    )
