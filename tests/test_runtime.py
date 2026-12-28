from langchain_core.messages import AIMessage

from app.agent.decision import parse_decision
from app.agent.runtime import make_live_collector, make_live_decider, make_live_executor
from app.integrations.ticketing_client import FakeTicketingClient
from app.rag.service import RagService


class FakeToolModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.bound_tools = []

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    def invoke(self, messages):
        if not self.responses:
            raise AssertionError("no scripted response left")
        return self.responses.pop(0)


def test_live_collector_runs_tool_loop_with_fake_model():
    model = FakeToolModel([
        AIMessage(
            content="",
            tool_calls=[
                {"name": "query_booking", "args": {}, "id": "call-1"},
                {"name": "query_policy", "args": {"query": "退票手续费"}, "id": "call-2"},
            ],
        ),
        AIMessage(content="信息足够，输出决策"),
    ])
    collector = make_live_collector(model, FakeTicketingClient(), RagService(), max_turns=3)

    result = collector({
        "booking_id": "B1001",
        "request_type": "REFUND",
        "reason": "测试退款",
    })

    assert result["tool_stats"]["steps"] == 2
    assert result["tool_stats"]["errors"] == 0
    assert result["collected"]["booking"]["booking_id"] == "B1001"
    assert result["collected"]["policies"]
    assert len(result["messages"]) == 6


def test_live_decider_returns_json_parseable_by_node():
    model = FakeToolModel([
        AIMessage(content='{"eligible": true, "action": "REFUND_FULL", "refundAmount": 100, "reason": "ok", "confidence": 0.9, "needHuman": false}')
    ])
    raw = make_live_decider(model)({
        "request_type": "REFUND",
        "reason": "测试",
        "collected": {"booking": {"status": "PAID"}},
    })

    decision = parse_decision(raw)
    assert decision.action == "REFUND_FULL"
    assert decision.need_human is False


def test_live_executor_calls_client_and_uses_idempotency_key():
    client = FakeTicketingClient()
    executor = make_live_executor(client)
    result = executor({
        "task_id": "task-1",
        "booking_id": "B1001",
        "approval_id": "approval-9",
        "decision": {
            "eligible": True,
            "action": "REFUND_FULL",
            "refundAmount": 299,
            "reason": "符合退票规则",
            "confidence": 0.95,
            "needHuman": False,
        },
    })

    assert result["execution_result"]["status"] == "ok"
    assert result["execution_result"]["idempotency_key"] == "task-1"
    assert result["execution_result"]["approval_id"] == "approval-9"
