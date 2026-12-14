"""Q01_TSMOM: Time-Series Momentum Event Study, TSM01-TSM08 variants, controls & validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import quantstats as qs
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT, PROJECT_ROOT, REPORTS_DIR, UNIVERSE_ASSETS
from research.quant_lab.catalog import TSMOM_LOOKBACKS
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.engines import (
    compute_atr,
    compute_ema,
    compute_riskfolio_weights,
    run_nautilus_tsmom_validation,
    run_vectorbt_screening,
)
from research.quant_lab.registry import ExperimentRegistry, compute_experiment_id
from research.quant_lab.stats import (
    benjamini_hochberg,
    classify_hypothesis,
    compute_daily_returns,
    compute_performance_suite,
    newey_west_tstat,
    stationary_block_bootstrap,
)

ANNUALIZATION_BARS = {"1h": 8760.0, "4h": 2190.0, "1d": 365.0}
EVENT_HORIZONS = {"1h": [1, 3, 6, 12, 24], "4h": [1, 3, 6, 12], "1d": [1, 3, 6, 12, 30]}


def compute_log_momentum(close: pd.Series, lookback: int) -> pd.Series:
    """Causal classic time-series momentum: ln(close[t] / close[t - L])."""
    return np.log(close / close.shift(int(lookback)))


def compute_causal_ewma_vol(close: pd.Series, timeframe: str, span: int = 30) -> pd.Series:
    """Causal annualized volatility estimated solely from lagged log-returns."""
    log_ret = np.log(close / close.shift(1))
    ann_factor = np.sqrt(ANNUALIZATION_BARS[timeframe])
    return log_ret.ewm(span=int(span), min_periods=max(10, span // 2)).std() * ann_factor


def direction_from_momentum(mom: pd.Series, neutral_z: float = 0.0, vol_scale: Optional[pd.Series] = None) -> pd.Series:
    """Map momentum to {-1, 0, +1} with optional causal volatility-normalized neutral zone."""
    if neutral_z <= 0.0 or vol_scale is None:
        sig = pd.Series(np.where(mom > 0.0, 1.0, np.where(mom < 0.0, -1.0, 0.0)), index=mom.index)
        return sig.where(mom.notna(), 0.0)
    z = mom / vol_scale.replace(0.0, np.nan)
    sig = pd.Series(np.where(z > neutral_z, 1.0, np.where(z < -neutral_z, -1.0, 0.0)), index=mom.index)
    return sig.where(z.notna(), 0.0)


def apply_rebalance_cadence(signal: pd.Series, cadence: str, timeframe: str) -> pd.Series:
    """Downsample signal updates to daily or weekly rebalance boundaries without look-ahead."""
    if cadence == "candle":
        return signal
    idx = pd.DatetimeIndex(signal.index)
    if cadence == "daily" and timeframe in ("1h", "4h"):
        mask = idx.hour == 0
        sampled = signal.where(mask).ffill().fillna(0.0)
        return sampled
    if cadence == "weekly" and timeframe == "1d":
        mask = idx.dayofweek == 0  # Monday UTC close
        sampled = signal.where(mask).ffill().fillna(0.0)
        return sampled
    return signal


def load_grid_expert_daily_benchmark(sol_15m_path: Optional[Path] = None) -> pd.Series:
    """Load/compute Grid Expert v2 daily returns on SOL 15m (read-only) for correlation check."""
    ge_dir = PROJECT_ROOT / "backtests" / "grid_expert"
    ds_path = sol_15m_path or (ge_dir / "datasets" / "binanceusdm_SOL_USDT_USDT_15m_760d.csv")
    if not ds_path.exists():
        return pd.Series(dtype="float64")
    try:
        if str(ge_dir) not in sys.path:
            sys.path.insert(0, str(ge_dir))
        import engine as ge_engine  # type: ignore[import]

        df15 = pd.read_csv(ds_path)
        ts_col = "timestamp" if "timestamp" in df15.columns else df15.columns[0]
        df15["timestamp"] = pd.to_datetime(df15[ts_col], utc=True)
        df15 = df15.sort_values("timestamp").reset_index(drop=True)
        # Re-use Grid Expert's own dynamic cap8 configuration in read-only mode
        cfg = ge_engine.GridBacktestConfig(
            capital_usdt=500.0,
            leverage=3.0,
            dynamic_levels=True,
            dynamic_cap_levels=8,
            enforce_risk_limits=True,
            dd_circuit_breaker_pct=0.25,
        )
        res = ge_engine.run_grid_v2(df15, config=cfg, name="GE_DYNAMIC_CAP8_REF")
        eq_daily = res.get("equity_daily")
        if isinstance(eq_daily, dict) and eq_daily:
            s = pd.Series({pd.Timestamp(k, tz="UTC"): float(v) for k, v in eq_daily.items()}).sort_index()
            return s.pct_change().replace([np.inf, -np.inf], np.nan).dropna().astype("float64")
        eq_curve = res.get("equity_curve")
        if eq_curve is None:
            return pd.Series(dtype="float64")
        s = pd.Series(eq_curve, index=pd.DatetimeIndex(df15["timestamp"][: len(eq_curve)]))
        return compute_daily_returns(s)
    except Exception:
        return pd.Series(dtype="float64")


def run_ema_without_grid_control(timeframe: str = "4h") -> Optional[Dict[str, Any]]:
    """Evaluate existing Grid Expert repo 'EMA sem Grid' benchmark on SOL 15m (read-only)."""
    ge_dir = PROJECT_ROOT / "backtests" / "grid_expert"
    ds_path = ge_dir / "datasets" / "binanceusdm_SOL_USDT_USDT_15m_760d.csv"
    if not ds_path.exists():
        return None
    try:
        if str(ge_dir) not in sys.path:
            sys.path.insert(0, str(ge_dir))
        import engine as ge_engine  # type: ignore[import]

        df15 = pd.read_csv(ds_path)
        ts_col = "timestamp" if "timestamp" in df15.columns else df15.columns[0]
        df15["timestamp"] = pd.to_datetime(df15[ts_col], utc=True)
        df15 = df15.sort_values("timestamp").reset_index(drop=True)
        df_htf = (
            df15.set_index("timestamp")
            .resample("4h")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            .dropna()
            .reset_index()
        )
        htf_sig = ge_engine.compute_ema_direction_v2(df_htf, period=200, tf_minutes=240)
        ltf_ts = pd.DataFrame({"ts": df15["timestamp"]})
        htf_df_sig = pd.DataFrame({"ts": htf_sig.index, "sig": htf_sig.values}).sort_values("ts")
        merged = pd.merge_asof(ltf_ts, htf_df_sig, on="ts", direction="backward")
        sig_list = [str(x) if pd.notna(x) else "STANDBY" for x in merged["sig"]]
        res = ge_engine.run_benchmark_directional(
            df15,
            mode="ema_directional",
            signal_series=sig_list,
            capital_usdt=1000.0,
            leverage=1.0,
        )
        return {
            "control_name": "EMA_WITHOUT_GRID_KISS_4H",
            "asset": "SOL",
            "bars_15m": len(df15),
            "net_return_pct": round(float(res.get("net_return_pct", 0.0)), 4),
            "max_drawdown_pct": round(float(res.get("max_drawdown_pct", 0.0)), 4),
            "sharpe": round(float(res.get("sharpe", 0.0)), 4),
            "trades": int(res.get("trades", 0)),
        }
    except Exception as exc:
        return {"control_name": "EMA_WITHOUT_GRID_KISS_4H", "error": str(exc)}


def run_event_study(
    df: pd.DataFrame,
    asset: str,
    market: str,
    timeframe: str,
    lookback: int,
    horizons: List[int],
    one_way_cost: float,
) -> List[Dict[str, Any]]:
    """Section 11 Causal Event Study on Dev+Val (70%) only."""
    close = df["close"].astype("float64")
    open_px = df["open"].astype("float64")
    mom = compute_log_momentum(close, lookback)
    sig = direction_from_momentum(mom)
    ema200 = compute_ema(close, 200)
    vol30 = np.log(close / close.shift(1)).rolling(30).std()
    vol_med = vol30.expanding(min_periods=60).median()

    # Turnover proxy: signal change probability
    sig_changes = (sig != sig.shift(1)).astype("float64")
    turnover_rate = float(sig_changes.iloc[lookback:].mean())

    rows: List[Dict[str, Any]] = []
    for h in horizons:
        # Execute at open[t+1], exit at close[t+h] (strictly non-retroactive)
        fwd_ret = np.log(close.shift(-h) / open_px.shift(-1))
        valid = mom.notna() & fwd_ret.notna() & (sig != 0.0)
        if valid.sum() < 30:
            continue

        m_v = mom[valid].to_numpy(dtype=np.float64)
        s_v = sig[valid].to_numpy(dtype=np.float64)
        r_v = fwd_ret[valid].to_numpy(dtype=np.float64)
        signed_gross = s_v * r_v
        roundtrip_cost = 2.0 * one_way_cost
        signed_net = signed_gross - roundtrip_cost

        ic_spearman = float(scipy_stats.spearmanr(m_v, r_v).statistic)
        ic_pearson = float(scipy_stats.pearsonr(m_v, r_v).statistic)
        persistence = float(np.mean(signed_gross > 0.0))

        nw = newey_west_tstat(signed_gross, max_lag=max(h, 4))
        boot = stationary_block_bootstrap(signed_gross, n_boot=250, mean_block_len=max(5, h), seed=42 + h)

        long_mask = s_v > 0
        short_mask = s_v < 0
        long_gross_bps = float(np.mean(signed_gross[long_mask]) * 10000.0) if long_mask.any() else 0.0
        short_gross_bps = float(np.mean(signed_gross[short_mask]) * 10000.0) if short_mask.any() else 0.0

        # Regime slices (Bull vs Bear by causal EMA200, High vs Low Vol)
        bull_mask = valid & (close > ema200)
        bear_mask = valid & (close <= ema200)
        hv_mask = valid & (vol30 > vol_med)
        lv_mask = valid & (vol30 <= vol_med)

        def _mean_bps(mask: pd.Series) -> Optional[float]:
            if mask.sum() < 15:
                return None
            vals = sig[mask].to_numpy() * fwd_ret[mask].to_numpy()
            return round(float(np.mean(vals) * 10000.0), 2)

        wins = signed_gross[signed_gross > 0]
        losses = signed_gross[signed_gross <= 0]
        rows.append(
            {
                "asset": asset,
                "market": market,
                "timeframe": timeframe,
                "lookback": int(lookback),
                "horizon_bars": int(h),
                "n_events": int(len(signed_gross)),
                "n_eff": round(float(nw["n_eff"]), 2),
                "ic_spearman": round(ic_spearman, 4) if np.isfinite(ic_spearman) else 0.0,
                "ic_pearson": round(ic_pearson, 4) if np.isfinite(ic_pearson) else 0.0,
                "directional_persistence": round(persistence, 4),
                "gross_mean_bps": round(float(np.mean(signed_gross) * 10000.0), 2),
                "net_mean_bps_1x": round(float(np.mean(signed_net) * 10000.0), 2),
                "net_mean_bps_1_5x": round(float(np.mean(signed_gross - 1.5 * roundtrip_cost) * 10000.0), 2),
                "net_mean_bps_2x": round(float(np.mean(signed_gross - 2.0 * roundtrip_cost) * 10000.0), 2),
                "ci_low_bps": round(boot["ci_low"] * 10000.0, 2),
                "ci_high_bps": round(boot["ci_high"] * 10000.0, 2),
                "hac_t_stat": round(float(nw["t_stat"]), 3),
                "p_value": round(float(nw["p_value"]), 6),
                "long_gross_bps": round(long_gross_bps, 2),
                "short_gross_bps": round(short_gross_bps, 2),
                "mean_win_bps": round(float(np.mean(wins) * 10000.0), 2) if len(wins) else 0.0,
                "mean_loss_bps": round(float(np.mean(losses) * 10000.0), 2) if len(losses) else 0.0,
                "p95_bps": round(float(np.percentile(signed_gross, 95) * 10000.0), 2),
                "p05_bps": round(float(np.percentile(signed_gross, 5) * 10000.0), 2),
                "signal_flip_rate": round(turnover_rate, 4),
                "bull_gross_bps": _mean_bps(bull_mask),
                "bear_gross_bps": _mean_bps(bear_mask),
                "high_vol_gross_bps": _mean_bps(hv_mask),
                "low_vol_gross_bps": _mean_bps(lv_mask),
            }
        )
    return rows


def run_matched_random_control(
    df: pd.DataFrame,
    cost_model: Any,
    contract_spec: Dict[str, Any],
    funding_df: Optional[pd.DataFrame],
    target_avg_exposure: float,
    target_trades: int,
    n_draws: int = 50,
    seed: int = 123,
) -> Dict[str, float]:
    """Generate random directional signals matched to target exposure & holding duration."""
    rng = np.random.default_rng(seed)
    n = len(df)
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    avg_hold = max(2, int(n / max(target_trades, 1)))
    p_switch = min(0.5, 1.0 / avg_hold)
    active_prob = min(1.0, max(0.05, target_avg_exposure))

    sharpes: List[float] = []
    nets: List[float] = []
    for _ in range(n_draws):
        arr = np.zeros(n, dtype=np.float64)
        cur = float(rng.choice([-1.0, 1.0])) if rng.random() < active_prob else 0.0
        for t in range(n):
            if rng.random() < p_switch:
                cur = float(rng.choice([-1.0, 1.0])) if rng.random() < active_prob else 0.0
            arr[t] = cur
        sig = pd.Series(arr, index=ts_idx)
        sim = simulate_executable_strategy(df, sig, cost_model, contract_spec=contract_spec, funding_df=funding_df)
        daily = compute_daily_returns(sim["equity_curve"])
        r = daily.to_numpy(dtype=np.float64)
        sh = float((np.mean(r) / np.std(r, ddof=1)) * np.sqrt(365.0)) if len(r) > 5 and np.std(r, ddof=1) > 1e-12 else 0.0
        sharpes.append(sh)
        nets.append(float(sim["net_return_pct"]))

    return {
        "random_mean_net_pct": round(float(np.mean(nets)), 4),
        "random_p95_net_pct": round(float(np.percentile(nets, 95)), 4),
        "random_mean_sharpe": round(float(np.mean(sharpes)), 4),
        "random_p95_sharpe": round(float(np.percentile(sharpes, 95)), 4),
    }


def run_walk_forward(
    df: pd.DataFrame,
    signal: pd.Series,
    cost_model: Any,
    contract_spec: Dict[str, Any],
    funding_df: Optional[pd.DataFrame],
    n_folds: int = 5,
    allow_short: bool = True,
) -> Dict[str, Any]:
    """Chronological 5-fold walk-forward evaluation within Dev+Val (70%)."""
    n = len(df)
    fold_size = n // n_folds
    folds: List[Dict[str, Any]] = []
    pos_folds = 0
    for f in range(n_folds):
        s_idx = f * fold_size
        e_idx = n if f == n_folds - 1 else (f + 1) * fold_size
        sub_df = df.iloc[s_idx:e_idx].copy()
        if len(sub_df) < 30:
            continue
        sub_sig = signal.reindex(pd.DatetimeIndex(sub_df["timestamp"])).fillna(0.0)
        sim = simulate_executable_strategy(
            sub_df, sub_sig, cost_model, contract_spec=contract_spec, funding_df=funding_df, allow_short=allow_short
        )
        perf = compute_performance_suite(sim, n_boot=100, seed=42 + f)
        if perf["net_return_pct"] > 0.0:
            pos_folds += 1
        folds.append(
            {
                "fold": f + 1,
                "start": str(sub_df["timestamp"].iloc[0])[:10],
                "end": str(sub_df["timestamp"].iloc[-1])[:10],
                "net_return_pct": perf["net_return_pct"],
                "sharpe": perf["sharpe"],
                "max_drawdown_pct": perf["max_drawdown_pct"],
            }
        )
    ratio = (pos_folds / len(folds)) if folds else 0.0
    return {"folds": folds, "positive_folds_ratio": round(ratio, 4)}


def run_q01_research(
    registry: ExperimentRegistry,
    manifest: Dict[str, Any],
    kucoin_specs: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Execute complete Q01_TSMOM scientific suite on Dev+Val (70%) with Holdout sealed."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    grid_daily_rets = load_grid_expert_daily_benchmark()
    ema_no_grid = run_ema_without_grid_control()

    # Cache loaded Dev+Val slices and full funding series
    datasets: Dict[Tuple[str, str, str], pd.DataFrame] = {}
    dataset_hashes: Dict[Tuple[str, str, str], str] = {}
    prior_flags: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    funding_map: Dict[str, pd.DataFrame] = {a: load_funding(a) for a in UNIVERSE_ASSETS}

    for asset in UNIVERSE_ASSETS:
        for market, source in (("perp", "binanceusdm"), ("spot", "binance")):
            for tf in ("1h", "4h", "1d"):
                try:
                    full_df = load_dataset(source, market, asset, tf)
                except FileNotFoundError:
                    continue
                dv = split_dataframe(full_df, "dev_val")
                datasets[(market, asset, tf)] = dv
                d_key = f"{source}_{market}_{asset}_{tf}"
                meta = manifest["datasets"].get(d_key, {})
                dataset_hashes[(market, asset, tf)] = meta.get("sha256", "unknown")[:16]
                prior_flags[(market, asset, tf)] = meta.get("splits", {})

    # 1. Event Study across all assets, markets, timeframes, and required lookbacks
    event_study_rows: List[Dict[str, Any]] = []
    for (market, asset, tf), df in sorted(datasets.items()):
        cm = get_cost_model(market, asset, multiplier=1.0)
        for L in TSMOM_LOOKBACKS[tf]:
            if len(df) <= L + 40:
                continue
            rows = run_event_study(df, asset, market, tf, L, EVENT_HORIZONS[tf], cm.effective_one_way_rate)
            event_study_rows.extend(rows)

    if event_study_rows:
        q_vals = benjamini_hochberg([r["p_value"] for r in event_study_rows])
        for r, q in zip(event_study_rows, q_vals):
            r["q_fdr"] = round(q, 6)

    # Helper to register and run a single-asset variant
    variant_records: List[Dict[str, Any]] = []
    sim_cache: Dict[str, Dict[str, Any]] = {}

    def _eval_and_register(
        *,
        variant: str,
        asset: str,
        market: str,
        tf: str,
        params: Dict[str, Any],
        signal: pd.Series,
        allow_short: bool = True,
        cost_mult: float = 1.0,
        lot_free: bool = False,
        extra_sim_kwargs: Optional[Dict[str, Any]] = None,
        notes: str = "",
    ) -> Dict[str, Any]:
        df = datasets[(market, asset, tf)]
        d_hash = dataset_hashes[(market, asset, tf)]
        cm = get_cost_model(market, asset, multiplier=cost_mult)
        spec = kucoin_specs.get(asset, {})
        fdf = funding_map.get(asset) if market == "perp" else None
        sim_kwargs = extra_sim_kwargs or {}

        sim = simulate_executable_strategy(
            df,
            signal,
            cm,
            init_capital=CAPITAL_INITIAL_USDT,
            contract_spec=spec,
            funding_df=fdf,
            allow_short=allow_short,
            lot_free_diagnostic=lot_free,
            **sim_kwargs,
        )
        perf = compute_performance_suite(sim, grid_daily_returns=grid_daily_rets, n_boot=250, seed=42)
        run_key = f"{variant}|{asset}|{market}|{tf}|{json.dumps(params, sort_keys=True)}|m{cost_mult}|lf{lot_free}"
        sim_cache[run_key] = {"sim": sim, "perf": perf, "df": df, "signal": signal, "cm": cm}
        full_params = {**params, "lot_free_diagnostic": lot_free}
        exp_id = compute_experiment_id(
            family="Q01_TSMOM",
            variant=variant,
            dataset_hash=d_hash,
            params=full_params,
            split="dev_val_70pct",
            cost_model=cm.name,
        )
        rec = {
            "experiment_id": exp_id,
            "family": "Q01_TSMOM",
            "variant": variant,
            "asset": asset,
            "market": market,
            "timeframe": tf,
            "split": "dev_val_70pct",
            "dataset_hash": d_hash,
            "params": full_params,
            "cost_model": cm.name,
            "prior_exposure": prior_flags[(market, asset, tf)],
            "metrics": perf,
            "notes": notes,
            "run_key": run_key,
        }
        variant_records.append(rec)
        return {**rec, "sim": sim, "perf": perf}

    # 2. TSM01 Classic Momentum (All lookbacks across 1h, 4h, 1d on Perp & Spot)
    for asset in UNIVERSE_ASSETS:
        for market in ("perp", "spot"):
            allow_short = market == "perp"
            for tf in ("1h", "4h", "1d"):
                if (market, asset, tf) not in datasets:
                    continue
                df = datasets[(market, asset, tf)]
                for L in TSMOM_LOOKBACKS[tf]:
                    if len(df) <= L + 40:
                        continue
                    mom = compute_log_momentum(df["close"], L)
                    sig = direction_from_momentum(mom)
                    if not allow_short:
                        sig = sig.clip(lower=0.0)
                    _eval_and_register(
                        variant="TSM01_CLASSIC",
                        asset=asset,
                        market=market,
                        tf=tf,
                        params={"lookback": L, "cadence": "candle", "exposure": 1.0},
                        signal=sig,
                        allow_short=allow_short,
                        notes="Academic/crypto baseline TSM01 without SL/TP",
                    )

    # Rebalance cadence comparison (daily on 4h/1h, weekly on 1d) on Perp
    cadence_comparisons: List[Dict[str, Any]] = []
    for asset in UNIVERSE_ASSETS:
        for tf, L, cad in (("4h", 84, "daily"), ("1d", 30, "weekly"), ("1h", 168, "daily")):
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            mom = compute_log_momentum(df["close"], L)
            sig = apply_rebalance_cadence(direction_from_momentum(mom), cad, tf)
            res = _eval_and_register(
                variant="TSM01_CADENCE",
                asset=asset,
                market="perp",
                tf=tf,
                params={"lookback": L, "cadence": cad, "exposure": 1.0},
                signal=sig,
                allow_short=True,
                notes=f"Rebalance cadence comparison ({cad})",
            )
            cadence_comparisons.append(
                {
                    "asset": asset,
                    "tf": tf,
                    "lookback": L,
                    "cadence": cad,
                    "net_return_pct": res["perf"]["net_return_pct"],
                    "sharpe": res["perf"]["sharpe"],
                    "annual_turnover": res["perf"]["annual_turnover"],
                    "max_drawdown_pct": res["perf"]["max_drawdown_pct"],
                }
            )

    # 3. TSM02 Neutral Zone (z in {0.25, 0.50, 0.75} on perp 4h L=84 & 1d L=30)
    for asset in UNIVERSE_ASSETS:
        for tf, L in (("4h", 84), ("1d", 30), ("1d", 90)):
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            mom = compute_log_momentum(df["close"], L)
            log_ret = np.log(df["close"] / df["close"].shift(1))
            horizon_vol = log_ret.rolling(L, min_periods=max(10, L // 2)).std() * np.sqrt(L)
            for z_thr in (0.25, 0.50, 0.75):
                sig = direction_from_momentum(mom, neutral_z=z_thr, vol_scale=horizon_vol)
                _eval_and_register(
                    variant="TSM02_NEUTRAL_ZONE",
                    asset=asset,
                    market="perp",
                    tf=tf,
                    params={"lookback": L, "neutral_z": z_thr},
                    signal=sig,
                    allow_short=True,
                )

    # 4. TSM03 Volatility Scaling (10% and 20% annual vol targets, vol floor 10%, cap 1x/2x)
    vol_scaling_diffs: List[Dict[str, Any]] = []
    for asset in UNIVERSE_ASSETS:
        for tf, L in (("4h", 84), ("1d", 30), ("1d", 90)):
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            mom = compute_log_momentum(df["close"], L)
            raw_dir = direction_from_momentum(mom)
            ewma_vol = compute_causal_ewma_vol(df["close"], tf, span=30).clip(lower=0.10)
            for target_vol in (0.10, 0.20):
                scale = (target_vol / ewma_vol).clip(upper=1.5)
                sig = raw_dir * scale
                res = _eval_and_register(
                    variant="TSM03_VOL_SCALING",
                    asset=asset,
                    market="perp",
                    tf=tf,
                    params={"lookback": L, "target_ann_vol": target_vol, "vol_floor": 0.10, "max_lev": 1.5},
                    signal=sig,
                    allow_short=True,
                    notes="Compare directly against TSM01 fixed 1x to isolate sizing vs signal",
                )
                vol_scaling_diffs.append(
                    {
                        "asset": asset,
                        "tf": tf,
                        "lookback": L,
                        "target_vol": target_vol,
                        "sharpe": res["perf"]["sharpe"],
                        "net_return_pct": res["perf"]["net_return_pct"],
                        "max_drawdown_pct": res["perf"]["max_drawdown_pct"],
                        "ret_per_exposure": res["perf"]["return_per_unit_exposure_pct"],
                    }
                )

    # 5. TSM04 Multi-Horizon Ensemble (equal weights across short/med/long)
    ensemble_specs = {
        "1h": [24, 72, 168],
        "4h": [42, 84, 180],
        "1d": [7, 30, 90],
    }
    for asset in UNIVERSE_ASSETS:
        for tf, lbs in ensemble_specs.items():
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            sigs = [direction_from_momentum(compute_log_momentum(df["close"], L)) for L in lbs]
            ens_prop = sum(sigs) / float(len(sigs))
            _eval_and_register(
                variant="TSM04_MULTI_HORIZON",
                asset=asset,
                market="perp",
                tf=tf,
                params={"lookbacks": lbs, "weighting": "equal_consensus_proportional"},
                signal=ens_prop,
                allow_short=True,
            )
            # Also evaluate 1d long horizon ensemble [30, 90, 180]
        if ("perp", asset, "1d") in datasets and len(datasets[("perp", asset, "1d")]) > 220:
            df = datasets[("perp", asset, "1d")]
            lbs_long = [30, 90, 180]
            sigs = [direction_from_momentum(compute_log_momentum(df["close"], L)) for L in lbs_long]
            _eval_and_register(
                variant="TSM04_MULTI_HORIZON",
                asset=asset,
                market="perp",
                tf="1d",
                params={"lookbacks": lbs_long, "weighting": "equal_consensus_proportional"},
                signal=sum(sigs) / 3.0,
                allow_short=True,
            )

    # 6. TSM05 EMA Confirmation (Mom confirmed by EMA50 / EMA200 vs standalone EMA50 / EMA200)
    for asset in UNIVERSE_ASSETS:
        for tf, L in (("4h", 84), ("1d", 30)):
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            mom_dir = direction_from_momentum(compute_log_momentum(df["close"], L))
            ema50 = compute_ema(df["close"], 50)
            ema200 = compute_ema(df["close"], 200)
            ema50_dir = pd.Series(np.where(df["close"] > ema50, 1.0, -1.0), index=df.index).where(ema50.notna(), 0.0)
            ema200_dir = pd.Series(np.where(df["close"] > ema200, 1.0, -1.0), index=df.index).where(ema200.notna(), 0.0)

            # Confirmed signals: active only when momentum agrees with EMA trend
            conf_50 = pd.Series(np.where(mom_dir == ema50_dir, mom_dir, 0.0), index=df.index)
            conf_200 = pd.Series(np.where(mom_dir == ema200_dir, mom_dir, 0.0), index=df.index)

            _eval_and_register(
                variant="TSM05_EMA50_CONFIRM",
                asset=asset,
                market="perp",
                tf=tf,
                params={"lookback": L, "ema": 50},
                signal=conf_50,
            )
            _eval_and_register(
                variant="TSM05_EMA200_CONFIRM",
                asset=asset,
                market="perp",
                tf=tf,
                params={"lookback": L, "ema": 200},
                signal=conf_200,
            )
            # Standalone EMA controls
            _eval_and_register(
                variant="CTRL_EMA50",
                asset=asset,
                market="perp",
                tf=tf,
                params={"ema": 50},
                signal=ema50_dir,
            )
            _eval_and_register(
                variant="CTRL_EMA200",
                asset=asset,
                market="perp",
                tf=tf,
                params={"ema": 200},
                signal=ema200_dir,
            )

    # 7. TSM06 Long-Only (Spot primary) & TSM07 Long/Short (Perp with leg attribution)
    for asset in UNIVERSE_ASSETS:
        for tf, L in (("4h", 84), ("1d", 30), ("1d", 90)):
            if ("spot", asset, tf) in datasets:
                df_s = datasets[("spot", asset, tf)]
                sig_lo = direction_from_momentum(compute_log_momentum(df_s["close"], L)).clip(lower=0.0)
                _eval_and_register(
                    variant="TSM06_LONG_ONLY",
                    asset=asset,
                    market="spot",
                    tf=tf,
                    params={"lookback": L, "long_only": True},
                    signal=sig_lo,
                    allow_short=False,
                )
            if ("perp", asset, tf) in datasets:
                df_p = datasets[("perp", asset, tf)]
                sig_ls = direction_from_momentum(compute_log_momentum(df_p["close"], L))
                _eval_and_register(
                    variant="TSM07_LONG_SHORT",
                    asset=asset,
                    market="perp",
                    tf=tf,
                    params={"lookback": L, "long_short": True},
                    signal=sig_ls,
                    allow_short=True,
                )

    # 8. Mandatory Passive Controls (Buy&Hold, Static Short, Vol-Matched B&H)
    for asset in UNIVERSE_ASSETS:
        for tf in ("4h", "1d"):
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
            bh_sig = pd.Series(1.0, index=ts_idx)
            sh_sig = pd.Series(-1.0, index=ts_idx)
            ewma_vol = compute_causal_ewma_vol(df["close"], tf, span=30).clip(lower=0.10)
            bh_vol15 = (0.15 / ewma_vol).clip(upper=1.5)
            _eval_and_register(variant="CTRL_BUY_HOLD", asset=asset, market="perp", tf=tf, params={"ctrl": "bh"}, signal=bh_sig)
            _eval_and_register(variant="CTRL_STATIC_SHORT", asset=asset, market="perp", tf=tf, params={"ctrl": "short"}, signal=sh_sig)
            _eval_and_register(
                variant="CTRL_VOL_MATCHED_BH", asset=asset, market="perp", tf=tf, params={"ctrl": "bh_vol15"}, signal=bh_vol15
            )

    # Apply per-family BH-FDR across all active Q01 strategy variants (excluding passive/random controls)
    strategy_recs = [r for r in variant_records if r["variant"].startswith("TSM")]
    if strategy_recs:
        q_fdrs = benjamini_hochberg([r["metrics"]["p_value"] for r in strategy_recs])
        for rec, q in zip(strategy_recs, q_fdrs):
            rec["metrics"]["q_fdr"] = round(q, 6)
            rec["classification"] = classify_hypothesis(
                data_sufficient=True,
                n_eff=rec["metrics"]["n_eff_days"],
                net_return_pct=rec["metrics"]["net_return_pct"],
                sharpe=rec["metrics"]["sharpe"],
                sharpe_ci_low=rec["metrics"]["sharpe_ci_low"],
                q_fdr=q,
            )

    for rec in variant_records:
        if rec["variant"].startswith("CTRL_"):
            rec["classification"] = "CONTROL"

    # Rank TSMOM single-asset candidates by Sharpe (and net return) on Dev+Val
    ranked_candidates = sorted(
        strategy_recs,
        key=lambda r: (r["metrics"]["sharpe"], r["metrics"]["net_return_pct"]),
        reverse=True,
    )

    # 9. Deep Validation on Top 4 Candidates: Matched Random Control, Walk-Forward, Cost Stress,
    #    Leverage 2x/3x, Lot-Free Diagnostic, Operational Extensions, NautilusTrader Parity, QuantStats HTML
    deep_validations: List[Dict[str, Any]] = []
    operational_extensions: List[Dict[str, Any]] = []
    leverage_matrix: List[Dict[str, Any]] = []
    cross_engine_parity: List[Dict[str, Any]] = []
    quantstats_reports: List[str] = []

    seen_combos = set()
    top_for_deep: List[Dict[str, Any]] = []
    for rec in ranked_candidates:
        combo = (rec["asset"], rec["market"], rec["timeframe"], rec["variant"])
        if combo in seen_combos:
            continue
        seen_combos.add(combo)
        top_for_deep.append(rec)
        if len(top_for_deep) >= 4:
            break

    for idx_c, rec in enumerate(top_for_deep):
        run_key = rec["run_key"]
        cached = sim_cache[run_key]
        df = cached["df"]
        sig = cached["signal"]
        asset = rec["asset"]
        market = rec["market"]
        tf = rec["timeframe"]
        spec = kucoin_specs.get(asset, {})
        fdf = funding_map.get(asset) if market == "perp" else None
        cm1 = cached["cm"]
        allow_short = market == "perp"

        # Matched random control
        rand_ctrl = run_matched_random_control(
            df,
            cm1,
            spec,
            fdf,
            target_avg_exposure=max(0.2, rec["metrics"]["avg_exposure"]),
            target_trades=max(10, rec["metrics"]["trades"]),
            n_draws=40,
            seed=100 + idx_c,
        )

        # 5-fold chronological walk-forward
        wf = run_walk_forward(df, sig, cm1, spec, fdf, n_folds=5, allow_short=allow_short)

        # Cost stress (1.0x, 1.5x, 2.0x, 3.0x)
        stress_rows: List[Dict[str, Any]] = []
        breakeven_mult = 0.0
        for mult in (1.0, 1.5, 2.0, 3.0):
            cm_m = get_cost_model(market, asset, multiplier=mult)
            s_m = simulate_executable_strategy(df, sig, cm_m, contract_spec=spec, funding_df=fdf, allow_short=allow_short)
            p_m = compute_performance_suite(s_m, n_boot=120, seed=42)
            stress_rows.append(
                {
                    "mult": mult,
                    "net_return_pct": p_m["net_return_pct"],
                    "sharpe": p_m["sharpe"],
                    "max_drawdown_pct": p_m["max_drawdown_pct"],
                }
            )
            if p_m["net_return_pct"] > 0.0:
                breakeven_mult = mult

        # Lot-free normalized diagnostic vs executable 1,000 USDT
        s_lf = simulate_executable_strategy(
            df, sig, cm1, contract_spec=spec, funding_df=fdf, allow_short=allow_short, lot_free_diagnostic=True
        )
        p_lf = compute_performance_suite(s_lf, n_boot=100, seed=42)

        # Leverage 1x, 2x, 3x characterization (Section 9)
        for lev in (1.0, 2.0, 3.0):
            s_lev = simulate_executable_strategy(
                df, sig * lev, cm1, contract_spec=spec, funding_df=fdf, allow_short=allow_short
            )
            p_lev = compute_performance_suite(s_lev, n_boot=120, seed=42)
            leverage_matrix.append(
                {
                    "variant": rec["variant"],
                    "asset": asset,
                    "market": market,
                    "tf": tf,
                    "params": rec["params"],
                    "leverage": lev,
                    "net_return_pct": p_lev["net_return_pct"],
                    "cagr_pct": p_lev["cagr_pct"],
                    "sharpe": p_lev["sharpe"],
                    "max_drawdown_pct": p_lev["max_drawdown_pct"],
                    "liquidated": p_lev["liquidated"],
                    "lot_rejections": s_lev["lot_rejections"],
                }
            )

        # Operational extensions separated from baseline (Section 8)
        atr14 = compute_atr(df, 14)
        vol30 = df["close"].pct_change().rolling(30).std()
        ext_configs = [
            ("EXT_ATR_TRAILING_3X", {"atr_stop_mult": 3.0, "atr_series": atr14}),
            ("EXT_VOL_STOP_2_5X", {"vol_stop_mult": 2.5, "vol_series": vol30}),
            ("EXT_EXP_CAP_0_75X", {"max_exposure": 0.75}),
            ("EXT_CIRCUIT_BREAKER_20", {"dd_circuit_breaker": 0.20, "cooldown_bars": 6}),
        ]
        for ext_name, ext_kw in ext_configs:
            s_ext = simulate_executable_strategy(
                df, sig, cm1, contract_spec=spec, funding_df=fdf, allow_short=allow_short, **ext_kw
            )
            p_ext = compute_performance_suite(s_ext, n_boot=100, seed=42)
            operational_extensions.append(
                {
                    "base_variant": rec["variant"],
                    "asset": asset,
                    "tf": tf,
                    "extension": ext_name,
                    "base_net_pct": rec["metrics"]["net_return_pct"],
                    "ext_net_pct": p_ext["net_return_pct"],
                    "delta_net_pct": round(p_ext["net_return_pct"] - rec["metrics"]["net_return_pct"], 4),
                    "base_sharpe": rec["metrics"]["sharpe"],
                    "ext_sharpe": p_ext["sharpe"],
                    "base_max_dd_pct": rec["metrics"]["max_drawdown_pct"],
                    "ext_max_dd_pct": p_ext["max_drawdown_pct"],
                    "stop_hits": s_ext["stop_hits"],
                    "cb_hits": s_ext["circuit_breaker_hits"],
                }
            )

        # Cross-engine parity: VectorBT vs NautilusTrader
        vbt_res = run_vectorbt_screening(df, sig, tf, init_cash=CAPITAL_INITIAL_USDT, fees=cm1.effective_one_way_rate)
        lb_param = int(rec["params"].get("lookback", 30))
        nt_res = run_nautilus_tsmom_validation(
            df,
            asset=asset,
            timeframe=tf,
            lookback=lb_param,
            allow_short=allow_short,
            init_capital=CAPITAL_INITIAL_USDT,
            taker_fee=cm1.taker_fee,
            maker_fee=cm1.maker_fee,
        )
        parity_delta = round(abs(vbt_res["net_return_pct"] - nt_res["net_return_pct"]), 4)
        cross_engine_parity.append(
            {
                "variant": rec["variant"],
                "asset": asset,
                "market": market,
                "tf": tf,
                "lookback": lb_param,
                "executable_sim_net_pct": rec["metrics"]["net_return_pct"],
                "vectorbt_net_pct": vbt_res["net_return_pct"],
                "nautilus_net_pct": nt_res["net_return_pct"],
                "nautilus_orders_filled": nt_res["orders_filled"],
                "vbt_vs_nt_diff_pct": parity_delta,
                "lot_free_diag_net_pct": p_lf["net_return_pct"],
            }
        )

        # QuantStats HTML tear sheet
        daily_r = compute_daily_returns(cached["sim"]["equity_curve"])
        if len(daily_r) >= 30:
            html_path = REPORTS_DIR / f"q01_{rec['variant']}_{asset}_{market}_{tf}.html"
            try:
                qs.reports.html(
                    daily_r,
                    output=str(html_path),
                    title=f"Q01 TSMOM — {rec['variant']} {asset}/{market} {tf}",
                )
                quantstats_reports.append(str(html_path.relative_to(PROJECT_ROOT)).replace("\\", "/"))
            except Exception:
                pass

        # Final Section 16 classification
        beats_rand = rec["metrics"]["sharpe"] > rand_ctrl["random_p95_sharpe"]
        cls = classify_hypothesis(
            data_sufficient=True,
            n_eff=rec["metrics"]["n_eff_days"],
            net_return_pct=rec["metrics"]["net_return_pct"],
            sharpe=rec["metrics"]["sharpe"],
            sharpe_ci_low=rec["metrics"]["sharpe_ci_low"],
            q_fdr=rec["metrics"].get("q_fdr", 1.0),
            beats_matched_random=beats_rand,
            wf_positive_folds_ratio=wf["positive_folds_ratio"],
            cost_breakeven_mult=breakeven_mult,
            cross_engine_parity_ok=(nt_res["status"] == "OK"),
        )
        rec["classification"] = cls
        deep_validations.append(
            {
                "experiment_id": rec["experiment_id"],
                "variant": rec["variant"],
                "asset": asset,
                "market": market,
                "tf": tf,
                "params": rec["params"],
                "metrics": rec["metrics"],
                "matched_random": rand_ctrl,
                "beats_random_p95": beats_rand,
                "walk_forward": wf,
                "cost_stress": stress_rows,
                "breakeven_cost_mult": breakeven_mult,
                "lot_free_net_pct": p_lf["net_return_pct"],
                "classification": cls,
            }
        )

    # Record all Q01 variants and controls cleanly into central registry with final classifications
    for rec in variant_records:
        is_ctrl = rec["variant"].startswith("CTRL_")
        registry.record(
            family="Q01_TSMOM",
            variant=rec["variant"],
            asset=rec["asset"],
            market=rec["market"],
            timeframe=rec["timeframe"],
            split=rec["split"],
            dataset_hash=rec["dataset_hash"],
            params=rec["params"],
            cost_model=rec["cost_model"],
            prior_exposure=rec["prior_exposure"],
            metrics=rec["metrics"],
            classification=rec.get("classification", "INCONCLUSIVE"),
            decision="CONTROL_BENCHMARK" if is_ctrl else "SCREENED",
            notes=rec.get("notes", ""),
            experiment_id=rec["experiment_id"],
        )

    # 10. TSM08 Multi-Asset Momentum (Equal Weight vs Vol-Normalized vs Riskfolio HRP)
    tsm08_results: List[Dict[str, Any]] = []
    for tf, L in (("4h", 84), ("1d", 30)):
        asset_daily: Dict[str, pd.Series] = {}
        for asset in UNIVERSE_ASSETS:
            if ("perp", asset, tf) not in datasets:
                continue
            df = datasets[("perp", asset, tf)]
            sig = direction_from_momentum(compute_log_momentum(df["close"], L))
            cm = get_cost_model("perp", asset, multiplier=1.0)
            sim = simulate_executable_strategy(
                df, sig, cm, contract_spec=kucoin_specs.get(asset, {}), funding_df=funding_map.get(asset)
            )
            asset_daily[asset] = compute_daily_returns(sim["equity_curve"])

        if len(asset_daily) >= 2:
            ret_df = pd.DataFrame(asset_daily).dropna()
            if len(ret_df) >= 60:
                # Equal Weight
                ew_ret = ret_df.mean(axis=1)
                # Causal Rolling Vol-Normalized (60-day rolling inverse vol weights shifted by 1 day)
                roll_vol = ret_df.rolling(30, min_periods=15).std().shift(1)
                inv_vol = (1.0 / roll_vol.replace(0.0, np.nan)).fillna(0.0)
                w_vol = inv_vol.div(inv_vol.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(1.0 / ret_df.shape[1])
                vn_ret = (ret_df * w_vol).sum(axis=1)

                # Riskfolio HRP causal train (first 50% of ret_df -> applied to remaining)
                split_i = len(ret_df) // 2
                hrp_weights = compute_riskfolio_weights(ret_df.iloc[:split_i], model="HRP")
                w_hrp = pd.Series(hrp_weights)
                hrp_ret = ret_df.iloc[split_i:].mul(w_hrp, axis=1).sum(axis=1)

                for name, s_ret, extra in (
                    ("TSM08_EQUAL_WEIGHT", ew_ret, {"weights": {a: 0.25 for a in ret_df.columns}}),
                    ("TSM08_VOL_NORMALIZED", vn_ret, {"weights": "causal_30d_inv_vol"}),
                    ("TSM08_RISKFOLIO_HRP_OOS", hrp_ret, {"weights": hrp_weights}),
                ):
                    eq = CAPITAL_INITIAL_USDT * (1.0 + s_ret).cumprod()
                    years = max(len(s_ret) / 365.0, 1.0 / 365.0)
                    cagr = ((eq.iloc[-1] / CAPITAL_INITIAL_USDT) ** (1.0 / years) - 1.0) * 100.0
                    sh = float((s_ret.mean() / s_ret.std(ddof=1)) * np.sqrt(365.0)) if s_ret.std(ddof=1) > 1e-12 else 0.0
                    peaks = np.maximum.accumulate(eq.to_numpy())
                    mdd = float(np.min((eq.to_numpy() - peaks) / peaks) * 100.0)
                    nw = newey_west_tstat(s_ret.to_numpy(), max_lag=7)
                    tsm08_results.append(
                        {
                            "variant": name,
                            "timeframe": tf,
                            "lookback": L,
                            "days": len(s_ret),
                            "net_return_pct": round(float((eq.iloc[-1] / CAPITAL_INITIAL_USDT - 1.0) * 100.0), 4),
                            "cagr_pct": round(float(cagr), 4),
                            "sharpe": round(sh, 4),
                            "max_drawdown_pct": round(mdd, 4),
                            "p_value": round(float(nw["p_value"]), 6),
                            "avg_pairwise_corr": round(float(ret_df.corr().values[np.triu_indices(ret_df.shape[1], 1)].mean()), 4),
                            **extra,
                        }
                    )

    # Summarize all strategy variants
    all_strategy_summary = [
        {
            "experiment_id": r["experiment_id"],
            "variant": r["variant"],
            "asset": r["asset"],
            "market": r["market"],
            "timeframe": r["timeframe"],
            "params": r["params"],
            **r["metrics"],
        }
        for r in ranked_candidates
    ]

    controls_summary = [
        {
            "variant": r["variant"],
            "asset": r["asset"],
            "market": r["market"],
            "timeframe": r["timeframe"],
            "params": r["params"],
            **r["metrics"],
        }
        for r in variant_records
        if r["variant"].startswith("CTRL_")
    ]

    output = {
        "family": "Q01_TSMOM",
        "academic_vs_crypto_note": (
            "Moskowitz, Ooi & Pedersen (2012) focuses on monthly/annual multi-asset futures with volatility scaling; "
            "this study separates that academic baseline (1d, 30-365d, L/S vol-scaled) from crypto adaptations (1h/4h, Spot L-only, EMA50/200 confirmation, ATR/Vol stops)."
        ),
        "event_study_count": len(event_study_rows),
        "event_study": event_study_rows,
        "total_variant_experiments": len(variant_records),
        "ranked_strategies": all_strategy_summary,
        "controls": controls_summary,
        "ema_without_grid_control": ema_no_grid,
        "cadence_comparisons": cadence_comparisons,
        "vol_scaling_summary": vol_scaling_diffs,
        "deep_validations": deep_validations,
        "operational_extensions": operational_extensions,
        "leverage_matrix": leverage_matrix,
        "cross_engine_parity": cross_engine_parity,
        "tsm08_multi_asset": tsm08_results,
        "quantstats_reports": quantstats_reports,
    }
    out_path = ARTIFACTS_DIR / "q01_tsmom_results.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return output
