"""포지션 판정(매집 / 덜어내기 / 대기) 백테스트 — 정의는 실행 전에 고정.
A 현물 흐름: a1 = 마감 30분 흐름 잔차 순위(≥70% +1, ≤30% −1), a2 = ATS 비중 변화 순위(≥67% +1, ≤33% −1, 게시 지연 28일 반영)
            A = + (a1+a2 ≥ 1 이고 둘 다 음수 아님) / − (a1+a2 ≤ −1 이고 둘 다 양수 아님) / 0
B 공매도 잔고: 최근 2회차(약 1개월) 잔고 변화율 순위 — 하위 33%(숏 감소) +1, 상위 33%(숏 증가) −1 (결제일 +10거래일 뒤부터 사용)
판정: 매집 = A+ 이고 B ≥ 0 · 덜어내기 = A− 이고 B ≤ 0 · 그 외 대기
"""
import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
R='../research/'
hp=pd.read_pickle(R+'hpan.pkl'); px=hp['c']; lh=pd.read_pickle(R+'bars.pkl')['bars']['15:30'].reindex(px.index); r1=px.pct_change()
def xs_resid(y,x):
    yc=y.sub(y.mean(1),axis=0); xc=x.sub(x.mean(1),axis=0); m=yc.notna()&xc.notna(); yc,xc=yc.where(m),xc.where(m)
    return yc.sub(xc.mul((yc*xc).sum(1)/(xc**2).sum(1),axis=0))
s=lh.rolling(60,min_periods=48).sum(); v=r1.rolling(60).std(); r=px.pct_change(60)
P1=xs_resid(xs_resid(s,v),xs_resid(r,v)).rank(axis=1,pct=True)
A_=pd.read_pickle(R+'atspan.pkl'); af=A_['ats']/(A_['ats']+A_['otc']); chg=af.rolling(4).mean()-af.shift(4).rolling(13).mean()
chg.index=chg.index+pd.Timedelta(days=28)                               # 게시 지연
P2=chg.reindex(px.index.union(chg.index)).sort_index().ffill(limit=12).reindex(px.index).rank(axis=1,pct=True)
si=pd.read_pickle('si.pkl'); si['settle']=pd.to_datetime(si.settle); S=si.pivot_table(index='settle',columns='symbol',values='si',aggfunc='last').sort_index()
d2=S/S.shift(2)-1
pos_idx=px.index
avail=[pos_idx[min(len(pos_idx)-1, pos_idx.searchsorted(d)+10)] for d in d2.index]   # 결제일 +10거래일
d2a=d2.copy(); d2a.index=avail; d2a=d2a[~d2a.index.duplicated(keep='last')]
P3=d2a.reindex(px.index).ffill(limit=15).rank(axis=1,pct=True)
cols=[c for c in px.columns if c in P2.columns and c in P3.columns]; P1,P2,P3,px=P1[cols],P2[cols],P3[cols],px[cols]
a1=(P1>=.7).astype(int)-(P1<=.3).astype(int); a2=(P2>=.67).astype(int)-(P2<=.33).astype(int)
ok=P1.notna()&P2.notna()&P3.notna()
A=pd.DataFrame(0,index=px.index,columns=cols); A[((a1+a2)>=1)&(a1>=0)&(a2>=0)]=1; A[((a1+a2)<=-1)&(a1<=0)&(a2<=0)]=-1
B=(P3<=.33).astype(int)-(P3>=.67).astype(int)
state=pd.DataFrame('대기',index=px.index,columns=cols); state[(A==1)&(B>=0)]='매집'; state[(A==-1)&(B<=0)]='덜어내기'; state=state.where(ok)
valid=ok.sum(1)>=60; print('판정 가능 기간', valid[valid].index.min().date(), '~', valid[valid].index.max().date(), '· 거래일', int(valid.sum()), '· 종목', len(cols))
def nw(x,lag):
    x=np.asarray(pd.Series(x).dropna(),dtype=float); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; vv=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): vv+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(vv/n) if vv>0 else np.nan
def xf(h):
    f=(px.shift(-(1+h))/px.shift(-1)-1).clip(-.6,1.5); return f.sub(f.where(ok).mean(1),axis=0)
st=state[valid]
print('상태 비중:', {k: f"{(st==k).values.sum()/st.notna().values.sum()*100:.0f}%" for k in ('매집','대기','덜어내기')})
print("\n상태별 이후 초과수익 (같은 날 종목 평균 대비, %p · 괄호 t)")
for k in ('매집','대기','덜어내기'):
    o=f"  {k:5s}"
    for h in (10,20,40,60):
        x=xf(h).where(state==k).mean(1)[valid]; o+=f"  {h}일 {x.mean()*100:+5.2f}({nw(x,h):+4.1f})"
    print(o)
for h in (20,40,60):
    d=(xf(h).where(state=='매집').mean(1)-xf(h).where(state=='덜어내기').mean(1))[valid].dropna(); 
    idx=d.index; half=len(idx)//2
    print(f"  매집 − 덜어내기 {h}일: {d.mean()*100:+.2f}%p (t {nw(d,h):+.1f}) · 전반기 {d.iloc[:half].mean()*100:+.2f} / 후반기 {d.iloc[half:].mean()*100:+.2f}")
# 격자: A × B
print("\nA(현물 흐름) × B(공매도 잔고) 격자 — 40일 초과수익 %p (t) [종목·일 수]")
for a in (1,0,-1):
    o=f"  A{'+' if a>0 else '−' if a<0 else '0'}:"
    for b in (1,0,-1):
        m=(A==a)&(B==b)&ok; x=xf(40).where(m).mean(1)[valid]; o+=f"   B{'+' if b>0 else '−' if b<0 else '0'} {x.mean()*100:+5.2f}({nw(x,40):+4.1f})[{int(m[valid].values.sum()):5d}]"
    print(o)
# 요소별 단독
print("\n요소 단독 (상위 − 하위, 40일 초과수익 %p)")
for nm,hi,lo in (("a1 마감 흐름",P1>=.7,P1<=.3),("a2 ATS 비중 변화",P2>=.67,P2<=.33),("B 공매도 잔고 감소 − 증가",P3<=.33,P3>=.67)):
    d=(xf(40).where(hi&ok).mean(1)-xf(40).where(lo&ok).mean(1))[valid].dropna(); print(f"  {nm}: {d.mean()*100:+.2f}%p (t {nw(d,40):+.1f})")
# 상태 지속 기간
runs={'매집':[],'대기':[],'덜어내기':[]}
for c in cols:
    x=st[c].dropna(); 
    if x.empty: continue
    g=(x!=x.shift()).cumsum()
    for _,grp in x.groupby(g): runs[grp.iloc[0]].append(len(grp))
print("\n상태 지속 (거래일):", {k: f"중앙값 {int(np.median(v))} · 평균 {np.mean(v):.0f} · 5일 이하 {np.mean(np.array(v)<=5)*100:.0f}%" for k,v in runs.items()})
pd.to_pickle(dict(state=state,A=A,B=B,ok=ok,valid=valid),'state.pkl')
