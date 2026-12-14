import argparse
import collections
import json
import os
import re
import sys

# Page text is kept only where a comparator could plausibly be stated.
# These documents run to dozens of pages and few carry the comparator, so
# indexing everything would produce a file too large to deploy for no gain
# in citations.
FRENCH = re.compile(
    r"par\s+rapport\s+(?:aux|au|à|a)\b|\bversus\b|\bcomparateurs?\b"
    r"|\bcomparaison\b|strat[ée]gie\s+th[ée]rapeutique"
    r"|place\s+dans\s+la\s+strat[ée]gie", re.I)

# The zVT is the G-BA's own term for the comparator it designated, so it
# is the strongest signal in a Beschluss. "im Vergleich zu" and
# "gegenüber" carry the comparison wording in the Tragende Gründe.
GERMAN = re.compile(
    r"zweckm[äa][ßs]ige\w*\s+Vergleichstherapie|\bVergleichstherapie\b"
    r"|\bzVT\b|im\s+Vergleich\s+zu|\bgegen[üu]ber\b|\bKomparator"
    r"|patientenindividuelle\s+Therapie", re.I)

RELEVANT = FRENCH
# Deliberately NOT matching bare SMR, ASMR or "service médical rendu".
# Those run through every page of an avis, including headers, so they
# filtered almost nothing: a first run kept 14 pages per appraisal. The
# conclusions that actually name a comparator say "ASMR IV par rapport
# au ..." and are still caught by the comparison wording above.

# Identifier shapes that appear in filenames, most specific first. Not \b
# anywhere: an underscore counts as a word character, so \b fails on the
# commonest filename shapes, "avis_c_399787_ct.pdf" and "beschluss_D-754".
HAS_IDS = [
    re.compile(r"(CT_AP[-_]?\d+)", re.I),
    re.compile(r"(CT[-_]?\d+)", re.I),
    re.compile(r"(HAS[-_][cp]_\d+)", re.I),
    re.compile(r"(?<![A-Za-z0-9])(c_\d{5,})(?![0-9])", re.I),
]

GBA_IDS = [
    # The full dossier number first: it is the least ambiguous thing in a
    # G-BA filename, and matching it avoids reading a stray D-number out
    # of a drug name or a date.
    re.compile(r"(\d{4}[-_]\d{2}[-_]\d{2}[-_]D[-_]?\d{1,4})", re.I),
    re.compile(r"(?<![A-Za-z0-9])(D[-_]\d{1,4})(?![0-9])", re.I),
    re.compile(r"(?<![A-Za-z0-9])(D\d{2,4})(?![0-9])", re.I),
]

AGENCIES = {
    "has": {"frame": "has", "relevant": FRENCH, "ids": HAS_IDS,
            "dirs": ["has_pdfs", "has_ct_pdfs"],
            "out": "has_pages.json.gz"},
    "gba": {"frame": "gba", "relevant": GERMAN, "ids": GBA_IDS,
            "dirs": ["gba_pdfs", "gba_reasoning_pdfs"],
            "out": "gba_pages.json.gz"},
}

ID_PATTERNS = HAS_IDS

WINDOW = 520


