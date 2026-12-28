"""Where a committee's words stand in its own document.

The Explorer quotes the committees: the HAS Transparency Committee's SMR and ASMR
reasoning and the summary of its opinion, and the G-BA's grounds for a resolution. That
wording reaches the database from the agencies' web pages, but the text of record is the
opinion PDF (HAS) or the "Tragende Gründe" PDF (G-BA). tools/locate_committee_quotes.py
finds every sentence of that wording in the PDF and stores the page; explorer.detail()
turns the pages into a map the browser uses to cite "p. 12" of the document itself.

Matching ignores layout: both sides are reduced to lower-case letters and digits, so line
breaks, hyphenation at a line end, ligatures, curly quotes and bullets do not matter.
A sentence that runs over a page break, or carries a footnote number in the PDF, is found
from its first and last words; a sentence the PDF words a little differently is found from
most of its 30-letter stretches. Nothing is placed on a page it was not found on."""
import gzip, hashlib, json, re, unicodedata
from urllib.parse import urlparse

# JavaScript's \s, so the offsets below agree with the browser's text.replace(/\s+/g,' ').
JS_SPACE = re.compile('[\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+')
MIN_LETTERS = 25          # shorter stretches are too common to place on one page
ANCHOR = 30               # letters in one stretch of the fuzzy match


def flat(text):
    """The text with runs of white space as single spaces, as the browser shows it."""
    return JS_SPACE.sub(' ', str(text or ''))


def letters(text):
    """Lower-case letters and digits only: what survives any PDF layout."""
    t = unicodedata.normalize('NFKD', str(text or '')).lower()
    t = t.replace('ß', 'ss').replace('œ', 'oe').replace('æ', 'ae').replace('ø', 'o').replace('ı', 'i')
    return re.sub(r'[^a-z0-9]', '', ''.join(c for c in t if not unicodedata.combining(c)))


def key(text):
    return hashlib.sha1(letters(text).encode('ascii')).hexdigest()[:16]


# A segment ends after . ! ? ; or : followed by a space, and before a bullet. Segments
# shorter than MIN_LETTERS join the one before (or the next, at the start).
_END = re.compile(r'(?<=[.!?;:»])\s+|\s+(?=[•▪◦●■➔➢►✓–—-]\s)|\s+(?=\(\d{1,2}\)\s)')


def segments(text):
    """[(start, end)] character spans of the flattened text, in reading order."""
    t = flat(text)
    spans, start = [], 0
    for m in _END.finditer(t):
        if m.start() > start:
            spans.append((start, m.start()))
        start = m.end()
    if start < len(t):
        spans.append((start, len(t)))
    merged = []
    for s, e in spans:
        if merged and len(letters(t[merged[-1][0]:merged[-1][1]])) < MIN_LETTERS:
            merged[-1] = (merged[-1][0], e)
        elif merged and len(letters(t[s:e])) < MIN_LETTERS:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return t, [(s, e) for s, e in merged if t[s:e].strip()]


def utf16_offsets(t):
    """Offsets in UTF-16 code units, as JavaScript counts them, for each character index."""
    out, n = [0] * (len(t) + 1), 0
    for i, ch in enumerate(t):
        out[i] = n
        n += 2 if ord(ch) > 0xFFFF else 1
    out[len(t)] = n
    return out


