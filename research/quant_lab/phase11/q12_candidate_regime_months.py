"""Monthly descriptive regime attribution for frozen Q12 candidates."""
import json,sys
from pathlib import Path
import numpy as np,pandas as pd,talib,ccxt
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/"research/quant_lab/phase11"))
from q12_candidate_validation import CUT,START,FREEZE,DATA,OUT as _OUT,pull,pull_funding,run_window
from engine import align_htf_signal_to_ltf,compute_ema_direction_v2,GridBacktestConfig
OUT=ROOT/"research/quant_lab/artifacts/q12_candidate_monthly_regimes.json"
def main():
 freeze=json.loads(FREEZE.read_text(encoding="utf-8"));ex=ccxt.binanceusdm({"enableRateLimit":True});ex.load_markets();btc=pull(ex,"BTC/USDT:USDT","15m","BTC");daily=btc.set_index("timestamp").close.astype(float).resample("1D").last().dropna();windows=[(START+pd.DateOffset(months=i),START+pd.DateOffset(months=i+1)) for i in range(36)];allres=[];runs=0
 for item in freeze["candidates"]:
  a=item["asset"];sym=f"{a}/USDT:USDT";d=pull(ex,sym,"15m",a);h=pull(ex,sym,"4h",a).copy();h["timestamp"]+=pd.Timedelta(hours=4);fund=pull_funding(ex,sym,a);sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240));atr=talib.ATR(d.high.to_numpy(float),d.low.to_numpy(float),d.close.to_numpy(float),14)/d.close.to_numpy(float);q80=pd.Series(atr).rolling(96,min_periods=48).quantile(.8).shift(1);sp=pd.Series(np.where(atr>q80.to_numpy(),"STANDBY",np.asarray(sig))).shift(1).fillna("STANDBY").tolist();ss=sig if item["mechanism"]=="CAP8" else sp;cfg=GridBacktestConfig(**item["config"]);months=[]
  for start,end in windows:
   z=run_window(d,ss,fund,cfg,start,end,f"{a}_month_{start:%Y%m}");runs+=1;x=daily[(daily.index>=start)&(daily.index<end)];ret=float(x.iloc[-1]/x.iloc[0]-1) if len(x)>1 else None;rv=float(x.pct_change().dropna().std(ddof=1)*np.sqrt(365)) if len(x)>2 else None;dd=float((x/x.cummax()-1).min()) if len(x) else None;dailyret=x.pct_change().dropna();stress=bool((dd is not None and dd<-.10) or (len(dailyret) and dailyret.min()<-.08));trend="BULL" if ret is not None and ret>.10 else "BEAR" if ret is not None and ret<-.10 else "SIDEWAYS";vol="HIGH_VOL" if rv is not None and rv>.65 else "LOW_VOL" if rv is not None and rv<.35 else "MID_VOL";z["regime"]={"btc_return_pct":round(ret*100,3) if ret is not None else None,"btc_realized_vol_annualized_pct":round(rv*100,3) if rv is not None else None,"btc_max_drawdown_pct":round(dd*100,3) if dd is not None else None,"trend":trend,"volatility":vol,"stress":stress};months.append(z)
  # Descriptive summaries of canonical monthly outcomes, no significance/promotion.
  summaries={}
  for dim in ("trend","volatility","stress"):
   vals=sorted({str(m["regime"][dim]) for m in months})
   summaries[dim]={}
   for v in vals:
    q=[m.get("compound_monthly_pct") for m in months if str(m["regime"][dim])==v and m.get("compound_monthly_pct") is not None];summaries[dim][v]={"months":len(q),"mean_monthly_return_pct":round(float(np.mean(q)),4) if q else None,"median_monthly_return_pct":round(float(np.median(q)),4) if q else None,"profitable_months_pct":round(float(np.mean(np.array(q)>0)*100),2) if q else None}
  allres.append({"asset":a,"mechanism":item["mechanism"],"config_hash":item["config_hash"],"monthly_blocks":months,"descriptive_regime_summary":summaries})
 out={"status":"DESCRIPTIVE_HISTORICAL_REGIME_BREAKDOWN","preregistration_amendment":"research/quant_lab/phase11/q12_candidate_validation_preregister_amendment_02.json","history_start":str(START),"cutoff_exclusive":str(CUT),"monthly_blocks_per_candidate":36,"runs":runs,"assets":allres,"limitations":["Each monthly block starts flat with 500 USDT; returns are descriptive non-continuous monthly outcomes.","Regimes use BTC labels, not each alt's own regime; labels are not inputs or selection criteria.","Monthly observations are serially dependent and reused historical data; no p-values or independent confirmation."]};OUT.write_text(json.dumps(out,indent=2,default=str),encoding="utf-8");print(json.dumps({"saved":str(OUT),"runs":runs,"assets":len(allres)}))
if __name__=="__main__":main()
