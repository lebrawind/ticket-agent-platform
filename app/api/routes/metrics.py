from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_current_user
from app.core.config import settings
from app.integrations.ticketing_client import HttpTicketingClient
from app.services.task_service import TaskService

router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


@router.get("/metrics/summary")
def metrics_summary(service: TaskService = Depends(get_task_service)) -> dict:
    """Task/approval funnel counters for the workbench dashboard."""
    return service.metrics_summary()


@router.get("/metrics/downstream")
def downstream_metrics() -> dict:
    """Proxy the ticketing service ops summary so the workbench shows one dashboard."""
    if not settings.ticketing_base_url:
        return {"available": False, "reason": "TICKETING_BASE_URL 未配置"}
    client = HttpTicketingClient(settings.ticketing_base_url, settings.ticketing_service_token)
    try:
        summary = client.get_admin_summary()
    except Exception as exc:
        return {"available": False, "reason": str(exc)}
    if not isinstance(summary, dict) or summary.get("error"):
        reason = summary.get("error") if isinstance(summary, dict) else "unknown"
        return {"available": False, "reason": reason}
    return {"available": True, "summary": summary}