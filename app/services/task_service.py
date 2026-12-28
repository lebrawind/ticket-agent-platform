from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from langgraph.types import Command
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker

from app.agent.graph import build_graph, sqlite_saver, thread_config
from app.agent.nodes import AgentDeps
from app.persistence.models import Approval, AuditLog, Base, Task, TaskEvent
from app.services.errors import ConflictError, NotFoundError
from app.services.state_machine import TERMINAL, TaskStatus, check_transition


class TaskService:
    def __init__(
        self,
        db_url: str = "sqlite:///./data/agent.db",
        checkpointer_path: str = "./data/checkpoints.sqlite",
        deps: AgentDeps | None = None,
    ):
        self.db_url = db_url
        if db_url.startswith("sqlite:///") and ":memory:" not in db_url:
            path = Path(db_url.removeprefix("sqlite:///"))
            path.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
        self.engine = create_engine(db_url, connect_args=connect_args)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.graph = build_graph(sqlite_saver(checkpointer_path), deps)

    # ---------- submit / graph ----------

    def submit(
        self,
        booking_id: str,
        user_id: str,
        request_type: str,
        reason: str = "",
        trace_id: str | None = None,
    ) -> dict:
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
                version=0,
                created_at=now,
                updated_at=now,
            )
            session.add(task)
            self._audit(session, task, None, TaskStatus.RECEIVED.value, "SYSTEM", "task created")
            self._transition(session, task, TaskStatus.COLLECTING, "SYSTEM", "开始收集信息")
            session.commit()

        initial = {
            "task_id": task_id,
            "booking_id": booking_id,
            "user_id": user_id,
            "request_type": request_type,
            "reason": reason,
            "trace_id": trace_id,
        }
        config = thread_config(task_id)
        try:
            result = self.graph.invoke(initial, config)
        except Exception as exc:  # graph failure must not leave the task stuck in COLLECTING
            with self.Session() as session:
                task = session.get(Task, task_id)
                if task is not None and task.status not in {s.value for s in TERMINAL}:
                    self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", f"图执行失败: {exc}")
                    session.commit()
            raise

        snapshot = self.graph.get_state(config)
        values = result or snapshot.values
        interrupted = bool(values.get("__interrupt__")) or "human_approval" in snapshot.next
        decision = values.get("decision") or snapshot.values.get("decision")
        risk_reason = values.get("risk_reason") or snapshot.values.get("risk_reason")

        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            task.context_json = json.dumps(decision, ensure_ascii=False) if decision is not None else None
            task.risk_reason = risk_reason
            task.updated_at = datetime.utcnow()
            if interrupted:
                self._advance_to_pending(session, task, decision, risk_reason)
            else:
                self._apply_final_status(session, task, values.get("final_status", "MANUAL"))
            session.commit()
            return self._task_dict(task)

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
            expires_at=datetime.utcnow() + timedelta(hours=24),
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
        override_json = json.dumps(decision_override, ensure_ascii=False) if decision_override is not None else None
        new_approval_status = "REJECTED" if action == "REJECT" else "APPROVED"
        with self.Session() as session:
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
                if approval is None:
                    raise NotFoundError(f"approval not found: {approval_id}")
                raise ConflictError(f"approval already decided: {approval.status}")
            session.commit()

        with self.Session() as session:
            approval = session.get(Approval, approval_id)
            task = session.get(Task, approval.task_id)
            if task is None:
                raise NotFoundError(f"task not found for approval: {approval_id}")
            if action == "REJECT":
                if task.status == TaskStatus.PENDING_APPROVAL.value:
                    self._transition(session, task, TaskStatus.MANUAL, "ADMIN", f"客服驳回: {operator}")
            elif task.status == TaskStatus.PENDING_APPROVAL.value:
                self._transition(session, task, TaskStatus.EXECUTING, "ADMIN", f"客服通过: {operator}")
            session.commit()
            task_id = task.id

        resume_payload = {"action": action, "approval_id": approval_id}
        if action == "MODIFY":
            resume_payload["decision"] = decision_override
        result = self.graph.invoke(Command(resume=resume_payload), thread_config(task_id))

        with self.Session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            final_status = result.get("final_status", "MANUAL")
            effective_decision = result.get("approval_override") or result.get("decision")
            if effective_decision is not None:
                task.context_json = json.dumps(effective_decision, ensure_ascii=False)
            if action != "REJECT":
                if final_status == "DONE" and task.status == TaskStatus.EXECUTING.value:
                    self._transition(session, task, TaskStatus.DONE, "SYSTEM", "执行完成")
                elif task.status == TaskStatus.EXECUTING.value:
                    self._transition(session, task, TaskStatus.MANUAL, "SYSTEM", "执行未完成，转人工")
            task.updated_at = datetime.utcnow()
            session.commit()
            return self._task_dict(task)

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
                    if task.status == TaskStatus.PENDING_APPROVAL.value:
                        skipped += 1
                        continue
                config = thread_config(task_id)
                snapshot = self.graph.get_state(config)
                if "human_approval" in snapshot.next:
                    values = snapshot.values
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        decision = values.get("decision")
                        risk_reason = values.get("risk_reason")
                        task.context_json = json.dumps(decision, ensure_ascii=False) if decision else task.context_json
                        task.risk_reason = risk_reason or task.risk_reason
                        self._advance_to_pending(session, task, decision, risk_reason)
                        session.commit()
                    processed += 1
                elif snapshot.values.get("final_status"):
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        self._apply_final_status(session, task, snapshot.values["final_status"])
                        session.commit()
                    processed += 1
                else:
                    with self.Session() as session:
                        task = session.get(Task, task_id)
                        if task.status not in {s.value for s in TERMINAL}:
                            self._transition(session, task, TaskStatus.MANUAL, "RECOVERY", "启动恢复：无法恢复，转人工")
                            session.commit()
                    processed += 1
            except Exception:
                failed += 1
        return {"non_terminal": len(task_ids), "processed": processed, "skipped": skipped, "failed": failed}

    # ---------- helpers ----------

    def _transition(self, session, task: Task, to_status: TaskStatus, actor_type: str, detail: str) -> None:
        check_transition(task.status, to_status.value)
        from_status = task.status
        task.status = to_status.value
        task.updated_at = datetime.utcnow()
        self._audit(session, task, from_status, to_status.value, actor_type, detail)

    def _audit(self, session, task: Task, from_status: str | None, to_status: str, actor_type: str, detail: str) -> None:
        session.add(AuditLog(
            task_id=task.id,
            from_status=from_status,
            to_status=to_status,
            actor_type=actor_type,
            actor_id="system" if actor_type in {"SYSTEM", "AGENT", "RECOVERY"} else "admin",
            detail=detail,
            trace_id=task.trace_id,
        ))
        session.add(TaskEvent(
            task_id=task.id,
            event_type=f"status:{to_status}",
            payload_json=json.dumps({"from": from_status, "to": to_status, "detail": detail}, ensure_ascii=False),
        ))

    @staticmethod
    def _task_dict(task: Task) -> dict:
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
