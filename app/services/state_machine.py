from __future__ import annotations

from enum import Enum

from app.services.errors import ConflictError


class TaskStatus(str, Enum):
    RECEIVED = "RECEIVED"
    COLLECTING = "COLLECTING"
    DECIDING = "DECIDING"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    EXECUTING = "EXECUTING"
    DONE = "DONE"
    REJECTED = "REJECTED"
    MANUAL = "MANUAL"


ALLOWED: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.RECEIVED: {TaskStatus.COLLECTING},
    TaskStatus.COLLECTING: {TaskStatus.DECIDING, TaskStatus.MANUAL},
    TaskStatus.DECIDING: {
        TaskStatus.PENDING_APPROVAL,
        TaskStatus.EXECUTING,
        TaskStatus.REJECTED,
        TaskStatus.MANUAL,
    },
    # REJECTED here = an approver confirmed the agent's proposal to refuse.
    TaskStatus.PENDING_APPROVAL: {TaskStatus.EXECUTING, TaskStatus.MANUAL, TaskStatus.REJECTED},
    TaskStatus.EXECUTING: {TaskStatus.DONE, TaskStatus.MANUAL},
    TaskStatus.DONE: set(),
    TaskStatus.REJECTED: set(),
    TaskStatus.MANUAL: set(),
}

TERMINAL = {TaskStatus.DONE, TaskStatus.REJECTED, TaskStatus.MANUAL}


def check_transition(from_status: str, to_status: str) -> None:
    try:
        source = TaskStatus(from_status)
        target = TaskStatus(to_status)
    except ValueError as exc:
        raise ConflictError(f"unknown status transition: {from_status} -> {to_status}") from exc
    if target not in ALLOWED[source]:
        raise ConflictError(f"illegal status transition: {source.value} -> {target.value}")
