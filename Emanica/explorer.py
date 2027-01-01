"""Local Emanica interface backed by SQL. The public views keep the existing NICE lock."""
import hashlib, sqlite3, json, os, re, unicodedata
from collections import defaultdict, Counter
from pathlib import Path
from urllib.parse import urlparse
from store import records, sheet_select, qi, MARKETS, MARKET_COLUMNS, market_url
import quotes
def tidy(val):
    return re.sub(r'\s+',' ',str(val if val is not None else '')).strip()

def norm(val):
    return ''.join(s for s in unicodedata.normalize('NFD',tidy(val).lower()) if not unicodedata.combining(s))
def url(u):
    u=tidy(u)
    try: loc=urlparse(u)
    except ValueError: return ''
    return u if loc.scheme=='https' and loc.hostname in ('www.has-sante.fr','www.g-ba.de','has-sante.fr','g-ba.de') else ''
def date(v):
    return tidy(v)[:10] if re.match(r'^\d{4}-\d\d-\d\d',tidy(v)) else ''
def get(src,fields):
    return {k:src[k] for k in fields.split() if src.get(k) is not None}
def proc(r,de):
    typ=norm(r.get('assessment_type'))
    if de: return 'Benefit assessment'
    if 'precoce' in typ or 'early access' in typ or r['appraisal_id'].startswith('CT_AP'):return 'Early access'
    if 'renouvel' in typ:return 'Renewal'
    if 'reeval' in typ or 're-eval' in typ: return 'Reassessment'
    if 'extension' in typ or 'nouvelle indication' in typ:return 'Indication extension'
    if typ.startswith('inscription') or 'primo-insc' in typ:return 'Initial listing'
    return 'Other procedure'
def outcome(r,de,typ):
    d=tidy(r.get('decision_simple'))
    if de:
        if d.startswith('Mixed') or '; Non-quantifiable' in d:return 'Mixed by subgroup'
        if d.startswith('Completed'):return 'See resolution'
        if d.startswith('See procedure'):
            return {'Verfahren eingestellt':'Discontinued','wurde freigestellt':'Exempt','Verfahren ausgesetzt':'Suspended','Verfahrensstart verschoben':'Postponed'}.get(r.get('procedure_status'),'In progress')
        if 'deemed established' in d: return 'Extent unspecified'
        if 'non-quantifiable' in d.lower():return 'Non-quantifiable'
        return d or 'Not recorded'
    if typ=='Early access':
        txt=norm(r.get('indication') or d)[:240]
        if re.search(r'refus|defavorabl|non.renouvel|n.est pas',txt):return 'Access refused'
        if re.search('renew|renouvel',txt):return 'Access renewed'
        if re.search('octroye|granted',txt):return 'Access granted'
        return 'Early access'
    if 'reimbursement opinion' in d:return d.split(' ')[0]
    if ';' in tidy(r.get('SMR_rating')):return 'Mixed ratings'
    if norm(r.get('SMR_rating'))=='insuffisant':return 'SMR insufficient'
    asmr=tidy(r.get('ASMR_rating'))
    if re.fullmatch('I|II|III|IV|V',asmr):return 'ASMR '+asmr
    if ';' in asmr:return 'Mixed ratings'
    return {'important':'SMR substantial','modere':'SMR moderate','faible':'SMR low'}.get(norm(r.get('SMR_rating')),'See opinion')
def names(r,de):
    original=tidy(r.get('generic_name'))
    title=tidy(r.get('title_generic_name'))
    inn=original
    issue=''
    if not de and norm(original)=='iohexol' and 'iohexol' not in norm(r.get('source_title')) and 'omnipaque' not in norm(r.get('brand_name')):
        inn=title
        issue='The ingredient field lists iohexol, which is missing from the opinion title. Check the title and original source before use.'
    if inn.lower() in ('n/r','n/a','nr','not specified',''):inn=title
    if not de and title and norm(inn).startswith(norm(title)+' (') and len(title)>=4:inn=title
    inn=re.sub(r'\s*\(\(.*?\)\)','',inn).strip(' /')
    if inn.upper() in ('N/R','N/A','NR'):inn=''
    if norm(inn) in ('trastuzumab deruxtecan','abemaciclib','ado-trastuzumab emtansine','ipilimumab','nivolumab'):inn=norm(inn)
    if inn and inn[0].islower():inn=inn[0].upper()+inn[1:]
    brand=tidy(r.get('brand_name') or r.get('drug_name')).replace('®','').strip()
    if brand.isupper() and len(brand)>4:brand=brand[0]+brand[1:].lower()
    return brand or inn or r['appraisal_id'],inn,issue


