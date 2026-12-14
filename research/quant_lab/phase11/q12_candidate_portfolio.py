"""Walk-forward theoretical BTC/SOL candidate portfolio using Riskfolio-Lib."""
import json,datetime,sys
from pathlib import Path
import numpy as np,pandas as pd,riskfolio as rp
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from tools.metrics import compute_monthly_return_metrics
SRC=ROOT/"research/quant_lab/artifacts/q12_candidate_validation.json";OUT=ROOT/"research/quant_lab/artifacts/q12_candidate_portfolio.json";FEE_REBAL=.0007;CAP=500.;MAX_W=.70
def capped(w):
 x=np.maximum(0,np.asarray(w,dtype=float));x=x/x.sum() if x.sum()>0 else np.array([.5,.5]);
 for _ in range(4):
  over=x>MAX_W
  if not over.any():break
  excess=float((x[over]-MAX_W).sum());x[over]=MAX_W;rest=~over
  if rest.any():x[rest]+=excess*x[rest]/x[rest].sum() if x[rest].sum()>0 else excess/rest.sum()
 return x/x.sum()
def risk_parity_weights(hist):
 p=rp.Portfolio(returns=hist);p.assets_stats(method_mu="hist",method_cov="ledoit");w=p.rp_optimization(model="Classic",rm="MV",rf=0,hist=True);return w["weights"].reindex(hist.columns).to_numpy(float)
def monthly_metrics(rs,dates):
 s=pd.Series(rs,index=pd.to_datetime(dates,utc=True));m=compute_monthly_return_metrics(s);v=np.asarray(rs,dtype=float);eq=np.cumprod(1+v);peak=np.maximum.accumulate(np.r_[1.,eq]);dd=(np.r_[1.,eq]/peak-1)*100;maxdd=float(dd.min());std=float(v.std(ddof=1)) if len(v)>1 else np.nan;down=np.sqrt(np.mean(np.minimum(v,0)**2));sh=(float(v.mean()/std*np.sqrt(12)) if std>0 else None);so=(float(v.mean()/down*np.sqrt(12)) if down>0 else None);ann=(float((eq[-1]**(12/len(v))-1)*100) if len(eq) and eq[-1]>0 else None);cal=(ann/abs(maxdd) if ann is not None and maxdd<0 else None)
 return {"compound_monthly_pct":m["compound_monthly_return_pct"],"median_monthly_pct":m["median_monthly_return_pct"],"monthly_returns_history":[{"month":str(d)[:7],"return_pct":round(float(x*100),4)} for d,x in zip(dates,v)],"best_month_pct":round(float(v.max()*100),4),"worst_month_pct":round(float(v.min()*100),4),"profitable_months_pct":round(float(np.mean(v>0)*100),2),"max_drawdown_pct":round(maxdd,4),"sharpe_monthly_annualized":round(sh,4) if sh is not None else None,"sortino_monthly_annualized":round(so,4) if so is not None else None,"calmar":round(cal,4) if cal is not None else None}
