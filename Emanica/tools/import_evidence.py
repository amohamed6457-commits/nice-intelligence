"""Load the evidence read from the pilot markets' PDFs into the database.

The engine's Claude batch step (Emanica-Europe/Engine, claude_batch.py) writes
Emanica-evidence-final.csv: one row per item read from a record's own PDF, with its
quote, page, value and English rendering, and its final state once the review is
applied. This keeps the usable rows (verified by the checks, accepted or corrected in
review) in the table market_evidence, replacing what an earlier import put there, so
the local Explorer shows them and the site publishes them inside the encrypted pilot
files. Rows removed in review, gaps and rows still to review are left out. A corrected
row keeps the reviewer's note: its quote is the one first read, which may not support the
corrected value, so the Explorer shows the note first.

    py -3 Emanica\\tools\\import_evidence.py --db C:\\Users\\you\\Emanica-data\\emanica.db --csv <Emanica-evidence-final.csv>

Only the pilot agencies are read (never NICE), only records the database holds, and
only documents on the agency's own site. The CSV stays where it is; nothing goes in
the repository.
"""
import argparse, csv, datetime, hashlib, json, pathlib, sqlite3, sys

HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from store import MARKETS, market_url

STATES = {'verified by the checks': 'v', 'accepted in review': 'a', 'corrected in review': 'c'}
FIELDS = {'decision', 'indication', 'population', 'comparator', 'trial', 'efficacy', 'safety', 'quality_of_life',
          'benefit_rating', 'evidence_quality', 'icer', 'threshold', 'budget_impact', 'price', 'treatment_cost',
          'risk_sharing', 'condition', 'uncertainty', 'other'}
LIMITS = {'name': 200, 'population': 400, 'arm': 200, 'comparator': 300, 'value': 120, 'unit': 60, 'ci': 120,
          'timepoint': 120, 'view': 20, 'quote': 800, 'english': 500, 'document_type': 120, 'note': 500}
SCHEMA = """CREATE TABLE market_evidence(
    item_id TEXT PRIMARY KEY, agency TEXT NOT NULL, appraisal_id TEXT NOT NULL, field TEXT NOT NULL,
    name TEXT, population TEXT, arm TEXT, comparator TEXT, value TEXT, unit TEXT, ci TEXT, timepoint TEXT,
    view TEXT, quote TEXT, page INTEGER, english TEXT, document_url TEXT NOT NULL, document_type TEXT,
    state TEXT NOT NULL CHECK(state IN ('v','a','c')), note TEXT, seq INTEGER NOT NULL)"""


def text(v, key=None):
    """The CSV's text without the apostrophe it puts before a leading = + - @ (so a
    spreadsheet does not read it as a formula), trimmed to the column's size."""
    s = (v or '').strip()
    if len(s) > 1 and s[0] == "'" and s[1] in '=+-@':
        s = s[1:]
    return s[:LIMITS[key]] if key in LIMITS else s


def page(v):
    try:
        n = int(float(text(v)))
        return n if 0 < n < 5000 else None
    except ValueError:
        return None


def number(item):
    """The item's place in the engine's answer: 7 for ES-…-7; corrected gap rows (…-u2) after the rest."""
    tail = item.rsplit('-', 1)[-1]
    return int(tail) if tail.isdigit() else 1000 + int(tail[1:]) if tail[1:].isdigit() else 2000


