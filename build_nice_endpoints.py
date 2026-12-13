import argparse
import collections
import json
import os
import re
import sys

import build_nice_comparators as nice
from extract_nice_endpoints import extract


def main():
    ap = argparse.ArgumentParser(
        description="Outcomes, study design and trial names per NICE "
                    "appraisal, read from the chapter cache the comparator "
                    "build already filled. Pure pattern matching - no "
                    "model call, so it is the same class of tool as "
                    "build_nice_comparators.py.")
    ap.add_argument("--out", default="nice_endpoints.json")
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
        # Read what is already on disk and fetch nothing. The cache was
        # filled by the comparator build, so a full run costs no requests
        # to nice.org.uk at all.
        real_fetch = nice.fetch

        def cached_only(url, cache_dir, pause, tries=3):
            name = re.sub(r"[^a-z0-9]+", "_",
                          url.lower()).strip("_")[-120:] + ".txt"
            if not os.path.exists(os.path.join(cache_dir, name)):
                return "", False
            return real_fetch(url, cache_dir, pause, tries)

        nice.fetch = cached_only

    log = collections.Counter()
    out, read = {}, 0
    outcome_tally = collections.Counter()
    design_tally = collections.Counter()
    treatment_tally = collections.Counter()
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
        for record in found["outcomes"]:
            outcome_tally[record["outcome"]] += 1
            for note in record["committee_treatment"]:
                treatment_tally[note] += 1
        for design in found["study_design"]:
            design_tally[design] += 1

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    share = f"{len(out) / read:.0%}" if read else "n/a"
    print(f"\n{len(out)} appraisals with extracted evidence, from {read} "
          f"read ({share}) -> {args.out}")

    with_design = sum(1 for v in out.values() if v["study_design"])
    with_trial = sum(1 for v in out.values() if v["trials"])
    with_outcome = sum(1 for v in out.values() if v["outcomes"])
    print(f"  outcomes     {with_outcome:>5}")
    print(f"  study design {with_design:>5}")
    print(f"  trial names  {with_trial:>5}")

    print("\nOutcomes, by how many appraisals discuss them:")
    for name, count in outcome_tally.most_common():
        print(f"  {count:>5}  {name}")
    print("\nStudy designs:")
    for name, count in design_tally.most_common():
        print(f"  {count:>5}  {name}")
    print("\nCommittee treatment of an outcome:")
    for name, count in treatment_tally.most_common():
        print(f"  {count:>5}  {name}")

    # An appraisal carrying every outcome usually means the match ran over
    # cost-effectiveness chapters, where outcome names appear inside
    # modelling discussion rather than as measured results.
    crowded = [ta for ta, v in out.items() if len(v["outcomes"]) >= 7]
    if crowded:
        print(f"\n{len(crowded)} appraisal(s) matched 7 or more outcomes. "
              "Read two before trusting the set - that many usually means "
              "the modelling chapters were included, where an outcome name "
              "is an extrapolated curve rather than a trial result.")
        print("  " + ", ".join(sorted(crowded)[:12]))
    thin = [ta for ta, v in out.items() if not v["outcomes"]]
    if thin:
        print(f"\n{len(thin)} appraisal(s) gave a design or a trial but no "
              "outcome. Those are usually terminated appraisals with only "
              "a short page published.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