def catalog(db,include_markets=True):
    counts=defaultdict(Counter)
    for name,tab in [('groups','gba_subgroups'),('docs','documents'),('ratings','has_ratings'),('costs','gba_treatment_costs'),('econ','economic_findings')]:
        clause=" WHERE institution IN ('HAS','G-BA')" if tab=='documents' else " WHERE institution='HAS'" if name=='econ' else ''
        if name=='docs':
            for ref,link in db.execute('SELECT appraisal_id,source_url FROM documents'+clause):
                if url(link): counts[ref]['docs']+=1
        else:
            for ref,count in db.execute('SELECT appraisal_id,count(*) FROM '+qi(tab)+clause+' GROUP BY appraisal_id'): counts[ref][name]=count
    with_icer={r[0] for r in db.execute("SELECT DISTINCT appraisal_id FROM economic_findings WHERE institution='HAS' AND finding_type='Reported incremental cost-effectiveness ratio' AND typeof(value) IN ('real','integer')")}
    index=[];ids=Counter();stats=Counter();english_refs=translated_refs(db);endpoints=clinical_counts(db)
    for sheet,de in [('G-BA_Recent',True),('HAS_Recent',False)]:
      for r in records(db,sheet):
        a=r['appraisal_id']
        b,inn,warning=names(r,de)
        typ=proc(r,de)
        o=outcome(r,de,typ)
        agency='G-BA' if de else 'HAS'
        ids[a]+=1
        uid=a if ids[a]==1 else a+'~'+str(ids[a])
        links=counts[a]
        source=url(r.get('official_source_url'))
        area=tidy(r.get('therapeutic_area'))
        indication=tidy(r.get('indication'))
        raw=tidy(r.get('source_title'))
        comp=tidy(r.get('comparator_therapy') or r.get('comparator'))
        if comp.startswith('Not applicable'):comp=''
        atc=tidy(r.get('ATC_codes'))
        has_cost=bool(links.get('costs'))
        has_icer=a in with_icer
        has_groups=links['groups']
        has_ratings=links['ratings']
        has_price=r.get('public_pack_price_min_EUR')!=None and not warning
        d=date(r.get('decision_date'))
        entry=dict(id=uid,ref=a,agency=agency,brand=b,inn=inn,day=d,publication=date(r.get('publication_date')),outcome=o,procedure=typ,
                   topic=area,flagged=bool(warning),summary=indication[:720] or raw,terms=' '.join([raw,indication[:1000],atc]).strip(),smr=tidy(r.get('SMR_rating')),asmr=tidy(r.get('ASMR_rating')),
                   docCount=links['docs'],groups=has_groups,ratings=has_ratings,cost=has_cost,icer=has_icer,price=has_price,
                   econ=links['econ'],orphan=tidy(r.get('orphan_status')) in ('1','Yes','ja','True'),url=source,part=len(index)//25)
        if endpoints.get(a):entry['clin']=endpoints[a]
        if tidy(a) in english_refs or any(translate(r.get(k)) for k in EN_FIELDS):entry['en']=True
        index.append(entry)
        stats[agency]+=1;stats['docs']+=entry['docCount'];stats['costs']+=links['costs'];stats['icer']+=int(has_icer);stats['groups']+=has_groups;stats['ratings']+=has_ratings;stats['issues']+=int(bool(warning))
    # The sources added in database versions 2 (Spain, Italy, the Netherlands, Belgium) and 3
    # (Poland, Portugal, Denmark): their own fields.
    marketsDate=''
    if include_markets and db.execute('PRAGMA user_version').fetchone()[0] in (2,3):
        marketsDate=markets_date(db)
        index.extend(market_rows(db,ids,stats,len(index)))
    return dict(marketsDate=marketsDate,asof=db.execute("SELECT value FROM metadata WHERE key='asof'").fetchone()[0],stats=stats,rows=index)

def markets_date(db):
    """When the additional sources were last compiled (the later of the version 2 and 3 dates)."""
    return db.execute("SELECT max(value) FROM metadata WHERE key IN ('markets_asof','three_markets_asof')").fetchone()[0] or ''
def market_rows(db,ids,stats,start=0):
    """Catalog rows of the additional sources; `start` numbers their detail parts."""
    def short(v):
        v=tidy(v)
        return v if len(v)<100 else v[:94].rsplit(' ',1)[0]+'…'
    rows=[]
    found,english=evidence_counts(db),evidence_terms(db)
    for r in db.execute("SELECT * FROM search_catalog WHERE agency NOT IN ('NICE','G-BA','HAS') ORDER BY row_id"):
        a=r['appraisal_id'];agency=r['agency']
        if agency not in MARKETS:continue
        kind=r['record_kind']
        listing=kind=='Reimbursement listing'
        ids[a]+=1
        uid=a if ids[a]==1 else a+'~'+str(ids[a])
        tokens=['brand_name','generic_name','indication','atc_codes','record_kind','source_locator','assessment_type',
                'procedure_id','dossier_id','publication_id','decision_reasoning']
        terms=' '.join([MARKETS[agency][0],MARKETS[agency][1],*(tidy(r[k]) for k in tokens if r[k])])
        aliases=[v for s in (r['brand_name'],r['generic_name']) for v in tidy(s).split(' / ') if v] if listing else []
        entry=dict(id=uid,ref=a,agency=agency,aliases=aliases,brand=short(r['medicine'] or a),inn=short(r['generic_name']),
            day=date(r['record_date']),publication=date(r['publication_date']),outcome=tidy(r['decision_simple']) or 'See source',
            procedure=tidy(r['assessment_type']) or kind,topic=tidy(r['therapeutic_area']),flagged=bool(r['data_quality_note']),
            summary=tidy(r['indication'])[:720],terms=terms,smr='',asmr='',docCount=r['documents'],
            groups=0,ratings=0,cost=False,icer=False,price=listing,econ=0,orphan=False,
            url=market_url(agency,r['source_url']),part=(start+len(rows))//25,international=True,
            kind=kind,dateBasis=r['date_basis'],locator=tidy(r['source_locator']),fullName=MARKETS[agency][1])
        if english.get((agency,a)):entry['terms']+=' '+english[agency,a]   # so an English search finds it
        ev=found.get((agency,a))
        if ev:     # what the record's documents hold (tools/import_evidence.py), for the filters
            entry.update(ev=sum(n for f,n in ev.items() if f!='icer+'),econ=sum(ev.get(f,0) for f in ECONOMIC),icer=ev.get('icer+',0)>0)
            clin=sum(ev.get(f,0) for f in CLINICAL)
            if clin:entry['clin']=clin
        rows.append(entry)
        stats[agency]+=1;stats['docs']+=entry['docCount'];stats['listings']+=int(listing)
        stats['issues']+=int(entry['flagged'])
    return rows

def detail(db,ref):
    def related(sheet):
        sql,p=sheet_select(db,sheet)
        sql=sql.replace(' ORDER BY row_id',(' AND ' if p else ' WHERE ')+'appraisal_id=? ORDER BY row_id')
        for x in db.execute(sql,[*p,ref]): yield {k:v for k,v in dict(x).items() if v is not None}
    owner=db.execute("SELECT agency FROM appraisal_refs WHERE appraisal_id=? AND agency <> 'NICE'",(ref,)).fetchone()
    if not owner:raise ValueError('Unknown appraisal')
    if owner[0] in MARKETS:return market_detail(db,owner[0],ref)
    de=owner[0]=='G-BA'
    r=next(related('G-BA_Recent' if de else 'HAS_Recent'),None)
    if not r: raise ValueError('Unknown appraisal')
    _,_,warning=names(r,de)
    has_price=r.get('public_pack_price_min_EUR') is not None and not warning
    main_record=r
    addons=defaultdict(lambda:defaultdict(list))
    def key(r):return tidy(r.get('appraisal_id'))
    for r in related('Appraisal_Documents'):
        if r.get('Institution') not in ('G-BA','HAS') or not url(r.get('Source_URL')): continue
        a=tidy(r['Appraisal_ID'])
        addons[a]['docs'].append([r.get('Document_Type','Document'),r.get('Document_Title',''),url(r.get('Source_URL')),r.get('language',''),date(r.get('Date'))])
    for r in related('GBA_Subgroups'):
        addons[key(r)]['groups'].append(get(r,'subgroup_id decision_date patient_subgroup comparator_therapy benefit_comparator benefit_extent certainty_raw benefit_conclusion mortality morbidity quality_of_life adverse_events'))
    for r in related('HAS_Ratings'):
        addons[key(r)]['ratings'].append(get(r,'rating_type rating reasoning'))
    for r in related('GBA_Treatment_Costs'):
        addons[key(r)]['costs'].append([r.get(k) for k in 'therapy_label therapy_role annual_cost_lower_EUR annual_cost_upper_EUR document_page resolution_date source_line table_block verification'.split()]+[url(r.get('source_url'))])
    for r in related('GBA_Decision_Passages'):
        addons[key(r)]['passages'].append([r.get('section'),r.get('document_page'),r.get('source_text'),url(r.get('source_url')),date(r.get('resolution_date'))])
    for r in related('Economic_Findings'):
        if r.get('institution','HAS')!='HAS':continue
        addons[key(r)]['econ'].append([r.get(k) for k in 'finding_type value unit document_page section source_context verification'.split()]+[url(r.get('source_url'))])
    

    r=main_record
    links=addons[ref]
    detail=get(r,'indication comparator_therapy comparator decision_reasoning patient_population decision_raw decision_simple added_benefit_assessment assessment_type manufacturer procedure_status price_snapshot_date price_basis generic_name source_title data_quality_note')
    if has_price:detail.update(get(r,'public_pack_price_min_EUR public_pack_price_max_EUR priced_presentation_count'))
    detail.update(links)
    detail.update(warning=warning,pdf=url(r.get('resolution_source_url')))
    cite=citations(db,ref,'G-BA' if de else 'HAS',detail)
    if cite:detail['cite']=cite
    return detail

# ── Where each quoted committee sentence stands in the committee's own PDF ───────────────
# tools/locate_committee_quotes.py fills quote_pages; this turns it into a map per text
# (quotes.page_map) so the browser cites "Opinion, p. 12" rather than the record page.
_citation_cache={}
def citation_index(db):
    """{appraisal: {segment key: (page, page_end, document url)}}; empty before the
    locator has run. Cached per database file and modification time."""
    try:name=db.execute('PRAGMA database_list').fetchone()[2] or ''
    except sqlite3.Error:name=''
    try:stamp=os.stat(name).st_mtime if name else None
    except OSError:stamp=None
    hit=_citation_cache.get(name)
    if hit and hit[0]==stamp and name:return hit[1]
    found=defaultdict(dict);dead=set()
    try:
        for a,h,p,q,u in db.execute('SELECT appraisal_id,segment_hash,page,page_end,document_url FROM quote_pages WHERE page IS NOT NULL'):
            found[a][h]=(p,q or p,u)
        # documents the agency no longer serves: never offered as a source
        dead={u for (u,) in db.execute("SELECT DISTINCT document_url FROM quote_documents WHERE status LIKE 'HTTP 4%'")}
    except sqlite3.OperationalError:pass
    found['']={'dead':dead}
    _citation_cache[name]=(stamp,found)
    return found
def citations(db,ref,agency,detail):
    """{'d': [[url, file], ...], 'o': index of the opinion itself, 'r': [page map of each
    rating's reasoning], 'f': {'decision_reasoning': page map}} or None. 'o' is offered
    as "page not located" when a sentence was not found; there is no other fallback."""
    index=citation_index(db)
    dead=index.get('',{}).get('dead',set())
    cands=[c for c in quotes.candidates(db,ref,agency) if c[0] not in dead]
    if not cands:return None
    got=index.get(ref,{})
    used={v[2] for v in got.values()}
    docs=[(u,n) for u,n in cands if u in used] or []
    # the committee's own document, offered when a sentence's page is not known: never the
    # CEESP economic opinion, which is only searched for excerpts of its own
    own=next((c for c in cands if not re.search(r'ceesp|economique|efficience',c[1],re.I)),None)
    if own and own[0] not in {u for u,_ in docs}:docs.append(own)
    if not docs:return None
    urls=[u for u,_ in docs]
    out={'d':[[u,n] for u,n in docs]}
    if own:out['o']=urls.index(own[0])
    r=[quotes.page_map(x.get('reasoning'),got,urls) for x in detail.get('ratings',[])]
    if any(r):out['r']=r
    m=quotes.page_map(detail.get('decision_reasoning'),got,urls)
    if m:out['f']={'decision_reasoning':m}
    return out
def market_detail(db,agency,ref):
    record=dict(db.execute('SELECT * FROM appraisals WHERE appraisal_id=?',(ref,)).fetchone())
    result={k:record[k] for k in MARKET_COLUMNS if record[k] is not None}
    for k in ('official_source_url','resolution_source_url'):result[k]=market_url(agency,result.get(k))
    links=db.execute("SELECT document_type,document_title,source_url,language,date FROM documents WHERE appraisal_id=? AND institution=? ORDER BY row_id",(ref,agency))
    result.update(warning=tidy(record.get('data_quality_note')),pdf=result['resolution_source_url'],
        docs=[[t,l,link,lang,date(d)] for t,l,link,lang,d in links if market_url(agency,link)])
    ev=market_evidence(db,agency,ref)
    if ev:result['evidence']=ev
    if agency=='INAMI-RIZIV':
        result['prices']=[{k:v for k,v in dict(row).items() if v is not None} for row in db.execute("""SELECT brand_name,presentation,generic_name,inami_code,setting,
            delivery_code,category,public_eur,base_eur,r_base_eur,price_date,tariff_unit,pack_fr,source_url,cnk
            FROM be_reimbursement WHERE appraisal_id=? ORDER BY brand_name,inami_code,delivery_code""",(ref,))]
    return result
ECONOMIC=('icer','threshold','budget_impact','price','treatment_cost','risk_sharing')
CLINICAL=('trial','efficacy','safety','quality_of_life','benefit_rating','evidence_quality')
def evidence_counts(db):
    """{(agency, appraisal_id): {field: items}} from market_evidence; 'icer+' counts ICERs with a figure."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_evidence'").fetchone():return {}
    found=defaultdict(dict)
    for agency,ref,f,n,figures in db.execute("SELECT agency,appraisal_id,field,count(*),sum(value<>'') FROM market_evidence GROUP BY 1,2,3"):
        found[agency,ref][f]=n
        if f=='icer' and figures:found[agency,ref]['icer+']=figures
    return found
def evidence_terms(db,limit=700):
    """{(agency, appraisal_id): English words} from the record's evidence: the populations it
    names and its indication in English, for search (the records themselves are in Polish,
    Danish, Portuguese and other languages)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_evidence'").fetchone():return {}
    words=defaultdict(list)
    for agency,ref,text in db.execute("""SELECT agency,appraisal_id,population FROM market_evidence WHERE population<>''
            UNION SELECT agency,appraisal_id,english FROM market_evidence WHERE field IN ('indication','population') AND english<>''
            ORDER BY 1,2"""):
        words[agency,ref].append(text)
    out={}
    for k,texts in words.items():
        s=' '.join(dict.fromkeys(texts))
        out[k]=s if len(s)<=limit else s[:limit].rsplit(' ',1)[0]
    return out
EVIDENCE_KEYS=(('f','field'),('n','name'),('p','population'),('a','arm'),('m','comparator'),('v','value'),('u','unit'),
    ('c','ci'),('t','timepoint'),('w','view'),('q','quote'),('g','page'),('e','english'),('s','state'),('r','note'))
def market_evidence(db,agency,ref):
    """The evidence read from a record's own PDFs (tools/import_evidence.py): {'docs': [[url,type]],
    'items': [{f,n,p,a,m,v,u,c,t,w,q,g,e,s,r,d}]} with d the index of its document, or None.
    Only documents on the agency's own site are kept."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_evidence'").fetchone():return None
    docs,items=[],[]
    for r in db.execute('SELECT * FROM market_evidence WHERE appraisal_id=? AND agency=? ORDER BY seq',(ref,agency)):
        url=market_url(agency,r['document_url'])
        if not url:continue
        key=[url,r['document_type'] or '']
        if key not in docs:docs.append(key)
        item={k:r[c] for k,c in EVIDENCE_KEYS if r[c] not in (None,'')}
        item['d']=docs.index(key)
        items.append(item)
    return {'docs':docs,'items':items} if items else None
def sections(db,agency,refs=None):
    result={}
    tables=db.execute('SELECT * FROM section_map WHERE agency=? ORDER BY rowid',(agency,))
    for rec in tables:
        name=rec['table_name']
        keys=json.loads(rec['raw_keys'])
        sql='SELECT appraisal_id,'+','.join(map(qi,keys))+' FROM '+qi(name)
        if refs is not None:sql+=' WHERE appraisal_id IN ('+','.join('?' for _ in refs)+')'
        section=rec['section']
        for r in db.execute(sql+' ORDER BY row_id',refs or ()):
            ref=r[0]
            if section=='header':
                h={k:r[k] for k in keys}
                h['hand']=bool(h.get('hand'))
                result[ref]=h if agency=='G-BA' else {}
            else:
                if ref not in result:continue
                result[ref].setdefault(section,[]).append({k:r[k] for k in keys if r[k] is not None or (section=='sources' and (result[ref]['hand'] or k not in {'cost_pages','note','patient_page','price_basis'}))})
    if agency=='G-BA':
        for rec in result.values():
            for name in ('sources','annual','packs','consumption','preparation','services','populations','review'):
                rec.setdefault(name,[])
    else:
        for rec in result.values():rec.setdefault('icer',[])
    return result
def economics(db):
    cfg=json.loads(db.execute("SELECT value FROM metadata WHERE key='econ_config'").fetchone()[0])
    cfg['de']=[r[0] for r in db.execute('SELECT appraisal_id FROM gba_detail_header ORDER BY row_id')]
    cfg['annual']=db.execute('SELECT count(*) FROM gba_detail_annual').fetchone()[0]
    ops={}
    for i,h in enumerate(db.execute('SELECT * FROM has_detail_header ORDER BY row_id')):
        k=h['appraisal_id']
        ratios=[{n:r[n] for n in r.keys() if n not in ('appraisal_id','row_id','source_row') and r[n] is not None}
                for r in db.execute('SELECT * FROM has_detail_icer WHERE appraisal_id=? ORDER BY row_id',(k,))]
        base=next((r for r in ratios if (r.get('outcome_unit') or 'QALY')=='QALY' and (r.get('icer') or 0)>0),None)
        ops[k]=dict(id=k,name=h['name'],date=h['date'],url=h['url'],hand=bool(h['hand']),base=base,
            part='ceesp'+str(i//8),hasIcer=any(r.get('icer') is not None for r in ratios))
    cfg['opinions']=ops
    return cfg
# ── English: a machine translation for reading ─────────────────────────────────
# translate_passages.py in the repo writes translations.json: the English for each
# German or French text, keyed by sha1 of the stripped original (first 16 hex
# characters), the same lookup the Streamlit app uses. Nothing is translated here;
# a text without an entry simply stays in its original language.
TRANSLATIONS=Path(os.environ.get('EMANICA_TRANSLATIONS') or Path(__file__).resolve().parents[1]/'translations.json')
EN_FIELDS='indication comparator_therapy comparator decision_reasoning patient_population decision_raw added_benefit_assessment'.split()
EN_GROUP='patient_subgroup comparator_therapy benefit_comparator benefit_conclusion mortality morbidity quality_of_life adverse_events'.split()
_translations=None
def translations():
    global _translations
    if _translations is None:
        try:
            raw=json.loads(TRANSLATIONS.read_text(encoding='utf-8'))
            _translations={k:v for k,v in raw.items() if isinstance(v,str) and v.strip() and not v.startswith('__ERROR__')} if isinstance(raw,dict) else {}
        except (OSError,ValueError):
            _translations={}
    return _translations
# About one cached translation in eight is unusable: the original handed back, text
# left in German or French, the model's own remarks ('Wait, the target language
# is English...'), another script, or a length that points to a cut or garbled
# answer. Those are not shown; the original stays on screen instead.
_STOP={'en':set('the of and to in for with is are be this that which as on by from an not has have been was were or at it'.split()),
       'de':set('der die das und ist für nicht den dem des ein eine einer mit von zu im auf bei wird werden sind sich als oder durch'.split()),
       'fr':set('le la les des est pour dans une un du de et par sur au aux ce cette qui que sont été avec plus ou en'.split())}
_WORDS=re.compile(r"[a-zà-öø-ÿ]+",re.I)
_CHATTER=re.compile(r"\b(hmm+|wait[,.!—-]|let me\b|i'?ll\b|i will (?:now )?(?:translate|produce|provide)|here(?: is|'s) the|the (?:english )?translation(?: is)?:|target language|i (?:cannot|can't|apologi[sz]e)|as an ai|sorry)",re.I)
_OTHER_SCRIPT=re.compile('[\u0400-\u04ff\u0590-\u05ff\u0600-\u06ff\u0900-\u097f\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]')
def _same(a,b):return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',a)).strip().lower()==re.sub(r'\s+',' ',unicodedata.normalize('NFKC',b)).strip().lower()
def reliable(src,en):
    """A machine translation worth showing: changed, English, free of the model's
    remarks, in the source's script and of a plausible length."""
    if _same(src,en):return False
    if _CHATTER.search(en) and not _CHATTER.search(src):return False
    if _OTHER_SCRIPT.search(en) and not _OTHER_SCRIPT.search(src):return False
    words=[w.lower() for w in _WORDS.findall(en)]
    if len(words)>=12:
        share={k:sum(w in stop for w in words)/len(words) for k,stop in _STOP.items()}
        if max(share['fr'],share['de'])>=0.06 and max(share['fr'],share['de'])>share['en']:return False
    return not (len(src)>=200 and not 0.45<=len(en)/len(src)<=2.2)
# Stock wording too short to have been sent for translation (translate_passages.py
# skips text under 40 characters) that G-BA and HAS repeat thousands of times.
# Matched whole, with or without the closing full stop. The first five read as the
# Explorer's translateFinding labels in web/records.js.
STOCK={'Es liegen keine bewertbaren Daten vor':'No assessable data',
       'Es liegen keine Daten vor':'No data available',
       'Kein für die Nutzenbewertung relevanter Unterschied':'No difference relevant to the assessment',
       'Keine für die Nutzenbewertung relevanten Unterschiede':'No differences relevant to the assessment',
       'Vorteil im Gesamtüberleben':'Overall survival advantage',
       'Die Daten sind nicht bewertbar':'The data cannot be assessed',
       'Es liegen keine geeigneten Daten vor':'No suitable data available',
       'Es traten keine Todesfälle auf':'No deaths occurred',
       'Keine Daten vorgelegt':'No data submitted',
       'Es wurden keine Daten vorgelegt':'No data were submitted',
       'Keine relevanten Daten vorgelegt':'No relevant data submitted',
       'nicht bewertbar':'not assessable',
       'Beobachtendes Abwarten':'Watchful waiting',
       'Therapie nach ärztlicher Maßgabe':"Therapy according to doctor's instructions",
       'Vitamin-K-Antagonisten':'Vitamin K antagonists',
       'Mise à disposition en ville':'Made available in community pharmacies',
       'Le service médical rendu est important':'The actual clinical benefit is substantial',
       'Le service médical rendu est modéré':'The actual clinical benefit is moderate',
       'Le service médical rendu est faible':'The actual clinical benefit is low',
       'Le service médical rendu est insuffisant':'The actual clinical benefit is insufficient',
       'Sans objet':'Not applicable'}
def stock(text):
    stop=text.endswith('.')
    en=STOCK.get(text[:-1].rstrip() if stop else text)
    return en and en+('.' if stop else '')
def translate(text):
    if not isinstance(text,str) or not text.strip():return None
    text=text.strip()
    en=translations().get(hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]) if translations() else None
    return en if en and reliable(text,en) else stock(text)
