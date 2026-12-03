import requests, pandas as pd, time, sys
syms = sorted(pd.read_pickle('../research/flow.pkl').query("grp=='theme'").symbol.unique())
U="https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"; rows=[]; fail=[]
for s in syms:
    body={"limit":200,"compareFilters":[{"compareType":"EQUAL","fieldName":"symbolCode","fieldValue":s}],
          "dateRangeFilters":[{"fieldName":"settlementDate","startDate":"2024-09-01","endDate":"2026-12-03"}]}
    j=None
    for a in range(4):
        try:
            r=requests.post(U,json=body,headers={"Accept":"application/json"},timeout=40,verify='/root/.ccr/ca-bundle.crt')
            if r.status_code==200: j=r.json(); break
            if r.status_code==204: j=[]; break
        except Exception: pass
        time.sleep(2*(a+1))
    if j is None: fail.append(s); continue
    for x in j: rows.append((s,x['settlementDate'],x.get('currentShortPositionQuantity'),x.get('averageDailyVolumeQuantity'),x.get('daysToCoverQuantity')))
    time.sleep(0.12)
df=pd.DataFrame(rows,columns=['symbol','settle','si','adv','dtc']); df.to_pickle('si.pkl')
print(len(df), df.symbol.nunique(), df.settle.min(), df.settle.max(), 'fail', fail); print(df[df.symbol=='NVDA'].sort_values('settle').tail(3).to_string()); print(df.groupby('symbol').size().describe()[['min','50%','max']].tolist())
