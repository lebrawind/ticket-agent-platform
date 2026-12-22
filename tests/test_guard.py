from app.agent.guard import ToolGuard


def test_step_budget_blocks_when_exhausted() -> None:
    guard = ToolGuard(max_steps=2)

    assert guard.check("a", "{}") is None
    assert guard.check("b", "{}") is None
    blocked = guard.check("c", "{}")

    assert blocked is not None
    assert "上限" in blocked
    assert guard.blocked_by_budget == 1


def test_repeat_same_call_blocks_after_two() -> None:
    guard = ToolGuard()

    assert guard.check("probe", '{"b":2,"a":1}') is None
    assert guard.check("probe", '{"a":1,"b":2}') is None
    blocked = guard.check("probe", '{"a":1,"b":2}')

    assert blocked is not None
    assert guard.blocked_by_repeat == 1


def test_consecutive_failures_trip_breaker() -> None:
    guard = ToolGuard()

    assert guard.check("a", "{}") is None
    guard.record_failure()
    assert guard.check("b", "{}") is None
    guard.record_failure()
    assert guard.check("c", "{}") is None
    guard.record_failure()
    blocked = guard.check("d", "{}")

    assert blocked is not None
    assert "熔断" in blocked
    assert guard.blocked_by_streak == 1


def test_success_resets_streak() -> None:
    guard = ToolGuard()

    guard.record_failure()
    guard.record_failure()
    guard.record_success()

    assert guard.check("probe", "{}") is None
