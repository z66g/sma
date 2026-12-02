import yfinance as yf, pandas as pd, warnings; warnings.filterwarnings('ignore')
syms = sorted(pd.read_pickle('flow.pkl').query("grp=='theme'").symbol.unique())
parts=[]
for i in range(0,len(syms),20):
    ch=syms[i:i+20]
    df=yf.download(ch, period="729d", interval="60m", auto_adjust=False, group_by="ticker", progress=False, threads=False, prepost=False)
    for s in ch:
        try: x=df[s].dropna(subset=['Close']).copy()
        except KeyError: continue
        x['symbol']=s; parts.append(x.reset_index().rename(columns={'Datetime':'ts','index':'ts'}))
h=pd.concat(parts); h.to_pickle('hourly.pkl'); print(len(h), h.symbol.nunique(), h.ts.min(), h.ts.max()); print(h.groupby('symbol').size().describe()[['min','50%','max']])
d=yf.download(syms, period="3y", interval="1d", auto_adjust=False, group_by="ticker", progress=False, threads=False)
op=pd.DataFrame({s:d[s]['Open'] for s in syms if s in d.columns.get_level_values(0)}); op.to_pickle('open.pkl'); print(op.shape)
