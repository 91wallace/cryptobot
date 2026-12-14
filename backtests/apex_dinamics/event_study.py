"""Causal HTF macro alignment, multi-TF Event Study, Stationary Bootstrap & FDR controls."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

TF_MINUTES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}

COST_SCENARIOS = {
    "C0_zero": 0.0,
    "C1_maker_maker": 0.04,       # 0.02% + 0.02%, 0 market slippage
    "C2_maker_taker": 0.09,       # 0.02% maker + 0.06% taker + 0.01% exit slip
    "C3_taker_taker": 0.14,       # 2 * (0.06% taker + 0.01% slip)
    "C4_adverse_1.5x": 0.21,      # 1.5 * C3
    "C5_adverse_2.0x": 0.28,      # 2.0 * C3
}


def compute_causal_htf_macro_series(
    df_5m: pd.DataFrame,
    mode: str = "M0_none",
    ema_period: int = 200,
    janela_pivo_htf: int = 4,
) -> List[str]:
    """Compute strictly causal directional bias per bar from COMPLETED HTF candles only."""
    n = len(df_5m)
    if mode == "M0_none" or n == 0:
        return ["BOTH"] * n

    if mode in ("M1_ema200_1h", "M4_htf_structure_1h"):
        rule, tf_min = "1h", 60
    elif mode in ("M2_ema200_4h", "M3_ema200_4h_slope"):
        rule, tf_min = "4h", 240
    else:
        return ["BOTH"] * n

    bars_per_bin = tf_min // 5
    tmp = pd.DataFrame({
        "ts": pd.to_datetime(df_5m["timestamp"], utc=True),
        "open": df_5m["open"].to_numpy(dtype=np.float64),
        "high": df_5m["high"].to_numpy(dtype=np.float64),
        "low": df_5m["low"].to_numpy(dtype=np.float64),
        "close": df_5m["close"].to_numpy(dtype=np.float64),
    }).sort_values("ts")

    tmp["bin"] = tmp["ts"].dt.floor(rule)
    agg = tmp.groupby("bin", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        cnt=("close", "count"),
        last_bar_ts=("ts", "last"),
    )
    agg = agg[agg["cnt"] == bars_per_bin].copy()
    if agg.empty:
        return ["NONE"] * n

    htf_bias: List[str] = []
    closes = agg["close"].to_numpy(dtype=np.float64)
    highs = agg["high"].to_numpy(dtype=np.float64)
    lows = agg["low"].to_numpy(dtype=np.float64)

    if mode in ("M1_ema200_1h", "M2_ema200_4h", "M3_ema200_4h_slope"):
        ema = pd.Series(closes).ewm(span=ema_period, adjust=False, min_periods=ema_period).mean().to_numpy(dtype=np.float64)
        for i in range(len(closes)):
            if np.isnan(ema[i]) or ema[i] <= 0 or (mode == "M3_ema200_4h_slope" and (i < 3 or np.isnan(ema[i - 3]))):
                htf_bias.append("NONE")
                continue
            if mode == "M3_ema200_4h_slope":
                slope = (ema[i] - ema[i - 3]) / ema[i - 3]
                if closes[i] > ema[i] and slope > 0.0:
                    htf_bias.append("LONG_ONLY")
                elif closes[i] < ema[i] and slope < 0.0:
                    htf_bias.append("SHORT_ONLY")
                else:
                    htf_bias.append("NONE")
            else:
                htf_bias.append("LONG_ONLY" if closes[i] > ema[i] else ("SHORT_ONLY" if closes[i] < ema[i] else "NONE"))
    else:
        j = janela_pivo_htf
        win = 2 * j + 1
        m_htf = len(closes)
        if m_htf < win:
            htf_bias = ["NONE"] * m_htf
        else:
            rmax = pd.Series(highs).rolling(win, center=True, min_periods=win).max().to_numpy(dtype=np.float64)
            rmin = pd.Series(lows).rolling(win, center=True, min_periods=win).min().to_numpy(dtype=np.float64)
            c_tops: List[float] = []
            c_bots: List[float] = []
            for t in range(m_htf):
                occ = t - j
                if occ >= j:
                    if highs[occ] == rmax[occ]:
                        c_tops.append(float(highs[occ]))
                    if lows[occ] == rmin[occ]:
                        c_bots.append(float(lows[occ]))
                if len(c_tops) >= 2 and len(c_bots) >= 2:
                    if c_tops[-1] > c_tops[-2] and c_bots[-1] > c_bots[-2]:
                        htf_bias.append("LONG_ONLY")
                    elif c_tops[-1] < c_tops[-2] and c_bots[-1] < c_bots[-2]:
                        htf_bias.append("SHORT_ONLY")
                    else:
                        htf_bias.append("NONE")
                else:
                    htf_bias.append("NONE")

    htf_sig_df = pd.DataFrame({
        "avail_ts": agg["last_bar_ts"].to_numpy(),
        "bias": htf_bias,
    }).sort_values("avail_ts")
    ltf_df = pd.DataFrame({"avail_ts": pd.to_datetime(df_5m["timestamp"], utc=True)}).sort_values("avail_ts")
    merged = pd.merge_asof(ltf_df, htf_sig_df, on="avail_ts", direction="backward")
    return [str(x) if pd.notna(x) else "NONE" for x in merged["bias"]]


def _effective_sample_size(vals: np.ndarray, max_lag: int = 8) -> float:
    """Compute autocorrelation-adjusted effective sample size N_eff for overlapping events."""
    n = len(vals)
    if n < 10 or vals.std(ddof=1) < 1e-12:
        return float(n)
    x = vals - vals.mean()
    denom = float(np.dot(x, x))
    if denom <= 0:
        return float(n)
    acf_sum = 0.0
    for k in range(1, min(max_lag + 1, n // 3)):
        rho = float(np.dot(x[:-k], x[k:]) / denom)
        if rho > 0:
            acf_sum += rho
    return round(max(1.0, n / (1.0 + 2.0 * acf_sum)), 1)


def _block_bootstrap_ci(vals: np.ndarray, n_boot: int = 500, block_size: int = 12, seed: int = 42) -> Dict[str, Optional[float]]:
    if len(vals) < 10:
        return {"mean": float(vals.mean()) if len(vals) else None, "ci95_low": None, "ci95_high": None, "p_mean_gt_0": None, "p_two_sided": None}
    rng = np.random.default_rng(seed)
    n = len(vals)
    b = min(block_size, max(1, n // 4))
    n_blocks = int(np.ceil(n / b))
    starts = rng.integers(0, max(1, n - b + 1), size=(n_boot, n_blocks))
    offsets = np.arange(b)[None, None, :]
    idx = (starts[:, :, None] + offsets).reshape(n_boot, n_blocks * b)[:, :n]
    means = vals[idx].mean(axis=1)
    p_gt = float((means > 0).mean())
    p_two = float(min(1.0, 2.0 * min(p_gt, 1.0 - p_gt)))
    return {
        "mean": round(float(vals.mean()), 4),
        "median": round(float(np.median(vals)), 4),
        "std": round(float(vals.std(ddof=1)), 4),
        "ci95_low": round(float(np.percentile(means, 2.5)), 4),
        "ci95_high": round(float(np.percentile(means, 97.5)), 4),
        "p_mean_gt_0": round(p_gt, 3),
        "p_two_sided": round(max(0.002, p_two), 4),
    }


def _stationary_bootstrap_means(vals: np.ndarray, avg_block_len: int = 12, n_boot: int = 500, seed: int = 42) -> np.ndarray:
    """Vectorized Politis-Romano stationary bootstrap sample means."""
    n = len(vals)
    rng = np.random.default_rng(seed)
    p = min(1.0, 1.0 / max(1, avg_block_len))
    jump = rng.random((n_boot, n)) < p
    jump[:, 0] = True
    col_idx = np.arange(n)[None, :]
    last_jump = np.maximum.accumulate(np.where(jump, col_idx, 0), axis=1)
    anchor = rng.integers(0, n, size=(n_boot, n))
    row_idx = np.arange(n_boot)[:, None]
    sampled_idx = (anchor[row_idx, last_jump] + (col_idx - last_jump)) % n
    return vals[sampled_idx].mean(axis=1)


def stationary_bootstrap_ci(
    vals: np.ndarray,
    avg_block_len: int = 12,
    n_boot: int = 500,
    seed: int = 42,
) -> Dict[str, Optional[float]]:
    """Politis-Romano stationary bootstrap with geometric random block lengths."""
    n = len(vals)
    if n < 10:
        return {"mean": float(vals.mean()) if n else None, "ci95_low": None, "ci95_high": None, "p_mean_gt_0": None, "p_two_sided": None, "n_eff": float(n)}
    means = _stationary_bootstrap_means(vals, avg_block_len=avg_block_len, n_boot=n_boot, seed=seed)
    p_gt = float((means > 0).mean())
    p_two = float(min(1.0, 2.0 * min(p_gt, 1.0 - p_gt)))
    return {
        "mean": round(float(vals.mean()), 4),
        "median": round(float(np.median(vals)), 4),
        "std": round(float(vals.std(ddof=1)), 4),
        "ci95_low": round(float(np.percentile(means, 2.5)), 4),
        "ci95_high": round(float(np.percentile(means, 97.5)), 4),
        "p_mean_gt_0": round(p_gt, 3),
        "p_two_sided": round(max(0.002, p_two), 4),
        "n_eff": _effective_sample_size(vals),
    }


def apply_bh_fdr(p_values: List[float], alpha: float = 0.05) -> List[Dict[str, Any]]:
    """Benjamini-Hochberg False Discovery Rate correction across hypotheses."""
    m = len(p_values)
    if m == 0:
        return []
    order = np.argsort(p_values)
    q_vals = np.empty(m, dtype=np.float64)
    prev = 1.0
    for rank_rev in range(m - 1, -1, -1):
        idx = int(order[rank_rev])
        rank = rank_rev + 1
        q = min(prev, float(p_values[idx]) * m / rank)
        q_vals[idx] = min(1.0, q)
        prev = q_vals[idx]
    return [
        {"p_raw": round(float(p_values[i]), 4), "q_fdr": round(float(q_vals[i]), 4), "significant_fdr": bool(q_vals[i] <= alpha)}
        for i in range(m)
    ]


def _es_atr_array(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int) -> np.ndarray:
    prev_close = np.empty_like(closes)
    prev_close[0] = closes[0]
    prev_close[1:] = closes[:-1]
    tr = np.maximum(highs - lows, np.maximum(np.abs(highs - prev_close), np.abs(lows - prev_close)))
    tr[0] = highs[0] - lows[0]
    return pd.Series(tr).rolling(window=period, min_periods=1).mean().to_numpy(dtype=np.float64)


def _es_causal_fractals(highs: np.ndarray, lows: np.ndarray, j: int):
    n = len(highs)
    is_top = np.zeros(n, dtype=bool)
    is_bot = np.zeros(n, dtype=bool)
    win = 2 * j + 1
    if n < win:
        return is_top, is_bot
    rmax = pd.Series(highs).rolling(win, center=True, min_periods=win).max().to_numpy(dtype=np.float64)
    rmin = pd.Series(lows).rolling(win, center=True, min_periods=win).min().to_numpy(dtype=np.float64)
    for i in range(j, n - j):
        if highs[i] == rmax[i]:
            is_top[i] = True
        if lows[i] == rmin[i]:
            is_bot[i] = True
    return is_top, is_bot


def _measure_horizon_outcomes(
    indices: List[int],
    sides: List[str],
    levels: List[float],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    horizons: List[int],
    taker_roundtrip_pct: float = 0.14,
    seed: int = 42,
    cum_funding_long_pct: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    n = len(closes)
    out: Dict[str, Any] = {"events": len(indices), "horizons": {}}
    if not indices:
        return out

    for h in horizons:
        rets: List[float] = []
        fund_rets: List[float] = []
        mfes: List[float] = []
        maes: List[float] = []
        reentered = 0
        for idx, side, lvl in zip(indices, sides, levels):
            if idx + h >= n:
                continue
            entry = float(closes[idx])
            fut_c = float(closes[idx + h])
            hi_w = float(np.max(highs[idx + 1 : idx + h + 1]))
            lo_w = float(np.min(lows[idx + 1 : idx + h + 1]))
            comp = side == "buy"
            r = ((fut_c - entry) / entry * 100.0) if comp else ((entry - fut_c) / entry * 100.0)
            mfe = ((hi_w - entry) / entry * 100.0) if comp else ((entry - lo_w) / entry * 100.0)
            mae = ((lo_w - entry) / entry * 100.0) if comp else ((entry - hi_w) / entry * 100.0)
            f_adj = 0.0
            if cum_funding_long_pct is not None:
                f_span = float(cum_funding_long_pct[idx + h] - cum_funding_long_pct[idx])
                f_adj = -f_span if comp else f_span
            rets.append(r)
            fund_rets.append(f_adj)
            mfes.append(max(0.0, mfe))
            maes.append(min(0.0, mae))
            if (comp and lo_w <= lvl) or ((not comp) and hi_w >= lvl):
                reentered += 1

        arr = np.array(rets, dtype=np.float64)
        f_arr = np.array(fund_rets, dtype=np.float64)
        arr_with_fund = arr + f_arr
        net_arr = arr_with_fund - taker_roundtrip_pct
        mfe_arr = np.array(mfes, dtype=np.float64)
        mae_arr = np.array(maes, dtype=np.float64)
        boot_gross = _block_bootstrap_ci(arr, seed=seed)
        stat_boot = stationary_bootstrap_ci(arr, avg_block_len=12, seed=seed + 2)
        boot_net = _block_bootstrap_ci(net_arr, seed=seed + 1)

        cost_matrix = {}
        fund_means = _stationary_bootstrap_means(arr_with_fund, avg_block_len=12, n_boot=400, seed=seed + 3) if len(arr_with_fund) >= 10 else None
        for ck, c_pct in COST_SCENARIOS.items():
            c_arr = arr_with_fund - c_pct
            if fund_means is not None:
                p_gt_c = float(((fund_means - c_pct) > 0).mean())
                p_two_c = round(max(0.0025, float(min(1.0, 2.0 * min(p_gt_c, 1.0 - p_gt_c)))), 4)
            else:
                p_two_c = None
            cost_matrix[ck] = {
                "mean_pct": round(float(c_arr.mean()), 4) if len(c_arr) else None,
                "p_two_sided": p_two_c,
            }

        out["horizons"][f"{h}_bars"] = {
            "bars": h,
            "n_eval": int(len(arr)),
            "n_eff": stat_boot.get("n_eff"),
            "gross_ret_pct": boot_gross,
            "stationary_bootstrap_gross": stat_boot,
            "net_after_taker_costs_pct": boot_net,
            "funding_mean_pct": round(float(f_arr.mean()), 5) if len(f_arr) else 0.0,
            "cost_matrix": cost_matrix,
            "break_even_cost_pct": round(float(arr_with_fund.mean()), 4) if len(arr_with_fund) else 0.0,
            "continuity_prob_pct": round(float((arr > 0).mean() * 100.0), 2) if len(arr) else 0.0,
            "reversal_prob_pct": round(float((arr < 0).mean() * 100.0), 2) if len(arr) else 0.0,
            "return_to_level_prob_pct": round(float(reentered / max(1, len(arr)) * 100.0), 2),
            "mfe_mean_pct": round(float(mfe_arr.mean()), 4) if len(mfe_arr) else 0.0,
            "mfe_p75_pct": round(float(np.percentile(mfe_arr, 75)), 4) if len(mfe_arr) else 0.0,
            "mae_mean_pct": round(float(mae_arr.mean()), 4) if len(mae_arr) else 0.0,
            "mae_p25_pct": round(float(np.percentile(mae_arr, 25)), 4) if len(mae_arr) else 0.0,
        }
        # Backwards-compatible alias for 5m Phase 2 tests (`{h}_bars_{h*5}m`)
        out["horizons"][f"{h}_bars_{h*5}m"] = out["horizons"][f"{h}_bars"]
    return out


def bootstrap_block_sensitivity(vals: np.ndarray, block_lengths: Tuple[int, ...] = (6, 12, 24, 48), seed: int = 42) -> Dict[str, Any]:
    """Compare Temporal Block Bootstrap vs Stationary Bootstrap across block lengths."""
    out: Dict[str, Any] = {"n": int(len(vals)), "n_eff": _effective_sample_size(vals), "by_block_len": {}}
    for b in block_lengths:
        out["by_block_len"][f"b_{b}"] = {
            "moving_block": _block_bootstrap_ci(vals, n_boot=400, block_size=b, seed=seed),
            "stationary": stationary_bootstrap_ci(vals, avg_block_len=b, n_boot=400, seed=seed + 1),
        }
    return out


def _scan_fimathe_events(
    df: pd.DataFrame,
    variant: str = "S0",
    janela_pivo: int = 4,
    ker_periodo: int = 12,
    ker_minimo: float = 0.25,
    amp_min_pct: float = 0.0,
    max_stop_pct: float = 100.0,
) -> Tuple[List[Dict[str, Any]], List[int], List[str], List[float]]:
    n = len(df)
    j = janela_pivo
    ts_s = pd.to_datetime(df["timestamp"], utc=True)
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = df["volume"].to_numpy(dtype=np.float64)

    is_top, is_bot = _es_causal_fractals(highs, lows, j)
    atr_arr = _es_atr_array(highs, lows, closes, 14)
    vol_ma = pd.Series(vols).rolling(20, min_periods=5).mean().shift(1).to_numpy(dtype=np.float64)

    warmup = max(4 * j + 2, ker_periodo + 2, 24)
    confirmed_tops: List[Tuple[int, float]] = []
    confirmed_bots: List[Tuple[int, float]] = []
    for k in range(0, min(n, warmup)):
        occ = k - j
        if occ >= j:
            if is_top[occ]:
                confirmed_tops.append((occ, float(highs[occ])))
            if is_bot[occ]:
                confirmed_bots.append((occ, float(lows[occ])))

    events: List[Dict[str, Any]] = []
    sig_indices: List[int] = []
    sig_sides: List[str] = []
    sig_levels: List[float] = []
    seen_ch: Dict[Tuple[int, int], int] = {}

    for t in range(warmup, n):
        occ = t - j
        if occ >= j:
            if is_top[occ]:
                confirmed_tops.append((occ, float(highs[occ])))
            if is_bot[occ]:
                confirmed_bots.append((occ, float(lows[occ])))
        if len(confirmed_tops) < 2 or len(confirmed_bots) < 2 or t + 2 >= n:
            continue

        top_occ, topo = confirmed_tops[-1]
        bot_occ, fundo = confirmed_bots[-1]
        if fundo >= topo:
            continue
        amplitude = topo - fundo
        amp_pct = (amplitude / topo) * 100.0
        atr_val = max(1e-9, float(atr_arr[t]))
        amp_atr = amplitude / atr_val

        if variant == "S2" and amp_pct < max(0.40, amp_min_pct):
            continue
        if variant == "S3" and not (0.8 <= amp_atr <= 3.5):
            continue

        seg = closes[t - ker_periodo + 1 : t + 1]
        disp = abs(float(seg[-1] - seg[0]))
        path = float(np.abs(np.diff(seg)).sum())
        ker = (disp / path) if path > 0 else 0.0
        if variant in ("S1", "S2") and ker < ker_minimo:
            continue

        if confirmed_tops[-1][1] > confirmed_tops[-2][1] and confirmed_bots[-1][1] > confirmed_bots[-2][1]:
            side = "buy"
        elif confirmed_tops[-1][1] < confirmed_tops[-2][1] and confirmed_bots[-1][1] < confirmed_bots[-2][1]:
            side = "sell"
        else:
            continue

        ant, fech = float(closes[t - 1]), float(closes[t])
        nivel = topo if side == "buy" else fundo
        if not ((ant <= nivel < fech) if side == "buy" else (ant >= nivel > fech)):
            continue

        alvo_1 = (topo + amplitude) if side == "buy" else (fundo - amplitude)
        struct_stop_pct = abs(alvo_1 - fech) / fech * 100.0
        if variant == "S2" and struct_stop_pct > min(1.5, max_stop_pct):
            continue

        ch_key = (top_occ, bot_occ)
        seen_ch[ch_key] = seen_ch.get(ch_key, 0) + 1
        rng_bar = max(1e-9, float(highs[t] - lows[t]))
        close_pos = (fech - float(lows[t])) / rng_bar if side == "buy" else (float(highs[t]) - fech) / rng_bar
        rvol = float(vols[t] / vol_ma[t]) if (np.isfinite(vol_ma[t]) and vol_ma[t] > 0) else 1.0

        events.append({
            "bar_idx": t,
            "ts_utc": str(ts_s.iloc[t]),
            "side": side,
            "topo": topo,
            "fundo": fundo,
            "amp_pct": round(amp_pct, 4),
            "amp_atr": round(amp_atr, 4),
            "atr_pct": round(atr_val / fech * 100.0, 4),
            "channel_age_bars": int(t - min(top_occ, bot_occ)),
            "pivot_span_bars": int(abs(top_occ - bot_occ)),
            "prior_touches": int(seen_ch[ch_key] - 1),
            "ker": round(ker, 4),
            "breakout_dist_pct": round(abs(fech - nivel) / fech * 100.0, 4),
            "breakout_disp_atr": round(abs(fech - nivel) / atr_val, 4),
            "rvol": round(rvol, 4),
            "close_pos": round(close_pos, 4),
        })
        sig_indices.append(t)
        sig_sides.append(side)
        sig_levels.append(nivel)

    return events, sig_indices, sig_sides, sig_levels


def run_multi_tf_event_study(
    df: pd.DataFrame,
    asset: str,
    timeframe: str,
    variant: str = "S0",
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Comprehensive Phase 3 Event Study for (asset, timeframe, structural_variant)."""
    n = len(df)
    tf_min = TF_MINUTES[timeframe]
    ts_s = pd.to_datetime(df["timestamp"], utc=True)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)

    # Align cumulative 8h funding cashflow fraction (% of notional paid by LONG) vectorized onto bar grid
    cum_fund_long = np.zeros(n, dtype=np.float64)
    if funding_map:
        f_rates = ts_s.map(funding_map).fillna(0.0).to_numpy(dtype=np.float64) * 100.0
        cum_fund_long = np.cumsum(f_rates)

    events, sig_indices, sig_sides, sig_levels = _scan_fimathe_events(df, variant=variant)
    # Normalized horizons (bars): 1,2,3,6,12,24 (+48 if sample >= 100)
    cand_horizons = [1, 2, 3, 6, 12, 24]
    if len(events) >= 100 and n > 60:
        cand_horizons.append(48)
    # Add exact wall-clock mapped horizons (1h, 4h, 12h, 24h, 48h, 72h)
    wall_map: Dict[str, int] = {}
    for wh_h in (1, 4, 12, 24, 48, 72):
        wh_min = wh_h * 60
        if wh_min >= tf_min and wh_min % tf_min == 0:
            hb = wh_min // tf_min
            if hb <= 96 and hb < max(2, n // 4):
                wall_map[f"{wh_h}h"] = hb
                if hb not in cand_horizons:
                    cand_horizons.append(hb)
    cand_horizons = sorted(set(cand_horizons))

    all_study = _measure_horizon_outcomes(
        sig_indices, sig_sides, sig_levels, highs, lows, closes, cand_horizons, seed=seed, cum_funding_long_pct=cum_fund_long
    )
    long_m = [i for i, s in enumerate(sig_sides) if s == "buy"]
    short_m = [i for i, s in enumerate(sig_sides) if s == "sell"]
    long_study = _measure_horizon_outcomes(
        [sig_indices[i] for i in long_m], [sig_sides[i] for i in long_m], [sig_levels[i] for i in long_m],
        highs, lows, closes, cand_horizons, seed=seed + 10, cum_funding_long_pct=cum_fund_long,
    )
    short_study = _measure_horizon_outcomes(
        [sig_indices[i] for i in short_m], [sig_sides[i] for i in short_m], [sig_levels[i] for i in short_m],
        highs, lows, closes, cand_horizons, seed=seed + 20, cum_funding_long_pct=cum_fund_long,
    )

    # Controls B0 (random), B1 (Donchian 20), B2 (EMA200 continuation)
    rng = np.random.default_rng(seed)
    max_h = max(cand_horizons) if cand_horizons else 12
    pool = np.arange(30, max(31, n - max_h - 1))
    r_idx = rng.choice(pool, size=min(len(sig_indices), len(pool)), replace=False).tolist()
    b0_random = _measure_horizon_outcomes(
        r_idx, sig_sides[: len(r_idx)], [float(closes[i]) for i in r_idx],
        highs, lows, closes, cand_horizons, seed=seed + 30, cum_funding_long_pct=cum_fund_long,
    )

    roll_hi20 = pd.Series(highs).rolling(20).max().shift(1).to_numpy(dtype=np.float64)
    roll_lo20 = pd.Series(lows).rolling(20).min().shift(1).to_numpy(dtype=np.float64)
    d_idx, d_sides, d_lvls = [], [], []
    for t in range(25, n - max_h - 1):
        if np.isnan(roll_hi20[t]):
            continue
        if closes[t - 1] <= roll_hi20[t - 1] and closes[t] > roll_hi20[t]:
            d_idx.append(t); d_sides.append("buy"); d_lvls.append(float(roll_hi20[t]))
        elif closes[t - 1] >= roll_lo20[t - 1] and closes[t] < roll_lo20[t]:
            d_idx.append(t); d_sides.append("sell"); d_lvls.append(float(roll_lo20[t]))
    b1_donchian = _measure_horizon_outcomes(
        d_idx, d_sides, d_lvls, highs, lows, closes, cand_horizons, seed=seed + 40, cum_funding_long_pct=cum_fund_long,
    )

    # B2: simple EMA200 crossing continuation benchmark
    ema200 = pd.Series(closes).ewm(span=200, adjust=False, min_periods=200).mean().to_numpy(dtype=np.float64)
    e_idx, e_sides, e_lvls = [], [], []
    for t in range(205, n - max_h - 1):
        if closes[t - 1] <= ema200[t - 1] and closes[t] > ema200[t]:
            e_idx.append(t); e_sides.append("buy"); e_lvls.append(float(ema200[t]))
        elif closes[t - 1] >= ema200[t - 1] and closes[t] < ema200[t]:
            e_idx.append(t); e_sides.append("sell"); e_lvls.append(float(ema200[t]))
    b2_ema_trend = _measure_horizon_outcomes(
        e_idx, e_sides, e_lvls, highs, lows, closes, cand_horizons, seed=seed + 50, cum_funding_long_pct=cum_fund_long,
    )

    # Section 3.7 Multi-TF Equal-Origin Adverse Selection comparison (evaluated from signal bar t -> t + 12 bars)
    eval_h = 12 if 12 in cand_horizons else min(cand_horizons)
    as_buckets: Dict[str, List[float]] = {"no_retest": [], "retest": [], "confirmed_reclaim": []}
    for idx, side, lvl in zip(sig_indices, sig_sides, sig_levels):
        if idx + max(4, eval_h) >= n:
            continue
        comp = side == "buy"
        ret_h = ((float(closes[idx + eval_h]) - float(closes[idx])) / float(closes[idx]) * 100.0) * (1.0 if comp else -1.0)
        touched = False
        reclaimed = False
        for k in range(1, 5):
            if (comp and float(lows[idx + k]) <= lvl) or ((not comp) and float(highs[idx + k]) >= lvl):
                touched = True
            if touched and ((comp and float(closes[idx + k]) > lvl) or ((not comp) and float(closes[idx + k]) < lvl)):
                reclaimed = True
        if not touched:
            as_buckets["no_retest"].append(ret_h)
        else:
            as_buckets["retest"].append(ret_h)
            if reclaimed:
                as_buckets["confirmed_reclaim"].append(ret_h)

    adverse_sel_summary = {
        k: {
            "count": len(v),
            "mean_gross_ret_pct": round(float(np.mean(v)), 4) if v else None,
            "continuity_pct": round(float((np.array(v) > 0).mean() * 100.0), 2) if v else None,
        }
        for k, v in as_buckets.items()
    }

    med_atr = round(float(np.median([e["atr_pct"] for e in events])), 4) if events else None
    med_amp = round(float(np.median([e["amp_pct"] for e in events])), 4) if events else None

    return {
        "asset": asset,
        "timeframe": timeframe,
        "variant": variant,
        "bars_total": n,
        "total_signals": len(events),
        "long_signals": len(long_m),
        "short_signals": len(short_m),
        "wall_clock_bar_map": wall_map,
        "medians": {"atr_pct": med_atr, "amp_pct": med_amp},
        "fimathe_all": all_study,
        "fimathe_long": long_study,
        "fimathe_short": short_study,
        "B0_random_control": b0_random,
        "B1_donchian20_control": b1_donchian,
        "B2_ema200_control": b2_ema_trend,
        "equal_origin_adverse_selection": adverse_sel_summary,
        "events_sample": events if variant == "S0" else [],
    }


def run_event_study(df: pd.DataFrame, cfg: Any, seed: int = 42) -> Dict[str, Any]:
    """Backwards-compatible Phase 2 wrapper used by existing regression tests and scripts."""
    variant = "S2" if (cfg.ker_filtro_ativo and cfg.amplitude_min_pct >= 0.35) else ("S1" if cfg.ker_filtro_ativo else "S0")
    res = run_multi_tf_event_study(df, asset="SOL/USDT:USDT", timeframe="5m", variant=variant, seed=seed)
    return {
        "total_signals": res["total_signals"],
        "long_signals": res["long_signals"],
        "short_signals": res["short_signals"],
        "fimathe_all": res["fimathe_all"],
        "fimathe_long": res["fimathe_long"],
        "fimathe_short": res["fimathe_short"],
        "random_control": res["B0_random_control"],
        "donchian20_control": res["B1_donchian20_control"],
    }
