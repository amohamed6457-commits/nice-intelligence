import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

AGENT = ("Mozilla/5.0 (compatible; HTA-precedent-research/1.0; "
         "contact via the operator of this script)")

BASE = "https://www.nice.org.uk/guidance/{ta}/chapter/{n}"
# A withdrawn or terminated appraisal moves to its own path and 404s at the
# address above, so the main URL failing is not the same as it not existing.
TERMINATED = "https://www.nice.org.uk/guidance/terminated/{ta}"

TAG = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
MARKUP = re.compile(r"<[^>]+>")
SPACES = re.compile(r"[ \t ]+")
BLANK = re.compile(r"\n{3,}")

NAV = re.compile(
    r"(?:Download guidance \(PDF\)|Information for the public|History)"
    r"\s+(.{0,900}?)\s+(?=\d+(?:\.\d+)\s)", re.S)

CHAPTER = re.compile(
    r"(\d{1,2})\s+([A-Z][A-Za-z'\-,]*(?:\s+[a-z][A-Za-z'\-,]*){0,6})")

# Where a committee records what it compared the technology against. The
# wording changed over the years, so the chapter is chosen by title from the
# page's own contents list rather than by a fixed number: a 2001 appraisal
# has no committee discussion chapter at all, it has "4 Evidence".
WANTED = [
    (re.compile(r"committee\s+discussion", re.I), 100),
    # NICE's newest guidance drops the word "committee": "3 Discussion".
    (re.compile(r"^discussion$", re.I), 95),
    (re.compile(r"consideration", re.I), 90),
    (re.compile(r"evidence\s+and\s+interpretation", re.I), 80),
    (re.compile(r"^evidence$", re.I), 60),
    (re.compile(r"clinical\s+need\s+and\s+practice", re.I), 30),
]

BODY_STARTS = re.compile(r"\b\d{1,2}\.\d{1,2}\s")

# A withdrawn appraisal is served as a stub naming its replacement. There is
# no guidance left to read, so it is not a parsing failure and does not
# belong in the same bucket as one.
REPLACED = re.compile(
    r"has\s+been\s+replaced\s+by|this\s+guidance\s+(?:has\s+been\s+)?"
    r"(?:withdrawn|replaced)|is\s+no\s+longer\s+current", re.I)

IS_DISCUSSION = re.compile(
    r"committee\s+discussion|the\s+committee\s+(?:considered|concluded|"
    r"noted|heard|agreed)|evidence\s+review\s+group", re.I)


def chapter_list(page):
    """The appraisal's own contents list, as (number, title).

    Two ways in: the list that follows the page furniture, and - when that
    anchor is absent, which it is on roughly a fifth of pages - the longest
    run of consecutively numbered headings near the top of the page."""
    found = NAV.search(page)
    if found:
        listing = _pairs(found.group(1))
        if len(listing) >= 3:
            return listing
    return _pairs(page[:4000], consecutive=True)


def _pairs(text, consecutive=False):
    seen, out = set(), []
    for number, title in CHAPTER.findall(text):
        number, title = int(number), title.strip()
        if number in seen or len(title) < 4:
            continue
        seen.add(number)
        out.append((number, title))
    if not consecutive:
        return out
    # A real contents list runs 1, 2, 3 ... with no gaps. Anything else is
    # prose that happens to contain numbers.
    out.sort()
    run = []
    for number, title in out:
        if number == len(run) + 1:
            run.append((number, title))
    return run if len(run) >= 3 else []


def best_chapter(listing):
    """The highest-scoring chapter title, or nothing when this appraisal
    has no chapter that records a comparison at all."""
    ranked = []
    for number, title in listing:
        for pattern, score in WANTED:
            if pattern.search(title):
                ranked.append((score, number, title))
                break
    if not ranked:
        return None
    ranked.sort(reverse=True)
    return ranked[0][1], ranked[0][2]


def body_of(page):
    """The chapter text with the site furniture and contents list removed,
    so navigation titles are not read as prose."""
    found = BODY_STARTS.search(page)
    return page[found.start():] if found else ""


