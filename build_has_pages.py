import argparse
import collections
import json
import os
import re
import sys

# Page text is kept only where a comparator could plausibly be stated. A
# HAS avis runs to dozens of pages and almost none of them carry the
# comparator, so indexing everything would produce a file too large to
# deploy for no gain in citations.
RELEVANT = re.compile(
    r"par\s+rapport\s+(?:aux|au|à|a)\b|\bversus\b|\bcomparateurs?\b"
    r"|\bcomparaison\b|strat[ée]gie\s+th[ée]rapeutique"
    r"|place\s+dans\s+la\s+strat[ée]gie", re.I)
# Deliberately NOT matching bare SMR, ASMR or "service médical rendu".
# Those run through every page of an avis, including headers, so they
# filtered almost nothing: a first run kept 14 pages per appraisal. The
# conclusions that actually name a comparator say "ASMR IV par rapport
# au ..." and are still caught by the comparison wording above.

# Identifier shapes that appear in HAS filenames, most specific first.
ID_PATTERNS = [
    re.compile(r"(CT_AP[-_]?\d+)", re.I),
    re.compile(r"(CT[-_]?\d+)", re.I),
    re.compile(r"(HAS[-_][cp]_\d+)", re.I),
    # Not \b: an underscore counts as a word character, so \b fails on the
    # commonest filename shape of all, "avis_c_399787_ct.pdf".
    re.compile(r"(?<![A-Za-z0-9])(c_\d{5,})(?![0-9])", re.I),
]

WINDOW = 520


def around_matches(text, limit=2):
    """The parts of a page near its comparison wording.

    Keeping the first 2,200 characters of a page was both wasteful and
    wrong: on a page whose comparator sentence sits near the bottom, the
    head of the page is the one part guaranteed not to contain it. Windows
    centred on the matches hold the sentence that matters and roughly
    halve the file."""
    spans = []
    for found in RELEVANT.finditer(text):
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
        out.setdefault(_norm(aid), aid)
        url = str(row.get("official_source_url", "") or "")
        found = re.search(r"/(c_\d+|p_\d+)/", url)
        if found:
            out.setdefault(_norm(found.group(1)), aid)
    return out


def appraisal_for(filename, mapping):
    stem = os.path.basename(str(filename))
    for pattern in ID_PATTERNS:
        for candidate in pattern.findall(stem):
            hit = mapping.get(_norm(candidate))
            if hit:
                return hit
    return ""


def pages_of(path, keep_all=False):
    """[(page number, text)] for the pages worth indexing."""
    import pdfplumber
    out = []
    with pdfplumber.open(path) as book:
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
            kept = around_matches(text)
            if kept:
                out.append((number, kept))
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Per-page text index for HAS avis PDFs, so a HAS "
                    "comparator can cite a page the way a G-BA one does.")
    ap.add_argument("--dirs", nargs="+",
                    default=["has_pdfs", "has_ct_pdfs"])
    ap.add_argument("--out", default="has_pages.json.gz",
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
    args = ap.parse_args()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or ".")
    import pico_simulator as sim

    data = sim.load()
    frame = data["has"]
    mapping = id_map(frame)
    print(f"{len(mapping)} identifier spellings mapped from "
          f"{len(frame):,} HAS records")

    wanted = None
    if args.only_with_comparators:
        merged = sim.merged_has_comparators(sim.has_comparators(), frame)
        wanted = {_norm(k) for k in merged}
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

    log = collections.Counter()
    index = collections.defaultdict(list)
    for position, path in enumerate(files, start=1):
        if position % 200 == 0:
            print(f"  {position}/{len(files)}...", flush=True)
        aid = appraisal_for(path, mapping)
        if not aid:
            log["filename_not_recognised"] += 1
            if log["filename_not_recognised"] <= 5:
                print(f"    cannot place: {os.path.basename(path)}")
            continue
        if wanted is not None and _norm(aid) not in wanted:
            log["no_comparator_to_cite"] += 1
            continue
        try:
            found = pages_of(path, args.all_pages)
        except Exception as exc:
            log[f"unreadable_{type(exc).__name__}"] += 1
            continue
        if not found:
            log["no_relevant_page"] += 1
            continue
        url = urls.get(aid, "")
        for number, text in found:
            index[aid].append([number, url, text])
        log["indexed"] += 1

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

    pages = sum(len(v) for v in index.values())
    print(f"\n{pages:,} pages across {len(index):,} appraisals "
          f"-> {args.out} ({size:.1f} MB)")
    for key, count in log.most_common():
        print(f"  {key:28} {count:6}")
    if log["filename_not_recognised"]:
        print("\nFilenames that could not be placed are the thing to check "
              "first: the identifier has to appear in the filename, as a "
              "CT number, a CT_AP number, or the jcms c_ identifier.")
    if size > 40:
        print("\nOver 40 MB. Re-run without --all-pages, or keep "
              "--only-with-comparators on, before committing it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
