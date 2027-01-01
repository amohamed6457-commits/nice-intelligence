"""Operations exposed by the single-user database manager."""
from store import *
import time, urllib.parse, hashlib

PROTECTED = {'source_row','row_id','open_source','search_blob'}
KEYS = {'agency','appraisal_id','institution','price_id'}
HIDDEN = {'open_source','search_blob'}
class Conflict(Exception):pass
def tables(db):return ['be_prices']+list(dict.fromkeys(SHEETS.values()))+[r[0] for r in db.execute('SELECT table_name FROM section_map ORDER BY rowid')]
def constraints(table):
    return ['appraisal_id','agency','drug_name'] if table=='appraisals' else {
        'be_prices':'appraisal_id chapter paragraph inami_code brand_name delivery_code source_url'.split(),
        'documents':['institution','appraisal_id','source_url','document_type'],
        'has_price_links':['price_id','appraisal_id'],'has_public_prices':['price_id','medicine_name'],
        'economic_findings':['appraisal_id','institution','finding_type'],
        'has_detail_header':['appraisal_id','name','url'],'gba_detail_header':['appraisal_id','medicine'],
        'gba_detail_sources':['appraisal_id','url'],
    }.get(table,[])
def schema(db,tab):
    if tab not in tables(db):raise ValueError('Unknown table')
    return {r[1]:r[2] for r in db.execute('pragma table_info('+qi(tab)+')')}
def cols_for(db,agency):
    if agency in MARKETS:return MARKET_COLUMNS
    sheet=next((k for k,v in AGENCIES.items() if agency==v),None)
    if not sheet:raise ValueError('Unknown agency')
    return ['agency']+[slug(k) for k in json.loads(db.execute('SELECT headers FROM import_log WHERE sheet=?',(sheet,)).fetchone()[0])]
def metadata(db):
    tabs=tables(db)
    full={}
    for tab in tabs:
        c=schema(db,tab)
        full[tab]={'count':db.execute('select count(*) from '+qi(tab)).fetchone()[0],'fields':c,
            'required':list(dict.fromkeys(constraints(tab)+[k for k in c if k in KEYS])),
            'fts':bool(db.execute("select 1 from sqlite_master where name=?",(tab+'_fts',)).fetchone())}
    return dict(tables=full,agency={a:cols_for(db,a) for a in [*AGENCIES.values(),*MARKETS]},
        markets=MARKETS,markets_asof=db.execute("SELECT value FROM metadata WHERE key='markets_asof'").fetchone()[0],
        three_markets_asof=(db.execute("SELECT value FROM metadata WHERE key='three_markets_asof'").fetchone() or [None])[0],
        kinds=[r[0] for r in db.execute("SELECT DISTINCT record_kind FROM search_catalog ORDER BY 1")],
        counts=[dict(r) for r in db.execute('SELECT * FROM coverage_by_agency')],
        asof=db.execute("SELECT value FROM metadata WHERE key='asof'").fetchone()[0],
        changes=db.execute('SELECT count(*) FROM changes').fetchone()[0],
        views=[r[0] for r in db.execute("select name from sqlite_master where type='view'")],
        issues=db.execute('SELECT count(*) FROM import_issues').fetchone()[0])
def version(db,table,rid):
    return db.execute('SELECT coalesce(max(change_id),0) FROM changes WHERE table_name=? AND row_id=?',(table,rid)).fetchone()[0]
def item(db,table,rid):
    fields=schema(db,table)
    row=db.execute('SELECT * FROM '+qi(table)+' WHERE row_id=?',(rid,)).fetchone()
    if not row:raise ValueError('Record not found')
    data=dict(row)
    ref=data.get('appraisal_id')
    agency=db.execute('select agency from appraisal_refs where appraisal_id=?',(ref,)).fetchone()
    agency=agency[0] if agency else None
    counts={}
    if table=='appraisals':
        for t in tables(db):
            if t=='be_prices' and agency!='INAMI-RIZIV': continue
            if t=='appraisals' or 'appraisal_id' not in schema(db,t): continue
            if t.startswith('gba_') and agency!='G-BA' or t.startswith('has_') and agency!='HAS':continue
            n=db.execute('SELECT count(*) FROM '+qi(t)+' WHERE appraisal_id=?',(ref,)).fetchone()[0]
            if n:counts[t]=n
    return {'row':data,'agency':agency,'version':version(db,table,rid),'links':counts}
