"""Train-block descriptive features for the frozen Q12 multi-asset replication."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[3]
DATA=ROOT/"research/quant_lab/datasets/q12_specialized"
OUT=ROOT/"research/quant_lab/artifacts/q12_specialized_asset_characteristics.json"
CUT=pd.Timestamp("2025-05-30",tz="UTC")
assets=("BTC","ETH","SOL","BNB","XRP","ADA","AVAX","LINK","DOGE")
rows=[]
for asset in assets:
 d=pd.read_parquet(DATA/f"{asset}_15m.parquet");d.timestamp=pd.to_datetime(d.timestamp,utc=True);d=d[(d.timestamp>=CUT-pd.Timedelta(days=365))&(d.timestamp<CUT)].sort_values("timestamp").reset_index(drop=True);split=len(d)//2;tr=d.iloc[:split];r=np.log(tr.close.astype(float)).diff().dropna();sg=np.sign(r);nz=sg[sg!=0]; flips=int((nz.to_numpy()[1:]!=nz.to_numpy()[:-1]).sum()) if len(nz)>1 else 0
 dollar=tr.close.astype(float)*tr.volume.astype(float);eff=abs(float(np.log(tr.close.iloc[-1]/tr.close.iloc[0])))/float(abs(r).sum()) if abs(r).sum()>0 else None
 f=pd.read_parquet(DATA/f"{asset}_funding.parquet");f.timestamp=pd.to_datetime(f.timestamp,utc=True);f=f[(f.timestamp>=tr.timestamp.iloc[0])&(f.timestamp<tr.timestamp.iloc[-1])]; fr=pd.to_numeric(f.funding_rate,errors="coerce").dropna()
 rows.append({"asset":asset,"train_start":str(tr.timestamp.iloc[0]),"train_end":str(tr.timestamp.iloc[-1]),"bars_15m":len(tr),"realized_vol_annualized_pct":round(float(r.std(ddof=1)*np.sqrt(365*96)*100),3),"median_abs_return_bps":round(float(r.abs().median()*1e4),3),"median_dollar_turnover_per_15m_usdt":round(float(dollar.median()),2),"mean_dollar_turnover_per_15m_usdt":round(float(dollar.mean()),2),"directional_efficiency_0_1":round(eff,5) if eff is not None else None,"sign_reversal_rate_pct":round(flips/max(1,len(nz)-1)*100,3),"mean_funding_per_8h_pct":round(float(fr.mean()*100),6) if len(fr) else None,"funding_observations":int(len(fr))})
OUT.write_text(json.dumps({"status":"TRAIN_BLOCK_DESCRIPTIVE_ONLY","cutoff_exclusive":"2025-05-30T00:00:00Z","assets":rows,"limitations":["Dollar turnover is an OHLCV liquidity proxy, not order-book depth or executable capacity.","Features are descriptive and were not used to select or retune configurations."]},indent=2),encoding="utf-8")
print(OUT)
for x in rows: print(x)
