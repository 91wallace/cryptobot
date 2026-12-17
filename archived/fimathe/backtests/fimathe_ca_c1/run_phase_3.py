"""Phase 3 orchestrator for Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1, v3.0.0):
5-year Gold (XAUUSD) & Forex (EURUSD, GBPUSD) validation with HistData Bid/Ask spreads,
DST-aware IANA sessions, PCM M1/M5/M15, Flips V0..V3, Tick Touch vs Close, and BH-FDR.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKTESTS_DIR = ROOT_DIR / "backtests"
if str(BACKTESTS_DIR) not in sys.path:
    sys.path.insert(0, str(BACKTESTS_DIR))

_APEX_DIR = BACKTESTS_DIR / "apex_dinamics"
if str(_APEX_DIR) not in sys.path:
    sys.path.insert(0, str(_APEX_DIR))

from event_study import apply_bh_fdr, stationary_bootstrap_ci  # noqa: E402

from fimathe_ca_c1.engine import run_fx_backtest  # noqa: E402
from fimathe_ca_c1.event_study import (  # noqa: E402
    run_fx_event_study,
    run_fx_pcm_sequential_random_control,
    run_tick_touch_vs_close_study,
)
from fimathe_ca_c1.forex_data import (  # noqa: E402
    aggregate_fx_ohlcv_causal,
    fetch_histdata_m1,
    fetch_histdata_ticks_and_spreads,
)
from fimathe_ca_c1.markets import FX_METAL_SPECS  # noqa: E402
from fimathe_ca_c1.state_machine import FimatheConfig  # noqa: E402

FIMATHE_DIR = Path(__file__).resolve().parent
CONFIGS_DIR = FIMATHE_DIR / "configs"
RESULTS_DIR = FIMATHE_DIR / "results"


def _compact_fx(res: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "config_hash": res["config_hash"],
        "eval_window": res["eval_window"],
        "metrics": res["metrics"],
        "equity_curve_summary": res["equity_curve_summary"],
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)

    # Preserve Phase 1 & Phase 2 baseline hashes
    p1_hash = FimatheConfig().config_hash()
    p2_pcm_hash = FimatheConfig(
        backtester_version="2.0.0",
        mode="PCM",
        kid_bengala_enabled=True,
        breakout_action="ESPERAR_RETORNO_CAIXA",
        wait_return_max_bars=12,
    ).config_hash()
    assert p1_hash == "a525ccc4dd5afe8e", f"Phase 1 hash drifted: {p1_hash}"
    assert p2_pcm_hash == "ad8d269f90609574", f"Phase 2 hash drifted: {p2_pcm_hash}"

    # ------------------------------------------------------------------
    # 1. Data Acquisition (2021..2025 M1 + Real Bid/Ask Ticks) & Audits
    # ------------------------------------------------------------------
    years = (2021, 2022, 2023, 2024, 2025)
    tick_months_by_pair = {
        "XAUUSD": ((2025, 1), (2025, 2), (2025, 3)),
        "EURUSD": ((2025, 1), (2025, 2)),
        "GBPUSD": ((2025, 1), (2025, 2)),
    }

    fx_data: Dict[str, Dict[str, Any]] = {}
    dataset_audits: Dict[str, Any] = {}
    xau_ticks_gz_path: Path | None = None

    for pair in ("XAUUSD", "EURUSD", "GBPUSD"):
        spec = FX_METAL_SPECS[pair]
        df_m1, rep_m1 = fetch_histdata_m1(pair, years=years)
        df_m5, rep_m5 = aggregate_fx_ohlcv_causal(df_m1, "5m", pair)
        df_m15, rep_m15 = aggregate_fx_ohlcv_causal(df_m1, "15m", pair)

        tk_path, sp_by_hr, tk_summary = fetch_histdata_ticks_and_spreads(
            pair,
            tick_months_by_pair[pair],
            keep_ticks_csv=(pair == "XAUUSD"),
        )
        if pair == "XAUUSD":
            xau_ticks_gz_path = tk_path

        n1, n5, n15 = len(df_m1), len(df_m5), len(df_m15)
        fx_data[pair] = {
            "spec": spec,
            "spread_by_hour": sp_by_hr,
            "spread_summary": tk_summary,
            "M1": {"df": df_m1, "i_dev": int(n1 * 0.50), "i_val": int(n1 * 0.70)},
            "M5": {"df": df_m5, "i_dev": int(n5 * 0.50), "i_val": int(n5 * 0.70)},
            "M15": {"df": df_m15, "i_dev": int(n15 * 0.50), "i_val": int(n15 * 0.70)},
        }
        dataset_audits[pair] = {
            "instrument_spec": asdict(spec),
            "M1": rep_m1,
            "M5": rep_m5,
            "M15": rep_m15,
            "observed_bid_ask_spreads": tk_summary,
            "splits": {
                "M1": {"total": n1, "dev_end": int(n1 * 0.50), "val_end": int(n1 * 0.70), "frozen_test_reserved": n1 - int(n1 * 0.70)},
                "M5": {"total": n5, "dev_end": int(n5 * 0.50), "val_end": int(n5 * 0.70), "frozen_test_reserved": n5 - int(n5 * 0.70)},
                "M15": {"total": n15, "dev_end": int(n15 * 0.50), "val_end": int(n15 * 0.70), "frozen_test_reserved": n15 - int(n15 * 0.70)},
            },
        }

    # Save Forex/Metal reference configs manifest
    fx_manifest = {
        "phase": 3,
        "backtester_version": "3.0.0",
        "phase1_hash_preserved": p1_hash,
        "phase2_pcm_hash_preserved": p2_pcm_hash,
        "instruments": {k: asdict(FX_METAL_SPECS[k]) for k in ("XAUUSD", "EURUSD", "GBPUSD")},
    }
    (CONFIGS_DIR / "fimathe_ca_c1_fx_metals.json").write_text(
        json.dumps(fx_manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (RESULTS_DIR / "phase_3_1_datasets_and_spreads.json").write_text(
        json.dumps(dataset_audits, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ------------------------------------------------------------------
    # 2. Event Study (Dev+Val 70% only): CA+C1 vs CA-only vs Random vs Donchian + DST vs Fixed UTC
    # ------------------------------------------------------------------
    es_out: Dict[str, Any] = {}
    for pair in ("XAUUSD", "EURUSD", "GBPUSD"):
        pd_info = fx_data[pair]
        spec = pd_info["spec"]
        sp_hr = pd_info["spread_by_hour"]
        es_out[pair] = {}
        for tf_lbl, tf_code in (("M5", "5m"), ("M15", "15m")):
            df_tf = pd_info[tf_lbl]["df"]
            i_val = pd_info[tf_lbl]["i_val"]
            for mode in ("ABERTURA_DIA", "TRES_SESSOES"):
                cfg_es = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode=mode)
                es_dst = run_fx_event_study(df_tf, cfg_es, spec, sp_hr, 0, i_val, use_fixed_utc_anchors=False)
                es_out[pair][f"{tf_lbl}_{mode}_DST"] = es_dst
                if tf_lbl == "M5":
                    es_utc = run_fx_event_study(df_tf, cfg_es, spec, sp_hr, 0, i_val, use_fixed_utc_anchors=True)
                    es_out[pair][f"{tf_lbl}_{mode}_FIXED_UTC_CTRL"] = {
                        "ca_c1_all": es_utc["ca_c1_all"],
                        "by_session": es_utc["by_session"],
                    }

    (RESULTS_DIR / "phase_3_2_event_study.json").write_text(
        json.dumps(es_out, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ------------------------------------------------------------------
    # 3. Canonical Baselines (Dev+Val 70%): ABERTURA_DIA, TRES_SESSOES, PCM (M1/M5/M15, K0 vs K3_12)
    # ------------------------------------------------------------------
    baselines_out: Dict[str, Any] = {}
    baseline_family: List[Dict[str, Any]] = []
    baseline_pvals: List[float] = []

    for pair in ("XAUUSD", "EURUSD", "GBPUSD"):
        pd_info = fx_data[pair]
        spec = pd_info["spec"]
        sp_hr = pd_info["spread_by_hour"]
        baselines_out[pair] = {}

        # ABERTURA_DIA & TRES_SESSOES on M5, M15 (TP1, V0 no flips)
        for tf_lbl, tf_code in (("M5", "5m"), ("M15", "15m")):
            df_tf = pd_info[tf_lbl]["df"]
            i_val = pd_info[tf_lbl]["i_val"]
            for mode in ("ABERTURA_DIA", "TRES_SESSOES"):
                cfg_b = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode=mode)
                r = run_fx_backtest(df_tf, cfg_b, spec, sp_hr, 0, i_val)
                boot = stationary_bootstrap_ci(np.array(r["r_multiples"], dtype=np.float64), avg_block_len=12, n_boot=500, seed=42)
                p_gt = boot.get("p_mean_gt_0")
                p_one = max(0.002, 1.0 - float(p_gt)) if p_gt is not None else 1.0
                key = f"{mode}_{tf_lbl}"
                baselines_out[pair][key] = {**_compact_fx(r), "bootstrap_net_r": boot, "p_one_sided_raw": round(p_one, 4)}
                baseline_pvals.append(p_one)
                baseline_family.append({"pair": pair, "key": key, "res": baselines_out[pair][key]})

        # PCM on M1, M5, M15: K0_LEGACY vs K3_WAIT_EXP_12 + sequential random control
        for tf_lbl, tf_code in (("M1", "1m"), ("M5", "5m"), ("M15", "15m")):
            df_tf = pd_info[tf_lbl]["df"]
            i_val = pd_info[tf_lbl]["i_val"]
            for pol_lbl, max_wait in (("PCM_K0", None), ("PCM_K3_12", 12)):
                cfg_p = FimatheConfig(
                    backtester_version="3.0.0",
                    symbol=pair,
                    timeframe=tf_code,
                    mode="PCM",
                    breakout_action="ESPERAR_RETORNO_CAIXA",
                    wait_return_max_bars=max_wait,
                )
                r = run_fx_backtest(df_tf, cfg_p, spec, sp_hr, 0, i_val)
                boot = stationary_bootstrap_ci(np.array(r["r_multiples"], dtype=np.float64), avg_block_len=12, n_boot=500, seed=42)
                p_gt = boot.get("p_mean_gt_0")
                p_one = max(0.002, 1.0 - float(p_gt)) if p_gt is not None else 1.0
                seq_ctrl = None
                if pol_lbl == "PCM_K3_12":
                    seeds_ctrl = (42,) if tf_lbl == "M1" else (42, 43, 44)
                    seq_ctrl = run_fx_pcm_sequential_random_control(df_tf, cfg_p, spec, sp_hr, 0, i_val, seeds=seeds_ctrl)
                key = f"{pol_lbl}_{tf_lbl}"
                baselines_out[pair][key] = {
                    **_compact_fx(r),
                    "bootstrap_net_r": boot,
                    "p_one_sided_raw": round(p_one, 4),
                    "sequential_random_control": seq_ctrl,
                }
                baseline_pvals.append(p_one)
                baseline_family.append({"pair": pair, "key": key, "res": baselines_out[pair][key]})

    fdr_base = apply_bh_fdr(baseline_pvals, alpha=0.10)
    for item, fdr_d in zip(baseline_family, fdr_base):
        item["res"]["fdr"] = fdr_d

    (RESULTS_DIR / "phase_3_3_baselines_fx_metals.json").write_text(
        json.dumps(baselines_out, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ------------------------------------------------------------------
    # 4. Flips V0..V3 (ABERTURA_DIA & TRES_SESSOES on M5, M15) + Tick Touch vs Close
    # ------------------------------------------------------------------
    flip_specs = {
        "V0_NO_FLIP": {"flip_on_stop": "DESATIVADO", "flip_on_post_take": "DESATIVADO"},
        "V1_STOP_TAKE1": {"flip_on_stop": "ATIVO_TAKE_1_EMPATE", "flip_on_post_take": "DESATIVADO"},
        "V2_STOP_TAKE2": {"flip_on_stop": "ATIVO_TAKE_2", "flip_on_post_take": "DESATIVADO"},
        "V3_POST_TAKE1": {"flip_on_stop": "DESATIVADO", "flip_on_post_take": "ATIVO_ROMPIMENTO_OPOSTO"},
    }
    flips_out: Dict[str, Any] = {}
    flip_family: List[Dict[str, Any]] = []
    flip_pvals: List[float] = []

    for pair in ("XAUUSD", "EURUSD", "GBPUSD"):
        pd_info = fx_data[pair]
        spec = pd_info["spec"]
        sp_hr = pd_info["spread_by_hour"]
        flips_out[pair] = {}
        for tf_lbl, tf_code in (("M5", "5m"), ("M15", "15m")):
            df_tf = pd_info[tf_lbl]["df"]
            i_val = pd_info[tf_lbl]["i_val"]
            for mode in ("ABERTURA_DIA", "TRES_SESSOES"):
                for v_lbl, f_kwargs in flip_specs.items():
                    key = f"{mode}_{tf_lbl}_{v_lbl}"
                    if v_lbl == "V0_NO_FLIP":
                        base_entry = baselines_out[pair][f"{mode}_{tf_lbl}"]
                        flips_out[pair][key] = base_entry
                        flip_pvals.append(base_entry["p_one_sided_raw"])
                        flip_family.append({"pair": pair, "key": key, "res": flips_out[pair][key]})
                        continue
                    cfg_f = FimatheConfig(
                        backtester_version="3.0.0",
                        symbol=pair,
                        timeframe=tf_code,
                        mode=mode,
                        flip_on_stop=f_kwargs["flip_on_stop"],
                        flip_on_post_take=f_kwargs["flip_on_post_take"],
                        max_flips=1,
                    )
                    r = run_fx_backtest(df_tf, cfg_f, spec, sp_hr, 0, i_val)
                    boot = stationary_bootstrap_ci(np.array(r["r_multiples"], dtype=np.float64), avg_block_len=12, n_boot=500, seed=42)
                    p_gt = boot.get("p_mean_gt_0")
                    p_one = max(0.002, 1.0 - float(p_gt)) if p_gt is not None else 1.0
                    flips_out[pair][key] = {**_compact_fx(r), "bootstrap_net_r": boot, "p_one_sided_raw": round(p_one, 4)}
                    flip_pvals.append(p_one)
                    flip_family.append({"pair": pair, "key": key, "res": flips_out[pair][key]})

    fdr_flips = apply_bh_fdr(flip_pvals, alpha=0.10)
    for item, fdr_d in zip(flip_family, fdr_flips):
        item["res"]["fdr"] = fdr_d

    # Causal Tick-level TOQUE_PRECO vs FECHAMENTO_CANDLE on XAUUSD 2025-01..2025-03 real Bid/Ask ticks
    tick_study: Dict[str, Any] = {"status": "DATA_INSUFFICIENT"}
    if xau_ticks_gz_path is not None and xau_ticks_gz_path.exists():
        ticks_df = pd.read_csv(xau_ticks_gz_path)
        tick_study = run_tick_touch_vs_close_study(
            ticks_df=ticks_df,
            df_m5=fx_data["XAUUSD"]["M5"]["df"],
            cfg=FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", timeframe="5m", mode="ABERTURA_DIA"),
            spec=FX_METAL_SPECS["XAUUSD"],
            spread_by_hour=fx_data["XAUUSD"]["spread_by_hour"],
        )

    (RESULTS_DIR / "phase_3_4_flips_and_touch.json").write_text(
        json.dumps({"flips": flips_out, "tick_touch_vs_close_xauusd": tick_study}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 5. Walk-Forward, Robustness Stress & Candidate Classification
    # ------------------------------------------------------------------
    # Rank all cells across baselines & flips in Dev+Val (70%) by net expectancy_r
    all_candidates: List[Dict[str, Any]] = []
    for fam in (baseline_family, flip_family):
        for item in fam:
            m = item["res"]["metrics"]
            f = m["financial"]
            o = m["operational"]
            fdr = item["res"]["fdr"]
            boot = item["res"]["bootstrap_net_r"]
            n_eff = boot.get("n_eff") or 0.0
            if n_eff < 30:
                cls = "INCONCLUSIVE"
            elif f["expectancy_r"] > 0.0 and f["profit_factor"] > 1.0 and fdr["significant_fdr"]:
                cls = "PROMISING_RESEARCH"
            else:
                cls = "EDGE_NOT_DEMONSTRATED"
            all_candidates.append(
                {
                    "pair": item["pair"],
                    "key": item["key"],
                    "trades": o["trades"],
                    "n_eff": n_eff,
                    "net_return_pct": f["net_return_pct"],
                    "gross_return_pct": f["gross_return_pct"],
                    "expectancy_r": f["expectancy_r"],
                    "gross_expectancy_r": f["gross_expectancy_r"],
                    "profit_factor": f["profit_factor"],
                    "win_rate_pct": f["win_rate_pct"],
                    "max_drawdown_pct": f["max_drawdown_pct"],
                    "ci95_low": boot.get("ci95_low"),
                    "ci95_high": boot.get("ci95_high"),
                    "p_mean_gt_0": boot.get("p_mean_gt_0"),
                    "q_fdr": fdr["q_fdr"],
                    "classification": cls,
                }
            )

    # Deduplicate (since V0_NO_FLIP appears in both baseline and flip families)
    seen_keys = set()
    unique_cands: List[Dict[str, Any]] = []
    for c in all_candidates:
        uid = (c["pair"], c["key"].replace("_V0_NO_FLIP", ""))
        if uid not in seen_keys:
            seen_keys.add(uid)
            unique_cands.append(c)
    unique_cands.sort(key=lambda x: (x["expectancy_r"], x["profit_factor"]), reverse=True)

    # Run 4-window Walk-Forward & Cost Robustness Stress on top 4 unique cells in Dev+Val
    wf_and_stress: Dict[str, Any] = {}
    for top_c in unique_cands[:4]:
        pair = top_c["pair"]
        key = top_c["key"]
        pd_info = fx_data[pair]
        spec = pd_info["spec"]
        sp_hr = pd_info["spread_by_hour"]

        tf_lbl = "M15" if "_M15" in key else ("M1" if key.endswith("_M1") else "M5")
        tf_code = {"M1": "1m", "M5": "5m", "M15": "15m"}[tf_lbl]
        df_tf = pd_info[tf_lbl]["df"]
        i_val = pd_info[tf_lbl]["i_val"]

        if key.startswith("PCM_K3_12"):
            cfg_t = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode="PCM", wait_return_max_bars=12)
        elif key.startswith("PCM_K0"):
            cfg_t = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode="PCM")
        else:
            mode = "TRES_SESSOES" if key.startswith("TRES_SESSOES") else "ABERTURA_DIA"
            f_on_stop = "ATIVO_TAKE_1_EMPATE" if "V1_STOP_TAKE1" in key else ("ATIVO_TAKE_2" if "V2_STOP_TAKE2" in key else "DESATIVADO")
            f_on_take = "ATIVO_ROMPIMENTO_OPOSTO" if "V3_POST_TAKE1" in key else "DESATIVADO"
            cfg_t = FimatheConfig(
                backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode=mode,
                flip_on_stop=f_on_stop, flip_on_post_take=f_on_take, max_flips=1,
            )

        step = i_val // 4
        wf_rows = []
        for wi in range(4):
            ws = wi * step
            we = (wi + 1) * step if wi < 3 else i_val
            rw = run_fx_backtest(df_tf, cfg_t, spec, sp_hr, ws, we, continuous_state=(wi > 0))
            wf_rows.append(
                {
                    "window_id": wi + 1,
                    "trades": rw["metrics"]["operational"]["trades"],
                    "net_return_pct": rw["metrics"]["financial"]["net_return_pct"],
                    "expectancy_r": rw["metrics"]["financial"]["expectancy_r"],
                    "profit_factor": rw["metrics"]["financial"]["profit_factor"],
                    "max_drawdown_pct": rw["metrics"]["financial"]["max_drawdown_pct"],
                }
            )

        # Robustness stress battery
        stress = {}
        for s_lbl, kw in (
            ("spread_1.5x", {"spread_mult": 1.5}),
            ("spread_2.0x", {"spread_mult": 2.0}),
            ("comm_1.5x", {"commission_mult": 1.5}),
            ("comm_2.0x", {"commission_mult": 2.0}),
            ("slippage_3ticks", {"slippage_ticks": 3.0}),
            ("risk_0.5pct", {}),
        ):
            c_use = replace(cfg_t, risk_pct=0.005) if s_lbl == "risk_0.5pct" else cfg_t
            rs = run_fx_backtest(df_tf, c_use, spec, sp_hr, 0, i_val, **kw)
            stress[s_lbl] = {
                "net_return_pct": rs["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": rs["metrics"]["financial"]["expectancy_r"],
                "profit_factor": rs["metrics"]["financial"]["profit_factor"],
                "max_drawdown_pct": rs["metrics"]["financial"]["max_drawdown_pct"],
            }

        wf_and_stress[f"{pair}_{key}"] = {"walk_forward_4w": wf_rows, "stress_tests": stress}

    # Check if ANY candidate qualified as PROMISING_RESEARCH before deciding whether to touch 30% Frozen Test
    promising = [c for c in unique_cands if c["classification"] == "PROMISING_RESEARCH"]
    frozen_test_eval: Dict[str, Any] = {
        "consulted": False,
        "reason": "No candidate met PROMISING_RESEARCH criteria (Net R > 0, PF > 1.0, q_fdr <= 0.10) in Dev+Val; final 30% preserved strictly untouched.",
    }
    if promising:
        frozen_test_eval["consulted"] = True
        frozen_test_eval["reason"] = "Qualified PROMISING_RESEARCH candidate(s) evaluated once on frozen 30% test."
        # Evaluate top promising candidate on frozen 30%
        top_p = promising[0]
        pair, key = top_p["pair"], top_p["key"]
        pd_info = fx_data[pair]
        tf_lbl = "M15" if "_M15" in key else ("M1" if key.endswith("_M1") else "M5")
        tf_code = {"M1": "1m", "M5": "5m", "M15": "15m"}[tf_lbl]
        df_tf = pd_info[tf_lbl]["df"]
        i_val = pd_info[tf_lbl]["i_val"]
        if key.startswith("PCM_K3_12"):
            cfg_p = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode="PCM", wait_return_max_bars=12)
        elif key.startswith("PCM_K0"):
            cfg_p = FimatheConfig(backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode="PCM")
        else:
            mode = "TRES_SESSOES" if key.startswith("TRES_SESSOES") else "ABERTURA_DIA"
            f_on_stop = "ATIVO_TAKE_1_EMPATE" if "V1_STOP_TAKE1" in key else ("ATIVO_TAKE_2" if "V2_STOP_TAKE2" in key else "DESATIVADO")
            f_on_take = "ATIVO_ROMPIMENTO_OPOSTO" if "V3_POST_TAKE1" in key else "DESATIVADO"
            cfg_p = FimatheConfig(
                backtester_version="3.0.0", symbol=pair, timeframe=tf_code, mode=mode,
                flip_on_stop=f_on_stop, flip_on_post_take=f_on_take, max_flips=1,
            )
        r_test = run_fx_backtest(df_tf, cfg_p, pd_info["spec"], pd_info["spread_by_hour"], i_val, len(df_tf))
        frozen_test_eval["top_candidate_test_30pct"] = _compact_fx(r_test)

    (RESULTS_DIR / "phase_3_5_validation_robustness.json").write_text(
        json.dumps(
            {
                "ranked_candidates": unique_cands,
                "walk_forward_and_stress_top4": wf_and_stress,
                "frozen_test_30pct": frozen_test_eval,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = {
        "strategy_id": "STRAT_FIMATHE_CA_C1_V1",
        "phase": 3,
        "backtester_version": "3.0.0",
        "phase1_hash_preserved": p1_hash,
        "phase2_pcm_hash_preserved": p2_pcm_hash,
        "total_unique_configurations_evaluated": len(unique_cands),
        "promising_research_count": len(promising),
        "inconclusive_count": sum(1 for c in unique_cands if c["classification"] == "INCONCLUSIVE"),
        "edge_not_demonstrated_count": sum(1 for c in unique_cands if c["classification"] == "EDGE_NOT_DEMONSTRATED"),
        "frozen_30pct_consulted": frozen_test_eval["consulted"],
        "top_5_cells_dev_val": unique_cands[:5],
        "tick_touch_vs_close_xauusd": tick_study,
    }
    (RESULTS_DIR / "phase_3_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
