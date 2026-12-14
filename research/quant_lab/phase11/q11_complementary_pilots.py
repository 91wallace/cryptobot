"""Small pre-registered shock, residual, and calendar pilots on cached data."""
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
DATA = ROOT / "research/quant_lab/datasets/q12_candidate_validation"
OUT = ROOT / "research/quant_lab/artifacts/q11_complementary_pilots.json"
START = pd.Timestamp("2022-05-30", tz="UTC")
END = pd.Timestamp("2025-05-30", tz="UTC")
COST = 0.0012
HOLD = 16
ROLL = 30 * 24 * 4


def load(asset: str, kind: str) -> pd.DataFrame:
    d = pd.read_parquet(DATA / f"{asset}_{kind}.parquet")
    d.timestamp = pd.to_datetime(d.timestamp, utc=True)
    return d[(d.timestamp >= START - pd.Timedelta(days=45)) & (d.timestamp < END)].reset_index(drop=True)


def funding_series(asset: str, index: pd.DatetimeIndex) -> pd.Series:
    f = pd.read_parquet(DATA / f"{asset}_funding.parquet")
    f.timestamp = pd.to_datetime(f.timestamp, utc=True)
    s = pd.Series(f.funding_rate.to_numpy(float), index=f.timestamp)
    return s.reindex(index).fillna(0.0)


def stats_for(name: str, ts: pd.DatetimeIndex, ret: np.ndarray, pos: np.ndarray, event_returns: list[float], extra: dict | None = None) -> dict:
    r = pd.Series(ret, index=ts).loc[(ts >= START) & (ts < END)]
    p = pd.Series(pos, index=ts).loc[r.index]
    eq = (1.0 + r).cumprod()
    mm = compute_monthly_return_metrics_from_equity(eq)
    q = compute_metrics(r.resample("1D").sum()) if len(r) > 2 else {}
    t = stats.ttest_1samp(event_returns, 0.0) if len(event_returns) >= 2 else None
    out = {
        "name": name,
        "compound_monthly_pct": mm.get("compound_monthly_return_pct"),
        "median_monthly_pct": mm.get("median_monthly_return_pct"),
        "monthly_returns_history": mm.get("monthly_returns_history"),
        "months_count": mm.get("months_count"),
        "profitable_months_pct": mm.get("profitable_months_pct"),
        "best_month": mm.get("best_month"), "worst_month": mm.get("worst_month"),
        "return_last_30d_pct": mm.get("return_last_30d_pct"),
        "max_drawdown_pct": q.get("max_drawdown_pct"), "sharpe": q.get("sharpe"),
        "sortino": q.get("sortino"), "calmar": q.get("calmar"),
        "event_count": len(event_returns),
        "mean_net_event_return_pct": float(np.mean(event_returns) * 100) if event_returns else None,
        "median_net_event_return_pct": float(np.median(event_returns) * 100) if event_returns else None,
        "event_ttest_iid_p_descriptive_only": float(t.pvalue) if t else None,
        "average_abs_exposure": float(np.abs(p).mean()),
        "active_days_pct": float((p.resample("1D").mean().abs() > 0).mean() * 100),
        "traded_notional_turnover_units": float(np.abs(np.diff(np.r_[0.0, p.to_numpy()])).sum()),
        "cost_model": f"{COST*100:.2f}% per unit turnover, charged when exposure changes",
    }
    if extra:
        out.update(extra)
    return out


def event_position(mask: np.ndarray, direction: np.ndarray, start_i: int, end_i: int) -> tuple[np.ndarray, list[int]]:
    n = len(mask); p = np.zeros(n, dtype=float); events=[]; active=-1
    for t in range(start_i, min(end_i, n-HOLD-1)):
        if t <= active or not mask[t] or direction[t] == 0:
            continue
        p[t+1:t+HOLD+1] = direction[t]
        active = t + HOLD
        events.append(t)
    return p, events


