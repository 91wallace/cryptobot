"""Frozen candidate 3y block validation and bounded economic stresses."""
from __future__ import annotations
import json,sys,time,math
from dataclasses import replace
from pathlib import Path
import ccxt,numpy as np,pandas as pd
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/"backtests"/"grid_expert"))
from engine import GridBacktestConfig,align_htf_signal_to_ltf,compute_ema_direction_v2,run_grid_v2
from tools.metrics import compute_metrics,compute_monthly_return_metrics,compute_monthly_return_metrics_from_equity
CUT=pd.Timestamp("2025-05-30",tz="UTC");START=pd.Timestamp("2022-05-30",tz="UTC");FETCH_START=START-pd.Timedelta(days=45);BLOCKS=[(START+pd.DateOffset(months=6*i),START+pd.DateOffset(months=6*(i+1))) for i in range(6)]
FREEZE=ROOT/"research/quant_lab/phase11/q12_candidate_freeze.json";DATA=ROOT/"research/quant_lab/datasets/q12_candidate_validation";OUT=ROOT/"research/quant_lab/artifacts/q12_candidate_validation.json"
def pull(ex,sym,tf,stem):
 p=DATA/f"{stem}_{tf}.parquet"
 if p.exists():
  d=pd.read_parquet(p);d.timestamp=pd.to_datetime(d.timestamp,utc=True)
  if len(d) and d.timestamp.iloc[0]<=FETCH_START:return d
 since=int(FETCH_START.timestamp()*1000);end=int(CUT.timestamp()*1000);step=ex.parse_timeframe(tf)*1000;rows=[]
 while since<end:
  b=ex.fetch_ohlcv(sym,tf,since=since,limit=1000)
  if not b:break
  rows.extend(x for x in b if x[0]<end);nxt=b[-1][0]+step
  if nxt<=since:break
  since=nxt
  if since<end:time.sleep(ex.rateLimit/1000)
 d=pd.DataFrame(rows,columns=["timestamp","open","high","low","close","volume"]).drop_duplicates("timestamp").sort_values("timestamp");d.timestamp=pd.to_datetime(d.timestamp,unit="ms",utc=True);d=d[(d.timestamp>=FETCH_START)&(d.timestamp<CUT)].reset_index(drop=True);DATA.mkdir(parents=True,exist_ok=True);d.to_parquet(p,index=False);return d
def pull_funding(ex,sym,asset):
 p=DATA/f"{asset}_funding.parquet"
 if p.exists():f=pd.read_parquet(p);f.timestamp=pd.to_datetime(f.timestamp,utc=True)
 else:
  since=int(START.timestamp()*1000);end=int(CUT.timestamp()*1000);rows=[]
  while since<end:
   b=ex.fetch_funding_rate_history(sym,since=since,limit=1000)
   if not b:break
   rows.extend(b);nxt=int(b[-1]["timestamp"])+1
   if nxt<=since:break
   since=nxt
  f=pd.DataFrame([{"timestamp":pd.to_datetime(x["timestamp"],unit="ms",utc=True),"funding_rate":float(x["fundingRate"])} for x in rows if x.get("timestamp") is not None and x.get("fundingRate") is not None]).drop_duplicates("timestamp").sort_values("timestamp");DATA.mkdir(parents=True,exist_ok=True);f.to_parquet(p,index=False)
 return {pd.Timestamp(x.timestamp):float(x.funding_rate) for x in f.itertuples() if START<=pd.Timestamp(x.timestamp)<CUT}
def metrics_eq(eq):
 eq=pd.Series(eq,dtype=float)
 if len(eq):eq.index=pd.to_datetime(eq.index,utc=True)
 m=compute_monthly_return_metrics_from_equity(eq);rr=eq.pct_change().dropna();q=compute_metrics(rr) if len(rr)>=2 else {}
 return {"compound_monthly_pct":m["compound_monthly_return_pct"],"median_monthly_pct":m["median_monthly_return_pct"],"monthly_history":m["monthly_returns_history"],"best_month":m["best_month"],"worst_month":m["worst_month"],"profitable_months_pct":m["profitable_months_pct"],"max_drawdown_pct":q.get("max_drawdown_pct"),"sharpe":q.get("sharpe"),"sortino":q.get("sortino"),"calmar":q.get("calmar")}
