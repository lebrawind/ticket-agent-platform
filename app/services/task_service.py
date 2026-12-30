from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from langgraph.types import Command
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker

from app.agent import policy
from app.agent.graph import build_graph, sqlite_saver, thread_config
from app.agent.nodes import AgentDeps
from app.integrations.ticketing_client import TicketingClient
from app.persistence.models import Approval, AuditLog, Task, TaskEvent, ensure_schema
from app.services.errors import (
    ConflictError,
    DownstreamError,
    ForbiddenError,
    NotFoundError,
)
from app.services.state_machine import TERMINAL, TaskStatus, check_transition

logger = logging.getLogger(__name__)


class TaskService:
    def __init__(
        self,
        db_url: str = "sqlite:///./data/agent.db",
        checkpointer_path: str = "./data/checkpoints.sqlite",
        deps: AgentDeps | None = None,
        ticketing: TicketingClient | None = None,
        approval_ttl_hours: int = 24,
    ):
        """`ticketing`, when given, is used to verify that a booking exists and belongs
        to the claimed user before any task is created."""
        self.ticketing = ticketing
        self.approval_ttl = timedelta(hours=approval_ttl_hours)
        self.db_url = db_url
        if db_url.startswith("sqlite:///") and ":memory:" not in db_url:
            path = Path(db_url.removeprefix("sqlite:///"))
            path.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
        self.engine = create_engine(db_url, connect_args=connect_args)
        ensure_schema(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.graph = build_graph(sqlite_saver(checkpointer_path), deps)

    # ---------- submit / graph ----------

    def _verify_ownership(self, booking_id: str, user_id: str) -> None:
        if self.ticketing is None:
            return
        booking = self.ticketing.get_booking(booking_id)
        if booking.get("error"):
            if booking.get("status_code") == 404:
                raise NotFoundError(f"订单不存在：{booking_id}")
            raise DownstreamError(str(booking["error"]))
        if str(booking.get("user_id")) != str(user_id):
            logger.warning("[authz] booking %s does not belong to user %s; submit refused", booking_id, user_id)
            raise ForbiddenError("订单不属于该用户")

    def submit(
        self,
        booking_id: str,
        user_id: str,
        request_type: str,
        reason: str = "",
        trace_id: str | None = None,
        target_session_id: str | None = None,
        submitted_by: str = "system",
    ) -> dict:
        self._verify_ownership(booking_id, user_id)

        task_id = str(uuid.uuid4())
        trace_id = trace_id or uuid.uuid4().hex[:8]
        now = datetime.utcnow()
        with self.Session() as session:
            task = Task(
                id=task_id,
                booking_id=booking_id,
                user_id=user_id,
                request_type=request_type,
                reason=reason,
                status=TaskStatus.RECEIVED.value,
                trace_id=trace_id,
                target_session_id=target_session_id,
                version=0,
                created_at=now,
                updated_at=now,
            )
            session.add(task)
            self._audit(session, task, None, TaskStatus.RECEIVED.value, "OPERATOR", "task created", submitted_by)
            self._transition(session, task, TaskStatus.COLLECTING, "SYSTEM", "开始收集信息")
            session.commit()

        initial = {
            "task_id": task_id,
            "booking_id": booking_id,
            "user_id": user_id,
            "request_type": request_type,
            "reason": reason,
            "target_session_id": target_session_id,
            "trace_id": trace_id,
        }
        config = thread_config(task_id)
        try:
            result = self.graph.invoke(initial, config)
        except Exception as exc:  # graph failure must not leave the task stuck in COLLECTING
            with self.Session() as session:
                task = session.get(Task, task_id)
                if task is not None and task.status not in {s.value for s in TERMINAL}:
                    self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", f"图执行失败: {exc}"[:250])
                    session.commit()
            raise

        snapshot = self.graph.get_state(config)
        values = {**snapshot.values, **(result or {})}
        interrupted = bool(values.get("__interrupt__")) or "human_approval" in snapshot.next
        decision = values.get("decision")
        risk_reason = values.get("risk_reason")

        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            self._store_run(session, task, values)
            task.risk_reason = (risk_reason or "")[:255] or None
            task.updated_at = datetime.utcnow()
            if interrupted:
                self._advance_to_pending(session, task, decision, risk_reason)
            else:
                self._apply_final_status(session, task, values.get("final_status", "MANUAL"))
            session.commit()
            return self._task_dict(task)

    def _store_run(self, session, task: Task, values: dict) -> None:
        """Persist what this run saw and proposed, so every decision can be explained later."""
        decision = values.get("decision")
        if decision is not None:
            task.context_json = json.dumps(decision, ensure_ascii=False)
        meta = _loads(task.meta_json) or {}
        for key in ("quote", "model_decision", "flags", "tool_stats", "llm_usage", "execution_result"):
            if values.get(key) is not None:
                meta[key] = values[key]
        task.meta_json = json.dumps(meta, ensure_ascii=False, default=str)
        if not meta.get("_run_logged"):
            session.add(TaskEvent(
                task_id=task.id,
                event_type="agent:run",
                payload_json=json.dumps({
                    "flags": meta.get("flags") or [],
                    "tool_stats": meta.get("tool_stats") or {},
                    "llm_usage": meta.get("llm_usage") or {},
                }, ensure_ascii=False),
            ))
            meta["_run_logged"] = True
            task.meta_json = json.dumps(meta, ensure_ascii=False, default=str)

    def _advance_to_pending(self, session, task: Task, decision: dict | None, risk_reason: str | None) -> Approval:
        if task.status == TaskStatus.COLLECTING.value:
            self._transition(session, task, TaskStatus.DECIDING, "AGENT", "裁决完成")
        if task.status == TaskStatus.DECIDING.value:
            self._transition(session, task, TaskStatus.PENDING_APPROVAL, "SYSTEM", f"挂起待审批: {risk_reason or '需要人工'}")

        if task.approval_id:
            existing = session.get(Approval, task.approval_id)
            if existing is not None and existing.status == "PENDING":
                return existing

        approval = Approval(
            id=str(uuid.uuid4()),
            task_id=task.id,
            action=(decision or {}).get("action", "REJECT"),
            payload_json=json.dumps(decision or {}, ensure_ascii=False),
            status="PENDING",
            expires_at=datetime.utcnow() + self.approval_ttl,
            version=0,
            created_at=datetime.utcnow(),
        )
        session.add(approval)
        task.approval_id = approval.id
        return approval

    def _apply_final_status(self, session, task: Task, final_status: str, decision: dict | None = None) -> None:
        if task.status == TaskStatus.COLLECTING.value:
            self._transition(session, task, TaskStatus.DECIDING, "AGENT", "裁决完成")
        if final_status == TaskStatus.DONE.value:
            if task.status == TaskStatus.DECIDING.value:
                self._transition(session, task, TaskStatus.EXECUTING, "SYSTEM", "自动执行")
            if task.status == TaskStatus.EXECUTING.value:
                self._transition(session, task, TaskStatus.DONE, "SYSTEM", "执行完成")
        elif final_status == TaskStatus.REJECTED.value:
            if task.status == TaskStatus.DECIDING.value:
                self._transition(session, task, TaskStatus.REJECTED, "SYSTEM", "拒绝售后")
        else:
            if task.status in {TaskStatus.COLLECTING.value, TaskStatus.DECIDING.value, TaskStatus.EXECUTING.value}:
                self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", "转人工处理")
        if decision is not None:
            task.context_json = json.dumps(decision, ensure_ascii=False)

    # ---------- approval ----------

    def decide(
        self,
        approval_id: str,
        action: str,
        decision_override: dict | None = None,
        operator: str = "ADMIN",
        comment: str | None = None,
    ) -> dict:
        action = action.upper()
        if action not in {"APPROVE", "REJECT", "MODIFY"}:
            raise ValueError(f"invalid action: {action}")
        if action == "MODIFY" and decision_override is None:
            raise ValueError("decision is required when action=MODIFY")

        now = datetime.utcnow()
        with self.Session() as session:
            approval = session.get(Approval, approval_id)
            if approval is None:
                raise NotFoundError(f"approval not found: {approval_id}")
            task_id = approval.task_id
            expired = (
                approval.status == "PENDING"
                and approval.expires_at is not None
                and approval.expires_at < now
            )
        if expired:
            self._expire(approval_id, task_id)
            raise ConflictError("approval expired, task moved to MANUAL")

        if action == "MODIFY":
            # Reject an out-of-policy override before it consumes the approval.
            values = self.graph.get_state(thread_config(task_id)).values
            decision_override = policy.validate_override(
                decision_override or {},
                values.get("request_type", ""),
                values.get("quote"),
                values.get("target_session_id"),
            ).to_dict()

        override_json = json.dumps(decision_override, ensure_ascii=False) if action == "MODIFY" else None
        new_approval_status = "REJECTED" if action == "REJECT" else "APPROVED"
        with self.Session() as session:
            # Compare-and-set on status: of two concurrent approvers exactly one wins.
            result = session.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.status == "PENDING")
                .values(
                    status=new_approval_status,
                    override_json=override_json,
                    decided_by=operator,
                    decided_at=now,
                    version=Approval.version + 1,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 0:
                approval = session.get(Approval, approval_id)
                raise ConflictError(f"approval already decided: {approval.status}")
            session.commit()

        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found for approval: {approval_id}")
            detail = f"：{comment}" if comment else ""
            effective = decision_override if action == "MODIFY" else _loads(task.context_json)
            if task.status != TaskStatus.PENDING_APPROVAL.value:
                pass
            elif action == "REJECT":
                self._transition(session, task, TaskStatus.MANUAL, "OPERATOR", f"审批驳回{detail}", operator)
            elif (effective or {}).get("action") == "REJECT":
                # Approving a proposal to refuse closes the task as REJECTED; nothing to execute.
                self._transition(session, task, TaskStatus.REJECTED, "OPERATOR", f"审批确认拒绝{detail}", operator)
            else:
                label = "修改后通过" if action == "MODIFY" else "审批通过"
                self._transition(session, task, TaskStatus.EXECUTING, "OPERATOR", f"{label}{detail}", operator)
            session.commit()

        resume_payload = {"action": action, "approval_id": approval_id}
        if action == "MODIFY":
            resume_payload["decision"] = decision_override
        return self._resume(task_id, resume_payload)

    def _resume(self, task_id: str, resume_payload: dict) -> dict:
        """Resume the interrupted graph and bring the task row in line with the outcome.
        Safe to repeat: the downstream call is idempotent on task_id."""
        result = self.graph.invoke(Command(resume=resume_payload), thread_config(task_id))
        action = resume_payload.get("action")
        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            final_status = result.get("final_status", "MANUAL")
            self._store_run(session, task, result)
            effective_decision = result.get("approval_override") or result.get("decision")
            if effective_decision is not None:
                task.context_json = json.dumps(effective_decision, ensure_ascii=False)
            if action in {"APPROVE", "MODIFY"} and task.status == TaskStatus.EXECUTING.value:
                if final_status == "DONE":
                    self._transition(session, task, TaskStatus.DONE, "SYSTEM", "执行完成")
                else:
                    message = (result.get("execution_result") or {}).get("message") or "执行未完成"
                    self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", f"{message}，转人工"[:250])
            task.updated_at = datetime.utcnow()
            session.commit()
            return self._task_dict(task)

    def _expire(self, approval_id: str, task_id: str) -> bool:
        with self.Session() as session:
            result = session.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.status == "PENDING")
                .values(status="EXPIRED", decided_by="system", decided_at=datetime.utcnow(),
                        version=Approval.version + 1)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 0:
                return False
            task = session.get(Task, task_id)
            if task is not None and task.status == TaskStatus.PENDING_APPROVAL.value:
                self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", "审批超时未处理，转人工")
            session.commit()
        self._resume(task_id, {"action": "EXPIRED", "approval_id": approval_id})
        return True

    def expire_overdue(self) -> int:
        """Close approvals nobody acted on in time. A pending refund must not stay approvable forever."""
        now = datetime.utcnow()
        with self.Session() as session:
            rows = session.execute(
                select(Approval.id, Approval.task_id)
                .where(Approval.status == "PENDING", Approval.expires_at.is_not(None), Approval.expires_at < now)
            ).all()
        return sum(1 for approval_id, task_id in rows if self._expire(approval_id, task_id))

    # ---------- queries ----------

    def get_task(self, task_id: str) -> dict:
        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            return self._task_dict(task)

    def list_tasks(self, status: str | None = None, page: int = 1, page_size: int = 20) -> dict:
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        with self.Session() as session:
            query = select(Task)
            count_query = select(func.count()).select_from(Task)
            if status:
                query = query.where(Task.status == status)
                count_query = count_query.where(Task.status == status)
            total = session.execute(count_query).scalar_one()
            rows = session.execute(
                query.order_by(Task.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            ).scalars().all()
            return {
                "items": [self._task_dict(t) for t in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def list_approvals(self, status: str | None = "PENDING", page: int = 1, page_size: int = 20) -> dict:
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        with self.Session() as session:
            query = select(Approval)
            count_query = select(func.count()).select_from(Approval)
            if status:
                query = query.where(Approval.status == status)
                count_query = count_query.where(Approval.status == status)
            total = session.execute(count_query).scalar_one()
            rows = session.execute(
                query.order_by(Approval.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            ).scalars().all()
            items = []
            for approval in rows:
                task = session.get(Task, approval.task_id)
                items.append({
                    "id": approval.id,
                    "task_id": approval.task_id,
                    "booking_id": task.booking_id if task else "",
                    "user_id": task.user_id if task else "",
                    "request_type": task.request_type if task else "",
                    "reason": task.reason if task else "",
                    "action": approval.action,
                    "status": approval.status,
                    "payload": _loads(approval.payload_json),
                    "override": _loads(approval.override_json),
                    "risk_reason": task.risk_reason if task else None,
                    "flags": (_loads_any(task.meta_json).get("flags") or []) if task else [],
                    "quote": _loads_any(task.meta_json).get("quote") if task else None,
                    "expires_at": approval.expires_at,
                    "decided_by": approval.decided_by,
                    "created_at": approval.created_at,
                    "decided_at": approval.decided_at,
                })
            return {"items": items, "total": total, "page": page, "page_size": page_size}

    def events(self, task_id: str, after_id: int = 0) -> list[dict]:
        with self.Session() as session:
            if session.get(Task, task_id) is None:
                raise NotFoundError(f"task not found: {task_id}")
            rows = session.execute(
                select(TaskEvent)
                .where(TaskEvent.task_id == task_id, TaskEvent.id > after_id)
                .order_by(TaskEvent.id)
            ).scalars().all()
            return [{
                "id": r.id,
                "event_type": r.event_type,
                "payload": _loads(r.payload_json) or {},
                "created_at": r.created_at,
            } for r in rows]

    def audit(self, task_id: str) -> list[dict]:
        with self.Session() as session:
            rows = session.execute(
                select(AuditLog).where(AuditLog.task_id == task_id).order_by(AuditLog.id)
            ).scalars().all()
            if not rows and session.get(Task, task_id) is None:
                raise NotFoundError(f"task not found: {task_id}")
            return [{
                "from_status": r.from_status,
                "to_status": r.to_status,
                "actor_type": r.actor_type,
                "actor_id": r.actor_id,
                "detail": r.detail,
                "created_at": r.created_at,
            } for r in rows]

    # ---------- metrics ----------

    def metrics_summary(self) -> dict:
        with self.Session() as session:
            total = session.execute(select(func.count()).select_from(Task)).scalar_one()
            status_rows = session.execute(
                select(Task.status, func.count()).group_by(Task.status)
            ).all()
            approvals_total = session.execute(select(func.count()).select_from(Approval)).scalar_one()
            approvals_pending = session.execute(
                select(func.count()).select_from(Approval).where(Approval.status == "PENDING")
            ).scalar_one()
            approvals_approved = session.execute(
                select(func.count()).select_from(Approval).where(Approval.status == "APPROVED")
            ).scalar_one()
            approvals_rejected = session.execute(
                select(func.count()).select_from(Approval).where(Approval.status == "REJECTED")
            ).scalar_one()
        return {
            "tasks_total": total,
            "tasks_by_status": {status: count for status, count in status_rows},
            "approvals_total": approvals_total,
            "approvals_pending": approvals_pending,
            "approvals_approved": approvals_approved,
            "approvals_rejected": approvals_rejected,
        }

    # ---------- recovery ----------

    def recover(self) -> dict:
        """Reconcile task rows with graph checkpoints after a crash or restart."""
        expired = self.expire_overdue()
        with self.Session() as session:
            tasks = session.execute(
                select(Task).where(Task.status.notin_([s.value for s in TERMINAL]))
            ).scalars().all()
            task_ids = [t.id for t in tasks]

        processed = skipped = failed = 0
        for task_id in task_ids:
            try:
                with self.Session() as session:
                    task = session.get(Task, task_id)
                    if task is None:
                        continue
                    status = task.status
                    approval = session.get(Approval, task.approval_id) if task.approval_id else None
                if status == TaskStatus.PENDING_APPROVAL.value:
                    skipped += 1
                    continue
                config = thread_config(task_id)
                snapshot = self.graph.get_state(config)
                waiting = "human_approval" in snapshot.next
                if waiting and status == TaskStatus.EXECUTING.value and approval is not None \
                        and approval.status == "APPROVED":
                    # Crashed between "approval recorded" and "graph resumed": replay the
                    # recorded decision instead of asking a human twice.
                    payload = {"action": "APPROVE", "approval_id": approval.id}
                    override = _loads(approval.override_json)
                    if override is not None:
                        payload = {"action": "MODIFY", "approval_id": approval.id, "decision": override}
                    self._resume(task_id, payload)
                elif waiting:
                    values = snapshot.values
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        self._store_run(session, task, values)
                        risk_reason = values.get("risk_reason")
                        task.risk_reason = (risk_reason or task.risk_reason or "")[:255] or None
                        self._advance_to_pending(session, task, values.get("decision"), risk_reason)
                        session.commit()
                elif snapshot.values.get("final_status"):
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        self._store_run(session, task, snapshot.values)
                        self._apply_final_status(session, task, snapshot.values["final_status"])
                        session.commit()
                else:
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        if task.status not in {s.value for s in TERMINAL}:
                            self._transition(session, task, TaskStatus.MANUAL, "RECOVERY", "启动恢复：无法恢复，转人工")
                            session.commit()
                processed += 1
            except Exception:
                logger.exception("[recovery] task %s failed", task_id)
                failed += 1
        return {
            "non_terminal": len(task_ids), "processed": processed, "skipped": skipped,
            "failed": failed, "expired": expired,
        }

    # ---------- helpers ----------

    def _transition(
        self, session, task: Task, to_status: TaskStatus, actor_type: str, detail: str,
        actor_id: str | None = None,
    ) -> None:
        check_transition(task.status, to_status.value)
        from_status = task.status
        task.status = to_status.value
        task.updated_at = datetime.utcnow()
        self._audit(session, task, from_status, to_status.value, actor_type, detail, actor_id)

    def _audit(
        self, session, task: Task, from_status: str | None, to_status: str, actor_type: str, detail: str,
        actor_id: str | None = None,
    ) -> None:
        session.add(AuditLog(
            task_id=task.id,
            from_status=from_status,
            to_status=to_status,
            actor_type=actor_type,
            actor_id=(actor_id or "system")[:64],
            detail=detail[:255],
            trace_id=task.trace_id,
        ))
        session.add(TaskEvent(
            task_id=task.id,
            event_type=f"status:{to_status}",
            payload_json=json.dumps({"from": from_status, "to": to_status, "detail": detail}, ensure_ascii=False),
        ))

    @staticmethod
    def _task_dict(task: Task) -> dict:
        meta = _loads_any(task.meta_json)
        return {
            "id": task.id,
            "booking_id": task.booking_id,
            "user_id": task.user_id,
            "request_type": task.request_type,
            "reason": task.reason,
            "status": task.status,
            "decision": _loads(task.context_json),
            "risk_reason": task.risk_reason,
            "approval_id": task.approval_id,
            "trace_id": task.trace_id,
            "target_session_id": task.target_session_id,
            "quote": meta.get("quote"),
            "model_decision": meta.get("model_decision"),
            "flags": meta.get("flags") or [],
            "usage": {"tools": meta.get("tool_stats") or {}, "llm": meta.get("llm_usage") or {}},
            "execution": meta.get("execution_result"),
            "created_at": task.created_at,
            "updated_at": task.updated_at,
        }


def _loads(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def _loads_any(raw: str | None) -> dict:
    return _loads(raw) or {}
