from app.agent.decision import Decision, parse_decision
from app.agent.nodes import evaluate_risk


def test_parse_decision_with_code_fence() -> None:
    raw = '```json\n{"eligible": true, "action": "REFUND_FULL", "refundAmount": 100, "reason": "ok", "confidence": 0.9, "needHuman": false}\n```'
    decision = parse_decision(raw)

    assert decision.action == "REFUND_FULL"
    assert decision.refund_amount == 100
    assert decision.need_human is False


def test_parse_invalid_json_returns_untrusted() -> None:
    decision = parse_decision("not json")

    assert decision.need_human is True
    assert decision.action == "REJECT"
    assert "模型输出不可信" in decision.reason


def test_parse_confidence_out_of_range_returns_untrusted() -> None:
    decision = parse_decision('{"action": "REFUND_FULL", "confidence": 1.5}')

    assert decision.need_human is True
    assert "confidence" in decision.reason


def test_parse_negative_amount_returns_untrusted() -> None:
    decision = parse_decision('{"action": "REFUND_FULL", "confidence": 0.9, "refundAmount": -1}')

    assert decision.need_human is True


def test_risk_gate_rules() -> None:
    low = Decision(action="RESCHEDULE", confidence=0.95, refund_amount=0)
    assert evaluate_risk(low, "RESCHEDULE") is None

    refund = Decision(action="REFUND_FULL", confidence=0.95, refund_amount=100)
    assert evaluate_risk(refund, "REFUND") is not None

    high_amount = Decision(action="REFUND_PARTIAL", confidence=0.95, refund_amount=501)
    assert evaluate_risk(high_amount, "RESCHEDULE") is not None

    rejected = Decision(action="REJECT", confidence=0.95, refund_amount=0)
    assert evaluate_risk(rejected, "REFUND") is None

    self_reported = Decision(action="RESCHEDULE", confidence=0.95, need_human=True)
    assert evaluate_risk(self_reported, "RESCHEDULE") is not None
