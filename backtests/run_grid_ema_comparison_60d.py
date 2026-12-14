"""60-day comparative backtest: Original Grid Expert vs 6 KISS EMA directional configs (1h/4h)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from rich.console import Console
from rich.table import Table

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.grid_expert import (
    analyze_grid_regime,
    compute_ema_direction_series,
    design_grid_plan,
)
from tools.market import fetch_ohlcv_paginated
from tools.metrics import compute_metrics

CACHE_DIR = ROOT_DIR / "data" / "backtest_cache"
console = Console(width=180)


def load_or_fetch_tf(symbol: str, timeframe: str, days: int, cache_name: str) -> pd.DataFrame:
    """Load cached OHLCV or fetch paginated history from KuCoin Futures (Binance fallback)."""
    cache_path = CACHE_DIR / cache_name
    tf_minutes = {"15m": 15, "1h": 60, "4h": 240}[timeframe]
    expected_bars = (days * 1440) // tf_minutes

    if cache_path.exists():
        df = pd.read_csv(cache_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp", drop=False).sort_index()
        if len(df) >= expected_bars * 0.85:
            return df

    df = fetch_ohlcv_paginated(symbol=symbol, timeframe=timeframe, days=days, exchange_id="kucoinfutures")
    if len(df) < expected_bars * 0.6:
        df = fetch_ohlcv_paginated(symbol=symbol, timeframe=timeframe, days=days, exchange_id="binanceusdm")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(cache_path, index=False)
    return df


def align_htf_signal_to_ltf(ltf_df: pd.DataFrame, htf_signal: pd.Series) -> List[str]:
    """Align closed HTF EMA direction series to 15m timestamps strictly without look-ahead."""
    ltf_ts = pd.DataFrame({"ts": pd.to_datetime(ltf_df["timestamp"], utc=True)}).sort_values("ts")
    htf_df_sig = pd.DataFrame({"ts": htf_signal.index, "sig": htf_signal.values}).sort_values("ts")
    merged = pd.merge_asof(ltf_ts, htf_df_sig, on="ts", direction="backward")
    return [str(x) if pd.notna(x) else "STANDBY" for x in merged["sig"]]


def _close_slots_directional(
    direction: str,
    holdings_qty: List[float],
    entry_prices: List[float],
    exit_price: float,
    taker_fee: float,
    slippage: float,
) -> tuple[float, float]:
    """Liquidate open Long or Short slots at exit_price with taker_fee + slippage."""
    pnl_delta = 0.0
    fees = 0.0
    exec_price = exit_price * (1.0 - slippage) if direction == "LONG" else exit_price * (1.0 + slippage)

    for i, qty in enumerate(holdings_qty):
        if qty > 0.0:
            if direction == "LONG":
                gross = qty * (exec_price - entry_prices[i])
            else:
                gross = qty * (entry_prices[i] - exec_price)
            fee = qty * exec_price * taker_fee
            pnl_delta += gross - fee
            fees += fee
            holdings_qty[i] = 0.0
            entry_prices[i] = 0.0
    return pnl_delta, fees


def run_directional_grid_backtest(
    df: pd.DataFrame,
    name: str,
    signal_series: Optional[List[str]] = None,
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    range_atr_mult: float = 4.0,
    step_atr_mult: float = 0.6,
    maker_fee: float = 0.0002,
    taker_fee: float = 0.0006,
    slippage: float = 0.0001,
    warmup: int = 200,
    cooldown_bars: int = 4,
) -> Dict[str, Any]:
    """Run zero-lookahead 60-day Grid backtest (Original Long-only or KISS EMA Long/Short)."""
    realized_pnl = 0.0
    fees_paid = 0.0
    long_cycles = 0
    short_cycles = 0
    stop_outs = 0
    direction_flips = 0
    active_bars = 0
    cooldown = 0

    active_plan: Optional[Dict[str, Any]] = None
    active_dir: Optional[str] = None
    last_grid_dir: Optional[str] = None
    draining = False
    holdings_qty: List[float] = []
    entry_prices: List[float] = []
    notional_per_slot = 0.0
    prev_close = float(df["close"].iloc[warmup - 1])
    equity_points: List[tuple[pd.Timestamp, float]] = []

    for idx in range(warmup, len(df)):
        row = df.iloc[idx]
        ts = pd.Timestamp(row["timestamp"])
        low = float(row["low"])
        high = float(row["high"])
        close = float(row["close"])

        desired_dir = signal_series[idx] if signal_series is not None else "ORIGINAL"

        # Controle de inversao: interrompe novas entradas e drena posicoes antes de inverter
        if active_plan is not None and signal_series is not None:
            if desired_dir != active_dir:
                draining = True

        # Abertura de nova grade quando inativo
        if active_plan is None:
            if cooldown > 0:
                cooldown -= 1
            else:
                hist = df.iloc[max(0, idx - warmup) : idx]
                current_eq = max(10.0, capital_usdt + realized_pnl)
                open_dir: Optional[str] = None

                if signal_series is None:
                    reg = analyze_grid_regime(hist)
                    if reg["decision"] == "FAVORAVEL":
                        open_dir = "LONG"
                elif desired_dir in ("LONG", "SHORT"):
                    open_dir = desired_dir

                if open_dir is not None:
                    plan = design_grid_plan(
                        hist,
                        capital_usdt=current_eq,
                        leverage=leverage,
                        mode="auto",
                        maker_fee=maker_fee,
                        taker_fee=taker_fee,
                        slippage=slippage,
                        range_atr_mult=range_atr_mult,
                        step_atr_mult=step_atr_mult,
                    )
                    if last_grid_dir is not None and last_grid_dir != open_dir:
                        direction_flips += 1
                    active_plan = plan
                    active_dir = open_dir
                    last_grid_dir = open_dir
                    draining = False
                    slots = plan["num_levels"] - 1
                    holdings_qty = [0.0] * slots
                    entry_prices = [0.0] * slots
                    notional_per_slot = plan["notional_per_grid_usdt"]

        # Processamento da grade ativa
        if active_plan is not None and active_dir is not None:
            active_bars += 1
            levels = active_plan["levels"]
            slots = len(levels) - 1
            stop_low = active_plan["hard_stop_low"]
            stop_high = active_plan["hard_stop_high"]

            if low <= stop_low:
                pnl_d, f_d = _close_slots_directional(active_dir, holdings_qty, entry_prices, stop_low, taker_fee, slippage)
                realized_pnl += pnl_d
                fees_paid += f_d
                stop_outs += 1
                active_plan = None
                active_dir = None
                draining = False
                cooldown = cooldown_bars
            elif high >= stop_high:
                pnl_d, f_d = _close_slots_directional(active_dir, holdings_qty, entry_prices, stop_high, taker_fee, slippage)
                realized_pnl += pnl_d
                fees_paid += f_d
                stop_outs += 1
                active_plan = None
                active_dir = None
                draining = False
                cooldown = cooldown_bars
            else:
                for i in range(slots):
                    lvl_low = levels[i]
                    lvl_high = levels[i + 1]

                    if active_dir == "LONG":
                        if not draining and holdings_qty[i] == 0.0 and low <= lvl_low <= max(prev_close, high):
                            holdings_qty[i] = notional_per_slot / lvl_low
                            entry_prices[i] = lvl_low
                            fee = notional_per_slot * maker_fee
                            realized_pnl -= fee
                            fees_paid += fee
                        if holdings_qty[i] > 0.0 and high >= lvl_high:
                            gross = holdings_qty[i] * (lvl_high - entry_prices[i])
                            fee = (holdings_qty[i] * lvl_high) * maker_fee
                            realized_pnl += gross - fee
                            fees_paid += fee
                            holdings_qty[i] = 0.0
                            entry_prices[i] = 0.0
                            long_cycles += 1
                    else:  # SHORT Grid: abre short em lvl_high, fecha lucro em lvl_low
                        if not draining and holdings_qty[i] == 0.0 and min(prev_close, low) <= lvl_high <= high:
                            holdings_qty[i] = notional_per_slot / lvl_high
                            entry_prices[i] = lvl_high
                            fee = notional_per_slot * maker_fee
                            realized_pnl -= fee
                            fees_paid += fee
                        if holdings_qty[i] > 0.0 and low <= lvl_low:
                            gross = holdings_qty[i] * (entry_prices[i] - lvl_low)
                            fee = (holdings_qty[i] * lvl_low) * maker_fee
                            realized_pnl += gross - fee
                            fees_paid += fee
                            holdings_qty[i] = 0.0
                            entry_prices[i] = 0.0
                            short_cycles += 1

                # Se em drenagem e zerou todas as posicoes abertas, encerra grade para liberar inversao
                if draining and all(q == 0.0 for q in holdings_qty):
                    active_plan = None
                    active_dir = None
                    draining = False
                    cooldown = 0

                # No modo original, mantem o exit por degradacao severa do regime
                if signal_series is None and active_plan is not None and ((idx - warmup) % 16 == 0):
                    hist = df.iloc[max(0, idx - warmup) : idx + 1]
                    reg_now = analyze_grid_regime(hist)
                    if reg_now["decision"] == "DESFAVORAVEL" and reg_now["adx_14"] > 30.0 and reg_now["hurst"] > 0.56:
                        pnl_d, f_d = _close_slots_directional("LONG", holdings_qty, entry_prices, close, taker_fee, slippage)
                        realized_pnl += pnl_d
                        fees_paid += f_d
                        active_plan = None
                        active_dir = None
                        cooldown = cooldown_bars

        unrealized = 0.0
        if active_plan is not None and active_dir is not None:
            for i, qty in enumerate(holdings_qty):
                if qty > 0.0:
                    unrealized += qty * (close - entry_prices[i]) if active_dir == "LONG" else qty * (entry_prices[i] - close)
        equity_points.append((ts, capital_usdt + realized_pnl + unrealized))
        prev_close = close

    eq_series = pd.Series(
        [v for _, v in equity_points],
        index=pd.DatetimeIndex([t for t, _ in equity_points]),
    )
    daily_rets = eq_series.resample("1D").last().dropna().pct_change().dropna()
    qs_metrics = compute_metrics(daily_rets) if len(daily_rets) >= 2 else {"sharpe": None, "sortino": None}

    peaks = eq_series.cummax()
    max_dd_pct = float(((eq_series - peaks) / peaks).min() * 100.0)
    final_equity = float(eq_series.iloc[-1])
    net_pnl = final_equity - capital_usdt
    total_bars = len(df) - warmup

    return {
        "scenario": name,
        "net_return_pct": round((net_pnl / capital_usdt) * 100.0, 2),
        "net_pnl_usdt": round(net_pnl, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "sharpe": qs_metrics.get("sharpe"),
        "sortino": qs_metrics.get("sortino"),
        "fees_paid_usdt": round(fees_paid, 2),
        "stop_outs": stop_outs,
        "direction_flips": direction_flips,
        "exposure_pct": round((active_bars / total_bars) * 100.0, 1),
        "cycles_total": long_cycles + short_cycles,
        "long_cycles": long_cycles,
        "short_cycles": short_cycles,
    }


def main() -> None:
    df_15m = load_or_fetch_tf("SOL/USDT:USDT", "15m", 60, "SOLUSDT_15m_60d.csv")
    df_1h = load_or_fetch_tf("SOL/USDT:USDT", "1h", 105, "SOLUSDT_1h_105d.csv")
    df_4h = load_or_fetch_tf("SOL/USDT:USDT", "4h", 105, "SOLUSDT_4h_105d.csv")

    warmup = 200
    buy_hold_pct = ((float(df_15m["close"].iloc[-1]) / float(df_15m["close"].iloc[warmup])) - 1.0) * 100.0

    ema_configs = [
        ("2. EMA 50  (1h)", df_1h, 50, 60),
        ("3. EMA 100 (1h)", df_1h, 100, 60),
        ("4. EMA 200 (1h)", df_1h, 200, 60),
        ("5. EMA 50  (4h)", df_4h, 50, 240),
        ("6. EMA 100 (4h)", df_4h, 100, 240),
        ("7. EMA 200 (4h)", df_4h, 200, 240),
    ]

    results = [run_directional_grid_backtest(df_15m, name="1. Grid Expert Original (Long-only)", signal_series=None, warmup=warmup)]

    for label, htf_df, period, tf_min in ema_configs:
        htf_sig = compute_ema_direction_series(htf_df, period=period, tf_minutes=tf_min)
        aligned_sig = align_htf_signal_to_ltf(df_15m, htf_sig)
        results.append(run_directional_grid_backtest(df_15m, name=label, signal_series=aligned_sig, warmup=warmup))

    table = Table(title=f"Comparativo 60 Dias (SOL/USDT:USDT 15m | Capital 100 USDT @ 3x | Buy & Hold: {buy_hold_pct:+.2f}%)")
    table.add_column("Cenario", style="bold cyan")
    table.add_column("Retorno %", justify="right")
    table.add_column("PnL (USDT)", justify="right")
    table.add_column("Max DD %", justify="right")
    table.add_column("Sharpe", justify="right")
    table.add_column("Sortino", justify="right")
    table.add_column("Taxas", justify="right")
    table.add_column("Stops", justify="right")
    table.add_column("Inversoes", justify="right")
    table.add_column("Exposicao %", justify="right")
    table.add_column("Ciclos (L/S)", justify="right")

    for r in results:
        ret_color = "green" if r["net_return_pct"] >= 0 else "red"
        table.add_row(
            r["scenario"],
            f"[{ret_color}]{r['net_return_pct']:+.2f}%[/{ret_color}]",
            f"{r['net_pnl_usdt']:+.2f}",
            f"{r['max_drawdown_pct']:.2f}%",
            f"{r['sharpe']:.2f}" if r["sharpe"] is not None else "-",
            f"{r['sortino']:.2f}" if r["sortino"] is not None else "-",
            f"{r['fees_paid_usdt']:.2f}",
            str(r["stop_outs"]),
            str(r["direction_flips"]),
            f"{r['exposure_pct']:.1f}%",
            f"{r['cycles_total']} ({r['long_cycles']}/{r['short_cycles']})",
        )

    console.print(table)


if __name__ == "__main__":
    main()
