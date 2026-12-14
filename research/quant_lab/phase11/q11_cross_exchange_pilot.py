"""Strictly pre-cutoff Binance/KuCoin 4h lead-lag pilot from cached OHLCV."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.metrics import compute_metrics, compute_monthly_return_metrics_from_equity

DATA = ROOT / "research/quant_lab/datasets"
OUT = ROOT / "research/quant_lab/artifacts/q11_cross_exchange_pilot.json"
START = pd.Timestamp("2024-11-29", tz="UTC")
END = pd.Timestamp("2025-05-30", tz="UTC")
COST_PER_TURNOVER = 0.0012
MS = 6 * 60 * 60 * 1000


def load_venue(venue: str, asset: str) -> pd.DataFrame:
    path = DATA / f"{venue}_{asset}_4h.parquet"
    # Predicate filters restrict returned rows to the authorized historical interval.
    return pd.read_parquet(
        path,
        filters=[("timestamp", ">=", START.to_pydatetime()), ("timestamp", "<", END.to_pydatetime())],
    ).assign(timestamp=lambda d: pd.to_datetime(d.timestamp, utc=True)).sort_values("timestamp")


def model_metrics(name: str, ts: pd.DatetimeIndex, pos: np.ndarray, bar_ret: np.ndarray) -> dict:
    turnover = np.abs(np.diff(np.r_[0.0, pos]))
    net = pos * bar_ret - COST_PER_TURNOVER * turnover
    s = pd.Series(net, index=ts)
    equity = (1 + s).cumprod()
    m = compute_monthly_return_metrics_from_equity(equity)
    q = compute_metrics(s.resample("1D").sum()) if len(s) > 2 else {}
    return {
        "name": name,
        "compound_monthly_pct": m.get("compound_monthly_return_pct"),
        "median_monthly_pct": m.get("median_monthly_return_pct"),
        "monthly_returns_history": m.get("monthly_returns_history"),
        "profitable_months_pct": m.get("profitable_months_pct"),
        "best_month": m.get("best_month"), "worst_month": m.get("worst_month"),
        "return_last_30d_pct": m.get("return_last_30d_pct"),
        "max_drawdown_pct": q.get("max_drawdown_pct"), "sharpe": q.get("sharpe"),
        "sortino": q.get("sortino"), "calmar": q.get("calmar"),
        "average_abs_exposure_pct": float(np.abs(pos).mean() * 100),
        "turnover_units": float(turnover.sum()),
        "cost_contribution_unit_notional_pct": float(-COST_PER_TURNOVER * turnover.sum() * 100),
        "funding": "N/A: comparable KuCoin historical funding series unavailable; omitted symmetrically",
        "bar_count": int(len(s)),
    }


def main() -> None:
    results=[]; audits={}
    for asset in ("BTC", "ETH", "SOL"):
        b = load_venue("binanceusdm_perp", asset)
        k = load_venue("kucoinfutures_perp", asset)
        audits[asset]={}
        for venue, d in (("binance", b), ("kucoin", k)):
            dt=d.timestamp.diff().dt.total_seconds().dropna()
            audits[asset][venue]={"rows_pre_cutoff":len(d),"start":str(d.timestamp.min()) if len(d) else None,"end":str(d.timestamp.max()) if len(d) else None,"duplicates":int(d.timestamp.duplicated().sum()),"gap_bars":int(np.maximum(0,np.round(dt/14400)-1).sum()),"missing_ohlcv":int(d[["open","high","low","close","volume"]].isna().sum().sum())}
        left=b.rename(columns={c:f"b_{c}" for c in ("open","high","low","close","volume")})
        right=k.rename(columns={c:f"k_{c}" for c in ("open","high","low","close","volume")})
        z=left.merge(right,on="timestamp",how="inner",validate="one_to_one").sort_values("timestamp")
        ts=pd.DatetimeIndex(z.timestamp)
        br=np.log(z.b_close.astype(float)/z.b_open.astype(float)).to_numpy()
        kr=np.log(z.k_close.astype(float)/z.k_open.astype(float)).to_numpy()
        # At bar t's open, only the previous completed bar return (t-1) is observable.
        for leader, follower, x, y in (("binance","kucoin",br,kr),("kucoin","binance",kr,br)):
            pos=np.sign(np.r_[0.0,x[:-1]])
            own=np.sign(np.r_[0.0,y[:-1]])
            results.append({"asset":asset,"leader":leader,"follower":follower,"matched_bars":len(z),"start":str(ts.min()),"end":str(ts.max()),"lagged_return_corr":float(np.corrcoef(x[:-1],y[1:])[0,1]) if len(z)>3 else None,"lagged_return_slope":float(stats.linregress(x[:-1],y[1:]).slope) if len(z)>3 else None,"lagged_return_iid_p_descriptive":float(stats.linregress(x[:-1],y[1:]).pvalue) if len(z)>3 else None,"strategy":model_metrics(f"{leader}_lead_{follower}_{asset}",ts,pos,y),"same_venue_own_momentum_control":model_metrics(f"{follower}_own_momentum_{asset}",ts,own,y),"note":"Signal is previous completed 4h open-to-close return; executed at current bar open and held for one 4h bar."})
    out={"status":"HISTORICAL_EXPLORATORY_CROSS_EXCHANGE_PILOT","preregistration":"research/quant_lab/phase11/q11_cross_exchange_preregister_amendment_01.json","cutoff_exclusive_utc":str(END),"evaluation_start_utc":str(START),"source":"cached Binance USD-M and KuCoin Futures 4h OHLCV; Parquet timestamp predicates and exact timestamp join","cost_per_unit_turnover":COST_PER_TURNOVER,"funding":"N/A and omitted symmetrically because cached KuCoin historical funding is unavailable","data_audit":audits,"results":results,"inspection_incident":{"status":"INVALID_SOURCE_COVERAGE_INSPECTION_EXCLUDED","description":"An earlier read-only coverage check accessed the source parquet final row after cutoff; no after-cutoff row entered this filtered run, any signal, or any statistic."},"limitations":["Only about six months of exact venue overlap before cutoff; not independent confirmation.","No sub-4h latency inference; signals act only after a completed 4h candle.","Fixed turnover cost; no venue-specific spread, market impact, queue, or funding history for KuCoin.","Regression p-values are IID descriptive and not HAC-corrected.","No holdout or post-cutoff observation entered the filtered run."]}
    OUT.write_text(json.dumps(out,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"output":str(OUT),"cases":len(results),"results":[{"asset":x["asset"],"direction":f"{x['leader']}->{x['follower']}","lead_monthly":x['strategy']['compound_monthly_pct'],"own_monthly":x['same_venue_own_momentum_control']['compound_monthly_pct'],"corr":x['lagged_return_corr']} for x in results]}))


if __name__ == "__main__":
    main()
