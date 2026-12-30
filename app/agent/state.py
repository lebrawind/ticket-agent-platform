from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    task_id: str
    booking_id: str
    user_id: str
    request_type: str
    reason: str
    target_session_id: str | None
    trace_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    collected: dict[str, Any]
    quote: dict[str, Any] | None
    model_decision: dict[str, Any] | None  # raw model proposal, kept for audit and evals
    decision: dict[str, Any] | None  # after policy.enforce: what the system will act on
    flags: list[str]
    risk_reason: str | None
    approval_status: str | None
    approval_id: str | None
    approval_override: dict[str, Any] | None
    execution_result: dict[str, Any] | None
    final_status: str | None
    tool_stats: dict[str, int]
    llm_usage: dict[str, Any]
