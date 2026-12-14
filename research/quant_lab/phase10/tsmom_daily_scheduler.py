"""Phase 10B: Resilient Daily TSMOM Prospective Scheduler (00:05 UTC, Idempotent, Retry & Recovery)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.phase3.tsmom_prospective_tracker import (
    CHECKPOINT_PATH,
    MANIFEST_PATH,
    OBS_LOG_PATH,
    PROSPECTIVE_DIR,
    audit_integrity,
    get_progress,
    update_prospective,
)

WINDOWS_TASK_NAME = "CryptoBot_TSMOM_Prospective_Daily"
CADENCE_CRON_UTC = "5 0 * * *"
DAILY_SCHEDULE_UTC = "00:05:00"
EXPECTED_COHORTS_COUNT = 15
FIRST_ELIGIBLE_CANDLE_CLOSE_UTC = "2026-12-01T00:00:00+00:00"


def _query_windows_task(task_name: str = WINDOWS_TASK_NAME) -> Dict[str, Any]:
    """Read-only check of Windows Task Scheduler registration without side effects."""
    try:
        proc = subprocess.run(
            ["schtasks", "/query", "/tn", task_name, "/fo", "LIST", "/v"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        registered = proc.returncode == 0
        return {
            "task_name": task_name,
            "registered": registered,
            "returncode": proc.returncode,
            "detail": proc.stdout.strip()[:400] if registered else proc.stderr.strip()[:200],
        }
    except Exception as exc:
        return {
            "task_name": task_name,
            "registered": False,
            "returncode": -1,
            "detail": str(exc),
        }


def inspect_scheduler_state(
    *,
    audit_fn: Callable[[], Dict[str, Any]] = audit_integrity,
    progress_fn: Callable[[], Dict[str, Any]] = get_progress,
    artifacts_dir: Path = ARTIFACTS_DIR,
    prospective_dir: Path = PROSPECTIVE_DIR,
    windows_query_fn: Callable[[], Dict[str, Any]] = _query_windows_task,
) -> Dict[str, Any]:
    """Inspect real TSMOM prospective scheduler, lock, cohorts & integrity state (read-only)."""
    integrity = audit_fn()
    progress = progress_fn()
    win_task = windows_query_fn()
    templates_dir = PROJECT_ROOT / "research" / "quant_lab" / "phase10" / "scheduler_templates"
    lock_path = prospective_dir / "scheduler.lock"
    runs_log = prospective_dir / "scheduler_runs.jsonl"
    status_artifact = artifacts_dir / "phase10_scheduler_status.json"

    last_run: Optional[Dict[str, Any]] = None
    runs_count = 0
    if runs_log.exists():
        lines = [ln for ln in runs_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        runs_count = len(lines)
        if lines:
            last_run = json.loads(lines[-1])

    cohorts_ok = int(progress.get("cohorts_registered", 0)) == EXPECTED_COHORTS_COUNT
    integrity_ok = bool(integrity.get("manifest_lock_intact")) and bool(integrity.get("hash_chain", {}).get("valid"))

    return {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "cadence_cron_utc": CADENCE_CRON_UTC,
        "daily_schedule_utc": DAILY_SCHEDULE_UTC,
        "first_eligible_1d_candle_close_utc": progress.get(
            "first_eligible_1d_candle_close_utc", FIRST_ELIGIBLE_CANDLE_CLOSE_UTC
        ),
        "cohorts_registered": int(progress.get("cohorts_registered", 0)),
        "expected_cohorts_count": EXPECTED_COHORTS_COUNT,
        "cohorts_preserved": cohorts_ok,
        "prospective_observations": int(progress.get("prospective_observations", 0)),
        "historical_reconstructions": int(progress.get("historical_reconstructions", 0)),
        "last_processed_candle_close_utc": progress.get("last_processed_candle_close_utc"),
        "integrity": integrity,
        "integrity_ok": integrity_ok,
        "os_scheduler": {
            "windows_task": win_task,
            "scheduler_activated": bool(win_task.get("registered", False)),
            "requires_explicit_authorization": True,
            "activation_ready": bool(cohorts_ok and integrity_ok and templates_dir.exists()),
            "templates": {
                "windows_ps1": str(templates_dir / "register_windows_task.ps1"),
                "systemd_service": str(templates_dir / "tsmom-prospective.service"),
                "systemd_timer": str(templates_dir / "tsmom-prospective.timer"),
            },
            "manual_command": (
                f"{PROJECT_ROOT / '.venv_tools' / 'Scripts' / 'python.exe'} "
                "-m research.quant_lab.phase10.tsmom_daily_scheduler --apply"
            ),
        },
        "lock_present": lock_path.exists(),
        "runs_logged": runs_count,
        "last_run": last_run,
        "status_artifact_exists": status_artifact.exists(),
    }


class _SchedulerLock:
    """Exclusive file lock with stale lock cleanup."""

    def __init__(self, lock_path: Path, stale_lock_sec: float = 3600.0) -> None:
        self.lock_path = lock_path
        self.stale_lock_sec = stale_lock_sec
        self._acquired = False

    def __enter__(self) -> "_SchedulerLock":
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            age = time.time() - self.lock_path.stat().st_mtime
            if age > self.stale_lock_sec:
                self.lock_path.unlink(missing_ok=True)
            else:
                raise RuntimeError(f"Scheduler lock already active: {self.lock_path}")

        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            payload = json.dumps({"pid": os.getpid(), "acquired_at_utc": datetime.now(timezone.utc).isoformat()})
            os.write(fd, payload.encode("utf-8"))
        finally:
            os.close(fd)
        self._acquired = True
        return self

    def __exit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        if self._acquired:
            self.lock_path.unlink(missing_ok=True)
            self._acquired = False


def run_resilient_daily_update(
    *,
    max_retries: int = 3,
    backoff_base_sec: float = 2.0,
    dry_run: bool = False,
    now_utc: Optional[datetime] = None,
    prospective_dir: Path = PROSPECTIVE_DIR,
    artifacts_dir: Path = ARTIFACTS_DIR,
    checkpoint_path: Path = CHECKPOINT_PATH,
    obs_log_path: Path = OBS_LOG_PATH,
    audit_fn: Callable[[], Dict[str, Any]] = audit_integrity,
    progress_fn: Callable[[], Dict[str, Any]] = get_progress,
    update_fn: Callable[..., Dict[str, Any]] = update_prospective,
    sleep_fn: Callable[[float], None] = time.sleep,
    write_status_artifact: bool = True,
) -> Dict[str, Any]:
    """Execute idempotent TSMOM daily prospective update with lock, backup recovery, and exponential backoff."""
    now_dt = now_utc or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    first_eligible = datetime.fromisoformat(FIRST_ELIGIBLE_CANDLE_CLOSE_UTC)
    window_eligible = now_dt >= first_eligible

    lock_path = prospective_dir / "scheduler.lock"
    backup_dir = prospective_dir / "backups"
    checkpoint_backup = backup_dir / "checkpoint.pre_run.json"
    obs_backup = backup_dir / "observations.pre_run.jsonl"
    runs_log_path = prospective_dir / "scheduler_runs.jsonl"

    with _SchedulerLock(lock_path):
        pre_integrity = audit_fn()
        progress_before = progress_fn()

        if not (pre_integrity.get("manifest_lock_intact") and pre_integrity.get("hash_chain", {}).get("valid")):
            res = {
                "executed_at_utc": now_dt.isoformat(),
                "status": "INTEGRITY_FAILURE",
                "dry_run": bool(dry_run),
                "window_eligible": window_eligible,
                "attempts": [],
                "pre_integrity": pre_integrity,
                "post_integrity": pre_integrity,
                "error": "Manifest lock or append-only hash chain integrity check failed pre-flight.",
            }
            if write_status_artifact:
                artifacts_dir.mkdir(parents=True, exist_ok=True)
                (artifacts_dir / "phase10_scheduler_status.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
            return res

        if dry_run:
            state = inspect_scheduler_state(
                audit_fn=audit_fn,
                progress_fn=progress_fn,
                artifacts_dir=artifacts_dir,
                prospective_dir=prospective_dir,
            )
            res = {
                "executed_at_utc": now_dt.isoformat(),
                "status": "DRY_RUN_READY",
                "dry_run": True,
                "window_eligible": window_eligible,
                "first_eligible_1d_candle_close_utc": FIRST_ELIGIBLE_CANDLE_CLOSE_UTC,
                "cohorts_registered": progress_before.get("cohorts_registered", 0),
                "prospective_observations": progress_before.get("prospective_observations", 0),
                "pre_integrity": pre_integrity,
                "post_integrity": pre_integrity,
                "attempts": [],
                "os_scheduler": state["os_scheduler"],
                "recovery_tested": False,
                "note": "Dry-run validated lock, pre-flight SHA-256 chain & cohort lock without mutating checkpoint/observations.",
            }
            if write_status_artifact:
                artifacts_dir.mkdir(parents=True, exist_ok=True)
                (artifacts_dir / "phase10_scheduler_status.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
            return res

        # Atomic pre-run snapshots before live update attempts
        backup_dir.mkdir(parents=True, exist_ok=True)
        if checkpoint_path.exists():
            shutil.copy2(checkpoint_path, checkpoint_backup)
        if obs_log_path.exists():
            shutil.copy2(obs_log_path, obs_backup)

        attempts: List[Dict[str, Any]] = []
        update_result: Optional[Dict[str, Any]] = None
        last_error: Optional[str] = None
        recovered_from_backup = False

        for attempt_idx in range(1, max(1, int(max_retries)) + 1):
            t0 = time.monotonic()
            try:
                update_result = update_fn(now_utc=now_dt)
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                attempts.append(
                    {
                        "attempt": attempt_idx,
                        "status": "OK",
                        "elapsed_ms": elapsed_ms,
                        "error": None,
                    }
                )
                last_error = None
                break
            except Exception as exc:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                last_error = f"{type(exc).__name__}: {exc}"
                attempts.append(
                    {
                        "attempt": attempt_idx,
                        "status": "ERROR",
                        "elapsed_ms": elapsed_ms,
                        "error": last_error,
                    }
                )
                # Restore consistent pre-run state if a mid-update exception corrupted anything
                post_fail_integrity = audit_fn()
                if not post_fail_integrity.get("hash_chain", {}).get("valid"):
                    if checkpoint_backup.exists():
                        shutil.copy2(checkpoint_backup, checkpoint_path)
                    if obs_backup.exists():
                        shutil.copy2(obs_backup, obs_log_path)
                    recovered_from_backup = True
                if attempt_idx < max_retries and backoff_base_sec > 0:
                    sleep_fn(float(backoff_base_sec) * (2 ** (attempt_idx - 1)))

        post_integrity = audit_fn()
        integrity_ok = bool(post_integrity.get("manifest_lock_intact")) and bool(
            post_integrity.get("hash_chain", {}).get("valid")
        )
        status = "OK" if (update_result is not None and integrity_ok) else "FAILED_WITH_RECOVERY"

        run_record = {
            "executed_at_utc": now_dt.isoformat(),
            "status": status,
            "dry_run": False,
            "window_eligible": window_eligible,
            "attempts": attempts,
            "recovered_from_backup": recovered_from_backup,
            "update_result": update_result,
            "pre_integrity_valid": bool(pre_integrity.get("hash_chain", {}).get("valid")),
            "post_integrity_valid": bool(post_integrity.get("hash_chain", {}).get("valid")),
            "error": last_error,
        }
        prospective_dir.mkdir(parents=True, exist_ok=True)
        with runs_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(run_record) + "\n")

        if write_status_artifact:
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            (artifacts_dir / "phase10_scheduler_status.json").write_text(
                json.dumps(run_record, indent=2), encoding="utf-8"
            )
        return run_record


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="TSMOM Prospective Resilient Daily Scheduler (00:05 UTC)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true", help="Inspect read-only scheduler & integrity state.")
    group.add_argument("--dry-run", action="store_true", help="Validate lock & integrity without mutating observations.")
    group.add_argument("--apply", action="store_true", help="Run idempotent update with retry & pre-run backup.")
    parser.add_argument("--max-retries", type=int, default=3)
    args = parser.parse_args(argv)

    if args.apply:
        res = run_resilient_daily_update(max_retries=args.max_retries, dry_run=False)
    elif args.dry_run:
        res = run_resilient_daily_update(max_retries=args.max_retries, dry_run=True)
    else:
        res = inspect_scheduler_state()

    print(json.dumps(res, indent=2))
    return 0 if res.get("status", "OK") in ("OK", "DRY_RUN_READY") or res.get("integrity_ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
