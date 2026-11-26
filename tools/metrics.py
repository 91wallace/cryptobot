"""Performance metrics and HTML tear sheets powered by QuantStats."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd
import quantstats as qs


def load_returns_from_bot_db(db_path: str = "data/bot.db") -> pd.Series:
    """Load realized trade returns from the project's SQLite database if available."""
    path = Path(db_path)
    if not path.exists():
        return pd.Series(dtype="float64")

    conn = sqlite3.connect(str(path))
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "ordens" not in tables:
            return pd.Series(dtype="float64")

        cols = {row[1] for row in conn.execute("PRAGMA table_info(ordens)").fetchall()}
        if not {"ts", "bruto"}.issubset(cols):
            return pd.Series(dtype="float64")

        df = pd.read_sql_query(
            "SELECT ts, bruto FROM ordens WHERE bruto IS NOT NULL AND bruto != 0 ORDER BY id ASC",
            conn,
        )
        if df.empty:
            return pd.Series(dtype="float64")

        df["ts"] = pd.to_datetime(df["ts"], errors="coerce", utc=True)
        df = df.dropna(subset=["ts"])
        if df.empty:
            return pd.Series(dtype="float64")

        daily_pnl = df.groupby(df["ts"].dt.date)["bruto"].sum()
        daily_pnl.index = pd.to_datetime(daily_pnl.index)
        # Normaliza sobre capital base estimado (100 USDT se nao houver saldo inicial)
        base_capital = 100.0
        returns = (daily_pnl / base_capital).astype("float64")
        returns.name = "CryptoBot"
        return returns
    finally:
        conn.close()


def _safe_float(val: Any) -> float | None:
    try:
        f = float(val)
        return None if (np.isnan(f) or np.isinf(f)) else round(f, 6)
    except Exception:
        return None


def compute_metrics(returns: pd.Series) -> Dict[str, Any]:
    """Compute core QuantStats risk/return metrics from a return series."""
    clean = returns.dropna().astype("float64")
    if len(clean) < 2:
        raise ValueError("Necessario pelo menos 2 periodos de retorno para calcular metricas QuantStats.")

    return {
        "periods": int(len(clean)),
        "cumulative_return_pct": _safe_float(qs.stats.comp(clean) * 100.0),
        "sharpe": _safe_float(qs.stats.sharpe(clean)),
        "sortino": _safe_float(qs.stats.sortino(clean)),
        "calmar": _safe_float(qs.stats.calmar(clean)),
        "max_drawdown_pct": _safe_float(qs.stats.max_drawdown(clean) * 100.0),
        "win_rate_pct": _safe_float(qs.stats.win_rate(clean) * 100.0),
        "profit_factor": _safe_float(qs.stats.profit_factor(clean)),
        "var_95_pct": _safe_float(qs.stats.value_at_risk(clean) * 100.0),
        "cvar_95_pct": _safe_float(qs.stats.conditional_value_at_risk(clean) * 100.0),
    }


def generate_html_report(
    returns: pd.Series,
    output_path: str = "logs/quantstats_report.html",
    title: str = "CryptoBot Performance",
) -> str:
    """Generate a QuantStats HTML tear sheet and return the saved file path."""
    clean = returns.dropna().astype("float64")
    if len(clean) < 2:
        raise ValueError("Necessario pelo menos 2 periodos de retorno para gerar relatorio HTML.")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    qs.reports.html(clean, output=str(out), title=title)
    return str(out)
