"""Bounded read-only Pump.fun launch-cohort extract and point-in-time diagnostics."""
from __future__ import annotations

import gzip
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "research/quant_lab/artifacts/defi"
DAYS = ("2026-11-28", "2026-11-29")
BASE = "https://pumpdata.fun/launches/{}.json"


def _wilson(successes: int, total: int) -> List[float] | None:
    if total == 0:
        return None
    z = 1.959963984540054
    p = successes / total
    den = 1 + z * z / total
    center = (p + z * z / (2 * total)) / den
    half = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / den
    return [round(max(0.0, center - half), 8), round(min(1.0, center + half), 8)]


def _fetch(day: str) -> Dict[str, Any]:
    request = Request(BASE.format(day), headers={
        "Accept": "application/json", "User-Agent": "CryptoBot-QuantLab-Research/0.1",
    })
    started = time.perf_counter()
    with urlopen(request, timeout=60) as response:
        body = response.read()
        result = json.loads(body.decode("utf-8"))
        metadata = {
            "http_status": response.status,
            "content_length_bytes": len(body),
            "x_data_as_of": response.headers.get("X-Data-As-Of"),
            "x_live_as_of": response.headers.get("X-Live-As-Of"),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    if not isinstance(result, dict) or not isinstance(result.get("columns"), list) or not isinstance(result.get("launches"), list):
        raise ValueError("Unexpected launch feed schema for {}".format(day))
    result["_transport"] = metadata
    return result


def _metrics(rows: List[Dict[str, Any]], outcome_field: str = "migrated_at") -> Dict[str, Any]:
    observed = [r for r in rows if r.get("created") is not None]
    outcome = lambda r: bool(r.get(outcome_field)) if isinstance(r.get(outcome_field), bool) else r.get(outcome_field) is not None
    baseline_n = sum(outcome(r) for r in observed)
    baseline = baseline_n / len(observed) if observed else None
    rules = {
        "buyer_count_ge_5": lambda r: r.get("buyers_first_10s") is not None and r["buyers_first_10s"] >= 5,
        "bundle_share_le_15pct": lambda r: r.get("bundle_supply_share") is not None and r["bundle_supply_share"] <= 0.15,
        "prior_creator_graduation": lambda r: r.get("deployer_graduations_before") is not None and r["deployer_graduations_before"] >= 1,
        "selective_combination": lambda r: (r.get("buyers_first_10s") is not None and r["buyers_first_10s"] >= 5
            and r.get("bundle_supply_share") is not None and r["bundle_supply_share"] <= 0.15
            and r.get("deployer_graduations_before") is not None and r["deployer_graduations_before"] >= 1),
    }
    out = {"n_launches": len(rows), "n_with_creation_time": len(observed),
           "migration_observed": baseline_n, "migration_share_observed": baseline,
           "outcome_note": "Migration is a completion proxy, not a return; records are right-censored at retrieval.",
           "rules": {}}
    for name, predicate in rules.items():
        cohort = [r for r in observed if predicate(r)]
        successes = sum(outcome(r) for r in cohort)
        rate = successes / len(cohort) if cohort else None
        out["rules"][name] = {
            "n_signal": len(cohort), "signal_coverage": len(cohort) / len(observed) if observed else None,
            "n_migrated": successes, "migration_share": rate,
            "difference_vs_all_launches_pp": (rate - baseline) * 100 if rate is not None and baseline is not None else None,
            "migration_wilson_95pct": _wilson(successes, len(cohort)),
        }
    return out


def _unix(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def analyze_saved() -> Dict[str, Any]:
    """Recompute frozen cohort and 24h migration diagnostics without network calls."""
    path = ART / "d02_pumpfun_launch_cohorts.jsonl.gz"
    with gzip.open(path, "rt", encoding="utf-8") as source:
        rows = [json.loads(line) for line in source if line.strip()]
    prereg = json.loads((ROOT / "research/quant_lab/defi/D02_HISTORY_AMENDMENT_01.json").read_text(encoding="utf-8"))
    cutoff_text = prereg["frozen_rule"]["cutoff_utc"]
    cutoff = datetime.fromisoformat(cutoff_text.replace("Z", "+00:00")).timestamp()
    mature = []
    for row in rows:
        created = _unix(row.get("created"))
        if created is None or created > cutoff:
            continue
        migrated = _unix(row.get("migrated_at"))
        mature.append(dict(row, migrated_within_24h=migrated is not None and migrated <= created + 86400))
    fixed_by_day = {
        day: _metrics([r for r in mature if r.get("source_day") == day], "migrated_within_24h")
        for day in DAYS
    }
    summary_path = ART / "d02_pumpfun_launch_history_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["fixed_24h_migration_proxy"] = {
        "cutoff_utc": cutoff_text, "eligible_n": len(mature),
        "excluded_as_not_yet_24h_observed": len(rows) - len(mature),
        "metrics": _metrics(mature, "migrated_within_24h"),
        "by_day": fixed_by_day,
        "label_note": "For eligible launches, true means migrated by launch+24h; later migration is false at this horizon.",
    }
    summary["data_quality"] = {
        "row_count": len(rows), "unique_mints": len({r.get("mint") for r in rows}),
        "duplicate_mints": len(rows) - len({r.get("mint") for r in rows}),
        "missing_buyers_first_10s": sum(r.get("buyers_first_10s") is None for r in rows),
        "missing_bundle_share": sum(r.get("bundle_supply_share") is None for r in rows),
        "missing_creator_history": sum(r.get("deployer_graduations_before") is None for r in rows),
        "migration_before_creation": sum(
            _unix(r.get("migrated_at")) is not None and _unix(r.get("created")) is not None
            and _unix(r.get("migrated_at")) < _unix(r.get("created")) for r in rows
        ),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def run() -> Dict[str, Any]:
    ART.mkdir(parents=True, exist_ok=True)
    all_rows: List[Dict[str, Any]] = []
    day_summaries: Dict[str, Any] = {}
    snapshots: List[Dict[str, Any]] = []
    for i, day in enumerate(DAYS):
        feed = _fetch(day)
        columns = feed["columns"]
        rows = [dict(zip(columns, values)) for values in feed["launches"]]
        for row in rows:
            row["source_day"] = day
        path = ART / "d02_pumpfun_launch_cohorts.jsonl.gz"
        mode = "wt" if i == 0 else "at"
        with gzip.open(path, mode, encoding="utf-8", newline="\n") as output:
            for row in rows:
                output.write(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
        all_rows.extend(rows)
        day_summaries[day] = _metrics(rows)
        snapshots.append({"day": day, "declared_count": feed.get("count"),
                          "received_count": len(rows), "complete": feed.get("complete"),
                          "complete_to": feed.get("complete_to"), "transport": feed["_transport"]})
        # One request per UTC day, well below the published anonymous quota.
        time.sleep(2.1)
    result = {
        "pilot_id": "D02-PUMPDATA-RECENT-COHORT-001",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification": "DATA_INSUFFICIENT_FOR_TRADING_PNL",
        "source": "pumpdata.fun public daily launches endpoint; API says ledger-derived; source not independently audited",
        "historical_window_requested": list(DAYS),
        "snapshots": snapshots,
        "all_rows": _metrics(all_rows),
        "by_day": day_summaries,
        "fixed_24h_migration_proxy": {},
        "dataset": {"path": "research/quant_lab/artifacts/defi/d02_pumpfun_launch_cohorts.jsonl.gz",
                    "rows": len(all_rows), "includes_non_migrated": sum(r.get("migrated_at") is None for r in all_rows),
                    "all_rows_preserved": True},
        "economics": {"entry_capitals_usd": [5, 10, 25, 50, 100], "monthly_return_pct": None,
                      "trade_pnl": None, "reason": "Feed has no aligned price path, swaps/fills, depth, or cost series; migration alone cannot be treated as a profitable trade."},
        "limitations": ["Only latest two complete UTC-day feeds available without paid bulk access; no 30-90 day token-level cohort.",
                        "Outcome is right-censored at extraction; very recent launches had unequal time to migrate.",
                        "First-10-second bundle and buyer count become usable only at/after 10 seconds.",
                        "Migration is not proof of liquidity or exitability.",
                        "No BNB Four.meme historical event dataset obtained in this pilot.",
                        "No real entries, wallet addresses, or transactions were used."],
    }
    cutoff = datetime.fromisoformat("2026-11-29T19:54:20+00:00").timestamp()
    mature = []
    for row in all_rows:
        created = _unix(row.get("created"))
        if created is None or created > cutoff:
            continue
        migrated = _unix(row.get("migrated_at"))
        mature.append(dict(row, migrated_within_24h=(migrated is not None and migrated <= created + 24 * 3600)))
    result["fixed_24h_migration_proxy"] = {
        "cutoff_utc": "2026-11-29T19:54:20Z", "eligible_n": len(mature),
        "excluded_as_not_yet_24h_observed": len(all_rows) - len(mature),
        "metrics": _metrics(mature, outcome_field="migrated_within_24h"),
        "label_note": "For eligible launches, true means migrated by launch+24h; a migration after 24h is false for this fixed horizon.",
    }
    (ART / "d02_pumpfun_launch_history_summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    if "--offline" in sys.argv:
        print(json.dumps(analyze_saved(), indent=2))
    else:
        print(json.dumps(run(), indent=2))
