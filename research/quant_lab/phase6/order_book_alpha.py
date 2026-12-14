"""Phase 6 Frente D: Order Book Alpha Diagnostics on Real L2 Captures (Strictly DATA_INSUFFICIENT without multi-week L2)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import MICROSTRUCTURE_DATASETS_DIR
from research.quant_lab.phase5.l2_collector import L2ReconstructionState


def analyze_l2_microstructure_from_parquet(parquet_paths: List[Path], symbol: str) -> Dict[str, Any]:
    """Compute real L2 order book microstructure features (OBI, Microprice, OFI, Depth, Resilience, Cancels) from captured shards."""
    if not parquet_paths:
        return {"symbol": symbol, "available": False}

    df = pd.concat([pd.read_parquet(p) for p in parquet_paths], ignore_index=True)
    snap_df = df[df["channel"] == "snapshot"]
    if snap_df.empty:
        return {"symbol": symbol, "available": False, "reason": "no_snapshot"}

    # Anchor on snapshots chronologically and replay level2 + execution streams across resyncs
    snap_seqs = list(dict.fromkeys(snap_df["seq_end"].tolist()))
    state = L2ReconstructionState.create(symbol)
    first_seq = int(snap_seqs[0])
    s_rows = snap_df[snap_df["seq_end"] == first_seq]
    bids = [(float(r.price), float(r.size)) for r in s_rows[s_rows["side"] == "buy"].itertuples(index=False)]
    asks = [(float(r.price), float(r.size)) for r in s_rows[s_rows["side"] == "sell"].itertuples(index=False)]
    state.apply_snapshot(first_seq, bids, asks)

    # Pre-index resync snapshots keyed by seq_end
    resync_snaps: Dict[int, Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]] = {}
    for sq in snap_seqs[1:]:
        sr = snap_df[snap_df["seq_end"] == sq]
        resync_snaps[int(sq)] = (
            [(float(r.price), float(r.size)) for r in sr[sr["side"] == "buy"].itertuples(index=False)],
            [(float(r.price), float(r.size)) for r in sr[sr["side"] == "sell"].itertuples(index=False)],
        )

    stream = df[df["channel"].isin(["level2", "execution"])].copy()
    stream = stream.sort_values(["exch_ts_ns", "seq_end"]).reset_index(drop=True)

    obi_l1_vals: List[float] = []
    obi_l5_vals: List[float] = []
    micro_diffs: List[float] = []
    ofi_vals: List[float] = []
    mids: List[float] = []
    ts_ns_list: List[int] = []
    cancel_events = 0
    add_events = 0
    trade_events = 0
    depth_to_aggression_ratios: List[float] = []
    resilience_ratios: List[float] = []

    prev_bbo = state.best_bbo()
    last_trade_ts_ns = -1
    pre_trade_touch_depth = 0.0
    resilience_pending = False

    for row in stream.itertuples(index=False):
        if row.channel == "level2":
            seq = int(row.seq_end)
            if seq <= state.last_sequence:
                continue
            b_chg = [(float(row.price), float(row.size))] if row.side == "buy" else []
            a_chg = [(float(row.price), float(row.size))] if row.side == "sell" else []

            # Estimate cancellations vs additions before applying delta
            book_side = state.bids if row.side == "buy" else state.asks
            prev_sz = book_side.get(float(row.price), 0.0)
            if float(row.size) < prev_sz:
                cancel_events += 1
            elif float(row.size) > prev_sz:
                add_events += 1

            ok = state.apply_delta(seq, seq, b_chg, a_chg)
            if not ok:
                # Re-anchor on the next available resync snapshot <= seq or nearest following
                next_snaps = [sq for sq in sorted(resync_snaps) if sq >= state.last_sequence]
                if next_snaps:
                    sq = next_snaps[0]
                    sb, sa = resync_snaps.pop(sq)
                    state.apply_snapshot(sq, sb, sa)
                    prev_bbo = state.best_bbo()
                continue
            bbo = state.best_bbo()
            if bbo is None or prev_bbo is None:
                prev_bbo = bbo
                continue

            bb, bq, ba, aq = bbo
            p_bb, p_bq, p_ba, p_aq = prev_bbo
            mid = 0.5 * (bb + ba)
            micro = (bb * aq + ba * bq) / max(bq + aq, 1e-12)
            obi1 = (bq - aq) / max(bq + aq, 1e-12)

            top5_bids = sorted(state.bids.items(), key=lambda x: x[0], reverse=True)[:5]
            top5_asks = sorted(state.asks.items(), key=lambda x: x[0])[:5]
            d_b5 = sum(q for _, q in top5_bids)
            d_a5 = sum(q for _, q in top5_asks)
            obi5 = (d_b5 - d_a5) / max(d_b5 + d_a5, 1e-12)

            # Cont-Kukanov-Stoikov OFI
            e_bid = (bq if bb >= p_bb else 0.0) - (p_bq if bb <= p_bb else 0.0)
            e_ask = (aq if ba <= p_ba else 0.0) - (p_aq if ba >= p_ba else 0.0)
            ofi = e_bid - e_ask

            obi_l1_vals.append(obi1)
            obi_l5_vals.append(obi5)
            micro_diffs.append(micro - mid)
            ofi_vals.append(ofi)
            mids.append(mid)
            ts_ns_list.append(int(row.exch_ts_ns))

            if resilience_pending and (int(row.exch_ts_ns) - last_trade_ts_ns) >= 1_000_000_000:
                resilience_ratios.append((bq + aq) / max(pre_trade_touch_depth, 1e-9))
                resilience_pending = False

            prev_bbo = bbo
        elif row.channel == "execution":
            trade_events += 1
            if prev_bbo is not None:
                bb, bq, ba, aq = prev_bbo
                touch_q = aq if row.side == "buy" else bq
                depth_to_aggression_ratios.append(float(row.size) / max(touch_q, 1e-9))
                pre_trade_touch_depth = bq + aq
                last_trade_ts_ns = int(row.exch_ts_ns)
                resilience_pending = True

    if len(mids) < 20:
        return {"symbol": symbol, "available": False, "reason": "too_few_l2_states"}

    mid_arr = np.asarray(mids, dtype=np.float64)
    obi1_arr = np.asarray(obi_l1_vals, dtype=np.float64)
    obi5_arr = np.asarray(obi_l5_vals, dtype=np.float64)
    ofi_arr = np.asarray(ofi_vals, dtype=np.float64)
    fwd_10 = np.diff(np.log(mid_arr), n=1, prepend=np.log(mid_arr[0]))
    # 10-event forward return for mechanical short-lag correlation only
    fwd_ret_10 = np.empty_like(mid_arr)
    fwd_ret_10[:-10] = (mid_arr[10:] - mid_arr[:-10]) / mid_arr[:-10] * 10_000.0
    fwd_ret_10[-10:] = np.nan

    valid = np.isfinite(fwd_ret_10)
    extreme_mask = valid & (np.abs(obi1_arr) > 0.7)
    extreme_rev_bps = (
        float(np.mean(-np.sign(obi1_arr[extreme_mask]) * fwd_ret_10[extreme_mask]))
        if np.any(extreme_mask)
        else 0.0
    )

    def _safe_corr(a: np.ndarray, b: np.ndarray) -> float:
        if len(a) < 10 or np.std(a) < 1e-12 or np.std(b) < 1e-12:
            return 0.0
        return round(float(scipy_stats.spearmanr(a, b).statistic), 4)

    dur_sec = (ts_ns_list[-1] - ts_ns_list[0]) / 1e9 if len(ts_ns_list) > 1 else 0.0
    return {
        "symbol": symbol,
        "available": True,
        "duration_sec": round(dur_sec, 2),
        "l2_states_observed": len(mids),
        "trade_events_observed": trade_events,
        "mean_abs_obi_l1": round(float(np.mean(np.abs(obi1_arr))), 4),
        "mean_abs_depth_imbalance_l5": round(float(np.mean(np.abs(obi5_arr))), 4),
        "mean_abs_microprice_minus_mid": round(float(np.mean(np.abs(micro_diffs))), 6),
        "mean_abs_ofi": round(float(np.mean(np.abs(ofi_arr))), 4),
        "cancel_to_add_ratio": round(float(cancel_events / max(1, add_events)), 4),
        "mean_aggression_to_touch_depth_ratio": round(float(np.mean(depth_to_aggression_ratios)), 4) if depth_to_aggression_ratios else None,
        "mean_1s_liquidity_resilience_ratio": round(float(np.mean(resilience_ratios)), 4) if resilience_ratios else None,
        "diag_corr_obi_l1_vs_10ev_fwd": _safe_corr(obi1_arr[valid], fwd_ret_10[valid]),
        "diag_corr_ofi_vs_10ev_fwd": _safe_corr(ofi_arr[valid], fwd_ret_10[valid]),
        "extreme_obi_gt_0_7_reversal_10ev_bps": round(extreme_rev_bps, 3),
        "statistically_inferential": False,
    }


def run_order_book_alpha_diagnostics() -> Dict[str, Any]:
    """Execute Frente D mechanical L2 feature audit while preserving DATA_INSUFFICIENT classification."""
    diag_dir = MICROSTRUCTURE_DATASETS_DIR / "l2_diagnostic_phase6"
    per_symbol: Dict[str, Any] = {}
    if diag_dir.exists():
        for sym in ("XBTUSDTM", "ETHUSDTM", "SOLUSDTM"):
            shards = sorted(diag_dir.glob(f"exchange=kucoinfutures/symbol={sym}/date=*/part_*.parquet"))
            if shards:
                per_symbol[sym] = analyze_l2_microstructure_from_parquet(shards, sym)

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "e5493f7",
        "family": "Q08_B_ORDER_BOOK_IMBALANCE",
        "classification": "DATA_INSUFFICIENT",
        "statistically_inferential": False,
        "reason": (
            "Local diagnostic capture spans < 1 minute per symbol. Features (OBI, Microprice, OFI, Depth Imbalance, "
            "Resilience, Cancel Dynamics, Extreme Imbalance Reversal) verify real L2 mechanics ONLY and cannot "
            "support statistical alpha inference or Trade Flow incremental comparisons until multi-week L2 data exist."
        ),
        "ohlcv_proxies_confused_with_real_l2": False,
        "diagnostic_l2_features": per_symbol,
    }
    (ARTIFACTS_DIR / "phase6_order_book_alpha.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(json.dumps(run_order_book_alpha_diagnostics(), indent=2))
