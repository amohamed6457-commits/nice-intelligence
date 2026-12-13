import argparse
import collections
import json
import os
import re
import sys

from extract_has_design import extract

SECTIONS = "has_clinical_sections.json"
QUOTES = "has_endpoint_quotes.json"
OUT = "has_design.json"


def norm_id(value):
    return re.sub(r"[^A-Za-z0-9]+", "", str(value or "")).upper()


def from_quotes(path):
    """Committee passages out of the endpoint quote store.

    Keyed "CT-399787#3.1|0", so the appraisal is everything before the
    hash. Several quotes per appraisal are concatenated: a design is
    usually stated once in a methods sentence and the endpoint quotes
    around it are the only copy of that text still on disk.

    Coverage is partial by construction - these passages were located for
    their figures, not for their design - so the run reports how many
    appraisals yielded nothing and the PDF path exists for the rest."""
    store = load(path)
    if not isinstance(store, dict):
        return None
    grouped = {}
    for key, value in store.items():
        text = ""
        if isinstance(value, dict):
            text = str(value.get("quote") or "")
        elif isinstance(value, str):
            text = value
        if not text.strip():
            continue
        appraisal = str(key).partition("|")[0].partition("#")[0]
        grouped.setdefault(appraisal, []).append(text)
    return grouped


def from_pdfs(folder, limit=0, notes=None):
    """Clinical section text read straight from the avis PDFs.

    The slow but complete path: every appraisal with a cached PDF yields
    text, whether or not an endpoint quote was ever located in it. Only
    the first pages are read - the Commission states the study design in
    its methods section near the front, and reading whole avis would
    multiply the run time for text that repeats the same designs."""
    try:
        import pdfplumber
    except ImportError:
        sys.exit("pdfplumber is not installed: pip install pdfplumber")
    if not os.path.isdir(folder):
        return None
    if notes is None:
        notes = collections.Counter()
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".pdf"))
    notes["pdfs_found"] = len(names)
    if limit:
        names = names[:limit]
    grouped = {}
    for position, name in enumerate(names, 1):
        if position % 50 == 0:
            print(f"  {position}/{len(names)} PDFs...", flush=True)
        found = re.search(r"c[_-]?(\d{5,7})", name, re.I)
        appraisal = f"CT-{found.group(1)}" if found else os.path.splitext(name)[0]
        try:
            with pdfplumber.open(os.path.join(folder, name)) as pdf:
                total = len(pdf.pages)
                pages = [(p.extract_text() or "") for p in pdf.pages[:14]]
        except Exception as exc:
            notes["unreadable_pdf"] += 1
            notes[f"  error_{type(exc).__name__}"] += 1
            continue
        text = "\n".join(pages).strip()
        if not text:
            # No text at all means a scanned avis. That is a different
            # problem from an avis that genuinely describes no study, and
            # counting them together hides however many need OCR.
            notes["no_text_extracted"] += 1
            continue
        if len(text) < 400:
            notes["almost_no_text"] += 1
        if total > 14:
            notes["longer_than_14_pages"] += 1
        grouped.setdefault(appraisal, []).append(text)
    return grouped


