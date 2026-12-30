from langgraph.types import Command

from app.agent.decision import Decision
from app.agent.graph import build_graph, sqlite_saver, thread_config
from app.agent.nodes import AgentDeps


def _initial(task_id: str, request_type: str = "REFUND") -> dict:
    return {
        "task_id": task_id,
        "booking_id": "B1001",
        "user_id": "U1",
        "request_type": request_type,
        "reason": "test",
        "target_session_id": "2" if request_type == "RESCHEDULE" else None,
    }


def test_low_risk_auto_completes() -> None:
    graph = build_graph(sqlite_saver(":memory:"))
    config = thread_config("t-low")

    result = graph.invoke(_initial("t-low", "RESCHEDULE"), config)

    assert result["final_status"] == "DONE"
    assert result.get("risk_reason") is None
    assert result.get("approval_status") is None


def test_refund_interrupts_and_resume_approve() -> None:
    graph = build_graph(sqlite_saver(":memory:"))
    config = thread_config("t-approve")

    graph.invoke(_initial("t-approve"), config)
    snapshot = graph.get_state(config)
    assert snapshot.next == ("human_approval",)

    result = graph.invoke(Command(resume={"action": "APPROVE"}), config)

    assert result["approval_status"] == "APPROVE"
    assert result["final_status"] == "DONE"
    assert result["execution_result"]["status"] == "ok"


def test_refund_reject_goes_manual() -> None:
    graph = build_graph(sqlite_saver(":memory:"))
    config = thread_config("t-reject")
    graph.invoke(_initial("t-reject"), config)

    result = graph.invoke(Command(resume={"action": "REJECT"}), config)

    assert result["approval_status"] == "REJECT"
    assert result["final_status"] == "MANUAL"
    assert result.get("execution_result") is None


def test_modify_resume_uses_override() -> None:
    graph = build_graph(sqlite_saver(":memory:"))
    config = thread_config("t-modify")
    graph.invoke(_initial("t-modify"), config)

    override = {
        "eligible": True,
        "action": "REFUND_PARTIAL",
        "refundAmount": 50,
        "reason": "人工改为部分退款",
        "confidence": 1.0,
        "needHuman": False,
    }
    result = graph.invoke(
        Command(resume={"action": "MODIFY", "decision": override}),
        config,
    )

    assert result["approval_status"] == "MODIFY"
    assert result["final_status"] == "DONE"
    assert result["approval_override"]["action"] == "REFUND_PARTIAL"
    assert result["approval_override"]["refundAmount"] == 50


def test_reject_action_auto_rejected() -> None:
    deps = AgentDeps(
        collector=lambda state: {"collected": {}, "tool_stats": {"steps": 0, "errors": 0, "blocked": 0}},
        decider=lambda state: Decision(action="REJECT", confidence=0.95, refund_amount=0, reason="不符合条件"),
        executor=lambda state: {"execution_result": {"status": "ok"}},
    )
    graph = build_graph(sqlite_saver(":memory:"), deps)
    config = thread_config("t-auto-reject")

    result = graph.invoke(_initial("t-auto-reject"), config)

    assert result["final_status"] == "REJECTED"
    assert result.get("risk_reason") is None


def test_untrusted_decision_requires_human() -> None:
    deps = AgentDeps(
        collector=lambda state: {"collected": {}, "tool_stats": {"steps": 0, "errors": 0, "blocked": 0}},
        decider=lambda state: "garbage",
        executor=lambda state: {"execution_result": {"status": "ok"}},
    )
    graph = build_graph(sqlite_saver(":memory:"), deps)
    config = thread_config("t-untrusted")

    graph.invoke(_initial("t-untrusted"), config)

    snapshot = graph.get_state(config)
    assert snapshot.next == ("human_approval",)
    assert snapshot.values["decision"]["needHuman"] is True


def test_checkpoint_persists_across_saver_reopen(tmp_path) -> None:
    db_path = str(tmp_path / "checkpoints.sqlite")
    config = thread_config("t-restart")

    graph1 = build_graph(sqlite_saver(db_path))
    graph1.invoke(_initial("t-restart"), config)
    assert graph1.get_state(config).next == ("human_approval",)

    graph2 = build_graph(sqlite_saver(db_path))
    assert graph2.get_state(config).next == ("human_approval",)
    result = graph2.invoke(Command(resume={"action": "APPROVE"}), config)
    assert result["final_status"] == "DONE"
