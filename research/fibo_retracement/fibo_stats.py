"""Statistics for the Fibonacci study: weekly-block bootstrap, Holm-Bonferroni,
performance metrics and the Go/No-Go gates.

The bootstrap resamples *calendar weeks* (Monday 00:00 to Sunday 23:59 UTC) and
always uses the same week draws for every pair / level / target, so that the
cross-variant comparison stays paired.  Trades are never resampled by index.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from fibo_spec import (
    ALPHA,
    BOOTSTRAP_B,
    BOOTSTRAP_SEED,
    CAPITAL_USDT,
    G1_MIN_TRADES_BASKET,
    G1_MIN_TRADES_BLOCK,
    G1_MIN_TRADES_PAIR,
    G3_MIN_E,
    G8_MAX_AMBIGUOUS,
    G8_MAX_DD,
    G8_MIN_CALMAR,
    G8_MIN_PF,
    G9_MAX_MISSING_PCT,
    G9_MIN_FUNDING_COVERAGE,
    HOLM_M,
    LEVEL_NEIGHBOURS,
    N_TIME_BLOCKS,
    PEAK_HOLM_M,
    POWER_SE_THRESHOLD,
)

WEEK_MS = 7 * 24 * 60 * 60 * 1000
DAY_MS = 24 * 60 * 60 * 1000


# ---------------------------------------------------------------------------
# Calendar weeks
# ---------------------------------------------------------------------------
def week_start_ms(ts_ms: int) -> int:
    """Monday 00:00 UTC of the week containing ``ts_ms``.

    The Unix epoch (1970-01-01) is a Thursday, so its week starts 3 days
    earlier; pure integer arithmetic avoids per-trade timestamp objects.
    """
    ts = int(ts_ms)
    return ts - ((ts + 3 * DAY_MS) % WEEK_MS)


def week_index(ts_ms: int, first_week_ms: int) -> int:
    return int((week_start_ms(ts_ms) - first_week_ms) // WEEK_MS)


@dataclass
class WeeklyBootstrap:
    """Paired weekly bootstrap shared by every variant of the study."""

    first_week_ms: int
    n_weeks: int
    draws: np.ndarray            # (B, W) week indices
    seed: int = BOOTSTRAP_SEED

    @classmethod
    def build(
        cls,
        start_ms: int,
        end_ms: int,
        B: int = BOOTSTRAP_B,
        seed: int = BOOTSTRAP_SEED,
    ) -> "WeeklyBootstrap":
        first = week_start_ms(start_ms)
        last = week_start_ms(end_ms)
        n_weeks = int((last - first) // WEEK_MS) + 1
        rng = np.random.default_rng(seed)
        draws = rng.integers(0, n_weeks, size=(int(B), n_weeks), dtype=np.int64)
        return cls(first_week_ms=first, n_weeks=n_weeks, draws=draws, seed=seed)

    def per_week(self, frame: pd.DataFrame, column: str = "R_net") -> Tuple[np.ndarray, np.ndarray]:
        """Sum and count of ``column`` per calendar week."""
        sums = np.zeros(self.n_weeks, dtype=np.float64)
        counts = np.zeros(self.n_weeks, dtype=np.float64)
        if frame is None or len(frame) == 0:
            return sums, counts
        ts = frame["signal_confirm_ts"].to_numpy(dtype=np.int64)
        weeks = (ts - self.first_week_ms) // WEEK_MS
        ok = (weeks >= 0) & (weeks < self.n_weeks)
        np.add.at(sums, weeks[ok], frame[column].to_numpy(dtype=np.float64)[ok])
        np.add.at(counts, weeks[ok], 1.0)
        return sums, counts

    def estimates(self, sums: np.ndarray, counts: np.ndarray) -> np.ndarray:
        """Bootstrap distribution of E* = sum(R)/sum(n)."""
        num = sums[self.draws].sum(axis=1)
        den = counts[self.draws].sum(axis=1)
        out = np.zeros_like(num, dtype=np.float64)
        np.divide(num, den, out=out, where=den > 0)
        return out

    def stats(self, sums: np.ndarray, counts: np.ndarray) -> Dict[str, float]:
        est = self.estimates(sums, counts)
        observed_n = float(np.sum(counts))
        observed = float(np.sum(sums) / observed_n) if observed_n else float("nan")
        p_raw = (1.0 + float(np.sum(est <= 0.0))) / (len(est) + 1.0)
        return {
            "E": observed,
            "boot_mean": float(np.mean(est)),
            "SE": float(np.std(est, ddof=1)),
            "ci_low": float(np.percentile(est, 2.5)),
            "ci_high": float(np.percentile(est, 97.5)),
            "p_raw": p_raw,
        }

    def diff_stats(self, sums_a: np.ndarray, counts_a: np.ndarray,
                   sums_neigh: Sequence[np.ndarray], counts_neigh: Sequence[np.ndarray]) -> Dict[str, float]:
        """Bootstrap for D = E_a - mean(E_neighbours)."""
        est_a = self.estimates(sums_a, counts_a)
        neigh = [self.estimates(s, c) for s, c in zip(sums_neigh, counts_neigh)]
        est_d = est_a - np.mean(np.vstack(neigh), axis=0)
        n_a = float(np.sum(counts_a))
        e_a = float(np.sum(sums_a) / n_a) if n_a else float("nan")
        e_neigh = []
        for s, c in zip(sums_neigh, counts_neigh):
            n = float(np.sum(c))
            e_neigh.append(float(np.sum(s) / n) if n else float("nan"))
        observed = e_a - float(np.mean(e_neigh)) if np.isfinite(e_a) else float("nan")
        p_raw = (1.0 + float(np.sum(est_d <= 0.0))) / (len(est_d) + 1.0)
        return {
            "D": observed,
            "D_boot_mean": float(np.mean(est_d)),
            "D_SE": float(np.std(est_d, ddof=1)),
            "D_ci_low": float(np.percentile(est_d, 2.5)),
            "D_ci_high": float(np.percentile(est_d, 97.5)),
            "D_p_raw": p_raw,
        }


# ---------------------------------------------------------------------------
# Holm-Bonferroni
# ---------------------------------------------------------------------------
def holm_bonferroni(pvals: Dict[str, float], m: Optional[int] = None) -> Dict[str, float]:
    """Holm-adjusted p-values.

    ``p_adj[i] = max_{j<=i} min(1, (m - j + 1) * p_(j))`` with ``p_(j)`` sorted
    ascending.  ``m`` defaults to the number of tests.
    """
    items = [(k, float(v)) for k, v in pvals.items() if v is not None and np.isfinite(v)]
    if not items:
        return {}
    items.sort(key=lambda kv: kv[1])
    m_eff = int(m) if m is not None else len(items)
    m_eff = max(m_eff, len(items))
    out: Dict[str, float] = {}
    running = 0.0
    for i, (name, p) in enumerate(items, start=1):
        adj = min(1.0, (m_eff - i + 1) * p)
        running = max(running, adj)
        out[name] = running
    return out


# ---------------------------------------------------------------------------
# Performance metrics
# ---------------------------------------------------------------------------
def _daily_returns(frame: pd.DataFrame) -> pd.Series:
    if frame is None or len(frame) == 0:
        return pd.Series(dtype=float)
    tmp = frame[["exit_ts", "net_pnl"]].copy()
    tmp["day"] = (tmp["exit_ts"] // DAY_MS) * DAY_MS
    daily = tmp.groupby("day")["net_pnl"].sum().sort_index()
    full = pd.Series(
        0.0, index=np.arange(int(daily.index.min()), int(daily.index.max()) + DAY_MS, DAY_MS)
    )
    full.loc[daily.index] = daily.to_numpy()
    return full / CAPITAL_USDT


def _max_drawdown_pct(frame: pd.DataFrame) -> float:
    if frame is None or len(frame) == 0:
        return 0.0
    ordered = frame.sort_values(["exit_ts", "entry_ts"], kind="mergesort")
    equity = CAPITAL_USDT + np.cumsum(ordered["net_pnl"].to_numpy(dtype=float))
    peak = np.maximum.accumulate(np.concatenate([[CAPITAL_USDT], equity]))[1:]
    dd = (peak - equity) / CAPITAL_USDT
    return float(np.max(dd)) if len(dd) else 0.0


def _sharpe_daily(frame: pd.DataFrame) -> float:
    rets = _daily_returns(frame)
    if len(rets) < 2 or rets.std(ddof=1) == 0:
        return float("nan")
    return float(rets.mean() / rets.std(ddof=1) * math.sqrt(365.0))


def _calmar(frame: pd.DataFrame) -> float:
    rets = _daily_returns(frame)
    dd = _max_drawdown_pct(frame)
    if len(rets) == 0 or dd <= 0:
        return float("nan")
    ann = float(rets.mean() * 365.0)
    return ann / dd


def trade_metrics(frame: pd.DataFrame) -> Dict[str, float]:
    """Per-variant metrics computed on the trade set (R-based + 10k base)."""
    n = int(len(frame)) if frame is not None else 0
    if n == 0:
        return {
            "n_trades": 0, "win_rate": float("nan"), "payoff": float("nan"),
            "E_gross": float("nan"), "E_net": float("nan"), "PF": float("nan"),
            "return_pct": 0.0, "max_dd_pct": 0.0, "sharpe": float("nan"),
            "calmar": float("nan"), "avg_win_R": float("nan"), "avg_loss_R": float("nan"),
        }
    r_net = frame["R_net"].to_numpy(dtype=float)
    r_gross = frame["R_gross"].to_numpy(dtype=float)
    pnl = frame["net_pnl"].to_numpy(dtype=float)
    wins = r_net[r_net > 0]
    losses = r_net[r_net < 0]
    pos = float(np.sum(pnl[pnl > 0]))
    neg = float(np.abs(np.sum(pnl[pnl < 0])))
    return {
        "n_trades": n,
        "win_rate": float(np.mean(r_net > 0)),
        "payoff": float(np.mean(wins) / abs(np.mean(losses))) if len(wins) and len(losses) else float("nan"),
        "avg_win_R": float(np.mean(wins)) if len(wins) else float("nan"),
        "avg_loss_R": float(np.mean(losses)) if len(losses) else float("nan"),
        "E_gross": float(np.mean(r_gross)),
        "E_net": float(np.mean(r_net)),
        "PF": pos / neg if neg > 0 else float("inf"),
        "return_pct": float(np.sum(pnl) / CAPITAL_USDT * 100.0),
        "max_dd_pct": _max_drawdown_pct(frame) * 100.0,
        "sharpe": _sharpe_daily(frame),
        "calmar": _calmar(frame),
    }


def opportunity_cost(frame: pd.DataFrame, n_valid_signals: int) -> float:
    if not n_valid_signals:
        return float("nan")
    total = float(np.sum(frame["R_net"].to_numpy(dtype=float))) if len(frame) else 0.0
    return total / n_valid_signals


def block_metrics(frame: pd.DataFrame, start_ms: int, end_ms: int, n_blocks: int = N_TIME_BLOCKS) -> List[Dict[str, float]]:
    width = (end_ms - start_ms + 1) / n_blocks
    out: List[Dict[str, float]] = []
    if frame is None or len(frame) == 0:
        for i in range(n_blocks):
            lo = int(start_ms + i * width)
            hi = int(start_ms + (i + 1) * width - 1)
            out.append({"block": i + 1, "start": lo, "end": hi, "n": 0, "E_net": float("nan")})
        return out
    ts = frame["exit_ts"].to_numpy(dtype=np.int64)
    for i in range(n_blocks):
        lo = int(start_ms + i * width)
        hi = int(start_ms + (i + 1) * width - 1)
        mask = (ts >= lo) & (ts <= hi)
        sub = frame.loc[mask, "R_net"].to_numpy(dtype=float)
        out.append({
            "block": i + 1,
            "start": lo,
            "end": hi,
            "n": int(len(sub)),
            "E_net": float(np.mean(sub)) if len(sub) else float("nan"),
        })
    return out


def monotonic_curve(values_by_level: Dict[float, float]) -> Tuple[bool, List[float]]:
    levels = [0.33, 0.382, 0.44, 0.5, 0.57, 0.618, 0.67]
    vals = [values_by_level.get(l, float("nan")) for l in levels]
    diffs = [vals[i + 1] - vals[i] for i in range(len(vals) - 1)]
    finite = [d for d in diffs if np.isfinite(d)]
    if len(finite) < len(diffs):
        return False, diffs
    mono = all(d >= 0 for d in diffs) or all(d <= 0 for d in diffs)
    return bool(mono), diffs


def leave_one_out_E(frame: pd.DataFrame, group_col: str = "pair") -> Dict[str, float]:
    out: Dict[str, float] = {}
    if frame is None or len(frame) == 0:
        return out
    r = frame["R_net"].to_numpy(dtype=float)
    total, n = float(np.sum(r)), len(r)
    for group, sub in frame.groupby(group_col):
        rr = sub["R_net"].to_numpy(dtype=float)
        rest_n = n - len(rr)
        out[str(group)] = float((total - np.sum(rr)) / rest_n) if rest_n > 0 else float("nan")
    return out


def top_winner_removal_E(frame: pd.DataFrame, fraction: float = 0.01) -> float:
    if frame is None or len(frame) == 0:
        return float("nan")
    r = frame["R_net"].to_numpy(dtype=float)
    n_remove = max(1, int(math.ceil(fraction * len(r))))
    order = np.argsort(r)[::-1]
    keep = np.ones(len(r), dtype=bool)
    keep[order[:n_remove]] = False
    if not np.any(keep):
        return float("nan")
    return float(np.mean(r[keep]))


def pair_profit_share(frame: pd.DataFrame) -> float:
    if frame is None or len(frame) == 0:
        return float("nan")
    by_pair = frame.groupby("pair")["net_pnl"].sum()
    total = float(by_pair.sum())
    if total <= 0:
        return float("nan")
    return float(by_pair.max() / total)


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------
def evaluate_gates(
    *,
    timeframe: str,
    m0: Dict[str, float],
    m1: Dict[str, float],
    m2: Dict[str, float],
    pair_metrics: Dict[str, Dict[str, float]],
    blocks: List[Dict[str, float]],
    frame: pd.DataFrame,
    p_raw: float,
    p_adj: float,
    se: float,
    ci_low: float,
    counters: Dict[str, int],
    data_g9_ok: bool,
    touched_funding_coverage: float,
    g4_available: bool = True,
) -> Dict[str, Dict[str, object]]:
    """Evaluate G1-G9 and classify the variant."""

    def gate(name: str, ok: bool, detail: str) -> Dict[str, object]:
        return {"gate": name, "pass": bool(ok), "detail": detail}

    n = int(m0.get("n_trades", 0))
    pair_ns = {p: int(v.get("n_trades", 0)) for p, v in pair_metrics.items()}
    block_ns = [int(b["n"]) for b in blocks]
    g1 = (
        n >= G1_MIN_TRADES_BASKET
        and bool(pair_ns)
        and min(pair_ns.values()) >= G1_MIN_TRADES_PAIR
        and len(block_ns) == N_TIME_BLOCKS
        and min(block_ns) >= G1_MIN_TRADES_BLOCK
    )
    out: Dict[str, Dict[str, object]] = {}
    out["G1"] = gate(
        "G1", g1,
        f"n={n} (>= {G1_MIN_TRADES_BASKET}); min par={min(pair_ns.values()) if pair_ns else 0} "
        f"(>= {G1_MIN_TRADES_PAIR}); min bloco={min(block_ns) if block_ns else 0} (>= {G1_MIN_TRADES_BLOCK})",
    )

    g3 = bool(m0.get("E_net", float("nan")) >= G3_MIN_E and ci_low > 0)
    out["G3"] = gate(
        "G3", g3, f"E={m0.get('E_net', float('nan')):.4f}R (>= {G3_MIN_E}); IC95 low={ci_low:.4f} (> 0)"
    )

    g4 = bool(g4_available and m1.get("E_net", float("nan")) > 0 and m2.get("E_net", float("nan")) > 0)
    out["G4"] = gate(
        "G4", g4,
        f"E(S1)={m1.get('E_net', float('nan')):.4f}R; E(S2)={m2.get('E_net', float('nan')):.4f}R"
        + ("" if g4_available else " (S1/S2 não executados)"),
    )

    n_pos_blocks = sum(1 for b in blocks if np.isfinite(b["E_net"]) and b["E_net"] > 0)
    g5 = n_pos_blocks >= 4
    out["G5"] = gate("G5", g5, f"{n_pos_blocks}/6 blocos com E>0 (>= 4)")

    n_pos_pairs = sum(1 for v in pair_metrics.values() if v.get("E_net", float("nan")) > 0)
    loo = leave_one_out_E(frame)
    min_loo = min(loo.values()) if loo else float("nan")
    g6 = n_pos_pairs >= 4 and len(pair_metrics) == 5 and bool(np.isfinite(min_loo) and min_loo > 0)
    out["G6"] = gate(
        "G6", g6,
        f"{n_pos_pairs}/5 pares E>0 (>= 4); min leave-one-out E={min_loo:.4f}R (> 0)",
    )

    e_trim = top_winner_removal_E(frame)
    share = pair_profit_share(frame)
    g7 = bool(np.isfinite(e_trim) and e_trim > 0 and np.isfinite(share) and share <= 0.5)
    out["G7"] = gate(
        "G7", g7,
        f"E sem top1% winners={e_trim:.4f}R (> 0); maior par={share:.1%} do lucro (<= 50%)",
    )

    ambiguous_pct = (
        (counters.get("fill_stop_same_bar", 0) + counters.get("stop_target_same_bar", 0)) / n if n else 1.0
    )
    g8 = bool(
        m0.get("max_dd_pct", 100.0) <= G8_MAX_DD * 100
        and m0.get("PF", 0.0) >= G8_MIN_PF
        and (m0.get("calmar", 0.0) >= G8_MIN_CALMAR or not np.isfinite(m0.get("calmar", float("nan"))))
        and counters.get("liquidated", 0) == 0
        and ambiguous_pct <= G8_MAX_AMBIGUOUS
    )
    out["G8"] = gate(
        "G8", g8,
        f"maxDD={m0.get('max_dd_pct', float('nan')):.2f}% (<= 20); PF={m0.get('PF', float('nan')):.3f} "
        f"(>= 1.15); Calmar={m0.get('calmar', float('nan')):.3f} (>= 1.0); liq={counters.get('liquidated', 0)} "
        f"(= 0); ambíguos={ambiguous_pct:.2%} (<= 5%)",
    )

    g9 = bool(data_g9_ok and touched_funding_coverage >= G9_MIN_FUNDING_COVERAGE)
    out["G9"] = gate(
        "G9", g9,
        f"dados OK={data_g9_ok}; cobertura funding cortes tocados={touched_funding_coverage:.2%} (>= 99%)",
    )

    # Significance (with the H1 power exception).
    g2 = bool(np.isfinite(p_adj) and p_adj < ALPHA)
    power_exception = (
        timeframe == "H1"
        and not g2
        and bool(np.isfinite(p_raw) and p_raw < ALPHA)
        and bool(g1 and g3 and g4)
        and bool(np.isfinite(se) and se > POWER_SE_THRESHOLD)
    )
    out["G2"] = gate(
        "G2", g2,
        f"p_adj={p_adj:.4g} (< 0.05); p_bruto={p_raw:.4g}; SE={se:.4f}R"
        + ("; EXCEÇÃO DE PODER (H1)" if power_exception else ""),
    )

    out["_meta"] = {
        "power_exception": power_exception,
        "ambig_pct": ambiguous_pct,
        "min_loo": min_loo,
        "pair_share": share,
    }

    required_except_sample = all(out[g]["pass"] for g in ("G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9"))
    if all(out[g]["pass"] for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9")):
        classification = "Go Bloco 1"
    elif power_exception:
        classification = "Inconclusivo por poder amostral"
    elif not g1 and required_except_sample:
        classification = "Inconclusivo"
    else:
        classification = "No-Go"
    out["_meta"]["classification"] = classification
    return out
