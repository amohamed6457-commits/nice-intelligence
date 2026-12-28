"""Combine the read-only trial appendix with the current database, retaining original extracts."""
import json, re, sqlite3
from collections import defaultdict
from pathlib import Path
from method_signals import scan_method,tidy,unique
from ceesp_context import merge
from store import DB
# Kept beside the working database (outside any synced folder), or beside this file.
SUPPLEMENT=next((p for p in (DB.parent/'clinical.sqlite',Path(__file__).with_name('clinical.sqlite')) if p.is_file()),
                Path(__file__).with_name('clinical.sqlite')).resolve()
def attach(db):
    if not any(row[1]=='clinical' for row in db.execute("pragma database_list")):
        db.execute("ATTACH DATABASE ? AS clinical",(SUPPLEMENT.as_uri()+'?mode=ro',))
def dataset(db,name):
    attach(db)
    if name!='signals':
        result=defaultdict(list)
        sql="""SELECT e.appraisal_id,e.payload FROM clinical.endpoints e
          JOIN appraisal_refs a ON a.appraisal_id=e.appraisal_id AND a.agency IN ('HAS','G-BA')
          WHERE e.part=? ORDER BY e.row_id"""
        for ref,payload in db.execute(sql,(int(name[8:]),)):result[ref].append(json.loads(payload))
        return result
    urls={};signals=defaultdict(dict);comps=defaultdict(list);found=defaultdict(dict)
    q="""SELECT appraisal_id,official_source_url,comparator_therapy,comparator,decision_reasoning
          FROM appraisals WHERE agency IN ('HAS','G-BA')"""
    main=list(db.execute(q))
    for ref,url,a,b,t in main:
        urls[ref]=url
        comps[ref].extend([a,b])
    for k,p,n in db.execute("SELECT appraisal_id,part,count(*) FROM clinical.endpoints GROUP BY appraisal_id,part"):
        if k in urls:signals[k].update(part=p,count=n)
    for k,c in db.execute("SELECT appraisal_id,coalesce(nullif(benefit_comparator,''),comparator_therapy) FROM gba_subgroups ORDER BY row_id"):
        comps[k].append(c)
    for k,c in db.execute("SELECT DISTINCT appraisal_id,comparator FROM clinical.endpoints WHERE comparator IS NOT NULL"):
        comps[k].append(c)
    for k,arr in comps.items():
        cs=unique(tidy(t) for t in arr if t and not re.match(r'Not applicable|N/R|^Non renseign',t,re.I))
        if cs and k in urls:signals[k]['comparators']=cs
    for k,p,t,u in db.execute("SELECT appraisal_id,document_page,source_text,source_url FROM gba_decision_passages WHERE section LIKE 'Decision%' ORDER BY row_id"):
        scan_method(found[k],t,'Resolution extract · starts on p. '+str(p),u or urls.get(k),p)
    for k,typ,t in db.execute("SELECT appraisal_id,rating_type,reasoning FROM has_ratings ORDER BY row_id"):
        scan_method(found[k],t,'HAS · '+str(typ or 'rating'),urls.get(k))
    for k,url,a,b,t in main:scan_method(found[k],t,'Indexed decision text',url)
    for k,p,t,u in db.execute("SELECT appraisal_id,document_page,source_context,source_url FROM economic_findings WHERE institution='HAS' ORDER BY row_id"):
        scan_method(found[k],t,'Economic extract',u or urls.get(k),p)
    for ref,method,excerpt,kind,url,page in db.execute("SELECT * FROM clinical.method_mentions"):
        found[ref].setdefault(method,dict(text=excerpt,type=kind,url=url or urls.get(ref),page=page))
    cite_methods(db,found,main)
    for ref,m in found.items():
        if m and ref in urls:signals[ref]['methods']=m
    pages=db.execute('SELECT appraisal_id,document_page,source_text,source_url FROM has_economic_pages')
    docs={k:u for k,u in db.execute('SELECT appraisal_id,url FROM has_detail_header') if k in urls}
    return merge(dict(signals),pages,docs)
def cite_methods(db,found,main):
    """Give each method excerpt taken from committee wording the page of the committee's
    PDF it stands on (tools/locate_committee_quotes.py). An excerpt whose page is not known
    links the opinion PDF, not the record page; one from a document that was never named
    gets no link at all."""
    import explorer, quotes
    index=explorer.citation_index(db)
    texts=defaultdict(list)
    for k,t in db.execute("SELECT appraisal_id,reasoning FROM has_ratings ORDER BY row_id"):texts[k].append(t)
    decided={ref:t for ref,url,a,b,t in main}
    agency=dict(db.execute("SELECT appraisal_id,agency FROM appraisal_refs WHERE agency IN ('HAS','G-BA')"))
    for ref,m in found.items():
        got=index.get(ref) or {}
        urls=list(dict.fromkeys(v[2] for v in got.values()))
        own=None
        for name,x in m.items():
            if x.get('page'):continue
            kind=str(x.get('type') or '')
            if kind.startswith('HAS · '):fulls=texts.get(ref,[])
            elif kind=='Indexed decision text':fulls=[decided.get(ref)]
            elif kind.startswith('Document extract'):fulls=[x['text']]
            else:continue
            hit=next((h for full in fulls if full and (h:=quotes.cite_part(full,x['text'],got,urls))),None) if urls else None
            if hit:
                x['url'],x['page']=hit[0],hit[1]
                if hit[2]!=hit[1]:x['page_end']=hit[2]
                if kind.startswith('Document extract'):x['type']='Document extract'
                continue
            if kind.startswith('Document extract'):
                x['url']='';x['unconfirmed']=True
            elif kind.startswith('HAS · '):
                if own is None:
                    own=next((u for u,n in quotes.candidates(db,ref,agency.get(ref,'HAS')) if not re.search(r'ceesp|economique|efficience',n,re.I)),'')
                x['url']=own;x['unlocated']=True
