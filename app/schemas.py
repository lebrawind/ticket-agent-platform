from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SubmitRequest(BaseModel):
    booking_id: str
    user_id: str
    request_type: str = "REFUND"
    reason: str = ""
    trace_id: str | None = None


class DecideRequest(BaseModel):
    action: Literal["APPROVE", "REJECT", "MODIFY"]
    decision: dict | None = None
    operator: str = "ADMIN"
    comment: str | None = None


class TaskOut(BaseModel):
    id: str
    booking_id: str
    user_id: str
    request_type: str
    reason: str
    status: str
    decision: dict | None = None
    risk_reason: str | None = None
    approval_id: str | None = None
    trace_id: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TaskListOut(BaseModel):
    items: list[TaskOut]
    total: int
    page: int
    page_size: int


class ApprovalOut(BaseModel):
    id: str
    task_id: str
    booking_id: str
    user_id: str
    request_type: str
    reason: str
    action: str
    status: str
    payload: dict | None = None
    override: dict | None = None
    decided_by: str | None = None
    created_at: datetime | None = None
    decided_at: datetime | None = None


class ApprovalListOut(BaseModel):
    items: list[ApprovalOut]
    total: int
    page: int
    page_size: int


class AuditOut(BaseModel):
    from_status: str | None = None
    to_status: str
    actor_type: str
    actor_id: str
    detail: str
    created_at: datetime | None = None
