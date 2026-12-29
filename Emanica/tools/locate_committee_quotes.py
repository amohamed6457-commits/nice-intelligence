"""Find the page of every committee sentence the Explorer quotes, in the committee's own PDF.

The HAS wording the Explorer quotes (SMR and ASMR reasoning, the opinion summary) and the
G-BA's grounds come from the agencies' web pages. A reader who checks a quote should land
on the page of the opinion that says it, not on a web page about it. This tool reads the
Transparency Committee opinion (has-sante.fr) or the Tragende Gründe (g-ba.de) of each
record, finds every sentence and stores its page in the database (tables quote_pages and
quote_documents). publish_site.py then cites "p. 12" of that PDF beside each quote.

  py -3 Emanica\\tools\\locate_committee_quotes.py --db C:\\Users\\you\\Emanica-data\\emanica.db --ids CT-21546,D-1227
  py -3 Emanica\\tools\\locate_committee_quotes.py --db ...\\emanica.db --since 2015
  py -3 Emanica\\tools\\locate_committee_quotes.py --db ...\\emanica.db

It only downloads from has-sante.fr and g-ba.de, one file at a time with a pause, and never
an IQWiG report, a transcript, a summary or an English version. It can be stopped at any
point (Ctrl+C) and run again: finished records are skipped. Every page is read from the
document at the address the Explorer links, never from an older copy. The page text it keeps
(letters, and the signs letters leave out: < ≤ > ≥ before a number, + or − after a marker
such as HER2; a few kilobytes a document) goes beside the database in quote_cache; the
PDFs themselves are deleted after reading unless you pass --keep-pdfs. Page text kept by
an earlier version has no signs: a document is read again when a quote with a sign stands
on more than one of its pages.

Install PyMuPDF for speed (py -3 -m pip install pymupdf); pypdf or pdfplumber also work."""
import argparse, csv, datetime, hashlib, http.client, json, os, pathlib, re, socket, sqlite3, ssl, sys, time
import urllib.error, urllib.request
from urllib.parse import quote, urlparse, urlsplit, urlunsplit

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import quotes  # noqa: E402
import store  # noqa: E402

SCHEMA = """
CREATE TABLE IF NOT EXISTS quote_documents(
  appraisal_id TEXT NOT NULL, agency TEXT, document_url TEXT NOT NULL, document_title TEXT,
  pages INTEGER, status TEXT, located INTEGER, sentences INTEGER, checked_at TEXT,
  PRIMARY KEY(appraisal_id, document_url));
CREATE TABLE IF NOT EXISTS quote_pages(
  appraisal_id TEXT NOT NULL, agency TEXT, segment_hash TEXT NOT NULL, field TEXT,
  page INTEGER, page_end INTEGER, quality TEXT, document_url TEXT, also_pages TEXT,
  sentence TEXT, checked_at TEXT, near_page INTEGER, near_share REAL, near_document TEXT,
  PRIMARY KEY(appraisal_id, segment_hash));
"""
PAGE_COLUMNS = ('appraisal_id,agency,segment_hash,field,page,page_end,quality,document_url,also_pages,'
                'sentence,checked_at,near_page,near_share,near_document')


def upgrade(db):
    """Tables made by the first version lack the nearest-page columns."""
    have = {r[1] for r in db.execute('PRAGMA table_info(quote_pages)')}
    for col, kind in (('near_page', 'INTEGER'), ('near_share', 'REAL'), ('near_document', 'TEXT')):
        if col not in have:
            db.execute(f'ALTER TABLE quote_pages ADD COLUMN {col} {kind}')
UA = 'Mozilla/5.0 (compatible; emanica-citation-check/1.1; research use, one request at a time)'
HEADERS = {'User-Agent': UA, 'Accept': 'application/pdf,*/*;q=0.8', 'Accept-Language': 'fr,de;q=0.9,en;q=0.8'}
MAX_BYTES = 80 * 1024 * 1024


