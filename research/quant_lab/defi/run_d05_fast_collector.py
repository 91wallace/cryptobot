"""Executable D05_FAST 2h15 read-only collector with incremental persistence & --resume.

Supports:
  --dry-run                100% offline simulated 20-minute accelerated run + resume check
  --live --confirm-live    Live 2h15 read-only collection (120m ADMISSION + 15m DRAIN)
  --resume <run_dir>       Resume an interrupted run from persisted state.json
"""
from __future__ import annotations

import argparse
import heapq
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from research.quant_lab.defi.amm_observation_collector import (
    _normalize_address,
    admit_one_newest,
    discover_pages,
    execution_manifest,
    quote_is_expired,
    quote_response_within_ttl,
    sha256_file,
)
from research.quant_lab.defi.d05_fast_adapters import (
    BscLiveAdapter,
    GeckoDiscoveryClient,
    SolanaLiveAdapter,
    USER_AGENT_D05_FAST,
    parse_gecko_pool_summary,
)

ROOT = Path(__file__).resolve().parents[3]
D05_BASE_PREREGISTER = ROOT / "research/quant_lab/defi/D05_AMM_PROSPECTIVE_PREREGISTER_01.json"
D05_FAST_PREREGISTER = ROOT / "research/quant_lab/defi/D05_FAST_PREREGISTER_01.json"
D05_BASE_EXPECTED_SHA256 = "986bf6b9cbb5f75ebc5029ee7110406814a46856a04492c1b8a8e48c073e4800"

FAST_HORIZONS_MINUTES = (0, 1, 5, 15)
FAST_HORIZON_TTLS_SECONDS = {0: 30, 1: 30, 5: 45, 15: 60}
FAST_NOTIONAL_USD = 10.0
FAST_ADMISSION_SECONDS = 2 * 60 * 60  # 7200s (2h)
FAST_DRAIN_SECONDS = 15 * 60  # 900s (15m)
FAST_CYCLE_SECONDS = 60
FAST_STAGGER_SECONDS = 30
FAST_QUOTE_TIMEOUT_SECONDS = 10.0
FAST_MIN_COVERAGE_PCT = 95.0
BLOCKED_EXIT_CLASSES = {
    "no_route_or_illiquid",
    "token_mechanics_restricted",
    "post_discovery_invalidated",
}
ALL_FAILURE_CLASSES = (
    "radar_unavailable",
    "quote_tech_error",
    "no_route_or_illiquid",
    "schedule_drift_expired",
    "token_mechanics_restricted",
    "post_discovery_invalidated",
    "unsupported_venue",
)


class _SystemClock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class SimulatedClock:
    """Deterministic virtual clock for accelerated offline --dry-run tests."""

    def __init__(self, start_epoch: float = 1_766_700_000.0):
        self._now = float(start_epoch)

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self._now += seconds


def _utc_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, sort_keys=True, indent=2) + "\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _append_jsonl(path: Path, row: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")


@dataclass
class CollectorConfig:
    admission_seconds: int = FAST_ADMISSION_SECONDS
    drain_seconds: int = FAST_DRAIN_SECONDS
    cycle_seconds: int = FAST_CYCLE_SECONDS
    stagger_seconds: int = FAST_STAGGER_SECONDS
    quote_timeout_seconds: float = FAST_QUOTE_TIMEOUT_SECONDS
    notional_usd: float = FAST_NOTIONAL_USD
    horizons_minutes: Tuple[int, ...] = FAST_HORIZONS_MINUTES
    max_pools_per_network: Optional[int] = None


