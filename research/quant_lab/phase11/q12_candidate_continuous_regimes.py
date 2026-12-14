"""Regime attribution using continuous full-run strategy monthly equity returns."""
import json
from pathlib import Path
import sys
import numpy as np,pandas as pd
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from tools.metrics import compute_monthly_return_metrics
SRC=ROOT/"research/quant_lab/artifacts/q12_candidate_validation.json";DATA=ROOT/"research/quant_lab/datasets/q12_candidate_validation";OUT=ROOT/"research/quant_lab/artifacts/q12_candidate_continuous_regimes.json"
def main():
 d=json.load(open(SRC,encoding="utf-8"));btc=pd.read_parquet(DATA/"BTC_15m.parquet");btc.timestamp=pd.to_datetime(btc.timestamp,utc=True);daily=btc.set_index("timestamp").close.astype(float).resample("1D").last().dropna();labels={}
 for a in pd.period_range("2022-05","2025-05",freq="M"):
  x=daily[daily.index.to_period("M")==a];ret=float(x.iloc[-1]/x.iloc[0]-1) if len(x)>1 else None;rv=float(x.pct_change().dropna().std(ddof=1)*np.sqrt(365)) if len(x)>2 else None;dd=float((x/x.cummax()-1).min()) if len(x) else None;dr=x.pct_change().dropna();stress=bool((dd is not None and dd<-.10) or (len(dr) and dr.min()<-.08));trend="BULL" if ret is not None and ret>.10 else "BEAR" if ret is not None and ret<-.10 else "SIDEWAYS";vol="HIGH_VOL" if rv is not None and rv>.65 else "LOW_VOL" if rv is not None and rv<.35 else "MID_VOL";labels[str(a)]={"btc_return_pct":round(ret*100,3) if ret is not None else None,"btc_realized_vol_annualized_pct":round(rv*100,3) if rv is not None else None,"btc_max_drawdown_pct":round(dd*100,3) if dd is not None else None,"trend":trend,"volatility":vol,"stress":stress}
 assets=[]
 for rec in d["assets"]:
  m=rec["cost_multipliers_full_window"][0]["result"]["monthly_history"];rows=[]
  for x in m:
   rg=labels.get(x["month"]);rows.append({**x,"btc_regime":rg})
  summaries={}
  for dim in ("trend","volatility","stress"):
   summaries[dim]={}
   for state in sorted(set(str(x["btc_regime"][dim]) for x in rows if x["btc_regime"] and not x["is_partial"])):
    vals=[float(x["return_pct"]) for x in rows if x["btc_regime"] and str(x["btc_regime"][dim])==state and not x["is_partial"]];summaries[dim][state]={"full_months":len(vals),"mean_monthly_pct":round(float(np.mean(vals)),4) if vals else None,"median_monthly_pct":round(float(np.median(vals)),4) if vals else None,"profitable_months_pct":round(float(np.mean(np.array(vals)>0)*100),2) if vals else None}
  assets.append({"asset":rec["asset"],"mechanism":rec["mechanism"],"config_hash":rec["config_hash"],"continuous_monthly_returns":rows,"regime_summary":summaries})
 out={"status":"CONTINUOUS_EQUITY_DESCRIPTIVE_REGIME_ATTRIBUTION","source":"Each strategy is run continuously from 2022-05-30 through 2025-05-29 with no block resets; canonical monthly return history from tools/metrics.py.","regime_labels":"BTC calendar-month return >+10% bull, <-10% bear, else sideways; annualized daily realized vol >65% high, <35% low, else medium; stress if intra-month drawdown<-10% or worst daily BTC return<-8%. Labels descriptive only.","excluded_partial_months_from_summary":True,"assets":assets,"limitations":["Historical regime descriptions and strategy outcomes are reused data, not independent confirmation.","Regime labels are BTC-wide and are not signal inputs.","Small counts per regime; summaries are descriptive, with no significance tests."]};OUT.write_text(json.dumps(out,indent=2),encoding="utf-8");print('saved',OUT,'continuous series',len(assets),'complete-months',sum(not x['is_partial'] for x in assets[0]['continuous_monthly_returns']))
if __name__=="__main__":main()
