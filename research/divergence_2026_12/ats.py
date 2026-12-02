import requests, pandas as pd, time, json, sys
syms = sorted(pd.read_pickle('flow.pkl').query("grp=='theme'").symbol.unique())
U="https://api.finra.org/data/group/otcMarket/name/weeklySummary"
rows=[]
for i,s in enumerate(syms):
    for typ in ("ATS_W_SMBL","OTC_W_SMBL"):
        body={"limit":1000,"compareFilters":[{"compareType":"EQUAL","fieldName":"issueSymbolIdentifier","fieldValue":s},{"compareType":"EQUAL","fieldName":"summaryTypeCode","fieldValue":typ}],
              "dateRangeFilters":[{"fieldName":"weekStartDate","startDate":"2024-10-28","endDate":"2026-12-01"}]}
        for a in range(4):
            try:
                r=requests.post(U,json=body,headers={"Accept":"application/json"},timeout=40,verify='/root/.ccr/ca-bundle.crt')
                if r.status_code==200: j=r.json(); break
                if r.status_code==204: j=[]; break
                time.sleep(2*(a+1)); j=None
            except Exception as e: time.sleep(3); j=None
        if j is None: print('fail',s,typ, file=sys.stderr); continue
        for x in j: rows.append((s,typ,x['weekStartDate'],x['totalWeeklyShareQuantity'],x['totalWeeklyTradeCount'],x.get('lastUpdateDate')))
    time.sleep(0.15)
df=pd.DataFrame(rows,columns=['symbol','typ','week','shares','trades','pub']); df.to_pickle('ats.pkl')
print(len(df), df.symbol.nunique(), df.week.min(), df.week.max()); print(df.groupby('typ').size()); print(df[df.symbol=='NVDA'].tail(4))
