"""Run smoke tests. All insert/update operations take place on a disposable backup."""
import pathlib, sys, re, sqlite3, tempfile, ast
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from store import *
from maintenance import metadata,browse,item,save,query,Conflict
from explorer import detail,economics,dataset

def attempt(path,change):
    try:
        with opened(path,write=True) as db:save(db,change)
    except (Conflict,ValueError,sqlite3.Error):return
    raise AssertionError('Invalid change was accepted')

def run():
    with tempfile.TemporaryDirectory() as temp:
        with opened() as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            assert db.execute("select count(*) from import_log").fetchone()[0]==15
            counts=metadata(db)
            print('Appraisal coverage',counts['counts'])
            for tab in counts['tables']:
                r=browse(db,{'table':tab})
                assert r['total']==counts['tables'][tab]['count']
            assert browse(db,{'q':'D-155'})['total']==1
            assert browse(db,{'q':'GBA-PROC-1285'})['total']==1
            assert browse(db,{'q':'CT-19781'})['rows'][0]['appraisal_id']=='CT - 19781'
            assert browse(db,{'q':'TA081'})['total']>=16
            assert browse(db,{'q':'trastuzumab deruxtecan'})['total']>0
            assert browse(db,{'q':'D-256','year':'2016'})['total']==1
            assert browse(db,{'q':'D-256','year':'2017'})['total']==1
            assert detail(db,'GBA-PROC-1285') is not None
            assert detail(db,'CT-19944')['docs']
            assert economics(db)['opinions']['CT-19944']
            try:detail(db,'TA081')
            except ValueError:pass
            else:raise AssertionError('NICE must stay out of Explorer')
            examples=re.findall(r'`(SELECT [^`]+)`',(ROOT/'web/database.js').read_text())
            assert len(examples)>=9
            for q in examples: assert query(db,q)['columns']
            for q in ('DELETE FROM appraisals','WITH x AS (SELECT 1) DELETE FROM appraisals','SELECT 1; SELECT 2'):
                try:query(db,q)
                except (ValueError,sqlite3.Error):pass
                else:raise AssertionError('Query restrictions failed')
            target=backup(db,temp)
        print('Tables, source links, IDs, query examples and backup passed.')
        create=dict(table='appraisals',fields=dict(appraisal_id='D-99999889',agency='G-BA',drug_name='Localtest9876',decision_date='2025-11-13',generic_name='Demo9876'),reason='QA copy only')
        with opened(target,True) as db: add=save(db,create)
        with opened(target) as db:
            row=browse(db,dict(q='Localtest9876'))['rows'][0]
            assert row['row_id']==add['id']
            v=item(db,'appraisals',row['row_id'])['version']
        update=dict(table='appraisals',fields={'drug_name':'Changedtest9876'},row_id=add['id'],version=v,reason='Test of the edit log')
        with opened(target,True) as db:save(db,update)
        attempt(target,create)
        attempt(target,{**update,'fields':{'drug_name':'Stale copy'}})
        attempt(target,dict(table='documents',fields=dict(institution='HAS',appraisal_id='D-155',document_type='Test',source_url='https://example.com/test'),reason='Test ID mismatch'))
        attempt(target,dict(table='gba_treatment_costs',fields=dict(appraisal_id='D-155',annual_cost_lower_eur=9,annual_cost_upper_eur=7),reason='Reversed bounds'))
        attempt(target,dict(table='has_price_links',fields=dict(appraisal_id='CT-19944',price_id='absent_id'),reason='Orphan link'))
        with opened(target,True) as db:
            save(db,dict(table='documents',fields=dict(institution='G-BA',appraisal_id='D-99999889',document_type='Test',source_url='https://www.g-ba.de/'),reason='Document test'))
            for x in ('appraisals','documents','has_ratings','gba_decision_passages'):
                ft=qi(x+'_fts')
                db.execute(f"INSERT INTO {ft}({ft},rank) VALUES('integrity-check',1)")
        with opened(target) as db:
            assert not browse(db,{'q':'Localtest9876'})['total']
            assert browse(db,{'q':'Changedtest9876'})['rows'][0]['documents']==1
            assert detail(db,'D-99999889')['docs'][0][2]=='https://www.g-ba.de/'
            change=db.execute("SELECT * FROM changes WHERE reason='Test of the edit log' ORDER BY change_id DESC").fetchone()
            assert change['before_value']=='Localtest9876' and change['after_value']=='Changedtest9876'
            assert db.execute('PRAGMA foreign_key_check').fetchone() is None
        with opened() as db:assert not browse(db,{'q':'Changedtest9876'})['total']
    print('Add, edit, automatic reindexing, linked documents, stale updates, logging and rollback checks passed.')
if __name__=='__main__':run()