def now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def texts(db, ref, agency):
    """[(field, text)]: the committee wording the Explorer shows for one record."""
    out = []
    if agency == 'HAS':
        for row_id, kind, reasoning in db.execute(
                'SELECT row_id,rating_type,reasoning FROM has_ratings WHERE appraisal_id=? ORDER BY row_id', (ref,)):
            if reasoning and str(reasoning).strip():
                out.append((f'{kind or "Rating"} reasoning (row {row_id})', reasoning))
    row = db.execute('SELECT decision_reasoning FROM appraisals WHERE appraisal_id=?', (ref,)).fetchone()
    if row and row[0] and str(row[0]).strip():
        out.append(('decision_reasoning', row[0]))
    # method excerpts the Search explorer quotes from a document it could not name
    try:
        for kind, excerpt in db.execute("SELECT kind,excerpt FROM clinical.method_mentions WHERE appraisal_id=? AND (source_url IS NULL OR source_url NOT LIKE '%.pdf%')", (ref,)):
            if excerpt and str(excerpt).strip():
                out.append((f'method excerpt ({kind})', str(excerpt).strip().strip('…').strip()))
    except sqlite3.OperationalError:
        pass
    return out


def sentences_of(db, ref, agency):
    """{segment key: (field, sentence, letters to look for)} for one record. Headings and
    notes the agency's web page adds are left out: they are not the committee's words."""
    found = {}
    for field, text in texts(db, ref, agency):
        t, spans = quotes.segments(text)
        for s, e in spans:
            sentence = t[s:e].strip()
            lt = quotes.core(quotes.letters(sentence))
            if lt:
                found.setdefault(quotes.key(sentence), (field, sentence, lt))
    return found


# ── Getting a document's page text ────────────────────────────────────────────────────
SAFE = "/:@!$&'()*+,;=-._~%"


def addresses(url):
    """The address as a browser sends it (accents and spaces percent-encoded as UTF-8),
    then, for a name with accents, the older Latin-1 form some servers still use."""
    s = urlsplit(url.strip())
    out = []
    for enc in ('utf-8', 'latin-1'):
        try:
            path = quote(s.path, safe=SAFE, encoding=enc, errors='strict')
            query = quote(s.query, safe=SAFE + '?', encoding=enc, errors='strict')
        except UnicodeError:
            continue
        address = urlunsplit((s.scheme, s.netloc, path, query, ''))
        if address not in out:
            out.append(address)
        if url.isascii():
            break
    if not out:
        raise ValueError('address cannot be encoded')
    return out


def reason(exc):
    """A short, plain reason a download failed."""
    r = getattr(exc, 'reason', exc)
    text = str(r)
    if isinstance(r, ssl.SSLCertVerificationError) or 'CERTIFICATE_VERIFY_FAILED' in text:
        detail = getattr(r, 'verify_message', '') or ''
        return 'certificate check failed' + (f': {detail}' if detail else '')
    if isinstance(r, (TimeoutError, socket.timeout)) or 'timed out' in text.lower():
        return 'timed out'
    if isinstance(r, socket.gaierror):
        return 'site not found: is the internet connection on?'
    if isinstance(r, ConnectionRefusedError):
        return 'connection refused'
    if isinstance(r, ConnectionResetError):
        return 'connection closed by the site'
    if isinstance(r, ssl.SSLError):
        return f'secure connection failed: {getattr(r, "reason", None) or type(r).__name__}'
    return f'{type(r).__name__}: {text[:90]}'


def fallback_context():
    """certifi's certificates, checked as browsers and Python 3.12 check them: for a
    computer whose own certificate store lacks one the agency's site needs."""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, 'VERIFY_X509_STRICT', 0)
    return ctx


