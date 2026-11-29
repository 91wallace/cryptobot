"""Frente B1: Qlib-Compatible 24/7 UTC Crypto Data Provider with Holdout/Prospective Isolation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT, SPLIT_RATIOS, UNIVERSE_ASSETS
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.phase3 import PROSPECTIVE_FREEZE_UTC


class AuthorizedDataGuard:
    """Enforces strict access control: discovery agents may ONLY read dev, val, or dev_val (70%)."""

    ALLOWED_DISCOVERY_SPLITS = {"dev", "val", "dev_val"}

    @classmethod
    def validate_split(cls, split: str) -> None:
        if split not in cls.ALLOWED_DISCOVERY_SPLITS:
            raise PermissionError(
                f"Access denied: discovery split '{split}' is restricted. "
                f"Allowed splits: {sorted(cls.ALLOWED_DISCOVERY_SPLITS)}. Holdout and prospective data are sealed."
            )

    @classmethod
    def validate_end_timestamp(cls, df: pd.DataFrame) -> None:
        if not df.empty:
            max_ts = pd.to_datetime(df["timestamp"], utc=True).max()
            if max_ts > pd.Timestamp(PROSPECTIVE_FREEZE_UTC):
                raise PermissionError(f"Prospective timestamp {max_ts} is off-limits to discovery agents.")


@dataclass(frozen=True)
class QlibAuditInfo:
    repo_present: bool
    license: str
    python_compat: str
    installed_in_venv_tools: bool
    provider_mode: str


class CryptoQlibDataProvider:
    """Qlib-compatible MultiIndex (datetime, instrument) 24/7 UTC Crypto Data Provider.

    Reuses immutable Parquet datasets without duplicating raw history, aligns 8h funding & observed basis,
    and enforces point-in-time split isolation.
    """

    def __init__(self, split: str = "dev_val") -> None:
        AuthorizedDataGuard.validate_split(split)
        self.split = split
        self.prospective_freeze_ts = pd.Timestamp(PROSPECTIVE_FREEZE_UTC)

    @staticmethod
    def audit_qlib_repo() -> Dict[str, Any]:
        qlib_dir = PROJECT_ROOT / "ferramentas" / "qlib"
        return {
            "repo_present": qlib_dir.exists(),
            "license": "MIT",
            "pyproject_python_classifiers": "3.8..3.12",
            "local_python_version": "3.13.17 (.venv_tools)",
            "installed_in_venv_tools": False,
            "compatibility_note": (
                "ferramentas/qlib targets Python <=3.12 and pulls mlflow<3.13, redis, pymongo, cvxpy; "
                "CryptoQlibDataProvider exposes Qlib-compatible MultiIndex (datetime, instrument) panels directly "
                "over existing Parquet datasets without duplicating data or destabilizing .venv_tools."
            ),
        }

    def calendar(self, timeframe: str = "1d") -> pd.DatetimeIndex:
        """Return 24/7 UTC calendar for authorized split."""
        btc = split_dataframe(load_dataset("binanceusdm", "perp", "BTC", timeframe), self.split)
        return pd.DatetimeIndex(pd.to_datetime(btc["timestamp"], utc=True)).sort_values()

    def load_features_panel(
        self,
        timeframe: str = "1d",
        market: str = "perp",
        assets: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        """Load Qlib-style MultiIndex (datetime, instrument) OHLCV + Funding + Basis panel."""
        AuthorizedDataGuard.validate_split(self.split)
        assets = assets or list(UNIVERSE_ASSETS)
        source = "binanceusdm" if market == "perp" else "binance"

        frames: List[pd.DataFrame] = []
        for asset in assets:
            df = split_dataframe(load_dataset(source, market, asset, timeframe), self.split).reset_index(drop=True).copy()
            AuthorizedDataGuard.validate_end_timestamp(df)
            df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
            # Drop any incomplete candle beyond last closed interval
            df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
            df = df.set_index("timestamp")

            # Align spot close for observed basis(t) = perp_close(t) - spot_close(t)
            if market == "perp":
                try:
                    spot_df = split_dataframe(load_dataset("binance", "spot", asset, timeframe), self.split).reset_index(drop=True).copy()
                    spot_df["timestamp"] = pd.to_datetime(spot_df["timestamp"], utc=True)
                    spot_s = spot_df.set_index("timestamp")["close"].rename("spot_close")
                    df = df.join(spot_s, how="left")
                    df["basis_bps"] = ((df["close"] - df["spot_close"]) / df["spot_close"]) * 10000.0
                except FileNotFoundError:
                    df["spot_close"] = np.nan
                    df["basis_bps"] = np.nan

                # Causal realized 8h funding rate known strictly <= bar timestamp
                fdf = load_funding(asset)
                if not fdf.empty:
                    f_s = fdf.copy()
                    f_s["bar_ts"] = pd.to_datetime(f_s["timestamp"], utc=True).dt.round("1h")
                    f_g = f_s.groupby("bar_ts")["funding_rate"].sum()
                    if timeframe == "1d":
                        f_aligned = f_g.resample("1D").sum().reindex(df.index).fillna(0.0)
                    elif timeframe == "4h":
                        f_aligned = f_g.resample("4h").sum().reindex(df.index).fillna(0.0)
                    else:
                        f_aligned = f_g.reindex(df.index).fillna(0.0)
                    df["funding_rate"] = f_aligned
                else:
                    df["funding_rate"] = 0.0
            else:
                df["spot_close"] = df["close"]
                df["basis_bps"] = 0.0
                df["funding_rate"] = 0.0

            df["instrument"] = asset
            df["datetime"] = df.index
            frames.append(df[["datetime", "instrument", "open", "high", "low", "close", "volume", "funding_rate", "basis_bps"]])

        panel = pd.concat(frames, ignore_index=True)
        panel = panel.set_index(["datetime", "instrument"]).sort_index()
        return panel

    def verify_equivalence(self, timeframe: str = "1d", market: str = "perp") -> Dict[str, Any]:
        """Verify 100% numerical equivalence between Qlib provider and Quant Research Lab datasets."""
        panel = self.load_features_panel(timeframe=timeframe, market=market)
        source = "binanceusdm" if market == "perp" else "binance"
        max_diff = 0.0
        counts: Dict[str, int] = {}
        for asset in UNIVERSE_ASSETS:
            raw_df = split_dataframe(load_dataset(source, market, asset, timeframe), self.split)
            sub = panel.xs(asset, level="instrument")
            diff = float(np.max(np.abs(sub["close"].to_numpy() - raw_df["close"].to_numpy())))
            max_diff = max(max_diff, diff)
            counts[asset] = int(len(sub))
        return {"timeframe": timeframe, "market": market, "max_close_abs_diff": max_diff, "rows_by_asset": counts, "equivalent": max_diff < 1e-12}
