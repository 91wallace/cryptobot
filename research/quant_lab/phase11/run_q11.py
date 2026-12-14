"""Q11 historical exploratory lag tests; never reads rows after 2025-05-29."""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
from research.quant_lab import DATASETS_DIR, ARTIFACTS_DIR
from research.quant_lab.stats import benjamini_hochberg
from tools.metrics import compute_monthly_return_metrics

OUT = ARTIFACTS_DIR / "q11_results.json"
CUTOFF = pd.Timestamp("2025-05-30", tz="UTC")
ASSETS = ("ETH", "SOL", "BNB")
LAGS = (1, 2, 3, 5, 10)

def load(market, asset, tf):
    p = DATASETS_DIR / f"binance{'usdm_' if market == 'perp' else '_'}{market}_{asset}_{tf}.parquet"
    # Canonical manifest keys are binance_spot_* and binanceusdm_perp_*.
    p = DATASETS_DIR / f"{'binance' if market == 'spot' else 'binanceusdm'}_{market}_{asset}_{tf}.parquet"
    if not p.exists(): return None
    d = pd.read_parquet(p)
    d["timestamp"] = pd.to_datetime(d.timestamp, utc=True)
    return d.loc[d.timestamp < CUTOFF].drop_duplicates("timestamp").set_index("timestamp").sort_index()

def main():
    rows=[]; returns={}; data_audit={}
    for market in ("spot", "perp"):
      for tf in ("1h", "4h"):
        btc=load(market,"BTC",tf)
        if btc is None: continue
        br=np.log(btc.close).diff().rename("btc")
        for asset in ASSETS:
          alt=load(market,asset,tf)
          if alt is None: continue
          ar=np.log(alt.close).diff().rename("alt")
          z=pd.concat([br,ar],axis=1).dropna()
          data_audit[f"{market}_{asset}_{tf}"]={"n":len(z),"start":str(z.index.min()),"end":str(z.index.max()),"missing_join_pct":round(100*(1-len(z)/max(len(br.dropna()),len(ar.dropna()))),3)}
          if len(z)<1000: continue
          # Lagged BTC return predicts next bar alt return; p-values are ordinary IID OLS
          # (descriptive only, no HAC correction for overlapping observations).
          for lag in LAGS:
            x=z.btc.shift(lag); y=z.alt
            valid=pd.concat([x,y],axis=1).dropna(); corr=float(valid.iloc[:,0].corr(valid.iloc[:,1]))
            slope,intercept,r,p,se=stats.linregress(valid.iloc[:,0],valid.iloc[:,1])
            rows.append({"market":market,"asset":asset,"timeframe":tf,"lag":lag,"n":len(valid),"corr":corr,"beta":float(slope),"p_value":float(p),"r2":float(r*r)})
          # Fixed causal 72-bar beta; signal uses lagged BTC return, executes following open/close proxy.
          beta=z.alt.rolling(72,min_periods=72).cov(z.btc)/z.btc.rolling(72,min_periods=72).var()
          sig=np.sign(beta.shift(1)*br.shift(1)).fillna(0).clip(-1,1)
          own=np.sign(ar.shift(1)).fillna(0)
          for model,position in (("leadlag_beta",sig),("own_momentum",own),("btc_direct",np.sign(br.shift(1)))):
            gross=position*ar
            turns=position.diff().abs().fillna(position.abs())
            for mult,bps in ((1,12),(1.5,18),(2,24)):
              net=gross-turns*bps/10000
              net=net.loc[net.index < CUTOFF]
              returns[f"{market}_{asset}_{tf}_{model}_{mult}x"]=(net,position.loc[net.index])
    pvals=[r["p_value"] for r in rows]
    qs=benjamini_hochberg(pvals)
    for r,q in zip(rows,qs): r["q_bh_within_q11_screen"]=float(q)
    portfolios={}
    for key,(series,position) in returns.items():
      daily=series.resample("1D").sum().dropna()
      # Start from zero return series; canonical metrics preserve monthly compounding semantics.
      m=compute_monthly_return_metrics(daily)
      eq=(1+daily).cumprod()
      dd=float((eq/eq.cummax()-1).min()*100) if len(eq) else 0.0
      portfolios[key]={**m,"max_drawdown_pct":round(dd,4),"avg_abs_exposure":round(float(np.mean(np.abs(position))),4),"bars":len(series)}
    result={"status":"HISTORICAL_EXPLORATORY","cutoff_utc":str(CUTOFF),"holdout_accessed":False,"scope":{"markets":["spot","perp"],"assets":list(ASSETS),"timeframes":["1h","4h"],"lags":list(LAGS),"fee_slippage_per_turnover_unit_bps":[12,18,24],"cost_semantics":"bps charged per unit of absolute position turnover; a full round trip is two units (24/36/48 bps)"},"data_audit":data_audit,"lag_tests":rows,"portfolio_metrics":portfolios,"limitations":["Only local BTC/ETH/SOL/BNB 1h/4h datasets available; no 1m/5m/15m or XRP/ADA/AVAX/LINK/DOGE OHLCV in quant-lab manifest.","Binance history is a proxy, not KuCoin operational execution data.","Bar-close return backtests use conservative 12/18/24 bps turnover costs; no L2 queue, latency or historical spread tape.","BH q-values screen lag regressions jointly; serial correlation is not eliminated by ordinary regression p-values.","No candidate frozen for confirmation; all results exploratory."]}
    OUT.write_text(json.dumps(result,indent=2,default=str),encoding="utf-8")
    print(json.dumps({"saved":str(OUT),"lag_tests":len(rows),"portfolios":len(portfolios),"datasets":len(data_audit)}))
if __name__=="__main__":main()
