from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.services.task_service import TaskService

router = APIRouter(prefix="/api/v1")


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


@router.get("/metrics/summary")
def metrics_summary(service: TaskService = Depends(get_task_service)) -> dict:
    """Task/approval funnel counters for the workbench dashboard."""
    return service.metrics_summary()