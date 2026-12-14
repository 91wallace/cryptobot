"""Frente C: Feasibility Audit for Qlib, RD-Agent, HftBacktest, Options IV (Q06) & L2 Order Flow (Q08)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT


def run_future_discovery_audit() -> Dict[str, Any]:
    """Audit future discovery tooling and data acquisition prerequisites without installing/running daemons."""
    hft_meta_path = PROJECT_ROOT / "data" / "hft_capture" / "metadata.json"
    hft_meta = json.loads(hft_meta_path.read_text(encoding="utf-8")) if hft_meta_path.exists() else {}

    audit = {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "qlib": {
            "local_repo_present": (PROJECT_ROOT / "ferramentas" / "qlib").exists(),
            "license": "MIT",
            "dependencies": ["Python", "numpy", "pandas", "lightgbm", "pytorch (optional)", "mlflow (optional)"],
            "data_requirements": "Binary .bin calendar/feature store (Alpha158/Alpha360); requires explicit conversion of Parquet OHLCV to Qlib 24/7 crypto calendar.",
            "estimated_storage": "~200-500 MB for 4-10 crypto assets at 1h/1d.",
            "integration_status": "DEFERRED_UNTIL_TSMOM_PROSPECTIVE_AND_CLEAN_CALENDAR_ADAPTER",
            "risk_note": "Must enforce strict holdout sealing so Alpha158/LightGBM searches never touch reserved prospective periods.",
        },
        "rd_agent": {
            "local_repo_present": (PROJECT_ROOT / "ferramentas" / "RD-Agent").exists(),
            "license": "MIT",
            "dependencies": ["LLM API keys/tokens", "Docker (sandbox execution)", "Qlib backend"],
            "data_requirements": "Depends on configured Qlib/factor dataset + external LLM compute budget.",
            "estimated_cost": "External LLM token cost per iteration loop + Docker container overhead.",
            "integration_status": "DEFERRED_NOT_ENABLED",
            "risk_note": "High risk of multiple-testing inflation if autonomous factor search runs without strict cumulative BH-FDR budget.",
        },
        "hftbacktest": {
            "local_repo_present": (PROJECT_ROOT / "ferramentas" / "hftbacktest").exists(),
            "license": "MIT",
            "operational_status": "OPERACIONAL in .venv_tools (verified in tools/hft_bridge.py)",
            "data_requirements": "Synchronized L2 order book deltas + trade-by-trade feed with exchange & local receipt timestamps.",
            "current_local_coverage": {
                "symbol": hft_meta.get("symbol", "SOLUSDTM"),
                "duration_s": hft_meta.get("stream_duration_s", 0),
                "l2_deltas": (hft_meta.get("counts") or {}).get("filtered_l2_deltas", 0),
                "trades": (hft_meta.get("counts") or {}).get("raw_trades", 0),
            },
            "integration_status": "READY_AS_ENGINE_BLOCKED_BY_MULTI_WEEK_L2_DATA",
        },
        "options_implied_volatility_q06": {
            "family_status": "DATA_INSUFFICIENT",
            "required_sources": "Deribit historical options trade/tick/IV surface (DVOL + strike/expiry chain + Greeks + underlying perp).",
            "cost_and_licensing": "Deribit public historical trades API (rate-limited, free) or Tardis.dev commercial historical options snapshots (~$100-$400/mo).",
            "estimated_storage": "~5-20 GB/year compressed Parquet for BTC+ETH options chain.",
            "coverage_needed": ">= 2-3 years covering multiple vol regimes before VRP inference.",
        },
        "order_flow_l2_trades_q08": {
            "family_status": "DATA_INSUFFICIENT",
            "required_sources": "Continuous KuCoin Futures / Binance USDM WebSocket L2 depth (top 20 levels) + public trades across BTC, ETH, SOL, BNB.",
            "cost_and_licensing": "Self-hosted VM collector (free exchange WS feeds, requires stable disk/network) or Tardis.dev.",
            "estimated_storage": "~1.5-4 GB/day uncompressed (~150-400 MB/day Zstd Parquet) per active perp symbol -> ~10-25 GB for a 30-day multi-asset pilot.",
            "coverage_needed": ">= 30-90 days continuous multi-asset L2+trade capture with measured RTT latency before OFI testing.",
            "daemon_policy": "No persistent L2 capture service started automatically.",
        },
    }
    (ARTIFACTS_DIR / "phase3_future_discovery.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return audit
