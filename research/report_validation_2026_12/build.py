import json, glob, re, os, pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
R='/home/user/sma/reports'
rows=[]
for f in sorted(glob.glob(f'{R}/20*/*_20*.json')):
    b=os.path.basename(f)
    m=re.match(r'^([A-Z.\-]+)_(\d{4}-\d{2}-\d{2})\.json$', b)
    if not m: continue
    try: d=json.load(open(f))
    except Exception: continue
    g=lambda *k: (lambda x: x)(__import__('functools').reduce(lambda a,kk: a.get(kk) if isinstance(a,dict) else None, k, d))
    sc=d.get('scenarios') or {}
    rows.append(dict(ticker=d.get('ticker') or m.group(1), date=d.get('date') or m.group(2), schema=d.get('schema') or 2, is_index=bool(d.get('is_index')), price=d.get('price'),
        pA=sc.get('A_bullish'), pB=sc.get('B_neutral'), pC=sc.get('C_bearish'), raw=sc.get('raw_score'), macro=d.get('macro_env'),
        patterns='|'.join(map(str, d.get('patterns') or [])),
        l1=g('l1','signal'), l1s=g('l1','scenario'), l1div=g('l1','divergence'), dp=g('l1','dp_pct'), iar=g('l1','iar'), dtot=g('l1','delta_total'), dinst=g('l1','delta_inst'), l1score=g('l1','score'), obv_src=g('l1','obv_source'),
        l2=g('l2','signal'), l2case=g('l2','case'), sp=g('l2','short_pct_latest'), sz=g('l2','anomaly_z'), ctb=g('l2','ctb_fee'), l2score=g('l2','score'),
        l3=g('l3','signal'), l3s=g('l3','scenario'), mp=g('l3','max_pain'), expiry=g('l3','expiry'), dte=g('l3','dte'), flip=g('l3','flip_zone'), gex=g('l3','net_gex'), pcoi=g('l3','pc_oi'), pcvol=g('l3','pc_vol'), l3score=g('l3','score'), cwall=g('l3','call_wall'), pwall=g('l3','put_wall'), em=g('l3','expected_move_pct'),
        l4=g('l4','signal'), l4s=g('l4','scenario'), ma=g('l4','ma_alignment'), res=g('l4','immediate_resistance'), sup=g('l4','immediate_support'), bbw=g('l4','bb_width_pct'), l4score=g('l4','score'),
        p3dir=g('phase','p3_direction'), p3hi=g('phase','p3_target_hi'), p3lo=g('phase','p3_target_lo'), p3date=g('phase','p3_date'), regime=g('phase','regime','state') if isinstance(g('phase','regime'),dict) else None,
        q=g('quality','score')))
D=pd.DataFrame(rows).drop_duplicates(['ticker','date'],keep='last'); D['date']=pd.to_datetime(D.date)
print(len(D), D.date.min().date(), D.date.max().date(), 'tickers', D.ticker.nunique(), 'schema', D.schema.value_counts().to_dict(), 'index', D.is_index.sum())
print(D.groupby('ticker').size().sort_values(ascending=False).to_dict())
import yfinance as yf
tk=sorted(D.ticker.unique())+['SPY']
px=yf.download(sorted(set(tk)), start='2026-01-01', interval='1d', auto_adjust=False, group_by='ticker', progress=False, threads=False)
O=pd.DataFrame({t:px[t]['Open'] for t in set(tk) if t in px.columns.get_level_values(0)}); C=pd.DataFrame({t:px[t]['Close'] for t in O}); H=pd.DataFrame({t:px[t]['High'] for t in O}); L=pd.DataFrame({t:px[t]['Low'] for t in O})
pd.to_pickle(dict(D=D,O=O,C=C,H=H,L=L),'rv.pkl'); print('px', C.shape, C.index.max().date(), 'missing', [t for t in tk if t not in C or C[t].notna().sum()<50])
for c in ['l1','l2','l3','l4','l1s','l2case','l3s','l4s','p3dir','l1div','macro','regime']: print(c, D[c].value_counts(dropna=False).head(9).to_dict())
print(D.patterns.str.split('|').explode().value_counts().head(10).to_dict())
