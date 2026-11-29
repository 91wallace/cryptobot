"""Automated tests for Quant Research Lab Phase 6: Execution Alpha, Confirmatory Trade Flow, L2 Collector & Governance."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5.l2_collector import (
    L2EventRecord,
    L2ReconstructionState,
    PartitionedZstdParquetWriter,
    audit_npz_timestamp_inversions,
    build_90d_deployment_plan,
    export_parquet_to_hftbacktest_npz,
    validate_hftbacktest_import,
)
from research.quant_lab.phase5.trade_flow_pipeline import assert_authorized_date_range
from research.quant_lab.phase6 import HOLDOUT_START_UTC
from research.quant_lab.phase6.execution_alpha import (
    _simulate_1m_execution_models,
    run_hftbacktest_l2_execution_validation,
)
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli, holm_bonferroni


def test_c1_causal_l2_reconstruction_buffering_gap_resync_and_clock_separation(tmp_path):
    st = L2ReconstructionState.create("XBTUSDTM")
    # Buffer delta while REST snapshot is in flight
    st.buffer_delta(101, 101, [(60000.0, 2.0)], [])
    st.buffer_delta(102, 102, [], [(60001.0, 3.0)])
    st.apply_snapshot(100, [(60000.0, 1.0)], [(60001.0, 1.0)])
    replay = st.replay_buffered_deltas()
    assert replay["ok"] is True
    assert replay["replayed"] == 2
    assert st.best_bbo() == (60000.0, 2.0, 60001.0, 3.0)

    # Sequence gap triggers resync and tracks estimated message loss
    assert st.apply_delta(106, 107, [(60000.0, 4.0)], []) is False
    assert st.sequence_gaps == 1
    assert st.messages_lost_estimated == 3  # 103, 104, 105
    assert st.snapshot_anchored is False

    # Re-anchor & verify crossed book triggers resync
    st.apply_snapshot(107, [(60000.0, 4.0)], [(60001.0, 3.0)])
    assert st.apply_delta(108, 108, [(60002.0, 1.0)], []) is False
    assert st.crossed_events == 1
    assert st.resync_count == 2

    # 4-clock separation & NO silent reordering to hide raw timestamp inversions
    writer = PartitionedZstdParquetWriter(tmp_path, max_events_per_shard=10)
    writer.append(
        L2EventRecord("kucoinfutures", "XBTUSDTM", "level2", "DEPTH_DELTA", "buy", 60000.0, 1.0, 1, 1, 2000, 1000, 1010, -0.001)
    )
    writer.append(
        L2EventRecord("kucoinfutures", "XBTUSDTM", "level2", "DEPTH_DELTA", "buy", 60000.0, 2.0, 2, 2, 1500, 2000, 2010, 0.0005)
    )
    flushed = writer.flush_all()
    assert len(flushed) == 1
    # Must preserve true arrival order & report raw exch_ts inversion explicitly!
    assert flushed[0]["raw_exch_ts_inversions"] == 1
    assert flushed[0]["raw_recv_ts_inversions"] == 0
    df_read = pd.read_parquet(flushed[0]["path"])
    assert list(df_read["exch_ts_ns"]) == [2000, 1500]
    assert list(df_read["recv_ts_ns"]) == [1000, 2000]


def test_c1_npz_inversion_forensics_explains_phase5_23_and_43():
    npz_path = Path("data/hft_capture/solusdtm_2min.npz")
    if not npz_path.exists():
        pytest.skip("Phase 5 capture solusdtm_2min.npz not present")
    res = audit_npz_timestamp_inversions(npz_path)
    assert res["events_count"] == 120668
    assert res["naive_unfiltered_exch_ts_inversions"] == 23
    assert res["naive_unfiltered_local_ts_inversions"] == 43
    assert res["stream_filtered_exch_event_inversions"] == 0
    assert res["stream_filtered_local_event_inversions"] == 0
    assert res["hftbacktest_validate_event_order_ok"] is True


def test_c3_zstd_parquet_checksum_manifest_rotation_and_resume(tmp_path):
    writer = PartitionedZstdParquetWriter(tmp_path, max_events_per_shard=2)
    for idx in range(5):
        writer.append(
            L2EventRecord(
                "kucoinfutures",
                "SOLUSDTM",
                "level2" if idx > 0 else "snapshot",
                "DEPTH_DELTA" if idx > 0 else "DEPTH_SNAPSHOT",
                "buy" if idx % 2 == 0 else "sell",
                70.0 + (0.01 if idx % 2 else 0.0),
                10.0,
                100 + idx,
                100 + idx,
                1_700_000_000_000_000_000 + idx * 1_000_000,
                1_700_000_000_010_000_000 + idx * 1_000_000,
                1_700_000_000_020_000_000 + idx * 1_000_000,
                10.0,
            )
        )
    writer.flush_all()
    assert len(writer.shards_written) == 3  # 2 + 2 + 1 rotated shards
    assert (tmp_path / "manifest.json").exists()
    # Resume from existing manifest increments shard_seq cleanly
    writer2 = PartitionedZstdParquetWriter(tmp_path, max_events_per_shard=2)
    assert len(writer2.shards_written) == 3
    writer2.save_resume_state({"sequences": {"SOLUSDTM": 104}, "status": "PAUSED"})
    assert writer2.load_resume_state()["sequences"]["SOLUSDTM"] == 104


def test_b2_hftbacktest_npz_export_queue_partial_fill_gtx_and_timeout(tmp_path):
    # Build minimal valid Parquet snapshot + L2 + trade sequence and export to HftBacktest NPZ
    writer = PartitionedZstdParquetWriter(tmp_path / "pq", max_events_per_shard=100)
    t0 = 1_700_000_000_000_000_000
    # Snapshot bid=70.000, ask=70.002
    writer.append(L2EventRecord("kucoinfutures", "SOLUSDTM", "snapshot", "DEPTH_SNAPSHOT", "buy", 70.000, 20.0, 100, 100, t0, t0, t0, 0.0))
    writer.append(L2EventRecord("kucoinfutures", "SOLUSDTM", "snapshot", "DEPTH_SNAPSHOT", "sell", 70.002, 20.0, 100, 100, t0, t0, t0, 0.0))
    # Subsequent L2 updates & trades across 20 seconds
    for s in range(1, 20):
        ts = t0 + s * 1_000_000_000
        writer.append(L2EventRecord("kucoinfutures", "SOLUSDTM", "level2", "DEPTH_DELTA", "buy", 70.000, 15.0 + (s % 3), 100 + s, 100 + s, ts, ts + 5_000_000, ts + 5_000_000, 5.0))
        writer.append(L2EventRecord("kucoinfutures", "SOLUSDTM", "execution", "TRADE", "sell" if s % 2 == 0 else "buy", 70.000 if s % 2 == 0 else 70.002, 2.0, 100 + s, 100 + s, ts + 100_000, ts + 5_100_000, ts + 5_100_000, 5.0))
    writer.flush_all()

    shards = [Path(s["path"]) for s in writer.shards_written]
    stream_npz = tmp_path / "stream.npz"
    snap_npz = tmp_path / "snap.npz"
    exp = export_parquet_to_hftbacktest_npz(shards, stream_npz, snap_npz, median_rtt_ms=10.0)
    assert exp["stream_events"] > 0
    val = validate_hftbacktest_import(snap_npz, stream_npz, tick_size=0.001, lot_size=1.0, contract_size=0.1)
    assert val["import_ok"] is True

    # Run B2 execution validation probe on real 2-min NPZ if present, else synthetic NPZ
    real_snap = Path("data/hft_capture/solusdtm_snapshot.npz")
    real_stream = Path("data/hft_capture/solusdtm_2min.npz")
    if real_snap.exists() and real_stream.exists():
        res = run_hftbacktest_l2_execution_validation(real_snap, real_stream, tick_size=0.001, lot_size=1.0, contract_size=0.1)
    else:
        res = run_hftbacktest_l2_execution_validation(snap_npz, stream_npz, tick_size=0.001, lot_size=1.0, contract_size=0.1)
    assert res["available"] is True
    assert res["orders_submitted"] >= 1
    assert "timeout_cancellations" in res
    assert "post_only_rejections" in res
    assert "partial_fills" in res


def test_b1_b3_e4_timeout_never_converts_to_taker_and_counts_unfilled():
    # Synthetic 1m bar sequence where price jumps above open[t+1] so passive buy at touch NEVER fills
    n = 400
    ts = pd.date_range("2025-05-01T00:00:00Z", periods=n, freq="1min", tz="UTC")
    # Constant upward drift where low == open + 0.5 (never touches passive bid below open)
    px = 100.0 + np.arange(n) * 0.05
    df_1m = pd.DataFrame(
        {
            "timestamp": ts,
            "open": px,
            "high": px + 0.50,
            "low": px + 0.05,  # strictly above open[t] - half_spread => passive buy NEVER fills!
            "close": px + 0.05,
        }
    )
    # Create 5m bars cleanly
    df_5m = df_1m.iloc[::5].copy().reset_index(drop=True)
    # Set median near 0 so > median triggers BUY (+1), where low > open => passive buy NEVER fills
    factor_ser = pd.Series(np.ones(len(df_5m)) * 1.0, index=df_5m.index)
    factor_ser.iloc[:20] = np.nan
    factor_ser.iloc[20:52] = -1.0  # >50% of non-nan values are -1.0, so median == -1.0 and +1.0 > -1.0 => BUY (+1)

    sim = _simulate_1m_execution_models(
        df_1m, df_5m, factor_ser, "BTCUSDT", "5m", 3, 1.0, non_pilot_only=True
    )
    models = sim["models"]
    # E4 must NOT convert unfilled buys to taker, so fill_rate < 1.0 and expectancy_per_signal scales down
    e4 = models["E4_MAKER_TIMEOUT_CONS"]
    assert e4["missed_opportunities_count"] > 0
    assert e4["fill_rate"] < 1.0
    # Expectancy per signal must include unfilled signals as 0 (so |exp_per_signal| <= |exp_per_filled|)
    assert abs(e4["expectancy_per_signal_bps"]) <= abs(e4["expectancy_per_filled_order_bps"]) + 1e-6


def test_f_governance_dependent_fdr_holdouts_and_grid_expert_isolation():
    # Dependent BY-FDR and Holm-Bonferroni conservatism
    pvals = [0.0005, 0.001, 0.02, 0.5]
    q_by = benjamini_yekutieli(pvals)
    p_holm = holm_bonferroni(pvals)
    assert all(q_by[i] >= pvals[i] for i in range(len(pvals)))
    assert p_holm[0] == pytest.approx(0.002)

    # Holdout boundary enforcement
    with pytest.raises(PermissionError):
        assert_authorized_date_range("2025-05-01", HOLDOUT_START_UTC[:10])

    # Check Grid Expert and persistent L2 daemon invariants
    plan = build_90d_deployment_plan(Path("research/quant_lab/datasets/microstructure/l2_90d_archive"))
    assert plan["persistent_l2_daemon_started"] is False
    assert plan["touches_grid_expert"] is False

    # Verify Grid Expert core files are untouched relative to HEAD
    diff_out = subprocess.check_output(
        ["git", "diff", "--name-only", "HEAD", "--", "tools/grid_expert.py", "tools/grid_paper_runner.py"],
        text=True,
    ).strip()
    assert diff_out == ""
