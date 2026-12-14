"""Fixed volatility-compression breakout persistence check over cached 1h OHLCV."""
from __future__ import annotations

import json, sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from tools.metrics import compute_metrics,compute_monthly_return_metrics_from_equity
from research.quant_lab.stats import newey_west_tstat, signed_bar_pnl
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli

DATA=ROOT/"research/quant_lab/datasets"; FUND=DATA; OUT=ROOT/"research/quant_lab/artifacts/volatility_breakout_3y.json"
WARM=pd.Timestamp("2022-04-30",tz="UTC"); START=pd.Timestamp("2022-05-30",tz="UTC"); END=pd.Timestamp("2025-05-30",tz="UTC")
COST={"BTC":.00065,"ETH":.00070,"SOL":.00092}; HOLD=4; RANGE=24; ROLL=720

def load(asset,kind):
 tf="1h" if kind=="perp" else "8h"
 p=DATA/f"binanceusdm_{kind}_{asset}_{tf}.parquet"
 d=pd.read_parquet(p,filters=[("timestamp",">=",WARM.to_pydatetime()),("timestamp","<",END.to_pydatetime())])
 d.timestamp=pd.to_datetime(d.timestamp,utc=True);return d.sort_values("timestamp").reset_index(drop=True)

def pos_events(sig,start):
 n=len(sig);p=np.zeros(n);j=-1;events=0
 for i in range(max(start,1),n-HOLD-1):
  if i<=j or not np.isfinite(sig[i]) or sig[i]==0:continue
  p[i+1:i+HOLD+1]=np.sign(sig[i]);j=i+HOLD;events+=1
 return p,events

def calc(name,d,p,events,funding,asset,extra=None):
 ts=pd.DatetimeIndex(d.timestamp);op=d.open.to_numpy(float);close=d.close.to_numpy(float);gap=np.zeros(len(d));gap[1:]=op[1:]/close[:-1]-1;intrabar=close/op-1;prevp=np.r_[0.,p[:-1]];bar_pnl=signed_bar_pnl(prevp,p,gap,intrabar)
 turn=np.abs(np.diff(np.r_[0.,p]));mask=(ts>=START)&(ts<END);eval_idx=np.flatnonzero(mask)
 if len(eval_idx) and p[eval_idx[-1]]!=0:turn[eval_idx[-1]]+=abs(p[eval_idx[-1]])
 net=bar_pnl-p*funding-COST[asset]*turn
 s=pd.Series(net[mask],index=ts[mask]);expo=p[mask]
 eq=(1+s).cumprod();m=compute_monthly_return_metrics_from_equity(eq);daily=eq.resample("1D").last().dropna();dr=daily.pct_change().dropna();risk=compute_metrics(dr) if len(dr)>2 else {};hac=newey_west_tstat(dr.to_numpy(float),max_lag=4)
 risk_fields={k:(float(risk[k]) if risk.get(k) is not None and np.isfinite(risk[k]) else None) for k in ("max_drawdown_pct","sharpe","sortino","calmar")}
 x={"name":name,"compound_monthly_pct":m.get("compound_monthly_return_pct"),"median_monthly_pct":m.get("median_monthly_return_pct"),"monthly_returns_history":m.get("monthly_returns_history"),"months_count":m.get("months_count"),"profitable_months_pct":m.get("profitable_months_pct"),"best_month":m.get("best_month"),"worst_month":m.get("worst_month"),"return_last_30d_pct":m.get("return_last_30d_pct"),**risk_fields,"hac_daily_mean_t":hac.get("t_stat"),"hac_daily_mean_p":hac.get("p_value"),"hac_effective_daily_n":hac.get("n_eff"),"events":int(events),"trades_per_month":float(turn[mask].sum()/2/((END-START).days/30.4375)),"average_abs_exposure_pct":float(np.abs(expo).mean()*100),"cost_contribution_unit_notional_pct":float(-COST[asset]*turn[mask].sum()*100),"funding_contribution_unit_notional_pct":float(-np.sum(p[mask]*funding[mask])*100),"cost_per_turnover_bps":COST[asset]*10000,"bars":len(s)}
 if extra:x.update(extra)
 return x