def main():
 d=json.loads(SRC.read_text(encoding="utf-8"));assets={x["asset"]:x for x in d["assets"]};included=["BTC","SOL"];histories={};partial={};eff_avg={}
 for a in included:
  rec=assets[a];monthly=rec["cost_multipliers_full_window"][0]["result"]["monthly_history"];histories[a]={x["month"]:float(x["return_pct"])/100 for x in monthly};partial[a]={x["month"]:bool(x["is_partial"]) for x in monthly};eff_avg[a]=float(rec["cost_multipliers_full_window"][0]["result"].get("effective_leverage_avg") or 0)
 periods=sorted(set(histories["BTC"])&set(histories["SOL"]));periods=[p for p in periods if not partial["BTC"].get(p,True) and not partial["SOL"].get(p,True)];mat=pd.DataFrame({a:[histories[a][p] for p in periods] for a in included},index=periods);strategies={k:[] for k in ("equal_weight","inverse_volatility","risk_parity","HRP")};weights_out={k:[] for k in strategies};cost_out={k:[] for k in strategies};exposure_out={k:[] for k in strategies};weight_prev={k:np.zeros(2) for k in strategies};failures=[]
 for i in range(12,len(mat)):
  train=mat.iloc[i-12:i];date=mat.index[i];vol=train.std(ddof=1).to_numpy(float);raw={"equal_weight":np.array([.5,.5]),"inverse_volatility":(1/np.maximum(vol,1e-8))/(1/np.maximum(vol,1e-8)).sum()}
  try:raw["risk_parity"]=risk_parity_weights(train)
  except Exception as e:failures.append({"month":date,"model":"risk_parity","error":f"{type(e).__name__}: {e}"});raw["risk_parity"]=weight_prev["risk_parity"] if weight_prev["risk_parity"].sum()>0 else np.array([.5,.5])
  try:
   hp=rp.HCPortfolio(returns=train);hw=hp.optimization(model="HRP",codependence="pearson",rm="MV",method_cov="ledoit",linkage="single",max_k=2,leaf_order=True);raw["HRP"]=hw["weights"].reindex(train.columns).to_numpy(float)
  except Exception as e:failures.append({"month":date,"model":"HRP","error":f"{type(e).__name__}: {e}"});raw["HRP"]=weight_prev["HRP"] if weight_prev["HRP"].sum()>0 else np.array([.5,.5])
  for method,w0 in raw.items():
   w=capped(w0);reb_turn=float(np.abs(w-weight_prev[method]).sum());reb_pct=reb_turn*FEE_REBAL;ret=float(np.dot(w,mat.iloc[i].to_numpy())-reb_pct);strategies[method].append(ret);weights_out[method].append({"month":date,"weights":{a:round(float(x),6) for a,x in zip(included,w)},"rebalance_turnover_pct_capital":round(reb_turn*100,4),"rebalance_cost_pct":round(reb_pct*100,5)});cost_out[method].append(reb_pct*CAP);eff=sum(float(w[j])*eff_avg[included[j]] for j in range(2));exposure_out[method].append(eff);weight_prev[method]=w
  if i%6==0:print("walk-forward month",date,flush=True)
 dates=mat.index[12:];results={};individuals={a:monthly_metrics(mat.loc[dates,a].to_numpy(float),dates) for a in included}
 for method,rs in strategies.items():
  if not rs:continue
  results[method]={"metrics":monthly_metrics(rs,dates),"weights":weights_out[method],"rebalance_cost_usdt_total":round(sum(cost_out[method]),4),"estimated_avg_effective_leverage":round(float(np.mean(exposure_out[method])),4),"estimated_max_weight":round(float(max(max(x["weights"].values()) for x in weights_out[method])),4)}
 corr=mat.corr().round(4).to_dict();out={"status":"HISTORICAL_EXPLORATORY_THEORETICAL_PORTFOLIO","preregistration":"research/quant_lab/phase11/q12_candidate_portfolio_preregister.json","preregistration_amendment":"research/quant_lab/phase11/q12_candidate_portfolio_preregister_amendment_01.json","included_assets":included,"excluded_due_to_block_consistency":{"ETH":"3/6 semiannual blocks positive","BNB":"3/6","AVAX":"2/6"},"source_monthly_return_periods":periods,"training_lookback_months":12,"out_of_sample_months":len(dates),"candidate_strategy_monthly_return_correlation":corr,"individual_candidate_oos_metrics":individuals,"methods":results,"failures":failures,"cash":{"compound_monthly_pct":0.0,"exposure":0.0},"rebalance_fee_model":{"taker_plus_slippage_pct_per_traded_notional":FEE_REBAL*100,"max_weight_per_asset":MAX_W,"rebalancing_costs_included":True},"limitations":["Strategy returns are linearly blended from separately simulated 500 USDT runs; positions and grid sizing are not jointly re-simulated.","Underlying execution fees/slippage/funding are already embedded in constituent returns; only incremental portfolio rebalance costs are separately estimated.","Effective leverage is an approximation from each candidate full-window average leverage, weighted by portfolio allocation.","No independent confirmation; same three-year historical period.","Riskfolio weights are estimated on the preceding 12 full calendar months only; allocation OOS starts after that history.","Riskfolio degeneracy windows carry forward prior weights and are logged as failures."]};OUT.write_text(json.dumps(out,indent=2,default=str),encoding="utf-8");print(json.dumps({"output":str(OUT),"oos_months":len(dates),"models":list(results)}))
if __name__=="__main__":main()
