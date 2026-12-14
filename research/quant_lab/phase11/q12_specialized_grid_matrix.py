"""Frozen-config multi-asset Q12 replication and per-asset walk-forward selection."""
from __future__ import annotations
import json,sys,time
from pathlib import Path
import ccxt,numpy as np,pandas as pd,talib
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'backtests'/'grid_expert'))
from engine import GridBacktestConfig,align_htf_signal_to_ltf,compute_ema_direction_v2,run_grid_v2
from tools.metrics import compute_metrics,compute_monthly_return_metrics,compute_monthly_return_metrics_from_equity
CUTOFF=pd.Timestamp('2025-05-30',tz='UTC');WINDOW_START=CUTOFF-pd.Timedelta(days=365);ASSETS=('BTC','ETH','SOL','BNB','XRP','ADA','AVAX','LINK','DOGE');LEVS=(1.0,1.5,2.0,3.0)
DATA=ROOT/'research'/'quant_lab'/'datasets'/'q12_specialized';OUT=ROOT/'research'/'quant_lab'/'artifacts'/'q12_specialized_grid_matrix.json'

def pull(ex,sym,tf):
 p=DATA/f'{sym.split("/")[0]}_{tf}.parquet'
 if p.exists():
  d=pd.read_parquet(p);d.timestamp=pd.to_datetime(d.timestamp,utc=True);return d
 end=int(CUTOFF.timestamp()*1000);since=int(WINDOW_START.timestamp()*1000);step=ex.parse_timeframe(tf)*1000;rows=[]
 while since<end:
  batch=ex.fetch_ohlcv(sym,tf,since=since,limit=1000)
  if not batch:break
  rows.extend(x for x in batch if x[0]<end);nxt=batch[-1][0]+step
  if nxt<=since:break
  since=nxt
  if since<end:time.sleep(ex.rateLimit/1000)
 d=pd.DataFrame(rows,columns=['timestamp','open','high','low','close','volume']).drop_duplicates('timestamp').sort_values('timestamp');d.timestamp=pd.to_datetime(d.timestamp,unit='ms',utc=True);d=d[(d.timestamp>=WINDOW_START)&(d.timestamp<CUTOFF)].reset_index(drop=True);DATA.mkdir(parents=True,exist_ok=True);d.to_parquet(p,index=False);return d

def pull_funding(ex,sym,asset):
 p=DATA/f'{asset}_funding.parquet'
 if p.exists():f=pd.read_parquet(p);f.timestamp=pd.to_datetime(f.timestamp,utc=True)
 else:
  rows=[];since=int(WINDOW_START.timestamp()*1000);end=int(CUTOFF.timestamp()*1000)
  while since<end:
   batch=ex.fetch_funding_rate_history(sym,since=since,limit=1000)
   if not batch:break
   rows.extend(batch);nxt=int(batch[-1]['timestamp'])+1
   if nxt<=since:break
   since=nxt
  f=pd.DataFrame([{'timestamp':pd.to_datetime(x['timestamp'],unit='ms',utc=True),'funding_rate':float(x['fundingRate'])} for x in rows if x.get('timestamp') and x.get('fundingRate') is not None]);f=f.drop_duplicates('timestamp').sort_values('timestamp');DATA.mkdir(parents=True,exist_ok=True);f.to_parquet(p,index=False)
 return {pd.Timestamp(r.timestamp):float(r.funding_rate) for r in f.itertuples() if WINDOW_START<=pd.Timestamp(r.timestamp)<CUTOFF}

def empty_daily(ts,capital):
 idx=pd.DatetimeIndex(pd.to_datetime(ts,utc=True)).normalize().unique();return pd.Series(float(capital),index=idx,dtype=float)

