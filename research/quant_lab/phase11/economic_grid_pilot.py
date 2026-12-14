"""Small pre-declared Economic Adaptive Grid pilot with unchanged base fees."""
from __future__ import annotations
import json, sys
from dataclasses import replace
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'backtests'/'grid_expert'))
from engine import GridBacktestConfig, align_htf_signal_to_ltf, compute_ema_direction_v2, run_grid_v2
from tools.metrics import compute_monthly_return_metrics
from research.quant_lab.phase11.run_q12 import CUTOFF
DATA=ROOT/'backtests'/'grid_expert'/'datasets'; OUT=ROOT/'research'/'quant_lab'/'artifacts'/'economic_grid_pilot.json'
BASE=GridBacktestConfig(capital_usdt=100,leverage=3,range_atr_mult=6,step_atr_mult=1,min_step_pct=.35,max_levels=20,stop_mode='atr_2.0',progressive_cooldown=True,cooldown_bars=4,dynamic_levels=True,dynamic_cap_levels=8,margin_reserve_pct=.10,min_econ_notional_usdt=15,contract_size=.1,min_contracts=1,min_order_notional_usdt=15,enforce_risk_limits=True,post_only_init='strict_post_only')
VARIANTS=[('reference',{}),('economic_filter',{'economic_filter':True}),('econ_safety_2',{'economic_filter':True,'econ_safety_mult':2.0}),('exposure_cap_2x',{'max_exposure_mult':2.0}),('adaptive_levels_cap6',{'dynamic_cap_levels':6}),('inventory_guard',{'adverse_guard_mode':'inventory_guard'}),('atr_spacing_fixed_levels',{'dynamic_levels':False,'step_atr_mult':1.25})]
def load(pattern):
 p=next(DATA.glob(pattern),None)
 if not p:return None
 d=pd.read_csv(p);d['timestamp']=pd.to_datetime(d.timestamp,utc=True);return d[d.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
def main():
 out=[]
 for asset in ('BTC','ETH','BNB','SOL'):
  d=load(f'binanceusdm_{asset}_USDT_USDT_15m_760d.csv' if asset=='SOL' else f'binanceusdm_{asset}_USDT_USDT_15m_410d.csv');h=load(f'binanceusdm_{asset}_USDT_USDT_4h_900d.csv' if asset=='SOL' else f'binanceusdm_{asset}_USDT_USDT_4h_532d.csv')
  if h is None or len(h)<200:
   hp=ROOT/'research'/'quant_lab'/'datasets'/f'binanceusdm_perp_{asset}_4h.parquet'
   if hp.exists():
    h=pd.read_parquet(hp);h['timestamp']=pd.to_datetime(h.timestamp,utc=True);h=h[h.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
  if d is None or h is None or len(d)<=205 or len(h)<200: continue
  fund={}; fp=next(DATA.glob(f'binanceusdm_{asset}_USDT_USDT_funding_410d.csv'),None)
  if fp:
   f=pd.read_csv(fp);f['timestamp']=pd.to_datetime(f.timestamp,utc=True);col=next((x for x in f if 'fund' in x.lower() or 'rate' in x.lower()),None)
   if col: fund={pd.Timestamp(x.timestamp):float(getattr(x,col)) for x in f.itertuples() if pd.Timestamp(x.timestamp)<CUTOFF}
  sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240))
  for label,kw in VARIANTS:
   cfg=replace(BASE,**kw); r=run_grid_v2(d,sig,fund,cfg,eval_start_idx=200,name=f'{asset}_{label}')
   eq=pd.Series(r['equity_daily'],dtype=float);eq.index=pd.to_datetime(eq.index,utc=True);metrics=compute_monthly_return_metrics(eq.pct_change().dropna())
   out.append({'asset':asset,'variant':label,'config':kw,'fees_unchanged':cfg.maker_fee==BASE.maker_fee and cfg.taker_fee==BASE.taker_fee,'net_return_pct':r['net_return_pct'],'max_drawdown_pct':r['max_drawdown_pct'],'sharpe':r['sharpe'],'cycles':r['cycles_total'],'exposure_pct':r['exposure_time_pct'],'fees_usdt':r['total_fees_usdt'],'funding_usdt':r['net_funding_usdt'],'monthly':metrics})
 result={'status':'EXPLORATORY_ENGINE_CONDITIONAL','window_end_exclusive':str(CUTOFF),'assets':[x['asset'] for x in out if x['variant']=='reference'],'variants_per_asset':len(VARIANTS),'fee_rates_held_at_base':True,'results':out,'caveat':'Interpretation conditional on run_grid_v2 accounting and fill model; no promotion.'}
 OUT.write_text(json.dumps(result,indent=2,default=str),encoding='utf-8');print(json.dumps({'saved':str(OUT),'runs':len(out)}))
if __name__=='__main__':main()
