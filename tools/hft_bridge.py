"""HFT L2/L3 order book simulation bridge powered by HftBacktest."""

from __future__ import annotations

import importlib.metadata
from typing import Any, Dict

import hftbacktest


def run_hft_smoke() -> Dict[str, Any]:
    """Verify HftBacktest Rust/Python bindings and core simulation classes."""
    try:
        version = importlib.metadata.version("hftbacktest")
    except importlib.metadata.PackageNotFoundError:
        version = getattr(hftbacktest, "__version__", "instalado")

    asset = hftbacktest.BacktestAsset()
    symbols = [
        name
        for name in ("BacktestAsset", "HashMapMarketDepthBacktest", "ROIVectorMarketDepthBacktest", "Recorder")
        if hasattr(hftbacktest, name)
    ]

    return {
        "status": "OPERACIONAL",
        "version": version,
        "asset_class": type(asset).__name__,
        "live_feature": bool(getattr(hftbacktest, "LIVE_FEATURE", False)),
        "available_symbols": symbols,
    }
