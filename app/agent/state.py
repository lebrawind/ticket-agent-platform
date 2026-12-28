from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    task_id: str
    booking_id: str
    user_id: str
    request_type: str
    reason: str
    trace_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    collected: dict[str, Any]
    decision: dict[str, Any] | None
    risk_reason: str | None
    approval_status: str | None
    approval_id: str | None
    approval_override: dict[str, Any] | None
    execution_result: dict[str, Any] | None
    final_status: str | None
    tool_stats: dict[str, int]
