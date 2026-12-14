"""Phase 10B: Read-Only Grid Expert Operational Data Origin Audit & Future Integration Bridge.

Never modifies Grid Expert, Paper Runner, data/bot.db, or dashboards.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from tools.metrics import (
    MONTHLY_METRICS_CONTRACT_VERSION,
    compute_monthly_return_metrics_from_equity,
)


def inspect_local_grid_sources(project_root: Path = PROJECT_ROOT) -> Dict[str, Any]:
    """Read-only inspection of local data/bot.db and Grid paper state files."""
    data_dir = project_root / "data"
    bot_db = data_dir / "bot.db"
    paper_state = data_dir / "grid_paper_state.json"
    shadows_state = data_dir / "grid_paper_shadows_state.json"

    bot_db_info: Dict[str, Any] = {"exists": bot_db.exists(), "size_bytes": bot_db.stat().st_size if bot_db.exists() else 0, "ordens_rows": 0}
    if bot_db.exists() and bot_db.stat().st_size > 0:
        conn = sqlite3.connect(f"file:{bot_db}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            bot_db_info["tables"] = sorted(tables)
            if "ordens" in tables:
                bot_db_info["ordens_rows"] = int(conn.execute("SELECT count(*) FROM ordens").fetchone()[0])
        finally:
            conn.close()

    paper_info: Dict[str, Any] = {"exists": paper_state.exists()}
    if paper_state.exists():
        d = json.loads(paper_state.read_text(encoding="utf-8"))
        paper_info.update(
            {
                "symbol": d.get("symbol"),
                "realized_pnl": d.get("realized_pnl"),
                "completed_cycles": d.get("completed_cycles"),
                "last_updated_utc": d.get("last_updated_utc"),
            }
        )

    shadows_info: Dict[str, Any] = {"exists": shadows_state.exists()}
    if shadows_state.exists():
        ds = json.loads(shadows_state.read_text(encoding="utf-8"))
        shadows_info.update(
            {
                "version": ds.get("version"),
                "observation_cycles": ds.get("observation_cycles"),
                "heartbeat_utc": ds.get("heartbeat_utc"),
                "shadows_count": len(ds.get("shadows", {})),
            }
        )

    return {
        "local_bot_db": bot_db_info,
        "local_grid_paper_state": paper_info,
        "local_grid_paper_shadows_state": shadows_info,
    }


def build_shadow_snapshot_metrics(
    shadows_state: Dict[str, Any],
    *,
    min_days_for_monthly_norm: int = 7,
) -> Dict[str, Any]:
    """Convert v15.0.0 grid_paper_shadows_state payload into standardized non-extrapolated telemetry."""
    start_raw = shadows_state.get("actual_start_utc")
    hb_raw = shadows_state.get("heartbeat_utc") or shadows_state.get("last_updated_utc")
    elapsed_days = 0.0
    if start_raw and hb_raw:
        t0 = pd.Timestamp(start_raw)
        t1 = pd.Timestamp(hb_raw)
        elapsed_days = max(0.0, round(float((t1 - t0).total_seconds() / 86400.0), 4))

    guard_applied = elapsed_days < float(min_days_for_monthly_norm)
    shadows_out: Dict[str, Any] = {}
    for name, s in sorted(shadows_state.get("shadows", {}).items()):
        cap = float(s.get("capital_initial", shadows_state.get("capital_initial", 100.0)) or 100.0)
        realized = float(s.get("realized_pnl", 0.0) or 0.0)
        unrealized = float(s.get("unrealized_pnl", 0.0) or 0.0)
        eq_mtm = float(s.get("equity_mtm", cap + realized + unrealized) or cap)
        fees = float(s.get("fees_paid", 0.0) or 0.0)
        funding = float(s.get("funding_net", 0.0) or 0.0)
        realized_ret_pct = round((realized / cap) * 100.0, 4) if cap > 0 else 0.0
        observed_mtm_ret_pct = round(((eq_mtm / cap) - 1.0) * 100.0, 4) if cap > 0 else 0.0
        shadows_out[name] = {
            "capital_initial_usdt": round(cap, 4),
            "equity_mtm_usdt": round(eq_mtm, 4),
            "realized_pnl_usdt": round(realized, 4),
            "unrealized_pnl_usdt": round(unrealized, 4),
            "fees_paid_usdt": round(fees, 4),
            "funding_net_usdt": round(funding, 4),
            "realized_return_pct": realized_ret_pct,
            "observed_mtm_return_pct": observed_mtm_ret_pct,
            "normalized_monthly_return_pct": None if guard_applied else None,
            "annualization_guard_applied": guard_applied,
            "completed_cycles": int(s.get("completed_cycles", 0) or 0),
            "max_drawdown_pct": round(float(s.get("max_drawdown_pct", 0.0) or 0.0), 4),
        }

    return {
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "version": shadows_state.get("version"),
        "symbol": shadows_state.get("symbol"),
        "observation_cycles": int(shadows_state.get("observation_cycles", 0) or 0),
        "actual_start_utc": start_raw,
        "heartbeat_utc": hb_raw,
        "elapsed_days": elapsed_days,
        "annualization_guard_applied": guard_applied,
        "shadows": shadows_out,
    }


def compute_monthly_from_daily_snapshots(
    snapshots: List[Dict[str, Any]],
    *,
    shadow_name: str = "shadow_f_dyn_cap8",
) -> Dict[str, Any]:
    """Compute canonical Contract 1.0.0 monthly metrics from daily Grid Paper shadow snapshots."""
    pts: List[Dict[str, Any]] = []
    for snap in snapshots:
        ts = snap.get("ts_utc") or snap.get("heartbeat_utc")
        shadow = snap.get("shadows", {}).get(shadow_name, {})
        eq = shadow.get("equity_mtm")
        if ts is not None and eq is not None:
            pts.append({"ts": ts, "equity": float(eq)})
    if len(pts) < 2:
        return compute_monthly_return_metrics_from_equity(pd.Series(dtype="float64"))
    df = pd.DataFrame(pts)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.sort_values("ts")
    eq_series = pd.Series(df["equity"].to_numpy(dtype=float), index=df["ts"])
    return compute_monthly_return_metrics_from_equity(eq_series)


def generate_grid_ops_audit_artifact(
    *,
    artifacts_dir: Path = ARTIFACTS_DIR,
    project_root: Path = PROJECT_ROOT,
) -> Dict[str, Any]:
    """Persist read-only audit of local vs Oracle VM Grid Expert operational data origins."""
    local = inspect_local_grid_sources(project_root=project_root)
    report = {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "local_sources": local,
        "oracle_vm_authoritative_sources": {
            "host": "oracle-vm",
            "live_paper_service": {
                "process": "/home/opc/cryptobot/tools/grid_paper_runner.py --ws --interval 60",
                "state_file": "/home/opc/cryptobot/data/grid_paper_shadows_state.json",
                "version": "15.0.0",
                "shadows_count": 11,
                "telemetry_log": "/home/opc/cryptobot/logs/grid_paper_shadows.jsonl",
                "note": "Primary live operational paper source (GE_DYNAMIC_CAP8 / shadow_f_dyn_cap8 + 10 variants).",
            },
            "legacy_bot_db": {
                "path": "/home/opc/cryptobot/data/bot.db",
                "size_bytes": 106496,
                "ordens_rows": 65,
                "ordens_days_with_nonzero_bruto": 16,
                "date_range_utc": ["2026-10-16T17:20:52.203723+00:00", "2026-11-25T19:40:16.286060+00:00"],
                "note": "Legacy bot.db (inactive since 2026-11-25; sum(bruto)=0.0 across 65 rows). Local data/bot.db is 0 bytes.",
            },
        },
        "future_non_invasive_integration": {
            "recommended_pipeline": (
                "Periodic read-only pull (scp/rsync) of Oracle VM grid_paper_shadows_state.json -> daily append-only "
                "snapshot ledger -> compute_monthly_from_daily_snapshots() -> Contract 1.0.0 JSON consumed by Dashboard Phase."
            ),
            "grid_expert_modified": False,
            "dashboard_modified": False,
        },
    }
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    (artifacts_dir / "phase10_grid_ops_bridge_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    res = generate_grid_ops_audit_artifact()
    print(json.dumps({"read_only": res["read_only"], "local_bot_db_bytes": res["local_sources"]["local_bot_db"]["size_bytes"]}, indent=2))