def summarize(run,dates,capital):
 eq=pd.Series(run.get('equity_daily',{}),dtype=float)
 if len(eq):eq.index=pd.to_datetime(eq.index,utc=True)
 else:eq=empty_daily(dates,capital)
 m=compute_monthly_return_metrics_from_equity(eq);daily_returns=eq.pct_change().dropna();risk=compute_metrics(daily_returns) if len(daily_returns)>=2 else {}
 return {'net_return_pct':run.get('net_return_pct'),'compound_monthly_pct':m['compound_monthly_return_pct'],'median_monthly_pct':m['median_monthly_return_pct'],'best_month':m['best_month'],'worst_month':m['worst_month'],'profitable_months_pct':m['profitable_months_pct'],'monthly_history':m['monthly_returns_history'],'max_drawdown_pct':risk.get('max_drawdown_pct'),'sharpe':risk.get('sharpe'),'sortino':risk.get('sortino'),'calmar':risk.get('calmar'),'cycles':run.get('cycles_total'),'fees_usdt':run.get('total_fees_usdt'),'slippage_usdt':run.get('slippage_usdt'),'funding_usdt':run.get('net_funding_usdt'),'exposure_pct':run.get('exposure_time_pct'),'avg_notional_usdt':run.get('avg_notional_usdt'),'avg_effective_leverage':run.get('effective_leverage_avg'),'equity_daily':eq}

