"""Causal Q14/Q15/Q16 and volatility-breakout pilots on cached aggTrades-derived bars."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.metrics import compute_metrics, compute_monthly_return_metrics_from_equity
from research.quant_lab.stats import newey_west_tstat, signed_bar_pnl
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli

DATA = ROOT / "research/quant_lab/datasets/microstructure"
FUNDING = ROOT / "research/quant_lab/datasets/q12_candidate_validation"
OUT = ROOT / "research/quant_lab/artifacts/q14_16_volume_vwap_pilot.json"
READ_START = pd.Timestamp("2024-12-01", tz="UTC")
START = pd.Timestamp("2025-01-01", tz="UTC")
END = pd.Timestamp("2025-05-30", tz="UTC")
BIN = np.log1p(0.001)
PROFILE_MINUTES = 1440
HOLD_HOURS = 4
ROLL_HOURS = 720
VA_FRAC = 0.70
COST_PER_TURNOVER = {"BTC": 0.00065, "ETH": 0.00070, "SOL": 0.00092}


def read_minutes(asset: str) -> pd.DataFrame:
    path = DATA / f"{asset}USDT_1m_20241201_20250529.parquet"
    d = pd.read_parquet(path, filters=[("timestamp", ">=", READ_START.to_pydatetime()), ("timestamp", "<", END.to_pydatetime())])
    d.timestamp = pd.to_datetime(d.timestamp, utc=True)
    d = d.sort_values("timestamp").reset_index(drop=True)
    if len(d) and not (d.timestamp.max() < END):
        raise ValueError("Post-cutoff bar returned by filtered parquet read")
    return d


def hourly_aggregate(m: pd.DataFrame) -> pd.DataFrame:
    x = m.set_index("timestamp")
    h = x.resample("1h", label="left", closed="left").agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
        volume=("volume", "sum"), quote_volume=("quote_volume", "sum"), agg_trade_count=("agg_trade_count", "sum"),
    ).dropna(subset=["open", "high", "low", "close"])
    h["vwap"] = h.quote_volume / h.volume.replace(0, np.nan)
    return h


def volume_profile(m: pd.DataFrame, h: pd.DataFrame) -> dict[str, np.ndarray]:
    price = m.vwap.to_numpy(float)
    volume = m.volume.to_numpy(float)
    minute_ts = pd.DatetimeIndex(m.timestamp)
    starts = np.searchsorted(minute_ts.asi8, h.index.asi8)
    n = len(h)
    poc = np.full(n, np.nan); vah = np.full(n, np.nan); val = np.full(n, np.nan)
    width = np.full(n, np.nan); lvn_levels: list[list[float]] = [[] for _ in range(n)]
    hvn_count = np.zeros(n, dtype=int)
    for i, end in enumerate(starts):
        if end < PROFILE_MINUTES:
            continue
        p = price[end-PROFILE_MINUTES:end]
        v = volume[end-PROFILE_MINUTES:end]
        good = np.isfinite(p) & (p > 0) & np.isfinite(v) & (v > 0)
        if good.sum() < 100:
            continue
        b = np.floor(np.log(p[good]) / BIN).astype(np.int64)
        b0 = int(b.min()); hist = np.bincount(b-b0, weights=v[good]).astype(float)
        if not len(hist) or hist.max() <= 0:
            continue
        k = int(np.argmax(hist)); peak = float(hist[k]); total = float(hist.sum())
        lo = hi = k; accum = float(hist[k])
        while accum < VA_FRAC * total and (lo > 0 or hi < len(hist)-1):
            down = hist[lo-1] if lo > 0 else -1.0
            up = hist[hi+1] if hi < len(hist)-1 else -1.0
            if up >= down:
                hi += 1; accum += float(hist[hi])
            else:
                lo -= 1; accum += float(hist[lo])
        poc[i] = float(np.exp((b0+k+0.5)*BIN))
        val[i] = float(np.exp((b0+lo)*BIN)); vah[i] = float(np.exp((b0+hi+1)*BIN))
        width[i] = float(np.log(vah[i]/val[i]))
        valleys=[]; peaks=[]
        for j in range(1,len(hist)-1):
            if hist[j] <= hist[j-1] and hist[j] < hist[j+1] and hist[j] > 0 and hist[j] <= 0.35*peak:
                valleys.append(float(np.exp((b0+j+0.5)*BIN)))
            if hist[j] >= hist[j-1] and hist[j] > hist[j+1] and hist[j] >= 0.50*peak:
                peaks.append(j)
        lvn_levels[i]=valleys; hvn_count[i]=len(peaks)+1
    return {"poc":poc,"vah":vah,"val":val,"width":width,"lvn_levels":lvn_levels,"hvn_count":hvn_count}


def causal_weighted_vwap(h: pd.DataFrame, keys: pd.Index) -> tuple[np.ndarray,np.ndarray]:
    px=h.vwap.astype(float); w=h.volume.astype(float)
    frame=pd.DataFrame({"w":w,"wx":w*px,"wx2":w*px*px},index=h.index)
    sums=frame.groupby(keys,sort=False).cumsum()
    vwap=(sums.wx/sums.w).to_numpy(float)
    var=np.maximum(0.0,(sums.wx2/sums.w)-(sums.wx/sums.w)**2).to_numpy(float)
    return vwap,np.sqrt(var)


def funding_for(asset: str, h: pd.DataFrame) -> np.ndarray:
    f=pd.read_parquet(FUNDING/f"{asset}_funding.parquet",filters=[("timestamp",">=",START.to_pydatetime()),("timestamp","<",END.to_pydatetime())])
    f.timestamp=pd.to_datetime(f.timestamp,utc=True)
    s=pd.Series(f.funding_rate.to_numpy(float),index=f.timestamp)
    return s.reindex(h.index).fillna(0.0).to_numpy(float)


def position_events(signal: np.ndarray, start_i: int, hold: int=HOLD_HOURS) -> tuple[np.ndarray,int]:
    n=len(signal); pos=np.zeros(n,dtype=float); active_until=-1; events=0
    for i in range(max(start_i,1),min(n-hold-1,len(signal))):
        if i<=active_until or not np.isfinite(signal[i]) or signal[i]==0:
            continue
        pos[i+1:i+hold+1]=float(np.sign(signal[i]))
        active_until=i+hold; events+=1
    return pos,events


def summarize(name: str, h: pd.DataFrame, pos: np.ndarray, events: int, funding: np.ndarray, cost: float, extra: dict|None=None) -> dict:
    op=h.open.to_numpy(float); close=h.close.to_numpy(float)
    gap=np.zeros(len(h),dtype=float)
    if len(h)>1: gap[1:]=op[1:]/close[:-1]-1.0
    intrabar=close/op-1.0; prevpos=np.r_[0.0,pos[:-1]]
    # Positions change at the new bar open: prior exposure earns the close-to-open gap,
    # while current exposure earns the open-to-close move of the bar. Sum the two PnL
    # terms directly; a factor product re-signed short exposure and dropped the gap on
    # bars that flatten the position.
    bar_pnl=signed_bar_pnl(prevpos,pos,gap,intrabar)
    turnover=np.abs(np.diff(np.r_[0.0,pos]))
    evalmask=(h.index>=START)&(h.index<END)
    eval_idx=np.flatnonzero(evalmask)
    if len(eval_idx) and pos[eval_idx[-1]]!=0: turnover[eval_idx[-1]]+=abs(pos[eval_idx[-1]])
    r=bar_pnl-pos*funding-cost*turnover
    r=r[evalmask]; p=pos[evalmask]; ts=h.index[evalmask]
    s=pd.Series(r,index=ts); equity=(1+s).cumprod()
    mm=compute_monthly_return_metrics_from_equity(equity)
    daily=equity.resample("1D").last().dropna(); dr=daily.pct_change().dropna()
    rm=compute_metrics(dr) if len(dr)>2 else {}
    hac=newey_west_tstat(dr.to_numpy(float),max_lag=4) if len(dr)>4 else {"p_value":1.0,"t_stat":0.0,"n_eff":float(len(dr))}
    risk_fields={k:(float(rm[k]) if rm.get(k) is not None and np.isfinite(rm[k]) else None) for k in ("max_drawdown_pct","sharpe","sortino","calmar")}
    result={"name":name,"compound_monthly_pct":mm.get("compound_monthly_return_pct"),"median_monthly_pct":mm.get("median_monthly_return_pct"),"monthly_returns_history":mm.get("monthly_returns_history"),"months_count":mm.get("months_count"),"profitable_months_pct":mm.get("profitable_months_pct"),"best_month":mm.get("best_month"),"worst_month":mm.get("worst_month"),"return_last_30d_pct":mm.get("return_last_30d_pct"),**risk_fields,"hac_daily_mean_t":hac.get("t_stat"),"hac_daily_mean_p":hac.get("p_value"),"hac_effective_daily_n":hac.get("n_eff"),"events":int(events),"events_per_month":round(events/max(1,(END-START).days/30.4375),3),"average_abs_exposure_pct":float(np.abs(p).mean()*100),"trades_per_month":round(float(turnover[evalmask].sum()/2/max(1,(END-START).days/30.4375)),3),"cost_per_turnover_pct":cost*100,"cost_contribution_unit_notional_pct":float(-cost*turnover[evalmask].sum()*100),"funding_contribution_unit_notional_pct":float(-np.sum(pos[evalmask]*funding[evalmask])*100),"calendar_hours":int(len(s))}
    if extra: result.update(extra)
    return result


def main() -> None:
    all_results=[]; quality={}; feature_summaries={}
    eval_start=None
    for asset in ("BTC","ETH","SOL"):
        m=read_minutes(asset); h=hourly_aggregate(m); n=len(h); eval_start=int(h.index.searchsorted(START))
        dts=m.timestamp.diff().dt.total_seconds().dropna()
        quality[asset]={"minute_rows":len(m),"start":str(m.timestamp.min()),"end":str(m.timestamp.max()),"duplicates":int(m.timestamp.duplicated().sum()),"gaps":int(np.maximum(0,np.round(dts/60)-1).sum()),"missing_values":int(m.isna().sum().sum()),"hourly_bars":len(h),"evaluation_hours":int(((h.index>=START)&(h.index<END)).sum()),"profile_source":"aggTrades-derived 1m vwap and base volume; individual aggTrade rows unavailable"}
        pf=volume_profile(m,h)
        feature_summaries[asset]={"profile_valid_hours":int(np.isfinite(pf['poc']).sum()),"mean_hvn_count":float(np.nanmean(pf['hvn_count'][np.isfinite(pf['poc'])])) if np.isfinite(pf['poc']).any() else None,"mean_lvn_count":float(np.mean([len(x) for x in pf['lvn_levels'] if x])) if any(pf['lvn_levels']) else 0.0,"median_value_width_pct":float(np.nanmedian((np.exp(pf['width'])-1)*100)) if np.isfinite(pf['width']).any() else None}
        # Q14: POC return after closing outside value; cross local low-volume node.
        sig=np.zeros(n)
        close=h.close.to_numpy(float); high=h.high.to_numpy(float); low=h.low.to_numpy(float)
        valid=np.isfinite(pf['poc'])
        outside_up=valid&(close>pf['vah']); outside_dn=valid&(close<pf['val'])
        sig[:]=np.where(outside_up,-1,np.where(outside_dn,1,0))
        pos,events=position_events(sig,eval_start)
        all_results.append(summarize(f"Q14_POC_RETURN_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Outside prior rolling 24h value area, trade toward prior POC for 4h.","feature":"POC/HVN; 70% contiguous VA"}))
        lvn_sig=np.zeros(n); prevclose=np.r_[np.nan,close[:-1]]
        for i in range(max(eval_start,1),n-1):
            levels=pf['lvn_levels'][i]
            crosses=[x for x in levels if (prevclose[i] < x <= close[i]) or (prevclose[i] > x >= close[i])]
            if crosses: lvn_sig[i]=np.sign(close[i]-prevclose[i])
        pos,events=position_events(lvn_sig,eval_start)
        all_results.append(summarize(f"Q14_LVN_TRANSITION_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Continue after a completed hourly close crosses a low-volume node from prior 24h profile.","feature":"Local valley <35% of POC bin volume"}))
        # Q16: rejection, two-hour acceptance, and expansion from compressed balance.
        rej=np.zeros(n); rej[valid&(high>pf['vah'])&(close<=pf['vah'])]=-1; rej[valid&(low<pf['val'])&(close>=pf['val'])]=1
        pos,events=position_events(rej,eval_start)
        all_results.append(summarize(f"Q16_VALUE_EDGE_REJECTION_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Fade wick through prior value edge when the completed hour closes back inside."}))
        accept=np.zeros(n)
        for i in range(max(eval_start,1),n):
            if valid[i] and valid[i-1] and close[i]>pf['vah'][i] and close[i-1]>pf['vah'][i-1]: accept[i]=1
            elif valid[i] and valid[i-1] and close[i]<pf['val'][i] and close[i-1]<pf['val'][i-1]: accept[i]=-1
        pos,events=position_events(accept,eval_start)
        all_results.append(summarize(f"Q16_TWO_HOUR_ACCEPTANCE_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Continue after two consecutive hourly closes outside their respective prior 24h value areas."}))
        widths=pd.Series(pf['width'],index=h.index)
        balance_cut=widths.rolling(ROLL_HOURS,min_periods=240).quantile(.20).shift(1).to_numpy()
        balance=np.where(valid&(widths.to_numpy()<=balance_cut)&outside_up,1,np.where(valid&(widths.to_numpy()<=balance_cut)&outside_dn,-1,0))
        pos,events=position_events(balance,eval_start)
        all_results.append(summarize(f"Q16_BALANCE_EXPANSION_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Continue through value edge only when prior 24h value width is below its causal prior-30d 20th percentile."}))
        # Q15 daily/weekly causal VWAPs and volume-weighted dispersion bands.
        day_key=pd.Index(h.index.strftime("%Y-%m-%d")); week_key=pd.Index(h.index.strftime("%G-%V"))
        dv,dstd=causal_weighted_vwap(h,day_key); wv,wstd=causal_weighted_vwap(h,week_key)
        logret=np.log(h.close.astype(float)).diff()
        sigma=logret.rolling(ROLL_HOURS,min_periods=240).std().shift(1).to_numpy()
        daily_z=(close-dv)/(np.maximum(dstd,close*sigma*np.sqrt(24)))
        daily_sig=np.where(daily_z>=2,-1,np.where(daily_z<=-2,1,0))
        pos,events=position_events(daily_sig,eval_start)
        all_results.append(summarize(f"Q15_DAILY_VWAP_REVERSION_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Fade >=2 volume-weighted daily VWAP dispersion/volatility units; all bands causal.","weighted_band_observations":int(np.isfinite(dstd).sum())}))
        weekly_sig=np.zeros(n); prev=np.r_[np.nan,close[:-1]]
        weekly_sig[(prev<=np.r_[np.nan,wv[:-1]])&(close>wv)]=1
        weekly_sig[(prev>=np.r_[np.nan,wv[:-1]])&(close<wv)]=-1
        pos,events=position_events(weekly_sig,eval_start)
        all_results.append(summarize(f"Q15_WEEKLY_VWAP_RECLAIM_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Continue for 4h after a completed hourly close crosses the causal UTC weekly VWAP.","weekly_weighted_band_observations":int(np.isfinite(wstd).sum())}))
        # Event anchored VWAP: anchor at prior-24h range breakout, then wait for reclaim in breakout direction.
        anchor_sig=np.zeros(n); avwap=np.full(n,np.nan); avwap_std=np.full(n,np.nan); active_dir=0; anchor_i=-1; armed=False; fired=False
        roll_hi=h.high.shift(1).rolling(24,min_periods=24).max().to_numpy(); roll_lo=h.low.shift(1).rolling(24,min_periods=24).min().to_numpy()
        sumw=sumwx=sumwx2=0.0; prior_close=np.r_[np.nan,close[:-1]]
        for i in range(n):
            if i>=24 and np.isfinite(roll_hi[i]) and (h.high.iloc[i]>roll_hi[i] or h.low.iloc[i]<roll_lo[i]):
                up=(h.high.iloc[i]-roll_hi[i])/roll_hi[i] if h.high.iloc[i]>roll_hi[i] else -1
                dn=(roll_lo[i]-h.low.iloc[i])/roll_lo[i] if h.low.iloc[i]<roll_lo[i] else -1
                active_dir=1 if up>=dn else -1; anchor_i=i; armed=False; fired=False; sumw=0.0; sumwx=0.0; sumwx2=0.0
            if anchor_i>=0 and i-anchor_i<24:
                w=float(h.volume.iloc[i]); x=float(h.vwap.iloc[i]); sumw+=w; sumwx+=w*x; sumwx2+=w*x*x
                avwap[i]=sumwx/sumw if sumw else np.nan
                avwap_std[i]=float(np.sqrt(max(0.0,sumwx2/sumw-avwap[i]*avwap[i]))) if sumw else np.nan
                if active_dir>0 and close[i]<avwap[i]: armed=True
                elif active_dir<0 and close[i]>avwap[i]: armed=True
                if i>anchor_i and armed and not fired and np.isfinite(avwap[i-1]):
                    if active_dir>0 and close[i-1]<=avwap[i-1] and close[i]>avwap[i]: anchor_sig[i]=1; fired=True
                    elif active_dir<0 and close[i-1]>=avwap[i-1] and close[i]<avwap[i]: anchor_sig[i]=-1; fired=True
        pos,events=position_events(anchor_sig,eval_start)
        all_results.append(summarize(f"Q15_EVENT_ANCHORED_VWAP_RECLAIM_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"After a causal prior-24h range breakout, wait for price to cross event-anchored VWAP in breakout direction.","anchors":int(np.sum((h.high.to_numpy()>roll_hi)|(h.low.to_numpy()<roll_lo))),"anchored_weighted_band_observations":int(np.isfinite(avwap_std).sum()),"anchored_weighted_band_median_pct":float(np.nanmedian(avwap_std/close*100)) if np.isfinite(avwap_std).any() else None}))
        # Complementary volatility breakout: compressed prior range followed by range escape.
        prior_hi=h.high.shift(1).rolling(24,min_periods=24).max(); prior_lo=h.low.shift(1).rolling(24,min_periods=24).min()
        range_pct=(prior_hi-prior_lo)/h.close.shift(1)
        range_cut=range_pct.rolling(ROLL_HOURS,min_periods=240).quantile(.20).shift(1)
        breakout=np.where((range_pct.to_numpy()<=range_cut.to_numpy())&(close>prior_hi.to_numpy()),1,np.where((range_pct.to_numpy()<=range_cut.to_numpy())&(close<prior_lo.to_numpy()),-1,0))
        pos,events=position_events(breakout,eval_start)
        all_results.append(summarize(f"VOLATILITY_BREAKOUT_COMPRESSION_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Break prior-24h high/low only when previous range is below causal prior-30d 20th percentile."}))
        # Simple fixed controls on all assets.
        own4=logret.rolling(4,min_periods=4).sum().to_numpy()
        for label, direction in (("OWN_4H_MOMENTUM",1), ("OWN_4H_MEAN_REVERSION",-1)):
            pos,events=position_events(direction*np.sign(own4),eval_start)
            all_results.append(summarize(f"CONTROL_{label}_{asset}",h,pos,events,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"Generic causal four-hour own-price control; identical four-hour hold."}))
        # Buy & hold and cash are common opportunity-cost controls.
        bh=np.zeros(n); bh[eval_start:]=1.0
        all_results.append(summarize(f"CONTROL_BUY_HOLD_{asset}",h,bh,1,funding_for(asset,h),COST_PER_TURNOVER[asset],{"hypothesis":"1x long perpetual over evaluation interval; entry and exit costs included."}))
        feature_summaries[asset].update({"daily_vwap_std_median_pct":float(np.nanmedian(dstd/close*100)),"weekly_vwap_std_median_pct":float(np.nanmedian(wstd/close*100)),"profile_bin_log_width_pct":0.10,"value_area_volume_fraction":VA_FRAC})
    primary=[r for r in all_results if not r["name"].startswith("CONTROL_")]
    qvals=benjamini_yekutieli([float(r.get("hac_daily_mean_p",1.0)) for r in primary])
    for row,qv in zip(primary,qvals): row["q_by_27_primary"] = float(qv)
    result={"status":"HISTORICAL_EXPLORATORY_Q14_Q15_Q16_PILOT","preregistration":"research/quant_lab/phase11/q14_16_preregister.json","post_run_multiplicity_amendment":"research/quant_lab/phase11/q14_16_multiplicity_amendment_01.json","read_start_inclusive_utc":str(READ_START),"evaluation_start_utc":str(START),"cutoff_exclusive_utc":str(END),"data_source":"Binance Vision UM Futures aggTrades-derived 1m compact parquets; strict timestamp predicates at read","data_quality":quality,"feature_summary":feature_summaries,"results":all_results,"cash_control":{"compound_monthly_pct":0.0,"monthly_return_history":"zero for every evaluated calendar month"},"run_budget":{"primary_asset_rule_pairs":27,"own_momentum_and_mean_reversion_controls":6,"buy_and_hold_controls":3,"parameter_search":0},"multiplicity":{"family_size":len(primary),"procedure":"Benjamini-Yekutieli FDR on 4-lag Newey-West HAC test of daily mean net returns; applied to all 27 primary asset-rule pairs.","threshold_q":0.10},"limitations":["Raw individual aggTrade rows/prices are not retained; each minute's entire volume is assigned to its minute VWAP for Volume Profile, which blurs within-minute price distribution.","Input data overlap with prior Q08 Trade Flow work; results are historical exploratory and not independent confirmation.","Profiles are rolling prior-24h profiles, not a complete same-day profile; all signals use only completed bars and enter at the next hourly bar.","No queue/market-impact replay; taker fee, half spread, slippage and Binance funding are modeled from canonical prior Q08 conservative cost settings.","No parameters were optimized; inference is short-sample, historical and exploratory."]}
    OUT.write_text(json.dumps(result,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"output":str(OUT),"models":len(all_results),"primary":[{"name":x['name'],"compound_monthly_pct":x['compound_monthly_pct'],"events":x['events']} for x in all_results if not x['name'].startswith(('CONTROL_',))]}))


if __name__ == "__main__":
    main()