def text_of(body):
    body = TAG.sub(" ", body)
    body = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", body, flags=re.I)
    body = MARKUP.sub(" ", body)
    body = html.unescape(body)
    body = SPACES.sub(" ", body)
    return BLANK.sub("\n\n", body).strip()


FAILURES = []
UNMATCHED = []
UNREADABLE = []


def fetch(url, cache_dir, pause, tries=3):
    """One page, cached on disk so a re-run costs nothing and an interrupted
    run resumes where it stopped."""
    name = re.sub(r"[^a-z0-9]+", "_", url.lower()).strip("_")[-120:] + ".txt"
    path = os.path.join(cache_dir, name)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read(), True
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read().decode("utf-8", "replace")
            page = text_of(body)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(page)
            time.sleep(pause)
            return page, False
        except urllib.error.HTTPError as exc:
            FAILURES.append((url, f"HTTP {exc.code}"))
            if exc.code == 404:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("")
                return "", False
            if exc.code in (429, 503):
                time.sleep(pause * (attempt + 1) * 6)
                continue
            return "", False
        except Exception as exc:
            FAILURES.append((url, type(exc).__name__))
            time.sleep(pause * (attempt + 1) * 3)
    return "", False


def chapters_for(ta, cache_dir, pause, log):
    """Chapter 1 for its contents list, then whichever chapter that list says
    holds the comparison. Two fetches per appraisal instead of up to five."""
    first_url = BASE.format(ta=ta, n=1)
    page, cached = fetch(first_url, cache_dir, pause)
    log["cached" if cached else "fetched"] += 1
    if not page:
        page, cached = fetch(TERMINATED.format(ta=ta.lower()),
                             cache_dir, pause)
        log["cached" if cached else "fetched"] += 1
        if page:
            log["terminated"] += 1
            return [(TERMINATED.format(ta=ta.lower()), page)]
        log["no_page"] += 1
        log.setdefault("_failed_ids", [])
        return []

    found = [(first_url, page)]
    if len(page) < 1500 and REPLACED.search(page):
        log["replaced"] += 1
        return []

    listing = chapter_list(page)
    if not listing:
        log["no_contents"] += 1
        UNREADABLE.append((ta, len(page)))
        return found

    choice = best_chapter(listing)
    if not choice:
        log["no_discussion_chapter"] += 1
        UNMATCHED.append((ta, "; ".join(f"{n} {t}" for n, t in listing)))
        return found

    number, title = choice
    if number == 1:
        return found
    url = BASE.format(ta=ta, n=number)
    page, cached = fetch(url, cache_dir, pause)
    log["cached" if cached else "fetched"] += 1
    if page:
        found.append((url, page))
        log["got_discussion"] += 1
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="nice_comparators.json")
    ap.add_argument("--cache", default="nice_chapter_cache")
    ap.add_argument("--pause", type=float, default=0.5)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--oldest-first", action="store_true")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__)) or "."
    sys.path.insert(0, here)
    os.makedirs(args.cache, exist_ok=True)

    import divergence as dv
    import pico_simulator as sim
    from extract_nice_comparators import (basis_of, blocks, cite,
                                           comparators_in, intervention_set,
                                           sentences)

    data = sim.load()
    frame = data["nice"]
    known = dv.vocabulary(data)

    pairs = {}
    for aid, generic in zip(frame["appraisal_id"].astype(str),
                            frame["generic_name"].astype(str)):
        aid = aid.strip().upper()
        if re.fullmatch(r"TA\d{1,4}", aid):
            pairs.setdefault(aid, generic)
    # Newest first. Sorting the ids as strings puts TA003 and the other
    # 2000-2002 appraisals at the front, and those predate the committee
    # discussion chapter entirely - a sample of them measures nothing.
    targets = sorted(pairs, key=lambda t: int(t[2:]),
                     reverse=not args.oldest_first)
    if args.only:
        wanted = {t.strip().upper() for t in args.only.split(",")}
        targets = [t for t in targets if t in wanted]
    if args.limit:
        targets = targets[:args.limit]

    print(f"{len(targets):,} NICE appraisals to read")
    print(f"cache: {args.cache} (delete it to re-fetch)\n")

    out = {}
    log = Counter()
    started = time.time()
    for i, aid in enumerate(targets, 1):
        own = intervention_set(pairs[aid])
        positive, negative, quotes, where = Counter(), Counter(), {}, {}
        section = {}
        for url, page in chapters_for(aid, args.cache, args.pause, log):
            for number, heading, body in blocks(body_of(page) or page):
                for sentence in sentences(body):
                    good, bad = comparators_in(sentence, own, known)
                    for name in good:
                        positive[name] += 1
                        quotes.setdefault(name, sentence[:400])
                        where.setdefault(name, url)
                        section.setdefault(name, cite(number, heading))
                    for name in bad:
                        negative[name] += 1
        if positive:
            out[aid] = [{"comparator": name,
                         "mentions": n,
                         "ruled_out": int(negative.get(name, 0)),
                         "basis": basis_of(quotes.get(name, "")),
                         "section": section.get(name, ""),
                         "quote": quotes.get(name, ""),
                         "url": where.get(name, "")}
                        for name, n in positive.most_common()]
            log["with_comparators"] += 1
        else:
            log["empty"] += 1
        if i % 25 == 0 or i == len(targets):
            rate = i / max(1e-9, time.time() - started)
            left = (len(targets) - i) / max(rate, 1e-9)
            print(f"  {i:>5}/{len(targets)}  "
                  f"{log['with_comparators']:>5} with comparators  "
                  f"{log['fetched']:>6} fetched, {log['cached']:>6} cached  "
                  f"~{left / 60:.0f} min left")
        if i % 100 == 0:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(out, fh, ensure_ascii=False, indent=1)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    rows = sum(len(v) for v in out.values())
    live = max(1, len(targets) - log["replaced"])
    with_chapter = max(1, log["got_discussion"])
    print(f"\n{rows:,} comparator rows across {len(out):,} appraisals")
    print(f"\n  {len(out) / max(1, len(targets)):.0%} of all "
          f"{len(targets):,} appraisals read")
    print(f"  {len(out) / live:.0%} of the {live:,} that have not been "
          f"replaced or withdrawn")
    print(f"  {min(len(out), with_chapter) / with_chapter:.0%} of the "
          f"{with_chapter:,} that publish a chapter recording a comparison")
    print("\n  The last figure is the one to quote: the others count "
          "appraisals\n  that no longer exist or never recorded a "
          "comparator.")
    print(f"{log['empty']:,} appraisals yielded nothing")
    print(f"  {log['got_discussion']:,} had a chapter recording a comparison")
    print(f"  {log['no_discussion_chapter']:,} have no such chapter "
          f"(mostly pre-2010 appraisals, which predate the format)")
    print(f"  {log['no_contents']:,} had no readable contents list")
    print(f"\n  {log['replaced']:,} have been replaced or withdrawn "
          f"(served as a stub, nothing to read)")
    print(f"  {log['no_page']:,} could not be fetched")
    print(f"  {log['terminated']:,} were found at the terminated-guidance "
          f"address instead")
    if UNMATCHED:
        print("\n  appraisals whose contents list matched no comparison "
              "chapter:")
        for ta, listing in UNMATCHED[:12]:
            print(f"    {ta}: {listing[:150]}")
    if FAILURES:
        with open("nice_fetch_failures.csv", "w", encoding="utf-8") as fh:
            fh.write("url,reason\n")
            for url, why in FAILURES:
                fh.write(f"{url},{why}\n")
        seen = Counter(why for _, why in FAILURES)
        print(f"\n  fetch failures by reason: {dict(seen)}")
        print("  -> nice_fetch_failures.csv")
    print(f"-> {args.out}")
    print("\nSpot-check twenty rows against the chapter before trusting it.")


if __name__ == "__main__":
    main()
