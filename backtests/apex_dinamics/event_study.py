"""Causal HTF macro alignment and Event Study + Block Bootstrap controls for Apex Dinamics."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def compute_causal_htf_macro_series(
    df_5m: pd.DataFrame,
    mode: str = "M0_none",
    ema_period: int = 200,
    janela_pivo_htf: int = 4,
) -> List[str]:
    """Compute strictly causal directional bias per 5m bar from COMPLETED HTF candles only.

    Returns a list of strings matching len(df_5m): "BOTH" | "LONG_ONLY" | "SHORT_ONLY" | "NONE".
    Guarantees 100% prefix invariance by dropping any incomplete trailing HTF bin.
    """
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
    # Keep ONLY fully completed HTF bars so truncating df_5m never mutates earlier bars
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
    else:  # M4_htf_structure_1h: confirmed 2-top / 2-bottom trend on completed 1h candles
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


def _block_bootstrap_ci(vals: np.ndarray, n_boot: int = 500, block_size: int = 12, seed: int = 42) -> Dict[str, Optional[float]]:
    if len(vals) < 10:
        return {"mean": float(vals.mean()) if len(vals) else None, "ci95_low": None, "ci95_high": None, "p_gt_0": None}
    rng = np.random.default_rng(seed)
    n = len(vals)
    b = min(block_size, max(1, n // 4))
    n_blocks = int(np.ceil(n / b))
    means = np.empty(n_boot, dtype=np.float64)
    for k in range(n_boot):
        starts = rng.integers(0, max(1, n - b + 1), size=n_blocks)
        sample = np.concatenate([vals[s : s + b] for s in starts])[:n]
        means[k] = float(sample.mean())
    return {
        "mean": round(float(vals.mean()), 4),
        "median": round(float(np.median(vals)), 4),
        "std": round(float(vals.std(ddof=1)), 4),
        "ci95_low": round(float(np.percentile(means, 2.5)), 4),
        "ci95_high": round(float(np.percentile(means, 97.5)), 4),
        "p_mean_gt_0": round(float((means > 0).mean()), 3),
    }


def _measure_horizon_outcomes(
    indices: List[int],
    sides: List[str],
    levels: List[float],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    horizons: List[int],
    taker_roundtrip_pct: float = 0.14,  # 2 * (0.06% taker + 0.01% slippage)
    seed: int = 42,
) -> Dict[str, Any]:
    n = len(closes)
    out: Dict[str, Any] = {"events": len(indices), "horizons": {}}
    if not indices:
        return out

    for h in horizons:
        rets: List[float] = []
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
            rets.append(r)
            mfes.append(max(0.0, mfe))
            maes.append(min(0.0, mae))
            if (comp and lo_w <= lvl) or ((not comp) and hi_w >= lvl):
                reentered += 1

        arr = np.array(rets, dtype=np.float64)
        net_arr = arr - taker_roundtrip_pct
        mfe_arr = np.array(mfes, dtype=np.float64)
        mae_arr = np.array(maes, dtype=np.float64)
        boot_gross = _block_bootstrap_ci(arr, seed=seed)
        boot_net = _block_bootstrap_ci(net_arr, seed=seed + 1)
        out["horizons"][f"{h}_bars_{h*5}m"] = {
            "n_eval": int(len(arr)),
            "gross_ret_pct": boot_gross,
            "net_after_taker_costs_pct": boot_net,
            "continuity_prob_pct": round(float((arr > 0).mean() * 100.0), 2) if len(arr) else 0.0,
            "reversal_prob_pct": round(float((arr < 0).mean() * 100.0), 2) if len(arr) else 0.0,
            "return_to_level_prob_pct": round(float(reentered / max(1, len(arr)) * 100.0), 2),
            "mfe_mean_pct": round(float(mfe_arr.mean()), 4) if len(mfe_arr) else 0.0,
            "mfe_p75_pct": round(float(np.percentile(mfe_arr, 75)), 4) if len(mfe_arr) else 0.0,
            "mae_mean_pct": round(float(mae_arr.mean()), 4) if len(mae_arr) else 0.0,
            "mae_p25_pct": round(float(np.percentile(mae_arr, 25)), 4) if len(mae_arr) else 0.0,
        }
    return out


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


def run_event_study(
    df: pd.DataFrame,
    cfg: Any,
    seed: int = 42,
) -> Dict[str, Any]:
    """Scan ALL causal Fimathe signals independently of open positions and evaluate against controls."""
    n = len(df)
    j = cfg.janela_pivo
    horizons = [1, 2, 3, 6, 12, 24, 48]

    ts_s = pd.to_datetime(df["timestamp"], utc=True)
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = df["volume"].to_numpy(dtype=np.float64)

    is_top, is_bot = _es_causal_fractals(highs, lows, j)
    atr_arr = _es_atr_array(highs, lows, closes, cfg.atr_periodo)
    vol_ma = pd.Series(vols).rolling(20, min_periods=5).mean().shift(1).to_numpy(dtype=np.float64)
    macro_1h = compute_causal_htf_macro_series(df, "M1_ema200_1h")
    macro_4h = compute_causal_htf_macro_series(df, "M2_ema200_4h")

    warmup = max(4 * j + 2, cfg.ker_periodo + 2, 24)
    confirmed_tops: List[tuple[int, float]] = []
    confirmed_bots: List[tuple[int, float]] = []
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

    for t in range(warmup, n):
        occ = t - j
        if occ >= j:
            if is_top[occ]:
                confirmed_tops.append((occ, float(highs[occ])))
            if is_bot[occ]:
                confirmed_bots.append((occ, float(lows[occ])))
        if not confirmed_tops or not confirmed_bots or t + 48 >= n:
            continue

        top_occ, topo = confirmed_tops[-1]
        bot_occ, fundo = confirmed_bots[-1]
        if fundo >= topo:
            continue
        amplitude = topo - fundo
        amp_pct = (amplitude / topo) * 100.0
        if amp_pct < cfg.amplitude_min_pct:
            continue

        ker = 0.0
        if t + 1 >= cfg.ker_periodo + 1:
            seg = closes[t - cfg.ker_periodo + 1 : t + 1]
            disp = abs(float(seg[-1] - seg[0]))
            path = float(np.abs(np.diff(seg)).sum())
            ker = (disp / path) if path > 0 else 0.0
            if cfg.ker_filtro_ativo and ker < cfg.ker_minimo:
                continue

        if cfg.use_structure_trend:
            if len(confirmed_tops) < 2 or len(confirmed_bots) < 2:
                continue
            if confirmed_tops[-1][1] > confirmed_tops[-2][1] and confirmed_bots[-1][1] > confirmed_bots[-2][1]:
                side = "buy"
            elif confirmed_tops[-1][1] < confirmed_tops[-2][1] and confirmed_bots[-1][1] < confirmed_bots[-2][1]:
                side = "sell"
            else:
                continue
        else:
            side = "buy" if closes[t - 1] <= topo < closes[t] else ("sell" if closes[t - 1] >= fundo > closes[t] else "")
            if not side:
                continue

        ant, fech = float(closes[t - 1]), float(closes[t])
        nivel = topo if side == "buy" else fundo
        rompeu = (ant <= nivel < fech) if side == "buy" else (ant >= nivel > fech)
        if not rompeu:
            continue

        rng_bar = max(1e-9, float(highs[t] - lows[t]))
        body_pct = abs(fech - float(opens[t])) / rng_bar
        close_pos = (fech - float(lows[t])) / rng_bar if side == "buy" else (float(highs[t]) - fech) / rng_bar
        rvol = float(vols[t] / vol_ma[t]) if (np.isfinite(vol_ma[t]) and vol_ma[t] > 0) else 1.0
        breakout_dist_pct = abs(fech - nivel) / fech * 100.0
        channel_age = t - min(top_occ, bot_occ)
        alvos = [
            (topo + amplitude * i) if side == "buy" else (fundo - amplitude * i)
            for i in range(1, cfg.qtd_niveis + 1)
        ]
        struct_stop_dist_pct = abs(alvos[0] - fech) / fech * 100.0
        if cfg.max_stop_pct > 0 and struct_stop_dist_pct > cfg.max_stop_pct:
            continue

        events.append({
            "bar_idx": t,
            "ts_utc": str(ts_s.iloc[t]),
            "hour_utc": int(ts_s.iloc[t].hour),
            "side": side,
            "topo": topo,
            "fundo": fundo,
            "amp_pct": round(amp_pct, 4),
            "channel_age_bars": int(channel_age),
            "ker": round(ker, 4),
            "atr_pct": round(float(atr_arr[t] / fech * 100.0), 4),
            "breakout_dist_pct": round(breakout_dist_pct, 4),
            "body_pct": round(body_pct, 4),
            "close_pos_in_bar": round(close_pos, 4),
            "rvol": round(rvol, 4),
            "struct_stop_dist_pct": round(struct_stop_dist_pct, 4),
            "macro_1h": macro_1h[t],
            "macro_4h": macro_4h[t],
        })
        sig_indices.append(t)
        sig_sides.append(side)
        sig_levels.append(nivel)

    fimathe_study = _measure_horizon_outcomes(sig_indices, sig_sides, sig_levels, highs, lows, closes, horizons, seed=seed)

    # Split LONG vs SHORT events
    long_mask = [i for i, s in enumerate(sig_sides) if s == "buy"]
    short_mask = [i for i, s in enumerate(sig_sides) if s == "sell"]
    long_study = _measure_horizon_outcomes(
        [sig_indices[i] for i in long_mask],
        [sig_sides[i] for i in long_mask],
        [sig_levels[i] for i in long_mask],
        highs, lows, closes, horizons, seed=seed + 10,
    )
    short_study = _measure_horizon_outcomes(
        [sig_indices[i] for i in short_mask],
        [sig_sides[i] for i in short_mask],
        [sig_levels[i] for i in short_mask],
        highs, lows, closes, horizons, seed=seed + 20,
    )

    # Control 1: Matched Random Directional Entries (same count, same LONG/SHORT mix, non-signal bars)
    rng = np.random.default_rng(seed)
    valid_pool = np.arange(warmup, max(warmup + 1, n - 49))
    rand_indices = rng.choice(valid_pool, size=min(len(sig_indices), len(valid_pool)), replace=False).tolist()
    rand_sides = sig_sides[: len(rand_indices)]
    rand_levels = [float(closes[i]) for i in rand_indices]
    random_control = _measure_horizon_outcomes(rand_indices, rand_sides, rand_levels, highs, lows, closes, horizons, seed=seed + 30)

    # Control 2: Causal Donchian(20) Breakout benchmark
    roll_hi20 = pd.Series(highs).rolling(20).max().shift(1).to_numpy(dtype=np.float64)
    roll_lo20 = pd.Series(lows).rolling(20).min().shift(1).to_numpy(dtype=np.float64)
    don_idx: List[int] = []
    don_sides: List[str] = []
    don_lvls: List[float] = []
    for t in range(warmup, n - 49):
        if np.isnan(roll_hi20[t]) or np.isnan(roll_lo20[t]):
            continue
        if closes[t - 1] <= roll_hi20[t - 1] and closes[t] > roll_hi20[t]:
            don_idx.append(t)
            don_sides.append("buy")
            don_lvls.append(float(roll_hi20[t]))
        elif closes[t - 1] >= roll_lo20[t - 1] and closes[t] < roll_lo20[t]:
            don_idx.append(t)
            don_sides.append("sell")
            don_lvls.append(float(roll_lo20[t]))
    donchian_control = _measure_horizon_outcomes(don_idx, don_sides, don_lvls, highs, lows, closes, horizons, seed=seed + 40)

    return {
        "total_signals": len(events),
        "long_signals": len(long_mask),
        "short_signals": len(short_mask),
        "feature_medians": {
            "amp_pct": round(float(np.median([e["amp_pct"] for e in events])), 4) if events else None,
            "ker": round(float(np.median([e["ker"] for e in events])), 4) if events else None,
            "rvol": round(float(np.median([e["rvol"] for e in events])), 4) if events else None,
            "breakout_dist_pct": round(float(np.median([e["breakout_dist_pct"] for e in events])), 4) if events else None,
            "close_pos_in_bar": round(float(np.median([e["close_pos_in_bar"] for e in events])), 4) if events else None,
        },
        "fimathe_all": fimathe_study,
        "fimathe_long": long_study,
        "fimathe_short": short_study,
        "random_control": random_control,
        "donchian20_control": donchian_control,
    }