def summarize(r):
 m=metrics_eq(pd.Series(r.get("equity_daily",{}),dtype=float));m.update({k:r.get(src) for k,src in {"net_return_pct":"net_return_pct","net_pnl_usdt":"net_pnl_usdt","cycles":"cycles_total","fees_usdt":"total_fees_usdt","maker_fees_usdt":"maker_fees_usdt","taker_fees_usdt":"taker_fees_usdt","slippage_usdt":"slippage_usdt","funding_usdt":"net_funding_usdt","exposure_pct":"exposure_time_pct","effective_leverage_avg":"effective_leverage_avg","effective_leverage_max":"effective_leverage_max","avg_notional_usdt":"avg_notional_usdt","liquidations":"liquidations","min_liquidation_distance_pct":"drain_min_dist_to_liq_pct","idle_capital_pct":"avg_idle_capital_pct","orders_filled":"orders_filled","turnover_usdt":"turnover_usdt"}.items()});return m
def bh_metrics(d,fund,start,end,lev=1.):
 x=d[(d.timestamp>=start)&(d.timestamp<end)].set_index("timestamp").close.astype(float).resample("1D").last().dropna();ret=x.pct_change().fillna(0.);fd=pd.Series(0.,index=ret.index)
 for ts,rate in fund.items():
  day=pd.Timestamp(ts).normalize()
  if day in fd.index and ts>=start and ts<end:fd.loc[day]+=rate
 ret=(ret-fd)*lev
 if len(ret):ret.iloc[0]-=2*(.0006+.0001)*lev
 eq=(1+ret).cumprod();m=compute_monthly_return_metrics(ret);q=compute_metrics(ret) if len(ret)>=2 else {}
 return {"compound_monthly_pct":m["compound_monthly_return_pct"],"monthly_history":m["monthly_returns_history"],"max_drawdown_pct":q.get("max_drawdown_pct"),"sharpe":q.get("sharpe"),"leverage":lev}
def regime_labels(btc,blocks):
 out=[];daily=btc.set_index("timestamp").close.astype(float).resample("1D").last().dropna()
 for a,b in blocks:
  x=daily[(daily.index>=a)&(daily.index<b)];ret=float(x.iloc[-1]/x.iloc[0]-1) if len(x)>1 else None;rv=float(x.pct_change().dropna().std(ddof=1)*np.sqrt(365)) if len(x)>2 else None;dd=float((x/x.cummax()-1).min()) if len(x) else None
  label="BULL" if ret is not None and ret>.20 else "BEAR" if ret is not None and ret<-.20 else "SIDEWAYS"
  vol="HIGH_VOL" if rv is not None and rv>.65 else "LOW_VOL" if rv is not None and rv<.35 else "MID_VOL"
  out.append({"start":str(a),"end_exclusive":str(b),"btc_return_pct":round(ret*100,3) if ret is not None else None,"btc_realized_vol_annualized_pct":round(rv*100,3) if rv is not None else None,"btc_max_drawdown_pct":round(dd*100,3) if dd is not None else None,"trend_label":label,"volatility_label":vol,"stress_flag":bool(dd is not None and dd<-.20)})
 return out
def run_window(d,sig,fund,cfg,start,end,name):
 # 200 pre-window bars warm the engine; only block bars are evaluated.
 ix=int(d.timestamp.searchsorted(start));j=int(d.timestamp.searchsorted(end));lo=max(0,ix-200);sub=d.iloc[lo:j].reset_index(drop=True);ss=sig[lo:j];fm={t:v for t,v in fund.items() if sub.timestamp.iloc[0]<=t<end}
 if ix-lo<200 or j-ix<100: return {"status":"INSUFFICIENT_BLOCK_BARS","bars":j-ix}
 r=run_grid_v2(sub,ss,fm,cfg,eval_start_idx=ix-lo,name=name);z=summarize(r);z.update({"status":r.get("feasibility_status","OK"),"start":str(start),"end_exclusive":str(end),"bars":j-ix});return z