class D05FastCollector:
    """Incremental-state orchestrator for D05_FAST prospective observation."""

    def __init__(
        self,
        run_dir: Path,
        discovery_fn: Callable[[str], Dict[str, Any]],
        solana_quote_fn: Callable[[Dict[str, Any], int, bool, Optional[Dict[str, Any]], Optional[float]], Dict[str, Any]],
        solana_inspect_fn: Callable[[str], Dict[str, Any]],
        bsc_quote_fn: Callable[[Dict[str, Any], int, bool, Optional[float]], Dict[str, Any]],
        bsc_state_override_supported: Optional[bool],
        config: Optional[CollectorConfig] = None,
        clock: Any = None,
        mode: str = "live",
    ):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.discovery_fn = discovery_fn
        self.solana_quote_fn = solana_quote_fn
        self.solana_inspect_fn = solana_inspect_fn
        self.bsc_quote_fn = bsc_quote_fn
        self.bsc_state_override_supported = bsc_state_override_supported
        self.config = config or CollectorConfig()
        self.clock = clock or _SystemClock()
        self.mode = mode

        self.manifest_path = self.run_dir / "manifest.json"
        self.state_path = self.run_dir / "state.json"
        self.discovery_log_path = self.run_dir / "discovery_cycles.jsonl"
        self.quote_log_path = self.run_dir / "quote_observations.jsonl"
        self.summary_path = self.run_dir / "run_summary.json"
        self.state: Dict[str, Any] = {}

    def initialize_or_resume(self, resume: bool = False) -> None:
        if resume:
            if not self.state_path.exists():
                raise FileNotFoundError(f"Cannot resume: missing {self.state_path}")
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.state["resume_count"] = int(self.state.get("resume_count", 0)) + 1
            self._save_state()
            return

        if self.state_path.exists():
            raise FileExistsError(f"Run directory already contains state.json: {self.run_dir} (pass --resume)")

        base_sha = sha256_file(D05_BASE_PREREGISTER)
        if base_sha != D05_BASE_EXPECTED_SHA256:
            raise RuntimeError(
                f"D05 base preregister SHA-256 mismatch! expected {D05_BASE_EXPECTED_SHA256}, got {base_sha}"
            )
        fast_sha = sha256_file(D05_FAST_PREREGISTER)

        start_epoch = self.clock.now()
        admission_end = start_epoch + self.config.admission_seconds
        drain_end = admission_end + self.config.drain_seconds

        effective_cfg = {
            "mode": self.mode,
            "networks": ["solana", "bsc"],
            "horizons_minutes": list(self.config.horizons_minutes),
            "ttls_seconds": FAST_HORIZON_TTLS_SECONDS,
            "notional_usd": self.config.notional_usd,
            "admission_seconds": self.config.admission_seconds,
            "drain_seconds": self.config.drain_seconds,
            "cycle_seconds": self.config.cycle_seconds,
            "stagger_seconds": self.config.stagger_seconds,
            "quote_timeout_seconds": self.config.quote_timeout_seconds,
            "max_pools_per_network": self.config.max_pools_per_network,
            "user_agent": USER_AGENT_D05_FAST,
            "bsc_state_override_supported": self.bsc_state_override_supported,
            "d05_fast_preregister_sha256": fast_sha,
            "d05_base_preregister_sha256": base_sha,
            "d05_base_preregister_untouched": True,
            "planned_admission_utc": _utc_iso(admission_end),
            "planned_drain_end_utc": _utc_iso(drain_end),
        }
        manifest = execution_manifest(
            base_preregistration=D05_FAST_PREREGISTER,
            addendum=D05_BASE_PREREGISTER,
            effective_config=effective_cfg,
            started_utc=datetime.fromtimestamp(start_epoch, timezone.utc),
            repository=ROOT,
        )
        manifest["d05_fast_preregister_sha256"] = fast_sha
        manifest["d05_base_preregister_sha256"] = base_sha
        manifest["d05_base_preregister_untouched"] = True
        _atomic_write_json(self.manifest_path, manifest)

        self.state = {
            "run_id": f"d05-fast-{int(start_epoch)}",
            "mode": self.mode,
            "phase": "ADMISSION",
            "started_epoch": start_epoch,
            "admission_end_epoch": admission_end,
            "drain_end_epoch": drain_end,
            "resume_count": 0,
            "next_discovery_epoch": {
                "solana": start_epoch,
                "bsc": start_epoch + self.config.stagger_seconds,
            },
            "cycle_counts": {
                "solana": {"total": 0, "valid": 0, "radar_unavailable": 0},
                "bsc": {"total": 0, "valid": 0, "radar_unavailable": 0},
            },
            "watermarks": {"solana": None, "bsc": None},
            "admitted_addresses": {"solana": [], "bsc": []},
            "pools": {},
            "jobs": [],
            "failure_counts": {fc: 0 for fc in ALL_FAILURE_CLASSES},
        }
        self._save_state()

    def _save_state(self) -> None:
        _atomic_write_json(self.state_path, self.state)

    def _phase_now(self, now_epoch: float) -> str:
        if now_epoch < float(self.state["admission_end_epoch"]):
            return "ADMISSION"
        if now_epoch < float(self.state["drain_end_epoch"]):
            return "DRAIN"
        return "COMPLETED"

    def _all_networks_capped(self) -> bool:
        cap = self.config.max_pools_per_network
        if cap is None:
            return False
        return all(len(self.state["admitted_addresses"][net]) >= cap for net in ("solana", "bsc"))

    def _run_discovery_cycle(self, network: str, now_epoch: float) -> None:
        cap = self.config.max_pools_per_network
        if cap is not None and len(self.state["admitted_addresses"][network]) >= cap:
            return

        counts = self.state["cycle_counts"][network]
        counts["total"] += 1
        cycle_idx = counts["total"]

        resp = self.discovery_fn(network)
        if not resp.get("ok"):
            counts["radar_unavailable"] += 1
            fc = resp.get("failure_class") or "radar_unavailable"
            self.state["failure_counts"][fc] = self.state["failure_counts"].get(fc, 0) + 1
            _append_jsonl(self.discovery_log_path, {
                "cycle_idx": cycle_idx,
                "network": network,
                "utc": _utc_iso(now_epoch),
                "status": "FAILED",
                "failure_class": fc,
                "http_status": resp.get("http_status"),
                "latency_ms": resp.get("latency_ms"),
            })
            self._save_state()
            return

        counts["valid"] += 1
        raw_pools = resp.get("pools") or []
        disc = discover_pages([raw_pools], watermark=None, p_max=1, network=network)
        admitted_set = set(self.state["admitted_addresses"][network])
        chosen_raw = admit_one_newest(disc["pools"], admitted_set, network=network)

        admitted_key: Optional[str] = None
        if chosen_raw is not None:
            parsed = parse_gecko_pool_summary(chosen_raw, network)
            addr = parsed["pool_address"]
            admitted_set.add(addr)
            self.state["admitted_addresses"][network].append(addr)
            created_str = parsed.get("pool_created_at")
            if created_str:
                self.state["watermarks"][network] = created_str.replace("Z", "+00:00")

            pool_key = f"{network}:{addr}"
            admitted_key = pool_key
            mint_info = (
                self.solana_inspect_fn(parsed["base_token"])
                if network == "solana" and parsed.get("base_token")
                else None
            )
            self.state["pools"][pool_key] = {
                "pool_key": pool_key,
                "network": network,
                "pool_address": addr,
                "name": parsed.get("name") or "",
                "pool_created_at": parsed.get("pool_created_at"),
                "reserve_in_usd": parsed.get("reserve_in_usd"),
                "dex_id": parsed["dex_id"],
                "base_token": parsed["base_token"],
                "quote_token": parsed["quote_token"],
                "quote_token_price_usd": parsed.get("quote_token_price_usd"),
                "admitted_epoch": now_epoch,
                "admitted_utc": _utc_iso(now_epoch),
                "mint_info": mint_info,
                "had_t0_buy": False,
                "had_t0_route": False,
                "exit_blocked": False,
                "blocked_horizons": [],
                "horizons": {},
            }
            for h in self.config.horizons_minutes:
                self.state["jobs"].append({
                    "job_id": f"{pool_key}:h{h}",
                    "pool_key": pool_key,
                    "network": network,
                    "horizon_min": h,
                    "due_epoch": now_epoch + h * 60.0,
                    "ttl_seconds": FAST_HORIZON_TTLS_SECONDS[h],
                    "status": "pending",
                    "retries_used": 0,
                })

        _append_jsonl(self.discovery_log_path, {
            "cycle_idx": cycle_idx,
            "network": network,
            "utc": _utc_iso(now_epoch),
            "status": "OK",
            "pools_returned": len(raw_pools),
            "admitted_pool": admitted_key,
            "latency_ms": resp.get("latency_ms"),
        })
        self._save_state()

    def _execute_quote_job(self, job: Dict[str, Any]) -> None:
        pool = self.state["pools"][job["pool_key"]]
        network = job["network"]
        horizon = int(job["horizon_min"])
        due = float(job["due_epoch"])
        ttl = float(job["ttl_seconds"])
        now_start = self.clock.now()

        if quote_is_expired(due, now_start, ttl):
            self._finish_job(job, pool, status="expired", failure_class="schedule_drift_expired", res=None, now_end=now_start)
            return

        attempt_res: Dict[str, Any] = {}
        while True:
            rem_ttl = (due + ttl) - self.clock.now()
            if rem_ttl <= 0:
                self._finish_job(job, pool, status="expired", failure_class="schedule_drift_expired", res=None, now_end=self.clock.now())
                return

            if network == "solana":
                attempt_res = self.solana_quote_fn(
                    pool,
                    horizon,
                    bool(pool.get("had_t0_route")),
                    pool.get("mint_info"),
                    rem_ttl,
                )
            else:
                attempt_res = self.bsc_quote_fn(
                    pool,
                    horizon,
                    bool(pool.get("had_t0_route")),
                    rem_ttl,
                )

            now_after = self.clock.now()
            if attempt_res.get("ok"):
                if not quote_response_within_ttl(due, now_after, ttl):
                    self._finish_job(job, pool, status="expired", failure_class="schedule_drift_expired", res=attempt_res, now_end=now_after)
                    return
                self._finish_job(job, pool, status="completed", failure_class=None, res=attempt_res, now_end=now_after)
                return

            fc = attempt_res.get("failure_class") or "quote_tech_error"
            can_retry = (
                fc == "quote_tech_error"
                and int(job.get("retries_used", 0)) < 1
                and ((due + ttl) - now_after) > self.config.quote_timeout_seconds
            )
            if can_retry:
                job["retries_used"] = int(job.get("retries_used", 0)) + 1
                self._save_state()
                continue

            if not quote_response_within_ttl(due, now_after, ttl) and fc == "quote_tech_error":
                fc = "schedule_drift_expired"
                self._finish_job(job, pool, status="expired", failure_class=fc, res=attempt_res, now_end=now_after)
            else:
                self._finish_job(job, pool, status="failed", failure_class=fc, res=attempt_res, now_end=now_after)
            return

    def _finish_job(
        self,
        job: Dict[str, Any],
        pool: Dict[str, Any],
        status: str,
        failure_class: Optional[str],
        res: Optional[Dict[str, Any]],
        now_end: float,
    ) -> None:
        horizon = int(job["horizon_min"])
        job["status"] = status
        job["failure_class"] = failure_class
        job["finished_epoch"] = now_end

        exit_blocked = False
        if status == "completed" and res:
            if horizon == 0:
                pool["had_t0_buy"] = True
                pool["had_t0_route"] = True
        elif res and horizon == 0 and (res.get("buy") or {}).get("ok"):
            pool["had_t0_buy"] = True

        if (
            pool.get("had_t0_buy")
            and failure_class in BLOCKED_EXIT_CLASSES
            and (res or {}).get("leg") in ("sell", "sell_sim", None)
        ):
            exit_blocked = True
            pool["exit_blocked"] = True
            if horizon not in pool["blocked_horizons"]:
                pool["blocked_horizons"].append(horizon)

        if failure_class:
            self.state["failure_counts"][failure_class] = self.state["failure_counts"].get(failure_class, 0) + 1

        pool["horizons"][str(horizon)] = {
            "status": status,
            "failure_class": failure_class,
            "exit_blocked": exit_blocked,
            "gross_return_ratio": (res or {}).get("gross_return_ratio"),
            "retries_used": job.get("retries_used", 0),
        }

        _append_jsonl(self.quote_log_path, {
            "job_id": job["job_id"],
            "pool_key": job["pool_key"],
            "network": job["network"],
            "horizon_min": horizon,
            "scheduled_utc": _utc_iso(float(job["due_epoch"])),
            "finished_utc": _utc_iso(now_end),
            "status": status,
            "failure_class": failure_class,
            "exit_blocked": exit_blocked,
            "gross_return_ratio": (res or {}).get("gross_return_ratio"),
            "retries_used": job.get("retries_used", 0),
            "sell_sim_mode": ((res or {}).get("sell_sim") or {}).get("sell_sim_mode"),
        })
        self._save_state()

    def build_summary(self) -> Dict[str, Any]:
        cov_by_net: Dict[str, Any] = {}
        degraded = False
        for net in ("solana", "bsc"):
            c = self.state["cycle_counts"][net]
            tot = int(c["total"])
            val = int(c["valid"])
            pct = round((val / tot) * 100.0, 2) if tot > 0 else 0.0
            net_deg = pct < FAST_MIN_COVERAGE_PCT
            if net_deg:
                degraded = True
            cov_by_net[net] = {
                "total_cycles": tot,
                "valid_cycles": val,
                "radar_unavailable": int(c["radar_unavailable"]),
                "coverage_pct": pct,
                "coverage_degraded": net_deg,
            }

        pools_by_net = {"solana": 0, "bsc": 0}
        blocked_by_net = {"solana": 0, "bsc": 0}
        for p in self.state["pools"].values():
            net = p["network"]
            pools_by_net[net] = pools_by_net.get(net, 0) + 1
            if p.get("exit_blocked"):
                blocked_by_net[net] = blocked_by_net.get(net, 0) + 1

        job_status_counts: Dict[str, int] = {}
        for j in self.state["jobs"]:
            st = j["status"]
            job_status_counts[st] = job_status_counts.get(st, 0) + 1

        return {
            "run_id": self.state["run_id"],
            "mode": self.state["mode"],
            "phase": self.state["phase"],
            "started_utc": _utc_iso(float(self.state["started_epoch"])),
            "admission_end_utc": _utc_iso(float(self.state["admission_end_epoch"])),
            "drain_end_utc": _utc_iso(float(self.state["drain_end_epoch"])),
            "resume_count": self.state.get("resume_count", 0),
            "coverage_degraded": degraded,
            "coverage_by_network": cov_by_net,
            "pools_admitted_by_network": pools_by_net,
            "blocked_exits_by_network": blocked_by_net,
            "job_status_counts": job_status_counts,
            "failure_counts": self.state["failure_counts"],
            "note": "Operational coverage & failure taxonomy summary only; no trading PnL or strategy edge inference.",
        }

    def run(self, stop_after_seconds: Optional[float] = None) -> Dict[str, Any]:
        start_wall = self.clock.now()
        while True:
            now = self.clock.now()
            phase = self._phase_now(now)
            self.state["phase"] = phase

            if stop_after_seconds is not None and (now - start_wall) >= stop_after_seconds:
                self._save_state()
                break

            if phase == "COMPLETED":
                # Expire any leftover pending jobs past drain_end
                for job in self.state["jobs"]:
                    if job["status"] == "pending":
                        pool = self.state["pools"][job["pool_key"]]
                        self._finish_job(job, pool, status="expired", failure_class="schedule_drift_expired", res=None, now_end=now)
                self._save_state()
                break

            did_work = False

            # 1) Priority queue of due quote jobs (strictly lowest horizon first: 0 -> 1 -> 5 -> 15)
            due_heap: List[Tuple[int, float, str, Dict[str, Any]]] = []
            for job in self.state["jobs"]:
                if job["status"] == "pending" and float(job["due_epoch"]) <= now:
                    heapq.heappush(due_heap, (int(job["horizon_min"]), float(job["due_epoch"]), job["job_id"], job))
            if due_heap:
                _, _, _, next_job = heapq.heappop(due_heap)
                self._execute_quote_job(next_job)
                did_work = True
                continue

            # 2) Discovery cycles (only in ADMISSION phase, respecting 30s stagger & 60s cycle)
            if phase == "ADMISSION":
                if self._all_networks_capped():
                    pending_deadlines = [
                        float(j["due_epoch"]) + float(j["ttl_seconds"])
                        for j in self.state["jobs"]
                        if j["status"] == "pending"
                    ]
                    self.state["admission_end_epoch"] = min(float(self.state["admission_end_epoch"]), now)
                    self.state["drain_end_epoch"] = max(pending_deadlines, default=now) + 5.0
                    self.state["phase"] = "DRAIN"
                    self._save_state()
                    continue
                for net in ("solana", "bsc"):
                    nxt = float(self.state["next_discovery_epoch"][net])
                    if now >= nxt:
                        self._run_discovery_cycle(net, now)
                        self.state["next_discovery_epoch"][net] = nxt + self.config.cycle_seconds
                        self._save_state()
                        did_work = True
                        break
                if did_work:
                    continue

            if phase == "DRAIN" and self._all_networks_capped():
                if not any(j["status"] == "pending" for j in self.state["jobs"]):
                    self.state["drain_end_epoch"] = now
                    self.state["phase"] = "COMPLETED"
                    self._save_state()
                    break

            # 3) Advance to next scheduled event
            wake_times: List[float] = [float(self.state["drain_end_epoch"])]
            if phase == "ADMISSION":
                wake_times.append(float(self.state["admission_end_epoch"]))
                for net in ("solana", "bsc"):
                    wake_times.append(float(self.state["next_discovery_epoch"][net]))
            for job in self.state["jobs"]:
                if job["status"] == "pending":
                    wake_times.append(float(job["due_epoch"]))
            if stop_after_seconds is not None:
                wake_times.append(start_wall + stop_after_seconds)

            next_wake = min(wake_times)
            sleep_for = max(0.05, min(next_wake - now, 2.0 if self.mode == "live" else 60.0))
            if next_wake <= now:
                sleep_for = 0.0
            self.clock.sleep(sleep_for)

        summary = self.build_summary()
        _atomic_write_json(self.summary_path, summary)
        return summary


