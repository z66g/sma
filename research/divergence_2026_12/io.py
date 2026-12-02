import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
agg = pd.read_pickle('f13_agg.pkl'); tot = pd.read_pickle('f13_tot.pkl'); m = pd.read_pickle('cusip_map.pkl'); px = pd.read_pickle('panels.pkl')['px']
last = tot[list(tot)[-1]]
def fix(sym, pat, cls=None):
    c = last[last.name.str.contains(pat, na=False)]; 
    if cls: c = c[c.cls.str.contains(cls, na=False)]
    c = c.sort_values('val', ascending=False)
    if len(c): m.loc[sym, ['cusip','issuer','holders']] = [c.index[0], c.name.iloc[0], c.n.iloc[0]]
fix('XOM', r'^EXXON MOBIL'); fix('EL', r'LAUDER')
pers = list(agg.keys()); pdts = [pd.to_datetime(p, format='%d-%b-%Y') for p in pers]
m = m[m.cusip.notna() & (m.holders >= 100)]
# 분기별 내재가격/조정종가 비율 → 액면분할·매핑 오류 점검
rat = pd.DataFrame({p: [tot[p].val.get(c, np.nan)/tot[p].sh.get(c, np.nan)/px[s].loc[:d].dropna().iloc[-1] if c in tot[p].index else np.nan for s,c in m.cusip.items()] for p,d in zip(pers,pdts)}, index=m.index)
bad = rat[(rat.sub(rat.median(1),axis=0).abs().div(rat.median(1),axis=0) > 0.12).any(axis=1) | rat.isna().any(axis=1)]
print('분기 간 비율이 흔들리는 종목(분할·오류 의심) → 제외:', bad.round(2).to_string() if len(bad) else '없음')
m = m.drop([x for x in ['AWK','BEP','HON','TTE'] if x in m.index]); print('사용 종목', len(m))
rows=[]
for i in range(1,len(pers)):
    g0, g1 = agg[pers[i-1]][0], agg[pers[i]][0]
    both = set(g0.CIK) & set(g1.CIK)                       # 두 분기 모두 보고한 기관만 (신규·누락 보고자 효과 제거)
    a = g0[g0.CIK.isin(both) & g0.CUSIP.isin(m.cusip)].set_index(['CIK','CUSIP']).sh
    b = g1[g1.CIK.isin(both) & g1.CUSIP.isin(m.cusip)].set_index(['CIK','CUSIP']).sh
    j = pd.concat([a.rename('a'), b.rename('b')], axis=1).fillna(0).reset_index()
    for s,c in m.cusip.items():
        x = j[j.CUSIP==c]
        if x.a.sum() <= 0: continue
        rows.append(dict(symbol=s, q=pdts[i], q0=pdts[i-1], dio=(x.b.sum()-x.a.sum())/x.a.sum(),
                         netbuy=((x.b>x.a*1.01).sum()-(x.b<x.a*0.99).sum())/len(x), dn=((x.b>0).sum()-(x.a>0).sum())/max(1,(x.a>0).sum()), holders=(x.b>0).sum()))
io = pd.DataFrame(rows); io.to_pickle('io.pkl')
print(io.groupby('q')[['dio','netbuy','dn']].describe().loc[:, (slice(None), ['count','mean','50%'])].round(3))
print(io.sort_values('dio').head(4)[['symbol','q','dio','netbuy']].round(3).to_string()); print(io.sort_values('dio').tail(4)[['symbol','q','dio','netbuy']].round(3).to_string())
