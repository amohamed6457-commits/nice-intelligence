"""Page-bound context for CEESP economics. Only associate the same official PDF."""
import re
from collections import defaultdict
def clean(s):return re.sub(r'\s+',' ',s or '').strip()
def merge(index,rows,urls):
    byid=defaultdict(dict)
    for ref,page,text,url in rows:
        if not url or url!=urls.get(ref) or not re.match(r'^https://(?:www\.)?has-sante\.fr/',url,re.I):continue
        if not str(page).isdigit() or int(page)<3:continue
        byid[ref][int(page)]=clean(text)
    for ref,pages in byid.items():
        s=index.setdefault(ref,{})
        def excerpt(p,txt,kind):
            return {'type':kind,'page':p,'url':urls[ref],'text':txt}
        def context(p,t,start,length=650):
            if start>0 and t[start-1]!=' ':start=t.find(' ',start)+1 or start
            value=t[start:start+length]
            if start+length<len(t):value=value.rsplit(' ',1)[0]+'…'
            return excerpt(p,value,'CEESP · conclusion')
        method_names={'STAIC':r'\bSTAIC\b','NMA':r'm[ée]ta[-‐‑– ]?analyses? en r[ée]seau','MAIC':r'\bMAIC\b','Indirect comparison':r'comparaisons? (?:de traitements? )?indirectes?', 'Bucher':r'(?:de |selon )Bucher\b','STC':r'simulated treatment comparison|comparaisons? simul[ée]es?'}
        for p,t in sorted(pages.items()):
            for name,rx in method_names.items():
                existing=s.get('methods',{}).get(name)
                if existing and existing.get('page') and 'unconfirmed' not in existing.get('type',''):continue
                m=re.search(rx,t,re.I)
                if m:
                    a,b=max(0,m.start()-146),min(len(t),m.end()+200)
                    snippet=('…' if a else '')+t[a:b]+('…' if b<len(t) else '')
                    s.setdefault('methods',{})[name]=excerpt(p,snippet,'CEESP · economic opinion')
            match=re.search(r'Conclusion de la commission\b',t,re.I)
            if 'ceesp' not in s and match:
                j=match.end()
                if len(t)-j>175:s['ceesp']=context(p,t,j)
                elif pages.get(p+1):s['ceesp']=context(p+1,pages[p+1],0)
            # Prefer the committee's explicit reservation to a generic introduction.
            for rx in (r'Au prix revendiqué, le RDCR.{0,95}inaccep-? ?table.{0,55}',r'n’est pas acceptable pour l’analyse coût-utilité',r'ne peuvent être retenus en',r'est invalidée par une réserve majeure'):
                m=re.search(rx,t,re.I)
                if m:
                    start=max(0,m.start()-215)
                    if start:start=t.find(' ',start,m.start())+1 or start
                    s['ceesp']=excerpt(p,('…' if start else '')+t[start:m.end()+155]+('…' if m.end()+155<len(t) else ''),'CEESP · economic reservation')
                    break
            if ref in ['CT-21546','CT-21275'] and match:
                ratio=re.search(r'(38 086|44 391) €/QALY',t[match.end():])
                if ratio:
                    start=max(match.end(),ratio.start()+match.end()-245)
                    s['ceesp']=context(p,t,start,510)
                    if start>match.end():s['ceesp']['text']='…'+s['ceesp']['text']
    return index
