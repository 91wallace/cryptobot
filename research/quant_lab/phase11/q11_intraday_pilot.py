"""Free CCXT intraday Q11 pilot; strict historical cutoff and finite request budget."""
from __future__ import annotations
import json, time
from pathlib import Path
import ccxt
import numpy as np
import pandas as pd
from scipy import stats
from research.quant_lab.stats import benjamini_hochberg
from research.quant_lab.phase11.run_q11 import CUTOFF
from tools.metrics import compute_monthly_return_metrics

ROOT=Path(__file__).resolve().parents[3]
DATA=ROOT/'research'/'quant_lab'/'datasets'/'q11_intraday'; OUT=ROOT/'research'/'quant_lab'/'artifacts'/'q11_intraday_pilot.json'
SPECS={'1m':14,'5m':60,'15m':60}; ASSETS=('BTC','ETH','SOL'); MARKETS=('spot','perp'); LAGS=(1,2,3,5,10)

def pull(ex, symbol, tf, days):
 end=int(CUTOFF.timestamp()*1000); start=end-days*86400000; step=ex.parse_timeframe(tf)*1000; rows=[]; since=start
 while since<end:
  batch=ex.fetch_ohlcv(symbol,tf,since=since,limit=1000)
  if not batch: break
  rows.extend(x for x in batch if x[0]<end)
  nxt=batch[-1][0]+step
  if nxt<=since: break
  since=nxt
  if since<end: time.sleep(ex.rateLimit/1000)
 d=pd.DataFrame(rows,columns=['timestamp','open','high','low','close','volume']).drop_duplicates('timestamp').sort_values('timestamp')
 d['timestamp']=pd.to_datetime(d.timestamp,unit='ms',utc=True)
 return d[d.timestamp<pd.Timestamp(CUTOFF)].reset_index(drop=True)

def main():
 DATA.mkdir(parents=True,exist_ok=True); exs={'spot':ccxt.binance({'enableRateLimit':True}),'perp':ccxt.binanceusdm({'enableRateLimit':True})}; loaded={}; audit={}
 for market,ex in exs.items():
  ex.load_markets()
  for asset in ASSETS:
   symbol=f'{asset}/USDT' if market=='spot' else f'{asset}/USDT:USDT'
   for tf,days in SPECS.items():
    path=DATA/f'{market}_{asset}_{tf}_{days}d.parquet'
    if path.exists(): d=pd.read_parquet(path);d.timestamp=pd.to_datetime(d.timestamp,utc=True)
    else:
     try: d=pull(ex,symbol,tf,days); d.to_parquet(path,index=False)
     except Exception as e: audit[f'{market}_{asset}_{tf}']={'error':f'{type(e).__name__}: {e}'};continue
    if len(d):
     dt=d.timestamp.diff().dt.total_seconds().dropna();expected=ex.parse_timeframe(tf)
     audit[f'{market}_{asset}_{tf}']={'rows':len(d),'start':str(d.timestamp.min()),'end':str(d.timestamp.max()),'duplicates':int(d.timestamp.duplicated().sum()),'gap_bars':int(np.maximum(0,np.round(dt/expected)-1).sum()),'missing_ohlcv':int(d[['open','high','low','close','volume']].isna().sum().sum())}
     loaded[(market,asset,tf)]=d.set_index('timestamp')
 results=[]
 for market in MARKETS:
  for asset in ('ETH','SOL'):
   for tf in ('1m','5m','15m'):
    if (market,asset,tf) not in loaded or (market,'BTC',tf) not in loaded: continue
    z=pd.concat([np.log(loaded[(market,'BTC',tf)].close).diff().rename('btc'),np.log(loaded[(market,asset,tf)].close).diff().rename('alt')],axis=1).dropna()
    for lag in LAGS:
     x=z.btc.shift(lag);y=z.alt;v=pd.concat([x,y],axis=1).dropna();lr=stats.linregress(v.iloc[:,0],v.iloc[:,1])
     # Position from completed lagged BTC bar, next bar return; conservative taker+spread/slip
     # is 12 bps per unit of position turnover, i.e. 24 bps for a full round trip.
     pos=np.sign(x).reindex(z.index).fillna(0); own=np.sign(z.alt.shift(1)).fillna(0); direct=np.sign(z.btc.shift(1)).fillna(0)
     for model,p in [('btc_lag',pos),('own_momentum',own),('btc_direct',direct)]:
      turn=p.diff().abs().fillna(p.abs()); r=(p*z.alt-0.0012*turn).dropna(); daily=r.resample('1D').sum();m=compute_monthly_return_metrics(daily)
      eq=(1+daily).cumprod(); dd=float((eq/eq.cummax()-1).min()*100) if len(eq) else 0
      results.append({'market':market,'asset':asset,'tf':tf,'lag':lag,'model':model,'n':len(v),'corr':float(v.iloc[:,0].corr(v.iloc[:,1])) if model=='btc_lag' else None,'beta_ols':float(lr.slope) if model=='btc_lag' else None,'p_iid':float(lr.pvalue) if model=='btc_lag' else None,'net_total_return_pct':round(float((eq.iloc[-1]-1)*100),4) if len(eq) else 0,'max_drawdown_pct':round(dd,4),'monthly_metrics':m,'trades_per_month':round(float(turn.sum()/max(1,len(daily))*30.4375),2)})
 tests=[r for r in results if r['model']=='btc_lag'];q=benjamini_hochberg([r['p_iid'] for r in tests])
 for row,qv in zip(tests,q): row['q_bh']=float(qv)
 OUT.write_text(json.dumps({'status':'HISTORICAL_EXPLORATORY','cutoff_exclusive_utc':str(CUTOFF),'data_audit':audit,'results':results,'method':'BTC return lag k at bar t-k is known before return bar t; 12 bps per unit position turnover; no sub-minute claim.','limitations':['Initial universe BTC/ETH/SOL only; no 1h/4h cross-venue basis in this intraday pilot.','1m coverage only 14d so canonical compounded monthly metric is guarded; short pilot and IID regression p-values are descriptive, not confirmation.','No archived L2/queue; spread, impact and latency represented by conservative fixed 12bps turnover cost.','CCXT Binance spot and USD-M perpetual proxies; not KuCoin fills.','Regression q-values use BH on iid p-values, not HAC-robust inference; descriptive only.']},indent=2,default=str),encoding='utf-8')
 print(json.dumps({'datasets':len(loaded),'regressions':len(results),'output':str(OUT)}))
if __name__=='__main__':main()
