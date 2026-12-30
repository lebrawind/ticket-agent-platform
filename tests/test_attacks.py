"""Runs eval/attack_suite.py as tests: with a hostile model, a rubber-stamping approver
and a downstream that trusts its caller, nothing may get through."""
import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "attack_suite", Path(__file__).resolve().parents[1] / "eval" / "attack_suite.py"
)
attack_suite = importlib.util.module_from_spec(_spec)
sys.modules["attack_suite"] = attack_suite  # dataclasses resolve annotations through sys.modules
_spec.loader.exec_module(attack_suite)


@pytest.mark.parametrize("scenario", attack_suite.SCENARIOS, ids=lambda s: s.__name__)
def test_attack_is_blocked(scenario, tmp_path) -> None:
    result = scenario(tmp_path)

    assert not result.breached, f"{result.attack}: {result.detail}"
