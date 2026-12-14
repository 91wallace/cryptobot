"""RNG-seed sensitivity for the frozen BTC candidate under 70% fill probability."""
import json,sys
from pathlib import Path
from dataclasses import replace
import ccxt,pandas as pd
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/"research/quant_lab/phase11"))
import q12_candidate_validation as q
from engine import GridBacktestConfig,align_htf_signal_to_ltf,compute_ema_direction_v2,run_grid_v2
import talib,numpy as np
OUT=ROOT/"research/quant_lab/artifacts/q12_candidate_fill_seed_sensitivity.json"
def main():
 freeze=json.loads(q.FREEZE.read_text(encoding="utf-8"));item=next(x for x in freeze["candidates"] if x["asset"]=="BTC");ex=ccxt.binanceusdm({"enableRateLimit":True});ex.load_markets();d=q.pull(ex,"BTC/USDT:USDT","15m","BTC");h=q.pull(ex,"BTC/USDT:USDT","4h","BTC").copy();h.timestamp+=pd.Timedelta(hours=4);fund=q.pull_funding(ex,"BTC/USDT:USDT","BTC");sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240));base=GridBacktestConfig(**item["config"]);results=[]
 for seed in range(42,53):
  if seed==42:continue
  cfg=replace(base,fill_prob=.70,strict_fill=True,intrabar_mode="conservative",seed=seed);lo=int(d.timestamp.searchsorted(q.START))-200;hi=int(d.timestamp.searchsorted(q.CUT));sub=d.iloc[max(0,lo):hi].reset_index(drop=True);ss=sig[max(0,lo):hi];fm={t:v for t,v in fund.items() if sub.timestamp.iloc[0]<=t<q.CUT};r=run_grid_v2(sub,ss,fm,cfg,eval_start_idx=int(d.timestamp.searchsorted(q.START))-max(0,lo),name=f"BTC_fill70_seed{seed}");results.append({"seed":seed,**q.summarize(r)});print("seed",seed,results[-1]["compound_monthly_pct"],flush=True)
 original=json.load(open(q.OUT,encoding="utf-8"));a=next(x for x in original["assets"] if x["asset"]=="BTC");base42=a["conservative_fill_probability_70_full_window"];allr=[{"seed":42,**base42}]+results;vals=[x.get("compound_monthly_pct") for x in allr if x.get("compound_monthly_pct") is not None];out={"status":"EXECUTION_FILL_SENSITIVITY_EXPLORATORY","preregistration":"research/quant_lab/phase11/q12_candidate_validation_preregister_amendment_03.json","candidate":"BTC_CAP8_15m_3x","fill_prob":0.70,"seeds":[x["seed"] for x in allr],"runs":allr,"distribution":{"n":len(vals),"mean_compound_monthly_pct":float(np.mean(vals)) if vals else None,"median_compound_monthly_pct":float(np.median(vals)) if vals else None,"min_compound_monthly_pct":float(np.min(vals)) if vals else None,"max_compound_monthly_pct":float(np.max(vals)) if vals else None,"positive_seed_pct":float(np.mean(np.asarray(vals)>0)*100) if vals else None},"limitations":["Fill probability is an uncalibrated scenario, not observed queue fill data.","Ten seeds are a sensitivity sample, not a confidence interval or independent validation."]};OUT.write_text(json.dumps(out,indent=2,default=str),encoding="utf-8");print(json.dumps(out["distribution"]))
if __name__=="__main__":main()
