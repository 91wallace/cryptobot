"""Q12 incremental regime/recenter pilot; no new parameter search."""
from __future__ import annotations
import json,sys
from dataclasses import replace
from pathlib import Path
import numpy as np,pandas as pd,talib
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'backtests'/'grid_expert'))
from engine import GridBacktestConfig,align_htf_signal_to_ltf,compute_ema_direction_v2,run_grid_v2
from research.quant_lab.phase11.run_q11 import CUTOFF
from tools.metrics import compute_monthly_return_metrics
DATA=ROOT/'backtests'/'grid_expert'/'datasets';OUT=ROOT/'research'/'quant_lab'/'artifacts'/'q12_regime_recenter_pilot.json'
def read(pattern):
 p=next(DATA.glob(pattern));d=pd.read_csv(p);d.timestamp=pd.to_datetime(d.timestamp,utc=True);return d[d.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
def main():
 d=read('binanceusdm_SOL_USDT_USDT_15m_760d.csv');h=read('binanceusdm_SOL_USDT_USDT_4h_900d.csv');f=read('binanceusdm_SOL_USDT_USDT_funding_775d.csv')
 fc=next((c for c in f.columns if 'fund' in c.lower() or 'rate' in c.lower()),None);fund={pd.Timestamp(r.timestamp):float(getattr(r,fc)) for r in f.itertuples() if fc and pd.Timestamp(r.timestamp)<CUTOFF}
 sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240))
 atr=talib.ATR(d.high.to_numpy(float),d.low.to_numpy(float),d.close.to_numpy(float),timeperiod=14)/d.close.to_numpy(float)
 vol=pd.Series(atr);limit=vol.rolling(96,min_periods=48).quantile(.8).shift(1);regime=np.where(vol.to_numpy()<=limit.to_numpy(),np.array(sig), 'STANDBY').tolist()
 base=GridBacktestConfig(capital_usdt=100,leverage=3,range_atr_mult=6,step_atr_mult=1,min_step_pct=.35,max_levels=20,stop_mode='atr_2.0',progressive_cooldown=True,cooldown_bars=4,dynamic_levels=True,dynamic_cap_levels=8,margin_reserve_pct=.10,min_econ_notional_usdt=15,contract_size=.1,min_contracts=1,min_order_notional_usdt=15,enforce_risk_limits=True,post_only_init='strict_post_only')
 runs=[('reference',base,sig),('recenter_static',replace(base,recenter_mode='static'),sig),('volatility_regime_suspend_p80',base,regime)];out=[]
 for label,cfg,s in runs:
  r=run_grid_v2(d,s,fund,cfg,eval_start_idx=200,name=label);eq=pd.Series(r['equity_daily'],dtype=float);eq.index=pd.to_datetime(eq.index,utc=True);m=compute_monthly_return_metrics(eq.pct_change().dropna())
  out.append({'variant':label,'net_return_pct':r['net_return_pct'],'max_drawdown_pct':r['max_drawdown_pct'],'sharpe':r['sharpe'],'cycles':r['cycles_total'],'exposure_pct':r['exposure_time_pct'],'fees_usdt':r['total_fees_usdt'],'funding_usdt':r['net_funding_usdt'],'compound_monthly_return_pct':m['compound_monthly_return_pct'],'median_monthly_return_pct':m['median_monthly_return_pct'],'best_month':m['best_month'],'worst_month':m['worst_month'],'profitable_months_pct':m['profitable_months_pct'],'monthly_returns':m['monthly_returns_history']})
 split_checks=[]
 for period,start,end in [('early','2024-10-29','2025-02-01'),('late','2025-02-01','2025-05-30')]:
  a=int(d.timestamp.searchsorted(pd.Timestamp(start,tz='UTC')));b=int(d.timestamp.searchsorted(pd.Timestamp(end,tz='UTC')))
  lo=max(0,a-200); ds=d.iloc[lo:b].reset_index(drop=True); ss=sig[lo:b]; rr=regime[lo:b]
  fm={t:v for t,v in fund.items() if ds.timestamp.iloc[0]<=t<ds.timestamp.iloc[-1]}
  if len(ds)<210: continue
  for label,s in [('reference',ss),('volatility_regime_suspend_p80',rr)]:
   r=run_grid_v2(ds,s,fm,base,eval_start_idx=200,name=f'{period}_{label}');eq=pd.Series(r['equity_daily'],dtype=float);eq.index=pd.to_datetime(eq.index,utc=True);m=compute_monthly_return_metrics(eq.pct_change().dropna())
   split_checks.append({'period':period,'start':str(ds.timestamp.iloc[200]),'end':str(ds.timestamp.iloc[-1]),'variant':label,'net_return_pct':r['net_return_pct'],'compound_monthly_return_pct':m['compound_monthly_return_pct'],'max_drawdown_pct':r['max_drawdown_pct'],'cycles':r['cycles_total'],'exposure_pct':r['exposure_time_pct'],'fees_usdt':r['total_fees_usdt'],'funding_usdt':r['net_funding_usdt']})
 OUT.write_text(json.dumps({'status':'HISTORICAL_EXPLORATORY','asset':'SOL perp','timeframe':'15m','start':str(d.timestamp.iloc[0]),'end':str(d.timestamp.iloc[-1]),'cutoff_exclusive':str(CUTOFF),'regime':'ATR14/close above causal prior rolling 96-bar 80th percentile => STANDBY','reference_config':'GE_DYNAMIC_CAP8-like experimental config','findings':out,'split_checks':split_checks,'unsupported_by_engine':['asymmetric buy/sell ladder','variable per-order notional','asset selector','trend_only recenter semantics not implemented in run_grid_v2']},indent=2,default=str),encoding='utf-8');print(json.dumps({'output':str(OUT),'variants':len(out),'split_checks':len(split_checks)}))
if __name__=='__main__':main()
