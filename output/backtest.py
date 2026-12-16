#!/usr/bin/env python3
"""Session Volume Profile backtest (autonomous task, 2026-12-16).

Strategy
--------
- Session: 09:30-16:00 America/New_York (DST handled by zoneinfo).
- Profile: previous session's volume profile (or the session's first hour),
  N price bins between that window's low and high. Each candle's volume is
  distributed proportionally to its overlap with each bin.
- Channel: the 3 highest-volume bins; base = floor of the lowest, top = ceiling
  of the highest, mid = (base + top) / 2.
- Trigger: first 15m close outside the channel (above top = long, below base =
  short). Entry at the next candle open. One trade per session.
- Stop = mid, R = |entry - stop|, target = entry +/- target_R * R.
- Same-candle stop and target -> stop (conservative).
- Time exit at the session close (16:00).
- Costs: 0.05% fee + 0.02% slippage per side (optional).
- Risk: 1% of the INITIAL capital per trade (no reinvestment), capital 10,000.

Runs the full pre-declared grid, splits 70/30 by time, selects on train only
and reports the out-of-sample test. See report.md for assumptions.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from zoneinfo import ZoneInfo

import ccxt
import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
OUT_DIR = Path(__file__).resolve().parent
CACHE_DIR = OUT_DIR / "cache"

INITIAL_CAPITAL = 10_000.0
RISK_PCT = 0.01
FEE_PER_SIDE = 0.0005
SLIP_PER_SIDE = 0.0002
COST_PER_SIDE = FEE_PER_SIDE + SLIP_PER_SIDE
SESSION_START = 9 * 60 + 30
SESSION_END = 16 * 60
TF_MINUTES = 15
TF_MS = TF_MINUTES * 60 * 1000

ASSETS = {
    "BTC": {"symbol": "BTC/USDT", "exchange": "kucoin",
            "fallback_exchange": "binance", "fallback_symbol": "BTC/USDT"},
    "SOL": {"symbol": "SOL/USDT:USDT", "exchange": "kucoinfutures",
            "fallback_exchange": "binanceusdm", "fallback_symbol": "SOL/USDT:USDT"},
}
LIMITS = {"kucoin": 1500, "kucoinfutures": 200, "binance": 1000, "binanceusdm": 1500}

GRID_BINS = (12, 24, 48)
GRID_TARGET_R = (1.0, 1.5, 2.0, 3.0)
GRID_SOURCE = ("prev_session", "first_hour")
GRID_DIRECTION = ("both", "long_only")
GRID_COSTS = ("on", "off")
BASE_CONFIG = {"bins": 24, "target_r": 2.0, "source": "prev_session", "direction": "both", "costs": "on"}
MIN_TRAIN_TRADES = 20


# --------------------------------------------------------------------------- data
def fetch_ohlcv(exchange_id: str, symbol: str, timeframe: str, days: int) -> pd.DataFrame:
    ex = getattr(ccxt, exchange_id)({"enableRateLimit": True, "timeout": 30_000})
    ex.load_markets()
    if symbol not in ex.markets:
        raise ValueError(f"{symbol} indisponível em {exchange_id}")
    now = ex.milliseconds()
    since = now - days * 86_400_000
    limit = LIMITS.get(exchange_id, 500)
    rows: list = []
    while since < now:
        batch = ex.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)
        if not batch:
            break
        rows.extend(x for x in batch if x[0] < now)
        nxt = batch[-1][0] + TF_MS
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    if df.empty:
        raise ValueError(f"sem candles para {symbol} em {exchange_id}")
    df = df.drop_duplicates("timestamp").sort_values("timestamp")
    df["timestamp"] = pd.to_datetime(df.timestamp, unit="ms", utc=True)
    return df.reset_index(drop=True)


def load_asset(asset: str, days: int, cache: bool) -> tuple[pd.DataFrame, dict]:
    spec = ASSETS[asset]
    last_error = None
    for exchange_id, symbol in ((spec["exchange"], spec["symbol"]),
                                (spec["fallback_exchange"], spec["fallback_symbol"])):
        cache_path = CACHE_DIR / f"{exchange_id}_{symbol.replace('/', '_').replace(':', '_')}_{TF_MINUTES}m_{days}d.csv"
        if cache and cache_path.exists():
            df = pd.read_csv(cache_path)
            df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
            return df, {"exchange": exchange_id, "symbol": symbol, "cached": True}
        try:
            df = fetch_ohlcv(exchange_id, symbol, f"{TF_MINUTES}m", days)
        except Exception as exc:  # noqa: BLE001 - fallback is explicit
            last_error = exc
            print(f"[{asset}] falha em {exchange_id} {symbol}: {type(exc).__name__}: {exc}")
            continue
        if cache:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            df.to_csv(cache_path, index=False)
        return df, {"exchange": exchange_id, "symbol": symbol, "cached": False}
    raise RuntimeError(f"não foi possível baixar {asset}: {last_error}")


def annotate_sessions(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    ny = out["timestamp"].dt.tz_convert(NY)
    out["ny_date"] = ny.dt.date
    out["ny_min"] = ny.dt.hour * 60 + ny.dt.minute
    out["in_session"] = (out.ny_min >= SESSION_START) & (out.ny_min < SESSION_END)
    return out


def session_map(df: pd.DataFrame, min_candles: int = 20) -> tuple[dict, dict]:
    sess = df[df["in_session"]]
    grouped = {date: g.reset_index(drop=True) for date, g in sess.groupby("ny_date")}
    complete = {d: g for d, g in grouped.items() if len(g) >= min_candles}
    audit = {"sessions_total": len(grouped), "sessions_complete": len(complete),
             "sessions_incomplete_skipped": len(grouped) - len(complete)}
    return complete, audit


# ------------------------------------------------------------------------ profile
def volume_profile(candles: pd.DataFrame, bins: int):
    lo, hi = float(candles["low"].min()), float(candles["high"].max())
    if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
        return None
    edges = np.linspace(lo, hi, bins + 1)
    vols = np.zeros(bins)
    lows = candles["low"].to_numpy(float)
    highs = candles["high"].to_numpy(float)
    volumes = candles["volume"].to_numpy(float)
    for low, high, vol in zip(lows, highs, volumes):
        if not np.isfinite(vol) or vol <= 0:
            continue
        if high < low:
            low, high = high, low
        if high == low:
            idx = min(bins - 1, max(0, int(np.searchsorted(edges, low, side="right") - 1)))
            vols[idx] += vol
            continue
        overlap = np.clip(np.minimum(edges[1:], high) - np.maximum(edges[:-1], low), 0.0, None)
        total = overlap.sum()
        if total <= 0:
            idx = min(bins - 1, max(0, int(np.searchsorted(edges, (low + high) / 2, side="right") - 1)))
            vols[idx] += vol
        else:
            vols += vol * overlap / total
    return edges, vols


def channel_from_profile(edges, vols, top_n: int = 3):
    order = [i for i in np.argsort(vols)[::-1][:top_n] if vols[i] > 0]
    if not order:
        return None
    base, top = float(edges[min(order)]), float(edges[max(order) + 1])
    if top <= base:
        return None
    return base, top, (base + top) / 2.0


def build_channels(sessions: dict, dates: list, bins: int, source: str) -> tuple[dict, dict]:
    channels, audit = {}, {"missing_previous": 0, "invalid_profile": 0}
    for i, date in enumerate(dates):
        if source == "prev_session":
            if i == 0:
                audit["missing_previous"] += 1
                continue
            prev = dates[i - 1]
            if (date - prev).days > 3:  # feriado / lacuna de dados
                audit["missing_previous"] += 1
                continue
            profile = volume_profile(sessions[prev], bins)
            start_min = SESSION_START
        else:
            first_hour = sessions[date][sessions[date]["ny_min"] < SESSION_START + 60]
            if first_hour.empty:
                audit["missing_previous"] += 1
                continue
            profile = volume_profile(first_hour, bins)
            start_min = SESSION_START + 60
        if profile is None:
            audit["invalid_profile"] += 1
            continue
        ch = channel_from_profile(*profile)
        if ch is None:
            audit["invalid_profile"] += 1
            continue
        channels[date] = (*ch, start_min)
    return channels, audit


# ---------------------------------------------------------------------- simulation
def simulate(sessions: dict, dates: list, channels: dict, target_r: float) -> list[dict]:
    trades = []
    risk_amount = INITIAL_CAPITAL * RISK_PCT
    for date in dates:
        ch = channels.get(date)
        if ch is None:
            continue
        base, top, mid, start_min = ch
        sess = sessions[date]
        trigger_idx = side = None
        for idx in range(len(sess) - 1):
            row = sess.iloc[idx]
            if row["ny_min"] < start_min:
                continue
            if row["ny_min"] >= SESSION_END - TF_MINUTES:
                break  # sem candle seguinte dentro da sessão para entrar
            if row["close"] > top:
                trigger_idx, side = idx, 1
                break
            if row["close"] < base:
                trigger_idx, side = idx, -1
                break
        if trigger_idx is None:
            continue
        entry_row = sess.iloc[trigger_idx + 1]
        entry = float(entry_row["open"])
        stop = float(mid)
        r_dist = abs(entry - stop)
        if r_dist <= 0 or entry <= 0:
            continue
        target = entry + side * target_r * r_dist
        exit_px = exit_ts = reason = None
        for j in range(trigger_idx + 1, len(sess)):
            row = sess.iloc[j]
            open_, high, low = float(row["open"]), float(row["high"]), float(row["low"])
            if side > 0:
                if open_ <= stop:
                    exit_px, reason = open_, "stop_gap"
                elif low <= stop:
                    exit_px, reason = stop, "stop"
                elif high >= target:
                    exit_px, reason = target, "target"
            else:
                if open_ >= stop:
                    exit_px, reason = open_, "stop_gap"
                elif high >= stop:
                    exit_px, reason = stop, "stop"
                elif low <= target:
                    exit_px, reason = target, "target"
            if exit_px is not None:
                exit_ts = row["timestamp"]
                break
        if exit_px is None:
            last = sess.iloc[-1]
            exit_px, exit_ts, reason = float(last["close"]), last["timestamp"], "session_close"
        qty = risk_amount / r_dist
        gross = (exit_px - entry) * qty * side
        fees = qty * (entry + exit_px) * COST_PER_SIDE
        trades.append({
            "session": date.isoformat(), "side": "long" if side > 0 else "short",
            "entry_ts": str(entry_row["timestamp"]), "exit_ts": str(exit_ts),
            "entry": entry, "stop": stop, "target": target, "exit": exit_px,
            "reason": reason, "r_gross": gross / risk_amount,
            "r_net": (gross - fees) / risk_amount,
            "pnl_gross": gross, "fees": fees, "pnl_net": gross - fees,
        })
    return trades


# ------------------------------------------------------------------------- metrics
def metrics(trades: list[dict], r_key: str, pnl_key: str, years: float) -> dict:
    n = len(trades)
    empty = {"trades": 0, "win_rate_pct": None, "payoff": None, "expectancy_r": None,
             "profit_factor": None, "total_return_pct": 0.0, "max_drawdown_pct": 0.0,
             "sharpe": None, "max_losing_streak": 0, "final_equity": INITIAL_CAPITAL}
    if n == 0:
        return empty
    rs = np.array([t[r_key] for t in trades], float)
    pnls = np.array([t[pnl_key] for t in trades], float)
    wins, losses = rs[rs > 0], rs[rs <= 0]
    equity = INITIAL_CAPITAL + np.cumsum(pnls)
    curve = np.r_[INITIAL_CAPITAL, equity]
    peak = np.maximum.accumulate(curve)
    max_dd = float((curve / peak - 1.0).min() * 100.0)
    streak = best = 0
    for r in rs:
        streak = streak + 1 if r <= 0 else 0
        best = max(best, streak)
    sharpe = None
    if len(rs) > 1 and rs.std(ddof=1) > 0 and years > 0:
        sharpe = float(rs.mean() / rs.std(ddof=1) * math.sqrt(n / years))
    return {
        "trades": n,
        "win_rate_pct": round(100.0 * len(wins) / n, 2),
        "payoff": round(float(wins.mean() / abs(losses.mean())), 4) if len(wins) and len(losses) and losses.mean() != 0 else None,
        "expectancy_r": round(float(rs.mean()), 4),
        "profit_factor": round(float(wins.sum() / abs(losses.sum())), 4) if len(losses) and losses.sum() != 0 else None,
        "total_return_pct": round(float((equity[-1] / INITIAL_CAPITAL - 1.0) * 100.0), 4),
        "max_drawdown_pct": round(max_dd, 4),
        "sharpe": round(sharpe, 4) if sharpe is not None else None,
        "max_losing_streak": best,
        "final_equity": round(float(equity[-1]), 4),
    }


def years_between(trades: list[dict]) -> float:
    if len(trades) < 2:
        return 0.0
    first = pd.Timestamp(trades[0]["entry_ts"])
    last = pd.Timestamp(trades[-1]["exit_ts"])
    return max((last - first).days / 365.25, 1.0 / 365.25)


# ----------------------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser(description="Session Volume Profile backtest")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--assets", default="BTC,SOL")
    parser.add_argument("--keep-cache", action="store_true")
    parser.add_argument("--no-chart", action="store_true")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asset_names = [a.strip().upper() for a in args.assets.split(",") if a.strip()]
    data, audits, sessions_by_asset, dates_by_asset = {}, {}, {}, {}

    for asset in asset_names:
        print(f"[{asset}] baixando {args.days}d de {TF_MINUTES}m...", flush=True)
        df, source = load_asset(asset, args.days, cache=True)
        df = annotate_sessions(df)
        sessions, audit = session_map(df)
        data[asset] = df
        audits[asset] = {"source": source, "rows": len(df),
                         "start": str(df.timestamp.min()), "end": str(df.timestamp.max()),
                         "duplicates": int(df.timestamp.duplicated().sum()),
                         "missing_ohlcv": int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
                         **audit}
        sessions_by_asset[asset] = sessions
        dates_by_asset[asset] = sorted(sessions)
        print(f"[{asset}] {audits[asset]}", flush=True)

    all_dates = sorted(set().union(*[set(d) for d in dates_by_asset.values()]))
    cutoff = all_dates[0] + (all_dates[-1] - all_dates[0]) * 0.7
    cutoff_str = cutoff.isoformat()
    results = []
    for asset in asset_names:
        sessions, dates = sessions_by_asset[asset], dates_by_asset[asset]
        for bins, source in product(GRID_BINS, GRID_SOURCE):
            channels, ch_audit = build_channels(sessions, dates, bins, source)
            for target_r in GRID_TARGET_R:
                trades = simulate(sessions, dates, channels, target_r)
                for direction in GRID_DIRECTION:
                    subset = trades if direction == "both" else [t for t in trades if t["side"] == "long"]
                    for costs in GRID_COSTS:
                        r_key = "r_net" if costs == "on" else "r_gross"
                        pnl_key = "pnl_net" if costs == "on" else "pnl_gross"
                        train = [t for t in subset if t["session"] < cutoff_str]
                        test = [t for t in subset if t["session"] >= cutoff_str]
                        results.append({
                            "asset": asset, "bins": bins, "target_r": target_r, "source": source,
                            "direction": direction, "costs": costs,
                            "channels": len(channels), **ch_audit,
                            "full": metrics(subset, r_key, pnl_key, years_between(subset)),
                            "train": metrics(train, r_key, pnl_key, years_between(train)),
                            "test": metrics(test, r_key, pnl_key, years_between(test)),
                        })
            print(f"[{asset}] bins={bins} source={source} ok", flush=True)

    # selection on TRAIN only, realistic costs only
    drafts = [r for r in results if r["costs"] == "on" and (r["train"]["trades"] or 0) >= MIN_TRAIN_TRADES]
    selected = {}
    for asset in asset_names:
        pool = [r for r in drafts if r["asset"] == asset and r["train"]["expectancy_r"] is not None]
        if not pool:
            selected[asset] = None
            continue
        pool.sort(key=lambda r: (r["train"]["expectancy_r"], r["train"]["profit_factor"] or -9), reverse=True)
        best = pool[0]
        neighbours = [r for r in drafts if r["asset"] == asset
                      and sum((r[k] != best[k]) for k in ("bins", "target_r", "source", "direction")) == 1]
        positive_neighbours = sum(1 for r in neighbours if (r["train"]["expectancy_r"] or 0) > 0)
        best = dict(best)
        best["neighbours"] = len(neighbours)
        best["positive_neighbours"] = positive_neighbours
        best["isolated_noise_flag"] = bool(neighbours) and positive_neighbours / len(neighbours) < 0.30
        best["test_generalized"] = bool((best["test"]["expectancy_r"] or -1) > 0)
        selected[asset] = best

    # main trade CSVs: base config and selected config per asset
    def trades_for(asset: str, conf: dict) -> list[dict]:
        sessions, dates = sessions_by_asset[asset], dates_by_asset[asset]
        channels, _ = build_channels(sessions, dates, conf["bins"], conf["source"])
        trades = simulate(sessions, dates, channels, conf["target_r"])
        if conf["direction"] == "long_only":
            trades = [t for t in trades if t["side"] == "long"]
        return trades

    written = []
    for asset in asset_names:
        for label, conf in (("base", BASE_CONFIG), ("selected", selected.get(asset))):
            if not conf:
                continue
            trades = trades_for(asset, conf)
            path = OUT_DIR / f"trades_{asset}_{label}.csv"
            pd.DataFrame(trades).to_csv(path, index=False)
            written.append(path.name)

    if not args.no_chart:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            for asset in asset_names:
                sel = selected.get(asset)
                if not sel:
                    continue
                trades = trades_for(asset, sel)
                if not trades:
                    continue
                pnl = np.cumsum([t["pnl_net"] for t in trades])
                fig, ax = plt.subplots(figsize=(9, 4))
                ax.plot(pnl, color="#0ecb81", linewidth=1.4)
                ax.axhline(0, color="#555", linewidth=0.8)
                ax.set_title(f"{asset} - Session Volume Profile selecionado (PnL líquido acumulado)")
                ax.set_xlabel("trade")
                ax.set_ylabel("USDT")
                fig.tight_layout()
                fig.savefig(OUT_DIR / f"equity_{asset}_selected.png", dpi=120)
                plt.close(fig)
        except Exception as exc:  # noqa: BLE001 - chart is optional
            print("gráfico não gerado:", exc)

    assumptions = [
        "Long-only: mesmas entradas da versão long+short, filtrando os shorts (mesmo timing de sinal).",
        f"Seleção feita SÓ no treino, apenas entre custos ligados, com >= {MIN_TRAIN_TRADES} trades de treino, por expectância R (desempate por profit factor).",
        "Split 70/30 por data de sessão (cronológico), comum aos dois ativos.",
        "Sem reinvestimento: risco fixo de 1% do capital INICIAL (100 USDT) por trade; o capital acumula PnL.",
        "Profile da 1ª hora fica disponível às 10:30 (4 candles de 15m), e o gatilho só é avaliado depois disso.",
        "Sessão anterior = sessão imediatamente anterior com dados; lacuna > 3 dias é tratada como feriado/dado ausente e a sessão é pulada.",
        "Sessões com menos de 20 candles são descartadas por incompletude.",
        "Mesmo candle com stop e alvo: vale o stop. Gap além do stop executa na abertura (conservador).",
        "Custos = 0,05% de taxa + 0,02% de slippage por lado (0,14% ida e volta), aplicados sobre o nocional de entrada e saída.",
        "Sharpe por trade anualizado pela frequência observada de trades (sqrt(trades/ano)).",
        "BTC via KuCoin spot (BTC/USDT) e SOL via KuCoin Futures (SOL/USDT:USDT), com fallback explícito para Binance/Binance USD-M.",
    ]
    payload = {
        "status": "HISTORICAL_EXPLORATORY_SINGLE_WINDOW",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "window_days": args.days, "timeframe": f"{TF_MINUTES}m", "session_ny": "09:30-16:00",
        "capital_initial": INITIAL_CAPITAL, "risk_pct": RISK_PCT,
        "costs_per_side": COST_PER_SIDE, "split_cutoff": str(cutoff),
        "base_config": BASE_CONFIG, "grid": {"bins": GRID_BINS, "target_r": GRID_TARGET_R,
                                            "source": GRID_SOURCE, "direction": GRID_DIRECTION,
                                            "costs": GRID_COSTS},
        "data_audit": audits, "assumptions": assumptions,
        "configs": results, "selected_by_asset": selected,
        "trade_csvs": written,
    }
    (OUT_DIR / "results.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    write_report(payload)
    if not args.keep_cache:
        for path in CACHE_DIR.glob("*.csv"):
            path.unlink()
        print("cache CSV removido (use --keep-cache para manter).")
    print("entregáveis em", OUT_DIR)
    return 0


def write_report(payload: dict) -> None:
    lines = ["# Session Volume Profile - backtest", ""]
    lines += [f"Gerado: {payload['generated_utc']} | {payload['window_days']}d | {payload['timeframe']} | sessão {payload['session_ny']} NY",
              f"Capital inicial: {payload['capital_initial']:.0f} USDT | risco 1%/trade | custos {payload['costs_per_side']*100:.3f}% por lado",
              f"Corte treino/teste (70/30): {payload['split_cutoff']}", ""]
    lines += ["## Auditoria de dados", ""]
    lines += ["| Ativo | Exchange | Símbolo | Linhas | Início | Fim | Sessões completas | Incompletas puladas |",
              "|---|---|---|---:|---|---|---:|---:|"]
    for asset, a in payload["data_audit"].items():
        lines.append(f"| {asset} | {a['source']['exchange']} | {a['source']['symbol']} | {a['rows']} | {a['start'][:16]} | {a['end'][:16]} | {a['sessions_complete']} | {a['sessions_incomplete_skipped']} |")
    lines += ["", "## Configuração base (24 bins, 2R, sessão anterior, long+short, com custos)", ""]
    lines += ["| Ativo | Período | Trades | Acerto | Payoff | Exp. R | PF | Retorno | Max DD | Sharpe | Maior seq. perdas |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for asset in payload["data_audit"]:
        row = next((r for r in payload["configs"] if r["asset"] == asset and all(r[k] == payload["base_config"][k] for k in payload["base_config"])), None)
        if not row:
            continue
        for label, key in (("completo", "full"), ("treino", "train"), ("teste", "test")):
            m = row[key]
            lines.append(f"| {asset} | {label} | {m['trades']} | {m['win_rate_pct']} | {m['payoff']} | {m['expectancy_r']} | {m['profit_factor']} | {m['total_return_pct']}% | {m['max_drawdown_pct']}% | {m['sharpe']} | {m['max_losing_streak']} |")
    lines += ["", "## Melhor configuração no treino (selecionada sem ver o teste)", ""]
    lines += ["| Ativo | Params | Treino n | Treino ExpR | Teste n | Teste ExpR | Teste retorno | Teste DD | Vizinhança + | Sinal", "|---|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for asset, sel in payload["selected_by_asset"].items():
        if not sel:
            lines.append(f"| {asset} | nenhuma | - | - | - | - | - | - | - | - |")
            continue
        params = f"bins={sel['bins']}, {sel['target_r']}R, {sel['source']}, {sel['direction']}"
        flag = "RUIDO ISOLADO" if sel["isolated_noise_flag"] else ("generalizou" if sel["test_generalized"] else "nao generalizou no teste")
        lines.append(f"| {asset} | {params} | {sel['train']['trades']} | {sel['train']['expectancy_r']} | {sel['test']['trades']} | {sel['test']['expectancy_r']} | {sel['test']['total_return_pct']}% | {sel['test']['max_drawdown_pct']}% | {sel['positive_neighbours']}/{sel['neighbours']} | {flag} |")
    lines += ["", "## Top 10 no treino por ativo (com o teste correspondente)", ""]
    for asset in payload["data_audit"]:
        pool = [r for r in payload["configs"] if r["asset"] == asset and r["costs"] == "on" and (r["train"]["trades"] or 0) >= MIN_TRAIN_TRADES]
        pool.sort(key=lambda r: (r["train"]["expectancy_r"] or -9, r["train"]["profit_factor"] or -9), reverse=True)
        lines += [f"### {asset}", "", "| bins | alvo | fonte | direção | treino n | treino ExpR | teste n | teste ExpR | teste PF |",
                  "|---:|---:|---|---|---:|---:|---:|---:|---:|"]
        for r in pool[:10]:
            lines.append(f"| {r['bins']} | {r['target_r']}R | {r['source']} | {r['direction']} | {r['train']['trades']} | {r['train']['expectancy_r']} | {r['test']['trades']} | {r['test']['expectancy_r']} | {r['test']['profit_factor']} |")
        lines.append("")
    lines += ["## Custos: com vs sem", ""]
    lines += ["| Ativo | bins | alvo | fonte | direção | ExpR com custos | ExpR sem custos |", "|---|---:|---:|---|---|---:|---:|"]
    for asset in payload["data_audit"]:
        for bins in GRID_BINS:
            for target in GRID_TARGET_R:
                on = next((r for r in payload["configs"] if r["asset"] == asset and r["bins"] == bins and r["target_r"] == target and r["source"] == "prev_session" and r["direction"] == "both" and r["costs"] == "on"), None)
                off = next((r for r in payload["configs"] if r["asset"] == asset and r["bins"] == bins and r["target_r"] == target and r["source"] == "prev_session" and r["direction"] == "both" and r["costs"] == "off"), None)
                if on and off:
                    lines.append(f"| {asset} | {bins} | {target}R | prev | both | {on['full']['expectancy_r']} | {off['full']['expectancy_r']} |")
    lines += ["", "## Suposições registradas", ""] + [f"- {a}" for a in payload["assumptions"]]
    lines += ["", "## Leitura", "",
              "- 12 meses de 15m e ~365 sessões: o teste (30%) tem ~100 sessões por ativo, ainda ruído alto.",
              "- Qualquer configuração que só funcione isoladamente (vizinhança negativa) ou que não sobreviva ao teste deve ser tratada como ruído.",
              "- O grid é exploratório: 192 configurações com seleção no treino inflam o melhor resultado; o teste é o número que importa.",
              "- Não há promoção: validação prospectiva seria o passo seguinte."]
    (OUT_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