def english(db,ref,d=None):
    """The English for one record, lined up with detail(): f (record fields), g (each
    subgroup), r (each rating's reasoning), e (each economic finding's context) and
    p (each decision passage). Empty when nothing on the record is translated."""
    d=d if d is not None else detail(db,ref)
    out={}
    f={k:t for k in EN_FIELDS if (t:=translate(d.get(k)))}
    if f:out['f']=f
    g=[{k:t for k in EN_GROUP if (t:=translate(x.get(k)))} or None for x in d.get('groups',[])]
    if any(g):out['g']=g
    r=[translate(x.get('reasoning')) for x in d.get('ratings',[])]
    if any(r):out['r']=r
    e=[translate(x[5]) for x in d.get('econ',[])]
    if any(e):out['e']=e
    p=[translate(x[2]) for x in d.get('passages',[])]
    if any(p):out['p']=p
    # the pages of the English, read off the original's (quotes.align)
    c=d.get('cite') or {}
    cr=[quotes.align(x.get('reasoning'),r[i],(c.get('r') or [])[i]) if i<len(c.get('r') or []) and r[i] else [] for i,x in enumerate(d.get('ratings',[]))]
    cf={k:m for k in ('decision_reasoning',) if f.get(k) and (m:=quotes.align(d.get(k),f[k],(c.get('f') or {}).get(k)))}
    if any(cr) or cf:out['c']={'r':cr,'f':cf}
    return out
