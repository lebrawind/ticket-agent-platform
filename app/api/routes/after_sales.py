from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.schemas import (
    ApprovalListOut,
    AuditOut,
    DecideRequest,
    SubmitRequest,
    TaskListOut,
    TaskOut,
)
from app.services.task_service import TaskService

router = APIRouter(prefix="/api/v1")


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


@router.post("/after-sales", response_model=TaskOut, status_code=201)
def submit(request: SubmitRequest, service: TaskService = Depends(get_task_service)) -> dict:
    return service.submit(
        booking_id=request.booking_id,
        user_id=request.user_id,
        request_type=request.request_type,
        reason=request.reason,
        trace_id=request.trace_id,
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
) -> dict:
    return service.decide(
        approval_id=approval_id,
        action=request.action,
        decision_override=request.decision,
        operator=request.operator,
        comment=request.comment,
    )
