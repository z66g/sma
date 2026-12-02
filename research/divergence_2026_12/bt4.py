import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('bt3.py').read().split("r = {n: px.pct_change(n)")[0])
h = pd.read_pickle('hourly.pkl'); h['ts']=pd.to_datetime(h.ts, utc=True).dt.tz_convert('America/New_York'); h['d']=h.ts.dt.normalize().dt.tz_localize(None); h['hm']=h.ts.dt.strftime('%H:%M'); h['ret']=h.Close/h.Open-1
bars = {hm: h[h.hm==hm].pivot(index='d',columns='symbol',values='ret').reindex(px.index) for hm in ['09:30','10:30','11:30','12:30','13:30','14:30','15:30']}
roll = lambda x,n: x.rolling(n, min_periods=int(n*0.8)).sum()
def line(sig, hs=(5,10,20,40,60), sub=None, lag=1):
    o=[]
    for hh in hs:
        f=fwd(hh,lag); s = sig if sub is None else sig.loc[sub]; ic=s.rank(axis=1).corrwith(f.rank(axis=1),axis=1)
        q=s.rank(axis=1,pct=True); sp=f[q>0.8].mean(1)-f[q<=0.2].mean(1)
        o.append(f"{ic.mean():+.3f}({nw_t(ic,hh):+.1f}) {sp.mean()*1e4:+5.0f}bp({nw_t(sp,hh):+.1f})")
    return "  ".join(o)
print("== 플라시보: 시간대별 60일 누적 수익률 (어느 시간대나 다 되면 그냥 모멘텀) ==\n" + " "*14 + "h=5                      h=10                     h=20                     h=40                     h=60")
for hm,b in bars.items(): print(f"{hm} 봉 60d  ", line(roll(b,60)))
print("\n== 마감 30분(15:30봉) 누적: 형성 기간별 ==")
for n in (10,20,40,60,90,120):
    s=roll(bars['15:30'],n); print(f"LH{n:<4d}      ", line(s)); print(f"  괴리(잔차) ", line(xs_resid(s, px.pct_change(n))))
s60 = roll(bars['15:30'],60); d60 = xs_resid(s60, px.pct_change(60))
idx = s60.dropna(how='all').index; half = len(idx)//2
print("\n== 안정성 (LH60 / 괴리60) ==")
print("전반기 LH60 ", line(s60, sub=idx[:half])); print("후반기 LH60 ", line(s60, sub=idx[half:]))
print("전반기 괴리 ", line(d60, sub=idx[:half])); print("후반기 괴리 ", line(d60, sub=idx[half:]))
print("진입 2일 뒤 ", line(s60, lag=2)); print("진입 5일 뒤 ", line(s60, lag=5))
meta = pd.read_pickle('flow.pkl').query("grp=='theme'").drop_duplicates('symbol').set_index('symbol')
for t in ('blue','white'):
    cols=[c for c in px.columns if meta.team.get(c)==t]; 
    f20=fwd(20,1)[cols]; f20=f20.sub(f20.mean(1),axis=0); ic=s60[cols].rank(axis=1).corrwith(f20.rank(axis=1),axis=1)
    f40=fwd(40,1)[cols]; f40=f40.sub(f40.mean(1),axis=0); ic4=s60[cols].rank(axis=1).corrwith(f40.rank(axis=1),axis=1)
    print(f"팀 {t} ({len(cols)}종목) LH60: h20 IC {ic.mean():+.3f}({nw_t(ic,20):+.1f}) · h40 IC {ic4.mean():+.3f}({nw_t(ic4,40):+.1f})")
# 5분위 단조성 (h=20)
f=fwd(20,1); q=(s60.rank(axis=1,pct=True)*5).apply(np.ceil).clip(1,5)
print("\nLH60 5분위별 20일 초과수익(bp):", [round(f[q==k].mean(1).mean()*1e4) for k in range(1,6)])
q=(d60.rank(axis=1,pct=True)*5).apply(np.ceil).clip(1,5); print("괴리60 5분위별 20일 초과수익(bp):", [round(f[q==k].mean(1).mean()*1e4) for k in range(1,6)])
# 범주형: 가격은 약한데(60일 수익률 하위 절반) 마감 30분 누적은 상위 20%
r60 = px.pct_change(60); cat = (r60.rank(axis=1,pct=True)<=0.5) & (s60.rank(axis=1,pct=True)>=0.8); cat2 = (r60.rank(axis=1,pct=True)>=0.5) & (s60.rank(axis=1,pct=True)<=0.2)
for nm,c in (("매집 괴리: 60일 수익률 하위 절반 & 마감 누적 상위 20%",cat),("분산 괴리: 60일 수익률 상위 절반 & 마감 누적 하위 20%",cat2)):
    print(nm, "n/일=%.1f"%c.sum(1).mean(), " ".join(f"h{hh}:{fwd(hh,1)[c].mean(1).mean()*1e4:+.0f}bp(t{nw_t(fwd(hh,1)[c].mean(1),hh):+.1f})" for hh in (5,10,20,40,60)))
pd.to_pickle(dict(bars=bars), 'bars.pkl')