def clinical_counts(db):
    """{appraisal: endpoint tables} from the clinical supplement; empty when it is not attached."""
    import clinical
    try:
        clinical.attach(db)
        return dict(db.execute("SELECT appraisal_id,count(*) FROM clinical.endpoints GROUP BY appraisal_id"))
    except sqlite3.OperationalError:return {}
def translated_refs(db):
    """Appraisal ids with reliable English in a subgroup, rating, decision passage or
    HAS finding: with the record's own fields, what english() can return."""
    out=set()
    for sheet,cols in [('GBA_Subgroups',EN_GROUP),('HAS_Ratings',['reasoning']),('GBA_Decision_Passages',['source_text']),('Economic_Findings',['source_context'])]:
        for r in records(db,sheet):
            if sheet=='Economic_Findings' and r.get('institution','HAS')!='HAS':continue
            a=tidy(r.get('appraisal_id'))
            if a not in out and any(translate(r.get(k)) for k in cols):out.add(a)
    return out
def english_summaries(db):
    """{record: English indication}, for the Search explorer's result cards."""
    out={};ids=Counter()
    for sheet in ('G-BA_Recent','HAS_Recent'):
        for r in records(db,sheet):
            a=r['appraisal_id'];ids[a]+=1
            t=translate(r.get('indication'))
            if t:out[a if ids[a]==1 else a+'~'+str(ids[a])]=tidy(t)[:720]
    return out
