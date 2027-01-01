"""Data layer shared by the desktop app, the one-time importer and the Streamlit adapter."""
import contextlib, datetime, json, math, os, pathlib, re, sqlite3, unicodedata
ROOT = pathlib.Path(__file__).resolve().parent
DB = pathlib.Path(os.environ.get('EMANICA_DB', ROOT/'emanica.db')).expanduser().resolve()
AGENCIES = {'Sheet1':'NICE','HAS_Recent':'HAS','G-BA_Recent':'G-BA'}
SHEETS = {
    **dict.fromkeys(AGENCIES,'appraisals'),
    'Enrichment_Log':'enrichment_log','Tag_Vocabulary':'tag_vocabulary',
    'Appraisal_Documents':'documents','GBA_Subgroups':'gba_subgroups','HAS_Ratings':'has_ratings',
    'HAS_Public_Prices':'has_public_prices','HAS_Price_Links':'has_price_links',
    'Economic_Findings':'economic_findings','HAS_Economic_Pages':'has_economic_pages',
    'GBA_Treatment_Costs':'gba_treatment_costs','GBA_Decision_Passages':'gba_decision_passages','Coverage':'coverage'
}
def qi(s):
    if not re.fullmatch('[A-Za-z_][a-zA-Z_0-9]*',s): raise ValueError('Invalid column or table')
    return '"'+s+'"'
def slug(s):
    return re.sub('[^a-z0-9]+','_',s.lower()).strip('_')
def to_date(v):
    if isinstance(v,datetime.datetime) and v.time()==datetime.time(): return v.date().isoformat()
    if isinstance(v,datetime.date): return v.isoformat()
    return v
def connect(path=None,write=False):
    path=pathlib.Path(path or DB).resolve()
    db=sqlite3.connect(path.as_uri()+('?mode=rw' if write else '?mode=ro'),uri=True,timeout=8)
    db.execute('PRAGMA foreign_keys=ON')
    if db.execute('PRAGMA user_version').fetchone()[0] not in (1,2,3):
        db.close()
        raise RuntimeError('Expected Emanica database version 1, 2 or 3')
    if not write: db.execute('PRAGMA query_only=ON')
    db.row_factory=sqlite3.Row
    return db
@contextlib.contextmanager
def opened(path=None,write=False):
    with contextlib.closing(connect(path,write)) as db:
        with db: yield db
def sheet_select(db,name):
    table=SHEETS[name]
    fields=json.loads(db.execute('select headers from import_log where sheet=?',(name,)).fetchone()[0])
    sql='SELECT '+','.join(qi(slug(x))+' AS "'+x.replace('"','""')+'"' for x in fields)+' FROM '+qi(table)
    return sql+(' WHERE agency=?' if name in AGENCIES else '')+' ORDER BY row_id', ([AGENCIES[name]] if name in AGENCIES else [])
def records(db,name):
    sql,params=sheet_select(db,name)
    for r in db.execute(sql,params):
        yield {k:v for k,v in dict(r).items() if v is not None}
def search_terms(value):
    # Only prefix terms, including hyphenated appraisal identifiers. No FTS operators from user input.
    words=re.findall(r'[^\W_]+',unicodedata.normalize('NFC',value),re.U)[:12]
    return ' AND '.join('"'+v.replace('"','""')+'"*' for v in words)
def compact(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def backup(db,folder=None):
    folder=pathlib.Path(folder or DB.parent/'backups')
    folder.mkdir(parents=True,exist_ok=True)
    dst=folder/('Emanica-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.db')
    with contextlib.closing(sqlite3.connect(dst)) as b:
        db.backup(b)
        if b.execute('pragma quick_check').fetchone()[0]!='ok': raise RuntimeError('Backup check failed')
    return dst

# Preserve the mapping of the original workbook. New source records have their own fields.
MARKETS = {
    'AEMPS': ('Spain', 'AEMPS', 'AEMPS-'),
    'MoH-ES': ('Spain', 'Ministry of Health', 'MOH- or CIPM-'),
    'AIFA': ('Italy', 'AIFA', 'AIFA-'),
    'ZIN': ('Netherlands', 'Zorginstituut Nederland', 'ZIN-'),
    'INAMI-RIZIV': ('Belgium', 'INAMI-RIZIV', 'BE-'),
    # added in database version 3 (Emanica-Europe tools/add_three_markets.py)
    'AOTMiT': ('Poland', 'AOTMiT', 'PL-'),
    'INFARMED': ('Portugal', 'INFARMED', 'PT-'),
    'Medicinrådet': ('Denmark', 'Medicinrådet', 'DK-'),
}
MARKET_COLUMNS = """agency appraisal_id drug_name brand_name generic_name record_kind
 assessment_type indication decision_simple decision_date publication_date procedure_start_date
 date_basis source_locator official_source_url decision_reasoning comparator patient_population
 therapeutic_area manufacturer atc_codes procedure_id dossier_id publication_id procedure_status
 valid_until decision_raw source_excerpt_page therapeutic_need added_benefit_assessment
 evidence_grade price_snapshot_date price_basis priced_presentation_count
 resolution_source_url source_title source_detail_status methodology_note data_quality_note""".split()
MARKET_HOSTS = {
    'AOTMiT': ('bip.aotm.gov.pl','www.bip.aotm.gov.pl'),
    'INFARMED': ('www.infarmed.pt',),
    'Medicinrådet': ('medicinraadet.dk','www.medicinraadet.dk','filer.medicinraadet.dk'),
    'AEMPS': ('www.aemps.gob.es','aemps.gob.es'),
    'MoH-ES': ('www.sanidad.gob.es','sanidad.gob.es','dana.sanidad.gob.es'),
    'AIFA': ('www.aifa.gov.it','aifa.gov.it'),
    'ZIN': ('www.zorginstituutnederland.nl','zorginstituutnederland.nl'),
    'INAMI-RIZIV': ('www.inami.fgov.be','www.riziv.fgov.be','inami.fgov.be','riziv.fgov.be',
                    'webappsa.riziv-inami.fgov.be'),
}
def market_url(agency, value):
    from urllib.parse import urlsplit
    if not isinstance(value,str) or not value or any(c.isspace() for c in value):return ''
    try:
        parts=urlsplit(value)
        if parts.scheme=='https' and parts.netloc.lower() in MARKET_HOSTS.get(agency,()):return value
    except ValueError:pass
    return ''
