from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langgraph.types import interrupt

from app.agent import policy
from app.agent.decision import Decision, parse_decision
from app.agent.policy import evaluate_risk
from app.agent.sanitize import detect_injection
from app.agent.state import AgentState
from app.observability.metrics import GUARD_FLAGS, METER, TASKS_FINISHED

Collector = Callable[[AgentState], dict[str, Any]]
Decider = Callable[[AgentState], Decision | dict[str, Any] | str]
Executor = Callable[[AgentState], dict[str, Any]]


@dataclass
class AgentDeps:
    collector: Collector
    decider: Decider
    executor: Executor

    @classmethod
    def default(cls) -> AgentDeps:
        return cls(
            collector=default_collector,
            decider=default_decider,
            executor=default_executor,
        )


FAKE_QUOTE = {
    "booking_amount": 100.0,
    "hours_until_start": 72,
    "fee_rate": 0.0,
    "fee_amount": 0.0,
    "refund_amount": 100.0,
    "refundable": True,
    "refund_reason": "",
    "reschedulable": True,
    "reschedule_reason": "",
}


def default_collector(state: AgentState) -> dict[str, Any]:
    """Deterministic stand-in for the LLM tool loop (AGENT_MODE=fake)."""
    return {
        "collected": {
            "booking": {"booking_id": state.get("booking_id"), "status": "PAID", "amount": 100.0},
            "quote": dict(FAKE_QUOTE),
            "policies": [{"doc_id": "fake", "title": "退改签规则（fake）", "content": "退改签规则已查询（fake）"}],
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


def make_nodes(deps: AgentDeps) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    def intake(state: AgentState) -> dict[str, Any]:
        flags = ["REASON_INJECTION_SUSPECTED"] if detect_injection(state.get("reason", "")) else []
        return {
            "trace_id": state.get("trace_id") or "local-trace",
            "tool_stats": state.get("tool_stats") or {},
            "flags": flags,
        }

    def collect(state: AgentState) -> dict[str, Any]:
        result = deps.collector(state)
        collected = result.get("collected") or {}
        return {**result, "quote": collected.get("quote")}

    def decide(state: AgentState) -> dict[str, Any]:
        raw = deps.decider(state)
        if isinstance(raw, Decision):
            proposal = raw
        elif isinstance(raw, str):
            proposal = parse_decision(raw)
        else:
            proposal = Decision.model_validate(raw)
        # The model proposes; policy decides what the system may actually do.
        decision, new_flags = policy.enforce(
            proposal,
            state.get("request_type", ""),
            state.get("quote"),
            state.get("target_session_id"),
        )
        flags = list(dict.fromkeys([*(state.get("flags") or []), *new_flags]))
        for flag in new_flags:
            GUARD_FLAGS.labels(flag).inc()
        return {
            "model_decision": proposal.to_dict(),
            "decision": decision.to_dict(),
            "flags": flags,
            "llm_usage": METER.pop(state.get("task_id", "")),
        }

    def risk_gate(state: AgentState) -> dict[str, Any]:
        decision = Decision.model_validate(state["decision"])
        return {
            "risk_reason": evaluate_risk(decision, state.get("request_type", ""), state.get("flags") or [])
        }

    def human_approval(state: AgentState) -> dict[str, Any]:
        payload = {
            "task_id": state.get("task_id"),
            "decision": state.get("decision"),
            "risk_reason": state.get("risk_reason"),
            "flags": state.get("flags") or [],
        }
        resume = interrupt(payload)
        if not isinstance(resume, dict):
            return {"approval_status": "REJECT", "error": "invalid resume payload"}

        action = resume.get("action", "REJECT")
        if action not in {"APPROVE", "REJECT", "MODIFY", "EXPIRED"}:
            action = "REJECT"
        override = None
        if action == "MODIFY":
            try:
                override = policy.validate_override(
                    resume.get("decision") or {},
                    state.get("request_type", ""),
                    state.get("quote"),
                    state.get("target_session_id"),
                ).to_dict()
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
        # Last line of defence: money never moves without a recorded human approval.
        if decision.action in policy.REFUND_ACTIONS and state.get("approval_status") not in {"APPROVE", "MODIFY"}:
            return {"execution_result": {"status": "blocked", "message": "退款未经人工审批，拒绝执行"}}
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
        TASKS_FINISHED.labels(final_status).inc()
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