# The Transparency Committee's ASMR conclusion names the comparator of its rating
# ('n'apporte pas d'ASMR (V) par rapport à COSENTYX'); other 'par rapport à' clauses in
# the reasoning (trial results, 'supériorité par rapport à l'adalimumab') are kept apart
# as passages to verify, never as the agency comparator.
ASMR_CMP=re.compile(r"(?:service m[ée]dical rendu|\bASMR\b|\bniveau\s+[IV]+\b)[^.;]{0,90}?\bpar rapport (?:à|au|aux|a)\s+(?P<c>[^.;\n]{2,240})",re.I)
ANY_CMP=re.compile(r"\bpar rapport (?:à|au|aux|a)\s+(?P<c>[^.;\n]{2,240})",re.I)
STRATEGY=re.compile(r"(?:service m[ée]dical rendu|\bASMR\b)[^.;]{0,90}?\bdans la strat[ée]gie",re.I)
CLAUSE_END=re.compile(r"\s*,?\s+(?:chez|dans|pour|lorsqu\w*|en termes|en cas|en association|en ajout|en monoth\w*|qui|selon|avec|sur (?:le|la|les)|apr[èe]s|jusqu\w*|au cours|ainsi|compte tenu|notamment|mais|car|alors|du fait|en raison)\b|;|:|\.(?:\s|$)",re.I)
def comparator_clause(text):
    c=re.sub(r"\s+"," ",text).strip()
    m=CLAUSE_END.search(c)
    return (c[:m.start()] if m else c).strip(" ,.’'")[:160]
