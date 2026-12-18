"""Run the Block 1 Fibonacci retracement study end to end.

Pipeline: load + validate data -> causal swings -> event-driven simulation of
the full grid (S0/S1/S2) -> weekly bootstrap + Holm -> Go/No-Go gates -> tables.

Usage (from this directory):
    py run_backtest.py --data-dir ../../../data/market_cache/kucoin_futures --out-dir output
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from fibo_data import (  # noqa: E402
    Bars,
    build_bars,
    build_funding,
    load_contract_meta,
    ms_to_iso,
)
from fibo_sim import MarketContext, VariantResult, build_context, simulate_variant  # noqa: E402
from fibo_spec import (  # noqa: E402
    ALL_LEVELS,
    BOOTSTRAP_B,
    BOOTSTRAP_SEED,
    FIB_LEVELS,
    HOLM_M,
    LEVEL_NEIGHBOURS,
    LEVEL_TAGS,
    PAIRS,
    PAIR_SYMBOLS,
    PEAK_HOLM_M,
    SCENARIOS,
    TARGETS,
    TIMEFRAMES,
    VARIANT_NAMES,
    VariantSpec,
    all_variants,
    spec_hash,
    variant_by_name,
)
from fibo_stats import (  # noqa: E402
    WeeklyBootstrap,
    block_metrics,
    evaluate_gates,
    holm_bonferroni,
    monotonic_curve,
    opportunity_cost,
    trade_metrics,
)
from fibo_swings import detect_pivots, generate_signals, wilder_atr  # noqa: E402
from fibo_tables import write_table  # noqa: E402

FIB_FAMILY = [f"F{LEVEL_TAGS[lvl]}_{tgt}" for lvl in FIB_LEVELS for tgt in TARGETS]


def level_variant(level: float, target: str) -> str:
    return f"{'F' if level in FIB_LEVELS else 'P'}{LEVEL_TAGS[level]}_{target}"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", default=None)
    p.add_argument("--out-dir", default=str(HERE / "output"))
    p.add_argument("--pairs", default=",".join(PAIRS))
    p.add_argument("--timeframes", default="M15,H1")
    p.add_argument("--scenarios", default="S0,S1,S2")
    p.add_argument("--variants", default="all")
    p.add_argument("--bootstrap", type=int, default=BOOTSTRAP_B)
    p.add_argument("--seed", type=int, default=BOOTSTRAP_SEED)
    p.add_argument("--quick", action="store_true", help="small bootstrap for smoke runs")
    return p.parse_args(argv)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def load_market(data_dir: Path, pairs: Sequence[str], timeframes: Sequence[str]):
    manifest_path = data_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(
            f"manifest not found at {manifest_path}. Run fetch_kucoin_data.py first "
            f"or point --data-dir to a downloaded dataset."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    start_ms = int(manifest["start_ms"])
    market: Dict[Tuple[str, str], dict] = {}
    qualities: List[dict] = []
    end_by_tf: Dict[str, int] = {}
    for tf in timeframes:
        tf_ms = TIMEFRAMES[tf]
        end_ms = int(manifest["timeframes"][tf]["end_ms"])
        end_by_tf[tf] = end_ms
        for pair in pairs:
            symbol = PAIR_SYMBOLS[pair]
            df = pd.read_csv(data_dir / "raw" / "candles" / f"candles_{symbol}_{tf}.csv")
            bars, q = build_bars(df, pair, tf, tf_ms, start_ms, end_ms)
            fund_df = pd.read_csv(data_dir / "raw" / "funding" / f"funding_{symbol}.csv")
            meta_raw = json.loads(
                (data_dir / "raw" / "meta" / f"meta_{symbol}.json").read_text(encoding="utf-8")
            )
            funding, fq = build_funding(fund_df, pair, int(meta_raw.get("funding_interval_ms", 8 * 3600 * 1000)))
            meta = load_contract_meta(data_dir / "raw" / "meta" / f"meta_{symbol}.json", pair)
            exp, pres, pct = funding.coverage(start_ms, end_ms)
            row = {
                "pair": pair,
                "timeframe": tf,
                **q,
                **fq,
                "funding_expected": exp,
                "funding_present": pres,
                "funding_coverage_pct": round(pct * 100, 3),
                "funding_ok": bool(pct >= 0.99),
            }
            qualities.append(row)
            market[(pair, tf)] = {
                "bars": bars,
                "funding": funding,
                "meta": meta,
                "quality": row,
            }
    return market, qualities, start_ms, end_by_tf, manifest


# ---------------------------------------------------------------------------
# Contexts / simulation
# ---------------------------------------------------------------------------
def build_contexts(market: Dict[Tuple[str, str], dict]) -> Dict[Tuple[str, str], MarketContext]:
    contexts: Dict[Tuple[str, str], MarketContext] = {}
    for key, item in market.items():
        bars: Bars = item["bars"]
        atr = wilder_atr(bars)
        pivots = detect_pivots(bars)
        signals = generate_signals(bars, atr, pivots)
        contexts[key] = build_context(bars, item["meta"], item["funding"], signals, atr, pivots)
    return contexts


def run_simulations(
    contexts: Dict[Tuple[str, str], MarketContext],
    pairs: Sequence[str],
    timeframes: Sequence[str],
    scenarios: Sequence[str],
    variants: Sequence[VariantSpec],
) -> Dict[Tuple[str, str, str, str], VariantResult]:
    results: Dict[Tuple[str, str, str, str], VariantResult] = {}
    total = len(scenarios) * len(timeframes) * len(variants) * len(pairs)
    done = 0
    t0 = time.time()
    for scen in scenarios:
        for tf in timeframes:
            for variant in variants:
                for pair in pairs:
                    ctx = contexts[(pair, tf)]
                    results[(scen, tf, variant.name, pair)] = simulate_variant(ctx, variant, scen)
                    done += 1
                if done % 50 == 0 or done == total:
                    print(f"  simulated {done}/{total} runs ({time.time()-t0:.1f}s)", flush=True)
    return results


def aggregate(
    results: Dict[Tuple[str, str, str, str], VariantResult],
    pairs: Sequence[str],
    timeframes: Sequence[str],
    scenarios: Sequence[str],
    variants: Sequence[VariantSpec],
):
    frames: Dict[Tuple[str, str, str], Tuple[pd.DataFrame, Counter, int]] = {}
    pair_counters: Dict[Tuple[str, str, str, str], Counter] = {}
    for scen in scenarios:
        for tf in timeframes:
            for variant in variants:
                res = [results[(scen, tf, variant.name, p)] for p in pairs]
                trades: List[dict] = []
                counters: Counter = Counter()
                n_valid = 0
                for r, pair in zip(res, pairs):
                    trades.extend(r.trades)
                    counters.update(r.counters)
                    pair_counters[(scen, tf, variant.name, pair)] = r.counters
                    n_valid += r.n_valid_signals
                frame = pd.DataFrame(trades)
                frames[(scen, tf, variant.name)] = (frame, counters, n_valid)
    return frames, pair_counters


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def compute_metrics(
    frames: Dict[Tuple[str, str, str], Tuple[pd.DataFrame, Counter, int]],
    boot: Dict[str, WeeklyBootstrap],
) -> Dict[Tuple[str, str, str], dict]:
    metrics: Dict[Tuple[str, str, str], dict] = {}
    for (scen, tf, vname), (frame, counters, n_valid) in frames.items():
        m = trade_metrics(frame)
        sums, counts = boot[tf].per_week(frame)
        st = boot[tf].stats(sums, counts)
        m.update(
            {
                "SE": st["SE"],
                "ci_low": st["ci_low"],
                "ci_high": st["ci_high"],
                "p_raw": st["p_raw"],
                "p_adj": float("nan"),
            }
        )
        m["E_opportunity"] = opportunity_cost(frame, n_valid)
        m["n_signals"] = n_valid
        is_baseline = variant_by_name(vname).is_baseline
        if is_baseline:
            n_orders = counters.get("baseline_signals", 0)
            n_filled = counters.get("baseline_entered", 0)
        else:
            n_orders = counters.get("orders_placed", 0)
            n_filled = counters.get("filled", 0)
        m["n_orders"] = n_orders
        m["fill_rate"] = n_filled / n_orders if n_orders else float("nan")
        m["pct_capped_5x"] = float(frame["capped_5x"].mean()) if len(frame) else 0.0
        m["liquidations"] = counters.get("liquidated", 0)
        m["n_open_end"] = counters.get("open_end", 0)
        metrics[(scen, tf, vname)] = m
    return metrics


def apply_holm_family(
    metrics: Dict[Tuple[str, str, str], dict],
    timeframes: Sequence[str],
    scenarios: Sequence[str],
) -> None:
    for scen in scenarios:
        pvals: Dict[str, float] = {}
        for tf in timeframes:
            for vname in FIB_FAMILY:
                p = metrics.get((scen, tf, vname), {}).get("p_raw", float("nan"))
                if p is not None and np.isfinite(p):
                    pvals[f"{tf}|{vname}"] = float(p)
        adjusted = holm_bonferroni(pvals, m=HOLM_M)
        for key, adj in adjusted.items():
            tf, vname = key.split("|")
            metrics[(scen, tf, vname)]["p_adj"] = adj


def group_by_pair(frame: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    if frame is None or len(frame) == 0 or "pair" not in frame.columns:
        return {}
    return {str(p): sub for p, sub in frame.groupby("pair")}


# ---------------------------------------------------------------------------
# Peak diagnostic
# ---------------------------------------------------------------------------
def build_peak_rows(
    metrics: Dict[Tuple[str, str, str], dict],
    frames: Dict[Tuple[str, str, str], Tuple[pd.DataFrame, Counter, int]],
    boot: Dict[str, WeeklyBootstrap],
    tf: str,
    scenario: str = "S0",
) -> pd.DataFrame:
    # 1) Collect the 3 Fibonacci D-tests for BOTH targets, then Holm with m=6.
    per_target: Dict[str, dict] = {}
    pvals: Dict[str, float] = {}
    for target in TARGETS:
        values = {
            lvl: metrics.get((scenario, tf, level_variant(lvl, target)), {}).get("E_net", float("nan"))
            for lvl in ALL_LEVELS
        }
        mono, _ = monotonic_curve(values)
        dvals: Dict[float, dict] = {}
        for fib in FIB_LEVELS:
            key = (scenario, tf, level_variant(fib, target))
            neigh_keys = [(scenario, tf, level_variant(nb, target)) for nb in LEVEL_NEIGHBOURS[fib]]
            if key not in frames or any(nk not in frames for nk in neigh_keys):
                dvals[fib] = {
                    "D": float("nan"), "D_boot_mean": float("nan"), "D_SE": float("nan"),
                    "D_ci_low": float("nan"), "D_ci_high": float("nan"), "D_p_raw": 1.0,
                }
                continue
            sums, counts = boot[tf].per_week(frames[key][0])
            neigh_s, neigh_c = [], []
            for nk in neigh_keys:
                s, c = boot[tf].per_week(frames[nk][0])
                neigh_s.append(s)
                neigh_c.append(c)
            st = boot[tf].diff_stats(sums, counts, neigh_s, neigh_c)
            dvals[fib] = st
            pvals[f"{target}|{fib}"] = st["D_p_raw"]
        per_target[target] = {"values": values, "mono": mono, "dvals": dvals}
    adjusted = holm_bonferroni(pvals, m=PEAK_HOLM_M)

    rows: List[dict] = []
    for target in TARGETS:
        item = per_target[target]
        values, mono, dvals = item["values"], item["mono"], item["dvals"]
        g2_pass = any(
            np.isfinite(metrics.get((scenario, tf, level_variant(f, target)), {}).get("p_adj", float("nan")))
            and metrics[(scenario, tf, level_variant(f, target))]["p_adj"] < 0.05
            for f in FIB_LEVELS
        )
        peak_sig = any(
            np.isfinite(dvals[f]["D"]) and dvals[f]["D"] > 0 and adjusted.get(f"{target}|{f}", 1.0) < 0.05
            for f in FIB_LEVELS
        )
        if g2_pass and mono and not peak_sig:
            label = "Edge de pullback (operável, sem alegar Fibonacci)"
        elif g2_pass and peak_sig:
            label = "Edge específico de Fibonacci"
        elif g2_pass and not mono and not peak_sig:
            label = "Ruído de nível (cautela)"
        else:
            label = "Sem edge significativo"
        for fib in FIB_LEVELS:
            st = dvals[fib]
            rows.append(
                {
                    "alvo": target,
                    "nivel": fib,
                    "tipo": "Fibonacci",
                    "E_liquida": values[fib],
                    "media_vizinhos": values[fib] - st["D"],
                    "D": st["D"],
                    "D_SE": st["D_SE"],
                    "D_IC95_low": st["D_ci_low"],
                    "D_IC95_high": st["D_ci_high"],
                    "p_bruto": st["D_p_raw"],
                    "p_adj": adjusted.get(f"{target}|{fib}", float("nan")),
                    "monotonico": bool(mono),
                    "pico_significativo": bool(peak_sig),
                    "diagnostico": label,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------
def build_gate_rows(
    metrics: Dict[Tuple[str, str, str], dict],
    frames: Dict[Tuple[str, str, str], Tuple[pd.DataFrame, Counter, int]],
    start_ms: int,
    end_by_tf: Dict[str, int],
    timeframes: Sequence[str],
    scenarios: Sequence[str],
    variants: Sequence[VariantSpec],
    g9_ok: Dict[str, bool],
) -> pd.DataFrame:
    rows: List[dict] = []
    for scen in scenarios:
        for tf in timeframes:
            for variant in variants:
                m0 = metrics[(scen, tf, variant.name)]
                m1 = metrics.get(("S1", tf, variant.name), m0)
                m2 = metrics.get(("S2", tf, variant.name), m0)
                g4_available = ("S1" in scenarios) and ("S2" in scenarios)
                frame = frames[(scen, tf, variant.name)][0]
                counters = frames[(scen, tf, variant.name)][1]
                pair_m = {
                    pair: trade_metrics(
                        group_by_pair(frame).get(pair, frame.iloc[0:0])
                    )
                    for pair in PAIRS
                }
                blocks = block_metrics(frame, start_ms, end_by_tf[tf])
                touched = counters.get("funding_cuts_touched", 0)
                missing = counters.get("funding_cuts_missing", 0)
                touched_cov = 1.0 - (missing / touched) if touched else 1.0
                gates = evaluate_gates(
                    timeframe=tf,
                    m0=m0,
                    m1=m1,
                    m2=m2,
                    pair_metrics=pair_m,
                    blocks=blocks,
                    frame=frame,
                    p_raw=m0["p_raw"],
                    p_adj=m0["p_adj"],
                    se=m0["SE"],
                    ci_low=m0["ci_low"],
                    counters=counters,
                    data_g9_ok=g9_ok[tf],
                    touched_funding_coverage=touched_cov,
                    g4_available=g4_available,
                )
                row = {"variant": variant.name, "timeframe": tf, "scenario": scen}
                for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9"):
                    row[g] = "PASS" if gates[g]["pass"] else "FAIL"
                row["p_adj"] = m0["p_adj"]
                row["E_liquida"] = m0["E_net"]
                row["G2_detalhe"] = gates["G2"]["detail"]
                row["G8_detalhe"] = gates["G8"]["detail"]
                row["classificacao"] = gates["_meta"]["classification"]
                rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------
def t1_table(qualities: List[dict], tf: str) -> pd.DataFrame:
    rows = [q for q in qualities if q["timeframe"] == tf]
    df = pd.DataFrame(rows)
    ordered = [
        "pair", "timeframe", "n_expected", "n_bars", "missing", "missing_pct", "max_gap_bars",
        "duplicates_removed", "out_of_order_fixed", "forming_dropped", "off_grid_dropped",
        "invalid_ohlc_dropped", "zero_volume", "flat_bars", "excluded",
        "funding_expected", "funding_present", "funding_coverage_pct", "funding_ok",
    ]
    for col in ordered:
        if col not in df.columns:
            df[col] = np.nan
    return df[ordered].sort_values("pair")


def t2_table(metrics, frames, tf: str, scen: str, variants: Sequence[VariantSpec]) -> pd.DataFrame:
    rows = []
    for variant in variants:
        m = metrics[(scen, tf, variant.name)]
        rows.append(
            {
                "variant": variant.name,
                "tipo": variant.kind,
                "nivel": variant.level if variant.level is not None else "",
                "alvo": variant.target,
                "n_sinais_validos": m["n_signals"],
                "n_ordens": m["n_orders"],
                "n_trades": m["n_trades"],
                "fill_rate": m["fill_rate"],
                "win_rate": m["win_rate"],
                "payoff": m["payoff"],
                "E_bruta": m["E_gross"],
                "E_liquida": m["E_net"],
                "E_oportunidade": m["E_opportunity"],
                "PF": m["PF"],
                "retorno_liquido_%": m["return_pct"],
                "max_drawdown_%": m["max_dd_pct"],
                "Sharpe": m["sharpe"],
                "Calmar": m["calmar"],
                "pct_capped_5x": m["pct_capped_5x"],
                "liquidacoes": m["liquidations"],
                "n_open_end": m["n_open_end"],
                "SE": m["SE"],
                "IC95_low": m["ci_low"],
                "IC95_high": m["ci_high"],
                "p_bruto": m["p_raw"],
                "p_adj": m["p_adj"],
            }
        )
    return pd.DataFrame(rows)


def t3_table(
    metrics,
    frames,
    tf: str,
    variants: Sequence[VariantSpec],
    pairs: Sequence[str],
    pair_counters: Optional[Dict[Tuple[str, str, str, str], Counter]] = None,
) -> pd.DataFrame:
    rows = []
    for variant in variants:
        frame = frames[("S0", tf, variant.name)][0]
        for pair in pairs:
            sub = frame[frame["pair"] == pair] if len(frame) and "pair" in frame.columns else frame.iloc[0:0]
            m = trade_metrics(sub)
            f1 = frames.get(("S1", tf, variant.name), (frame, None, 0))[0]
            f2 = frames.get(("S2", tf, variant.name), (frame, None, 0))[0]
            sub1 = f1[f1["pair"] == pair] if len(f1) and "pair" in f1.columns else f1.iloc[0:0]
            sub2 = f2[f2["pair"] == pair] if len(f2) and "pair" in f2.columns else f2.iloc[0:0]
            rows.append(
                {
                    "variant": variant.name,
                    "pair": pair,
                    "n_trades": m["n_trades"],
                    "win_rate": m["win_rate"],
                    "E_bruta": m["E_gross"],
                    "E_liquida": m["E_net"],
                    "E_liquida_S1": float(np.mean(sub1["R_net"])) if len(sub1) else float("nan"),
                    "E_liquida_S2": float(np.mean(sub2["R_net"])) if len(sub2) else float("nan"),
                    "PF": m["PF"],
                    "retorno_%": m["return_pct"],
                    "max_dd_%": m["max_dd_pct"],
                    "Sharpe": m["sharpe"],
                    "Calmar": m["calmar"],
                    "pct_capped_5x": float(sub["capped_5x"].mean()) if len(sub) else 0.0,
                    "liquidacoes": int(sub["liquidated"].sum()) if len(sub) else 0,
                    "n_open_end": int(
                        pair_counters.get(("S0", tf, variant.name, pair), Counter()).get("open_end", 0)
                    )
                    if pair_counters
                    else 0,
                }
            )
    return pd.DataFrame(rows)


def t4_table(frames, tf: str, variants: Sequence[VariantSpec]) -> pd.DataFrame:
    rows = []
    for variant in variants:
        frame = frames[("S0", tf, variant.name)][0]
        if len(frame) == 0:
            rows.append({"variant": variant.name})
            continue
        risk = frame["effective_risk"].to_numpy(dtype=float)
        maker = float(np.mean(frame["maker_fee"].to_numpy(dtype=float) / risk))
        taker = float(np.mean(frame["taker_fee"].to_numpy(dtype=float) / risk))
        slip = float(np.mean(frame["slippage_cost"].to_numpy(dtype=float) / risk))
        funding = float(np.mean(frame["funding_cost"].to_numpy(dtype=float) / risk))
        total_cost = float(
            np.sum(frame["maker_fee"] + frame["taker_fee"] + frame["slippage_cost"] + frame["funding_cost"])
        )
        notional = float(np.sum(frame["notional"]))
        rows.append(
            {
                "variant": variant.name,
                "maker_R": maker,
                "taker_R": taker,
                "slippage_R": slip,
                "funding_R": funding,
                "total_R": maker + taker + slip + funding,
                "custo_%_notional": total_cost / notional * 100 if notional else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def t5_table(frames, start_ms: int, end_ms: int, tf: str, variants: Sequence[VariantSpec]) -> pd.DataFrame:
    rows = []
    for variant in variants:
        frame = frames[("S0", tf, variant.name)][0]
        for block in block_metrics(frame, start_ms, end_ms):
            rows.append(
                {
                    "variant": variant.name,
                    "bloco": block["block"],
                    "inicio": ms_to_iso(block["start"]),
                    "fim": ms_to_iso(block["end"]),
                    "n": block["n"],
                    "E_liquida": block["E_net"],
                }
            )
    return pd.DataFrame(rows)


def t6_table(metrics, tf: str) -> pd.DataFrame:
    rows = []
    for target in TARGETS:
        for level in ALL_LEVELS:
            name = level_variant(level, target)
            m = metrics.get(("S0", tf, name))
            if m is None:
                continue
            rows.append(
                {
                    "alvo": target,
                    "nivel": level,
                    "tipo": "Fibonacci" if level in FIB_LEVELS else "Placebo",
                    "variant": name,
                    "n_trades": m["n_trades"],
                    "E_bruta": m["E_gross"],
                    "E_liquida": m["E_net"],
                }
            )
    return pd.DataFrame(rows)


def t8_table(metrics, tf: str, variants: Sequence[VariantSpec]) -> pd.DataFrame:
    base = {
        name: metrics.get(("S0", tf, name), {}).get("E_net", float("nan"))
        for name in ("BASE_A", "BASE_A_1R", "BASE_B")
    }
    rows = []
    for variant in variants:
        m = metrics[("S0", tf, variant.name)]
        rows.append(
            {
                "variant": variant.name,
                "tipo": variant.kind,
                "n_trades": m["n_trades"],
                "E_liquida": m["E_net"],
                "delta_vs_BASE_A": m["E_net"] - base["BASE_A"],
                "delta_vs_BASE_A_1R": m["E_net"] - base["BASE_A_1R"],
                "delta_vs_BASE_B": m["E_net"] - base["BASE_B"],
                "PF": m["PF"],
                "retorno_%": m["return_pct"],
                "max_dd_%": m["max_dd_pct"],
                "Sharpe": m["sharpe"],
            }
        )
    return pd.DataFrame(rows)


def t10_table(frames, tf: str, variants: Sequence[VariantSpec]) -> pd.DataFrame:
    keys = [
        "signals_valid", "signal_invalid_gap_in_formation", "signal_invalid_origin_violated",
        "signal_invalid_close_below_0786", "signal_invalid_close_above_0786",
        "signal_invalid_extreme_not_absolute_max", "signal_invalid_extreme_not_absolute_min",
        "signal_invalid_duration", "signal_invalid_amplitude_atr", "signal_invalid_degenerate_swing",
        "discard_level_touched", "discard_degenerate", "discard_invalid_price", "discard_min_lot",
        "discard_liq_ineligible", "discard_position_open", "orders_placed", "filled", "closed",
        "open_end", "pending_end", "cancel_break_extreme", "cancel_0786", "cancel_expiry",
        "cancel_new_swing", "cancel_opposite_pivot", "cancel_gap", "fill_stop_same_bar",
        "stop_target_same_bar", "gap_exec", "gap_entry", "gap_during_position_bars",
        "zero_vol_exit", "liquidated", "funding_cuts_touched", "funding_cuts_missing",
        "discard_baseline_reval_stop", "discard_baseline_reval_0786",
        "discard_baseline_reval_target", "discard_baseline_1r", "discard_baseline_gap",
        "baseline_signals", "baseline_entered", "baseline_discard_position_open",
    ]
    rows = []
    for variant in variants:
        counters = frames[("S0", tf, variant.name)][1]
        n = counters.get("closed", 0)
        row = {"variant": variant.name}
        for key in keys:
            row[key] = int(counters.get(key, 0))
        row["pct_ambiguidade"] = (
            (counters.get("fill_stop_same_bar", 0) + counters.get("stop_target_same_bar", 0)) / n if n else 0.0
        )
        row["pct_fill_stop"] = counters.get("fill_stop_same_bar", 0) / n if n else 0.0
        row["pct_stop_target"] = counters.get("stop_target_same_bar", 0) / n if n else 0.0
        row["pct_gap_exec"] = counters.get("gap_exec", 0) / n if n else 0.0
        row["pct_gap_during_position"] = counters.get("gap_during_position_bars", 0) / n if n else 0.0
        row["pct_liquidacao"] = counters.get("liquidated", 0) / n if n else 0.0
        rows.append(row)
    return pd.DataFrame(rows)


def t12_summary(gates: pd.DataFrame, timeframes: Sequence[str], scenarios: Sequence[str]) -> pd.DataFrame:
    rank = {
        "Go Bloco 1": 3,
        "Inconclusivo por poder amostral": 2,
        "Inconclusivo": 1,
        "No-Go": 0,
    }
    rows = []
    for scen in scenarios:
        for tf in list(timeframes) + ["AMBOS"]:
            sub = gates[(gates["scenario"] == scen) & (gates["timeframe"] == tf)] if tf != "AMBOS" else gates[gates["scenario"] == scen]
            if len(sub) == 0:
                continue
            counts = sub["classificacao"].value_counts().to_dict()
            best = max(sub["classificacao"], key=lambda x: rank.get(x, -1))
            best_variants = sorted(sub.loc[sub["classificacao"] == best, "variant"].unique().tolist())
            rows.append(
                {
                    "scenario": scen,
                    "timeframe": tf,
                    "n_variantes": int(len(sub)),
                    "Go": counts.get("Go Bloco 1", 0),
                    "Inconclusivo_poder": counts.get("Inconclusivo por poder amostral", 0),
                    "Inconclusivo": counts.get("Inconclusivo", 0),
                    "No_Go": counts.get("No-Go", 0),
                    "melhor_classificacao": best,
                    "melhores_variantes": ",".join(best_variants),
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_reproducibility(
    out_dir: Path,
    manifest: dict,
    data_dir: Path,
    start_ms: int,
    end_by_tf: Dict[str, int],
    bootstrap_b: int,
    seed: int,
) -> None:
    code_files = sorted(p for p in HERE.rglob("*.py") if "__pycache__" not in p.parts)
    data_files: Dict[str, str] = {}
    for rel in sorted(manifest.get("files", {})):
        path = data_dir / rel
        if path.exists():
            data_files[rel] = sha256(path)
    payload = {
        "spec_hash": spec_hash(),
        "bootstrap_B": bootstrap_b,
        "bootstrap_seed": seed,
        "period_start_ms": start_ms,
        "period_start_iso": ms_to_iso(start_ms),
        "end_by_timeframe": {tf: {"ms": end, "iso": ms_to_iso(end)} for tf, end in end_by_tf.items()},
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "code_sha256": {str(p.relative_to(HERE)): sha256(p) for p in code_files},
        "data_sha256": data_files,
        "manifest_sha256": sha256(data_dir / "manifest.json") if (data_dir / "manifest.json").exists() else None,
    }
    (out_dir / "reproducibility.json").write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


CONVENTIONS_MD = """# Fibonacci retracement study - output conventions

