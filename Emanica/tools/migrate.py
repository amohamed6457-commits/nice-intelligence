"""One-time migration into a NEW database. Run with openpyxl installed."""
from pathlib import Path
import collections, hashlib, sys, time, re, itertools, argparse, sqlite3, gzip, json, datetime, os, zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from store import *
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from xml.etree import ElementTree as ET
from collections import defaultdict,Counter
def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as fp:
        for block in iter(lambda:fp.read(1024*1024),b''): h.update(block)
    return h.hexdigest()
def affinity(k,types):
    types=types-{'NoneType'}
    if types & {'int','float'} and 'str' in types: return 'BLOB'
    if types=={'bool'}: return 'INTEGER'
    if (types and types<={'int','float'}) or k in {'icer_eur_per_qaly','icer_upper','icer_lower'}:
        return 'REAL' if ('eur' in k or 'icer' in k or 'float' in types or k in ['value','cost_a','cost_b','ly_a','ly_b','qaly_a','qaly_b']) else 'INTEGER'
    return 'TEXT'
def ut(x): return 'NULL' if x is None else "'"+x.replace("'","''")+"'"
def stamp(row):
    vals=[str(int(v)) if isinstance(v,(int,float)) and v==int(v) else repr(v) if isinstance(v,(int,float)) else v for v in row]
    # Prefix numbers to retain the distinction between textual identifiers and numerical values.
    vals=[['n',val] if isinstance(v,(int,float)) else val for v,val in zip(row,vals)]
    return (compact(vals)+'\n').encode('utf8')
def put_rows(db,table,fields,rows):
    db.executemany('INSERT INTO '+qi(table)+'('+','.join(qi(f) for f in fields)+') VALUES('+','.join('?' for _ in fields)+')',rows)
def columns_types(source):
    return {k:affinity(k,t) for k,t in source.items()}
def create_table(db,name,types,extra=()):
    fields=['row_id INTEGER PRIMARY KEY AUTOINCREMENT','source_row INTEGER']
    for k,t in types.items():
        decl=qi(k)+' '+t
        if k=='appraisal_id': decl+=' NOT NULL REFERENCES appraisal_refs(appraisal_id)'
        if k=='price_id': decl+=' NOT NULL '+('UNIQUE' if name=='has_public_prices' else 'REFERENCES has_public_prices(price_id)')
        if k=='agency': decl+=" NOT NULL CHECK(agency IN ('G-BA','NICE','HAS'))"
        if k=='institution': decl+=' NOT NULL'
        fields.append(decl)
    fields.extend(extra)
    if name=='documents': fields.append('FOREIGN KEY(institution,appraisal_id) REFERENCES appraisal_refs(agency,appraisal_id)')
    db.execute('CREATE TABLE '+qi(name)+'('+','.join(fields)+')')
    if name=='appraisals':
        db.execute("""CREATE TRIGGER register_id BEFORE INSERT ON appraisals BEGIN
          INSERT INTO appraisal_refs(agency,appraisal_id) VALUES(NEW.agency,NEW.appraisal_id) ON CONFLICT(agency,appraisal_id) DO NOTHING;
        END""")
        db.execute("CREATE UNIQUE INDEX one_decision ON appraisals(appraisal_id) WHERE agency!='NICE'")
        db.execute("CREATE UNIQUE INDEX one_nice_arm ON appraisals(appraisal_id,coalesce(drug_name,''),coalesce(indication,'')) WHERE agency='NICE'")
    if 'appraisal_id' in types:
        db.execute('CREATE INDEX ix_'+name+'_ref ON '+qi(name)+'(appraisal_id)')
        agency='G-BA' if name.startswith('gba_') else 'HAS' if name.startswith('has_') else None
        if agency:
            for action in ['INSERT','UPDATE']:
                db.execute(f"""CREATE TRIGGER {name}_{action}_agency BEFORE {action} ON {qi(name)} WHEN
                   (SELECT agency FROM appraisal_refs WHERE appraisal_id=NEW.appraisal_id) IS NOT '{agency}'
                   BEGIN SELECT RAISE(ABORT,'Agency mismatch'); END""")
    if 'price_id' in types and name!='has_public_prices':
        db.execute('CREATE INDEX ix_'+name+'_price ON '+qi(name)+'(price_id)')
    if name=='appraisals':
        db.execute('CREATE INDEX ix_agency_date ON appraisals(agency,decision_date)')
        db.execute('CREATE INDEX ix_brand ON appraisals(brand_name COLLATE NOCASE)')
        db.execute('CREATE INDEX ix_drug ON appraisals(generic_name COLLATE NOCASE)')
    if name=='documents': db.execute('CREATE INDEX ix_doc_kind ON documents(institution,document_type)')
    if name=='economic_findings': db.execute('CREATE INDEX ix_econ_kind ON economic_findings(finding_type,value)')
    if name=='gba_treatment_costs': db.execute('CREATE INDEX ix_therapy ON gba_treatment_costs(therapy_label COLLATE NOCASE)')