def browse(db,q):
    table=q.get('table','appraisals')
    fields=schema(db,table)
    page=max(1,min(int(q.get('page','1')),1000000))
    where=[];bind=[];limit=25
    if table=='appraisals':
        source='search_catalog'
        selected='row_id,agency,appraisal_id,medicine,generic_name,indication,decision_simple,decision_date,decision_year,detailed,documents,record_date,date_basis,record_kind,assessment_type,source_locator'
        if q.get('agency'):
            where.append('agency=?');bind.append(q['agency'])
        if q.get('kind'):where.append('record_kind=?');bind.append(q['kind'])
        if q.get('detailed')=='1':where.append('detailed=1')
        if q.get('year'):
            where.append("(substr(record_date,1,4)=? OR (instr(decision_date,char(10))>0 AND instr(decision_date,char(10)||?||'-')>0))");bind.extend((q['year'],q['year']))
    else:
        source=qi(table)
        selected=','.join(qi(k) for k in fields if k not in {'source_row','open_source'})
    for key in ['appraisal_id','price_id']:
        if q.get(key) and key in fields:
            where.append(key+'=?');bind.append(q[key])
    order="CASE WHEN record_kind='Reimbursement listing' THEN 1 ELSE 0 END,record_date DESC,row_id DESC" if table=='appraisals' else 'row_id'
    value=q.get('q','').strip()[:180]
    if re.fullmatch('CT-\\d+',value,re.I) and not db.execute('SELECT 1 FROM appraisal_refs WHERE appraisal_id=?',(value.upper(),)).fetchone():
        value='CT - '+value[3:]
    if value and 'appraisal_id' in fields and re.fullmatch(r'(?:TA|HST|CT - |CT[-_]|HAS-|AP|D-|GBA-PROC-|CIPM-|MOH-|AEMPS-|ZIN-|AIFA-|BE-)\S+',value,re.I) and db.execute("SELECT 1 FROM appraisal_refs WHERE appraisal_id=? COLLATE NOCASE",(value,)).fetchone():
        where.append("appraisal_id=? COLLATE NOCASE");bind.append(value)
    elif value and db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table+'_fts',)).fetchone():
        terms=search_terms(value)
        if not terms:raise ValueError('Enter a word or a number.')
        ft=qi(table+'_fts')
        where.append(f'row_id IN (SELECT rowid FROM {ft} WHERE {ft} MATCH ?)')
        bind.append(terms)
        if 'appraisal_id' in fields:
            order='(appraisal_id=? COLLATE NOCASE) DESC,'+order
    elif value:
        search_cols=[k for k in fields if k not in HIDDEN|{'source_row'}]
        where.append('('+' OR '.join("instr(lower(cast("+qi(k)+" as text)),lower(?))>0" for k in search_cols)+')')
        bind.extend([value]*len(search_cols))
    clause=' FROM '+source+(' WHERE '+' AND '.join(where) if where else '')
    total=db.execute('SELECT count(*)'+clause,bind).fetchone()[0]
    if order.startswith('('): bind.append(value)
    data=db.execute('SELECT '+selected+clause+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*bind,limit,(page-1)*limit))
    return {'rows':[dict(r) for r in data],'total':total,'page':page,'size':limit}