def has_comparisons(db):
    """{HAS record: {'asmr': [{r: rating, c: comparator clause, q: the sentence}], 'cand': [clauses]}}."""
    out={}
    try:rows=db.execute("SELECT appraisal_id,rating,reasoning FROM has_ratings WHERE rating_type='ASMR' ORDER BY row_id").fetchall()
    except sqlite3.OperationalError:return {}       # a database without the HAS ratings table
    for a,rating,text in rows:
        t=re.sub(r"\s+"," ",str(text or ''));entry=out.setdefault(a,{'asmr':[],'cand':[]})
        formal=[(m.start(),comparator_clause(m.group('c'))) for m in ASMR_CMP.finditer(t)]
        for at,c in formal:
            s0=t.rfind('. ',0,at)+1;s1=t.find('. ',at);snippet=t[s0:(s1+1 if s1>0 else len(t))].strip()
            entry['asmr'].append({'r':str(rating or '').upper()[:4],'c':c,'q':(snippet if len(snippet)<=240 else '…'+t[max(0,at-70):at+160].strip()+'…')})
        if not formal and STRATEGY.search(t):
            m=STRATEGY.search(t);entry['asmr'].append({'r':str(rating or '').upper()[:4],'c':'dans la stratégie thérapeutique (no named comparator)','q':t[max(0,m.start()-40):m.start()+220].strip()})
        taken={c for _,c in formal}
        for m in ANY_CMP.finditer(t):
            c=comparator_clause(m.group('c'))
            if c and c not in taken and c not in entry['cand'] and len(entry['cand'])<3:entry['cand'].append(c)
    return {a:e for a,e in out.items() if e['asmr'] or e['cand']}
