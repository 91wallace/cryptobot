"""Performance metrics and HTML tear sheets powered by QuantStats."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import quantstats as qs

MONTHLY_METRICS_CONTRACT_VERSION = "1.0.0"
AVG_DAYS_PER_MONTH = 365.25 / 12.0  # 30.4375 calendar days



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


def _safe_float(val: Any, decimals: int = 6) -> float | None:
    try:
        f = float(val)
        return None if (np.isnan(f) or np.isinf(f)) else round(f, decimals)
    except Exception:
        return None


def _empty_monthly_metrics(*, annualization_guard_applied: bool = False) -> Dict[str, Any]:
    return {
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "monthly_return_pct": None,
        "compound_monthly_return_pct": None,
        "median_monthly_return_pct": None,
        "monthly_returns_history": [],
        "best_month": None,
        "worst_month": None,
        "profitable_months_pct": None,
        "return_last_30d_pct": None,
        "months_count": 0,
        "profitable_months_count": 0,
        "span_days": 0,
        "annualization_guard_applied": bool(annualization_guard_applied),
    }


def _normalize_returns_series(returns: pd.Series) -> pd.Series:
    """Return clean float64 series indexed by tz-naive UTC DatetimeIndex sorted ascending."""
    if returns is None or len(returns) == 0:
        return pd.Series(dtype="float64")

    s = pd.to_numeric(returns, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna().astype("float64")
    if s.empty:
        return pd.Series(dtype="float64")

    if isinstance(s.index, pd.DatetimeIndex):
        dt_idx = s.index
        if dt_idx.tz is not None:
            dt_idx = dt_idx.tz_convert("UTC").tz_localize(None)
    else:
        dt_idx = pd.to_datetime(s.index, errors="coerce", utc=True)
        valid_mask = ~pd.isna(dt_idx)
        s = s.iloc[valid_mask]
        if s.empty:
            return pd.Series(dtype="float64")
        dt_idx = pd.DatetimeIndex(dt_idx[valid_mask]).tz_localize(None)

    clean = pd.Series(s.to_numpy(dtype=np.float64), index=dt_idx, name=returns.name)
    return clean.sort_index()


def compute_monthly_return_metrics(
    returns: pd.Series,
    min_span_days_for_compound: int = 7,
) -> Dict[str, Any]:
    """Compute standardized additive monthly net percentage return (% a.m.) metrics.

    Single canonical implementation reused across tools, CLI, Quant Lab, and reports.
    """
    clean = _normalize_returns_series(returns)
    if clean.empty:
        return _empty_monthly_metrics(annualization_guard_applied=False)

    span_days = max(1, int((clean.index.max().normalize() - clean.index.min().normalize()).days) + 1)
    periods = clean.index.to_period("M")

    history: List[Dict[str, Any]] = []
    for period, grp in clean.groupby(periods, sort=True):
        factors = np.maximum(0.0, 1.0 + grp.to_numpy(dtype=np.float64))
        month_ret_pct = round(float((np.prod(factors) - 1.0) * 100.0), 4)
        obs_days = int(grp.index.normalize().nunique())
        days_in_month = int(period.days_in_month)
        history.append(
            {
                "month": str(period),
                "return_pct": month_ret_pct,
                "obs_days": obs_days,
                "is_partial": bool(obs_days < days_in_month),
            }
        )

    month_vals = [m["return_pct"] for m in history]
    profitable_count = sum(1 for v in month_vals if v > 0.0)
    months_count = len(history)

    best_entry = max(history, key=lambda m: (m["return_pct"], m["month"]))
    worst_entry = min(history, key=lambda m: (m["return_pct"], m["month"]))

    all_factors = np.maximum(0.0, 1.0 + clean.to_numpy(dtype=np.float64))
    total_factor = float(np.prod(all_factors))

    guard_applied = bool(span_days < int(min_span_days_for_compound))
    if guard_applied:
        compound_monthly_pct: Optional[float] = None
    elif total_factor <= 0.0:
        compound_monthly_pct = -100.0
    else:
        compound_monthly_pct = round(float((total_factor ** (AVG_DAYS_PER_MONTH / span_days) - 1.0) * 100.0), 4)

    cutoff_30d = clean.index.max().normalize() - pd.Timedelta(days=29)
    tail_30d = clean.loc[clean.index >= cutoff_30d]
    tail_factors = np.maximum(0.0, 1.0 + tail_30d.to_numpy(dtype=np.float64))
    return_last_30d_pct = round(float((np.prod(tail_factors) - 1.0) * 100.0), 4)

    return {
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "monthly_return_pct": history[-1]["return_pct"],
        "compound_monthly_return_pct": compound_monthly_pct,
        "median_monthly_return_pct": round(float(np.median(month_vals)), 4),
        "monthly_returns_history": history,
        "best_month": {"month": best_entry["month"], "return_pct": best_entry["return_pct"]},
        "worst_month": {"month": worst_entry["month"], "return_pct": worst_entry["return_pct"]},
        "profitable_months_pct": round(float(profitable_count / months_count * 100.0), 2),
        "return_last_30d_pct": return_last_30d_pct,
        "months_count": months_count,
        "profitable_months_count": profitable_count,
        "span_days": span_days,
        "annualization_guard_applied": guard_applied,
    }


def compute_monthly_return_metrics_from_equity(
    equity_curve: pd.Series,
    min_span_days_for_compound: int = 7,
) -> Dict[str, Any]:
    """Derive daily equity returns cleanly and delegate to `compute_monthly_return_metrics`."""
    if equity_curve is None or len(equity_curve) < 2:
        return _empty_monthly_metrics(annualization_guard_applied=False)

    eq = pd.to_numeric(equity_curve, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna().astype("float64")
    if len(eq) < 2:
        return _empty_monthly_metrics(annualization_guard_applied=False)

    if isinstance(eq.index, pd.DatetimeIndex):
        dt_idx = eq.index
        if dt_idx.tz is not None:
            dt_idx = dt_idx.tz_convert("UTC").tz_localize(None)
        eq = pd.Series(eq.to_numpy(dtype=np.float64), index=dt_idx).sort_index()
    else:
        dt_idx = pd.to_datetime(eq.index, errors="coerce", utc=True)
        valid_mask = ~pd.isna(dt_idx)
        eq = eq.iloc[valid_mask]
        if len(eq) < 2:
            return _empty_monthly_metrics(annualization_guard_applied=False)
        eq = pd.Series(eq.to_numpy(dtype=np.float64), index=pd.DatetimeIndex(dt_idx[valid_mask]).tz_localize(None)).sort_index()

    daily_eq = eq.resample("1D").last().dropna()
    if len(daily_eq) < 2:
        return _empty_monthly_metrics(annualization_guard_applied=False)

    daily_rets = daily_eq.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    return compute_monthly_return_metrics(daily_rets, min_span_days_for_compound=min_span_days_for_compound)


def compute_metrics(returns: pd.Series) -> Dict[str, Any]:
    """Compute core QuantStats risk/return metrics plus additive standardized monthly metrics."""
    clean = returns.dropna().astype("float64")
    if len(clean) < 2:
        raise ValueError("Necessario pelo menos 2 periodos de retorno para calcular metricas QuantStats.")

    monthly = compute_monthly_return_metrics(clean)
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
        "monthly_return_pct": monthly["monthly_return_pct"],
        "compound_monthly_return_pct": monthly["compound_monthly_return_pct"],
        "median_monthly_return_pct": monthly["median_monthly_return_pct"],
        "monthly_returns_history": monthly["monthly_returns_history"],
        "best_month": monthly["best_month"],
        "worst_month": monthly["worst_month"],
        "profitable_months_pct": monthly["profitable_months_pct"],
        "return_last_30d_pct": monthly["return_last_30d_pct"],
        "monthly_metrics": monthly,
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