def bootstrap(db,src,asof):
    db.executescript("""
      PRAGMA user_version=1;
      PRAGMA foreign_keys=ON;
      CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
      CREATE TABLE import_log(sheet TEXT PRIMARY KEY,destination TEXT,headers TEXT,rows_loaded INTEGER,sha256 TEXT);
      CREATE TABLE import_issues(sheet TEXT,source_row INTEGER,field_name TEXT,detail TEXT);
      CREATE TABLE appraisal_refs(agency TEXT NOT NULL,appraisal_id TEXT PRIMARY KEY NOT NULL,UNIQUE(agency,appraisal_id));
      CREATE TABLE section_map(table_name TEXT PRIMARY KEY,agency TEXT,section TEXT,raw_keys TEXT,rows_loaded INTEGER);
      CREATE TABLE changes(change_id INTEGER PRIMARY KEY,changed_at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        action TEXT, table_name TEXT,row_id INTEGER,appraisal_id TEXT,field_name TEXT,before_value,after_value,reason TEXT);
      CREATE INDEX change_record ON changes(table_name,row_id,change_id);
      CREATE TABLE edit_context(singleton INTEGER PRIMARY KEY CHECK(singleton=1),reason TEXT);
      INSERT INTO edit_context VALUES(1,NULL);
    """)
    db.executemany('INSERT INTO metadata VALUES(?,?)', [('source_file',src.name),('source_sha256',digest(src)),('asof',asof),('schema','1')])
