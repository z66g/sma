import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
df = pd.read_pickle('flow.pkl'); df = df[df.grp=='theme'].copy()
df['trade_date']=pd.to_datetime(df.trade_date)
num=['close','dollar_volume','adv20_usd','clv_flow_usd','dp_pct','dp_ratio20','short_pct','short_z20','flow5_adv','smart_score']
df[num]=df[num].apply(pd.to_numeric, errors='coerce')
px = df.pivot(index='trade_date', columns='symbol', values='close').sort_index()
P = lambda c: df.pivot(index='trade_date', columns='symbol', values=c).sort_index()
score, flow5, dpr, shz, dpp, shp = P('smart_score'), P('flow5_adv'), P('dp_ratio20'), P('short_z20'), P('dp_pct'), P('short_pct')
clv1 = P('clv_flow_usd')/P('adv20_usd')
r1 = px.pct_change(); r5 = px.pct_change(5); r20 = px.pct_change(20)
print('days',len(px),'syms',px.shape[1], 'coverage/day', px.notna().sum(1).describe()[['min','50%','max']].tolist())
print('abs r1 > 40%:', (r1.abs()>0.4).sum().sum())

def fwd(h, lag=1):
    f = px.shift(-(lag+h))/px.shift(-lag)-1
    f = f.clip(-0.6,1.5)
    return f.sub(f.mean(1), axis=0)

def xs_resid(y, x):
    out = pd.DataFrame(index=y.index, columns=y.columns, dtype=float)
    for d in y.index:
        a, b = y.loc[d], x.loc[d]; m = a.notna() & b.notna()
        if m.sum() < 30: continue
        bb = b[m]-b[m].mean(); beta = (bb*(a[m]-a[m].mean())).sum()/(bb**2).sum()
        out.loc[d, m[m].index] = (a[m]-a[m].mean()) - beta*bb
    return out

def nw_t(x, lag):
    x = x.dropna().values; n=len(x); mu=x.mean(); e=x-mu
    v = (e**2).sum()/n
    for k in range(1, lag+1):
        v += 2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan

def evaluate(sig, name, hs=(1,5,10,20), lag=1):
    res=[]
    for h in hs:
        f = fwd(h, lag)
        ic = sig.rank(axis=1).corrwith(f.rank(axis=1), axis=1)
        # quintile spread
        q = sig.rank(axis=1, pct=True)
        top = f[q>0.8].mean(1); bot = f[q<=0.2].mean(1); sp = (top-bot)
        res.append((h, ic.mean(), nw_t(ic, h), sp.mean()*1e4, nw_t(sp, h), top.mean()*1e4, bot.mean()*1e4))
    print(f"\n{name}  (lag={lag})\n  h   IC     t(IC)  Q5-Q1bp  t     topbp  botbp")
    for r in res: print(f"  {r[0]:<3d} {r[1]:+.4f} {r[2]:+5.2f}  {r[3]:+7.1f} {r[4]:+5.2f}  {r[5]:+6.1f} {r[6]:+6.1f}")

sigs = {'smart_score':score,'flow5_adv':flow5,'clv1':clv1,'dp_ratio20':dpr,'short_z20':shz,'ret1 (reversal check)':r1,'ret5':r5,'ret20':r20}
for k,v in sigs.items(): evaluate(v,k)
div5 = xs_resid(score, r5); evaluate(div5, 'DIVERGENCE: score resid on ret5')
divf = xs_resid(flow5, r5); evaluate(divf, 'DIVERGENCE: flow5 resid on ret5')
zs = lambda x: x.sub(x.mean(1),axis=0).div(x.std(1),axis=0)
evaluate(zs(score)-zs(r5), 'DIVERGENCE: z(score)-z(ret5)')
pd.to_pickle(dict(px=px,score=score,flow5=flow5,dpr=dpr,shz=shz,dpp=dpp,shp=shp,clv1=clv1), 'panels.pkl')
# correlation structure
st = pd.DataFrame({'score':score.stack(),'flow5':flow5.stack(),'r5':r5.stack(),'r1':r1.stack(),'clv1':clv1.stack(),'dpr':dpr.stack(),'shz':shz.stack()})
print('\ncorr (pooled, spearman)\n', st.corr(method='spearman').round(2))
