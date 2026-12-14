"""30-day M15 backtest of the live Apex Dinamics configuration.

Reads the strategy parameters from a dotenv file (default: the repo .env, falling
back to .env.example) so the run mirrors what the bot uses, fetches 30 days of
SOL/USDT:USDT 15m OHLCV + funding, and runs the causal Apex engine.

Usage:
    python backtests/apex_dinamics/backtest_apex_m15_30d.py [--days 30] [--symbol SOL/USDT:USDT]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT, ROOT / "strategies", ROOT / "core", Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from engine import ApexConfig, run_apex_backtest, run_buy_and_hold  # noqa: E402
from datasets import fetch_asset_ohlcv_and_funding  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_env(path: Path) -> dict:
    values: dict = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _bool(env: dict, key: str, default: bool = False) -> bool:
    return str(env.get(key, str(default))).strip().lower() in ("1", "true", "yes", "sim")


def build_config(env: dict, bars_per_day: int) -> ApexConfig:
    saida = str(env.get("POLITICA_SAIDA", "LIVE")).strip().upper()
    return ApexConfig(
        capital_usdt=float(env.get("PAPER_CAPITAL", "1000")),
        leverage=float(env.get("ALAVANCAGEM_MAX", "5")),
        fracao_banca=float(env.get("FRACAO_BANCA", "0.333")),
        janela_pivo=int(env.get("JANELA_PIVO", "4")),
        qtd_niveis=int(env.get("QTD_NIVEIS", "4")),
        amplitude_min_pct=float(env.get("AMPLITUDE_MIN_PCT", "0.40")),
        stop_modo=str(env.get("STOP_MODO", "fora_caixinha")),
        folga_stop=float(env.get("FOLGA_STOP", "0.10")),
        ker_filtro_ativo=_bool(env, "KER_FILTRO_ATIVO"),
        ker_minimo=float(env.get("KER_MINIMO", "0.25")),
        ker_periodo=int(env.get("KER_PERIODO", "12")),
        atr_filtro_ativo=_bool(env, "ATR_FILTRO_ATIVO"),
        atr_periodo=int(env.get("ATR_PERIODO", "14")),
        fator_min_atr=float(env.get("FATOR_MIN_ATR", "0.8")),
        fator_max_atr=float(env.get("FATOR_MAX_ATR", "3.5")),
        max_stop_pct=float(env.get("MAX_STOP_PCT", "1.5")),
        rr_minimo=float(env.get("RR_MINIMO", "1.0")),
        tipo_ordem=str(env.get("TIPO_ORDEM", "LIMIT_RETESTE")).strip().upper(),
        entry_mode="E0_limit_retest",
        prazo_reteste_candles=int(env.get("PRAZO_RETESTE_CANDLES", "4")),
        exit_policy="P90_pure" if saida == "P90" else "LIVE",
        p90_stop_pct=float(env.get("P90_STOP_PCT", "2.052")),
        p90_trigger_pct=float(env.get("P90_TRIGGER_PCT", "0.859")),
        p90_espaco_mult=float(env.get("P90_ESPACO_MULT", "1.0")),
        perda_diaria_max_pct=float(env.get("PERDA_DIARIA_MAX_PCT", "30.0")),
        cb_max_losses=int(env.get("CB_MAX_LOSSES", "2")),
        cb_janela_horas=float(env.get("CB_JANELA_HORAS", "6.0")),
        cb_pausa_horas=float(env.get("CB_PAUSA_HORAS", "6.0")),
        bars_per_day=bars_per_day,
    )


def data_quality(df: pd.DataFrame, tf_minutes: int) -> dict:
    dt = df["timestamp"].diff().dt.total_seconds().dropna()
    tf_sec = tf_minutes * 60
    return {
        "rows": int(len(df)),
        "start": str(df["timestamp"].min()),
        "end": str(df["timestamp"].max()),
        "duplicates": int(df["timestamp"].duplicated().sum()),
        "gap_bars": int((dt > tf_sec * 1.5).sum()),
        "missing_ohlcv": int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--timeframe", default="15m")
    parser.add_argument("--exchange", default="kucoinfutures")
    parser.add_argument("--env-file", default=os.getenv("CRYPTOBOT_ENV", ""))
    args = parser.parse_args(argv)

    env_path = Path(args.env_file) if args.env_file else ROOT / ".env"
    if not env_path.exists():
        env_path = ROOT / ".env.example"
    env = load_env(env_path)
    bars_per_day = {"15m": 96, "5m": 288, "1h": 24}.get(args.timeframe, 96)
    tf_minutes = {"15m": 15, "5m": 5, "1h": 60}.get(args.timeframe, 15)
    cfg = build_config(env, bars_per_day)

    print(f"Parâmetros de: {env_path} | {args.symbol} {args.timeframe} | últimos {args.days} dias")
    try:
        df, funding, audit = fetch_asset_ohlcv_and_funding(
            args.symbol, timeframe=args.timeframe, days=args.days, exchange_id=args.exchange
        )
        source = args.exchange
    except Exception as exc:  # venue indisponível: usa Binance USD-M como proxy
        print(f"Falha na aquisição em {args.exchange}: {type(exc).__name__}: {exc}")
        df, funding, audit = fetch_asset_ohlcv_and_funding(
            args.symbol, timeframe=args.timeframe, days=args.days, exchange_id="binanceusdm"
        )
        source = "binanceusdm (proxy)"

    if df.empty:
        print("Sem dados; abortando.")
        return 2
    # The fetcher returns timestamp as both index and column; reset to keep one source.
    df = df.reset_index(drop=True)
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
    df = df[df["timestamp"] < pd.Timestamp.now(tz="UTC")].reset_index(drop=True)
    quality = data_quality(df, tf_minutes)
    print("Qualidade dos dados:", quality)

    resultado = run_apex_backtest(df, cfg, funding or None)
    bh = run_buy_and_hold(df, capital_usdt=cfg.capital_usdt)
    eq0 = float(resultado.get("equity_initial") or cfg.capital_usdt)
    eq1 = float(resultado.get("equity_final") or eq0)
    resumo = {
        "capital_inicial_usdt": eq0,
        "saldo_final_usdt": round(eq1, 4),
        "lucro_liquido_usdt": round(eq1 - eq0, 4),
        "retorno_pct": resultado.get("net_return_pct"),
        "sharpe": resultado.get("sharpe"),
        "sortino": resultado.get("sortino"),
        "profit_factor": resultado.get("profit_factor"),
        "max_dd_pct": resultado.get("max_drawdown_pct"),
        "trades": resultado.get("trades_total"),
        "winrate": resultado.get("win_rate_pct"),
        "fees_usdt": resultado.get("fees_total_usdt"),
        "funding_usdt": resultado.get("funding_net_usdt"),
        "buy_hold_retorno_pct": bh.get("net_return_pct"),
    }
    print(json.dumps(resumo, indent=2, default=str))

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS_DIR / f"apex_{args.timeframe}_{args.days}d_live_config_{stamp}.json"
    payload = {
        "status": "HISTORICAL_EXPLORATORY",
        "generated_utc": stamp,
        "source_exchange": source,
        "symbol": args.symbol,
        "timeframe": args.timeframe,
        "days": args.days,
        "env_source": str(env_path),
        "config": cfg.__dict__,
        "config_hash": cfg.config_hash(),
        "data_quality": quality,
        "apex_result": resultado,
        "buy_and_hold": bh,
        "summary": resumo,
        "notes": [
            "Single 30-day window; not walk-forward and not independent confirmation.",
            "P90 exit policy and LIMIT_RETESTE entry mirror the live .env configuration.",
            "Maker fills use the engine's optimistic touch model unless configured otherwise.",
        ],
    }
    out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print("Resultado salvo em", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
