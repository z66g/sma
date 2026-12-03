import pandas as pd, numpy as np, warnings, io, contextlib; warnings.filterwarnings('ignore')
with contextlib.redirect_stdout(io.StringIO()): exec(open('tp.py').read().split("# ── 2. 이벤트 스터디")[0])
r60=px.pct_change(60); rr=r60.rank(axis=1,pct=True)
def xf(h):
    f=(px.shift(-(1+h))/px.shift(-1)-1).clip(-0.6,1.5); return f.sub(f.mean(1),axis=0)
caution=(rr<0.5)&(P60<=0.2)
print("주의(60일 수익률 하위 절반 & 마감 흐름 잔차 하위 20%%): 하루 평균 %.1f종목"%caution.sum(1).mean())
for h in (10,20,40):
    s=xf(h)[caution].mean(1); print(f"  {h}일 뒤 종목 평균 대비 {s.mean()*100:+.2f}%p (t {nw(s,h):+.1f})")
idx2=caution.dropna(how='all').index; half=len(idx2)//2
for nm,sub in (("전반기",idx2[:half]),("후반기",idx2[half:])):
    s=xf(20)[caution].mean(1).loc[sub]; print(f"  {nm} 20일 {s.mean()*100:+.2f}%p (t {nw(s,20):+.1f})")
z = lh / lh.rolling(120, min_periods=60).std(); s60z = z.rolling(60, min_periods=48).sum(); PS = s60z.rank(axis=1, pct=True)
c2 = (rr<0.5)&(PS<=0.2)
print("\n주의 v2 (60일 수익률 하위 절반 & 표준화 마감 흐름 하위 20%%): 하루 평균 %.1f종목" % c2.sum(1).mean())
for h in (10,20,40):
    s=xf(h)[c2].mean(1); print(f"  {h}일 뒤 종목 평균 대비 {s.mean()*100:+.2f}%p (t {nw(s,h):+.1f})")
i2=c2.loc[s60z.dropna(how='all').index].index; half=len(i2)//2
for nm,sub in (("전반기",i2[:half]),("후반기",i2[half:])):
    s=xf(20)[c2].mean(1).loc[sub]; print(f"  {nm} 20일 {s.mean()*100:+.2f}%p (t {nw(s,20):+.1f})")
# 비교: 가격 약세 절반 전체, 가격 약세 & 마감 흐름 상위 80%
for nm,m in (("가격 약세 절반 전체", rr<0.5), ("가격 약세 & 마감 흐름이 하위 20%가 아닌 종목", (rr<0.5)&(PS>0.2))):
    s=xf(20)[m].mean(1); print(f"  [비교] {nm}: 20일 {s.mean()*100:+.2f}%p (t {nw(s,20):+.1f})")
d=(xf(20)[c2].mean(1)-xf(20)[(rr<0.5)&(PS>0.2)].mean(1)).dropna(); print(f"  주의 − 나머지 가격 약세 종목: 20일 {d.mean()*100:+.2f}%p (t {nw(d,20):+.1f})")
