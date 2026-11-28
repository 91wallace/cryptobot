"""Walk-forward 60-day (2-month) backtest for Grid Expert strategy on KuCoin Futures."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
from rich.console import Console
from rich.table import Table

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.grid_expert import analyze_grid_regime, design_grid_plan
from tools.market import fetch_ohlcv_paginated
from tools.metrics import compute_metrics

CACHE_FILE = ROOT_DIR / "data" / "backtest_cache" / "SOLUSDT_15m_60d.csv"
console = Console()


def load_60d_data(symbol: str = "SOL/USDT:USDT", timeframe: str = "15m", days: int = 60) -> pd.DataFrame:
    """Load 60 days of 15m OHLCV data from cache or KuCoin Futures (with Binance fallback)."""
    if CACHE_FILE.exists():
        df = pd.read_csv(CACHE_FILE)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp", drop=False).sort_index()
        if len(df) >= days * 96 * 0.85:
            return df

    df = fetch_ohlcv_paginated(symbol=symbol, timeframe=timeframe, days=days, exchange_id="kucoinfutures")
    if len(df) < days * 96 * 0.5:
        df = fetch_ohlcv_paginated(symbol=symbol, timeframe=timeframe, days=days, exchange_id="binanceusdm")

    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(CACHE_FILE, index=False)
    return df


def _close_open_slots(
    holdings_qty: List[float],
    entry_prices: List[float],
    exit_price: float,
    taker_fee: float,
    slippage: float,
) -> tuple[float, float]:
    """Liquidate all open grid slots at exit_price paying taker_fee + slippage."""
    pnl_delta = 0.0
    fees = 0.0
    exec_price = exit_price * (1.0 - slippage)
    for i, qty in enumerate(holdings_qty):
        if qty > 0.0:
            gross = qty * (exec_price - entry_prices[i])
            fee = qty * exec_price * taker_fee
            pnl_delta += gross - fee
            fees += fee
            holdings_qty[i] = 0.0
            entry_prices[i] = 0.0
    return pnl_delta, fees


def run_walkforward_grid(
    df: pd.DataFrame,
    name: str,
    allowed_regimes: Optional[Iterable[str]],
    range_atr_mult: float = 4.0,
    step_atr_mult: float = 0.6,
    regime_exit: bool = True,
    recenter_on_stop: bool = True,
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    maker_fee: float = 0.0002,
    taker_fee: float = 0.0006,
    slippage: float = 0.0001,
    warmup: int = 200,
    cooldown_bars: int = 4,
) -> Dict[str, Any]:
    """Run zero-lookahead walk-forward Grid Expert simulation over OHLCV history."""
    if len(df) <= warmup + 10:
        raise ValueError("Serie insuficiente para warmup + backtest.")

    allowed_set = set(allowed_regimes) if allowed_regimes is not None else None
    realized_pnl = 0.0
    fees_paid = 0.0
    completed_cycles = 0
    buy_fills = 0
    grids_opened = 0
    stop_outs = 0
    regime_exits = 0
    cooldown = 0

    active_plan: Optional[Dict[str, Any]] = None
    holdings_qty: List[float] = []
    entry_prices: List[float] = []
    notional_per_slot = 0.0
    prev_close = float(df["close"].iloc[warmup - 1])

    equity_points: List[tuple[pd.Timestamp, float]] = []
    baseline_locked = False

    for idx in range(warmup, len(df)):
        row = df.iloc[idx]
        ts = pd.Timestamp(row["timestamp"])
        low = float(row["low"])
        high = float(row["high"])
        close = float(row["close"])

        # 1. Abertura de grade (somente usando historico [idx-warmup : idx], zero look-ahead)
        if active_plan is None and not baseline_locked:
            if cooldown > 0:
                cooldown -= 1
            else:
                hist = df.iloc[max(0, idx - warmup) : idx]
                current_eq = max(10.0, capital_usdt + realized_pnl)
                can_open = True
                if allowed_set is not None:
                    reg = analyze_grid_regime(hist)
                    can_open = reg["decision"] in allowed_set

                if can_open:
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
                    active_plan = plan
                    slots = plan["num_levels"] - 1
                    holdings_qty = [0.0] * slots
                    entry_prices = [0.0] * slots
                    notional_per_slot = plan["notional_per_grid_usdt"]
                    grids_opened += 1
                    if not recenter_on_stop:
                        baseline_locked = True

        # 2. Processamento da grade ativa no candle atual
        if active_plan is not None:
            levels = active_plan["levels"]
            slots = len(levels) - 1
            stop_low = active_plan["hard_stop_low"]
            stop_high = active_plan["hard_stop_high"]

            if low <= stop_low:
                pnl_d, f_d = _close_open_slots(holdings_qty, entry_prices, stop_low, taker_fee, slippage)
                realized_pnl += pnl_d
                fees_paid += f_d
                stop_outs += 1
                active_plan = None
                cooldown = cooldown_bars
            elif high >= stop_high:
                pnl_d, f_d = _close_open_slots(holdings_qty, entry_prices, stop_high, taker_fee, slippage)
                realized_pnl += pnl_d
                fees_paid += f_d
                stop_outs += 1
                active_plan = None
                cooldown = cooldown_bars
            else:
                for i in range(slots):
                    buy_lvl = levels[i]
                    sell_lvl = levels[i + 1]
                    if holdings_qty[i] == 0.0 and low <= buy_lvl <= max(prev_close, high):
                        qty = notional_per_slot / buy_lvl
                        fee = notional_per_slot * maker_fee
                        holdings_qty[i] = qty
                        entry_prices[i] = buy_lvl
                        realized_pnl -= fee
                        fees_paid += fee
                        buy_fills += 1

                    if holdings_qty[i] > 0.0 and high >= sell_lvl:
                        gross = holdings_qty[i] * (sell_lvl - entry_prices[i])
                        fee = (holdings_qty[i] * sell_lvl) * maker_fee
                        realized_pnl += gross - fee
                        fees_paid += fee
                        holdings_qty[i] = 0.0
                        entry_prices[i] = 0.0
                        completed_cycles += 1

                # Checagem periodica de regime (a cada 16 candles = 4h)
                if regime_exit and ((idx - warmup) % 16 == 0):
                    hist = df.iloc[max(0, idx - warmup) : idx + 1]
                    reg_now = analyze_grid_regime(hist)
                    if reg_now["decision"] == "DESFAVORAVEL" and reg_now["adx_14"] > 30.0 and reg_now["hurst"] > 0.56:
                        pnl_d, f_d = _close_open_slots(holdings_qty, entry_prices, close, taker_fee, slippage)
                        realized_pnl += pnl_d
                        fees_paid += f_d
                        regime_exits += 1
                        active_plan = None
                        cooldown = cooldown_bars

        unrealized = 0.0
        if active_plan is not None:
            unrealized = sum(
                holdings_qty[i] * (close - entry_prices[i])
                for i in range(len(holdings_qty))
                if holdings_qty[i] > 0.0
            )
        equity_points.append((ts, capital_usdt + realized_pnl + unrealized))
        prev_close = close

    eq_series = pd.Series(
        [v for _, v in equity_points],
        index=pd.DatetimeIndex([t for t, _ in equity_points]),
    )
    daily_eq = eq_series.resample("1D").last().dropna()
    daily_rets = daily_eq.pct_change().dropna()
    qs_metrics = compute_metrics(daily_rets) if len(daily_rets) >= 2 else {"sharpe": None, "sortino": None}

    peaks = eq_series.cummax()
    max_dd_pct = float(((eq_series - peaks) / peaks).min() * 100.0)
    final_equity = float(eq_series.iloc[-1])
    net_pnl = final_equity - capital_usdt

    return {
        "scenario": name,
        "bars": len(df) - warmup,
        "start_ts": str(df["timestamp"].iloc[warmup]),
        "end_ts": str(df["timestamp"].iloc[-1]),
        "final_equity_usdt": round(final_equity, 2),
        "net_pnl_usdt": round(net_pnl, 2),
        "net_return_pct": round((net_pnl / capital_usdt) * 100.0, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "sharpe": qs_metrics.get("sharpe"),
        "sortino": qs_metrics.get("sortino"),
        "grids_opened": grids_opened,
        "buy_fills": buy_fills,
        "completed_cycles": completed_cycles,
        "stop_outs": stop_outs,
        "regime_exits": regime_exits,
        "fees_paid_usdt": round(fees_paid, 2),
    }


def main() -> None:
    df = load_60d_data(symbol="SOL/USDT:USDT", timeframe="15m", days=60)
    warmup = 200
    buy_hold_pct = ((float(df["close"].iloc[-1]) / float(df["close"].iloc[warmup])) - 1.0) * 100.0

    results = [
        run_walkforward_grid(
            df,
            name="1. Grid Expert Conservador (4xATR, FAVORAVEL)",
            allowed_regimes=["FAVORAVEL"],
            range_atr_mult=4.0,
            step_atr_mult=0.6,
            regime_exit=True,
            recenter_on_stop=True,
            warmup=warmup,
        ),
        run_walkforward_grid(
            df,
            name="2. Grid Expert Faixa Ampla (8xATR, FAV/CAUTELA)",
            allowed_regimes=["FAVORAVEL", "CAUTELA"],
            range_atr_mult=8.0,
            step_atr_mult=1.0,
            regime_exit=True,
            recenter_on_stop=True,
            warmup=warmup,
        ),
        run_walkforward_grid(
            df,
            name="3. Baseline Estatico (8xATR, sem filtro)",
            allowed_regimes=None,
            range_atr_mult=8.0,
            step_atr_mult=1.0,
            regime_exit=False,
            recenter_on_stop=False,
            warmup=warmup,
        ),
    ]

    table = Table(title=f"Backtest 60 Dias — SOL/USDT:USDT (15m, {len(df)} velas | Capital 100 USDT @ 3x)")
    table.add_column("Cenario", style="bold cyan")
    table.add_column("Retorno %", justify="right")
    table.add_column("PnL (USDT)", justify="right")
    table.add_column("Max DD %", justify="right")
    table.add_column("Sharpe", justify="right")
    table.add_column("Sortino", justify="right")
    table.add_column("Ciclos", justify="right")
    table.add_column("Stops / RegimeExit", justify="right")
    table.add_column("Taxas (USDT)", justify="right")

    for r in results:
        ret_style = "green" if r["net_return_pct"] >= 0 else "red"
        table.add_row(
            r["scenario"],
            f"[{ret_style}]{r['net_return_pct']:+.2f}%[/{ret_style}]",
            f"{r['net_pnl_usdt']:+.2f}",
            f"{r['max_drawdown_pct']:.2f}%",
            str(r["sharpe"]),
            str(r["sortino"]),
            str(r["completed_cycles"]),
            f"{r['stop_outs']} / {r['regime_exits']}",
            f"{r['fees_paid_usdt']:.2f}",
        )

    console.print(table)
    console.print(
        f"[dim]Periodo avaliado: {results[0]['start_ts']} -> {results[0]['end_ts']} | "
        f"Buy & Hold SOL no periodo: {buy_hold_pct:+.2f}%[/dim]"
    )


if __name__ == "__main__":
    main()
