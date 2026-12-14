"""Centralized hypothesis & experiment registry with deterministic hashing and checkpoint resumption."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from research.quant_lab import ARTIFACTS_DIR


def canonical_hash(payload: Dict[str, Any]) -> str:
    """Compute deterministic 16-char SHA-256 hash of a JSON-serializable config dict."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def compute_experiment_id(
    family: str,
    variant: str,
    dataset_hash: str,
    params: Dict[str, Any],
    split: str,
    cost_model: str,
) -> str:
    return canonical_hash(
        {
            "family": family,
            "variant": variant,
            "dataset_hash": dataset_hash,
            "params": params,
            "split": split,
            "cost_model": cost_model,
        }
    )


class ExperimentRegistry:
    """Thread-safe JSONL-backed central registry supporting checkpoint resumption."""

    def __init__(self, registry_path: Path | None = None) -> None:
        self.path = registry_path or (ARTIFACTS_DIR / "registry.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._records: Dict[str, Dict[str, Any]] = {}
        self._load_existing()

    def _load_existing(self) -> None:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    exp_id = rec.get("experiment_id")
                    if exp_id:
                        self._records[exp_id] = rec
                except json.JSONDecodeError:
                    continue

    def has(self, experiment_id: str) -> bool:
        with self._lock:
            return experiment_id in self._records

    def get(self, experiment_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._records.get(experiment_id)

    def record(
        self,
        *,
        family: str,
        variant: str,
        asset: str,
        market: str,
        timeframe: str,
        split: str,
        dataset_hash: str,
        params: Dict[str, Any],
        cost_model: str,
        prior_exposure: Dict[str, Any],
        metrics: Dict[str, Any],
        classification: str,
        decision: str,
        adaptive_attempt: int = 1,
        failures: Optional[List[str]] = None,
        notes: str = "",
        experiment_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        exp_id = experiment_id or compute_experiment_id(
            family=family,
            variant=variant,
            dataset_hash=dataset_hash,
            params=params,
            split=split,
            cost_model=cost_model,
        )
        config_hash = canonical_hash({"params": params, "cost_model": cost_model, "market": market, "timeframe": timeframe})
        entry = {
            "experiment_id": exp_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "family": family,
            "variant": variant,
            "asset": asset,
            "market": market,
            "timeframe": timeframe,
            "split": split,
            "dataset_hash": dataset_hash,
            "config_hash": config_hash,
            "adaptive_attempt": int(adaptive_attempt),
            "params": params,
            "cost_model": cost_model,
            "prior_exposure": prior_exposure,
            "metrics": metrics,
            "failures": failures or [],
            "classification": classification,
            "decision": decision,
            "notes": notes,
        }
        with self._lock:
            if exp_id in self._records:
                return self._records[exp_id]
            self._records[exp_id] = entry
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return entry

    def all_records(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._records.values())

    def by_family(self, family: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [r for r in self._records.values() if r.get("family") == family]

    def export_summary(self, path: Path | None = None) -> Path:
        out = path or (ARTIFACTS_DIR / "registry_summary.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        recs = self.all_records()
        summary: Dict[str, Any] = {
            "total_experiments": len(recs),
            "by_family": {},
            "by_classification": {},
        }
        for rec in recs:
            fam = rec["family"]
            cls = rec["classification"]
            summary["by_family"][fam] = summary["by_family"].get(fam, 0) + 1
            summary["by_classification"][cls] = summary["by_classification"].get(cls, 0) + 1
        out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        return out
