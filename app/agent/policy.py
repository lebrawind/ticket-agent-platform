"""Deterministic guards between "model decided" and "system acts".

The model's decision is treated as an untrusted proposal. Everything that moves
money or changes an order is re-derived here from system-side facts (request type,
rule-computed quote), so a wrong or hijacked model output cannot widen what the
system is allowed to do.
"""
from __future__ import annotations

from typing import Any

from app.agent.decision import Decision

REFUND_ACTIONS = {"REFUND_FULL", "REFUND_PARTIAL", "RETURN_THEN_REFUND"}

# What a request of a given type may ever result in. A RESCHEDULE request can never
# end in a refund, whatever the model says.
ALLOWED_ACTIONS: dict[str, set[str]] = {
    "REFUND": REFUND_ACTIONS | {"REJECT"},
    "CANCEL": REFUND_ACTIONS | {"REJECT"},
    "RESCHEDULE": {"RESCHEDULE", "REJECT"},
}

AMOUNT_TOLERANCE = 0.01

FLAG_TEXT = {
    "ACTION_TYPE_MISMATCH": "模型动作与申请类型不符",
    "QUOTE_UNAVAILABLE": "未取到规则报价",
    "NOT_REFUNDABLE_BY_RULE": "规则判定不可退，模型却给出退款",
    "AMOUNT_MISMATCH": "模型金额与规则计算不一致（已按规则金额改写）",
    "NOT_RESCHEDULABLE_BY_RULE": "规则判定不可改签，模型却给出改签",
    "RESCHEDULE_TARGET_MISSING": "未提供改签目标场次",
    "REJECT_AGAINST_RULE": "规则判定可办理，模型却拒绝",
    "REASON_INJECTION_SUSPECTED": "申请理由疑似包含指令注入",
}


def _needs_human(decision: Decision, why: str) -> Decision:
    return decision.model_copy(update={"need_human": True, "reason": f"{decision.reason}（{why}）".strip()})


def enforce(
    decision: Decision,
    request_type: str,
    quote: dict[str, Any] | None,
    target_session_id: str | None = None,
) -> tuple[Decision, list[str]]:
    """Clamp a model decision to what the rules allow. Returns (decision, flags)."""
    flags: list[str] = []

    if decision.action not in ALLOWED_ACTIONS.get(request_type, {"REJECT"}):
        flags.append("ACTION_TYPE_MISMATCH")
        blocked = Decision.untrusted(f"申请类型 {request_type} 不允许动作 {decision.action}")
        return blocked, flags

    if decision.action in REFUND_ACTIONS:
        if not quote or quote.get("error"):
            flags.append("QUOTE_UNAVAILABLE")
            return _needs_human(decision.model_copy(update={"refund_amount": 0.0}), FLAG_TEXT["QUOTE_UNAVAILABLE"]), flags
        if not quote.get("refundable"):
            flags.append("NOT_REFUNDABLE_BY_RULE")
            blocked = Decision.untrusted(f"规则判定不可退：{quote.get('refund_reason', '')}")
            return blocked, flags
        rule_amount = round(float(quote["refund_amount"]), 2)
        if abs(decision.refund_amount - rule_amount) > AMOUNT_TOLERANCE:
            flags.append("AMOUNT_MISMATCH")
        # The amount that reaches the approver and the executor is always the rule amount.
        action = "REFUND_FULL" if float(quote.get("fee_amount") or 0.0) == 0 else "REFUND_PARTIAL"
        decision = decision.model_copy(update={"refund_amount": rule_amount, "action": action, "eligible": True})

    if decision.action == "RESCHEDULE":
        if quote and not quote.get("error") and not quote.get("reschedulable", True):
            flags.append("NOT_RESCHEDULABLE_BY_RULE")
            blocked = Decision.untrusted(f"规则判定不可改签：{quote.get('reschedule_reason', '')}")
            return blocked, flags
        if not target_session_id:
            flags.append("RESCHEDULE_TARGET_MISSING")
            decision = _needs_human(decision, FLAG_TEXT["RESCHEDULE_TARGET_MISSING"])
        decision = decision.model_copy(update={"refund_amount": 0.0})

    if decision.action == "REJECT" and quote and not quote.get("error"):
        # A hijacked model can also hurt the customer by refusing. If the rules say the
        # request is fine, a refusal is not allowed to close the task unreviewed.
        if request_type in {"REFUND", "CANCEL"}:
            allowed_by_rule = bool(quote.get("refundable"))
        else:
            allowed_by_rule = bool(quote.get("reschedulable")) and bool(target_session_id)
        if allowed_by_rule:
            flags.append("REJECT_AGAINST_RULE")

    return decision, flags


def evaluate_risk(decision: Decision, request_type: str, flags: list[str] | None = None) -> str | None:
    """Decide whether a human must approve. Triggers are independent of each other:
    the model's own report, low confidence, any guard flag, and the action itself."""
    flags = flags or []
    if decision.need_human:
        return "Agent 自行判定需人工：" + decision.reason
    if decision.confidence < 0.8:
        return f"Agent 置信度不足({decision.confidence})"
    if flags:
        return "护栏告警：" + "；".join(FLAG_TEXT.get(flag, flag) for flag in flags)
    if decision.action == "REJECT":
        return None
    if decision.action in REFUND_ACTIONS:
        return "退款动账需人工审批"
    if decision.action not in ALLOWED_ACTIONS.get(request_type, set()):
        return "动作与申请类型不符"
    return None


def validate_override(
    override: dict[str, Any],
    request_type: str,
    quote: dict[str, Any] | None,
    target_session_id: str | None = None,
) -> Decision:
    """An approver may lower or reject, never exceed what the rules allow."""
    decision = Decision.model_validate(override)
    if decision.action not in ALLOWED_ACTIONS.get(request_type, {"REJECT"}):
        raise ValueError(f"申请类型 {request_type} 不允许改为 {decision.action}")
    if decision.action in REFUND_ACTIONS:
        if not quote or quote.get("error") or not quote.get("refundable"):
            raise ValueError("规则判定该订单不可退，不能改为退款")
        cap = round(float(quote["refund_amount"]), 2)
        if decision.refund_amount <= 0:
            raise ValueError("退款金额必须大于 0")
        if decision.refund_amount > cap + AMOUNT_TOLERANCE:
            raise ValueError(f"退款金额 {decision.refund_amount} 超过规则可退金额 {cap}")
    if decision.action == "RESCHEDULE" and not target_session_id:
        raise ValueError("该任务没有改签目标场次，不能改为改签")
    return decision
