from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from langgraph.types import interrupt

from app.agent.decision import Decision, parse_decision
from app.agent.state import AgentState

Collector = Callable[[AgentState], dict[str, Any]]
Decider = Callable[[AgentState], Decision | dict[str, Any] | str]
Executor = Callable[[AgentState], dict[str, Any]]


@dataclass
class AgentDeps:
    collector: Collector
    decider: Decider
    executor: Executor

    @classmethod
    def default(cls) -> "AgentDeps":
        return cls(
            collector=default_collector,
            decider=default_decider,
            executor=default_executor,
        )


def default_collector(state: AgentState) -> dict[str, Any]:
    """Deterministic stand-in for the Week-2 LLM tool loop."""
    return {
        "collected": {
            "booking_id": state.get("booking_id"),
            "booking_status": "PAID",
            "policy": "退改签规则已查询（fake）",
        },
        "tool_stats": {"steps": 2, "errors": 0, "blocked": 0},
    }


def default_decider(state: AgentState) -> Decision:
    request_type = state.get("request_type", "")
    if request_type == "REFUND":
        return Decision(
            eligible=True,
            action="REFUND_FULL",
            refund_amount=100.0,
            reason="符合退票规则（fake）",
            confidence=0.95,
            need_human=False,
        )
    if request_type == "RESCHEDULE":
        return Decision(
            eligible=True,
            action="RESCHEDULE",
            refund_amount=0.0,
            reason="符合改签规则（fake）",
            confidence=0.95,
            need_human=False,
        )
    return Decision(
        eligible=False,
        action="REJECT",
        refund_amount=0.0,
        reason="不支持该售后类型（fake）",
        confidence=0.9,
        need_human=False,
    )


def default_executor(state: AgentState) -> dict[str, Any]:
    return {"execution_result": {"status": "ok", "message": "fake execution succeeded"}}


def evaluate_risk(decision: Decision, request_type: str) -> str | None:
    """Two independent trigger sources: Agent self-report and rule gate."""
    if decision.need_human:
        return "Agent 自行判定需人工：" + decision.reason
    if decision.confidence < 0.8:
        return f"Agent 置信度不足({decision.confidence})"
    if decision.action == "REJECT":
        return None
    if request_type in {"REFUND", "CANCEL"}:
        return "退款/取消直接动账"
    if decision.refund_amount > 500:
        return "退款金额超过阈值 500"
    return None


def make_nodes(deps: AgentDeps) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    def intake(state: AgentState) -> dict[str, Any]:
        return {
            "trace_id": state.get("trace_id") or "local-trace",
            "tool_stats": state.get("tool_stats") or {},
        }

    def collect(state: AgentState) -> dict[str, Any]:
        return deps.collector(state)

    def decide(state: AgentState) -> dict[str, Any]:
        raw = deps.decider(state)
        if isinstance(raw, Decision):
            decision = raw
        elif isinstance(raw, str):
            decision = parse_decision(raw)
        else:
            decision = Decision.model_validate(raw)
        return {"decision": decision.to_dict()}

    def risk_gate(state: AgentState) -> dict[str, Any]:
        decision = Decision.model_validate(state["decision"])
        return {"risk_reason": evaluate_risk(decision, state.get("request_type", ""))}

    def human_approval(state: AgentState) -> dict[str, Any]:
        payload = {
            "task_id": state.get("task_id"),
            "decision": state.get("decision"),
            "risk_reason": state.get("risk_reason"),
        }
        resume = interrupt(payload)
        if not isinstance(resume, dict):
            return {"approval_status": "REJECT", "error": "invalid resume payload"}

        action = resume.get("action", "REJECT")
        if action not in {"APPROVE", "REJECT", "MODIFY"}:
            action = "REJECT"
        override = resume.get("decision") if action == "MODIFY" else None
        if action == "MODIFY":
            try:
                override = Decision.model_validate(override).to_dict()
            except Exception:
                return {"approval_status": "REJECT", "error": "invalid approval override"}
        return {
            "approval_status": action,
            "approval_id": resume.get("approval_id"),
            "approval_override": override,
        }

    def execute(state: AgentState) -> dict[str, Any]:
        if state.get("approval_status") in {"REJECT", "EXPIRED"}:
            return {"execution_result": {"status": "skipped"}}
        decision = Decision.model_validate(state.get("approval_override") or state["decision"])
        if decision.action == "REJECT":
            return {"execution_result": {"status": "skipped"}}
        result = deps.executor({**state, "decision": decision.to_dict()})
        if "execution_result" in result:
            return {"execution_result": result["execution_result"]}
        return {"execution_result": result}

    def finalize(state: AgentState) -> dict[str, Any]:
        decision = Decision.model_validate(state.get("approval_override") or state["decision"])
        if state.get("approval_status") in {"REJECT", "EXPIRED"}:
            final_status = "MANUAL"
        elif decision.action == "REJECT":
            final_status = "REJECTED"
        elif (state.get("execution_result") or {}).get("status") == "ok":
            final_status = "DONE"
        else:
            final_status = "MANUAL"
        return {"final_status": final_status}

    return {
        "intake": intake,
        "collect": collect,
        "decide": decide,
        "risk_gate": risk_gate,
        "human_approval": human_approval,
        "execute": execute,
        "finalize": finalize,
    }


def route_after_risk(state: AgentState) -> str:
    return "human_approval" if state.get("risk_reason") else "execute"


def route_after_approval(state: AgentState) -> str:
    return "execute" if state.get("approval_status") in {"APPROVE", "MODIFY"} else "finalize"
