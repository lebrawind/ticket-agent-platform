from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Action = Literal[
    "REFUND_FULL",
    "REFUND_PARTIAL",
    "RETURN_THEN_REFUND",
    "RESCHEDULE",
    "REJECT",
]


class Decision(BaseModel):
    """Structured decision produced by the Agent or an approver."""

    model_config = ConfigDict(populate_by_name=True)

    eligible: bool = False
    action: Action
    refund_amount: float = Field(default=0.0, alias="refundAmount")
    reason: str = ""
    confidence: float = 0.0
    need_human: bool = Field(default=False, alias="needHuman")

    @classmethod
    def untrusted(cls, why: str) -> "Decision":
        return cls(
            eligible=False,
            action="REJECT",
            refund_amount=0.0,
            reason=f"模型输出不可信：{why}",
            confidence=0.0,
            need_human=True,
        )

    def to_dict(self) -> dict:
        return self.model_dump(by_alias=True)


def parse_decision(raw: str | None) -> Decision:
    """Parse a model decision; any malformed output becomes needHuman=True."""
    if not raw:
        return Decision.untrusted("输出不是合法 JSON")
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return Decision.untrusted("输出不是合法 JSON")
    try:
        data = json.loads(raw[start : end + 1])
        decision = Decision.model_validate(data)
    except Exception:
        return Decision.untrusted("输出不是合法 JSON")
    if not 0 <= decision.confidence <= 1:
        return Decision.untrusted(f"confidence 越界: {decision.confidence}")
    if decision.refund_amount < 0:
        return Decision.untrusted("refundAmount 为负")
    return decision
