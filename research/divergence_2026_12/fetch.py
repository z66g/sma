import os, re, json, requests, pandas as pd
env = open('/home/user/heatmap_playground/.env.local').read()
url = re.search(r'NEXT_PUBLIC_SUPABASE_URL=(\S+)', env).group(1)
key = re.search(r'NEXT_PUBLIC_SUPABASE_(?:PUBLISHABLE_KEY|ANON_KEY)=(\S+)', env).group(1)
rows=[]; off=0
while True:
    r = requests.get(f"{url}/rest/v1/flow_daily?select=*&order=trade_date.asc,symbol.asc&limit=1000&offset={off}",
                     headers={"apikey":key,"Authorization":f"Bearer {key}"}, timeout=60, verify='/root/.ccr/ca-bundle.crt')
    r.raise_for_status(); j=r.json(); rows+=j
    if len(j)<1000: break
    off+=1000
df=pd.DataFrame(rows); df.to_pickle('flow.pkl')
print(len(df), df.trade_date.min(), df.trade_date.max(), df.symbol.nunique()); print(df.columns.tolist()); print(df.groupby('grp').symbol.nunique())
print(df.notna().mean().round(2).to_dict())
