"""Prometheus metrics plus per-task LLM usage accounting."""
from __future__ import annotations

import threading
import time
from typing import Any

from prometheus_client import Counter, Histogram

LLM_CALLS = Counter("agent_llm_calls_total", "LLM calls", ["outcome"])
LLM_TOKENS = Counter("agent_llm_tokens_total", "LLM tokens", ["kind"])
LLM_LATENCY = Histogram(
    "agent_llm_latency_seconds", "LLM call latency",
    buckets=(0.25, 0.5, 1, 2, 4, 8, 15, 30),
)
TOOL_CALLS = Counter("agent_tool_calls_total", "Tool calls", ["tool", "outcome"])
GUARD_FLAGS = Counter("agent_guard_flags_total", "Policy guard flags raised", ["flag"])
TASKS_FINISHED = Counter("agent_tasks_finished_total", "Graph runs by outcome", ["outcome"])

_EMPTY = {"calls": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0, "latency_ms": 0}


class UsageMeter:
    """Accumulates LLM usage per task so one run's cost can be stored with the task."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_task: dict[str, dict[str, int]] = {}

    def invoke(self, task_id: str, model: Any, messages: Any) -> Any:
        """Call model.invoke(messages), recording latency, tokens and failures."""
        started = time.perf_counter()
        try:
            result = model.invoke(messages)
        except Exception:
            elapsed = time.perf_counter() - started
            LLM_CALLS.labels("error").inc()
            LLM_LATENCY.observe(elapsed)
            self._add(task_id, errors=1, calls=1, latency_ms=int(elapsed * 1000))
            raise
        elapsed = time.perf_counter() - started
        usage = getattr(result, "usage_metadata", None) or {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        LLM_CALLS.labels("ok").inc()
        LLM_LATENCY.observe(elapsed)
        LLM_TOKENS.labels("input").inc(input_tokens)
        LLM_TOKENS.labels("output").inc(output_tokens)
        self._add(
            task_id, calls=1, input_tokens=input_tokens, output_tokens=output_tokens,
            latency_ms=int(elapsed * 1000),
        )
        return result

    def _add(self, task_id: str, **delta: int) -> None:
        with self._lock:
            row = self._by_task.setdefault(task_id, dict(_EMPTY))
            for key, value in delta.items():
                row[key] += value

    def pop(self, task_id: str) -> dict[str, int]:
        with self._lock:
            return self._by_task.pop(task_id, dict(_EMPTY))


METER = UsageMeter()
