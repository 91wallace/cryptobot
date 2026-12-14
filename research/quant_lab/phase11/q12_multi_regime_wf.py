"""One-fold, four-action walk-forward selector for the experimental Grid motor."""
from __future__ import annotations
import json, time, sys
from dataclasses import replace
from pathlib import Path
import ccxt, numpy as np, pandas as pd, talib
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'backtests'/'grid_expert'))
from engine import GridBacktestConfig,align_htf_signal_to_ltf,compute_ema_direction_v2,run_grid_v2
from tools.metrics import compute_monthly_return_metrics
CUTOFF=pd.Timestamp('2025-05-30',tz='UTC');DATA=ROOT/'research'/'quant_lab'/'datasets'/'q12_multi_regime';OUT=ROOT/'research'/'quant_lab'/'artifacts'/'q12_multi_regime_wf.json';ASSETS=('BTC','ETH','SOL','BNB')

def fetch15(asset):
 p=DATA/f'{asset}_15m.parquet'
 if p.exists():
  d=pd.read_parquet(p);d.timestamp=pd.to_datetime(d.timestamp,utc=True);return d
 ex=ccxt.binanceusdm({'enableRateLimit':True});symbol=f'{asset}/USDT:USDT';ex.load_markets();end=int(CUTOFF.timestamp()*1000);step=900000;since=end-240*86400000;rows=[]
 while since<end:
  batch=ex.fetch_ohlcv(symbol,'15m',since=since,limit=1000)
  if not batch:break
  rows.extend(x for x in batch if x[0]<end);nxt=batch[-1][0]+step
  if nxt<=since:break
  since=nxt
  if since<end:time.sleep(ex.rateLimit/1000)
 d=pd.DataFrame(rows,columns=['timestamp','open','high','low','close','volume']).drop_duplicates('timestamp').sort_values('timestamp');d.timestamp=pd.to_datetime(d.timestamp,unit='ms',utc=True);d=d[d.timestamp<CUTOFF].reset_index(drop=True);DATA.mkdir(parents=True,exist_ok=True);d.to_parquet(p,index=False);return d

def get4h(asset):
 p=ROOT/'research'/'quant_lab'/'datasets'/f'binanceusdm_perp_{asset}_4h.parquet';d=pd.read_parquet(p);d.timestamp=pd.to_datetime(d.timestamp,utc=True);return d[d.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)

def features(d):
 c=d.close.astype(float);lr=np.log(c).diff();atr=pd.Series(talib.ATR(d.high.to_numpy(float),d.low.to_numpy(float),c.to_numpy(float),14)/c.to_numpy(float));rv=lr.rolling(96,min_periods=48).std()*np.sqrt(96);adx=pd.Series(talib.ADX(d.high.to_numpy(float),d.low.to_numpy(float),c.to_numpy(float),14));slope=pd.Series(talib.LINEARREG_SLOPE(np.log(c).to_numpy(float),96));eff=np.log(c/c.shift(96)).abs()/lr.abs().rolling(96,min_periods=48).sum();vol=d.volume.astype(float)/(d.volume.astype(float).rolling(96,min_periods=48).median().shift(1));q80=atr.rolling(96,min_periods=48).quantile(.8).shift(1)
 return pd.DataFrame({'atr_rel':atr,'rv96':rv,'adx':adx,'slope96':slope,'eff96':eff,'relvol':vol,'atr_q80':q80})

def regime_labels(f, train_end):
 a=f.atr_rel.iloc[:train_end];p50=float(a.quantile(.50));p80=float(a.quantile(.80));labels=[]
 for row in f.itertuples():
  if not np.isfinite(row.atr_rel):labels.append('RANGE');continue
  if row.atr_rel>p80 and np.isfinite(row.relvol) and row.relvol>1.5:labels.append('SHOCK')
  elif row.adx>=25 and row.eff96>=.35:labels.append('TREND')
  elif row.atr_rel>p50:labels.append('HIGH_VOL')
  else:labels.append('RANGE')
 return labels,{'atr_train_p50':p50,'atr_train_p80':p80}

