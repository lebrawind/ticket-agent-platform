from fastapi.testclient import TestClient

from app.main import create_app
from app.rag.service import RagService
from app.services.task_service import TaskService


def test_health(tmp_path) -> None:
    service = TaskService(
        db_url=f"sqlite:///{tmp_path / 'agent.db'}",
        checkpointer_path=str(tmp_path / "checkpoints.sqlite"),
    )
    client = TestClient(create_app(service, rag_service=RagService()))

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "ticket-agent-platform"