def main():
 ex=ccxt.binanceusdm({'enableRateLimit':True});markets=ex.load_markets();allres=[]
 for asset in ASSETS:
  sym=f'{asset}/USDT:USDT'
  if sym not in markets:allres.append({'asset':asset,'status':'MARKET_UNAVAILABLE'});continue
  try:d=pull(ex,sym,'15m');h=pull(ex,sym,'4h');fund=pull_funding(ex,sym,asset)
  except Exception as e:allres.append({'asset':asset,'status':'DATA_ERROR','error':f'{type(e).__name__}: {e}'});continue
  d=d[(d.timestamp>=WINDOW_START)&(d.timestamp<CUTOFF)].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True);h=h[(h.timestamp>=WINDOW_START-pd.Timedelta(days=40))&(h.timestamp<CUTOFF)].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
  if len(d)<15000 or len(h)<200:allres.append({'asset':asset,'status':'INSUFFICIENT_DATA','bars15m':len(d),'bars4h':len(h)});continue
  market=markets[sym];lot=float(market.get('precision',{}).get('amount') or market.get('limits',{}).get('amount',{}).get('min') or .001);minq=float(market.get('limits',{}).get('amount',{}).get('min') or lot);mincost=float(market.get('limits',{}).get('cost',{}).get('min') or 5.0)
  cfgs={lev:GridBacktestConfig(capital_usdt=500,leverage=lev,range_atr_mult=6,step_atr_mult=1,min_step_pct=.35,max_levels=20,stop_mode='atr_2.0',progressive_cooldown=True,cooldown_bars=4,dynamic_levels=True,dynamic_cap_levels=8,margin_reserve_pct=.10,min_econ_notional_usdt=15,contract_size=lot,min_contracts=max(1.0,minq/lot),min_order_notional_usdt=mincost, maker_fee=.0002,taker_fee=.0006,slippage=.0001,enforce_risk_limits=True,post_only_init='strict_post_only') for lev in LEVS}
  # CCXT timestamps bars at OPEN; the signal aligner expects the HTF CLOSE.
  h=h.copy();h['timestamp']=h.timestamp+pd.Timedelta(hours=4)
  sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240));atr=talib.ATR(d.high.to_numpy(float),d.low.to_numpy(float),d.close.to_numpy(float),14)/d.close.to_numpy(float);p80=pd.Series(atr).rolling(96,min_periods=48).quantile(.8).shift(1);sigp=np.where(atr>p80.to_numpy(),'STANDBY',np.asarray(sig));sigp=pd.Series(sigp).shift(1).fillna('STANDBY').tolist();split=max(4000,len(d)//2);split=min(split,len(d)-4000);trd=d.iloc[:split].reset_index(drop=True);ted=d.iloc[max(0,split-200):].reset_index(drop=True);trainfund={t:v for t,v in fund.items() if t<trd.timestamp.iloc[-1]};testfund={t:v for t,v in fund.items() if ted.timestamp.iloc[0]<=t<CUTOFF};train_results=[];test_results=[]
  for lev,cfg in cfgs.items():
   for mech,ss in [('CAP8',sig),('ATR_P80',sigp)]:
    tr=run_grid_v2(trd,ss[:split],trainfund,cfg,eval_start_idx=200,name=f'{asset}_{mech}_{lev}_train');tsum=summarize(tr,trd.timestamp,500);train_results.append({'asset':asset,'mechanism':mech,'nominal_leverage':lev,**{k:v for k,v in tsum.items() if k!='equity_daily'}})
    ss_test=(sig if mech=='CAP8' else sigp)[split-200:];te=run_grid_v2(ted,ss_test,testfund,cfg,eval_start_idx=200,name=f'{asset}_{mech}_{lev}_test');esum=summarize(te,ted.timestamp.iloc[200:],500);test_results.append({'asset':asset,'mechanism':mech,'nominal_leverage':lev,**{k:v for k,v in esum.items() if k!='equity_daily'}})
  # Training-only config choice. Highest canonical compound monthly return; ties prefer lower leverage, then CAP8.
  eligible=[r for r in train_results if r['asset']==asset and r['compound_monthly_pct'] is not None];choice=sorted(eligible,key=lambda x:(x['compound_monthly_pct'],-x['nominal_leverage'],x['mechanism']=='CAP8'),reverse=True)[0] if eligible else None
  selected=[r for r in test_results if choice and r['mechanism']==choice['mechanism'] and r['nominal_leverage']==choice['nominal_leverage']]
  # Cash and one-way buy/hold test benchmarks, 1x notional, two taker+slippage sides and funding proxy.
  close=d.set_index('timestamp').close.astype(float).resample('1D').last().dropna();bh=close.pct_change().fillna(0.0);fd=pd.Series(0.0,index=bh.index)
  for ts,rate in fund.items():
   day=pd.Timestamp(ts).normalize()
   if day in fd.index:fd.loc[day]+=rate
  bh=bh-fd;bh.iloc[0]-=2*(.0006+.0001);bh_test=bh.loc[bh.index>=pd.Timestamp(d.timestamp.iloc[split]).normalize()];bhm=compute_monthly_return_metrics(bh_test)
  quality_dt=d.timestamp.diff().dt.total_seconds().dropna();quality={'rows':len(d),'gaps':int(np.maximum(0,np.round(quality_dt/900)-1).sum()),'duplicates':int(d.timestamp.duplicated().sum()),'nan_ohlcv':int(d[['open','high','low','close','volume']].isna().sum().sum())}
  allres.append({'asset':asset,'status':'OK','data_quality':quality,'start':str(d.timestamp.iloc[0]),'end':str(d.timestamp.iloc[-1]),'train_end':str(d.timestamp.iloc[split]),'test_start':str(d.timestamp.iloc[split]),'market_lot_step':lot,'min_order_qty':minq,'min_order_notional':mincost,'train_selected':choice,'selected_test':selected,'buy_hold_test':{'compound_monthly_pct':bhm['compound_monthly_return_pct'],'median_monthly_pct':bhm['median_monthly_return_pct'],'best_month':bhm['best_month'],'worst_month':bhm['worst_month'],'profitable_months_pct':bhm['profitable_months_pct'],'monthly_history':bhm['monthly_returns_history']},'cash_test':{'compound_monthly_pct':0.0,'exposure_pct':0.0},'all_train_runs':train_results,'all_test_runs':test_results})
 out={'status':'HISTORICAL_EXPLORATORY_WALK_FORWARD','cutoff_exclusive':str(CUTOFF),'window_days':365,'preregistration':'research/quant_lab/phase11/q12_specialized_grid_preregister.json','timeframe':'15m only: engine uses bar-specific timing assumptions; other requested timeframes not inferred','capital_usdt':500,'fee_model':{'maker':.0002,'taker':.0006,'slippage':.0001},'assets':allres,'limitations':['Historical data overlaps prior research for major assets.','Grid simulator remains OHLCV and is not Paper Runner v15 parity.','Control lot sizes/minimums are taken from CCXT Binance market metadata.','Buy-and-hold funding is a daily proxy; grid engine charges funding at recorded settlement timestamps.','One 50/50 fold is exploratory; no independent confirmation.','Risk matchedness is reported via realized effective leverage, not assumed from nominal leverage.']}
 OUT.write_text(json.dumps(out,indent=2,default=str),encoding='utf-8');print(json.dumps({'out':str(OUT),'assets_ok':sum(a.get('status')=='OK' for a in allres),'assets_total':len(allres),'runs':sum(len(a.get('all_test_runs',[]))+len(a.get('all_train_runs',[])) for a in allres)}))
if __name__=='__main__':main()
