"""Phase 1 orchestrator for Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1): audit, event study, F0..F5 baselines, and OOS validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKTESTS_DIR = ROOT_DIR / "backtests"
if str(BACKTESTS_DIR) not in sys.path:
    sys.path.insert(0, str(BACKTESTS_DIR))

_APEX_DIR = BACKTESTS_DIR / "apex_dinamics"
if str(_APEX_DIR) not in sys.path:
    sys.path.insert(0, str(_APEX_DIR))

from datasets import aggregate_ohlcv_causal, fetch_sol_5m_and_funding  # noqa: E402
from event_study import stationary_bootstrap_ci  # noqa: E402

from fimathe_ca_c1.engine import run_fimathe_backtest  # noqa: E402
from fimathe_ca_c1.event_study import run_fimathe_event_study  # noqa: E402
from fimathe_ca_c1.state_machine import FimatheConfig  # noqa: E402

FIMATHE_DIR = Path(__file__).resolve().parent
CONFIGS_DIR = FIMATHE_DIR / "configs"
RESULTS_DIR = FIMATHE_DIR / "results"


def _compact_run_report(res: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "config_hash": res["config_hash"],
        "eval_window": res["eval_window"],
        "metrics": res["metrics"],
        "equity_curve_summary": res["equity_curve_summary"],
    }


def main() -> None:
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Dataset acquisition & integrity audit
    df_5m, funding_map, ds_report = fetch_sol_5m_and_funding(days=730, exchange_id="binanceusdm")
    df_15m, rep_15m = aggregate_ohlcv_causal(
        df_5m,
        target_tf="15m",
        source_tf="5m",
        source="binanceusdm_aggregated_from_5m",
        symbol="SOL/USDT:USDT",
        funding_map=funding_map,
    )

    n = len(df_5m)
    i_dev = int(n * 0.50)
    i_val = int(n * 0.70)
    ts = df_5m["timestamp"]

    base_cfg = FimatheConfig()
    baseline_manifest = {
        "manifest_name": "FIMATHE_CA_C1_BASELINE",
        "config_hash_sha256_16": base_cfg.config_hash(),
        "config": base_cfg.to_manifest_dict(),
    }
    (CONFIGS_DIR / "fimathe_ca_c1_baseline.json").write_text(
        json.dumps(baseline_manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    audit_payload = {
        "manifest": baseline_manifest,
        "dataset_integrity_5m": ds_report,
        "dataset_integrity_15m_causal": rep_15m,
        "kucoin_contract_specs_solusdtm": {
            "id": "SOLUSDTM",
            "symbol": "SOL/USDT:USDT",
            "contract_type": "linear_usdt_perpetual",
            "contract_size": 0.1,
            "step_size_contracts": 1.0,
            "min_contracts": 1.0,
            "tick_size": 0.001,
            "min_order_notional_usdt": 5.0,
            "max_leverage_exchange": 75.0,
            "initial_margin_rate_min": 0.014,
            "maintenance_margin_rate": 0.007,
            "maker_fee_pct": 0.0002,
            "taker_fee_pct": 0.0006,
            "one_way_position_limitation": (
                "KuCoin Futures Classic holds one consolidated net position per contract in one-way mode; "
                "3 virtual sessions in TRES_SESSOES aggregate onto one contract exposure on live exchange."
            ),
        },
        "chronological_splits": {
            "total_bars_5m": n,
            "development_50pct": {
                "start_idx": 0,
                "end_idx": i_dev,
                "bars": i_dev,
                "start_utc": str(ts.iloc[0]),
                "end_utc": str(ts.iloc[i_dev - 1]),
            },
            "validation_20pct": {
                "start_idx": i_dev,
                "end_idx": i_val,
                "bars": i_val - i_dev,
                "start_utc": str(ts.iloc[i_dev]),
                "end_utc": str(ts.iloc[i_val - 1]),
            },
            "frozen_test_30pct": {
                "start_idx": i_val,
                "end_idx": n,
                "bars": n - i_val,
                "start_utc": str(ts.iloc[i_val]),
                "end_utc": str(ts.iloc[-1]),
                "never_used_for_selection": True,
            },
        },
        "prior_data_exposure_disclosure": {
            "sol_5m_730d": (
                "Previously inspected in Apex Dinamics Phase 1 (24m aggregate) and Grid Expert backtests; "
                "the final 30% block of SOL/USDT:USDT is therefore NOT claimed as unseen holdout."
            ),
            "btc_eth_bnb_15m_final_30pct": (
                "Remained untouched (0 queries) during Apex Dinamics Phases 1-3 and Phase 1 Fimathe SOL baseline."
            ),
        },
    }
    (RESULTS_DIR / "phase_1_1_audit_and_dataset.json").write_text(
        json.dumps(audit_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # 2. Causal Event Study on Dev+Val (70%) - never touching Frozen Test for discovery
    cfg_abertura = FimatheConfig(mode="ABERTURA_DIA")
    cfg_sessoes = FimatheConfig(mode="TRES_SESSOES")

    es_payload = {
        "abertura_dia_dev_val_70pct": run_fimathe_event_study(
            df_5m, cfg_abertura, eval_start_idx=0, eval_end_idx=i_val, funding_map=funding_map
        ),
        "tres_sessoes_dev_val_70pct": run_fimathe_event_study(
            df_5m, cfg_sessoes, eval_start_idx=0, eval_end_idx=i_val, funding_map=funding_map
        ),
        "tres_sessoes_dev_50pct": run_fimathe_event_study(
            df_5m, cfg_sessoes, eval_start_idx=0, eval_end_idx=i_dev, funding_map=funding_map
        ),
        "tres_sessoes_val_20pct": run_fimathe_event_study(
            df_5m, cfg_sessoes, eval_start_idx=i_dev, eval_end_idx=i_val, funding_map=funding_map
        ),
    }
    (RESULTS_DIR / "phase_1_2_event_study.json").write_text(
        json.dumps(es_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # 3. Baselines F0..F5
    baselines: Dict[str, FimatheConfig] = {
        "F0_ABERTURA": FimatheConfig(mode="ABERTURA_DIA", kid_bengala_enabled=True),
        "F1_SESSOES": FimatheConfig(mode="TRES_SESSOES", kid_bengala_enabled=True),
        "F2_PCM": FimatheConfig(mode="PCM", kid_bengala_enabled=True),
        "F3_ABERTURA_NO_KID": FimatheConfig(mode="ABERTURA_DIA", kid_bengala_enabled=False),
        "F4_SESSOES_NO_KID": FimatheConfig(mode="TRES_SESSOES", kid_bengala_enabled=False),
        "F5_PCM_NO_KID": FimatheConfig(mode="PCM", kid_bengala_enabled=False),
    }

    baselines_out: Dict[str, Any] = {}
    raw_dev_val_r: Dict[str, list] = {}
    raw_test_r: Dict[str, list] = {}

    for b_name, b_cfg in baselines.items():
        res_dev = run_fimathe_backtest(df_5m, b_cfg, funding_map, eval_start_idx=0, eval_end_idx=i_dev)
        res_val_reset = run_fimathe_backtest(
            df_5m, b_cfg, funding_map, eval_start_idx=i_dev, eval_end_idx=i_val, continuous_state=False
        )
        res_val_cont = run_fimathe_backtest(
            df_5m, b_cfg, funding_map, eval_start_idx=i_dev, eval_end_idx=i_val, continuous_state=True
        )
        res_dev_val = run_fimathe_backtest(df_5m, b_cfg, funding_map, eval_start_idx=0, eval_end_idx=i_val)
        res_frozen_test = run_fimathe_backtest(
            df_5m, b_cfg, funding_map, eval_start_idx=i_val, eval_end_idx=n, continuous_state=False
        )
        res_full = run_fimathe_backtest(df_5m, b_cfg, funding_map, eval_start_idx=0, eval_end_idx=n)

        raw_dev_val_r[b_name] = res_dev_val["r_multiples"]
        raw_test_r[b_name] = res_frozen_test["r_multiples"]

        baselines_out[b_name] = {
            "config_hash": b_cfg.config_hash(),
            "dev_50pct": _compact_run_report(res_dev),
            "val_20pct_reset": _compact_run_report(res_val_reset),
            "val_20pct_continuous": _compact_run_report(res_val_cont),
            "dev_val_70pct": _compact_run_report(res_dev_val),
            "frozen_test_30pct": _compact_run_report(res_frozen_test),
            "full_730d": _compact_run_report(res_full),
        }

    (RESULTS_DIR / "phase_1_3_baselines_f0_f5.json").write_text(
        json.dumps(baselines_out, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # 4. Chronological Walk-Forward (4 windows inside Dev+Val 70%), Bootstrap, & Sensitivity
    wf_windows = []
    step = i_val // 4
    for w_idx in range(4):
        w_start = w_idx * step
        w_end = (w_idx + 1) * step if w_idx < 3 else i_val
        w_res = {}
        for b_name in ("F0_ABERTURA", "F1_SESSOES", "F2_PCM"):
            r = run_fimathe_backtest(
                df_5m, baselines[b_name], funding_map, eval_start_idx=w_start, eval_end_idx=w_end
            )
            w_res[b_name] = {
                "trades": r["metrics"]["operational"]["trades"],
                "net_return_pct": r["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": r["metrics"]["financial"]["expectancy_r"],
                "profit_factor": r["metrics"]["financial"]["profit_factor"],
                "max_drawdown_pct": r["metrics"]["financial"]["max_drawdown_pct"],
                "win_rate_pct": r["metrics"]["financial"]["win_rate_pct"],
            }
        wf_windows.append(
            {
                "window_id": w_idx + 1,
                "start_idx": w_start,
                "end_idx": w_end,
                "start_utc": str(ts.iloc[w_start]),
                "end_utc": str(ts.iloc[w_end - 1]),
                "results": w_res,
            }
        )

    bootstrap_summary = {}
    for b_name in baselines:
        r_dv = np.array(raw_dev_val_r[b_name], dtype=np.float64)
        r_ts = np.array(raw_test_r[b_name], dtype=np.float64)
        bootstrap_summary[b_name] = {
            "dev_val_70pct": stationary_bootstrap_ci(r_dv, avg_block_len=12, n_boot=500, seed=42),
            "frozen_test_30pct": stationary_bootstrap_ci(r_ts, avg_block_len=12, n_boot=500, seed=43),
        }

    # Sensitivity on Dev+Val (intrabar & costs)
    sensitivity: Dict[str, Any] = {}
    for b_name in ("F0_ABERTURA", "F1_SESSOES", "F2_PCM"):
        b_cfg = baselines[b_name]
        base_d = b_cfg.to_manifest_dict()
        cfg_opt = FimatheConfig(**{**base_d, "intrabar_resolution": "OPTIMISTIC_TP_FIRST", "session_anchors_utc": b_cfg.session_anchors_utc, "session_names": b_cfg.session_names})
        cfg_zero = FimatheConfig(**{**base_d, "maker_fee_pct": 0.0, "taker_fee_pct": 0.0, "baseline_slippage_pct": 0.0, "half_spread_pct": 0.0, "funding_enabled": False, "session_anchors_utc": b_cfg.session_anchors_utc, "session_names": b_cfg.session_names})
        cfg_maker_tp = FimatheConfig(**{**base_d, "tp_execution_mode": "MAKER_PENETRATION", "session_anchors_utc": b_cfg.session_anchors_utc, "session_names": b_cfg.session_names})

        r_opt = run_fimathe_backtest(df_5m, cfg_opt, funding_map, eval_start_idx=0, eval_end_idx=i_val)
        r_zero = run_fimathe_backtest(df_5m, cfg_zero, None, eval_start_idx=0, eval_end_idx=i_val)
        r_mk = run_fimathe_backtest(df_5m, cfg_maker_tp, funding_map, eval_start_idx=0, eval_end_idx=i_val)

        sensitivity[b_name] = {
            "baseline_conservative": {
                "net_return_pct": baselines_out[b_name]["dev_val_70pct"]["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": baselines_out[b_name]["dev_val_70pct"]["metrics"]["financial"]["expectancy_r"],
                "ambiguidades_intrabar": baselines_out[b_name]["dev_val_70pct"]["metrics"]["operational"]["ambiguidades_intrabar"],
            },
            "optimistic_intrabar": {
                "net_return_pct": r_opt["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": r_opt["metrics"]["financial"]["expectancy_r"],
                "ambiguidades_intrabar": r_opt["metrics"]["operational"]["ambiguidades_intrabar"],
            },
            "zero_cost_no_funding": {
                "net_return_pct": r_zero["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": r_zero["metrics"]["financial"]["expectancy_r"],
            },
            "maker_tp_execution": {
                "net_return_pct": r_mk["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": r_mk["metrics"]["financial"]["expectancy_r"],
            },
        }

    val_payload = {
        "walk_forward_dev_val_4w": wf_windows,
        "bootstrap_r_uncertainty": bootstrap_summary,
        "sensitivity_dev_val_70pct": sensitivity,
    }
    (RESULTS_DIR / "phase_1_4_validation_splits.json").write_text(
        json.dumps(val_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # 5. Summary JSON
    summary = {
        "strategy_id": base_cfg.strategy_id,
        "backtester_version": base_cfg.backtester_version,
        "baseline_hash": base_cfg.config_hash(),
        "dataset_rows_5m": n,
        "baselines_dev_val_70pct": {
            k: {
                "trades": v["dev_val_70pct"]["metrics"]["operational"]["trades"],
                "net_return_pct": v["dev_val_70pct"]["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": v["dev_val_70pct"]["metrics"]["financial"]["expectancy_r"],
                "win_rate_pct": v["dev_val_70pct"]["metrics"]["financial"]["win_rate_pct"],
                "profit_factor": v["dev_val_70pct"]["metrics"]["financial"]["profit_factor"],
                "max_drawdown_pct": v["dev_val_70pct"]["metrics"]["financial"]["max_drawdown_pct"],
            }
            for k, v in baselines_out.items()
        },
        "baselines_frozen_test_30pct": {
            k: {
                "trades": v["frozen_test_30pct"]["metrics"]["operational"]["trades"],
                "net_return_pct": v["frozen_test_30pct"]["metrics"]["financial"]["net_return_pct"],
                "expectancy_r": v["frozen_test_30pct"]["metrics"]["financial"]["expectancy_r"],
                "win_rate_pct": v["frozen_test_30pct"]["metrics"]["financial"]["win_rate_pct"],
                "profit_factor": v["frozen_test_30pct"]["metrics"]["financial"]["profit_factor"],
                "max_drawdown_pct": v["frozen_test_30pct"]["metrics"]["financial"]["max_drawdown_pct"],
            }
            for k, v in baselines_out.items()
        },
    }
    (RESULTS_DIR / "phase_1_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