def migrate_book(db,path):
    b=load_workbook(path,read_only=True,data_only=True)
    if set(b.sheetnames)!=set(SHEETS): raise ValueError('Workbook schema changed. Review sheet mapping.')
    hdr={}; sets={};types=defaultdict(lambda:defaultdict(set))
    for sn in SHEETS:
        name=SHEETS[sn]
        sheet=b[sn]
        it=sheet.iter_rows(); heading=list(v.value for v in next(it))
        while heading and heading[-1] is None: heading.pop()
        fields=[slug(k) for k in heading]
        assert len(set(fields))==len(fields) and all(fields),sn
        hdr[sn]=heading
        if sn in AGENCIES: types[name]['agency'].add('str')
        for k in fields: types[name][k]
        vals=[]
        for num,items in enumerate(it,2):
            if any(x.value is not None for x in items[len(fields):]): raise ValueError('Data outside header')
            line=tuple(to_date(x.value) for x in items[:len(fields)])
            if all(v is None for v in line): continue
            for k,v,c in zip(fields,line,items):
                if c.data_type=='e': db.execute('INSERT INTO import_issues VALUES(?,?,?,?)',(sn,num,k,v))
                if v is not None: types[name][k].add(type(v).__name__)
            vals.append((num,*line))
        sets[sn]=vals
        print(sn,len(vals),flush=True)
    b.close()
    for table in types:
        extra=['UNIQUE(agency,source_row)','FOREIGN KEY(agency,appraisal_id) REFERENCES appraisal_refs(agency,appraisal_id)'] if table=='appraisals' else ['UNIQUE(source_row)']
        create_table(db,table,columns_types(types[table]),extra)
    for sn,table in SHEETS.items():
        rows=sets.pop(sn)
        fields=['source_row']+[slug(k) for k in hdr[sn]]
        if sn in AGENCIES:
            put_rows(db,table,['agency']+fields,((AGENCIES[sn],*r) for r in rows))
        else: put_rows(db,table,fields,rows)
        h=hashlib.sha256()
        for r in rows: h.update(stamp(r))
        db.execute('INSERT INTO import_log VALUES (?,?,?,?,?)',(sn,table,compact(hdr[sn]),len(rows),h.hexdigest()))
        sql,params=sheet_select(db,sn)
        read=hashlib.sha256()
        for r in db.execute(sql.replace('SELECT ','SELECT source_row,',1),params): read.update(stamp(r))
        if h.digest()!=read.digest(): raise ValueError('Round trip mismatch '+sn)
    # Fail safely if workbook formulas start calculating values beyond source-link labels.
    z=zipfile.ZipFile(path)
    for i,sn in enumerate(b.sheetnames,1):
        xml=z.read('xl/worksheets/sheet%d.xml'%i)
        f=re.findall(rb'<f(?: |>)',xml)
        if not f: continue
        col=get_column_letter(hdr[sn].index('Open_source')+1)
        formula_cols=re.findall(rb'<c r="([A-Z]+)\d+"[^>]*><f(?: |>)',xml)
        if len(f)!=len(formula_cols) or set(formula_cols)!={col.encode()} or any(not s.startswith(b'HYPERLINK(') for s in re.findall(rb'<f[^>]*>([^<]+)</f>',xml)):
            raise ValueError('Review formula handling for '+sn)
    z.close()
    print('All sheet row digests matched.',flush=True)
def add_sections(db,root):
    def load(name):
        with gzip.open(root/(name+'.bin'),'rt',encoding='utf-8') as f:return json.load(f)
    index=load('economics')
    grouped=defaultdict(list)
    db.execute("INSERT INTO metadata VALUES('econ_config',?)",(compact({k:index[k] for k in ('dates','schema','stop')}),))
    for k,v in load('history').items():
        grouped[('G-BA','header')].append((k,{key:value for key,value in v.items() if not isinstance(value,list)}))
        for section,items in v.items():
            if isinstance(items,list):grouped[('G-BA',section)].extend((k,r) for r in items)
    cache={}
    for k,v in index['opinions'].items():
        if v['part'] not in cache:cache[v['part']]=load(v['part'])
        grouped[('HAS','header')].append((k,{key:value for key,value in v.items() if key not in ('id','base','hasIcer','part')}))
        for section,items in cache[v['part']][k].items():
            grouped[('HAS',section)].extend((k,r) for r in items)
    for (agency,section),rs in grouped.items():
        name=('gba_detail_' if agency=='G-BA' else 'has_detail_')+section
        data=defaultdict(set)
        for k,r in rs:
            for key,v in r.items(): data[key].add(type(v).__name__)
        keys=list(data)
        typ=columns_types(data)
        fields={'appraisal_id':'TEXT'}
        for k in keys:
            if k in ('page','decision_page','patient_page','pages','count_low','count_high') and typ[k]=='INTEGER':pass
            elif typ[k]=='INTEGER' and k!='hand':typ[k]='REAL'
            fields[k]=typ[k]
        create_table(db,name,fields,['UNIQUE(appraisal_id)'] if section=='header' else [])
        put_rows(db,name,list(fields),((k,*[r.get(a) for a in keys]) for k,r in rs))
        db.execute('INSERT INTO section_map VALUES(?,?,?,?,?)',(name,agency,section,compact(keys),len(rs)))
        for (ref,r),out in zip(rs,db.execute('SELECT '+','.join(map(qi,fields))+' FROM '+qi(name)+' ORDER BY row_id')):
            if tuple(out)!=(ref,*[r.get(a) for a in keys]):raise ValueError((name,ref))
    print('Economics rows',sum(map(len,grouped.values())),flush=True)

