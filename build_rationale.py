import argparse
import collections
import json
import os
import re
import sys

import build_nice_comparators as nice
from extract_rationale import extract


def main():
    ap = argparse.ArgumentParser(
        description="The 'why the committee made these recommendations' box "
                    "per NICE appraisal, read from the chapter cache the "
                    "comparator build already filled.")
    ap.add_argument("--out", default="nice_rationale.json")
    ap.add_argument("--cache", default="nice_chapter_cache")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--cache-only", action="store_true", default=True)
    ap.add_argument("--allow-fetch", dest="cache_only", action="store_false")
    args = ap.parse_args()

    if not os.path.isdir(args.cache):
        print(f"No cache at {args.cache}. Run build_nice_comparators.py "
              "first, or point --cache at it.")
        return 1

    here = os.path.dirname(os.path.abspath(__file__)) or "."
    sys.path.insert(0, here)
    import pico_simulator as sim
    seen = set()
    for value in sim.load()["nice"]["appraisal_id"].astype(str):
        value = value.strip().upper()
        if re.fullmatch(r"TA\d{1,4}", value):
            seen.add(value)
    ids = sorted(seen, key=lambda t: int(t[2:]), reverse=True)
    if args.only:
        wanted = {x.strip().upper() for x in args.only.split(",")
                  if x.strip()}
        ids = [i for i in ids if i in wanted]
    if args.limit:
        ids = ids[:args.limit]

    if args.cache_only:
        real_fetch = nice.fetch

        def cached_only(url, cache_dir, pause, tries=3):
            name = re.sub(r"[^a-z0-9]+", "_",
                          url.lower()).strip("_")[-120:] + ".txt"
            if not os.path.exists(os.path.join(cache_dir, name)):
                return "", False
            return real_fetch(url, cache_dir, pause, tries)

        nice.fetch = cached_only

    log = collections.Counter()
    out, read, with_restriction = {}, 0, 0
    for position, ta in enumerate(ids, 1):
        if position % 200 == 0:
            print(f"  {position}/{len(ids)}...", flush=True)
        try:
            pages = nice.chapters_for(ta, args.cache, 0.0, log)
        except Exception as exc:
            log[f"error_{type(exc).__name__}"] += 1
            continue
        if not pages:
            continue
        read += 1
        found = extract(pages)
        if not found:
            continue
        out[str(ta).upper()] = found
        if found.get("restrictions"):
            with_restriction += 1

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    share = f"{len(out) / read:.0%}" if read else "n/a"
    print(f"\n{len(out)} rationale boxes from {read} appraisals read "
          f"({share}) -> {args.out}")
    print(f"{with_restriction} of them state a restriction")
    lengths = sorted(len(v["rationale"]) for v in out.values())
    if lengths:
        middle = lengths[len(lengths) // 2]
        print(f"median length {middle} characters, "
              f"shortest {lengths[0]}, longest {lengths[-1]}")
        print("\nA very short box usually means the heading matched but the "
              "text after it did not belong to it. Read two or three of "
              "the shortest before trusting the set.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
