"""Deterministic guardrails for read-only prospective AMM observations."""
from __future__ import annotations

import hashlib
import json
import subprocess
import argparse
import heapq
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


FAILURE_CLASSES = {
    "radar_unavailable",
    "quote_tech_error",
    "no_route_or_illiquid",
    "schedule_drift_expired",
    "token_mechanics_restricted",
    "post_discovery_invalidated",
}

HORIZONS_MINUTES = (0, 1, 5, 15, 60, 240, 1440)
HORIZON_TTLS_SECONDS = {0: 30, 1: 30, 5: 45, 15: 90, 60: 180, 240: 300, 1440: 600}
NOTIONALS_USD = (5, 10, 25)
ADMISSION_SECONDS = 24 * 60 * 60
DRAIN_SECONDS = 24 * 60 * 60
CYCLE_SECONDS = 180
DISCOVERY_SPACING_SECONDS = 10


def phase_at(elapsed_seconds: float) -> str:
    if elapsed_seconds < 0:
        raise ValueError("elapsed_seconds must be >= 0")
    if elapsed_seconds < ADMISSION_SECONDS:
        return "ADMISSION"
    if elapsed_seconds < ADMISSION_SECONDS + DRAIN_SECONDS:
        return "DRAIN"
    return "COMPLETED"


def _normalize_address(address: str, network: Optional[str] = None) -> str:
    """Normalize EVM addresses to lowercase while preserving Base58 case on Solana."""
    clean = str(address).strip()
    if network == "solana":
        return clean
    if network == "bsc" or clean.startswith(("0x", "0X")):
        return clean.lower()
    if len(clean) >= 32:
        return clean
    return clean.lower()


