import pandas as pd, numpy as np, re, requests
env = open('/home/user/heatmap_playground/.env.local').read()
url = re.search(r'NEXT_PUBLIC_SUPABASE_URL=(\S+)', env).group(1); key = re.search(r'NEXT_PUBLIC_SUPABASE_ANON_KEY=(\S+)', env).group(1)
meta = pd.DataFrame(requests.get(f"{url}/rest/v1/ticker_meta?select=symbol,name,grp", headers={"apikey":key,"Authorization":f"Bearer {key}"}, verify='/root/.ccr/ca-bundle.crt').json())
meta = meta[meta.grp=='theme'].set_index('symbol')
agg = pd.read_pickle('f13_agg.pkl'); px = pd.read_pickle('panels.pkl')['px']
pers = list(agg.keys()); pdts = [pd.to_datetime(p, format='%d-%b-%Y') for p in pers]
tot = {p: g.groupby('CUSIP').agg(sh=('sh','sum'), val=('val','sum'), n=('CIK','nunique')).join(nm) for p,(g,nm) in agg.items()}
STOP = {'INC','CORP','CORPORATION','CO','LTD','PLC','THE','HOLDINGS','GROUP','SA','NV','AG','SE','COMPANY','LIMITED','INCORPORATED','ADR','CLASS','A','COM','TECHNOLOGIES','TECHNOLOGY','&','OF'}
def toks(s): return [t for t in re.sub(r'[^A-Z0-9 ]',' ',str(s).upper()).split() if t not in STOP]
last = tot[pers[-1]]; last['tk'] = last.name.map(toks)
rows=[]
for s, r in meta.iterrows():
    t = toks(r['name'])
    if not t: rows.append((s,None)); continue
    cand = last[last.tk.map(lambda x: len(x)>0 and x[0]==t[0] and (len(t)<2 or len(x)<2 or x[1][:4]==t[1][:4] or True))]
    cand = cand[cand.sh>0].copy()
    if cand.empty: rows.append((s,None)); continue
    d = pdts[-1]; p0 = px[s].loc[:d].dropna().iloc[-1] if s in px else np.nan
    cand['imp'] = cand.val/cand.sh; cand['ratio'] = cand.imp/p0
    cand['err'] = (np.log(cand.ratio)).abs()
    ok = cand[cand.err < 0.05]
    best = (ok if len(ok) else cand).sort_values('val', ascending=False).iloc[0]
    rows.append((s, best.name, best['name'], best['cls'], round(best.ratio,3), int(best.n), len(ok)>0))
m = pd.DataFrame([(r+(None,)*7)[:7] for r in rows], columns=['symbol','cusip','issuer','cls','px_ratio','holders','price_ok']).set_index('symbol')
print(m[m.price_ok!=True].to_string()); print('price-verified', (m.price_ok==True).sum(), '/', len(m))
m.to_pickle('cusip_map.pkl'); pd.to_pickle(tot,'f13_tot.pkl')
