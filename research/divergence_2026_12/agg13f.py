import pandas as pd, zipfile, glob, io, sys
Q = {'01dec2024-28feb2025':'31-DEC-2024','01mar2025-31may2025':'31-MAR-2025','01jun2025-31aug2025':'30-JUN-2025','01sep2025-30nov2025':'30-SEP-2025',
     '01dec2025-28feb2026':'31-DEC-2025','01mar2026-31may2026':'31-MAR-2026','01jun2026-31aug2026':'30-JUN-2026'}
out={}
for k,per in Q.items():
    z = zipfile.ZipFile(f'f13/{k}_form13f.zip')
    nm = {n.split('/')[-1]:n for n in z.namelist()}
    sub = pd.read_csv(z.open(nm['SUBMISSION.tsv']), sep='\t', dtype=str)
    cov = pd.read_csv(z.open(nm['COVERPAGE.tsv']), sep='\t', dtype=str, usecols=['ACCESSION_NUMBER','ISAMENDMENT','AMENDMENTTYPE'])
    s = sub.merge(cov, on='ACCESSION_NUMBER', how='left')
    s = s[(s.PERIODOFREPORT==per) & s.SUBMISSIONTYPE.isin(['13F-HR','13F-HR/A'])].copy()
    s['fd'] = pd.to_datetime(s.FILING_DATE, format='%d-%b-%Y')
    s['amend'] = s.ISAMENDMENT.fillna('N').eq('Y'); s['atype'] = s.AMENDMENTTYPE.fillna('')
    base = s[~s.amend | s.atype.str.upper().str.startswith('RESTATE')].sort_values('fd').groupby('CIK').tail(1)   # 원본 또는 최신 정정본
    add = s[s.amend & s.atype.str.upper().str.startswith('NEW')]
    keep = pd.concat([base, add])[['ACCESSION_NUMBER','CIK']]
    acc2cik = dict(zip(keep.ACCESSION_NUMBER, keep.CIK))
    parts=[]
    for ch in pd.read_csv(z.open(nm['INFOTABLE.tsv']), sep='\t', dtype=str, chunksize=400000,
                          usecols=['ACCESSION_NUMBER','NAMEOFISSUER','TITLEOFCLASS','CUSIP','VALUE','SSHPRNAMT','SSHPRNAMTTYPE','PUTCALL']):
        ch = ch[ch.ACCESSION_NUMBER.isin(acc2cik) & ch.PUTCALL.isna() & (ch.SSHPRNAMTTYPE=='SH')]
        ch = ch.assign(CIK=ch.ACCESSION_NUMBER.map(acc2cik), sh=pd.to_numeric(ch.SSHPRNAMT, errors='coerce'), val=pd.to_numeric(ch.VALUE, errors='coerce'))
        parts.append(ch[['CIK','CUSIP','NAMEOFISSUER','TITLEOFCLASS','sh','val']])
    d = pd.concat(parts); d['CUSIP']=d.CUSIP.str.upper().str.strip()
    d['NAMEOFISSUER']=d.NAMEOFISSUER.fillna(''); d['TITLEOFCLASS']=d.TITLEOFCLASS.fillna('')
    names = d.groupby('CUSIP')[['NAMEOFISSUER','TITLEOFCLASS']].agg(lambda x: x.mode().iloc[0]).rename(columns={'NAMEOFISSUER':'name','TITLEOFCLASS':'cls'})
    g = d.groupby(['CIK','CUSIP'], as_index=False)[['sh','val']].sum()
    out[per] = (g, names)
    print(per, 'filers', g.CIK.nunique(), 'rows', len(g), 'total $T', round(g.val.sum()/1e12,1), flush=True)
pd.to_pickle(out, 'f13_agg.pkl')