def locate(seg, pages):
    """(page, page_end, quality, all_pages) for one segment's letters, or None.
    pages are the letters of each PDF page; page numbers start at 1."""
    n = len(seg)
    if n < MIN_LETTERS:
        return None
    hits = [i + 1 for i, p in enumerate(pages) if seg in p]
    if hits:
        return hits[0], hits[0], 'exact', hits
    k = min(60, n // 2)
    head, tail = seg[:k], seg[-k:]
    for i, p in enumerate(pages):
        a = p.find(head)
        while a >= 0:
            b = p.find(tail, a + k)
            if b >= 0 and b + k - a <= 1.3 * n + 60:
                return i + 1, i + 1, 'split', [i + 1]
            if i + 1 < len(pages) and a >= len(p) - n - 400:
                b = pages[i + 1].find(tail)
                if 0 <= b <= n + 600:
                    return i + 1, i + 2, 'split', [i + 1]
            a = p.find(head, a + 1)
    anchors = [seg[j:j + ANCHOR] for j in range(0, n - ANCHOR + 1, ANCHOR)]
    if n % ANCHOR:
        anchors.append(seg[-ANCHOR:])
    if len(anchors) < 2:
        return None
    on = [{j for j, a in enumerate(anchors) if a in p} for p in pages]
    best = None
    for i in range(len(pages)):
        options = [(len(on[i]), i + 1, i + 1)]
        # a page pair only when the sentence really runs over the break: stretches found
        # only at the foot of one page and only at the head of the next
        if i + 1 < len(pages) and on[i] - on[i + 1] and on[i + 1] - on[i]:
            options.append((len(on[i] | on[i + 1]), i + 1, i + 2))
        for got, start, end in options:
            share = got / len(anchors)
            better = best is None or share > best[0] + 1e-9 or (abs(share - best[0]) <= 1e-9 and end - start < best[2] - best[1])
            if share >= 0.6 and better:
                best = (share, start, end)
    if best:
        return best[1], best[2], 'close', [best[1]]
    hit = ordered(seg, pages)
    if hit:
        return hit, hit, 'close', [hit]
    return None


def ordered(seg, pages, size=12, need=0.8):
    """The page on which at least `need` of a segment's 12-letter stretches stand in their
    own order and close together (a footnote mark or a changed word between them), or None.
    For sentences too short for the 30-letter anchors to judge."""
    n = len(seg)
    chunks = [seg[j:j + size] for j in range(0, n - size + 1, size)]
    if n % size:
        chunks.append(seg[-size:])
    if len(chunks) < 4:
        return None
    best = None
    for i, p in enumerate(pages):
        for first in range(min(3, len(chunks))):
            a = p.find(chunks[first])
            while a >= 0:
                got, pos, end = 1, a + size, a + size
                for c in chunks[first + 1:]:
                    b = p.find(c, max(pos - size, a), pos + 3 * size + 20)
                    if b >= 0:
                        got, pos, end = got + 1, b + size, b + size
                    else:
                        pos += size
                share = got / len(chunks)
                if share >= need and end - a <= 1.3 * n + 40 and (best is None or share > best[0]):
                    best = (share, i + 1)
                a = p.find(chunks[first], a + 1)
    return best[1] if best else None


def nearest(seg, pages, size=12):
    """(page, share) of the page holding most of a segment's letters, in stretches of
    `size`: for reporting a sentence that was not found. Never used to cite a page."""
    chunks = [seg[j:j + size] for j in range(0, len(seg) - size + 1, size)] or [seg]
    best = (None, 0.0)
    for i, p in enumerate(pages):
        share = sum(1 for c in chunks if c in p) / len(chunks)
        if share > best[1]:
            best = (i + 1, share)
    return best


# ── Choosing the document a committee's wording is quoted from ──────────────────────────
HOSTS = {'HAS': ('www.has-sante.fr', 'has-sante.fr'), 'G-BA': ('www.g-ba.de', 'g-ba.de')}
NOT_OPINION = re.compile(r'synthese|summary|transcription|_en(?:[_.]|$)|anglais|english|version_anglaise|_val\.pdf', re.I)
PREFERENCE = [(re.compile(r'avisdef[_.]', re.I), 0), (re.compile(r'avis\d[_.]', re.I), 1),
              (re.compile(r'avis[_.]|_avis', re.I), 2), (re.compile(r'^ct_?\d{4,}\.pdf$', re.I), 3),
              (re.compile(r'\.pdf$', re.I), 4)]


def rank_of(name):
    for pat, rank in PREFERENCE:
        if pat.search(name):
            return rank
    return 99


def allowed(url, agency):
    try:
        loc = urlparse(str(url or '').strip())
    except ValueError:
        return False
    return loc.scheme == 'https' and loc.hostname in HOSTS.get(agency, ())


def candidates(db, ref, agency):
    """[(url, file name)] of the documents a committee's wording would be quoted from, the
    likeliest first: the Transparency Committee opinion (HAS; the CEESP economic opinion
    last), the Tragende Gründe (G-BA). IQWiG reports, transcripts, summaries and English
    versions are never among them."""
    rows = db.execute('SELECT document_type,document_title,source_url FROM documents WHERE appraisal_id=? ORDER BY row_id', (ref,)).fetchall()
    out = []
    for kind, title, url in rows:
        url = str(url or '').strip()
        name = url.rsplit('/', 1)[-1]
        if not allowed(url, agency) or not name.lower().endswith('.pdf') or NOT_OPINION.search(name):
            continue
        kind = str(kind or '')
        if agency == 'HAS':
            if re.search(r'ceesp economic opinion|economic committee paper', kind, re.I):
                out.append((6, name, url))      # last: for excerpts of the economic opinion
                continue
            rank = rank_of(name)
            opinion = re.search(r'committee opinion|committee decision|ct opinion', kind, re.I)
            # newer records list the opinion as an 'Official HAS document': taken when its
            # file is named as an opinion (…_AvisDef_CT21989.pdf)
            if not opinion and not (re.search(r'official', kind, re.I) and rank <= 2):
                continue
            out.append((rank, name, url))
        elif agency == 'G-BA':
            if not re.match(r'tragende gr', kind, re.I) or re.search(r'iqwig', name, re.I):
                continue
            out.append((0, name, url))
    seen, ranked = set(), []
    for _r, name, url in sorted(out):
        if url not in seen:
            seen.add(url)
            ranked.append((url, name))
    return ranked


# ── Page maps for the browser ──────────────────────────────────────────────────────────
def page_map(text, found, docs):
    """Flat list [start, end, page, page_end, document, ...] over the flattened text, in
    UTF-16 offsets; adjacent segments on the same pages are merged. found maps a segment
    key to (page, page_end, document url); docs is the list of document urls."""
    t, spans = segments(text)
    if not spans:
        return []
    u16, out, last = utf16_offsets(t), [], -2
    for i, (s, e) in enumerate(spans):
        hit = found.get(key(t[s:e]))
        if not hit or hit[2] not in docs:
            continue
        page, end, url = hit
        d = docs.index(url)
        # merge only with the segment just before, so no unlocated sentence is covered
        if out and last == i - 1 and out[-1][2] == page and out[-1][3] == end and out[-1][4] == d:
            out[-1][1] = u16[e]
        else:
            out.append([u16[s], u16[e], page, end, d])
        last = i
    return [x for seg in out for x in seg]


def cite_part(text, part, found, urls):
    """(url, page, page_end) of the stretch part of text (a substring once both are
    flattened and trimmed of '…'), when at least 90% of it lies on located segments."""
    t, spans = segments(text)
    p = flat(part).strip().strip('…').strip()
    at = t.find(p) if p else -1
    if at < 0:
        return None
    end, covered, lo, hi, url = at + len(p), 0, None, None, None
    for s, e in spans:
        if s >= end or e <= at:
            continue
        hit = found.get(key(t[s:e]))
        if not hit or hit[2] not in urls:
            continue
        if url is None:
            url = hit[2]
        elif hit[2] != url:
            continue
        covered += min(e, end) - max(s, at)
        lo = hit[0] if lo is None else min(lo, hit[0])
        hi = hit[1] if hi is None else max(hi, hit[1])
    if url is None or covered < 0.9 * (end - at):
        return None
    return url, lo, hi


def align(original, english, fmap):
    """The page map of a machine translation, read off the original's: sentence for
    sentence when both have as many segments, else by position, widening to every page
    the matching stretch of the original covers (at most three)."""
    if not fmap or not english:
        return []
    fo, fspans = segments(original)
    eo, espans = segments(english)
    if not fspans or not espans:
        return []
    fu, eu = utf16_offsets(fo), utf16_offsets(eo)
    segs = [fmap[i:i + 5] for i in range(0, len(fmap), 5)]

    def pages_between(a, b):
        hit = [s for s in segs if s[0] < b and s[1] > a]
        if not hit:
            return None
        lo, hi = min(s[2] for s in hit), max(s[3] for s in hit)
        docs = {s[4] for s in hit}
        if len(docs) != 1 or hi - lo > 2:
            return None
        return lo, hi, docs.pop()

    out = []
    for j, (s, e) in enumerate(espans):
        if len(espans) == len(fspans):
            fs, fe = fspans[j]
            got = pages_between(fu[fs], fu[fe])
        else:
            total_e, total_f = max(1, len(eo)), max(1, len(fo))
            a, b = s / total_e, e / total_e
            pad = 0.04
            got = pages_between(fu[int(max(0, a - pad) * total_f)], fu[min(len(fo), int(min(1, b + pad) * total_f))])
        if not got:
            continue
        lo, hi, d = got
        if out and out[-1][2] == lo and out[-1][3] == hi and out[-1][4] == d:
            out[-1][1] = eu[e]
        else:
            out.append([eu[s], eu[e], lo, hi, d])
    return [x for seg in out for x in seg]


# ── PDF text ───────────────────────────────────────────────────────────────────────────
def pdf_engine():
    """The PDF reader to use: PyMuPDF when installed (fast), else pypdf, else pdfplumber.
    EMANICA_PDF_ENGINE=pymupdf|pypdf|pdfplumber picks one."""
    import importlib.util, os
    order = ['pymupdf', 'fitz', 'pypdf', 'pdfplumber']
    want = os.environ.get('EMANICA_PDF_ENGINE', '').strip().lower()
    if want:
        order = [m for m in order if m.startswith(want[:5])] + order
    return next((m for m in order if importlib.util.find_spec(m)), None)


def pdf_pages(path):
    """The text of each page."""
    engine = pdf_engine()
    if engine in ('pymupdf', 'fitz'):
        mupdf = __import__(engine)
        with mupdf.open(str(path)) as doc:
            return [page.get_text('text') or '' for page in doc]
    if engine == 'pypdf':
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        out = []
        for page in reader.pages:
            try:
                out.append(page.extract_text() or '')
            except Exception:
                out.append('')
        return out
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        out = []
        for page in pdf.pages:
            try:
                out.append(page.extract_text() or '')
            except Exception:
                out.append('')
        return out


def save_pages(path, pages):
    with gzip.open(path, 'wt', encoding='utf-8') as fh:
        json.dump([letters(p) for p in pages], fh)


def load_pages(path):
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)
