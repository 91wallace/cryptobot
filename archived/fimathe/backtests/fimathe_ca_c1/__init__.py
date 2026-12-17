"""Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1) canonical research package."""

from __future__ import annotations

from .state_machine import (
    CycleState,
    FimatheConfig,
    FimatheCycleMachine,
    compute_causal_atr,
)

__all__ = [
    "CycleState",
    "FimatheConfig",
    "FimatheCycleMachine",
    "compute_causal_atr",
]
