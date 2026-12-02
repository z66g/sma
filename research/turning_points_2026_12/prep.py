"""체결 백필(jsonl) → 종목·일 패널 + 지표. 사건 정의는 결과를 보기 전에 고정한 것 (README 참조)."""
import json, glob, os, numpy as np, pandas as pd, warnings; warnings.filterwarnings('ignore')
rows=[]
for f in sorted(glob.glob('raw/*.jsonl')):
    t=os.path.basename(f)[:-6]
    for line in open(f):
        r=json.loads(line)
        if not r.get('trades'): continue
        hh=r['hh']; lows=[k['l'] for k in hh if k['l'] is not None]; regv=sum(k['v'] for k in hh)
        if not lows or regv<=0: continue
        dl=min(lows); dh=max(k['h'] for k in hh if k['h'] is not None); cl=[k['c'] for k in hh if k['c'] is not None][-1]
        lowzone=sum(k['si'] for k in hh if k['l'] is not None and k['l']<=dl*1.01)
        b=r['blk']; tot=r['total_vol']
        rows.append(dict(ticker=t,date=pd.Timestamp(r['date']),trades=r['trades'],tot=tot,regv=regv,inst=r['inst'],pro=r['pro'],ret=r['ret'],
            vol_inst=r['vol_inst'],blocks=r['blocks'],dark_pct=r['dark_pct'],l30=r['last30_block_share'],l30mv=r['last30_move_pct'],
            buy_usd=b['buy_usd'],sell_usd=b['sell_usd'],lowzone=lowzone,hi=dh,lo=dl,cl=cl,
            si_last=hh[12]['si'], si_first=hh[0]['si']))
D=pd.DataFrame(rows).sort_values(['ticker','date']).reset_index(drop=True)
print('rows',len(D),'tickers',D.ticker.nunique(),D.date.min().date(),D.date.max().date()); print(D.groupby('ticker').size().to_dict())
import yfinance as yf
tk=sorted(D.ticker.unique())
px=yf.download(tk,start='2025-08-01',interval='1d',auto_adjust=False,group_by='ticker',progress=False,threads=False)
C=pd.DataFrame({t:px[t]['Close'] for t in tk}); H=pd.DataFrame({t:px[t]['High'] for t in tk}); L=pd.DataFrame({t:px[t]['Low'] for t in tk})
# 체결 자료의 종가와 Yahoo 종가 일치 확인
chk=D.assign(yc=[C[t].get(d,np.nan) for t,d in zip(D.ticker,D.date)]); print('종가 일치(±0.5%) 비율', round(((chk.cl/chk.yc-1).abs()<0.005).mean(),3))
g=D.groupby('ticker')
def roll(col,n,fn='sum'): return g[col].transform(lambda x: getattr(x.rolling(n,min_periods=n),fn)())
for n in (5,10,20):
    D[f'A{n}']=roll('inst',n)/roll('tot',n)                        # a. 누적 기관 순체결 ÷ 누적 거래량
D['ret5']=[np.nan]*len(D)
for n in (5,10,20):
    D[f'r{n}']=g['cl'].transform(lambda x: x/x.shift(n)-1)
    D[f'a_ev{n}']=(D[f'A{n}']>0)&(D[f'r{n}']<0)                    #    사건: 가격 하락 + 기관 누적 순매수
D['bshare']=D.vol_inst/D.tot
D['bshare_med']=g['bshare'].transform(lambda x: x.rolling(60,min_periods=20).median().shift(1))
D['lo20']=g['lo'].transform(lambda x: x.rolling(20,min_periods=10).min())
D['pos']=(D.cl-D.lo)/(D.hi-D.lo).replace(0,np.nan)
D['b_ev']=(D.bshare>=2*D.bshare_med)&(D.cl<=D.lo20*1.03)&(D.pos>=0.5)   # b. 블록 흡수일
D['C5']=(roll('buy_usd',5)-roll('sell_usd',5))/(roll('buy_usd',5)+roll('sell_usd',5))   # c. 블록 순매수 비율 5일
D['d1']=D.lowzone/D.regv; D['D5']=roll('lowzone',5)/roll('regv',5)                       # d. 저가 구간 흡수
D['l30_med']=g['l30'].transform(lambda x: x.rolling(60,min_periods=20).median().shift(1))
D['e_ev']=(D.l30>=2*D.l30_med)&(D.l30>=0.25)&(D.l30mv.abs()<0.3)                       # e. 마감 블록 집중 + 가격 정체
D['retn']=D.ret/D.tot
D['ret_z']=g['retn'].transform(lambda x: (x-x.rolling(60,min_periods=20).mean().shift(1))/x.rolling(60,min_periods=20).std().shift(1))
D['f_ev']=(D.ret_z<=-2)&(D.inst>0)                                                      # f. 리테일 투매 + 기관 매수
for e in ('a_ev5','a_ev10','a_ev20','b_ev','e_ev','f_ev'): print(e,'발생',int(D[e].sum()),f'({D[e].mean()*100:.1f}%)')
pd.to_pickle(dict(D=D,C=C,H=H,L=L),'panel.pkl')
