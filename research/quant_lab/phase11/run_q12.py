"""Q12 isolated exploratory run on existing SOL 15m data, clipped to authorized history."""
from __future__ import annotations
import json, sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'backtests'/'grid_expert'))
from engine import GridBacktestConfig, align_htf_signal_to_ltf, compute_ema_direction_v2, run_grid_v2, replay_experimental_ledger
from research.quant_lab.phase11.run_q11 import CUTOFF
from tools.metrics import compute_monthly_return_metrics
DATA=ROOT/'backtests'/'grid_expert'/'datasets'
OUT=ROOT/'research'/'quant_lab'/'artifacts'/'q12_results.json'

def read(pattern):
 p=next(DATA.glob(pattern),None)
 if p is None: raise FileNotFoundError(pattern)
 d=pd.read_csv(p); d['timestamp']=pd.to_datetime(d.timestamp,utc=True); d=d[d.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
 return d

def main():
 d15=read('binanceusdm_SOL_USDT_USDT_15m_760d.csv')
 d4=read('binanceusdm_SOL_USDT_USDT_4h_900d.csv')
 fundfile=next(DATA.glob('binanceusdm_SOL_USDT_USDT_funding_775d.csv'))
 fd=pd.read_csv(fundfile); fd['timestamp']=pd.to_datetime(fd.timestamp,utc=True)
 fcol=next((c for c in fd.columns if 'fund' in c.lower() or 'rate' in c.lower()),None)
 funding={pd.Timestamp(r.timestamp):float(getattr(r,fcol)) for r in fd.itertuples() if fcol and pd.Timestamp(r.timestamp)<CUTOFF}
 sig=align_htf_signal_to_ltf(d15,compute_ema_direction_v2(d4,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240))
 # Keep warmup only; evaluate all eligible bars after cutoff clipping. Reference matches the frozen CAP8 mechanics.
 base=GridBacktestConfig(capital_usdt=100,leverage=3,range_atr_mult=6,step_atr_mult=1,min_step_pct=.35,max_levels=20,stop_mode='atr_2.0',progressive_cooldown=True,cooldown_bars=4,dynamic_levels=True,dynamic_cap_levels=8,margin_reserve_pct=.10,min_econ_notional_usdt=15,contract_size=.1,min_contracts=1,min_order_notional_usdt=15,enforce_risk_limits=True,post_only_init='strict_post_only')
 variants=[('GE_DYNAMIC_CAP8_reference',base),('Q12_AH_vol_step_125',replace(base,step_atr_mult=1.25)),('Q12_AH_cost_stress_1_5x',replace(base,maker_fee=base.maker_fee*1.5,taker_fee=base.taker_fee*1.5,slippage=base.slippage*1.5)),('Q12_AH_cost_stress_2x',replace(base,maker_fee=base.maker_fee*2,taker_fee=base.taker_fee*2,slippage=base.slippage*2))]
 rows=[]
 frozen=[]
 reference_ledger=None
 for name,cfg in variants:
  ledger=[] if name=='GE_DYNAMIC_CAP8_reference' else None
  r=run_grid_v2(d15,sig,funding,cfg,eval_start_idx=200,name=name,experimental_ledger=ledger)
  eq=pd.Series(r.get('equity_daily',{}),dtype=float)
  eq.index=pd.to_datetime(eq.index,utc=True)
  rets=eq.pct_change().dropna()
  m=compute_monthly_return_metrics(rets)
  rows.append({'variant':name,'net_return_pct':r.get('net_return_pct'),'max_drawdown_pct':r.get('max_drawdown_pct'),'sharpe':r.get('sharpe'),'profit_factor':r.get('profit_factor'),'cycles_total':r.get('cycles_total'),'fees_usdt':r.get('total_fees_usdt'),'funding_usdt':r.get('net_funding_usdt'),'exposure_time_pct':r.get('exposure_time_pct'),'avg_leverage':r.get('effective_leverage_avg'),'monthly_metrics':m,'engine_metrics':{k:r.get(k) for k in ('cycles_total','hard_stops','cb_tripped','avg_notional_usdt','entries_blocked_risk','entries_blocked_guard','entries_blocked_postonly')},'ledger_rows':len(ledger) if ledger is not None else None})
  if ledger is not None:
   reference_ledger=ledger
   ledger_path=ROOT/'research'/'quant_lab'/'artifacts'/'q12_cap8_reference_ledger.jsonl'
   ledger_path.write_text(''.join(json.dumps(x,default=str)+'\n' for x in ledger),encoding='utf-8')
   for mult in (1.0,1.5,2.0):
    rp=replay_experimental_ledger(ledger,100.0,mult)
    mr=compute_monthly_return_metrics(rp['daily_equity'].pct_change().dropna())
    frozen.append({'cost_multiplier':mult,'net_return_pct':round(rp['net_return_pct'],6),'max_drawdown_pct':round(rp['max_drawdown_pct'],6),'extra_cost_usdt':round(rp['total_extra_cost'],6),'monthly_metrics':mr})
 result={'status':'HISTORICAL_EXPLORATORY','cutoff_utc':str(CUTOFF),'market':'Binance USDM proxy, SOL perpetual 15m','dataset_rows':len(d15),'data_start_utc':str(d15.timestamp.min()),'data_end_utc':str(d15.timestamp.max()),'funding_rows':len(funding),'holdout_accessed':False,'reference_config':'GE_DYNAMIC_CAP8 mechanics (not operational state)','execution_model':'Existing run_grid_v2 conservative intrabar; no L2 queue or partial fill evidence','frozen_decision_cost_replay':frozen,'variants':rows,'classification':'EXPLORATORY_ONLY; confirmation requires frozen candidate and future prospective observations','limitations':['Dataset history begins 2024; prior Grid research overlap is extensive.','Only 410d 15m file is present and authorized slice through 2025-05-29 is shorter than 410d.','OHLCV touch/fill logic is simulator based; not independent exchange fill validation.','Funding file is historical proxy; spot/perp basis and exact KuCoin execution costs are unavailable.']}
 OUT.write_text(json.dumps(result,indent=2,default=str),encoding='utf-8')
 print(json.dumps({'saved':str(OUT),'rows':len(d15),'variants':len(rows),'period_start':result['data_start_utc'],'period_end':result['data_end_utc']}))
if __name__=='__main__':main()