FTS = {
 'appraisals':'appraisal_id drug_name brand_name generic_name indication therapeutic_area decision_simple comparator_therapy comparator source_title title_generic_name atc_codes',
 'documents':'appraisal_id document_title document_type',
 'gba_decision_passages':'appraisal_id source_text section',
 'has_economic_pages':'appraisal_id source_text section',
 'has_ratings':'appraisal_id rating_type rating reasoning',
 'gba_subgroups':'appraisal_id patient_subgroup comparator_therapy benefit_conclusion quality_of_life',
 'economic_findings':'appraisal_id finding_type source_context',
 'gba_treatment_costs':'appraisal_id therapy_label source_line',
 'has_public_prices':'price_id medicine_name pack_description cip13'
}
def index_table(db,table,fields):
    t=qi(table)
    ft=qi(table+'_fts')
    keys=','.join(map(qi,fields))
    db.execute(f"""CREATE VIRTUAL TABLE {ft} USING fts5({keys}, content='{table}', content_rowid='row_id', tokenize='unicode61 remove_diacritics 2')""")
    db.execute(f"""INSERT INTO {ft}({ft}) VALUES ('rebuild')""")
    new=','.join('NEW.'+qi(k) for k in fields)
    old=','.join('OLD.'+qi(k) for k in fields)
    ins=f'INSERT INTO {ft}(rowid,{keys}) VALUES(NEW.row_id,{new});'
    rem=f"INSERT INTO {ft}({ft},rowid,{keys}) VALUES('delete',OLD.row_id,{old});"
    for action,body in [('INSERT',ins),('UPDATE',rem+ins),('DELETE',rem)]:
        db.execute(f'CREATE TRIGGER {table}_fts_{action} AFTER {action} ON {t} BEGIN {body} END')
    db.execute(f"""INSERT INTO {ft}({ft},rank) VALUES('integrity-check',1)""")
def audit(db,name):
    # Store one event per changed field, including direct SQL updates. Additions are logged once.
    fields=[c[1] for c in db.execute(f'PRAGMA table_info({qi(name)})')]
    locked=[k for k in fields if k in ('agency','institution','appraisal_id','row_id','price_id','source_row')]
    db.execute('CREATE TRIGGER '+name+'_keys BEFORE UPDATE ON '+qi(name)+' WHEN '+
               ' OR '.join('OLD.'+qi(k)+' IS NOT NEW.'+qi(k) for k in locked)+
               " BEGIN SELECT RAISE(ABORT,'Stable key cannot be changed'); END")
    ref='NEW.appraisal_id' if 'appraisal_id' in fields else 'NULL'
    into="INSERT INTO changes(action,table_name,row_id,appraisal_id,field_name,before_value,after_value,reason) "
    why="(SELECT reason FROM edit_context WHERE singleton=1)"
    db.execute(f"""CREATE TRIGGER {name}_new AFTER INSERT ON {qi(name)}
      BEGIN {into} VALUES('add','{name}',NEW.row_id,{ref},NULL,NULL,NULL,{why}); END""")
    # Require an explicit migration for removals. Normal maintenance is additive.
    db.execute(f"""CREATE TRIGGER {name}_keep BEFORE DELETE ON {qi(name)}
      BEGIN SELECT RAISE(ABORT,'Use the maintenance tools. Record deletion is disabled.'); END""")
    checks=[]
    for key in fields:
        if key in locked:continue
        k=qi(key)
        checks.append(f"{into} SELECT 'edit','{name}',NEW.row_id,{ref},'{key}',OLD.{k},NEW.{k},{why} WHERE OLD.{k} IS NOT NEW.{k};")
    db.execute(f'CREATE TRIGGER {name}_edit AFTER UPDATE ON '+qi(name)+' BEGIN '+''.join(checks)+' END')