def main():
 freeze=json.loads(FREEZE.read_text(encoding="utf-8"));ex=ccxt.binanceusdm({"enableRateLimit":True});markets=ex.load_markets();out=[];total=0;btc_all=None
 for item in freeze["candidates"]:
  a=item["asset"];sym=f"{a}/USDT:USDT"
  if sym not in markets:out.append({"asset":a,"status":"MARKET_UNAVAILABLE"});continue
  print("fetch/backtest",a,flush=True);d=pull(ex,sym,"15m",a);h=pull(ex,sym,"4h",a);fund=pull_funding(ex,sym,a);h=h.copy();h["timestamp"]+=pd.Timedelta(hours=4)
  if a=="BTC":btc_all=d
  sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240));atr=pd.Series(np.divide(np.array(__import__('talib').ATR(d.high.to_numpy(float),d.low.to_numpy(float),d.close.to_numpy(float),14)),d.close.to_numpy(float)));p80=atr.rolling(96,min_periods=48).quantile(.8).shift(1);sp=pd.Series(np.where(atr.to_numpy()>p80.to_numpy(),"STANDBY",np.asarray(sig))).shift(1).fillna("STANDBY").tolist();signal=sig if item["mechanism"]=="CAP8" else sp;cfg=GridBacktestConfig(**item["config"]);blocks=[]
  for bi,(st,en) in enumerate(BLOCKS,1):
   z=run_window(d,signal,fund,cfg,st,en,f"{a}_frozen_block_{bi}");blocks.append(z);total+=1
  # Full-window cost multipliers: actual funding is unchanged; only fees/slippage scale.
  cost=[]
  for mult in (1.,1.5,2.):
   c=replace(cfg,maker_fee=cfg.maker_fee*mult,taker_fee=cfg.taker_fee*mult,slippage=cfg.slippage*mult);cost.append({"multiplier":mult,"result":run_window(d,signal,fund,c,START,CUT,f"{a}_cost_{mult}x")});total+=1
  taker=replace(cfg,maker_to_taker_prob=1.);taker_r=run_window(d,signal,fund,taker,START,CUT,f"{a}_all_taker");total+=1
  fill=replace(cfg,fill_prob=.70,strict_fill=True,intrabar_mode="conservative");fill_r=run_window(d,signal,fund,fill,START,CUT,f"{a}_fillprob_70");total+=1
  sens=[]
  for key,vals in (("step_atr_mult",(.9,1.1)),("min_step_pct",(.315,.385))):
   for v in vals:
    c=replace(cfg,**{key:v});sens.append({"parameter":key,"value":v,"result":run_window(d,signal,fund,c,START,CUT,f"{a}_{key}_{v}")});total+=1
  # Regime-matched descriptive B&H controls and ex-post effective-leverage diagnostic per block.
  for b in blocks:
   if b.get("status") in ("OK","FEASIBLE"):
    b["buy_hold_1x"]=bh_metrics(d,fund,pd.Timestamp(b["start"]),pd.Timestamp(b["end_exclusive"]),1.);b["buy_hold_effective_leverage_diagnostic"]=bh_metrics(d,fund,pd.Timestamp(b["start"]),pd.Timestamp(b["end_exclusive"]),float(b.get("effective_leverage_avg") or 0.))
  dt=d.timestamp.diff().dt.total_seconds().dropna();quality={"bars":len(d),"start":str(d.timestamp.iloc[0]),"end":str(d.timestamp.iloc[-1]),"gap_count":int(np.maximum(0,np.round(dt/900)-1).sum()),"duplicates":int(d.timestamp.duplicated().sum()),"missing_ohlcv":int(d[["open","high","low","close","volume"]].isna().sum().sum())}
  out.append({"asset":a,"mechanism":item["mechanism"],"config_hash":item["config_hash"],"config":item["config"],"data_quality":quality,"blocks":blocks,"cost_multipliers_full_window":cost,"all_taker_full_window":taker_r,"conservative_fill_probability_70_full_window":fill_r,"parameter_sensitivities_full_window":sens})
 print("runs",total,flush=True)
 regimes=regime_labels(btc_all,BLOCKS) if btc_all is not None else []
 for i,r in enumerate(regimes):
  for x in out:
   if i<len(x["blocks"]):x["blocks"][i]["market_regime"]={k:r[k] for k in ("trend_label","volatility_label","stress_flag","btc_return_pct","btc_realized_vol_annualized_pct","btc_max_drawdown_pct")}
 result={"status":"HISTORICAL_EXPLORATORY_FROZEN_CANDIDATE_VALIDATION","freeze_file":str(FREEZE.relative_to(ROOT)),"preregistration":"research/quant_lab/phase11/q12_candidate_validation_preregister.json","preregistration_amendment":"research/quant_lab/phase11/q12_candidate_validation_preregister_amendment_01.json","cutoff_exclusive":str(CUT),"history_start":str(START),"warmup_data_start":str(FETCH_START),"warmup_only_before_evaluation":True,"blocks_regime_descriptions":regimes,"assets":out,"backtest_runs":total,"cash_return_pct":0.0,"limitations":["All history predates cutoff but overlaps previous research; no independent confirmation.","Block results reset capital and inventory at block boundaries; they are not a continuous compounded account.","OHLCV conservatism and strict touch do not model queue priority, L2, or partial fills.","The frozen engine is not declared equivalent to Paper Runner v15.","Risk-matched B&H uses each block's realized effective leverage ex post as a descriptive control, not for strategy selection.","Funding remains observed and unscaled in fee/slippage stress multipliers."]}
 OUT.write_text(json.dumps(result,indent=2,default=str),encoding="utf-8");print(json.dumps({"saved":str(OUT),"assets":len(out),"runs":total}))
if __name__=="__main__":main()