* `E_bruta` uses ideal exit prices (target, stop, or the gapped open at the stop),
  before fees, slippage and funding.
* `E_liquida = E_bruta - (taxas_R + slippage_R + funding_R)` holds trade by trade.
* `E_oportunidade = sum(R_liquida) / n_sinais_validos`, where `n_sinais_validos`
  is the number of swings that passed every validity rule of Section 3.2 for the
  pair/timeframe (unfilled signals count as 0R).
* `p_bruto` is the one-sided weekly-block bootstrap p-value for `H0: E <= 0`
  (`(1 + #{E* <= 0}) / (B + 1)`); `p_adj` is Holm-Bonferroni over the primary
  family of 12 (3 Fibonacci levels x 2 targets x 2 timeframes).
* Weeks are calendar weeks (Monday 00:00 UTC). Empty and partial weeks are
  included and the same week draws are shared by every variant.
* `retorno_%`, `max_dd_%`, `Sharpe` and `Calmar` use the fixed 10,000 USDT base
  (no compounding). Sharpe is daily and annualised by sqrt(365).
* Trades still open at the end of the history are excluded from the metrics and
  counted as `n_open_end`.
* Liquidation loss follows the spec's simplified model: initial margin +
  liquidation fee (+ funding accrued until the liquidation bar).
