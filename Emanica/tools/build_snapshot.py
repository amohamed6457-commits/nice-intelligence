"""Write a new G-BA and HAS data directory for the existing private, static Explorer. No uploads."""
from pathlib import Path
import argparse, gzip, sys, tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from explorer import catalog, detail, dataset, economics
from store import opened,compact

def build(db,folder):
    def write(key,obj):
        (folder/(str(key)+'.bin')).write_bytes(gzip.compress(compact(obj).encode('utf-8'),mtime=0))
    data=catalog(db,include_markets=False)
    config=economics(db)
    authorised={r[0] for r in db.execute("SELECT appraisal_id FROM appraisal_refs WHERE agency IN ('G-BA','HAS')")}
    if any(r['id'] not in authorised for r in data['rows']) or not set(config['de']+list(config['opinions'])).issubset(authorised):
        raise ValueError('Reference outside the permitted agencies')
    chunk={};part=0
    for r in data['rows']:
        if len(chunk)>=(25 if r['agency']=='G-BA' else 150):
            write(part,chunk);chunk={};part+=1
        r['part']=part
        chunk[r['id']]=detail(db,r['id'])
    if chunk:write(part,chunk)
    write('catalog',data)
    write('economics',config)
    write('history',dataset(db,'history'))
    for name in {r['part'] for r in config['opinions'].values()}:write(name,dataset(db,name))
    print('Exported',len(data['rows']),'G-BA and HAS records. Use this snapshot only in a private deployment.')
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path,help='A new directory for the static data files')
    a=p.parse_args()
    target=a.output.resolve()
    if target.exists():p.error('Choose a new directory. Existing snapshots stay untouched.')
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        draft=Path(folder)/'data'
        draft.mkdir()
        with opened() as db:
            db.execute('BEGIN')
            build(db,draft)
        draft.rename(target)
if __name__=='__main__':main()
