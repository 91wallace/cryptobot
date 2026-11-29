"""Automated tests for Quant Research Lab Phase 5 (Market Microstructure, Native NT & L2 Audit)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import HOLDOUT_START_UTC, PILOT_END_DATE, PILOT_START_DATE
from research.quant_lab.phase5.l2_collector import L2ReconstructionState
from research.quant_lab.phase5.order_book_audit import validate_bbo_trade_reconstruction
from research.quant_lab.phase5.trade_flow_pipeline import (
    aggregate_aggtrades_to_1m,
    assert_authorized_date_range,
    parse_aggtrades_csv_bytes,
)
from research.quant_lab.phase5.trade_flow_research import (
    compute_trade_flow_factors,
    resample_1m_trade_flow,
    verify_trade_flow_prefix_invariance,
)


def _sample_aggtrades_csv() -> bytes:
    # Includes header, duplicates on agg_trade_id=2, multi-fill individual trade spans, and a >60s gap
    rows = [
        "agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker",
        "1,100.0,2.0,10,12,1743465600000,false",   # buyer-initiated (3 individual trades)
        "2,100.5,5.0,13,14,1743465610000,true",    # seller-initiated (2 individual trades)
        "2,100.5,5.0,13,14,1743465610000,true",    # duplicate agg_trade_id (must be deduplicated)
        "3,101.0,120.0,15,20,1743465685000,false", # buyer-initiated large (>=10k USDT), 75s gap (6 indiv trades)
    ]
    return ("\n".join(rows) + "\n").encode("utf-8")


def test_aggressor_semantics_dedup_utc_and_trade_counts():
    df, stats = parse_aggtrades_csv_bytes(_sample_aggtrades_csv())
    assert stats["dedup_removed"] == 1
    assert stats["agg_trades"] == 3
    assert stats["individual_trades"] == 11  # 3 + 2 + 6
    assert stats["detected_ts_unit"] == "ms"
    assert stats["gaps_gt_60s"] == 1
    assert list(df["buyer_initiated"]) == [True, False, True]

    bars = aggregate_aggtrades_to_1m(df, "2025-04-01")
    assert len(bars) == 1440
    assert bars["timestamp"].iloc[0] == pd.Timestamp("2025-04-01T00:00:00Z")
    # Minute 0 has agg_id 1 (buy qty 2.0) and agg_id 2 (sell qty 5.0)
    assert bars["buy_vol"].iloc[0] == pytest.approx(2.0)
    assert bars["sell_vol"].iloc[0] == pytest.approx(5.0)
    assert int(bars["agg_trade_count"].iloc[0]) == 2
    assert int(bars["indiv_trade_count"].iloc[0]) == 5
    # Minute 1 has agg_id 3 (101 * 120 = 12,120 USDT >= 10,000 => large_buy_vol)
    assert bars["large_buy_vol"].iloc[1] == pytest.approx(120.0)
    assert bars["small_buy_vol"].iloc[1] == pytest.approx(0.0)


def test_holdout_guard_forbids_unauthorized_dates():
    assert_authorized_date_range(PILOT_START_DATE, PILOT_END_DATE)
    with pytest.raises(PermissionError):
        assert_authorized_date_range("2025-05-25", "2025-06-05")
    with pytest.raises(PermissionError):
        assert_authorized_date_range(HOLDOUT_START_UTC[:10], "2025-06-15")


def test_all_10_trade_flow_factors_prefix_invariant():
    rng = np.random.default_rng(123)
    n = 300
    ts = pd.date_range("2025-04-01T00:00:00Z", periods=n, freq="15min", tz="UTC")
    px = 100.0 + np.cumsum(rng.normal(0.0, 0.3, n))
    buy_v = rng.uniform(50.0, 500.0, n)
    sell_v = rng.uniform(50.0, 500.0, n)
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": px,
            "high": px + 0.5,
            "low": px - 0.5,
            "close": px,
            "vwap": px,
            "volume": buy_v + sell_v,
            "quote_volume": (buy_v + sell_v) * px,
            "buy_vol": buy_v,
            "sell_vol": sell_v,
            "buy_quote_vol": buy_v * px,
            "sell_quote_vol": sell_v * px,
            "agg_trade_count": rng.integers(50, 200, n),
            "indiv_trade_count": rng.integers(100, 600, n),
            "large_buy_vol": buy_v * 0.4,
            "large_sell_vol": sell_v * 0.4,
            "small_buy_vol": buy_v * 0.6,
            "small_sell_vol": sell_v * 0.6,
            "has_trades": True,
        }
    )
    res = verify_trade_flow_prefix_invariance(df, cutoff_idx=180)
    assert res["checked_factors"] == 10
    assert res["all_causal"] is True, f"Leaked factors: {res['leaked_factors']}"

    f_df, ctrl_df = compute_trade_flow_factors(df)
    assert len(f_df.columns) == 10
    assert "C05_RANDOM_MATCHED" in ctrl_df.columns


def test_l2_reconstruction_gap_and_crossed_book_detection():
    st = L2ReconstructionState.create("BTCUSDTM")
    st.apply_snapshot(1000, [(50000.0, 2.0), (49999.0, 3.0)], [(50001.0, 1.5)])
    assert st.apply_delta(1001, 1002, [(50000.0, 2.5)], []) is True
    assert st.best_bbo() == (50000.0, 2.5, 50001.0, 1.5)

    # Sequence gap triggers resync
    assert st.apply_delta(1005, 1005, [(49999.0, 1.0)], []) is False
    assert st.sequence_gaps == 1
    assert st.snapshot_anchored is False

    # Re-anchor and test crossed book trigger
    st.apply_snapshot(1005, [(50000.0, 2.0)], [(50001.0, 1.5)])
    assert st.apply_delta(1006, 1006, [(50002.0, 1.0)], []) is False
    assert st.crossed_events == 1

    # Validate BBO/trade alignment utility
    bbo = pd.DataFrame(
        {
            "ts_ns": [100, 200, 300],
            "bid_px": [10.0, 10.1, 10.1],
            "bid_qty": [5.0, 6.0, 4.0],
            "ask_px": [10.2, 10.3, 10.0],  # Intentional crossed book on row 2
            "ask_qty": [5.0, 4.0, 3.0],
        }
    )
    trades = pd.DataFrame({"ts_ns": [150, 250], "side": ["buy", "sell"], "px": [10.2, 10.1], "qty": [1.0, 2.0]})
    v = validate_bbo_trade_reconstruction(bbo, trades)
    assert v["crossed_book_count"] == 1
    assert v["trades_aligned_to_prior_bbo"] == 2
    assert v["trades_matching_touch_aggressor_side"] == 2


def test_phase5_artifacts_integrity_and_reconciliation():
    integ = json.loads((ARTIFACTS_DIR / "phase5_integrity.json").read_text(encoding="utf-8"))
    assert integ["a1_nautilus_reconciliation"]["shared_external_ledger"] is False
    for cid in ("TSM-A", "TSM-B", "TSM-C"):
        rec = integ["a1_nautilus_reconciliation"]["candidates"][cid]["reconciliation"]
        assert rec["shared_python_ledger_used"] is False
        assert rec["daily_corr_exec_lf_vs_native_nt"] > 0.99

    ledger = json.loads((ARTIFACTS_DIR / "phase5_hypothesis_ledger.json").read_text(encoding="utf-8"))
    assert ledger["central_registry_records"] >= 361
    assert ledger["phase4_factor_evaluations"] == 132
    assert ledger["controls_excluded_from_active_fdr"] == 40
    assert ledger["fdr_reset_occurred"] is False

    tf_man = json.loads((ARTIFACTS_DIR / "phase5_trade_flow_manifest.json").read_text(encoding="utf-8"))
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        assert tf_man["assets"][sym]["days"] == 30
        assert tf_man["assets"][sym]["checksum_verified_days"] == 30

    ob = json.loads((ARTIFACTS_DIR / "phase5_order_book.json").read_text(encoding="utf-8"))
    assert ob["classification"] == "DATA_INSUFFICIENT"
    assert ob["multi_week_tick_l2_available_for_free"] is False
    assert ob["local_hft_capture_validation"]["statistically_inferential"] is False


def test_resumable_pipeline_uses_valid_cache_without_network(tmp_path, monkeypatch):
    import hashlib
    from research.quant_lab.phase5 import trade_flow_pipeline as tfp

    sym = "SOLUSDT"
    date_str = "2025-04-01"
    out_pq = tmp_path / sym / f"{sym}_1m_{date_str}.parquet"
    meta_json = tmp_path / sym / f"{sym}_1m_{date_str}.meta.json"
    out_pq.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"timestamp": [pd.Timestamp("2025-04-01T00:00:00Z")], "close": [100.0]}).to_parquet(out_pq, index=False)
    pq_sha = hashlib.sha256(out_pq.read_bytes()).hexdigest()
    meta_json.write_text(json.dumps({"parquet_sha256": pq_sha, "date": date_str}), encoding="utf-8")

    def _forbid_network(*args, **kwargs):
        raise AssertionError("Network should NOT be called when cached Parquet SHA-256 matches")

    monkeypatch.setattr(tfp, "_http_get_bytes", _forbid_network)
    res = tfp._process_single_day(sym, date_str, tmp_path, force_refresh=False)
    assert res["resumed_from_cache"] is True