def event_strategy(name: str, target: str, btc: pd.DataFrame, follower: pd.DataFrame, btc_shock: pd.Series, btc_shock_sigma: pd.Series) -> dict:
    idx = pd.DatetimeIndex(btc.timestamp)
    br = np.log(btc.close.astype(float)).diff().fillna(0).to_numpy()
    ar = np.log(follower.close.astype(float)).diff().fillna(0).to_numpy()
    shock = btc_shock.to_numpy(float)
    z = (btc_shock / btc_shock_sigma.replace(0, np.nan)).to_numpy(float)
    mask = np.isfinite(z) & (np.abs(z) >= 2.0)
    start_i = max(ROLL, int(np.searchsorted(idx, START)))
    end_i = int(np.searchsorted(idx, END))
    if target == "follower_shock":
        pos, events = event_position(mask, np.sign(shock), start_i, end_i)
        gross = pos * ar
        f_alt = funding_series("ETH" if "ETH" in name else "SOL", idx).to_numpy()
        fr = pos * f_alt
        scale = 1.0
    elif target == "btc_shock":
        pos, events = event_position(mask, np.sign(shock), start_i, end_i)
        gross = pos * br
        fr = pos * funding_series("BTC", idx).to_numpy()
        scale = 1.0
    else:  # follower's own 4h momentum at BTC shock times
        own = np.r_[np.zeros(HOLD), np.sign(np.log(follower.close.astype(float)).diff(HOLD).to_numpy()[HOLD:])]
        pos, events = event_position(mask, own, start_i, end_i)
        gross = pos * ar
        f_alt = funding_series("ETH" if "ETH" in name else "SOL", idx).to_numpy()
        fr = pos * f_alt
        scale = 1.0
    turnover = np.abs(np.diff(np.r_[0.0, pos]))
    net = gross - fr - COST * turnover
    event_rets=[]
    for t in events:
        event_rets.append(float(net[t+1:t+HOLD+1].sum()))
    return stats_for(name, idx, net, pos, event_rets, {"signals": int(len(events)), "funding_return_contribution_pct": float(-fr.sum()*100), "cost_return_contribution_pct": float(-COST*turnover.sum()*100), "target": target})