"""


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    t_start = time.time()
    data_dir = Path(args.data_dir) if args.data_dir else Path(
        HERE / ".." / ".." / "data" / "market_cache" / "kucoin_futures"
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
    timeframes = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    variants = all_variants() if args.variants == "all" else [variant_by_name(v.strip()) for v in args.variants.split(",")]
    bootstrap_b = 500 if args.quick else int(args.bootstrap)
    seed = int(args.seed)

    print(f"spec hash: {spec_hash()}", flush=True)
    print(f"data dir : {data_dir.resolve()}", flush=True)
    print(f"out dir  : {out_dir.resolve()}", flush=True)

    print("[1/7] loading and validating data ...", flush=True)
    market, qualities, start_ms, end_by_tf, manifest = load_market(data_dir, pairs, timeframes)
    g9_ok = {}
    for tf in timeframes:
        rows = [q for q in qualities if q["timeframe"] == tf]
        g9_ok[tf] = all((not q["excluded"]) and q["funding_ok"] for q in rows)
    print(f"  period: {ms_to_iso(start_ms)} -> { {k: ms_to_iso(v) for k, v in end_by_tf.items()} }", flush=True)

    print("[2/7] causal swings ...", flush=True)
    contexts = build_contexts(market)
    for key, ctx in contexts.items():
        valid = sum(1 for s in ctx.signals if s.valid)
        print(f"  {key[0]:<15} {key[1]:<4} sinais válidos={valid:<6} candidatos={len(ctx.signals)}", flush=True)

    print("[3/7] simulating the grid ...", flush=True)
    results = run_simulations(contexts, pairs, timeframes, scenarios, variants)

    print("[4/7] aggregating ...", flush=True)
    frames, pair_counters = aggregate(results, pairs, timeframes, scenarios, variants)

    print("[5/7] bootstrap + Holm ...", flush=True)
    boot = {
        tf: WeeklyBootstrap.build(start_ms, end_by_tf[tf], B=bootstrap_b, seed=seed) for tf in timeframes
    }
    metrics = compute_metrics(frames, boot)
    apply_holm_family(metrics, timeframes, scenarios)

    print("[6/7] gates ...", flush=True)
    gates = build_gate_rows(
        metrics, frames, start_ms, end_by_tf, timeframes, scenarios, variants, g9_ok
    )

    print("[7/7] writing tables ...", flush=True)
    for tf in timeframes:
        write_table(t1_table(qualities, tf), out_dir, f"T1_data_quality_{tf}", f"T1 - qualidade de dados - {tf}")
        for scen in scenarios:
            write_table(
                t2_table(metrics, frames, tf, scen, variants),
                out_dir,
                f"T2_cesta_{tf}_{scen}",
                f"T2 - cesta consolidada - {tf} - {scen}",
            )
        if "S0" in scenarios:
            write_table(t3_table(metrics, frames, tf, variants, pairs, pair_counters), out_dir, f"T3_por_par_{tf}", f"T3 - por par - {tf} - S0")
            write_table(t4_table(frames, tf, variants), out_dir, f"T4_custos_{tf}", f"T4 - decomposição de custos - {tf} - S0")
            write_table(t5_table(frames, start_ms, end_by_tf[tf], tf, variants), out_dir, f"T5_blocos_{tf}", f"T5 - blocos temporais - {tf} - S0")
            write_table(t6_table(metrics, tf), out_dir, f"T6_curva_niveis_{tf}", f"T6 - curva por nível x alvo - {tf} - S0")
            write_table(build_peak_rows(metrics, frames, boot, tf), out_dir, f"T7_pico_local_{tf}", f"T7 - diagnóstico de pico local - {tf} - S0")
            write_table(t8_table(metrics, tf, variants), out_dir, f"T8_baselines_{tf}", f"T8 - comparação com baselines - {tf} - S0")
            write_table(t10_table(frames, tf, variants), out_dir, f"T10_funil_{tf}", f"T10 - funil de sinais - {tf} - S0")
        write_table(
            gates[gates["timeframe"] == tf],
            out_dir,
            f"T12_gates_{tf}",
            f"T12 - gates G1-G9 (S0/S1/S2) - {tf}",
        )
    write_table(t12_summary(gates, timeframes, scenarios), out_dir, "T12_resumo", "T12 - resumo das classificações")

    all_trades = []
    for scen in scenarios:
        for tf in timeframes:
            for variant in variants:
                frame = frames[(scen, tf, variant.name)][0]
                if len(frame):
                    all_trades.append(frame)
    if all_trades:
        pd.concat(all_trades, ignore_index=True).to_csv(out_dir / "trade_log.csv", index=False)
        for scen in scenarios:
            sub = [frames[(scen, tf, v.name)][0] for tf in timeframes for v in variants]
            sub = [s for s in sub if len(s)]
            if sub:
                pd.concat(sub, ignore_index=True).to_csv(out_dir / f"trade_log_{scen}.csv", index=False)

    write_reproducibility(out_dir, manifest, data_dir, start_ms, end_by_tf, bootstrap_b, seed)
    (out_dir / "README.md").write_text(CONVENTIONS_MD, encoding="utf-8")

    print("\n=== classification summary (S0) ===", flush=True)
    summary = t12_summary(gates, timeframes, scenarios)
    print(summary.to_string(index=False), flush=True)
    print(f"\ndone in {time.time()-t_start:.1f}s -> {out_dir.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