def admit_one_newest(
    rows: Iterable[Dict[str, Any]],
    admitted_addresses: set[str],
    network: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Admit at most one unseen pool: newest timestamp, then normalized address."""
    normalized_admitted = {_normalize_address(a, network) for a in admitted_addresses}
    candidates = []
    for row in rows:
        attrs = row.get("attributes") or {}
        address = attrs.get("address") or row.get("id")
        created = _created_at(row)
        norm_addr = _normalize_address(str(address), network) if address else ""
        if norm_addr and created and norm_addr not in normalized_admitted:
            candidates.append((created, norm_addr, row))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def quote_jobs(pool_key: str, observed_monotonic: float) -> List[Tuple[float, int, str, int, float]]:
    """One buy and one sell job per notional and horizon, ordered by horizon."""
    jobs = []
    for horizon in HORIZONS_MINUTES:
        due = observed_monotonic + horizon * 60
        for notional in NOTIONALS_USD:
            for direction in ("buy", "sell"):
                jobs.append((due, horizon, pool_key, notional, direction))
    return jobs


def pace_quote_jobs(jobs: Iterable[Tuple[float, int, str, int, str]], provider_interval_seconds: float,
                    now_monotonic: float = 0.0) -> Dict[str, Any]:
    """Simulate paced queue by due horizon; expired jobs are discarded, never shifted."""
    if provider_interval_seconds <= 0:
        raise ValueError("provider_interval_seconds must be > 0")
    queue = []
    for due, horizon, pool_key, notional, direction in jobs:
        ttl = HORIZON_TTLS_SECONDS[horizon]
        heapq.heappush(queue, (due, horizon, pool_key, notional, direction, ttl))
    next_request = now_monotonic
    completed, expired = [], []
    while queue:
        due, horizon, pool_key, notional, direction, ttl = heapq.heappop(queue)
        sent_at = max(due, next_request)
        if sent_at > due + ttl:
            expired.append({"pool": pool_key, "horizon_min": horizon, "notional_usd": notional,
                            "direction": direction, "failure_class": "schedule_drift_expired"})
            continue
        completed.append({"pool": pool_key, "horizon_min": horizon, "notional_usd": notional,
                          "direction": direction, "sent_at_monotonic": sent_at})
        next_request = sent_at + provider_interval_seconds
    return {"completed": completed, "expired": expired}


def dry_run(base_preregistration: Path, addendum: Path, manifest_path: Path) -> Dict[str, Any]:
    config = {"mode": "dry-run", "cycle_seconds": CYCLE_SECONDS, "p_max_per_network": 1,
              "discovery_spacing_seconds": DISCOVERY_SPACING_SECONDS,
              "provider_interval_seconds": {"jupiter": 3.0, "bsc_rpc": 3.0},
              "horizons_minutes": list(HORIZONS_MINUTES), "notionals_usd": list(NOTIONALS_USD),
              "ttls_seconds": HORIZON_TTLS_SECONDS, "retries": 0,
              "planned_admission_seconds": ADMISSION_SECONDS, "planned_total_seconds": ADMISSION_SECONDS + DRAIN_SECONDS}
    manifest = write_execution_manifest(manifest_path, base_preregistration=base_preregistration,
                                        addendum=addendum, effective_config=config)
    pool = {"attributes": {"address": "dry-run-pool-b", "pool_created_at": "2026-12-26T00:00:00Z"}}
    admitted = admit_one_newest([pool, {"attributes": {"address": "dry-run-pool-a", "pool_created_at": "2026-12-26T00:00:00Z"}}], set())
    jobs = [(0.0, horizon, "collision-pool-{}".format(horizon), notional, direction)
            for horizon in (0, 15, 60, 240, 1440)
            for notional in NOTIONALS_USD for direction in ("buy", "sell")]
    paced = pace_quote_jobs(jobs, 3.0)
    result = {"manifest_written": manifest_path.exists(), "admitted_address": (admitted.get("attributes") or {}).get("address"),
              "admission_count_this_cycle": 1, "collision_horizons": [0, 15, 60, 240, 1440],
              "priority_horizons_observed": list(dict.fromkeys(x["horizon_min"] for x in paced["completed"])),
              "t0_last_quote_at_seconds": max(x["sent_at_monotonic"] for x in paced["completed"] if x["horizon_min"] == 0),
              "expired_jobs": len(paced["expired"]), "phase_checks": [phase_at(0), phase_at(ADMISSION_SECONDS), phase_at(ADMISSION_SECONDS + DRAIN_SECONDS)],
              "economic_calls": 0, "network_calls": 0}
    return result


def _created_at(row: Dict[str, Any]) -> Optional[datetime]:
    value = (row.get("attributes") or {}).get("pool_created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def discover_pages(
    pages: Iterable[Iterable[Dict[str, Any]]],
    watermark: Optional[datetime],
    p_max: int,
    network: Optional[str] = None,
) -> Dict[str, Any]:
    """Deduplicate in page order and stop at the prior-cycle timestamp watermark."""
    if p_max < 1:
        raise ValueError("p_max must be >= 1")
    unique: Dict[str, Dict[str, Any]] = {}
    pages_read = 0
    reached_watermark = watermark is None
    truncated = False
    for page in pages:
        if pages_read >= p_max:
            truncated = not reached_watermark
            break
        pages_read += 1
        for row in page:
            attrs = row.get("attributes") or {}
            address = attrs.get("address") or row.get("id")
            created = _created_at(row)
            if not address or created is None:
                continue
            if watermark is not None and created <= watermark:
                reached_watermark = True
                continue
            unique.setdefault(_normalize_address(str(address), network), row)
    else:
        truncated = not reached_watermark
    if pages_read >= p_max and not reached_watermark:
        truncated = True
    return {"pools": list(unique.values()), "pages_read": pages_read,
            "reached_watermark": reached_watermark, "discovery_truncated": truncated,
            "discovery_mode": "watermark" if watermark is not None else "snapshot"}


def classify_failure(kind: str) -> str:
    if kind not in FAILURE_CLASSES:
        raise ValueError("unknown failure class: {}".format(kind))
    return kind


def quote_is_expired(scheduled_at: float, now: float, ttl_seconds: float) -> bool:
    if ttl_seconds < 0:
        raise ValueError("ttl_seconds must be >= 0")
    return now > scheduled_at + ttl_seconds


def quote_response_within_ttl(scheduled_at: float, received_at: float, ttl_seconds: float) -> bool:
    """Validate TTL at response receipt time (not only before dispatch)."""
    return not quote_is_expired(scheduled_at, received_at, ttl_seconds)


def chain_sell_amount(buy_quote: Dict[str, Any]) -> Optional[int]:
    """Return exact expected raw outAmount from a buy quote to chain the sell leg."""
    raw = buy_quote.get("outAmount")
    if raw is None:
        return None
    try:
        amt = int(raw)
    except (TypeError, ValueError):
        return None
    return amt if amt > 0 else None


def page_retry_allowed(attempt: int, cycle_deadline_monotonic: float, now_monotonic: float,
                       timeout_seconds: float, max_retries: int = 1) -> bool:
    """Permit only configured retries that can finish inside the current cycle."""
    if attempt < 0 or max_retries < 0 or timeout_seconds <= 0:
        return False
    return attempt < max_retries and now_monotonic + timeout_seconds <= cycle_deadline_monotonic


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def execution_manifest(base_preregistration: Path, addendum: Path, effective_config: Dict[str, Any],
                       started_utc: Optional[datetime] = None, repository: Optional[Path] = None) -> Dict[str, Any]:
    """Build a compact manifest; caller writes it before any economic quote call."""
    root = repository or Path(__file__).resolve().parents[3]
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(root), text=True,
                                         stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=str(root), text=True,
                                             stderr=subprocess.DEVNULL).strip())
    except (OSError, subprocess.CalledProcessError):
        commit = "UNAVAILABLE"
        dirty = None
    stamp = started_utc or datetime.now(timezone.utc)
    return {"started_at_utc": stamp.astimezone(timezone.utc).isoformat(),
            "base_preregistration_path": str(base_preregistration),
            "base_preregistration_sha256": sha256_file(base_preregistration),
            "addendum_path": str(addendum), "addendum_sha256": sha256_file(addendum),
            "git_commit": commit, "git_dirty": dirty, "effective_config": effective_config}


def write_execution_manifest(path: Path, **kwargs: Any) -> Dict[str, Any]:
    manifest = execution_manifest(**kwargs)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="D05 AMM collector guardrails")
    parser.add_argument("--dry-run", action="store_true", help="run offline scheduler and manifest checks")
    parser.add_argument("--manifest", type=Path, default=Path("/tmp/d05-amm-dry-run-manifest.json"))
    args = parser.parse_args()
    if not args.dry_run:
        raise SystemExit("Economic collection is disabled pending explicit approval and remote anchoring.")
    root = Path(__file__).resolve().parents[3]
    result = dry_run(root / "research/quant_lab/defi/D05_AMM_PROSPECTIVE_PREREGISTER_01.json",
                     root / "research/quant_lab/defi/D05_AMM_OPERATIONAL_ADDENDUM_01.md", args.manifest)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
