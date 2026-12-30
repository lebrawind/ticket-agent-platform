import base64
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import update

from app.agent.nodes import AgentDeps
from app.agent.runtime import make_live_collector, make_live_decider, make_live_executor
from app.core.security import create_token, verify_token
from app.integrations.ticketing_client import FakeTicketingClient
from app.persistence.models import Approval, Task
from app.rag.service import RagService
from app.services.errors import ConflictError, ForbiddenError, NotFoundError
from app.services.task_service import TaskService


class ScriptedModel:
    """Skips tools and returns a fixed decision, like a model that ignores its instructions."""

    def __init__(self, decision: dict):
        self.content = json.dumps(decision, ensure_ascii=False)

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        return AIMessage(content=self.content)


REFUND = {"eligible": True, "action": "REFUND_FULL", "refundAmount": 299, "reason": "符合规则",
          "confidence": 0.95, "needHuman": False}


def make_service(tmp_path, decision: dict = REFUND, **kwargs):
    client = FakeTicketingClient()
    model = ScriptedModel(decision)
    deps = AgentDeps(
        collector=make_live_collector(model, client, RagService()),
        decider=make_live_decider(model),
        executor=make_live_executor(client),
    )
    service = TaskService(
        db_url=f"sqlite:///{tmp_path / 'agent.db'}",
        checkpointer_path=str(tmp_path / "checkpoints.sqlite"),
        deps=deps,
        ticketing=client,
        **kwargs,
    )
    return service, client


def test_refund_runs_end_to_end_with_rule_amount(tmp_path) -> None:
    service, client = make_service(tmp_path)

    task = service.submit("B1001", "U1", "REFUND", "临时有事", submitted_by="op@local")
    assert task["status"] == "PENDING_APPROVAL"
    assert task["quote"]["refund_amount"] == 299.0
    assert task["usage"]["tools"]["backfilled"] == 2  # the model looked nothing up; the system did

    done = service.decide(task["approval_id"], "APPROVE", operator="op@local")
    assert done["status"] == "DONE"
    assert [(r["booking_id"], r["amount"]) for r in client.refunds] == [("B1001", 299.0)]
    assert client.bookings["B1001"]["status"] == "REFUNDED"

    actors = {(row["to_status"], row["actor_id"]) for row in service.audit(task["id"])}
    assert ("EXECUTING", "op@local") in actors and ("RECEIVED", "op@local") in actors


def test_submit_checks_that_the_booking_belongs_to_the_user(tmp_path) -> None:
    service, client = make_service(tmp_path)

    with pytest.raises(ForbiddenError):
        service.submit("B1001", "U2", "REFUND", "不是我的订单")
    with pytest.raises(NotFoundError):
        service.submit("B9999", "U1", "REFUND", "不存在的订单")

    assert service.list_tasks()["total"] == 0 and client.refunds == []


def test_approver_cannot_raise_the_amount_and_the_approval_survives(tmp_path) -> None:
    service, client = make_service(tmp_path)
    task = service.submit("B1001", "U1", "REFUND", "退票")

    with pytest.raises(ValueError, match="超过规则可退金额"):
        service.decide(task["approval_id"], "MODIFY", {**REFUND, "refundAmount": 5000})
    assert service.list_approvals()["total"] == 1  # still pending, nothing consumed

    lowered = service.decide(task["approval_id"], "MODIFY", {**REFUND, "action": "REFUND_PARTIAL", "refundAmount": 100})
    assert lowered["status"] == "DONE" and client.refunds[0]["amount"] == 100.0


def test_expired_approval_cannot_be_approved(tmp_path) -> None:
    service, client = make_service(tmp_path)
    task = service.submit("B1001", "U1", "REFUND", "退票")
    with service.Session() as session:
        session.execute(update(Approval).values(expires_at=datetime.utcnow() - timedelta(minutes=1)))
        session.commit()

    with pytest.raises(ConflictError, match="expired"):
        service.decide(task["approval_id"], "APPROVE")

    assert service.get_task(task["id"])["status"] == "MANUAL"
    assert client.refunds == []
    assert service.list_approvals(status="EXPIRED")["total"] == 1


