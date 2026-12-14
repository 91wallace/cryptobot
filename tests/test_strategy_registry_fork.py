"""Governance tests: strategy logic changes must fork, never replace.

`strategies/base.py` is loaded directly (instead of importing the `strategies`
package) so the test does not depend on the full runtime environment.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_BASE_PATH = Path(__file__).resolve().parents[1] / "strategies" / "base.py"
_spec = importlib.util.spec_from_file_location("_strategy_base_under_test", _BASE_PATH)
_base = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _base  # dataclasses resolve annotations through sys.modules
_spec.loader.exec_module(_base)

BaseStrategy = _base.BaseStrategy
StrategyRegistry = _base.StrategyRegistry


class _ForkA(BaseStrategy):
    strategy_id = "STRAT_TEST_FORK_A_V1"
    name = "test_fork_a"
    display_name = "Fork A"

    def avaliar(self, df):
        return None


class _ForkB(BaseStrategy):
    strategy_id = "STRAT_TEST_FORK_B_V1"
    name = "test_fork_b"
    display_name = "Fork B"

    def avaliar(self, df):
        return None


class _ForkADuplicateId(BaseStrategy):
    strategy_id = "STRAT_TEST_FORK_A_V1"
    name = "test_fork_a_v2"
    display_name = "Fork A duplicate id"

    def avaliar(self, df):
        return None


@pytest.fixture()
def registry():
    saved = dict(StrategyRegistry._registry)
    yield StrategyRegistry
    StrategyRegistry._registry.clear()
    StrategyRegistry._registry.update(saved)


def test_new_fork_registers(registry):
    registry.register("test_fork_a")(_ForkA)
    assert registry._registry["test_fork_a"] is _ForkA


def test_replacing_a_registered_name_is_rejected(registry):
    registry.register("test_fork_a")(_ForkA)
    with pytest.raises(ValueError, match="novo fork"):
        registry.register("test_fork_a")(_ForkB)


def test_reusing_strategy_id_is_rejected(registry):
    registry.register("test_fork_a")(_ForkA)
    with pytest.raises(ValueError, match="strategy_id"):
        registry.register("test_fork_a_v2")(_ForkADuplicateId)


def _logical(module: str):
    return type("LogicalFork", (BaseStrategy,), {
        "strategy_id": "STRAT_TEST_LOGICAL_V1",
        "name": "test_logical_fork",
        "display_name": "Logical Fork",
        "avaliar": lambda self, df: None,
        "__module__": module,
    })


def test_same_strategy_loaded_through_two_import_paths_is_allowed(registry):
    direct = _logical("strategy")
    packaged = _logical("strategies.strategy")
    registry.register("test_logical")(direct)
    registry.register("test_logical")(packaged)  # same source, two class objects
    assert registry._registry["test_logical"] is packaged


def test_same_class_aliases_and_idempotency_are_allowed(registry):
    registry.register("test_fork_a")(_ForkA)
    registry.register("test_fork_a")(_ForkA)
    registry.register("test_fork_a_alias")(_ForkA)
    assert registry._registry["test_fork_a"] is _ForkA
    assert registry._registry["test_fork_a_alias"] is _ForkA
