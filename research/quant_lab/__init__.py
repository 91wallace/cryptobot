"""CryptoBot Quant Research Lab — Shared research infrastructure & multi-wave orchestration."""

from __future__ import annotations

from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = LAB_ROOT.parent.parent
DATASETS_DIR = LAB_ROOT / "datasets"
ARTIFACTS_DIR = LAB_ROOT / "artifacts"
REPORTS_DIR = LAB_ROOT / "reports"

UNIVERSE_ASSETS = ["BTC", "ETH", "SOL", "BNB"]
CAPITAL_INITIAL_USDT = 1000.0
SPLIT_RATIOS = (0.50, 0.20, 0.30)  # Dev, Val, Holdout (chronological)