def run_offline_dry_run(run_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Simulate 20 accelerated minutes (12m ADMISSION + 15m DRAIN) + mid-run resume 100% offline."""
    target_dir = run_dir or Path("/tmp/d05-fast-dry-run")
    if target_dir.exists():
        for child in sorted(target_dir.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()

    clock = SimulatedClock()
    cfg = CollectorConfig(
        admission_seconds=12 * 60,  # 12 min accelerated admission
        drain_seconds=15 * 60,      # 15 min drain -> horizons 0,1,5,15m all tested + collisions
        cycle_seconds=60,
        stagger_seconds=30,
        quote_timeout_seconds=10.0,
    )

    sol_counter = [0]
    bsc_counter = [0]

    def mock_discovery(network: str) -> Dict[str, Any]:
        ts_iso = _utc_iso(clock.now())
        if network == "solana":
            sol_counter[0] += 1
            idx = sol_counter[0]
            return {
                "ok": True,
                "http_status": 200,
                "latency_ms": 120.0,
                "pools": [{
                    "id": f"solana_SolPool{idx}CaseSensitive",
                    "attributes": {
                        "address": f"SolPool{idx}CaseSensitive",
                        "name": f"SOLTOK{idx} / SOL",
                        "pool_created_at": ts_iso,
                        "quote_token_price_usd": "60.0",
                    },
                    "relationships": {
                        "dex": {"data": {"id": "pumpswap"}},
                        "base_token": {"data": {"id": f"solana_Mint{idx}PumpBase58"}},
                        "quote_token": {"data": {"id": "solana_So11111111111111111111111111111111111111112"}},
                    },
                }],
            }
        bsc_counter[0] += 1
        idx = bsc_counter[0]
        dex_id = "four-meme" if idx == 3 else ("pancakeswap_v3" if idx % 2 == 0 else "pancakeswap_v2")
        return {
            "ok": True,
            "http_status": 200,
            "latency_ms": 140.0,
            "pools": [{
                "id": f"bsc_0xpool{idx:038x}",
                "attributes": {
                    "address": f"0xpool{idx:038x}",
                    "name": f"BSCTOK{idx} / WBNB",
                    "pool_created_at": ts_iso,
                    "quote_token_price_usd": "600.0",
                },
                "relationships": {
                    "dex": {"data": {"id": dex_id}},
                    "base_token": {"data": {"id": f"bsc_0xbase{idx:038x}"}},
                    "quote_token": {"data": {"id": "bsc_0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"}},
                },
            }],
        }

    def mock_sol_inspect(mint: str) -> Dict[str, Any]:
        return {
            "ok": True,
            "token_program": "Token-2022" if "Mint4" in mint else "SPL",
            "freeze_authority_active": False,
            "mint_authority_active": False,
            "transfer_fee_bps": 0,
        }

    def mock_sol_quote(
        pool: Dict[str, Any],
        horizon: int,
        had_t0_route: bool,
        mint_info: Optional[Dict[str, Any]],
        remaining_ttl: Optional[float],
    ) -> Dict[str, Any]:
        # Simulate Jupiter HTTP 400 on sell at +5m for Mint2 (blocked exit)
        if "Mint2" in pool["base_token"] and horizon == 5:
            return {"ok": False, "leg": "sell", "failure_class": "post_discovery_invalidated"}
        # Simulate HTTP 400 on t0 buy for Mint5
        if "Mint5" in pool["base_token"] and horizon == 0:
            return {"ok": False, "leg": "buy", "failure_class": "no_route_or_illiquid"}
        # Simulate TTL drift on horizon 15 for Mint6
        if "Mint6" in pool["base_token"] and horizon == 15:
            clock.sleep(65.0)
            return {"ok": True, "gross_return_ratio": 0.985}
        clock.sleep(0.5)
        return {"ok": True, "gross_return_ratio": 0.991}

    def mock_bsc_quote(
        pool: Dict[str, Any],
        horizon: int,
        had_t0_route: bool,
        remaining_ttl: Optional[float],
    ) -> Dict[str, Any]:
        if pool["dex_id"] == "four-meme":
            return {"ok": False, "failure_class": "unsupported_venue"}
        # Simulate execution reverted on sell simulation for pool 2 at +1m (blocked exit)
        if pool["pool_address"].endswith("02") and horizon == 1:
            return {
                "ok": False,
                "leg": "sell_sim",
                "failure_class": "token_mechanics_restricted",
                "buy": {"ok": True},
                "sell_sim": {"sell_sim_mode": "state_override_transfer_reverted"},
            }
        clock.sleep(0.5)
        return {
            "ok": True,
            "gross_return_ratio": 0.994,
            "sell_sim": {"sell_sim_mode": "state_override_transfer_ok"},
        }

    # Part 1: Run first 6 minutes, simulate shutdown, then resume to completion!
    part1 = D05FastCollector(
        run_dir=target_dir,
        discovery_fn=mock_discovery,
        solana_quote_fn=mock_sol_quote,
        solana_inspect_fn=mock_sol_inspect,
        bsc_quote_fn=mock_bsc_quote,
        bsc_state_override_supported=True,
        config=cfg,
        clock=clock,
        mode="dry-run",
    )
    part1.initialize_or_resume(resume=False)
    part1.run(stop_after_seconds=360.0)

    part2 = D05FastCollector(
        run_dir=target_dir,
        discovery_fn=mock_discovery,
        solana_quote_fn=mock_sol_quote,
        solana_inspect_fn=mock_sol_inspect,
        bsc_quote_fn=mock_bsc_quote,
        bsc_state_override_supported=True,
        config=cfg,
        clock=clock,
        mode="dry-run",
    )
    part2.initialize_or_resume(resume=True)
    summary = part2.run()
    summary["dry_run_dir"] = str(target_dir)
    summary["manifest_exists"] = (target_dir / "manifest.json").exists()
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="Run offline accelerated simulation and resume test.")
    group.add_argument("--live", action="store_true", help="Run 2h15 live read-only collection (requires --confirm-live).")
    parser.add_argument("--confirm-live", action="store_true", help="Explicit confirmation required for --live execution.")
    parser.add_argument("--run-dir", type=Path, default=None, help="Output directory for manifest, state, and logs.")
    parser.add_argument("--resume", type=Path, default=None, help="Resume an existing run directory from state.json.")
    parser.add_argument("--max-pools-per-network", type=int, default=None, help="Optional cap per network (smoke/pilot mode).")
    parser.add_argument("--horizons", type=str, default=None, help="Comma-separated horizon minutes (e.g. '0,1' for smoke; default 0,1,5,15).")
    args = parser.parse_args(argv)

    if args.dry_run:
        summary = run_offline_dry_run(run_dir=args.run_dir)
        print(json.dumps(summary, indent=2))
        return 0

    if not args.confirm_live:
        parser.error("--live exige confirmacao explicita com --confirm-live antes de iniciar a coleta de 2h15.")

    horizons = FAST_HORIZONS_MINUTES
    if args.horizons:
        horizons = tuple(int(part.strip()) for part in args.horizons.split(",") if part.strip())
        invalid = [h for h in horizons if h not in FAST_HORIZON_TTLS_SECONDS]
        if invalid:
            parser.error(f"Horizontes invalidos: {invalid}. Permitidos: {sorted(FAST_HORIZON_TTLS_SECONDS)}")

    max_h = max(horizons)
    drain_seconds = (max_h * 60 + FAST_HORIZON_TTLS_SECONDS[max_h] + 30) if args.max_pools_per_network else FAST_DRAIN_SECONDS
    cfg = CollectorConfig(
        horizons_minutes=horizons,
        max_pools_per_network=args.max_pools_per_network,
        drain_seconds=drain_seconds,
    )

    run_dir = args.resume or args.run_dir or (ROOT / "research/quant_lab/artifacts/defi" / f"d05_fast_{int(time.time())}")
    gecko = GeckoDiscoveryClient(timeout_seconds=10.0, user_agent=USER_AGENT_D05_FAST)
    sol_adapter = SolanaLiveAdapter(timeout_seconds=FAST_QUOTE_TIMEOUT_SECONDS, max_rpm=20)
    bsc_adapter = BscLiveAdapter(timeout_seconds=FAST_QUOTE_TIMEOUT_SECONDS, max_rpm=20, probe_state_override=True)

    collector = D05FastCollector(
        run_dir=run_dir,
        discovery_fn=gecko.fetch_new_pools_page1,
        solana_quote_fn=lambda pool, h, had_t0, mint_info, rem: sol_adapter.quote_buy_and_sell(
            pool, notional_usd=FAST_NOTIONAL_USD, had_t0_route=had_t0, mint_info=mint_info, remaining_ttl_seconds=rem
        ),
        solana_inspect_fn=sol_adapter.inspect_mint,
        bsc_quote_fn=lambda pool, h, had_t0, rem: bsc_adapter.quote_buy_and_sell(
            pool, notional_usd=FAST_NOTIONAL_USD, had_t0_route=had_t0, remaining_ttl_seconds=rem
        ),
        bsc_state_override_supported=bsc_adapter.state_override_supported,
        config=cfg,
        mode="live",
    )
    collector.initialize_or_resume(resume=args.resume is not None)
    summary = collector.run()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
