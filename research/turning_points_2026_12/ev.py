"""체결 단위 지표 × 변곡점 검증. 정의는 research/divergence_2026_12/tp.py 와 같다."""
import numpy as np, pandas as pd, warnings; warnings.filterwarnings('ignore')
Z=pd.read_pickle('panel.pkl'); D,C=Z['D'],Z['C']
idx=C.index
def nw(x,lag):
    x=np.asarray(pd.Series(x).dropna(),dtype=float); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): v+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
def pivots(c,thr):
    c=c.dropna(); lows,highs=[],[]
    direction,ext_i,ext_v=0,c.index[0],c.iloc[0]
    for d,v in c.items():
        if direction>=0:
            if v>ext_v: ext_i,ext_v=d,v
            elif v<ext_v*(1-thr): highs.append(ext_i); direction,ext_i,ext_v=-1,d,v
        if direction<=0:
            if v<ext_v: ext_i,ext_v=d,v
            elif v>ext_v*(1+thr): lows.append(ext_i); direction,ext_i,ext_v=1,d,v
    return lows,highs
d0,d1=D.date.min(),D.date.max()
P={}
for thr in (0.15,0.10):
    lo,hi=[],[]
    for t in C.columns:
        l,h=pivots(C[t].loc['2025-09-01':],thr); lo+=[(t,x) for x in l if d0<=x<=d1]; hi+=[(t,x) for x in h if d0<=x<=d1]
    P[thr]=(lo,hi); print(f"변곡점({int(thr*100)}% 반전): 저점 {len(lo)}개 · 고점 {len(hi)}개 (16종목, {d0.date()}~{d1.date()})")
# 패널을 종목별 거래일 위치로
D['i']=D.date.map({d:i for i,d in enumerate(idx)})
W={c:D.pivot(index='date',columns='ticker',values=c).reindex(idx) for c in ('A5','A10','A20','C5','d1','D5','bshare','bshare_med','a_ev5','a_ev10','a_ev20','b_ev','e_ev','f_ev','dark_pct','si_last')}
W['BR']=W['bshare']/W['bshare_med']
rank=lambda X: X.rank(pct=True)                      # 종목 내 백분위 (그 종목의 250일 중)
CONT={'기관 누적 순체결 5일(A5)':'A5','기관 누적 순체결 10일(A10)':'A10','기관 누적 순체결 20일(A20)':'A20','블록 순매수 비율 5일(C5)':'C5','저가 구간 흡수 당일(d1)':'d1','저가 구간 흡수 5일(D5)':'D5','블록 비중 배수(BR)':'BR','다크풀 비중':'dark_pct'}
OFF=(-20,-10,-5,-3,-1,0,1,3,5,10,20)
pos={d:i for i,d in enumerate(idx)}
def event_cont(piv,X):
    R=rank(X); out=[]
    for o in OFF:
        v=[R[t].iloc[pos[d]+o] for t,d in piv if 0<=pos[d]+o<len(idx)]
        out.append(np.nanmean(v)*100)
    return out
for thr in (0.15,0.10):
    lo,hi=P[thr]
    print(f"\n== (1) 이벤트 스터디 [{int(thr*100)}% 반전] — 변곡점 전후 지표의 종목 내 백분위 평균 (50 = 평소) ==")
    print(f"{'':30s}"+"".join(f"{o:+5d}" for o in OFF))
    for nm,k in CONT.items():
        print(f"저점 {nm:26s}"+"".join(f"{v:5.0f}" for v in event_cont(lo,W[k])))
    for nm,k in list(CONT.items())[:4]:
        print(f"고점 {nm:26s}"+"".join(f"{v:5.0f}" for v in event_cont(hi,W[k])))
# 무작위 기준: 저점이 아닌 날을 같은 수만큼 뽑아 A20 백분위의 표준오차 추정
rng=np.random.default_rng(7); lo15=P[0.15][0]; R=rank(W['A20']); sims=[]
allpts=[(t,d) for t in C.columns for d in idx[(idx>=d0)&(idx<=d1)]]
for _ in range(500):
    s=[allpts[i] for i in rng.choice(len(allpts),len(lo15),replace=False)]; sims.append(np.nanmean([R[t].loc[d] for t,d in s])*100)
print(f"\n(참고) 무작위로 {len(lo15)}일을 뽑았을 때 평균 백분위의 표준편차 ≈ {np.std(sims):.1f} → 50에서 ±{2*np.std(sims):.0f} 안이면 우연과 구분 안 됨")
# ── (3) 이진 사건: 저점 ±5일 안에 사건이 있었던 비율 vs 기준
print("\n== (3) 사건과 저점의 거리 [15% 반전 저점] ==")
lowset={}
for t,d in P[0.15][0]: lowset.setdefault(t,[]).append(pos[d])
dd=C/C.rolling(60,min_periods=30).max()-1
inwin=(idx>=d0)&(idx<=d1)
for nm,k in (('기관 순체결 괴리 5일','a_ev5'),('기관 순체결 괴리 10일','a_ev10'),('기관 순체결 괴리 20일','a_ev20'),('블록 흡수일','b_ev'),('마감 블록 집중·가격 정체','e_ev'),('리테일 투매+기관 매수','f_ev')):
    E=W[k].fillna(False).astype(bool); ev=[(t,pos[d]) for t in C.columns for d in idx[inwin] if E[t].loc[d]]
    if not ev: print(f"{nm:22s} 발생 0건 — 정의대로는 한 번도 뜨지 않음"); continue
    near=np.mean([any(abs(i-j)<=5 for j in lowset.get(t,[])) for t,i in ev])
    lead=[min((j-i for j in lowset.get(t,[]) if j>=i),default=None) for t,i in ev]; lead=[x for x in lead if x is not None]
    base=np.mean([any(abs(pos[d]-j)<=5 for j in lowset.get(t,[])) for t in C.columns for d in idx[inwin]])
    # 하락 상태(−20% 이하)에서의 사건만
    evd=[(t,i) for t,i in ev if dd[t].iloc[i]<=-0.20]; neard=np.mean([any(abs(i-j)<=5 for j in lowset.get(t,[])) for t,i in evd]) if evd else np.nan
    based=np.mean([any(abs(pos[d]-j)<=5 for j in lowset.get(t,[])) for t in C.columns for d in idx[inwin] if dd[t].loc[d]<=-0.20])
    print(f"{nm:22s} 발생 {len(ev):4d}건 · 저점 ±5일 안 {near*100:4.1f}% (아무 날이나 {base*100:.1f}%) · 하락 상태에서 {len(evd):3d}건 {neard*100:4.1f}% (기준 {based*100:.1f}%) · 다음 저점까지 중앙값 {np.median(lead) if lead else float('nan'):.0f}일")