def clean_value(k,v,t):
    if v is None or v=='':return None
    if isinstance(v,(list,dict)):raise ValueError('Expected an individual value')
    val=str(v).strip()
    if len(val)>250000:raise ValueError('Value is too long')
    if t in ('REAL','INTEGER'):
        try:n=float(val)
        except ValueError:raise ValueError('Enter a valid number for '+k)
        if not math.isfinite(n) or abs(n)>1e16 or (t=='INTEGER' and n!=int(n)):raise ValueError('Invalid number for '+k)
        return int(n) if t=='INTEGER' else n
    if (k.endswith('_url') or k=='url') and val:
        parsed=urllib.parse.urlparse(val)
        if parsed.scheme not in {'http','https'} or not parsed.hostname:raise ValueError('Enter a complete web address for '+k)
    if k in {'decision_date','publication_date','resolution_date','price_date','price_snapshot_date','opinion_date','expiry_date','economic_opinion_date','appraisal_date','procedure_start_date','valid_until','admission_date'} and val:
        datetime.date.fromisoformat(val)
    if k=='appraisal_id' and not re.fullmatch(r'(?:[A-Za-z0-9_.-]{1,100}|CT - [0-9]+)',val):raise ValueError('Use a valid appraisal ID')
    return val or None
def save(db,payload):
    if db.in_transaction:raise ValueError('Unexpected transaction')
    db.execute('BEGIN IMMEDIATE')
    table=payload['table'];rid=payload.get('row_id')
    fields=schema(db,table)
    raw=payload['fields']
    if not isinstance(raw,dict) or not raw:raise ValueError('No changed fields')
    reason=str(payload.get('reason') or '').strip()
    if not reason or len(reason)>500:raise ValueError('Give a short reason or source for this change.')
    allowed=set(fields)-PROTECTED
    previous={}
    if rid:
        previous=item(db,table,rid)['row']
        if version(db,table,rid)!=payload.get('version'):raise Conflict('This row has changed. Reopen it before saving.')
        allowed-=KEYS
    if table=='appraisals':
        agency=previous.get('agency') or raw.get('agency')
        allowed.intersection_update(cols_for(db,agency))
    if not set(raw)<=allowed:raise ValueError('Unsupported field or protected key')
    changed={k:clean_value(k,v,fields[k]) for k,v in raw.items()}
    merged={**previous,**changed}
    if rid:
        changed={k:v for k,v in changed.items() if previous.get(k)!=v}
        if not changed: raise ValueError('No values changed.')
    for k in set(constraints(table))|(KEYS&set(fields)):
        if not merged.get(k) and (not rid or k in changed):raise ValueError('Missing '+k)
    if not rid and not any(k not in KEYS and v is not None for k,v in changed.items()) and table!='has_price_links': raise ValueError('Enter at least one value for the row.')
    if 'hand' in changed and changed['hand'] not in (0,1,None):raise ValueError('Use 0 or 1 for hand-coded.')
    if table=='appraisals' and not rid:
        pattern={'NICE':r'(?:TA|HST)\d+','G-BA':r'(?:D-|GBA-PROC-)\d+(?:[A-Za-z_-]\w*)?','HAS':r'(?:CT[-_]|HAS-|AP|CT - )[A-Za-z0-9_.-]+'}
        pattern.update({a:prefix+'[A-Za-z0-9_.-]+' for a,prefix in zip(
            ['AEMPS','MoH-ES','AIFA','ZIN','INAMI-RIZIV','AOTMiT','INFARMED','Medicinrådet'],['AEMPS-','(?:MOH|CIPM)-','AIFA-','ZIN-','BE-','PL-','PT-','DK-'])})
        if not re.fullmatch(pattern[agency],merged['appraisal_id']):raise ValueError('Check the appraisal ID and agency.')
        compact_id=merged['appraisal_id'].replace(' ','')
        if agency=='HAS' and db.execute("SELECT 1 FROM appraisal_refs WHERE replace(appraisal_id,' ','')=? COLLATE NOCASE",(compact_id,)).fetchone():
            raise ValueError('This HAS ID is already present. Open the existing record to edit it.')

    if 'appraisal_id' in fields and table!='appraisals':
        parent=db.execute('SELECT agency FROM appraisal_refs WHERE appraisal_id=?',(merged['appraisal_id'],)).fetchone()
        if not parent:raise ValueError('Create the appraisal first.')
        if merged.get('institution') and merged['institution']!=parent[0]:raise ValueError('The agency differs from the parent record.')
        for prefix in ('has_detail_', 'gba_detail_'):
            if table.startswith(prefix) and table!=prefix+'header' and not db.execute('select 1 from '+qi(prefix+'header')+' where appraisal_id=?',(merged['appraisal_id'],)).fetchone():
                raise ValueError('Add a detailed economics header for this record first.')
    if table in ('appraisals','documents','be_prices'):
        owner=merged.get('agency') if table=='appraisals' else parent[0]
        if owner in MARKETS:
            for k in ('official_source_url','resolution_source_url','source_url'):
                if merged.get(k) and not market_url(owner,merged[k]):raise ValueError('Use an official HTTPS link for '+owner+'.')
            if table=='appraisals':
                if not merged.get('record_kind') or not merged.get('official_source_url'):raise ValueError('Provide the record type and the official source URL.')
                if rid and previous['record_kind']=='Reimbursement listing' and merged['record_kind']!=previous['record_kind'] and db.execute("SELECT 1 FROM be_prices WHERE appraisal_id=?",(merged['appraisal_id'],)).fetchone():raise ValueError('This paragraph has linked prices.')
                if merged.get('date_basis') not in (None,'Decision','Advice','Publication','Gazette','Meeting','Register date','Effective from','Innovation starts','Year'):
                    raise ValueError('Choose a listed date basis.')
            if table=='be_prices' and owner!='INAMI-RIZIV':raise ValueError('Choose a Belgian reimbursement paragraph.')
    for lo,hi in [('low','high'),('patients_low','patients_high'),('qty_low','qty_high'),('annual_cost_lower_eur','annual_cost_upper_eur'),('public_pack_price_min_eur','public_pack_price_max_eur'),('icer_lower','icer_upper')]:
        if not {lo,hi}.intersection(changed): continue
        if merged.get(lo) is not None and merged.get(hi) is not None and merged[lo]>merged[hi]:raise ValueError('The lower value exceeds the upper value.')
    db.execute('UPDATE edit_context SET reason=?',(reason,))
    if rid:
        db.execute('UPDATE '+qi(table)+' SET '+','.join(qi(k)+'=?' for k in changed)+' WHERE row_id=?',(*changed.values(),rid))
    else:
        rid=db.execute('INSERT INTO '+qi(table)+'('+','.join(map(qi,changed))+') VALUES('+','.join('?' for k in changed)+')',tuple(changed.values())).lastrowid
    db.execute('UPDATE edit_context SET reason=NULL')
    return {'id':rid,'table':table,'version':version(db,table,rid)}