class Fetcher:
    def __init__(self, cache, keep, pause):
        self.cache, self.keep, self.pause = cache, keep, pause
        self.last = 0.0
        self.downloads = 0
        self.refused = 0          # downloads failing in a row: the site may be refusing us
        self.context = None       # the computer's own certificates first

    def cached(self, url):
        # 'pages-2': text read from the live document, never from an older copy
        return self.cache / (hashlib.sha1(('pages-2 ' + url).encode('utf-8')).hexdigest()[:20] + '.json.gz')

    def pages(self, db, ref, agency, url, again=False):
        """(letters and signs of each page, status) for the document at this address.
        again: read the document again, though its letters are kept (kept by a version
        that did not keep its signs); the letters kept stay if it cannot be read."""
        hit = self.cached(url)
        if hit.exists() and not again:
            try:
                pages = quotes.load_pages(hit)
                return pages, 'read' if any(len(p) > 200 for p in pages) else 'no text layer (scanned)'
            except Exception:
                hit.unlink(missing_ok=True)
        pdf = self.cache / (hashlib.sha1(url.encode('utf-8')).hexdigest()[:20] + '.pdf')
        if not (pdf.exists() and pdf.stat().st_size > 2000):
            try:
                status = self.download(url, agency, pdf)
            except (SystemExit, KeyboardInterrupt):
                raise
            except Exception as exc:                     # anything unforeseen: this document only
                status = f'download failed ({type(exc).__name__}: {str(exc)[:80]})'
            if status != 'ok':
                return None, status
        try:
            raw = quotes.pdf_pages(pdf)
        except Exception as exc:
            return None, f'unreadable PDF ({type(exc).__name__})'
        pages = quotes.save_pages(hit, raw)
        if not self.keep:
            pdf.unlink(missing_ok=True)
        return pages, 'read' if any(len(p) > 200 for p in pages) else 'no text layer (scanned)'

    def download(self, url, agency, path):
        if not quotes.allowed(url, agency):
            return 'not an agency address'
        try:
            tries = addresses(url)
        except ValueError:
            return 'bad address'
        status = 'bad address'
        for address in tries:
            status = self.get(address, agency, path)
            if status not in ('HTTP 404', 'HTTP 410'):
                break
        return status

    def get(self, address, agency, path):
        wait = self.pause - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        why = 'no answer'
        for attempt in range(3):
            self.last = time.time()
            pause = 5 * (attempt + 1)
            try:
                req = urllib.request.Request(address, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=120, context=self.context) as res:
                    if not quotes.allowed(res.geturl(), agency):
                        return 'redirected away from the agency'
                    data = res.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    return 'too large'
                if not data.startswith(b'%PDF'):
                    return 'not a PDF'
                part = path.with_suffix('.part')
                part.write_bytes(data)
                os.replace(part, path)
                self.downloads += 1
                self.refused = 0
                return 'ok'
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 410):
                    self.refused = 0
                    return f'HTTP {exc.code}'            # gone: not tried again
                why = f'HTTP {exc.code}'
                if exc.code in (403, 429):
                    pause = 20 * (attempt + 1)
            except (ValueError, http.client.InvalidURL) as exc:
                return f'bad address ({type(exc).__name__})'  # not the site's doing: no retry
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                why = reason(exc)
                if why.startswith('certificate check failed') and self.context is None:
                    self.context = fallback_context()  # once, then kept for the run
                    pause = 0
            if attempt < 2:
                time.sleep(pause)
        self.refused += 1
        if self.refused >= 8:
            raise SystemExit(f'The agency site has refused or failed 8 downloads in a row ({why}), so the run stops here. '
                             'What was found is saved. Try again later with the same command.')
        return f'download failed ({why})'                # tried again on the next run


