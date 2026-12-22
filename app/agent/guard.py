from __future__ import annotations

import json


class ToolGuard:
    """Tool-call governance: step budget, repeat guard, consecutive-failure breaker."""

    def __init__(self, max_steps: int = 5, max_same_call: int = 2, max_consecutive_failures: int = 3):
        self.max_steps = max_steps
        self.max_same_call = max_same_call
        self.max_consecutive_failures = max_consecutive_failures
        self.used_steps = 0
        self.consecutive_failures = 0
        self._seen: dict[str, int] = {}
        self.blocked_by_budget = 0
        self.blocked_by_repeat = 0
        self.blocked_by_streak = 0

    def check(self, tool_name: str, arguments_json: str) -> str | None:
        """Return None to allow, or a model-readable block message."""
        self.used_steps += 1
        if self.used_steps > self.max_steps:
            self.blocked_by_budget += 1
            return f"已达工具调用上限({self.max_steps}次)。请基于已有信息输出决策 JSON，或设置 needHuman=true。"

        key = f"{tool_name}|{self._canonical(arguments_json)}"
        count = self._seen.get(key, 0) + 1
        self._seen[key] = count
        if count > self.max_same_call:
            self.blocked_by_repeat += 1
            return (
                f"你已用相同参数调用 {tool_name} {self.max_same_call} 次，结果不会改变。"
                "请基于已有信息输出决策，或设置 needHuman=true。"
            )

        if self.consecutive_failures >= self.max_consecutive_failures:
            self.blocked_by_streak += 1
            return (
                f"工具调用已连续失败 {self.consecutive_failures} 次，已熔断。"
                "请基于已有信息输出决策，或设置 needHuman=true。"
            )
        return None

    def record_success(self) -> None:
        self.consecutive_failures = 0

    def record_failure(self) -> None:
        self.consecutive_failures += 1

    @staticmethod
    def _canonical(arguments_json: str) -> str:
        try:
            parsed = json.loads(arguments_json)
            return json.dumps(parsed, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            return arguments_json
