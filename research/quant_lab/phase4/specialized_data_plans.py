"""Frente D: Technical Engineering Plans for Q08 (Order Flow Imbalance) & Q06 (Volatility Risk Premium)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT


def generate_specialized_data_plans() -> Dict[str, Any]:
    """Generate concrete non-paid, non-daemon technical plans for Q08 (L2/Trades) and Q06 (Options IV)."""
    hft_meta_path = PROJECT_ROOT / "data" / "hft_capture" / "metadata.json"
    hft_meta = json.loads(hft_meta_path.read_text(encoding="utf-8")) if hft_meta_path.exists() else {}

    plans = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "Q08_OFI": {
            "status": "DATA_INSUFFICIENT",
            "reusable_components": [
                "tools/kucoin_ws_engine.py (existing WS L2 delta & sequence tracking engine)",
                "backtests/hft/capture_kucoin_l2.py (existing 2-min capture reference)",
                "tools/hft_bridge.py / HftBacktest (verified operational in .venv_tools)",
            ],
            "current_coverage": {
                "symbol": hft_meta.get("symbol", "SOLUSDTM"),
                "duration_s": hft_meta.get("stream_duration_s", 0),
                "trades": (hft_meta.get("counts") or {}).get("raw_trades", 0),
                "oracle_vm_rtt_ms": (hft_meta.get("latency") or {}).get("oracle_vm_reference_rtt_ms", 300.0),
            },
            "technical_requirements": {
                "streams": ["Level2 top-20 depth deltas", "Level2 periodic REST snapshots (resync)", "Public tick-by-tick trades", "BBO quotes"],
                "sequencing_and_loss_control": "Monotonic sequence ID check; on gap > 1 delta, trigger automatic REST snapshot resync and tag gap interval as INVALID_BOOK (no synthetic fill).",
                "causal_reconstruction": "Replay snapshot + ordered deltas with separate exchange_ts_ns and local_recv_ts_ns so latency (>= 300ms on Oracle VM) is explicitly simulated in HftBacktest.",
                "storage_format": "Hourly rotated Zstd-compressed Parquet (~150-400 MB/day/symbol) -> ~15-30 GB for a 30-day BTC/ETH/SOL/BNB pilot.",
                "minimum_sample_before_inference": ">= 30 consecutive days across BTC/ETH/SOL/BNB before OFI Event Study.",
            },
            "daemon_or_purchase_triggered": False,
        },
        "Q06_VOL_RISK_PREMIUM": {
            "status": "DATA_INSUFFICIENT",
            "sources_evaluated": [
                {
                    "provider": "Deribit Public History API (history.deribit.com)",
                    "cost": "Free (public rate-limited REST/archive)",
                    "coverage": "BTC & ETH European options trades, DVOL index, strikes, expiries, underlying perp",
                    "limitation": "Orderbook snapshots (bid/ask quotes at fixed timestamps) require live WS archiving or commercial snapshots.",
                },
                {
                    "provider": "Tardis.dev / Amberdata",
                    "cost": "Commercial subscription (~$100-$400/mo)",
                    "coverage": "Full historical Deribit options chain L1/L2 quotes, mark IV, Greeks (delta, gamma, vega, theta), funding.",
                },
            ],
            "technical_requirements": {
                "required_fields": ["timestamp_utc", "instrument_name", "strike", "expiry_utc", "option_type", "bid_iv", "ask_iv", "mark_iv", "delta", "gamma", "vega", "theta", "underlying_price"],
                "realized_vol_alignment": "Match option expiry window [t, T] with 1h underlying realized variance (zero forward lookahead) and delta-hedge transaction costs.",
                "storage_format": "Partitioned Parquet by month (~5-20 GB/year for BTC+ETH chains).",
                "minimum_sample_before_inference": ">= 2-3 years covering bull/bear/crash vol regimes.",
            },
            "daemon_or_purchase_triggered": False,
        },
    }
    (ARTIFACTS_DIR / "phase4_specialized_data.json").write_text(
        json.dumps(plans, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return plans