def main():
 out=[];quality={}
 for a in ("BTC","ETH","SOL"):
  d=load(a,"perp");n=len(d);ts=pd.DatetimeIndex(d.timestamp);evalstart=int(ts.searchsorted(START))
  fund=load(a,"funding");fs=pd.Series(fund.funding_rate.to_numpy(float),index=pd.DatetimeIndex(fund.timestamp));f=fs.reindex(ts).fillna(0).to_numpy()
  dt=ts.to_series().diff().dt.total_seconds().dropna();quality[a]={"bars":n,"start":str(ts.min()),"end":str(ts.max()),"duplicates":int(ts.duplicated().sum()),"gaps":int(np.maximum(0,np.round(dt/3600)-1).sum()),"missing":int(d[["open","high","low","close","volume"]].isna().sum().sum()),"evaluation_bars":int(((ts>=START)&(ts<END)).sum())}
  hi=d.high.shift(1).rolling(RANGE,min_periods=RANGE).max();lo=d.low.shift(1).rolling(RANGE,min_periods=RANGE).min();rng=(hi-lo)/d.close.shift(1);cut=rng.rolling(ROLL,min_periods=240).quantile(.20).shift(1)
  sig=np.where((rng.to_numpy()<=cut.to_numpy())&(d.close.to_numpy()>hi.to_numpy()),1,np.where((rng.to_numpy()<=cut.to_numpy())&(d.close.to_numpy()<lo.to_numpy()),-1,0))
  p,e=pos_events(sig,evalstart);out.append(calc(f"VOL_BREAKOUT_COMPRESSION_3Y_{a}",d,p,e,f,a,{"rule":"Break prior 24h high/low only if prior range below prior-30d 20th percentile; enter next 1h open, hold 4h, non-overlap."}))
  logret=np.log(d.close.astype(float)).diff();mom=logret.rolling(4,min_periods=4).sum().to_numpy()
  for label,sgn in (("OWN_4H_MOMENTUM",1),("OWN_4H_MEAN_REVERSION",-1)):
   cp,ce=pos_events(sgn*np.sign(mom),evalstart);out.append(calc(f"CONTROL_{label}_{a}",d,cp,ce,f,a))
  bh=np.zeros(n);bh[evalstart:]=1.;out.append(calc(f"CONTROL_BUY_HOLD_{a}",d,bh,1,f,a))
 pshort=json.loads((ROOT/"research/quant_lab/artifacts/q14_16_volume_vwap_pilot.json").read_text())
 primary=[r for r in pshort["results"] if not r["name"].startswith("CONTROL_")]
 prior_p=[float(r.get("hac_daily_mean_p",1.)) for r in primary]
 current=[r for r in out if r["name"].startswith("VOL_BREAKOUT_COMPRESSION_3Y_")]
 pvals=prior_p+[float(r["hac_daily_mean_p"]) for r in current];qvals=benjamini_yekutieli(pvals)
 for r,q in zip(primary,qvals[:len(primary)]):r["q_by_30_global"] = float(q)
 for r,q in zip(current,qvals[len(primary):]):r["q_by_30_global"] = float(q)
 pshort["multiplicity"]["family_size"]=len(pvals);pshort["multiplicity"]["procedure"]="Benjamini-Yekutieli on 4-lag Newey-West daily mean tests, now including the three fixed 3y volatility breakout follow-up tests (30 total)."
 (ROOT/"research/quant_lab/artifacts/q14_16_volume_vwap_pilot.json").write_text(json.dumps(pshort,indent=2,default=str),encoding="utf-8")
 result={"status":"HISTORICAL_EXPLORATORY_FIXED_RULE_REPLICATION","preregistration":"research/quant_lab/phase11/volatility_breakout_3y_preregister.json","warmup_start":str(WARM),"evaluation_start":str(START),"cutoff_exclusive":str(END),"data_source":"cached Binance USD-M 1h OHLCV and observed funding; timestamp filters applied at parquet read","data_quality":quality,"results":out,"global_multiplicity":{"family_size":30,"method":"BY on four-lag Newey-West daily mean tests across 27 Q14-16 pilot primary cases and 3 follow-up cases"},"limitations":["OHLCV history overlaps earlier Q01 research; exploratory replication, not independent confirmation.","The candidate was selected for a fixed persistence check after a short pilot; global BY includes both the original 27 and all 3 follow-up asset tests.","No parameter tuning was performed; conservative taker+spread+slippage costs and observed Binance funding applied."]}
 OUT.write_text(json.dumps(result,indent=2,default=str),encoding="utf-8")
 print(json.dumps({"output":str(OUT),"primary":[{"name":r['name'],"compound_monthly_pct":r['compound_monthly_pct'],"median_monthly_pct":r['median_monthly_pct'],"worst_month":r['worst_month'],"positive_months_pct":r['profitable_months_pct'],"max_drawdown_pct":r['max_drawdown_pct'],"sharpe":r['sharpe'],"events":r['events'],"q_by_30":r['q_by_30_global']} for r in current]}))
if __name__=="__main__":main()
