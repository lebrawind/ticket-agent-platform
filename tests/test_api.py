import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.rag.service import RagService
from app.services.auth_service import AuthService
from app.services.task_service import TaskService


def make_app(tmp_path, service: TaskService | None = None):
    """App wired to a throwaway database (tasks and users) under tmp_path."""
    db_url = f"sqlite:///{tmp_path / 'agent.db'}"
    service = service or TaskService(db_url=db_url, checkpointer_path=str(tmp_path / "checkpoints.sqlite"))
    return create_app(service, rag_service=RagService(), auth_service=AuthService(db_url=db_url)), service


@pytest.fixture
def api(tmp_path):
    app, service = make_app(tmp_path)
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={
            "email": settings.admin_email,
            "password": settings.admin_password,
        })
        assert login.status_code == 200, login.text
        client.headers.update({"Authorization": f"Bearer {login.json()['token']}"})
        yield client, service


def test_refund_requires_approval_and_approve(api):
    client, _ = api
    response = client.post("/api/v1/after-sales", json={
        "booking_id": "B1001",
        "user_id": "U1",
        "request_type": "REFUND",
        "reason": "test refund",
    })

    assert response.status_code == 201
    task = response.json()
    assert task["status"] == "PENDING_APPROVAL"
    assert task["approval_id"]

    approvals = client.get("/api/v1/approvals", params={"status": "PENDING"}).json()
    assert approvals["total"] == 1
    assert approvals["items"][0]["id"] == task["approval_id"]

    decided = client.post(
        f"/api/v1/approvals/{task['approval_id']}/decide",
        json={"action": "APPROVE", "operator": "admin"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "DONE"

    duplicate = client.post(
        f"/api/v1/approvals/{task['approval_id']}/decide",
        json={"action": "APPROVE"},
    )
    assert duplicate.status_code == 409

    audit = client.get(f"/api/v1/after-sales/{task['id']}/audit").json()
    transitions = [(entry["from_status"], entry["to_status"]) for entry in audit]
    assert ("COLLECTING", "DECIDING") in transitions
    assert ("DECIDING", "PENDING_APPROVAL") in transitions
    assert ("PENDING_APPROVAL", "EXECUTING") in transitions
    assert ("EXECUTING", "DONE") in transitions


def test_low_risk_auto_completes(api):
    client, _ = api
    response = client.post("/api/v1/after-sales", json={
        "booking_id": "B1002",
        "user_id": "U2",
        "request_type": "RESCHEDULE",
        "reason": "change time",
        "target_session_id": "2",
    })

    assert response.status_code == 201
    task = response.json()
    assert task["status"] == "DONE"
    assert task["approval_id"] is None

    tasks = client.get("/api/v1/tasks", params={"status": "DONE"}).json()
    assert tasks["total"] == 1
    assert tasks["items"][0]["id"] == task["id"]


def test_reject_and_modify_flow(api):
    client, _ = api
    first = client.post("/api/v1/after-sales", json={
        "booking_id": "B1003", "user_id": "U3", "request_type": "REFUND", "reason": "r1",
    }).json()
    rejected = client.post(
        f"/api/v1/approvals/{first['approval_id']}/decide",
        json={"action": "REJECT", "operator": "admin"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "MANUAL"

    second = client.post("/api/v1/after-sales", json={
        "booking_id": "B1004", "user_id": "U4", "request_type": "REFUND", "reason": "r2",
    }).json()
    override = {
        "eligible": True,
        "action": "REFUND_PARTIAL",
        "refundAmount": 50,
        "reason": "人工改为部分退款",
        "confidence": 1.0,
        "needHuman": False,
    }
    modified = client.post(
        f"/api/v1/approvals/{second['approval_id']}/decide",
        json={"action": "MODIFY", "decision": override, "operator": "admin"},
    )
    assert modified.status_code == 200
    assert modified.json()["status"] == "DONE"
    assert modified.json()["decision"]["action"] == "REFUND_PARTIAL"


def test_submit_and_decide_require_auth(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as client:
        submit = client.post("/api/v1/after-sales", json={
            "booking_id": "B1", "user_id": "U1", "request_type": "REFUND", "reason": "x",
        })
        assert submit.status_code == 401

        login = client.post("/api/v1/auth/login", json={
            "email": settings.admin_email, "password": settings.admin_password,
        })
        assert login.status_code == 200
        client.headers.update({"Authorization": f"Bearer {login.json()['token']}"})

        submit = client.post("/api/v1/after-sales", json={
            "booking_id": "B1", "user_id": "U1", "request_type": "REFUND", "reason": "x",
        })
        assert submit.status_code == 201
        decide = client.post(
            f"/api/v1/approvals/{submit.json()['approval_id']}/decide",
            json={"action": "APPROVE"},
        )
        assert decide.status_code == 200


def test_metrics_summary(api):
    client, _ = api
    client.post("/api/v1/after-sales", json={
        "booking_id": "B1007", "user_id": "U7", "request_type": "REFUND", "reason": "metrics",
    })

    summary = client.get("/api/v1/metrics/summary").json()
    assert summary["tasks_total"] >= 1
    assert summary["tasks_by_status"].get("PENDING_APPROVAL", 0) >= 1
    assert summary["approvals_pending"] >= 1


def test_ask_and_stream(api):
    client, _ = api

    result = client.post("/api/v1/ask", json={"question": "退票手续费怎么算"})
    assert result.status_code == 200
    body = result.json()
    assert body["citation_valid"] is True
    assert body["sources"][0]["doc_id"] == "R001"

    with client.stream("POST", "/api/v1/ask/stream", json={"question": "退票手续费怎么算"}) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())
    assert "event: retrieval" in text
    assert "event: delta" in text
    assert "event: done" in text


def test_task_events_snapshot(api):
    client, _ = api
    task = client.post("/api/v1/after-sales", json={
        "booking_id": "B1006", "user_id": "U6", "request_type": "REFUND", "reason": "events",
    }).json()

    with client.stream("GET", f"/api/v1/after-sales/{task['id']}/events?follow=false") as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())
    assert "event: task_event" in text
    assert "status:PENDING_APPROVAL" in text


def test_submit_rate_limited(api):
    client, _ = api
    limiter = client.app.state.rate_limiter
    for _ in range(30):
        limiter.allow("submit:U9", limit=30, window_seconds=60)

    response = client.post("/api/v1/after-sales", json={
        "booking_id": "B1008", "user_id": "U9", "request_type": "REFUND", "reason": "flood",
    })

    assert response.status_code == 429
    assert "频繁" in response.text


def test_recovery_across_service_restart(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'agent.db'}"
    ckpt = str(tmp_path / "checkpoints.sqlite")
    service1 = TaskService(db_url=db_url, checkpointer_path=ckpt)
    task = service1.submit("B1005", "U5", "REFUND", "restart")

    service2 = TaskService(db_url=db_url, checkpointer_path=ckpt)
    summary = service2.recover()
    assert summary["non_terminal"] == 1
    assert summary["skipped"] == 1

    loaded = service2.get_task(task["id"])
    assert loaded["status"] == "PENDING_APPROVAL"
    decided = service2.decide(task["approval_id"], "APPROVE")
    assert decided["status"] == "DONE"


def test_reads_require_a_token_and_approval_requires_a_role(tmp_path):
    from app.core.security import create_token

    app, service = make_app(tmp_path)
    task = service.submit("B1", "U1", "REFUND", "x")
    with TestClient(app) as client:
        for path in ("/api/v1/tasks", "/api/v1/approvals", f"/api/v1/after-sales/{task['id']}",
                     f"/api/v1/after-sales/{task['id']}/audit", f"/api/v1/after-sales/{task['id']}/events?follow=false",
                     "/api/v1/metrics/summary", "/api/v1/ask?q=退票"):
            assert client.get(path).status_code == 401, path

        viewer = {"Authorization": f"Bearer {create_token({'sub': 'viewer@local', 'role': 'VIEWER'})}"}
        assert client.get("/api/v1/tasks", headers=viewer).status_code == 200
        approve = client.post(f"/api/v1/approvals/{task['approval_id']}/decide",
                              json={"action": "APPROVE"}, headers=viewer)
        submit = client.post("/api/v1/after-sales", headers=viewer,
                             json={"booking_id": "B2", "user_id": "U2", "request_type": "REFUND"})
        assert (approve.status_code, submit.status_code) == (403, 403)


def test_prometheus_endpoint_exposes_agent_counters(api):
    client, _ = api
    client.post("/api/v1/after-sales", json={
        "booking_id": "B1", "user_id": "U1", "request_type": "RESCHEDULE", "target_session_id": "2",
    })

    body = client.get("/metrics").text

    assert 'agent_tasks_finished_total{outcome="DONE"}' in body
    assert "agent_llm_calls_total" in body