# ── (2) 하락 중 종목·일에서 지표 상위/하위 20%의 결과
fmin=pd.concat([C.shift(-k) for k in range(1,41)]).groupby(level=0).min().reindex(idx)/C-1
f40=C.shift(-40)/C-1; f20=C.shift(-20)/C-1
state=(dd<=-0.20)&pd.DataFrame({t:inwin for t in C.columns},index=idx)
bottom=((fmin>=-0.05)&(f40>=0.15)).where(f40.notna())
print(f"\n== (2) 하락 중(60일 고점 대비 −20% 이하) 종목·일 {int((state&f40.notna()).values.sum())}건 — '바닥이었던' 비율 {bottom[state].stack().mean()*100:.1f}% ==")
print(f"{'':28s}{'상위20% 바닥률':>12s}{'하위20%':>9s}{'차이(t)':>14s}   {'40일 수익 상위/하위':>18s}{'추가 하락 상위/하위':>18s}   n(상/하)")
for nm,k in CONT.items():
    R=rank(W[k]); a=state&(R>=.8); b=state&(R<=.2)
    da=bottom.where(a).mean(1); db=bottom.where(b).mean(1); d=(da-db).dropna()
    print(f"{nm:26s}{bottom[a].stack().mean()*100:11.1f}%{bottom[b].stack().mean()*100:8.1f}% {d.mean()*100:+7.1f}%p({nw(d,40):+4.1f})   {f40[a].stack().mean()*100:+7.1f}% /{f40[b].stack().mean()*100:+6.1f}%   {fmin[a].stack().mean()*100:+7.1f}% /{fmin[b].stack().mean()*100:+6.1f}%   {int((a&f40.notna()).values.sum())}/{int((b&f40.notna()).values.sum())}")
for nm,k in (('사건: 기관 순체결 괴리 20일','a_ev20'),('사건: 마감 블록 집중','e_ev'),('사건: 리테일 투매+기관 매수','f_ev')):
    E=W[k].fillna(False).astype(bool); a=state&E; b=state&~E
    da=bottom.where(a).mean(1); db=bottom.where(b).mean(1); d=(da-db).dropna()
    print(f"{nm:26s}{bottom[a].stack().mean()*100:11.1f}%{bottom[b].stack().mean()*100:8.1f}% {d.mean()*100:+7.1f}%p({nw(d,40):+4.1f})   {f40[a].stack().mean()*100:+7.1f}% /{f40[b].stack().mean()*100:+6.1f}%   {fmin[a].stack().mean()*100:+7.1f}% /{fmin[b].stack().mean()*100:+6.1f}%   {int((a&f40.notna()).values.sum())}/{int((b&f40.notna()).values.sum())}")
# ── (4) 가격 확인(낙폭 −20% 이후 20일 신고가 돌파)과 결합
was_down=(dd<=-0.20).rolling(20).max().fillna(0).astype(bool); brk=C>C.shift(1).rolling(20).max()
trig=was_down&brk&~(brk.shift(1).rolling(10).max().fillna(0).astype(bool))&pd.DataFrame({t:inwin for t in C.columns},index=idx)
xf40=f40.sub(f40.mean(1),axis=0)
print(f"\n== (4) 가격 확인(20일 신고가 돌파) {int(trig.values.sum())}건과 결합 — 돌파 직전 10일의 지표 ==")
for nm,k in (('기관 누적 순체결 20일(A20)','A20'),('블록 순매수 비율 5일(C5)','C5'),('저가 구간 흡수 5일(D5)','D5')):
    R=rank(W[k]).rolling(10,min_periods=5).mean(); med=R.where(trig).stack().median()
    a=trig&(R>=med); b=trig&(R<med)
    ok=((fmin>=-0.08)&(f40>=0.10)).where(f40.notna())
    print(f"{nm:26s} 높은 쪽: n={int((a&f40.notna()).values.sum())} 40일 뒤 {f40[a].stack().mean()*100:+.1f}% (종목 평균 대비 {xf40[a].stack().mean()*100:+.1f}%p) 반등 지속 {ok[a].stack().mean()*100:.0f}% | 낮은 쪽: n={int((b&f40.notna()).values.sum())} {f40[b].stack().mean()*100:+.1f}% ({xf40[b].stack().mean()*100:+.1f}%p) 반등 지속 {ok[b].stack().mean()*100:.0f}%")