def pico_index(db):
    """{record: [comparator, English comparator, [[subgroup, population, English
    population, comparator, English comparator, resolution page], ...], extra]}: the
    wording PICO screening matches besides the catalogue's indication. English only
    where a translation passed reliable(); the original is always there. For HAS
    records, extra holds the ASMR comparisons (has_comparisons)."""
    def pair(val,cap):
        return tidy(val)[:cap],tidy(translate(val) or '')[:cap]
    # G-BA resolution pages per patient group, in the order of the groups ('a', 'b', ...)
    pages={}
    try:detail=db.execute("SELECT appraisal_id,page,comparator FROM gba_detail_populations ORDER BY appraisal_id,`group`,row_id").fetchall()
    except sqlite3.OperationalError:detail=[]          # a database without the G-BA detail tables
    for a,page,cmp_en in detail:
        pages.setdefault(a,[]).append((page,tidy(cmp_en or '')[:400]))
    groups={}
    for g in records(db,'GBA_Subgroups'):
        # long enough for a subgroup's prior-treatment and monotherapy clauses (PICO eligibility)
        pop=pair(g.get('patient_subgroup'),700);cmp=pair(g.get('comparator_therapy') or g.get('benefit_comparator'),400)
        if pop[0] or cmp[0]:groups.setdefault(tidy(g.get('appraisal_id')),[]).append([tidy(g.get('subgroup_id'))[:16],*pop,*cmp])
    for a,gs in groups.items():
        ps=pages.get(a) or []
        if len(ps)==len(gs):                 # one detail row per group: the order lines up
            for g,(page,cmp_en) in zip(gs,ps):
                if not g[4] and cmp_en:g[4]=cmp_en
                g.append(page if isinstance(page,int) else None)
    comparisons=has_comparisons(db)
    out={};ids=Counter()
    for sheet in ('G-BA_Recent','HAS_Recent'):
        for r in records(db,sheet):
            a=r['appraisal_id'];ids[a]+=1
            entry=[*pair(r.get('comparator_therapy') or r.get('comparator'),500),groups.get(tidy(a),[])[:12]]
            if a in comparisons:entry.append(comparisons[a])
            if entry[0] or entry[2] or len(entry)>3:out[a if ids[a]==1 else a+'~'+str(ids[a])]=entry
    return out
def dataset(db,name):
    if name=='english':return english_summaries(db)
    if name=='pico':return pico_index(db)
    if re.fullmatch('signals|evidence[0-9]{1,2}',name):
        import clinical
        return clinical.dataset(db,name)
    if name=='catalog':return catalog(db)
    if name=='economics':return economics(db)
    if name=='history':return sections(db,'G-BA')
    if re.fullmatch('ceesp[0-9]{1,5}',name):
        ids=[r[0] for r in db.execute('SELECT appraisal_id FROM has_detail_header ORDER BY row_id LIMIT 8 OFFSET ?',(int(name[5:])*8,))]
        if ids:return sections(db,'HAS',ids)
    raise ValueError('Unknown data section')
