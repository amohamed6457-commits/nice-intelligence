"""Optional drop-in read layer for the current Streamlit app. Imports pandas only inside the adapter."""
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3

def db_path():
    return Path(os.environ.get('EMANICA_DB',Path(__file__).resolve().with_name('emanica.db'))).expanduser().resolve()

def _connection(path):
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=8)
    db.execute('pragma query_only=on')
    return db

def data_version():
    p=db_path()
    stat=p.stat()
    with contextlib.closing(_connection(p)) as db:
        revision=db.execute('SELECT coalesce(max(change_id),0) FROM changes').fetchone()[0]
    return (str(p),stat.st_mtime_ns,stat.st_size,revision)

def read_sheet(version,sheet_name):
    import pandas as pd
    with contextlib.closing(_connection(version[0])) as db:
        db.execute('BEGIN')
        config=db.execute('SELECT destination,headers FROM import_log WHERE sheet=?',(sheet_name,)).fetchone()
        if not config:raise KeyError(sheet_name)
        table,fields=config[0],json.loads(config[1])
        # Only identifier names stored by the migration. Original header case is restored below.
        norm=lambda k:re.sub('[^a-z0-9]+','_',k.lower()).strip('_')
        if not re.fullmatch('[a-z_]+',table):raise ValueError('Invalid table')
        cols=','.join('"'+norm(k)+'"' for k in fields)
        args=[]
        if table=='appraisals':
            args=[{'Sheet1':'NICE','G-BA_Recent':'G-BA','HAS_Recent':'HAS'}[sheet_name]]
        where=' WHERE agency=?' if args else ''
        if table=='documents':where=" WHERE institution IN ('HAS','NICE','G-BA')"
        result=pd.read_sql_query('SELECT '+cols+' FROM "'+table+'"'+where+' ORDER BY row_id',db,params=args)
        result.columns=fields
        if sheet_name=='Sheet1':
            # The original view searches a denormalised workbook field. Refresh that field for edited records.
            changed=[r[0] for r in db.execute("SELECT distinct appraisal_id FROM changes WHERE table_name='appraisals'")]
            mask=result.appraisal_id.isin(changed)|result.search_blob.isna()
            if mask.any():
                result.loc[mask,'search_blob']=result.loc[mask].drop(columns=['search_blob']).fillna('').astype(str).agg(' '.join,axis=1)
            year=pd.to_numeric(result.year.astype(str).str.extract(r'(\d{4})',expand=False),errors='coerce')
            result['year_start']=result.year_start.fillna(year)
            result['year_label']=result.year_label.fillna(result.year)
        # Convert ISO dates only for the adapter. Preserve original multi-date strings.
        for k in ('publication_date','expiry_date','decision_date','price_snapshot_date','procedure_start_date','economic_opinion_date','appraisal_date','resolution_date','AIS_snapshot_date','Date'):
            if k in result:
                s=result[k]
                mask=s.astype(str).str.fullmatch(r'\d{4}-\d{2}-\d{2}')
                if mask.any():
                    if (mask|s.isna()).all():result[k]=pd.to_datetime(s)
                    else:result.loc[mask,k]=pd.to_datetime(s[mask]).astype(object)
        return result

def read_markets(version,agency=None):
    """Selected additional agencies, with record type and date basis for each result."""
    import pandas as pd
    sources=['AEMPS','MoH-ES','AIFA','ZIN','INAMI-RIZIV','AOTMiT','INFARMED','Medicinrådet']
    if agency is not None:
        if agency not in sources:raise ValueError("Unknown new agency")
        sources=[agency]
    with contextlib.closing(_connection(version[0])) as db:
        return pd.read_sql_query('SELECT * FROM search_catalog WHERE agency IN ('+
                                 ','.join('?' for a in sources)+') ORDER BY record_date DESC',db,params=sources)