# ── The run ───────────────────────────────────────────────────────────────────────────
def match(pages, left):
    """({segment key: (page, page_end, quality, all_pages)}, unsure) for the sentences
    still to place, on one document's pages; unsure: the keys of those not placed because
    they stand on more than one page and no page shows their sign (≥ or <, + or −)."""
    hits, unsure = {}, set()
    for h, (field, sentence, lt) in left.items():
        report = {}
        hit = quotes.locate(lt, pages, quotes.key_tokens(sentence, lt), lead_in=sentence.rstrip().endswith(':'),
                            rules=quotes.checks(sentence, lt), report=report)
        if hit:
            hits[h] = hit
        elif report:
            unsure.add(h)
    return hits, unsure


def plan(db, args):
    sql = """SELECT a.appraisal_id,a.agency,COALESCE(NULLIF(a.decision_date,''),NULLIF(a.publication_date,''),'') d
             FROM appraisals a WHERE a.agency IN ('HAS','G-BA')"""
    rows = db.execute(sql).fetchall()
    if args.ids:
        want = {x.strip() for x in args.ids.split(',') if x.strip()}
        rows = [r for r in rows if r[0] in want]
    if args.agency != 'both':
        rows = [r for r in rows if r[1] == args.agency]
    if args.since:
        rows = [r for r in rows if str(r[2])[:4].isdigit() and int(str(r[2])[:4]) >= args.since]
    rows.sort(key=lambda r: str(r[2]), reverse=True)
    return [(r[0], r[1]) for r in rows]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', default=os.environ.get('EMANICA_DB'), help='the Emanica database (default: EMANICA_DB)')
    ap.add_argument('--cache', help='folder for page text (default: quote_cache beside the database)')
    ap.add_argument('--agency', choices=['both', 'HAS', 'G-BA'], default='both')
    ap.add_argument('--ids', help='only these appraisal IDs, comma separated')
    ap.add_argument('--since', type=int, help='only records decided in this year or later')
    ap.add_argument('--limit', type=int, help='stop after this many records')
    ap.add_argument('--max-docs', type=int, default=3, help='documents to try a record in (default 3)')
    ap.add_argument('--pause', type=float, default=1.2, help='seconds between downloads (default 1.2)')
    ap.add_argument('--recheck', action='store_true', help='locate again records already done')
    ap.add_argument('--keep-pdfs', action='store_true', help='keep the downloaded PDFs in the cache folder')
    ap.add_argument('--dry-run', action='store_true', help='count what would be read, download nothing')
    ap.add_argument('--sample', type=int, metavar='N', help='write N random matches made across a page break or with '
                    'wording differences to quote_check_sample.csv, with the page text around each, and stop (no downloads)')
    args = ap.parse_args()
    if not args.db:
        sys.exit('Pass --db with the path of your Emanica database (or set EMANICA_DB).')
    path = pathlib.Path(args.db).expanduser().resolve()
    if not path.exists():
        sys.exit(f'No database at {path}')
    cache = pathlib.Path(args.cache).expanduser().resolve() if args.cache else path.parent / 'quote_cache'
    if not args.dry_run:
        engine = quotes.pdf_engine()
        if not engine:
            sys.exit('Install a PDF reader first: py -3 -m pip install pymupdf')
        cache.mkdir(parents=True, exist_ok=True)
        print(f'PDF reader: {dict(pymupdf="PyMuPDF", fitz="PyMuPDF", pypdf="pypdf", pdfplumber="pdfplumber")[engine]}'
              + ('' if engine in ('pymupdf', 'fitz') else ' (slower; py -3 -m pip install pymupdf is faster)'))
        print(f'Page text cache: {cache}')

    db = store.connect(path, write=not args.dry_run)
    db.execute('PRAGMA busy_timeout=30000')
    # the trial supplement, for the method excerpts it holds (optional): beside the
    # database, or beside the Explorer's code
    for sup in (path.parent / 'clinical.sqlite', ROOT / 'clinical.sqlite'):
        if sup.is_file():
            try:
                db.execute('ATTACH DATABASE ? AS clinical', (sup.resolve().as_uri() + '?mode=ro',))
            except sqlite3.Error:
                pass
            break
    if not args.dry_run:
        db.executescript(SCHEMA)
        upgrade(db)
    if args.sample:
        try:
            sample(db, path, cache, args.sample)
        finally:
            db.close()
        return
    records = plan(db, args)
    fetch = Fetcher(cache, args.keep_pdfs, args.pause)
    tally = dict(records=0, skipped=0, sentences=0, exact=0, split=0, close=0, missing=0, nodoc=0, failed=0, errors=0,
                 reread=0, unsure=0)
    started, failures, in_a_row = time.time(), {}, 0
    put = f'INSERT OR REPLACE INTO quote_pages({PAGE_COLUMNS}) VALUES ({",".join("?" * 14)})'
    try:
        for n, (ref, agency) in enumerate(records, 1):
            if args.limit and tally['records'] >= args.limit:
                break
            try:
                want = sentences_of(db, ref, agency)
                if not want:
                    continue
                if not args.recheck and not args.dry_run:
                    rows = db.execute('SELECT segment_hash,page FROM quote_pages WHERE appraisal_id=?', (ref,)).fetchall()
                    # a download that failed is tried again; a page that was searched is not
                    retry = db.execute("SELECT 1 FROM quote_documents WHERE appraisal_id=? AND status LIKE 'download failed%' LIMIT 1", (ref,)).fetchone()
                    done = {h for h, page in rows if page is not None or not retry}
                    if set(want) <= done:
                        tally['skipped'] += 1
                        continue
                    want = {h: v for h, v in want.items() if h not in done}
                docs = quotes.candidates(db, ref, agency)[:args.max_docs]
                tally['records'] += 1
                tally['sentences'] += len(want)
                if args.dry_run:
                    tally['nodoc'] += not docs
                    continue
                if args.recheck:
                    db.execute('DELETE FROM quote_pages WHERE appraisal_id=?', (ref,))
                    db.execute('DELETE FROM quote_documents WHERE appraisal_id=?', (ref,))
                left, tried, near, notes, unsure_all = dict(want), [], {}, [], set()
                if not docs:
                    tally['nodoc'] += 1
                for url, name in docs:
                    if not left:
                        break
                    pages, status = fetch.pages(db, ref, agency, url)
                    tried.append(url)
                    got = 0
                    if pages:
                        hits, unsure = match(pages, left)
                        if unsure and pages[0].signs is None:
                            # a quote with a sign (TPS < 50 %) stands on more than one page,
                            # and this document's signs were not kept: read it again
                            again, why = fetch.pages(db, ref, agency, url, again=True)
                            if again:
                                pages, status = again, why
                                hits, unsure = match(pages, left)
                                tally['reread'] += 1
                            elif tally['failed'] <= 10:
                                print(f'  {ref}: could not read {name} again for its signs ({why})', flush=True)
                        unsure_all |= unsure
                        for h, (field, sentence, lt) in list(left.items()):
                            hit = hits.get(h)
                            if not hit:
                                # for the report only: the page holding most of it, if any
                                page, share = quotes.nearest(lt, pages)
                                if page and share > near.get(h, (0,))[0]:
                                    near[h] = (share, page, url)
                                continue
                            page, end, quality, every = hit
                            db.execute(put, (ref, agency, h, field, page, end, quality, url,
                                             json.dumps(every[1:6]) if len(every) > 1 else None, sentence[:400], now(),
                                             None, None, None))
                            tally[quality] += 1
                            got += 1
                            del left[h]
                        size = sum(map(len, pages))
                        notes.append(f'{name}: {got} placed ({len(pages)} pages, {size // 1000:,}k letters'
                                     + ('' if status == 'read' else f', {status}') + ')')
                    else:
                        tally['failed'] += 1
                        failures[status] = failures.get(status, 0) + 1
                        notes.append(f'{name}: {status}')
                        if tally['failed'] <= 10:
                            print(f'  {ref}: could not read {name} ({status})', flush=True)
                    db.execute('INSERT OR REPLACE INTO quote_documents VALUES (?,?,?,?,?,?,?,?,?)',
                               (ref, agency, url, name, len(pages) if pages else None, status, got, len(want), now()))
                tally['unsure'] += len(unsure_all & set(left))
                for h, (field, sentence, lt) in left.items():
                    share, page, doc = near.get(h, (None, None, None))
                    db.execute(put, (ref, agency, h, field, None, None, 'not found', tried[0] if tried else None, None,
                                     sentence[:400], now(), page, round(share, 3) if share else None, doc))
                    tally['missing'] += 1
                if len(records) <= 20:
                    print(f'  {ref} ({agency}): {len(want) - len(left)} of {len(want)} sentences placed · '
                          + ('; '.join(notes) or 'no opinion or Tragende Gründe PDF indexed'), flush=True)
                db.commit()                   # each record is saved as soon as it is done
                in_a_row = 0
            except Exception as exc:          # one record's trouble never ends the run
                db.rollback()
                tally['errors'] += 1
                in_a_row += 1
                print(f'  {ref}: skipped after an error ({type(exc).__name__}: {str(exc)[:120]}); it is tried again next run', flush=True)
                if in_a_row >= 10:
                    raise
            if tally['records'] % 25 == 0 and tally['records'] and not args.dry_run:
                found = tally['exact'] + tally['split'] + tally['close']
                rate = (time.time() - started) / max(1, tally['records'])
                left_n = (min(len(records), args.limit or len(records)) - n) * rate
                print(f'  [{n:>6,}/{len(records):,}] {found:,} of {tally["sentences"]:,} sentences on a page'
                      f' ({100 * found / max(1, tally["sentences"]):.0f}%) · {fetch.downloads:,} downloaded'
                      f' · about {left_n / 3600:.1f} h left', flush=True)
    except KeyboardInterrupt:
        print('\nStopped. What was found so far is saved; run the same command to carry on.')
    finally:
        if args.dry_run:
            db.close()
        else:
            db.commit()
            try:
                summary(db, path, tally, failures)
            finally:
                db.close()
    if args.dry_run:
        print(f'{tally["records"]:,} records with {tally["sentences"]:,} sentences to locate;'
              f' {tally["nodoc"]:,} have no opinion or Tragende Gründe PDF indexed.')


