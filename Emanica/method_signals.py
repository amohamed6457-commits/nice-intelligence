"""Find mentions only. Do not infer whether the comparison was accepted."""
import re
def tidy(s):return re.sub(r'\s+',' ',s or '').strip()
def unique(a):return list(dict.fromkeys(s for s in a if s))
def safe(url):return url if re.match(r'^https://(?:www\.)?(?:g-ba\.de|has-sante\.fr)/',url or '',re.I) else ''
def short(s,m):
    a=max(0,m.start()-142);b=min(len(s),m.end()+175)
    if a:a=s.find(' ',a,m.start())+1 or a
    if b<len(s):b=max(b-38,s.rfind(' ',m.end(),b))
    return ('…' if a else '')+s[a:b]+('…' if b<len(s) else '')
methods={
'STAIC':r'\bSTAIC\b',
'MAIC':r'\bMAICs?\b|matching[- ]adjusted indirect|comparaison[s]? indirecte[s]? ajustée[s]? par appariement',
'NMA':r'\bNMA[s]?\b|network meta[-‐‑– ]?analys|m[ée]ta[-‐‑– ]?analyse[s]? en r[ée]seau|netzwerk[-‐‑– ]?meta[-‐‑– ]?analys',
'Bucher':r'\bBucher\b(?=.{0,55}(?:compar|vergleich|method))|(?:m[ée]thode|nach|using|method of|de)\s+(?:de\s+)?Bucher\b',
'STC':r'simulated treatment comparison|comparaisons? (?:de traitements? )?simul[ée]es?',
'Indirect comparison':r'\bindirect(?: treatment)? comparisons?\b|\bindirekt\w* (?:\w+ ){0,3}vergleich\w*\b|\bcomparaisons? (?:de traitements? )?indirectes?\b|\bITCs?\b'
}
methods={k:re.compile(v,re.I) for k,v in methods.items()}

def scan_method(found,t,kind,u=None,p=None):
    if not t:return
    low=t.lower()
    if not any(v in low for v in ('indire','staic','maic','network','netzwerk','nma','bucher','simul','itc','seau')):return
    t=tidy(t)
    for name,regex in methods.items():
        if name in found:continue
        m=regex.search(t)
        if m:found[name]={'text':short(t,m),'type':kind,'url':safe(u),'page':p}
