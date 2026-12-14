"""Bounded 1h calibration of the Apex Dinamics live configuration.

Selection is chronological: the first 70% of the history picks the parameters,
the last 30% is only evaluated afterwards. The grid is small and fixed, the
baseline live config is always reported, and block consistency guards against a
single lucky stretch.

Usage:
    python backtests/apex_dinamics/calibrate_apex_1h.py [--days 730]
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
for _p in (ROOT, ROOT / "strategies", ROOT / "core", HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from engine import ApexConfig, run_apex_backtest  # noqa: E402
from datasets import fetch_asset_ohlcv_and_funding  # noqa: E402
from backtest_apex_m15_30d import build_config, data_quality, load_env  # noqa: E402

RESULTS_DIR = HERE / "results"
CONFIGS_DIR = HERE / "configs"

# Fixed pre-declared grid: the three knobs that blocked every 1h trade.
GRID = {
    "prazo_reteste_candles": [4, 8, 16],
    "max_stop_pct": [1.5, 2.5, 4.0, 6.0],
    "ker_minimo": [0.25, 0.10],
}
KEEP = ("net_return_pct", "sharpe", "sortino", "profit_factor", "max_drawdown_pct",
        "trades_total", "win_rate_pct", "fees_total_usdt", "avg_exposure_pct")


def run_one(df: pd.DataFrame, funding: dict, cfg: ApexConfig) -> dict:
    if len(df) < 300:
        return {"status": "insufficient_bars", "bars": len(df), "trades_total": 0}
    result = run_apex_backtest(df, cfg, funding or None)
    out = {k: result.get(k) for k in KEEP}
    out["counters"] = {k: result.get("counters", {}).get(k) for k in
                       ("signals_long", "signals_short", "signals_rejected_max_stop",
                        "orders_emitted", "orders_filled", "orders_expired", "vetoed_ker")}
    return out


def funding_slice(funding: dict, start, end) -> dict:
    return {ts: rate for ts, rate in (funding or {}).items() if start <= ts < end}


def blocks(df: pd.DataFrame, n: int) -> list[pd.DataFrame]:
    size = len(df) // n
    return [df.iloc[i * size:(i + 1) * size].reset_index(drop=True) for i in range(n)] if size else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--exchange", default="kucoinfutures")
    parser.add_argument("--env-file", default="")
    parser.add_argument("--train-frac", type=float, default=0.70)
    parser.add_argument("--min-trades", type=int, default=10)
    args = parser.parse_args(argv)

    env_path = Path(args.env_file) if args.env_file else ROOT / ".env"
    if not env_path.exists():
        env_path = ROOT / ".env.example"
    env = load_env(env_path)
    base = build_config(env, bars_per_day=24)

    try:
        df, funding, _audit = fetch_asset_ohlcv_and_funding(
            args.symbol, timeframe="1h", days=args.days, exchange_id=args.exchange)
        source = args.exchange
    except Exception as exc:
        print(f"Falha em {args.exchange}: {type(exc).__name__}: {exc}; usando binanceusdm")
        df, funding, _audit = fetch_asset_ohlcv_and_funding(
            args.symbol, timeframe="1h", days=args.days, exchange_id="binanceusdm")
        source = "binanceusdm (proxy)"
    df = df.reset_index(drop=True).drop_duplicates("timestamp").sort_values("timestamp")
    df = df[df["timestamp"] < pd.Timestamp.now(tz="UTC")].reset_index(drop=True)
    quality = data_quality(df, 60)
    print("Dados:", quality, "| fonte:", source)

    split = int(len(df) * args.train_frac)
    train, test = df.iloc[:split].reset_index(drop=True), df.iloc[split:].reset_index(drop=True)
    train_end = train["timestamp"].iloc[-1] + pd.Timedelta(hours=1)
    train_fund = funding_slice(funding, df["timestamp"].iloc[0], train_end)
    test_fund = funding_slice(funding, test["timestamp"].iloc[0], df["timestamp"].iloc[-1] + pd.Timedelta(hours=1))
    print(f"Treino: {train['timestamp'].iloc[0]} .. {train['timestamp'].iloc[-1]} ({len(train)} velas)")
    print(f"Teste : {test['timestamp'].iloc[0]} .. {test['timestamp'].iloc[-1]} ({len(test)} velas)")

    baseline_train = run_one(train, train_fund, base)
    baseline_test = run_one(test, test_fund, base)
    print("Baseline live (1h) treino:", {k: baseline_train.get(k) for k in ("net_return_pct", "sharpe", "trades_total")})

    keys = list(GRID)
    rows = []
    for values in itertools.product(*(GRID[k] for k in keys)):
        params = dict(zip(keys, values))
        cfg = replace(base, **params)
        metrics = run_one(train, train_fund, cfg)
        rows.append({"params": params, "train": metrics})
        print(f"  {params} -> net={metrics.get('net_return_pct')} sharpe={metrics.get('sharpe')} trades={metrics.get('trades_total')}", flush=True)

    eligible = [r for r in rows
                if (r["train"].get("trades_total") or 0) >= args.min_trades
                and r["train"].get("net_return_pct") is not None]
    ranked = sorted(eligible, key=lambda r: (r["train"]["net_return_pct"], r["train"].get("sharpe") or -9), reverse=True)
    for row in ranked[:3]:
        row["test"] = run_one(test, test_fund, replace(base, **row["params"]))

    selected = ranked[0] if ranked else None
    block_rows = []
    if selected:
        sel_cfg = replace(base, **selected["params"])
        for i, block in enumerate(blocks(df, 6), 1):
            start, end = block["timestamp"].iloc[0], block["timestamp"].iloc[-1] + pd.Timedelta(hours=1)
            block_rows.append({"block": i, "start": str(start), "end": str(end),
                               **{k: run_one(block, funding_slice(funding, start, end), sel_cfg).get(k)
                                  for k in ("net_return_pct", "trades_total", "max_drawdown_pct")}})

    positive_blocks = sum(1 for b in block_rows if (b.get("net_return_pct") or 0.0) > 0.0)
    test_net = (selected or {}).get("test", {}).get("net_return_pct")
    robust = bool(selected and test_net is not None and float(test_net) > 0.0 and positive_blocks >= 4)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "status": "EXPLORATORY_CALIBRATION_SELECTED_ON_TRAIN_EVALUATED_ON_TEST",
        "generated_utc": stamp,
        "source_exchange": source,
        "symbol": args.symbol,
        "timeframe": "1h",
        "days": args.days,
        "env_source": str(env_path),
        "data_quality": quality,
        "split": {"train_frac": args.train_frac, "train_bars": len(train), "test_bars": len(test),
                  "train_end": str(train_end), "test_start": str(test["timestamp"].iloc[0])},
        "grid": GRID,
        "min_trades": args.min_trades,
        "baseline_train": baseline_train,
        "baseline_test": baseline_test,
        "all_train": rows,
        "eligible": len(eligible),
        "top3_with_test": ranked[:3],
        "selected_params": selected["params"] if selected else None,
        "selected_test": selected.get("test") if selected else None,
        "selected_blocks": block_rows,
        "robust_gate": {
            "passed": robust,
            "rule": "out-of-sample net > 0 and >= 4/6 blocks positive",
            "positive_blocks": positive_blocks,
            "blocks": len(block_rows),
            "test_net_return_pct": test_net,
        },
        "notes": [
            "Selection used only the chronological training window; the test window was not used to choose.",
            "The grid is small but 24 combinations exist: the best train result is optimistically biased.",
            "Block consistency and the test window are diagnostics, not independent confirmation.",
            "Prospective paper observation remains the only promotion path.",
        ],
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"apex_1h_calibration_{stamp}.json"
    out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    if robust:
        profile = {
            "profile_id": "APEX_DINAMICS_H1_V1",
            "description": "Apex Dinamics configurada para o timeframe de 1 hora (SOL/USDT:USDT).",
            "timeframe": "1h",
            "base_config_hash": base.config_hash(),
            "overrides": selected["params"],
            "selected_on": f"treino até {train_end}",
            "test_summary": {k: selected.get("test", {}).get(k) for k in ("net_return_pct", "sharpe", "trades_total", "max_drawdown_pct")},
            "block_consistency": block_rows,
            "status": "EXPLORATORY_NOT_PROMOTED",
        }
        CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
        (CONFIGS_DIR / "apex_h1_calibrated.json").write_text(json.dumps(profile, indent=2, default=str), encoding="utf-8")
        print("\nSelecionado:", selected["params"])
        print("Teste (não usado na seleção):", {k: selected.get("test", {}).get(k) for k in ("net_return_pct", "sharpe", "trades_total", "max_drawdown_pct")})
        print("Blocos:", [(b["block"], b["net_return_pct"], b["trades_total"]) for b in block_rows])
    elif selected:
        print("\nCalibração REJEITADA: a melhor combinação no treino não sobreviveu ao teste.")
        print("  selecionado:", selected["params"], "| teste:", test_net, "| blocos positivos:", f"{positive_blocks}/{len(block_rows)}")
        print("  baseline live no teste:", baseline_test.get("net_return_pct"), "| treino:", baseline_train.get("net_return_pct"))
    else:
        print("\nNenhuma combinação elegível (mínimo de trades não atingido).")
    print("Resultado salvo em", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
