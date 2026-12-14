"""Offline, read-only event timing diagnostics on the frozen D02 cohort."""
from __future__ import annotations

import gzip
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "research/quant_lab/artifacts/defi"


def _utc(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _quantile(values: List[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lo = int(position)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)


def run() -> Dict[str, Any]:
    source = ART / "d02_pumpfun_launch_cohorts.jsonl.gz"
    with gzip.open(source, "rt", encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    all_delays: List[float] = []
    by_day: Dict[str, Any] = {}
    for day in sorted({row["source_day"] for row in rows}):
        cohort = [row for row in rows if row.get("source_day") == day]
        delays = []
        for row in cohort:
            created, migrated = _utc(row.get("created")), _utc(row.get("migrated_at"))
            if created is not None and migrated is not None and migrated >= created:
                delays.append(migrated - created)
        all_delays.extend(delays)
        by_day[day] = {
            "launches": len(cohort), "migrations_observed": len(delays),
            "share_migrated_at_extract": len(delays) / len(cohort) if cohort else None,
            "migration_delay_seconds": {
                "p10": round(_quantile(delays, 0.10), 3) if delays else None,
                "median": round(statistics.median(delays), 3) if delays else None,
                "p90": round(_quantile(delays, 0.90), 3) if delays else None,
                "p99": round(_quantile(delays, 0.99), 3) if delays else None,
                "max": round(max(delays), 3) if delays else None,
            },
        }
    result = {
        "pilot_id": "D03-PUMPFUN-MIGRATION-EVENT-001",
        "classification": "EVENT_TIMESTAMP_DESCRIPTIVE_NO_EVENT_RETURN",
        "source_rows": len(rows), "unique_mints": len({r.get("mint") for r in rows}),
        "invalid_migration_before_create": sum(
            _utc(r.get("migrated_at")) is not None and _utc(r.get("created")) is not None
            and _utc(r["migrated_at"]) < _utc(r["created"]) for r in rows
        ),
        "by_day": by_day,
        "all_migration_delays_seconds": {
            "n": len(all_delays), "p10": _quantile(all_delays, 0.10),
            "median": statistics.median(all_delays) if all_delays else None,
            "p90": _quantile(all_delays, 0.90), "p99": _quantile(all_delays, 0.99),
            "max": max(all_delays) if all_delays else None,
        },
        "event_return": None,
        "reason": "No event-aligned market price, executed trades, liquidity depth, or costs are present in launch feeds.",
    }
    (ART / "d03_event_migration_pilot.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
