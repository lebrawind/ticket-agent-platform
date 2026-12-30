from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SubmitRequest(BaseModel):
    booking_id: str = Field(min_length=1, max_length=64)
    user_id: str = Field(min_length=1, max_length=64)
    request_type: Literal["REFUND", "RESCHEDULE"] = "REFUND"
    reason: str = Field(default="", max_length=2000)
    target_session_id: str | None = Field(default=None, max_length=64)
    trace_id: str | None = None


class DecideRequest(BaseModel):
    action: Literal["APPROVE", "REJECT", "MODIFY"]
    decision: dict | None = None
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
    target_session_id: str | None = None
    quote: dict | None = None
    model_decision: dict | None = None
    flags: list[str] = Field(default_factory=list)
    usage: dict | None = None
    execution: dict | None = None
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
    risk_reason: str | None = None
    flags: list[str] = Field(default_factory=list)
    quote: dict | None = None
    expires_at: datetime | None = None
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
