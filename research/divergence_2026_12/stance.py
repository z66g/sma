import pandas as pd, numpy as np, warnings, io, contextlib; warnings.filterwarnings('ignore')
with contextlib.redirect_stdout(io.StringIO()): exec(open('tp2.py').read().split("def report(")[0])
r60=px.pct_change(60); rr=r60.rank(axis=1,pct=True)
z=lh/lh.rolling(120,min_periods=60).std(); PS=z.rolling(60,min_periods=48).sum().rank(axis=1,pct=True)
ok=rr.notna()&PS.notna()
turn=trig&(P60>=.8)
turn_hold=turn.rolling(20,min_periods=1).max().fillna(0).astype(bool)        # 반전 확인 후 20거래일 유지
ACC=((rr>0.5)&(PS>=0.8))|turn_hold; RED=(rr<0.5)&(PS<=0.2)&~turn_hold
st=pd.DataFrame('대기',index=px.index,columns=px.columns); st[ACC&ok]='매집 구간'; st[RED&ok]='덜어내기 구간'; st=st.where(ok)
valid=ok.sum(1)>=60
def xf(h):
    f=(px.shift(-(1+h))/px.shift(-1)-1).clip(-.6,1.5); return f.sub(f.where(ok).mean(1),axis=0)
print('기간',valid[valid].index.min().date(),'~',valid[valid].index.max().date(),'· 비중',{k:f"{(st[valid]==k).values.sum()/st[valid].notna().values.sum()*100:.0f}%" for k in ('매집 구간','대기','덜어내기 구간')})
for k in ('매집 구간','대기','덜어내기 구간'):
    print(f"  {k:8s}"+"".join(f"  {h}일 {xf(h).where(st==k).mean(1)[valid].mean()*100:+5.2f}({nw(xf(h).where(st==k).mean(1)[valid],h):+4.1f})" for h in (5,10,20,40,60)))
for h in (10,20,40,60):
    d=(xf(h).where(st=='매집 구간').mean(1)-xf(h).where(st=='덜어내기 구간').mean(1))[valid].dropna(); half=len(d)//2
    print(f"  매집 − 덜어내기 {h}일 {d.mean()*100:+.2f}%p (t {nw(d,h):+.1f}) · 전반기 {d.iloc[:half].mean()*100:+.2f} · 후반기 {d.iloc[half:].mean()*100:+.2f}")
runs={}
for c in px.columns:
    x=st[c][valid].dropna()
    if x.empty: continue
    g=(x!=x.shift()).cumsum()
    for _,grp in x.groupby(g): runs.setdefault(grp.iloc[0],[]).append(len(grp))
print('지속(거래일):',{k:f"중앙값 {int(np.median(v))} 평균 {np.mean(v):.0f}" for k,v in runs.items()})
# 절대수익 관점: 상승 마감 비율
f20=(px.shift(-21)/px.shift(-1)-1)
print('20일 뒤 절대 수익 평균 / 상승 비율:',{k:f"{f20.where(st==k)[valid].stack().mean()*100:+.1f}% / {(f20.where(st==k)[valid].stack()>0).mean()*100:.0f}%" for k in ('매집 구간','대기','덜어내기 구간')})
# ── 유지 조건(히스테리시스): 진입은 같은 기준, 이탈은 느슨하게 (마감 흐름 순위 60%/40%, 수익률 순위 40%/60%)
RRv, PSv, TH = rr.values, PS.values, turn_hold.values
S = np.zeros(RRv.shape, dtype=int)
for j in range(RRv.shape[1]):
    cur = 0
    for i in range(RRv.shape[0]):
        a, b = RRv[i, j], PSv[i, j]
        if np.isnan(a) or np.isnan(b): cur = 0; S[i, j] = 0; continue
        ent_acc = (a > 0.5 and b >= 0.8) or TH[i, j]; ent_red = (a < 0.5 and b <= 0.2) and not TH[i, j]
        if ent_acc: cur = 1
        elif ent_red: cur = -1
        elif cur == 1 and not (b >= 0.6 and a > 0.4): cur = 0
        elif cur == -1 and not (b <= 0.4 and a < 0.6): cur = 0
        S[i, j] = cur
S = pd.DataFrame(S, index=px.index, columns=px.columns)
st2 = pd.DataFrame(np.select([S.values==1, S.values==-1], ['매집 구간','덜어내기 구간'], '대기'), index=px.index, columns=px.columns).where(ok)
print('\n[유지 조건 적용] 비중', {k: f"{(st2[valid]==k).values.sum()/st2[valid].notna().values.sum()*100:.0f}%" for k in ('매집 구간','대기','덜어내기 구간')})
for k in ('매집 구간','대기','덜어내기 구간'):
    print(f"  {k:8s}"+"".join(f"  {h}일 {xf(h).where(st2==k).mean(1)[valid].mean()*100:+5.2f}({nw(xf(h).where(st2==k).mean(1)[valid],h):+4.1f})" for h in (5,10,20,40,60)))
for h in (10,20,40):
    d=(xf(h).where(st2=='매집 구간').mean(1)-xf(h).where(st2=='덜어내기 구간').mean(1))[valid].dropna(); half=len(d)//2
    print(f"  매집 − 덜어내기 {h}일 {d.mean()*100:+.2f}%p (t {nw(d,h):+.1f}) · 전반기 {d.iloc[:half].mean()*100:+.2f} · 후반기 {d.iloc[half:].mean()*100:+.2f}")
runs={}
for c in px.columns:
    x=st2[c][valid].dropna()
    if x.empty: continue
    g=(x!=x.shift()).cumsum()
    for _,grp in x.groupby(g): runs.setdefault(grp.iloc[0],[]).append(len(grp))
print('지속(거래일):',{k:f"중앙값 {int(np.median(v))} 평균 {np.mean(v):.0f}" for k,v in runs.items()})
f20=(px.shift(-21)/px.shift(-1)-1)
for k in ('매집 구간','대기','덜어내기 구간'):
    v=f20.where(st2==k)[valid].values.ravel(); v=v[~np.isnan(v)]; print(f"  {k}: 20일 뒤 절대 수익 평균 {v.mean()*100:+.1f}% · 상승 마감 {np.mean(v>0)*100:.0f}% · n={len(v):,}")