def load(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        sys.exit(f"{path} could not be read ({exc}).")


def merge(paths, out_path):
    """Combine design files into one, keeping every design each found.

    The quote store covers far more appraisals; the PDFs carry the methods
    sentences the quote store never sampled. Neither is a subset of the
    other, so the union is strictly better than either - and the per-source
    counts show which one earned its place."""
    merged = {}
    # What each source holds, so its contribution can be measured against
    # the others rather than against an empty file. Counting as you merge
    # makes the first source look productive by construction - it starts
    # from nothing, so everything in it counts as new, whatever the other
    # sources also hold.
    held = {}
    for path in paths:
        store = load(path)
        if not isinstance(store, dict):
            print(f"  skipped {path}: not an object keyed by appraisal")
            continue
        label = os.path.basename(path)
        held[label] = {
            key: set(record.get("study_design") or [])
            for key, record in store.items() if isinstance(record, dict)}
        for key, record in store.items():
            if not isinstance(record, dict):
                continue
            target = merged.setdefault(key, {
                "appraisal_id": record.get("appraisal_id", key),
                "study_design": [], "phases": [],
                "patients_enrolled": None, "quote": "", "sources": []})
            added = False
            for design in record.get("study_design") or []:
                if design not in target["study_design"]:
                    target["study_design"].append(design)
                    added = True
            for phase in record.get("phases") or []:
                if phase not in target["phases"]:
                    target["phases"].append(phase)
                    added = True
            value = record.get("patients_enrolled")
            if value is not None and (target["patients_enrolled"] is None
                                      or value > target["patients_enrolled"]):
                target["patients_enrolled"] = value
            # The longer quote is the one more likely to carry the whole
            # design sentence rather than a clause of it.
            quote = str(record.get("quote") or "")
            if len(quote) > len(target["quote"]):
                target["quote"] = quote
            if label not in target["sources"]:
                target["sources"].append(label)

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, ensure_ascii=False, indent=1)

    print(f"\n{len(merged):,} appraisals -> {out_path}")

    # Measured against the other sources, not against an empty file: what
    # would be lost if this source were dropped. An order-dependent count
    # flatters whichever file happens to be named first.
    print("\nWhat each source uniquely contributes:")
    for label, store in held.items():
        others = [v for k, v in held.items() if k != label]
        only_rows = sum(1 for key in store
                        if not any(key in other for other in others))
        only_designs = 0
        for key, designs in store.items():
            elsewhere = set()
            for other in others:
                elsewhere |= other.get(key, set())
            only_designs += len(designs - elsewhere)
        print(f"  {label}")
        print(f"      appraisals no other source has : {only_rows:,}")
        print(f"      designs no other source found  : {only_designs:,}")
    both = sum(1 for v in merged.values() if len(v["sources"]) > 1)
    print(f"\n{both:,} appraisal(s) appear in more than one source.")
    tally = collections.Counter()
    for record in merged.values():
        for design in record["study_design"]:
            tally[design] += 1
    print("\nMerged study designs:")
    for name, count in tally.most_common():
        print(f"  {count:>6}  {name}")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="Study design, phase and enrolled population per HAS "
                    "appraisal, read from the clinical sections the "
                    "endpoint extraction already parsed. Pure pattern "
                    "matching on French committee text - no model call.")
    ap.add_argument("--sections", default=SECTIONS)
    ap.add_argument("--quotes", default="",
                    help=f"read committee passages from the endpoint quote "
                         f"store instead, e.g. {QUOTES}")
    ap.add_argument("--pdfs", default="",
                    help="read the avis PDFs directly, e.g. has_pdfs")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="",
                    help="comma-separated appraisal ids")
    ap.add_argument("--force", action="store_true",
                    help="replace a larger existing output")
    ap.add_argument("--merge", default="",
                    help="comma-separated design files to combine")
    args = ap.parse_args()

    if args.merge:
        paths = [p.strip() for p in args.merge.split(",") if p.strip()]
        missing = [p for p in paths if not os.path.exists(p)]
        if missing:
            print("not found: " + ", ".join(missing))
            return 1
        return merge(paths, args.out)

    notes = collections.Counter()
    if args.pdfs:
        source = f"PDFs in {args.pdfs}"
        store = from_pdfs(args.pdfs, args.limit, notes)
        if store is None:
            print(f"No folder at {args.pdfs}.")
            return 1
    elif args.quotes:
        source = args.quotes
        store = from_quotes(args.quotes)
        if store is None:
            print(f"{args.quotes} is missing or is not an object keyed by "
                  "endpoint. Nothing to read.")
            return 1
    else:
        source = args.sections
        store = load(args.sections)
        if store is None:
            print(f"No clinical sections at {args.sections}.")
            print("That file is not written by every build. Two sources "
                  "already on disk work instead:")
            print(f"  --quotes {QUOTES}      instant, partial coverage")
            print("  --pdfs has_pdfs                      slow, complete")
            return 1
        if not isinstance(store, dict):
            print(f"{args.sections} holds a {type(store).__name__}, not an "
                  "object keyed by appraisal. Nothing to read.")
            return 1

    keys = list(store)
    if args.only:
        wanted = {norm_id(x) for x in args.only.split(",") if x.strip()}
        keys = [k for k in keys
                if norm_id(str(k).partition("#")[0]) in wanted]
    if args.limit and not args.pdfs:
        keys = keys[:args.limit]

    out = {}
    design_tally = collections.Counter()
    phase_tally = collections.Counter()
    enrolled = []
    empty = 0
    for key in keys:
        appraisal = str(key).partition("#")[0]
        found = extract(store[key])
        if not found:
            empty += 1
            continue
        # One appraisal can hold several sections. Designs union across
        # them, because a submission with a randomised pivotal trial and a
        # single-arm supporting study has both, and the enrolled figure
        # takes the largest - that is the pivotal trial.
        record = out.setdefault(norm_id(appraisal), {
            "appraisal_id": appraisal, "study_design": [], "phases": [],
            "patients_enrolled": None, "quote": ""})
        for design in found["study_design"]:
            if design not in record["study_design"]:
                record["study_design"].append(design)
        for phase in found["phases"]:
            if phase not in record["phases"]:
                record["phases"].append(phase)
        if found["patients_enrolled"] is not None:
            current = record["patients_enrolled"]
            if current is None or found["patients_enrolled"] > current:
                record["patients_enrolled"] = found["patients_enrolled"]
        if found["quote"] and not record["quote"]:
            record["quote"] = found["quote"]

    for record in out.values():
        for design in record["study_design"]:
            design_tally[design] += 1
        for phase in record["phases"]:
            phase_tally[phase] += 1
        if record["patients_enrolled"] is not None:
            enrolled.append(record["patients_enrolled"])

    # A --limit run writing over a full one destroys hours of work and the
    # only sign is a smaller number in the summary, which reads like
    # progress. Refuse the write instead and name both counts.
    existing = load(args.out)
    if isinstance(existing, dict) and len(existing) > len(out) * 2 \
            and not args.force:
        print(f"\nREFUSED to write {args.out}: it holds "
              f"{len(existing):,} appraisals and this run produced only "
              f"{len(out):,}.")
        print("Nothing was changed. Write somewhere else with --out, or "
              "pass --force if replacing it is what you meant.")
        return 1

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    # A record is written for a design, a phase OR an enrolled count, so
    # "with a study design" overstated it: several hundred carry only a
    # patient number. The three are reported separately, because the
    # design figure is the one anybody will quote.
    with_design = sum(1 for v in out.values() if v["study_design"])
    design_only_phase = sum(1 for v in out.values()
                            if not v["study_design"] and v["phases"])
    count_only = sum(1 for v in out.values()
                     if not v["study_design"] and not v["phases"])
    print(f"\n{len(out):,} appraisals with something extracted, from "
          f"{len(keys):,} read in {source} -> {args.out}")
    print(f"  with a study design       : {with_design:,}")
    if design_only_phase:
        print(f"  phase only, no design     : {design_only_phase:,}")
    if count_only:
        print(f"  patient count only        : {count_only:,}")
    print(f"  nothing extracted at all  : {empty:,}")
    for label, count in notes.most_common():
        if label != "pdfs_found":
            print(f"  {label:<26}: {count:,}")
    if keys:
        # Design coverage, not "something extracted" coverage: a record
        # carrying only a patient count is not a study design, and the
        # looser figure reads as better than it is.
        print(f"  design coverage           : "
              f"{with_design / len(keys):.0%}")
    with_quote = sum(1 for v in out.values() if v["quote"])
    print(f"  with a supporting quote   : {with_quote:,}")

    print("\nStudy designs, by appraisals:")
    for name, count in design_tally.most_common():
        print(f"  {count:>6}  {name}")
    if phase_tally:
        print("\nPhases:")
        for name, count in sorted(phase_tally.items()):
            print(f"  {count:>6}  {name}")
    if enrolled:
        enrolled.sort()
        middle = enrolled[len(enrolled) // 2]
        print(f"\nEnrolled population stated for {len(enrolled):,} "
              f"appraisals — median {middle:,}, "
              f"smallest {enrolled[0]:,}, largest {enrolled[-1]:,}")
        print("  A largest value in the tens of thousands is usually a "
              "registry rather than a trial. Check the two largest before "
              "quoting any of these.")

    if "Non-randomised" in design_tally:
        print(f"\n{design_tally['Non-randomised']:,} appraisal(s) state "
              "explicitly that a study was NOT randomised. Those are "
              "recorded as Non-randomised rather than dropped - a "
              "screener needs that fact more than a blank.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
