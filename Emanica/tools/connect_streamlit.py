"""Write a separate app3_sqlite.py next to the original app3.py. No edits to the old app."""
from pathlib import Path
import argparse, os, sys
def adapt(text,relative):
    start=text.index('DATA_FILE = "NICE_HAS_GBA_updated_')
    end=text.index('# The product name describes',start)
    old=text[start:end]
    if 'def _read_sheet(version, sheet_name):' not in old or 'def data_version():' not in old:
        raise ValueError('The loading code has changed. Inspect the current loader before integrating.')
    mime=next(line for line in old.splitlines() if line.startswith('XLSX_MIME = '))
    replacement=f'''# Local Emanica database. Only the workbook-backed loaders are replaced.
import sys as _emanica_sys
from pathlib import Path as _EmanicaPath
_emanica_sys.path.insert(0,str((_EmanicaPath(__file__).resolve().parent / {relative!r}).resolve()))
from emanica_reader import data_version, read_sheet as _read_sheet, db_path as _db_path
DATA_FILE = str(_db_path())
{mime}
PARQUET_DIR = "data_parquet"

def _parquet_manifest():
    # Only the separate clinical endpoint cache is eligible. Workbook caches are never read.
    return os.path.isfile(os.path.join(PARQUET_DIR,"has_endpoints.parquet"))

'''
    result=text[:start]+replacement+text[end:]
    compile(result,'app3_sqlite.py','exec')
    return result
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app3',type=Path,help='Original local app3.py')
    args=parser.parse_args()
    src=args.app3.resolve()
    base=Path(__file__).resolve().parents[1]
    out=src.with_name('app3_sqlite.py')
    if src.name!='app3.py' or not src.is_file():parser.error('Select app3.py in the original repository.')
    if out.exists():parser.error('app3_sqlite.py already exists. Keep or rename it before making another copy.')
    result=adapt(src.read_text(encoding='utf-8-sig'),os.path.relpath(base,src.parent))
    with out.open('x',encoding='utf8') as fh:fh.write(result)
    print('Created',out)
    print('From your original repository, run: python -m streamlit run app3_sqlite.py')
if __name__=='__main__':main()