def ordered(kept):
    """Each row with seq: a record's decision documents first, then its other documents in URL order;
    within a document, by page, then in the order the engine gave."""
    deciding = {(k[1], k[2], k[16]) for k in kept if k[3] == 'decision'}
    key = lambda k: ((k[1], k[2]), (k[1], k[2], k[16]) not in deciding, k[16], k[14] or 0, number(k[0]))
    return [(*k, n) for n, k in enumerate(sorted(kept, key=key))]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--db', type=pathlib.Path, required=True, help='the Emanica database (version 2 or 3)')
    p.add_argument('--csv', type=pathlib.Path, required=True, help='Emanica-evidence-final.csv from the engine')
    a = p.parse_args()
    if not a.csv.is_file():
        raise SystemExit(f'No file at {a.csv}. Unzip Emanica-evidence-final.zip first.')
    if not a.db.is_file():
        raise SystemExit(f'No database at {a.db}.')
    db = sqlite3.connect(a.db.resolve().as_uri() + '?mode=rw', uri=True, timeout=30)
    if db.execute('PRAGMA user_version').fetchone()[0] not in (2, 3):
        raise SystemExit('This database has no pilot markets (version 2 or 3 needed).')
    held = {(ag, ref) for ag, ref in db.execute('SELECT agency, appraisal_id FROM appraisals')}
    csv.field_size_limit(1 << 28)
    kept, skipped = [], {'not usable (removed, a gap or still to review)': 0, 'agency not a pilot market': 0,
                         'record not in this database': 0, 'document not on the agency\'s site': 0, 'no quote': 0}
    seen = set()
    with open(a.csv, encoding='utf-8-sig', newline='') as fh:
        rows = csv.DictReader(fh)
        need = {'final state', 'final field', 'final value', 'final page', 'id', 'agency', 'appraisal', 'quote', 'document'}
        if not need <= set(rows.fieldnames or ()):
            raise SystemExit(f'{a.csv.name} is not the engine\'s evidence CSV (it lacks {sorted(need - set(rows.fieldnames or ()))}).')
        for r in rows:
            state = STATES.get(r['final state'])
            agency, ref = r['agency'], r['appraisal']
            if not state:
                skipped['not usable (removed, a gap or still to review)'] += 1
            elif agency not in MARKETS or agency == 'NICE':
                skipped['agency not a pilot market'] += 1
            elif (agency, ref) not in held:
                skipped['record not in this database'] += 1
            elif not market_url(agency, r['document']):
                skipped['document not on the agency\'s site'] += 1
            elif not text(r['quote']) and r['final field'] != 'decision':
                skipped['no quote'] += 1
            else:
                field = r['final field'] if r['final field'] in FIELDS else 'other'
                item = r['id']
                if item in seen:
                    continue
                seen.add(item)
                kept.append((item, agency, ref, field, text(r.get('name'), 'name'), text(r.get('population'), 'population'),
                             text(r.get('arm'), 'arm'), text(r.get('comparator'), 'comparator'),
                             text(r['final value'], 'value'), text(r.get('unit'), 'unit'), text(r.get('ci'), 'ci'),
                             text(r.get('timepoint'), 'timepoint'), text(r.get('view'), 'view'), text(r['quote'], 'quote'),
                             page(r['final page']), text(r.get('english'), 'english'), r['document'],
                             text(r.get('document type'), 'document_type'), state,
                             text(r.get('review note'), 'note') if state == 'c' else ''))
    if not kept:
        raise SystemExit('No usable rows: nothing was changed.')
    digest = hashlib.sha256(a.csv.read_bytes()).hexdigest()
    records = len({(k[1], k[2]) for k in kept})
    with db:
        db.execute('DROP TABLE IF EXISTS market_evidence')
        db.execute(SCHEMA)
        db.executemany('INSERT INTO market_evidence VALUES (' + ','.join('?' * 21) + ')', ordered(kept))
        db.execute('CREATE INDEX market_evidence_ref ON market_evidence(appraisal_id, agency)')
        db.execute("INSERT OR REPLACE INTO metadata VALUES('market_evidence', ?)", (json.dumps({
            'items': len(kept), 'records': records, 'imported': datetime.date.today().isoformat(),
            'source': a.csv.name, 'sha256': digest}),))
    by = {}
    for k in kept:
        by[k[1]] = by.get(k[1], 0) + 1
    print(f'Kept {len(kept):,} evidence items for {records:,} records: ' + ', '.join(f'{ag} {n:,}' for ag, n in sorted(by.items())))
    for why, n in skipped.items():
        if n:
            print(f'  left out: {n:,} {why}')
    print('Next: publish the site (tools/publish_site.py); the evidence goes inside the encrypted pilot files.')


if __name__ == '__main__':
    main()