def residual_strategy(asset: str, btc: pd.DataFrame, alt: pd.DataFrame) -> dict:
    idx = pd.DatetimeIndex(btc.timestamp)
    br = pd.Series(np.log(btc.close.astype(float)).diff().fillna(0).to_numpy(), index=idx)
    ar = pd.Series(np.log(alt.close.astype(float)).diff().fillna(0).to_numpy(), index=idx)
    beta = (ar.rolling(ROLL, min_periods=ROLL//2).cov(br) / br.rolling(ROLL, min_periods=ROLL//2).var()).shift(1).clip(-2, 3)
    residual = ar - beta * br
    shock = residual.rolling(HOLD).sum()
    sigma = residual.rolling(ROLL, min_periods=ROLL//2).std().shift(HOLD)
    z = shock / (sigma * np.sqrt(HOLD))
    mask = np.isfinite(z.to_numpy()) & (np.abs(z.to_numpy()) >= 2.0)
    direction = -np.sign(z.to_numpy())
    si = max(ROLL, int(np.searchsorted(idx, START))); ei = int(np.searchsorted(idx, END))
    pos, events = event_position(mask, direction, si, ei)
    frozen_beta = beta.fillna(0).to_numpy()
    hedge = np.zeros(len(pos))
    for t in events:
        hedge[t+1:t+HOLD+1] = pos[t+1] * frozen_beta[t]
    f_alt = funding_series(asset, idx).to_numpy(); f_btc = funding_series("BTC", idx).to_numpy()
    gross = pos * ar.to_numpy() - hedge * br.to_numpy()
    # The BTC leg is -hedge (short when hedge>0): a long pays positive funding,
    # a short receives it, so its cashflow enters net PnL with the opposite sign.
    fr = pos * f_alt - hedge * f_btc
    turnover = np.abs(np.diff(np.r_[0.0, pos])) + np.abs(np.diff(np.r_[0.0, hedge]))
    net = gross - fr - COST * turnover
    event_rets = [float(net[t+1:t+HOLD+1].sum()) for t in events]
    return stats_for(f"DYNAMIC_BETA_RESIDUAL_{asset}", idx, net, pos, event_rets, {
        "signals": len(events), "mean_entry_beta": float(np.mean([frozen_beta[t] for t in events])) if events else None,
        "funding_return_contribution_pct": float(-fr.sum()*100), "cost_return_contribution_pct": float(-COST*turnover.sum()*100),
        "target": "short residual when z>=2; long residual when z<=-2; beta frozen at signal",
    })


def calendar_pilot(btc: pd.DataFrame) -> dict:
    close = btc.set_index("timestamp").close.astype(float).resample("1D").last().dropna()
    ret = close.pct_change().fillna(0.0)
    # At the previous close, the next calendar date's weekday is known.
    weekend = pd.Series((ret.index.dayofweek >= 5).astype(float), index=ret.index)
    p = weekend
    f = pd.read_parquet(DATA / "BTC_funding.parquet"); f.timestamp=pd.to_datetime(f.timestamp,utc=True);f["day"]=f.timestamp.dt.normalize()
    fd=f.groupby("day").funding_rate.sum();fd.index=pd.to_datetime(fd.index,utc=True);fund=fd.reindex(ret.index).fillna(0.0)
    turnover=p.diff().abs().fillna(p.abs())
    net=p*ret-p*fund-COST*turnover
    valid=net.loc[(net.index>=START)&(net.index<END)]; pp=p.reindex(valid.index)
    eq=(1+valid).cumprod();mm=compute_monthly_return_metrics_from_equity(eq);q=compute_metrics(valid) if len(valid)>2 else {}
    bh=ret.loc[valid.index]-fund.loc[valid.index]-COST*2/len(valid)
    bh_eq=(1+bh).cumprod();bhm=compute_monthly_return_metrics_from_equity(bh_eq)
    return {"name":"BTC_WEEKEND_LONG_ONLY", "compound_monthly_pct":mm.get("compound_monthly_return_pct"),"median_monthly_pct":mm.get("median_monthly_return_pct"),"monthly_returns_history":mm.get("monthly_returns_history"),"months_count":mm.get("months_count"),"profitable_months_pct":mm.get("profitable_months_pct"),"best_month":mm.get("best_month"),"worst_month":mm.get("worst_month"),"return_last_30d_pct":mm.get("return_last_30d_pct"),"max_drawdown_pct":q.get("max_drawdown_pct"),"sharpe":q.get("sharpe"),"sortino":q.get("sortino"),"calmar":q.get("calmar"),"average_exposure_pct":float(pp.mean()*100),"weekend_trades":int(turnover.loc[valid.index].sum()/2),"funding_contribution_pct":float((-p*fund).loc[valid.index].sum()*100),"cost_contribution_pct":float((-COST*turnover).loc[valid.index].sum()*100),"buy_hold_1x_compound_monthly_pct":bhm.get("compound_monthly_return_pct"),"cash_compound_monthly_pct":0.0}


def main() -> None:
    btc = load("BTC", "15m")
    hret = np.log(btc.close.astype(float)).diff(16)
    # 16-bar non-overlap sampling for the shock-volatility reference; shifted to avoid including the signal event.
    h4 = hret.iloc[::16]
    h4_idx = pd.Series(h4.to_numpy(), index=btc.timestamp.iloc[::16])
    h4_sigma = h4_idx.rolling(180, min_periods=90).std().shift(1)
    sigma = h4_sigma.reindex(pd.DatetimeIndex(btc.timestamp), method="ffill").to_numpy()
    shock_s = pd.Series(hret.to_numpy(), index=pd.DatetimeIndex(btc.timestamp))
    sigma_s = pd.Series(sigma, index=pd.DatetimeIndex(btc.timestamp))
    assets = {a: load(a, "15m") for a in ("ETH", "SOL")}
    results=[]
    for asset, alt in assets.items():
        results.append(event_strategy(f"BTC_SHOCK_FOLLOW_{asset}", "follower_shock", btc, alt, shock_s, sigma_s))
        results.append(event_strategy(f"BTC_SHOCK_OWN_MOMENTUM_{asset}", "own_momentum", btc, alt, shock_s, sigma_s))
        results.append(residual_strategy(asset, btc, alt))
    results.append(event_strategy("BTC_SHOCK_DIRECT", "btc_shock", btc, btc, shock_s, sigma_s))
    cal=calendar_pilot(btc)
    out={"status":"HISTORICAL_EXPLORATORY_PILOT","preregistration":"research/quant_lab/phase11/q11_complementary_pilots_preregister.json","cutoff_exclusive_utc":str(END),"evaluation_start_utc":str(START),"data_source":"cached Binance USD-M 15m OHLCV/funding from q12 candidate validation; no new network acquisition","data_quality":{},"shock_and_residual_results":results,"calendar_result":cal,"limitations":["Fixed 12bp turnover cost and observed funding; no queue, spread path, or sub-15m latency data.","Shock and residual IID event t-tests are descriptive only; overlapping/nonstationary market regimes require walk-forward block inference.","Calendar strategy is a single predefined weekend hypothesis, not a searched weekday calendar.","All data predate 2025-05-30 and were reused; no independent confirmation.","No portfolio combination or strategy promotion was performed."]}
    for a,d in {"BTC":btc,**assets}.items():
        dif=d.timestamp.diff().dt.total_seconds().dropna()
        out["data_quality"][a]={"rows":len(d),"start":str(d.timestamp.min()),"end":str(d.timestamp.max()),"duplicates":int(d.timestamp.duplicated().sum()),"gap_bars":int(np.maximum(0,np.round(dif/900)-1).sum()),"missing_ohlcv":int(d[["open","high","low","close","volume"]].isna().sum().sum())}
    OUT.write_text(json.dumps(out,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"output":str(OUT),"models":len(results)+1,"results":[{"name":x["name"],"compound_monthly_pct":x.get("compound_monthly_pct"),"events":x.get("event_count",x.get("signals"))} for x in results]+[{"name":cal["name"],"compound_monthly_pct":cal["compound_monthly_pct"]}]}))


if __name__ == "__main__":
    main()
