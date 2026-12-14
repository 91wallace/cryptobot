"""Narrow, frozen BTC CAP8 execution and monthly-equity check."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backtests" / "grid_expert"))
from engine import GridBacktestConfig, align_htf_signal_to_ltf, compute_ema_direction_v2, run_grid_v2
from tools.metrics import compute_metrics, compute_monthly_return_metrics, compute_monthly_return_metrics_from_equity

DATA = ROOT / "research/quant_lab/datasets/q12_candidate_validation"
FREEZE = ROOT / "research/quant_lab/phase11/q12_candidate_freeze.json"
SOURCE = ROOT / "research/quant_lab/artifacts/q12_candidate_validation.json"
OUT = ROOT / "research/quant_lab/artifacts/q12_btc_candidate_execution_check.json"
START = pd.Timestamp("2022-05-30", tz="UTC")
END = pd.Timestamp("2025-05-30", tz="UTC")


def load(asset: str, tf: str) -> pd.DataFrame:
    d = pd.read_parquet(DATA / f"{asset}_{tf}.parquet")
    d["timestamp"] = pd.to_datetime(d.timestamp, utc=True)
    return d


def main() -> None:
    frozen = json.loads(FREEZE.read_text(encoding="utf-8"))
    item = next(x for x in frozen["candidates"] if x["asset"] == "BTC")
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    source_btc = next(x for x in source["assets"] if x["asset"] == "BTC")
    d, h = load("BTC", "15m"), load("BTC", "4h")
    h = h.copy()
    h["timestamp"] += pd.Timedelta(hours=4)
    signal = align_htf_signal_to_ltf(
        d,
        compute_ema_direction_v2(
            h, period=200, min_dist_pct=0.003, min_slope_pct=0.0005,
            slope_lookback=3, confirm_bars=2,
            hysteresis_exit_dist_pct=None, tf_minutes=240,
        ),
    )
    cfg = GridBacktestConfig(**item["config"])
    eval_ix = int(d.timestamp.searchsorted(START))
    end_ix = int(d.timestamp.searchsorted(END))
    # Match the frozen study's 200-bar engine warm-up; warm-up bars are excluded from PnL.
    lo = max(0, eval_ix - 200)
    sub = d.iloc[lo:end_ix].reset_index(drop=True)
    funding_df = pd.read_parquet(DATA / "BTC_funding.parquet")
    funding_df.timestamp = pd.to_datetime(funding_df.timestamp, utc=True)
    funding = {
        pd.Timestamp(x.timestamp): float(x.funding_rate)
        for x in funding_df.itertuples()
        if START <= pd.Timestamp(x.timestamp) < END
    }
    result = run_grid_v2(
        sub, signal[lo:end_ix], funding, cfg,
        eval_start_idx=eval_ix - lo, name="BTC_CAP8_15m_3x_frozen_validation",
    )
    eq_raw = result.get("equity_daily", {})
    equity = pd.Series(eq_raw, dtype=float)
    if len(equity):
        equity.index = pd.to_datetime(equity.index, utc=True)
        equity = equity.sort_index()
    metrics = compute_monthly_return_metrics_from_equity(equity)
    daily = equity.resample("1D").last().dropna()
    daily_ret = daily.pct_change().dropna()
    risk = compute_metrics(daily_ret) if len(daily_ret) >= 2 else {}
    months = metrics.get("monthly_returns_history", [])
    # Causal passive controls: each half-year's leverage is estimated only from
    # the immediately preceding six-month candidate history, then held fixed.
    btc_close = d.set_index("timestamp").close.astype(float).resample("1D").last().dropna()
    btc_ret = btc_close.pct_change().fillna(0.0)
    fday = funding_df.assign(day=funding_df.timestamp.dt.normalize()).groupby("day").funding_rate.sum()
    fday.index = pd.to_datetime(fday.index, utc=True)
    source_blocks = source_btc["blocks"]
    passive_blocks = []
    for bi, block in enumerate(source_blocks):
        st, en = pd.Timestamp(block["start"]), pd.Timestamp(block["end_exclusive"])
        if bi == 0:
            passive_blocks.append({"block": bi + 1, "status": "NO_PRIOR_180D_CANDIDATE_HISTORY"})
            continue
        train_start = st - pd.Timedelta(days=180)
        train_candidate = daily_ret[(daily_ret.index >= train_start) & (daily_ret.index < st)]
        train_btc = btc_ret[(btc_ret.index >= train_start) & (btc_ret.index < st)]
        if len(train_candidate) < 150 or len(train_btc) < 150:
            passive_blocks.append({"block": bi + 1, "status": "INSUFFICIENT_CAUSAL_TRAINING_HISTORY"})
            continue
        # The comparison leverage is lagged one full semestral block; never use
        # the current evaluation block's realized exposure to size its control.
        lev_exposure = float(source_blocks[bi - 1]["effective_leverage_avg"])
        cand_vol = float(train_candidate.std(ddof=1) * np.sqrt(365))
        btc_vol = float(train_btc.std(ddof=1) * np.sqrt(365))
        lev_risk = min(3.0, cand_vol / btc_vol) if btc_vol > 0 else 0.0
        eval_dates = btc_ret.index[(btc_ret.index >= st.normalize()) & (btc_ret.index < en.normalize())]
        candidate_eval = daily_ret.reindex(eval_dates).fillna(0.0)
        p_ret = btc_ret.reindex(eval_dates).fillna(0.0)
        p_fund = fday.reindex(eval_dates).fillna(0.0)
        start_cost = 0.0014  # round trip taker fee + slippage, charged on block entry/exit
        row = {"block": bi + 1, "start": str(st), "end_exclusive": str(en),
               "training_start": str(train_start), "training_end_exclusive": str(st),
               "training_candidate_daily_points": int(len(train_candidate)),
               "causal_exposure_leverage_from_prior_block": round(lev_exposure, 6),
               "causal_risk_matched_leverage_from_prior_180d_vol": round(lev_risk, 6),
               "candidate_prior_180d_ann_vol_pct": round(cand_vol * 100, 6),
               "btc_prior_180d_ann_vol_pct": round(btc_vol * 100, 6),
               "controls": {}}
        for name, lev in (("exposure_matched_passive_btc", lev_exposure), ("risk_matched_passive_btc", lev_risk)):
            rr = (p_ret - p_fund) * lev
            if len(rr): rr.iloc[0] -= start_cost * lev
            peq = (1.0 + rr).cumprod()
            pm = compute_monthly_return_metrics(rr)
            pq = compute_metrics(rr) if len(rr) > 1 else {}
            row["controls"][name] = {
                "leverage": round(lev, 6),
                "compound_monthly_pct": pm.get("compound_monthly_return_pct"),
                "median_monthly_pct": pm.get("median_monthly_return_pct"),
                "monthly_returns_history": pm.get("monthly_returns_history"),
                "max_drawdown_pct": pq.get("max_drawdown_pct"),
                "sharpe": pq.get("sharpe"),
                "funding_usdt_per_500_start": round(float((p_fund * lev).sum() * 500), 6),
                "transaction_cost_pct_of_starting_equity": round(start_cost * lev * 100, 6),
                "calendar_days": int(len(rr)),
            }
        ceq = (1.0 + candidate_eval).cumprod()
        cm = compute_monthly_return_metrics(candidate_eval)
        cq = compute_metrics(candidate_eval) if len(candidate_eval) > 1 else {}
        row["continuous_candidate_same_block"] = {
            "compound_monthly_pct": cm.get("compound_monthly_return_pct"),
            "median_monthly_pct": cm.get("median_monthly_return_pct"),
            "monthly_returns_history": cm.get("monthly_returns_history"),
            "max_drawdown_pct": cq.get("max_drawdown_pct"),
            "sharpe": cq.get("sharpe"),
            "calendar_days": int(len(candidate_eval)),
        }
        passive_blocks.append(row)
    out = {
        "status": "FROZEN_CANDIDATE_EXECUTION_CHECK",
        "candidate_hash": item["config_hash"],
        "period_start": str(START), "period_end_exclusive": str(END),
        "input_bars": int(end_ix - eval_ix),
        "equity_points": int(len(equity)),
        "equity_first_timestamp": str(equity.index.min()) if len(equity) else None,
        "equity_last_timestamp": str(equity.index.max()) if len(equity) else None,
        "daily_equity_points": int(len(daily)),
        "daily_return_points": int(len(daily_ret)),
        "calendar_months_expected": 36,
        "calendar_months_in_metrics": int(len(months)),
        "full_calendar_months": int(sum(not x.get("is_partial", False) for x in months)),
        "partial_calendar_months": int(sum(bool(x.get("is_partial", False)) for x in months)),
        "months_zero_return": sum(float(x.get("return_pct", 0)) == 0 for x in months),
        "months_without_trades_are_retained": True,
        "canonical_monthly_metrics": metrics,
        "canonical_daily_risk_metrics": risk,
        "causal_passive_controls": {
            "method": "Semiannual walk-forward. For each evaluation block, target passive BTC leverage is set using only the preceding block's candidate average effective leverage (exposure-matched) or preceding 180 calendar days' candidate/BTC realized daily volatility ratio (risk-matched, capped at 3x). The first block has no prior candidate history and is omitted. Passive BTC includes observed BTC funding and 14 bps round-trip taker fee plus slippage charged at block start; these are normalized controls, not exact exchange fills.",
            "blocks": passive_blocks,
        },
        "engine_summary": {
            k: result.get(k) for k in (
                "net_return_pct", "net_pnl_usdt", "cycles_total", "orders_filled",
                "total_fees_usdt", "maker_fees_usdt", "taker_fees_usdt",
                "slippage_usdt", "net_funding_usdt", "exposure_time_pct",
                "effective_leverage_avg", "effective_leverage_max",
                "liquidations", "feasibility_status",
            )
        },
        "reconciliation_vs_frozen_report": {
            "compound_monthly_pct_reported": source_btc["cost_multipliers_full_window"][0]["result"]["compound_monthly_pct"],
            "compound_monthly_pct_replayed": metrics.get("compound_monthly_return_pct"),
            "note": "Replay uses frozen config and cached historical candles; equality is an implementation reproducibility check, not independent data confirmation.",
        },
        "maker_execution": {
            "frozen_maker_to_taker_probability": cfg.maker_to_taker_prob,
            "frozen_fill_probability": cfg.fill_prob,
            "interpretation": "Baseline models maker orders with full configured fill probability at OHLCV touch; this is optimistic about queue completion. Existing all-taker result is the adverse fee/execution bound; 11 existing 70% fill seeds are stochastic OHLCV sensitivities, not observed maker queue fills.",
            "existing_all_taker_compound_monthly_pct": source_btc["all_taker_full_window"]["compound_monthly_pct"],
            "existing_70pct_fill_seed_results": "research/quant_lab/artifacts/q12_candidate_fill_seed_sensitivity.json",
        },
        "nautilus": {
            "installed": True,
            "used": False,
            "reason": "No existing adapter translates the stateful custom CAP8 engine and its OHLCV fill rules into NautilusTrader. A fresh port would be a second implementation and would not independently validate historical queue fills; the available L2 history is insufficient for HftBacktest.",
        },
        "limitations": [
            "No sub-minute latency or queue data; maker fill sensitivity remains scenario-based.",
            "The equity output spans the evaluation start through the last daily engine mark, not necessarily the exclusive end timestamp.",
            "Historical re-run is reproducibility, not independent validation.",
        ],
    }
    OUT.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"output": str(OUT), "equity_points": len(equity), "months": len(months), "compound_monthly_pct": metrics.get("compound_monthly_return_pct"), "replay_reported": out["reconciliation_vs_frozen_report"]["compound_monthly_pct_reported"]}))


if __name__ == "__main__":
    main()