def finish(db):
    tables=list(dict.fromkeys(SHEETS.values()))+[a[0] for a in db.execute('SELECT table_name FROM section_map')]
    for table in tables:
        audit(db,table)
        if table in FTS:index_table(db,table,FTS[table].split())
    for sn,agency in AGENCIES.items():
        sql,params=sheet_select(db,sn)
        db.execute('CREATE VIEW '+('gba' if agency=='G-BA' else agency.lower())+'_appraisals AS '+sql.replace('=?','='+ut(agency)))
    db.executescript("""
      CREATE VIEW search_catalog AS
      SELECT a.row_id,a.agency,a.appraisal_id,coalesce(nullif(a.brand_name,''),a.drug_name,a.generic_name) AS medicine,
        a.drug_name,a.brand_name,a.generic_name,a.indication,a.therapeutic_area,a.decision_simple,
        a.decision_date,coalesce(substr(a.decision_date,1,4),cast(a.year_start as text)) AS decision_year,
        coalesce(a.comparator_therapy,a.comparator) AS comparator,a.smr_rating,a.asmr_rating,
        coalesce(a.official_source_url,a.url) AS source_url,
        (SELECT count(*) FROM documents d WHERE d.appraisal_id=a.appraisal_id) AS documents,
        (EXISTS(SELECT 1 FROM has_detail_header hh WHERE hh.appraisal_id=a.appraisal_id)
         OR EXISTS(SELECT 1 FROM gba_detail_header gh WHERE gh.appraisal_id=a.appraisal_id)) AS detailed
      FROM appraisals a;
      CREATE VIEW pack_prices AS
      SELECT l.appraisal_id,l.match_basis,l.price_timing,p.* FROM has_price_links l JOIN has_public_prices p ON p.price_id=l.price_id;
      CREATE VIEW ceesp_results AS SELECT h.name,h.date,h.url,h.hand,m.*
        FROM has_detail_model_result m JOIN has_detail_header h ON h.appraisal_id=m.appraisal_id;
      CREATE VIEW german_annual_costs AS SELECT h.medicine,h.hand,a.* FROM gba_detail_annual a
        JOIN gba_detail_header h ON a.appraisal_id=h.appraisal_id;
      CREATE VIEW coverage_by_agency AS SELECT agency,count(*) AS rows,count(distinct appraisal_id) AS guidance_ids,
        sum(detailed) AS detailed_rows FROM search_catalog GROUP BY agency;
      CREATE INDEX price_history ON gba_detail_annual(item COLLATE NOCASE,resolution);
      CREATE INDEX model_results ON has_detail_model_result("use",icer_qaly);
      ANALYZE;
    """)
    db.commit()
    if db.execute('pragma foreign_key_check').fetchone(): raise ValueError('Relationship failure')
    if db.execute('pragma integrity_check').fetchall()!=[('ok',)]: raise ValueError('Integrity failure')
    print('Verified',db.execute('SELECT * FROM coverage_by_agency').fetchall())
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('xlsx',type=Path);p.add_argument('index',type=Path,help='Emanica private UI data directory with the economic .bin files')
    p.add_argument('out',type=Path);p.add_argument('--asof',required=True,type=datetime.date.fromisoformat)
    a=p.parse_args()
    if a.out.exists(): p.error('Choose a new filename. Existing databases are never overwritten.')
    tmp=a.out.with_suffix('.building')
    with tmp.open('xb'):pass
    with contextlib.closing(sqlite3.connect(tmp)) as db:
        bootstrap(db,a.xlsx,a.asof.isoformat())
        migrate_book(db,a.xlsx)
        add_sections(db,a.index)
        finish(db)
    os.link(tmp,a.out)
    tmp.unlink()
if __name__=='__main__':main()