def equity_daily(r, timestamps=None):
 s=pd.Series(r.get('equity_daily',{}),dtype=float)
 if len(s):s.index=pd.to_datetime(s.index,utc=True)
 elif timestamps is not None and len(timestamps):
  idx=pd.DatetimeIndex(pd.to_datetime(timestamps,utc=True)).normalize().unique()
  s=pd.Series(float(r.get('capital_initial',500.0)),index=idx,dtype=float)
 return s

def main():
 DATA.mkdir(parents=True,exist_ok=True);allres=[]
 base=GridBacktestConfig(capital_usdt=100,leverage=3,range_atr_mult=6,step_atr_mult=1,min_step_pct=.35,max_levels=20,stop_mode='atr_2.0',progressive_cooldown=True,cooldown_bars=4,dynamic_levels=True,dynamic_cap_levels=8,margin_reserve_pct=.10,min_econ_notional_usdt=15,contract_size=.1,min_contracts=1,min_order_notional_usdt=15,enforce_risk_limits=True,post_only_init='strict_post_only')
 for asset in ASSETS:
  try:d=fetch15(asset);h=get4h(asset)
  except Exception as e:allres.append({'asset':asset,'status':'DATA_UNAVAILABLE','error':f'{type(e).__name__}: {e}'});continue
  d=d[d.timestamp<CUTOFF].drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
  dt=d.timestamp.diff().dt.total_seconds().dropna();quality={'duplicates':int(d.timestamp.duplicated().sum()),'missing_15m_bars':int(np.maximum(0,np.round(dt/900)-1).sum()),'missing_ohlcv':int(d[['open','high','low','close','volume']].isna().sum().sum())}
  if len(d)<10000 or len(h)<200:allres.append({'asset':asset,'status':'INSUFFICIENT_HISTORY','bars15m':len(d),'bars4h':len(h)});continue
  contract_specs={'BTC':(.001,1.0,100.0),'ETH':(.001,1.0,20.0),'BNB':(.01,1.0,5.0),'SOL':(.1,1.0,5.0)}
  contract_size,min_contracts,min_notional=contract_specs[asset]
  cfgbase=replace(base,capital_usdt=500.0,contract_size=contract_size,min_contracts=min_contracts,min_order_notional_usdt=min_notional)
  f=features(d);split=max(4000,len(d)//2);split=min(split,len(d)-4000);labels,cutoffs=regime_labels(f,split);base_sig=align_htf_signal_to_ltf(d,compute_ema_direction_v2(h,period=200,min_dist_pct=.003,min_slope_pct=.0005,slope_lookback=3,confirm_bars=2,hysteresis_exit_dist_pct=None,tf_minutes=240));p80sig=np.where(f.atr_rel.to_numpy()>f.atr_q80.to_numpy(), 'STANDBY',np.array(base_sig)).tolist();cash=['STANDBY']*len(d);train_d=d.iloc[:split].reset_index(drop=True);fund={}
  fp=ROOT/'research'/'quant_lab'/'datasets'/f'binanceusdm_funding_{asset}_8h.parquet'
  if fp.exists():
   fd=pd.read_parquet(fp);fd.timestamp=pd.to_datetime(fd.timestamp,utc=True);fc=next((x for x in fd if 'fund' in x.lower() or 'rate' in x.lower()),None)
   if fc:fund={pd.Timestamp(x.timestamp):float(getattr(x,fc)) for x in fd.itertuples() if pd.Timestamp(x.timestamp)<CUTOFF}
  trainfund={t:v for t,v in fund.items() if t<train_d.timestamp.iloc[-1]}
  # REDUCED_EXPOSURE_0.5 scales newly opened grids identically in training, controls and composite.
  actions={'CAP8':(cfgbase,base_sig[:split],None),'ATR_P80_SUSPEND':(cfgbase,p80sig[:split],None),'REDUCED_EXPOSURE_0.5':(cfgbase,base_sig[:split],[.5]*len(train_d)),'CASH':(cfgbase,cash[:split],None)}
  training={};daily_regime=pd.Series(labels[:split],index=pd.to_datetime(train_d.timestamp,utc=True)).resample('1D').last()
  for action,(cfg,sig,sc) in actions.items():
   r=run_grid_v2(train_d,sig,trainfund,cfg,eval_start_idx=200,name=f'{asset}_train_{action}',exposure_scale_series=sc);eq=equity_daily(r,train_d.timestamp);rets=eq.pct_change();byreg={}
   for state in ('SHOCK','TREND','HIGH_VOL','RANGE'):
    dates=daily_regime[daily_regime==state].index;v=rets.reindex(dates).dropna();byreg[state]=float(v.mean()) if len(v) else 0.0
   training[action]=byreg
  mapping={state:max(actions,key=lambda a:training[a][state]) for state in ('SHOCK','TREND','HIGH_VOL','RANGE')}
  # Freeze train-learned mapping for subsequent rows; state and signal are causal.
  dynsig=[];scale=[]
  for i,state in enumerate(labels):
   action='CAP8' if i<split else mapping[state]
   if action=='CASH':dynsig.append('STANDBY');scale.append(0.0)
   elif action=='ATR_P80_SUSPEND':dynsig.append(p80sig[i]);scale.append(1.0)
   elif action=='REDUCED_EXPOSURE_0.5':dynsig.append(base_sig[i]);scale.append(.5)
   else:dynsig.append(base_sig[i]);scale.append(1.0)
  # Frozen controls over the common full period.
  controls=[]
  for action,cfg,sig,sc in [('CAP8',cfgbase,base_sig,None),('ATR_P80_SUSPEND',cfgbase,p80sig,None),('REDUCED_EXPOSURE_0.5',cfgbase,base_sig,[.5]*len(d)),('CASH',cfgbase,cash,None)]:
   r=run_grid_v2(d,sig,fund,cfg,eval_start_idx=200,name=f'{asset}_{action}',exposure_scale_series=sc);eq=equity_daily(r,d.timestamp);m=compute_monthly_return_metrics(eq.pct_change().dropna());testrets=eq.pct_change().loc[eq.index>=pd.Timestamp(d.timestamp.iloc[split])];tm=compute_monthly_return_metrics(testrets.dropna())
   controls.append({'action':action,'full_compound_monthly_pct':m['compound_monthly_return_pct'],'test_compound_monthly_pct':tm['compound_monthly_return_pct'],'test_monthly_history':tm['monthly_returns_history'],'max_drawdown_pct':r['max_drawdown_pct'],'sharpe':r['sharpe'],'cycles_total':r['cycles_total'],'cycles_per_observed_month':round(r['cycles_total']/max(1,m['months_count']),3),'exposure_pct':r['exposure_time_pct'],'avg_notional_usdt':r.get('avg_notional_usdt'),'avg_effective_leverage':r.get('effective_leverage_avg'),'fees_usdt':r['total_fees_usdt'],'funding_usdt':r['net_funding_usdt'],'net_return_pct':r['net_return_pct']})
  dyn=run_grid_v2(d,dynsig,fund,cfgbase,eval_start_idx=200,name=f'{asset}_WF_MULTI_REGIME',exposure_scale_series=scale);eq=equity_daily(dyn,d.timestamp);dm=compute_monthly_return_metrics(eq.pct_change().dropna());testrets=eq.pct_change().loc[eq.index>=pd.Timestamp(d.timestamp.iloc[split])];tm=compute_monthly_return_metrics(testrets.dropna())
  controls.append({'action':'WF_MULTI_REGIME','train_learned_mapping':mapping,'train_state_action_mean_daily_returns':training,'full_compound_monthly_pct':dm['compound_monthly_return_pct'],'test_compound_monthly_pct':tm['compound_monthly_return_pct'],'test_monthly_history':tm['monthly_returns_history'],'max_drawdown_pct':dyn['max_drawdown_pct'],'sharpe':dyn['sharpe'],'cycles_total':dyn['cycles_total'],'cycles_per_observed_month':round(dyn['cycles_total']/max(1,dm['months_count']),3),'exposure_pct':dyn['exposure_time_pct'],'avg_notional_usdt':dyn.get('avg_notional_usdt'),'avg_effective_leverage':dyn.get('effective_leverage_avg'),'fees_usdt':dyn['total_fees_usdt'],'funding_usdt':dyn['net_funding_usdt'],'net_return_pct':dyn['net_return_pct']})
  # 1x long buy-and-hold benchmark, one entry and exit charge; funding proxy applied daily.
  c=d.set_index('timestamp').close.astype(float);daily_close=c.resample('1D').last().dropna();bh=daily_close.pct_change().fillna(0.0)
  funding_daily=pd.Series(0.0,index=bh.index)
  for ts,rate in fund.items():
   day=pd.Timestamp(ts).normalize()
   if day in funding_daily.index:funding_daily.loc[day]+=float(rate)
  bh=bh-funding_daily;bh.iloc[0]-=2*(cfgbase.taker_fee+cfgbase.slippage)
  bhm=compute_monthly_return_metrics(bh);bheq=(1+bh).cumprod();bhdd=float((bheq/bheq.cummax()-1).min()*100)
  bhtest=bh.loc[bh.index>=pd.Timestamp(d.timestamp.iloc[split]).normalize()];bhtm=compute_monthly_return_metrics(bhtest)
  controls.append({'action':'BUY_AND_HOLD_1X_PERP','full_compound_monthly_pct':bhm['compound_monthly_return_pct'],'test_compound_monthly_pct':bhtm['compound_monthly_return_pct'],'test_monthly_history':bhtm['monthly_returns_history'],'max_drawdown_pct':bhdd,'sharpe':float(bh.mean()/bh.std()*np.sqrt(365)) if bh.std()>0 else 0.0,'cycles_total':1,'cycles_per_observed_month':round(1/max(1,bhm['months_count']),3),'exposure_pct':100.0,'avg_notional_usdt':cfgbase.capital_usdt,'avg_effective_leverage':1.0,'fees_usdt':round(cfgbase.capital_usdt*2*(cfgbase.taker_fee+cfgbase.slippage),6),'funding_usdt':round(float(-funding_daily.sum()*cfgbase.capital_usdt),6),'net_return_pct':round(float(((1+bh).prod()-1)*100),4),'benchmark_note':'Daily close buy/hold proxy; funding fraction deducted; 1.4bp each side based on base taker fee plus configured slippage.'})
  allres.append({'asset':asset,'status':'OK','bars':len(d),'data_quality':quality,'start':str(d.timestamp.iloc[0]),'end':str(d.timestamp.iloc[-1]),'train_end':str(d.timestamp.iloc[split]),'test_start':str(d.timestamp.iloc[split]),'regime_cutoffs_train_only':cutoffs,'state_counts_test':pd.Series(labels[split:]).value_counts().to_dict(),'training_action_means':training,'selected_action_by_state':mapping,'results':controls})
 out={'status':'HISTORICAL_EXPLORATORY_WALK_FORWARD','cutoff_exclusive':str(CUTOFF),'preregistration':'research/quant_lab/phase11/q12_multi_regime_preregister.json','classifier':'ATR14/close train-only p50/p80, ATR shock + relvol>1.5, or ADX14>=25 and ER96>=0.35; other states split by train p50','transition':'Signal standby drains inventory naturally; scale applies to newly opened grids; funding and fees remain historical/base','assets':allres,'limitations':['OHLCV engine not Paper Runner v15 equivalence; candle touch fills only.','Walk-forward training chooses among four actions on one chronological training split; only subsequent half is test.','No L2 queue, spread time series or partial fill model; no prospective confirmation.','1m/5m not suitable for grid execution conclusions.']}
 OUT.write_text(json.dumps(out,indent=2,default=str),encoding='utf-8');print(json.dumps({'output':str(OUT),'assets_ok':sum(x.get('status')=='OK' for x in allres),'assets_total':len(allres)}))
if __name__=='__main__':main()