def around(seg, text, size=12):
    """(letters of the page around a sentence, with its signs, share of its 12-letter
    pieces on the page): the densest stretch holding its pieces, to compare by eye."""
    starts = list(range(0, max(1, len(seg) - size + 1), size))
    pos = sorted(k for k in (text.find(seg[j:j + size]) for j in starts) if k >= 0)
    if not pos:
        return '', 0.0
    span = int(1.5 * len(seg)) + 40
    best = max(pos, key=lambda p: sum(1 for q in pos if p <= q <= p + span))
    return quotes.shown(text, best - 60, best + span + 60), len(pos) / len(starts)


def sample(db, path, cache, n):
    """quote_check_sample.csv: random placements made across a page break or with small
    wording differences, each with the page text around it, to check they are right."""
    fetch = Fetcher(cache, False, 0)
    rows = db.execute("SELECT appraisal_id, agency, field, quality, page, page_end, document_url, sentence FROM quote_pages "
                      "WHERE quality IN ('close','split') ORDER BY random() LIMIT ?", (n,)).fetchall()
    out = []
    for ref, agency, field, quality, page, end, url, sentence in rows:
        hit = fetch.cached(url)
        if not hit.exists():
            continue
        pages = quotes.load_pages(hit)
        if not 1 <= page <= len(pages):
            continue
        text = quotes._join(pages[page - 1], pages[end - 1]) if end and end != page and end <= len(pages) else pages[page - 1]
        window, share = around(quotes.letters(sentence), text)
        out.append([ref, agency, field, 'across a page break or footnote' if quality == 'split' else 'small wording differences',
                    f'{page}' + (f'-{end}' if end and end != page else ''), url.rsplit('/', 1)[-1], sentence,
                    f'{share:.0%}', window])
    target = path.parent / 'quote_check_sample.csv'
    with open(target, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.writer(fh)
        w.writerow(['Appraisal', 'Agency', 'Field', 'Match', 'Page', 'Document', 'Sentence',
                    'Share of the sentence on the page', 'Page text around it (letters and signs only)'])
        w.writerows(out)
    print(f'{len(out):,} placements to check are in {target}')


def summary(db, path, tally, failures):
    """What this run did, and a report of everything still not placed, from every run."""
    def count(n, word):
        return f'{n:,} {word}' + ('' if n == 1 else 's')
    found = tally['exact'] + tally['split'] + tally['close']
    print(f'\n{count(tally["records"], "record")} read ({tally["skipped"]:,} already done).'
          f'\n{found:,} of {count(tally["sentences"], "sentence")} placed on a page'
          f' ({100 * found / max(1, tally["sentences"]):.0f}%): {tally["exact"]:,} word for word,'
          f' {tally["split"]:,} across a page break or footnote, {tally["close"]:,} with small wording differences.'
          f'\n{tally["missing"]:,} not found; {count(tally["nodoc"], "record")} with no PDF indexed;'
          f' {count(tally["failed"], "document")} could not be read'
          + (': ' + '; '.join(k + (f' ×{v}' if v > 1 else '') for k, v in sorted(failures.items(), key=lambda x: -x[1])) if failures else '') + '.'
          + (f'\n{count(tally["errors"], "record")} skipped after an error (tried again next run).' if tally['errors'] else '')
          + (f'\n{count(tally["reread"], "document")} read again for the signs its letters leave out (≥ < + −).'
             if tally['reread'] else '')
          + (f'\n{count(tally["unsure"], "sentence")} with such a sign left without a page: each stands on more than one'
             ' page, and none shows its sign.' if tally['unsure'] else ''))
    total, placed = db.execute('SELECT count(*), sum(page IS NOT NULL) FROM quote_pages').fetchone()
    if total:
        print(f'In the database so far: {placed or 0:,} of {total:,} sentences placed ({100 * (placed or 0) / total:.0f}%).')
    docs = {}
    for ref, url, status in db.execute('SELECT appraisal_id, document_url, status FROM quote_documents ORDER BY rowid'):
        docs.setdefault(ref, []).append((url, status))
    rows = []
    for ref, agency, field, sentence, near_page, near_share, near_doc in db.execute(
            'SELECT appraisal_id, agency, field, sentence, near_page, near_share, near_document FROM quote_pages '
            'WHERE page IS NULL ORDER BY appraisal_id, field LIMIT 50000'):
        mine = docs.get(ref, [])
        read = [u for u, st in mine if st == 'read' or str(st).startswith('no text')]
        why = ('no opinion or Tragende Gründe PDF indexed' if not mine else
               'not found on any page' if read else
               'document could not be read: ' + '; '.join(sorted({st for _, st in mine})))
        rows.append([ref, agency, field, why, ' | '.join(u for u, _ in mine),
                     near_page or '', f'{near_share:.0%}' if near_share else '',
                     (near_doc or '').rsplit('/', 1)[-1], sentence])
    out = path.parent / 'quote_locator_report.csv'
    if rows:
        with open(out, 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.writer(fh)
            w.writerow(['Appraisal', 'Agency', 'Field', 'Why', 'Documents searched', 'Nearest page',
                        'Share of the sentence on that page', 'Nearest document', 'Sentence not found'])
            w.writerows(rows)
        print(f'Every sentence still not placed ({len(rows):,}), with the reason, is listed in {out}')
    print('Next: py -3 Emanica\\tools\\publish_site.py, so the pages appear beside the quotes.')


if __name__ == '__main__':
    main()