def around_matches(text, relevant, limit=2):
    """The parts of a page near its comparison wording.

    Keeping the first 2,200 characters of a page was both wasteful and
    wrong: on a page whose comparator sentence sits near the bottom, the
    head of the page is the one part guaranteed not to contain it. Windows
    centred on the matches hold the sentence that matters and roughly
    halve the file."""
    spans = []
    for found in relevant.finditer(text):
        start = max(0, found.start() - WINDOW // 2)
        end = min(len(text), found.end() + WINDOW // 2)
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
        if len(spans) >= limit:
            break
    if not spans:
        return ""
    return " … ".join(text[a:b] for a, b in spans)


def _norm(value):
    return re.sub(r"[^A-Za-z0-9]+", "", str(value or "")).upper()


def _variants(value):
    """Every spelling of one identifier that should be treated as equal.

    The G-BA writes the same appraisal two ways: appraisal_id holds D-3
    while dossier_number and the published filenames hold D-003. Matching
    on the literal text misses nearly half of them, so leading zeros are
    collapsed on both sides."""
    plain = _norm(value)
    out = {plain}
    stripped = re.sub(r"([A-Z]+)0+(\d)", r"\1\2", plain)
    out.add(stripped)
    tail = re.search(r"(D)0*(\d+)$", plain)
    if tail:
        out.add(f"{tail.group(1)}{tail.group(2)}")
    return {v for v in out if v}


def id_map(frame):
    """Every way an appraisal might be named, mapped to its real id.

    HAS files are named inconsistently - some by CT number, some by the
    jcms identifier that only appears inside the source URL - so both
    routes are built up front rather than guessed per file."""
    out = {}
    for _, row in frame.iterrows():
        aid = str(row.get("appraisal_id", "") or "").strip()
        if not aid:
            continue
        for spelling in _variants(aid):
            out.setdefault(spelling, aid)
        url = str(row.get("official_source_url", "") or "")
        found = re.search(r"/(c_\d+|p_\d+)/", url)
        if found:
            out.setdefault(_norm(found.group(1)), aid)
        # The G-BA dossier number carries the same appraisal in the form
        # the published filenames use: 2011-04-15-D-003 for D-3.
        dossier = str(row.get("dossier_number", "") or "").strip()
        if dossier:
            for spelling in _variants(dossier):
                out.setdefault(spelling, aid)
            part = re.search(r"(D-?\d+)\s*$", dossier)
            if part:
                for spelling in _variants(part.group(1)):
                    out.setdefault(spelling, aid)
    return out


def appraisal_for(filename, mapping, patterns):
    stem = os.path.basename(str(filename))
    for pattern in patterns:
        for candidate in pattern.findall(stem):
            for spelling in _variants(candidate):
                hit = mapping.get(spelling)
                if hit:
                    return hit
    return ""


def _base(value):
    """A document's file name, lower case, without folder, query or ending,
    so a local PDF and the URL it was downloaded from compare equal."""
    name = str(value or "").split("?")[0].split("#")[0]
    name = re.split(r"[\\/]", name)[-1].lower()
    return re.sub(r"\.pdf$", "", name)


def document_urls(sim):
    """Every document the workbook links, by file name and by kind.

    One appraisal has several documents - CT-16471 has its clinical avis,
    a synthesis, the CEESP efficiency opinion and an English summary - and
    each page has to carry the link of the document it came from. Giving
    every page the appraisal's one link is how page 37 of the economic
    opinion was cited as page 37 of a 30-page avis."""
    by_name, by_kind = {}, {}
    try:
        docs = sim._read("Appraisal_Documents")
    except Exception:
        return {"by_name": by_name, "by_kind": by_kind}
    for _, row in docs.iterrows():
        url = str(row.get("Source_URL", "") or "").strip()
        if not url.startswith("http"):
            continue
        by_name.setdefault(_base(url), url)
        kind = str(row.get("Document_Type", "") or "").lower()
        aid = _norm(row.get("Appraisal_ID", ""))
        if "tragende" in kind and not url.lower().endswith("_en.pdf"):
            by_kind.setdefault((aid, "tragende"), url)
    return {"by_name": by_name, "by_kind": by_kind}


def own_url(path, aid, agency, docs, urls):
    """The link of the document this PDF IS, or "" when that cannot be
    established. An unknown link is recorded as unknown rather than
    borrowed from a sibling document: a page without a link can still be
    matched, but it is never cited as a page of the wrong file."""
    hit = docs["by_name"].get(_base(path))
    if hit:
        return hit
    folder = os.path.basename(os.path.dirname(os.path.abspath(path))).lower()
    if agency == "gba":
        if "reasoning" in folder:
            return docs["by_kind"].get((_norm(aid), "tragende"), "")
        # The G-BA's official_source_url is the procedure web page, not a
        # PDF, so "#page=2" on it pointed nowhere. Without a PDF link of
        # its own the page is matched but never cited; the passages sheet,
        # which records each passage's own PDF and page, still cites.
        official = urls.get(aid, "")
        return official if official.lower().endswith(".pdf") else ""
    # HAS's official_source_url is the jcms web page, not the avis PDF, so
    # it is never a page link. Only a file whose name is a known PDF link's
    # own name is cited; any other file is matched but never cited.
    official = urls.get(aid, "")
    if official.lower().endswith(".pdf") and _base(official) == _base(path):
        return official
    return ""


def _read_one(job):
    """One PDF read in a worker process; never raises."""
    path, relevant, keep_all = job
    try:
        found = pages_of(path, relevant, keep_all)
        return path, (found, PAGE_TOTALS.pop(path, None)), ""
    except Exception as exc:
        return path, None, type(exc).__name__


# Pages in each PDF read, so the app can reject a citation to a page the
# document does not have. Filled by pages_of, read back in the same process.
PAGE_TOTALS = {}


def pages_of(path, relevant, keep_all=False):
    """[(page number, text)] for the pages worth indexing."""
    import pdfplumber
    out = []
    with pdfplumber.open(path) as book:
        PAGE_TOTALS[path] = len(book.pages)
        for number, page in enumerate(book.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:
                continue
            text = " ".join(text.split())
            if len(text) < 80:
                continue
            if keep_all:
                out.append((number, text[:4000]))
                continue
            kept = around_matches(text, relevant)
            if kept:
                out.append((number, kept))
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Per-page text index for HAS avis PDFs, so a HAS "
                    "comparator can cite a page the way a G-BA one does.")
    ap.add_argument("--agency", choices=sorted(AGENCIES), default="has",
                    help="Which corpus to index. Sets the comparator "
                         "wording, the identifier shapes, the default "
                         "folders and the output name.")
    ap.add_argument("--dirs", nargs="+", default=None)
    ap.add_argument("--out", default=None,
                    help="Ending in .gz writes it compressed, "
                         "which is the default and what the "
                         "loader prefers.")
    ap.add_argument("--all-pages", action="store_true",
                    help="Index every page, not only those that mention a "
                         "comparator or an SMR/ASMR conclusion. Much "
                         "larger; use only if citations are being missed.")
    ap.add_argument("--only-with-comparators", action="store_true",
                    default=True,
                    help="Index only appraisals that have a comparator to "
                         "cite. On by default: the rest cannot produce a "
                         "citation, so indexing them adds size and "
                         "nothing else.")
    ap.add_argument("--everything", dest="only_with_comparators",
                    action="store_false")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="",
                    help="comma-separated appraisal ids: rebuild just these "
                         "and keep every other appraisal already in --out")
    ap.add_argument("--workers", type=int, default=1,
                    help="PDFs read in parallel. 4 on a laptop cuts a full "
                         "rebuild to about a quarter of the time")
    args = ap.parse_args()
    cfg = AGENCIES[args.agency]
    relevant = cfg["relevant"]
    patterns = cfg["ids"]
    args.dirs = args.dirs or cfg["dirs"]
    args.out = args.out or cfg["out"]

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or ".")
    import pico_simulator as sim

    data = sim.load()
    frame = data[cfg["frame"]]
    mapping = id_map(frame)
    print(f"{len(mapping)} identifier spellings mapped from "
          f"{len(frame):,} {args.agency.upper()} records")

    wanted = None
    if args.only_with_comparators:
        if args.agency == "has":
            # HAS states its comparator in the avis text, so only the
            # appraisals the extraction found one in can be cited.
            merged = sim.merged_has_comparators(sim.has_comparators(),
                                                frame)
            wanted = {_norm(k) for k in merged}
        else:
            # The G-BA publishes the zVT as a field, so the appraisals
            # worth indexing are simply those that have one.
            wanted = {_norm(row.get("appraisal_id"))
                      for _, row in frame.iterrows()
                      if str(row.get("comparator_therapy", "") or "").strip()}
        print(f"{len(wanted)} appraisals carry a comparator and will be "
              "indexed")

    urls = {}
    for _, row in frame.iterrows():
        aid = str(row.get("appraisal_id", "") or "").strip()
        if aid:
            urls.setdefault(aid, str(row.get("official_source_url", "") or ""))

    files = []
    for folder in args.dirs:
        if not os.path.isdir(folder):
            print(f"  (no folder {folder})")
            continue
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(".pdf"):
                files.append(os.path.join(folder, name))
    if not files:
        print("No PDFs found. Point --dirs at the folders holding them.")
        return 1
    if args.limit:
        files = files[:args.limit]
    print(f"{len(files)} PDF(s) to read\n")

    docs = document_urls(sim)
    print(f"{len(docs['by_name']):,} document links known from the "
          "workbook, for matching each PDF to its own URL")
    only = {_norm(x) for x in str(args.only).split(",") if x.strip()}

    log = collections.Counter()
    index = collections.defaultdict(list)
    jobs = []
    for position, path in enumerate(files, start=1):
        aid = appraisal_for(path, mapping, patterns)
        if not aid:
            # Two very different misses, and reporting them as one sent me
            # hunting filename patterns when the real answer was that the
            # appraisal simply is not in the workbook.
            name = os.path.basename(path)
            read = [c for pattern in patterns for c in pattern.findall(name)]
            if read:
                log["identifier_not_in_dataset"] += 1
                if log["identifier_not_in_dataset"] <= 5:
                    print(f"    {read[0]} read from {name}, but no such "
                          "appraisal in the workbook")
            else:
                log["no_identifier_in_filename"] += 1
                if log["no_identifier_in_filename"] <= 5:
                    print(f"    no identifier in: {name}")
            continue
        if only and _norm(aid) not in only:
            continue
        if wanted is not None and _norm(aid) not in wanted and not only:
            log["no_comparator_to_cite"] += 1
            continue
        jobs.append((path, aid))

    print(f"{len(jobs):,} PDF(s) to read with {max(1, args.workers)} "
          "worker(s)")
    owner = dict(jobs)
    page_counts = {}
    work = [(path, relevant, args.all_pages) for path, _ in jobs]
    if args.workers > 1 and len(work) > 1:
        import multiprocessing
        pool = multiprocessing.Pool(args.workers)
        results = pool.imap_unordered(_read_one, work, chunksize=4)
    else:
        pool = None
        results = map(_read_one, work)
    for position, (path, found, error) in enumerate(results, start=1):
        if position % 200 == 0:
            print(f"  {position}/{len(work)}...", flush=True)
        aid = owner[path]
        if error:
            log[f"unreadable_{error}"] += 1
            continue
        found, total = found if isinstance(found, tuple) else (found, None)
        url = own_url(path, aid, args.agency, docs, urls)
        if url and total:
            page_counts[url] = int(total)
        if not found:
            log["no_relevant_page"] += 1
            continue
        log["pages_with_own_link" if url else "pages_link_unknown"] += \
            len(found)
        name = os.path.basename(path)
        for number, text in found:
            index[aid].append([number, url, text, name])
        log["indexed"] += 1
    if pool is not None:
        pool.close()
        pool.join()

    if only and os.path.exists(args.out):
        # A targeted rebuild replaces only the appraisals it was asked for
        # and keeps the rest of the existing index exactly as it was.
        previous = {}
        try:
            if str(args.out).endswith(".gz"):
                import gzip
                with gzip.open(args.out, "rt", encoding="utf-8") as fh:
                    previous = json.load(fh)
            else:
                with open(args.out, encoding="utf-8") as fh:
                    previous = json.load(fh)
        except Exception as exc:
            print(f"Could not read the existing {args.out} ({exc}); "
                  "nothing written.")
            return 1
        earlier_counts = previous.pop("__pages__", {}) or {}
        kept = {k: v for k, v in previous.items() if _norm(k) not in only}
        print(f"kept {len(kept):,} appraisals from the existing index, "
              f"replaced {len(previous) - len(kept):,}")
        kept.update(index)
        index = kept
        page_counts = {**earlier_counts, **page_counts}

    # Page counts ride in the same file under a key no appraisal can have.
    # Loaders that predate it skip it: its value is not a list of pages.
    index = dict(index)
    if page_counts:
        index["__pages__"] = page_counts

    # Gzipped by default. The index is one large JSON blob of French prose
    # that git cannot delta between versions, so every push would carry
    # another full copy; compressed it is a quarter of the size and the
    # loader reads it without a decompression step of its own.
    if str(args.out).endswith(".gz"):
        import gzip
        with gzip.open(args.out, "wt", encoding="utf-8") as fh:
            json.dump(index, fh, ensure_ascii=False)
    else:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(index, fh, ensure_ascii=False)
    size = os.path.getsize(args.out) / 1_048_576

    appraisals = {k: v for k, v in index.items() if k != "__pages__"}
    pages = sum(len(v) for v in appraisals.values())
    print(f"\n{pages:,} pages across {len(appraisals):,} appraisals "
          f"-> {args.out} ({size:.1f} MB); page counts for "
          f"{len(page_counts):,} documents")
    for key, count in log.most_common():
        print(f"  {key:28} {count:6}")
    if log["no_identifier_in_filename"]:
        shapes = ("a CT number, a CT_AP number, or the jcms c_ identifier"
                  if args.agency == "has"
                  else "a D number (D-754, D_754) or a dossier number "
                       "(2011-04-15-D-003)")
        print("\nFilenames that could not be placed are the thing to check "
              f"first: the identifier has to appear in the filename, as "
              f"{shapes}.")
    if size > 40:
        print("\nOver 40 MB. Re-run without --all-pages, or keep "
              "--only-with-comparators on, before committing it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