def query(db,sql):
    import clinical
    clinical.attach(db)
    # For local review only. Uses a separate read-only connection, a restricted authorizer, and time/size limits.
    if not isinstance(sql,str) or not re.match(r'^\s*(select|with)\b',sql,re.I) or len(sql)>16000:raise ValueError('Enter one SELECT or WITH query.')
    def guard(action,a,b,dbname,trigger):
        if action in (sqlite3.SQLITE_READ,sqlite3.SQLITE_SELECT,sqlite3.SQLITE_RECURSIVE):return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_FUNCTION and str(b).lower() not in {'load_extension','writefile','readfile','edit','fts3_tokenizer'}:return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_PRAGMA and a in ('data_version','table_info','table_xinfo') and not b:return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if not db.execute('pragma query_only').fetchone()[0]:raise RuntimeError('Use a read-only connection')
    deadline=time.monotonic()+4
    if hasattr(db,'setlimit'):
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,2_000_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH,200)
    db.set_progress_handler(lambda:int(time.monotonic()>deadline),5000)
    db.set_authorizer(guard)
    try:
        cur=db.execute(sql)
        rows=[];chars=0;more=False
        for r in cur:
            if len(rows)>=500 or chars>=1_500_000:more=True;break
            result=[str(x)[:3000] if isinstance(x,(str,bytes)) and len(x)>3000 else x if not isinstance(x,bytes) else '[binary]' for x in r]
            chars+=len(compact(result));rows.append(result)
        return {'rows':rows,'columns':[k[0] for k in cur.description],'more':more}
    finally:
        db.set_authorizer(None);db.set_progress_handler(None,0)
