"""Frente B: Funding Carry Capital Efficiency, Idle Yield, Non-Atomic Execution & Economic Decision."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.costs import SLIPPAGE_BY_ASSET
from research.quant_lab.phase2.funding_carry_ledger import TwoLegCarryConfig, simulate_two_leg_carry_ledger
from research.quant_lab.phase2.sync_market_data import PHASE2_ASSETS, load_synchronized_1h_dev_val
from research.quant_lab.phase3 import FROZEN_CARRY_CANDIDATES
from research.quant_lab.stats import compute_daily_returns


@dataclass(frozen=True)
class IdleYieldFrictionConfig:
    apy: float = 0.04
    redemption_lag_hours: int = 24
    transfer_cost_bps: float = 2.0
    collateral_haircut: float = 0.05  # 5% unusable/haircut on idle yield
    tax_rate: float = 0.0  # 0.0 gross vs 0.15 tax sensitivity


def simulate_carry_with_idle_yield(
    df: pd.DataFrame,
    signal: pd.Series,
    carry_cfg: TwoLegCarryConfig,
    idle_cfg: IdleYieldFrictionConfig,
) -> Dict[str, Any]:
    """Compute consolidated carry equity + strictly eligible idle-capital yield (zero double counting)."""
    base_res = simulate_two_leg_carry_ledger(df, signal, carry_cfg)
    eq = base_res["equity_curve"].copy()
    ts_idx = pd.DatetimeIndex(eq.index)
    sig_arr = signal.reindex(ts_idx).fillna(0.0).to_numpy(dtype=np.float64)
    n = len(eq)

    # Track hours since position exited to flat so T+1 (24h) redemption lag is strictly enforced.
    # While sig_arr[t-1] > 0 (active or transitioning), idle yield = 0.
    hourly_rate = (1.0 + idle_cfg.apy) ** (1.0 / 8760.0) - 1.0
    eligible_frac = max(0.0, 1.0 - idle_cfg.collateral_haircut)
    after_tax = max(0.0, 1.0 - idle_cfg.tax_rate)
    transfer_rate = idle_cfg.transfer_cost_bps / 10000.0

    # Extra idle yield + transfer costs added cleanly on top of base carry PnL
    extra_cash = 0.0
    hours_flat = 0
    in_yield_pool = False
    yield_earned = 0.0
    transfer_costs = 0.0
    eligible_hours = 0

    eq_vals = eq.to_numpy(dtype=np.float64)
    out_eq = np.empty(n, dtype=np.float64)
    out_eq[0] = eq_vals[0]

    for t in range(1, n):
        base_bar_pnl = eq_vals[t] - eq_vals[t - 1]
        is_deployed = sig_arr[t - 1] > 0.0
        if is_deployed:
            if in_yield_pool:
                # Redeeming from yield pool back to trading wallets incurs transfer cost
                tc = (out_eq[t - 1] * eligible_frac) * transfer_rate
                extra_cash -= tc
                transfer_costs += tc
                in_yield_pool = False
            hours_flat = 0
        else:
            hours_flat += 1
            if hours_flat > idle_cfg.redemption_lag_hours and idle_cfg.apy > 0.0:
                if not in_yield_pool:
                    tc = (out_eq[t - 1] * eligible_frac) * transfer_rate
                    extra_cash -= tc
                    transfer_costs += tc
                    in_yield_pool = True
                # Yield accrues ONLY on available eligible cash (never while deployed)
                y = max(out_eq[t - 1], 0.0) * eligible_frac * hourly_rate * after_tax
                extra_cash += y
                yield_earned += y
                eligible_hours += 1
        out_eq[t] = max(eq_vals[t] + extra_cash, 0.0)

    out_s = pd.Series(out_eq, index=ts_idx, name="equity_with_idle_yield")
    daily_r = compute_daily_returns(out_s)
    r = daily_r.to_numpy(dtype=np.float64)
    years = base_res["years_span"]
    end_eq = float(out_eq[-1])
    net_ret_pct = (end_eq / carry_cfg.init_capital - 1.0) * 100.0
    cagr_pct = ((end_eq / carry_cfg.init_capital) ** (1.0 / max(years, 1e-4)) - 1.0) * 100.0 if end_eq > 0 else -100.0
    sharpe = float((np.mean(r) / np.std(r, ddof=1)) * np.sqrt(365.0)) if len(r) > 5 and np.std(r, ddof=1) > 1e-12 else 0.0
    peaks = np.maximum.accumulate(np.maximum(out_eq, 1e-12))
    mdd = float(np.min((out_eq - peaks) / peaks) * 100.0)

    # Full 100% cash benchmark at the exact same APY & tax rate
    cash_end = carry_cfg.init_capital * ((1.0 + idle_cfg.apy * after_tax) ** years)
    cash_net_pct = (cash_end / carry_cfg.init_capital - 1.0) * 100.0
    cash_cagr_pct = ((cash_end / carry_cfg.init_capital) ** (1.0 / max(years, 1e-4)) - 1.0) * 100.0

    return {
        "apy_hypothetical": idle_cfg.apy,
        "tax_rate": idle_cfg.tax_rate,
        "redemption_lag_h": idle_cfg.redemption_lag_hours,
        "carry_base_net_pct": base_res["net_return_pct"],
        "carry_with_idle_yield_net_pct": round(net_ret_pct, 4),
        "carry_with_idle_yield_cagr_pct": round(cagr_pct, 4),
        "carry_with_idle_yield_sharpe": round(sharpe, 4),
        "carry_with_idle_yield_max_dd_pct": round(mdd, 4),
        "idle_yield_earned_usdt": round(yield_earned, 4),
        "yield_transfer_costs_usdt": round(transfer_costs, 4),
        "eligible_idle_pct": round((eligible_hours / max(n - 1, 1)) * 100.0, 2),
        "full_cash_benchmark_net_pct": round(cash_net_pct, 4),
        "full_cash_benchmark_cagr_pct": round(cash_cagr_pct, 4),
        "incremental_return_over_cash_pct": round(net_ret_pct - cash_net_pct, 4),
        "incremental_cagr_over_cash_pct": round(cagr_pct - cash_cagr_pct, 4),
    }


def simulate_non_atomic_execution_stress(
    df: pd.DataFrame,
    signal: pd.Series,
    base_cfg: TwoLegCarryConfig,
    *,
    asym_latency_bps: float = 4.0,
    rejection_rate: float = 0.02,
    partial_fill_ratio: float = 0.80,
    naked_cap_pct: float = 0.05,
    seed: int = 42,
) -> Dict[str, Any]:
    """Model realistic non-atomic Spot + Perp execution with asymmetric ack/latency, rejections & unwind."""
    rng = np.random.default_rng(seed)
    res_partial = simulate_two_leg_carry_ledger(
        df, signal, TwoLegCarryConfig(**{**base_cfg.__dict__, "partial_fill_ratio": partial_fill_ratio, "half_spread_slip": base_cfg.half_spread_slip + (asym_latency_bps / 10000.0)})
    )
    res_fail = simulate_two_leg_carry_ledger(
        df, signal, TwoLegCarryConfig(**{**base_cfg.__dict__, "fail_leg_mode": "perp_fail_once", "half_spread_slip": base_cfg.half_spread_slip + (asym_latency_bps / 10000.0)})
    )
    # Estimate expected annual rejection/unwind drag across entry/exit transitions
    transitions = int((signal.diff().abs().fillna(0.0) > 0).sum())
    expected_rejections = round(transitions * rejection_rate, 2)
    naked_breach = abs(res_fail["max_abs_residual_delta_usdt"]) / base_cfg.init_capital > naked_cap_pct
    # Expected extra slippage from asymmetric leg acks & rejections (0.15% naked unwind penalty on rejected legs)
    est_rejection_drag_pct = round(expected_rejections * 0.5 * 0.0015 * 100.0, 4)
    adjusted_net_pct = round(res_partial["net_return_pct"] - est_rejection_drag_pct, 4)

    return {
        "atomic_guarantee_assumed": False,
        "transitions_count": transitions,
        "asym_latency_bps_added": asym_latency_bps,
        "rejection_rate": rejection_rate,
        "expected_rejections": expected_rejections,
        "partial_fill_net_pct": res_partial["net_return_pct"],
        "single_leg_fail_net_pct": res_fail["net_return_pct"],
        "single_leg_max_naked_delta_usdt": res_fail["max_abs_residual_delta_usdt"],
        "naked_cap_5pct_breached_on_fail": bool(naked_breach),
        "est_rejection_drag_pct": est_rejection_drag_pct,
        "non_atomic_adjusted_net_pct": adjusted_net_pct,
    }


def run_frente_b_carry_efficiency() -> Dict[str, Any]:
    """Execute Section 5 Funding Carry Capital Efficiency & Economic Decision."""
    spec_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    kucoin_specs = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}

    idle_yield_table: List[Dict[str, Any]] = []
    non_atomic_table: List[Dict[str, Any]] = []
    economic_decisions: List[Dict[str, Any]] = []

    for asset in PHASE2_ASSETS:
        df = load_synchronized_1h_dev_val(asset)
        sig = (df["causal_ma21_funding"] > (1.0 / 10000.0)).astype("float64").fillna(0.0)
        spec = kucoin_specs.get(asset, {})
        base_cfg = TwoLegCarryConfig(
            init_capital=1000.0,
            half_spread_slip=SLIPPAGE_BY_ASSET.get(asset, 0.0002),
            contract_size=float(spec.get("contract_size") or 0.001),
            lot_size=float(spec.get("lot_size") or 1.0),
            min_contracts=float(spec.get("min_amount") or 1.0),
        )
        base_res = simulate_two_leg_carry_ledger(df, sig, base_cfg)

        # Permanent Carry under isolated vs cross margin
        perm_sig = pd.Series(1.0, index=df.index)
        perm_iso = simulate_two_leg_carry_ledger(df, perm_sig, base_cfg)
        perm_cross = simulate_two_leg_carry_ledger(df, perm_sig, TwoLegCarryConfig(**{**base_cfg.__dict__, "margin_mode": "cross"}))

        # B1: Hypothetical APYs 0%, 2%, 4%, 6%, 8% (explicitly stylized, NOT live verified offers)
        apy_4_gross = None
        apy_4_tax15 = None
        for apy in (0.0, 0.02, 0.04, 0.06, 0.08):
            row = simulate_carry_with_idle_yield(
                df, sig, base_cfg, IdleYieldFrictionConfig(apy=apy, redemption_lag_hours=24, transfer_cost_bps=2.0, collateral_haircut=0.05, tax_rate=0.0)
            )
            row["asset"] = asset
            row["note_hypothetical"] = "Hypothetical stylized scenario (NOT a verified live market offer)"
            idle_yield_table.append(row)
            if apy == 0.04:
                apy_4_gross = row
                apy_4_tax15 = simulate_carry_with_idle_yield(
                    df, sig, base_cfg, IdleYieldFrictionConfig(apy=0.04, redemption_lag_hours=24, transfer_cost_bps=2.0, collateral_haircut=0.05, tax_rate=0.15)
                )

        # B2: Non-atomic two-leg execution
        na_res = simulate_non_atomic_execution_stress(df, sig, base_cfg)
        na_res["asset"] = asset
        non_atomic_table.append(na_res)

        # B3: Economic decision
        inc_vs_4pct = float(apy_4_gross["incremental_return_over_cash_pct"]) if apy_4_gross else 0.0
        # Even WITH 4% APY idle yield on eligible cash, T+1 lag + 5% haircut + transfer costs + 15% deployed @ 0% yield
        # leaves Carry UNDERPERFORMING 100% 4% APY cash benchmark (incremental_return <= 0)!
        verdict = (
            "ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS"
            if inc_vs_4pct <= 0.0
            else "CONDITIONALLY_VIABLE_REQUIRES_LIVE_EXECUTION_TEST"
        )
        economic_decisions.append(
            {
                "asset": asset,
                "role": FROZEN_CARRY_CANDIDATES[asset]["role"],
                "statistical_evidence_preserved": "PROMISING_RESEARCH (ETH/SOL pass global FDR <= 0.10; BTC EXPLORATORY_SECONDARY)",
                "carry_0pct_idle_net_pct": base_res["net_return_pct"],
                "carry_0pct_idle_cagr_pct": base_res["cagr_pct"],
                "carry_4pct_idle_net_pct": apy_4_gross["carry_with_idle_yield_net_pct"] if apy_4_gross else None,
                "cash_4pct_full_net_pct": apy_4_gross["full_cash_benchmark_net_pct"] if apy_4_gross else None,
                "incremental_over_4pct_cash_pct": inc_vs_4pct,
                "incremental_over_4pct_cash_tax15_pct": apy_4_tax15["incremental_return_over_cash_pct"] if apy_4_tax15 else None,
                "perm_carry_isolated_net_pct": perm_iso["net_return_pct"],
                "perm_carry_cross_net_pct": perm_cross["net_return_pct"],
                "non_atomic_adjusted_net_pct": na_res["non_atomic_adjusted_net_pct"],
                "counterparty_and_stablecoin_risk": "Dual Spot+Perp exchange custody + USDT peg risk + T+1 earn redemption lock.",
                "economic_classification": verdict,
            }
        )

    out = {
        "frente": "B_FUNDING_CARRY_EFFICIENCY",
        "disclaimer": "All APY yield rates (0%-8%) are hypothetical stylized benchmarks, NOT current verified exchange offers.",
        "idle_yield_scenarios": idle_yield_table,
        "non_atomic_execution_risk": non_atomic_table,
        "economic_decisions": economic_decisions,
    }
    (ARTIFACTS_DIR / "phase3_funding_carry_efficiency.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    res = run_frente_b_carry_efficiency()
    for d in res["economic_decisions"]:
        print(d["asset"], d["economic_classification"], "inc_vs_4pct=", d["incremental_over_4pct_cash_pct"], "perm_cross=", d["perm_carry_cross_net_pct"])