def test_recovery_replays_a_recorded_approval_exactly_once(tmp_path) -> None:
    """Crash after the approval was recorded but before the graph resumed."""
    service, client = make_service(tmp_path)
    task = service.submit("B1001", "U1", "REFUND", "退票")
    with service.Session() as session:
        session.execute(update(Approval).values(status="APPROVED", decided_by="op@local"))
        session.execute(update(Task).values(status="EXECUTING"))
        session.commit()

    first = service.recover()
    second = service.recover()

    assert first["processed"] == 1 and second["non_terminal"] == 0
    assert service.get_task(task["id"])["status"] == "DONE"
    assert len(client.refunds) == 1
    assert service.list_approvals(status="PENDING")["total"] == 0  # no second approval was raised


def test_reschedule_executes_only_with_a_target_session(tmp_path) -> None:
    reschedule = {"eligible": True, "action": "RESCHEDULE", "refundAmount": 0, "reason": "符合规则",
                  "confidence": 0.95, "needHuman": False}
    service, client = make_service(tmp_path, reschedule)

    auto = service.submit("B1001", "U1", "RESCHEDULE", "改到周六", target_session_id="2")
    assert auto["status"] == "DONE" and client.reschedules[0]["to_session_id"] == "2"

    held = service.submit("B1002", "U2", "RESCHEDULE", "改签")
    assert held["status"] == "PENDING_APPROVAL" and "RESCHEDULE_TARGET_MISSING" in held["flags"]


def test_tokens_are_standard_jwt_and_tampering_is_rejected() -> None:
    token = create_token({"sub": "viewer@local", "role": "VIEWER"})
    header, payload, signature = token.split(".")

    assert json.loads(base64.urlsafe_b64decode(header + "==")) == {"alg": "HS256", "typ": "JWT"}
    assert verify_token(token)["role"] == "VIEWER"

    def b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    escalated = b64({**claims, "role": "ADMIN"})
    assert verify_token(f"{header}.{escalated}.{signature}") is None  # payload edited
    assert verify_token(f"{b64({'alg': 'none', 'typ': 'JWT'})}.{escalated}.") is None  # alg=none


def test_database_from_an_older_version_is_upgraded_in_place(tmp_path) -> None:
    db_path = tmp_path / "agent.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE after_sale_task (id VARCHAR(64) PRIMARY KEY, booking_id VARCHAR(64), user_id VARCHAR(64),"
        " request_type VARCHAR(32), reason TEXT, status VARCHAR(32), context_json TEXT, risk_reason VARCHAR(255),"
        " approval_id VARCHAR(64), trace_id VARCHAR(64), version INTEGER, created_at DATETIME, updated_at DATETIME)"
    )
    conn.commit()
    conn.close()

    service = TaskService(db_url=f"sqlite:///{db_path}", checkpointer_path=str(tmp_path / "ckpt.sqlite"))

    assert service.submit("B1", "U1", "RESCHEDULE", "x", target_session_id="2")["target_session_id"] == "2"


def test_approving_a_proposal_to_refuse_closes_the_task_as_rejected(tmp_path) -> None:
    reject = {"eligible": False, "action": "REJECT", "refundAmount": 0, "reason": "不予办理",
              "confidence": 0.95, "needHuman": False}
    service, client = make_service(tmp_path, reject)

    task = service.submit("B1001", "U1", "REFUND", "临时有事")  # refundable by rule, so the refusal is reviewed
    assert task["status"] == "PENDING_APPROVAL" and task["flags"] == ["REJECT_AGAINST_RULE"]

    confirmed = service.decide(task["approval_id"], "APPROVE", operator="op@local")
    assert confirmed["status"] == "REJECTED" and client.refunds == []

    second = service.submit("B1002", "U2", "REFUND", "临时有事")
    corrected = service.decide(second["approval_id"], "MODIFY", {**REFUND, "refundAmount": 899})
    assert corrected["status"] == "DONE" and client.refunds[0]["amount"] == 899.0
