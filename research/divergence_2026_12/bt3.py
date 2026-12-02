import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
hp = pd.read_pickle('hpan.pkl'); px = hp['c']
def fwd(h, lag=1):
    f = (px.shift(-(lag+h))/px.shift(-lag)-1).clip(-0.6,1.5); return f.sub(f.mean(1), axis=0)
def nw_t(x, lag):
    x = x.dropna().values; n=len(x); mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1, min(lag,n-1)+1): v += 2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
def xs_resid(y, x):
    yc = y.sub(y.mean(1),axis=0); xc = x.sub(x.mean(1),axis=0); m = yc.notna()&xc.notna()
    yc, xc = yc.where(m), xc.where(m); beta = (yc*xc).sum(1)/(xc**2).sum(1)
    return yc.sub(xc.mul(beta,axis=0))
ROWS=[]
def evaluate(sig, name, hs=(5,10,20,40), lag=1, sub=None):
    out=[name]
    for h in hs:
        f = fwd(h, lag); s = sig if sub is None else sig.loc[sub]
        ic = s.rank(axis=1).corrwith(f.rank(axis=1), axis=1)
        q = s.rank(axis=1, pct=True); sp = f[q>0.8].mean(1)-f[q<=0.2].mean(1)
        out += [ic.mean(), nw_t(ic,h), sp.mean()*1e4, nw_t(sp,h)]
    ROWS.append(out); return out
r = {n: px.pct_change(n) for n in (5,20,60)}
roll = lambda x,n: x.rolling(n, min_periods=int(n*0.8)).sum()
S = {}
for n in (5,20,60):
    S[f'hourly signed flow {n}d'] = roll(hp['sf'],n)
    S[f'last-hour ret {n}d'] = roll(hp['lh'],n)
    S[f'last90m ret {n}d'] = roll(hp['lh2'],n)
    S[f'first-hour ret {n}d (neg=smart)'] = roll(hp['fh'],n)
    S[f'SMI last−first {n}d'] = roll(hp['lh']-hp['fh'],n)
    S[f'intraday−overnight {n}d'] = roll(hp['intra']-hp['on'],n)
    S[f'intraday ret {n}d'] = roll(hp['intra'],n)
    S[f'overnight ret {n}d'] = roll(hp['on'],n)
    S[f'close-vol share z {n}d'] = (hp['lastvol'].rolling(n).mean()/hp['lastvol'].rolling(120,min_periods=60).mean()-1)
    S[f'ret {n}d (momentum ref)'] = r[n]
for k,v in list(S.items()):
    import re as _re; n = int(_re.search(r'(\d+)d', k).group(1))
    evaluate(v, k)
    if 'ret ' not in k[:4] and 'momentum' not in k: evaluate(xs_resid(v, r[n]), '  ↳ resid on ret'+str(n))
cols=['signal']+[f'{m}{h}' for h in (5,10,20,40) for m in ('IC','t','LS','tLS')]
R = pd.DataFrame(ROWS, columns=cols)
pd.set_option('display.width',250); pd.set_option('display.max_rows',200)
fmt = R.copy()
for h in (5,10,20,40):
    fmt[f'h{h}'] = R.apply(lambda x: f"{x[f'IC{h}']:+.3f}({x[f't{h}']:+.1f}) {x[f'LS{h}']:+5.0f}bp({x[f'tLS{h}']:+.1f})", axis=1)
print(fmt[['signal','h5','h10','h20','h40']].to_string(index=False))
R.to_pickle('bt3.pkl'); pd.to_pickle(S,'S.pkl')
