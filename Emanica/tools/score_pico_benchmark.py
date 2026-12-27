"""Score PICO screening against your own checked decisions (roadmap section 05).

For each benchmark question: run it on the PICO screening page, check the candidates and
mark each one Include (eligible) or Exclude (not eligible) in the review list, add any
eligible record the screening missed on the workbook's "Missed records" sheet, and export.
Put the workbooks in one folder and run:

    py -3 Emanica\\tools\\score_pico_benchmark.py "C:\\path\\to\\benchmark folder"
    py -3 Emanica\\tools\\score_pico_benchmark.py folder --price-in 3 --price-out 15

It reports, over every question and per question:
  exact-match precision     share of Exact matches you marked Include
  exact + direct precision  the same for Exact and Direct candidates together
  recall                    share of your eligible records that came out Exact or Direct.
                            Eligible: an Include on an Exact, Direct, Unresolved or Excluded
                            row, an Include on a Contextual row whose "Reviewer override
                            (tier)" says Exact or Direct, and the records you listed as missed.
                            An Include on a Contextual row without an override is a relevant
                            alternative, not a missed direct precedent: it is reported as
                            contextual relevance and kept out of recall.
  exclusion precision       share of Excluded rows you did not mark Include (the hard gates
                            must not remove eligible records)
  contextual relevance      share of Contextual rows you marked Include
  overrides                 the tiers you changed in "Reviewer override (tier)"
  false-positive categories the criteria behind Exact or Direct records you marked Exclude
  unresolved rate           share of candidates left Unresolved
  citation availability     share of Exact and Direct records with indexed endpoints
  time and API use          screening time, review time (from "Screened at" to "Exported"),
                            Claude calls and tokens; cost when you give current prices
                            (USD per million tokens) with --price-in/--price-out
Rows still marked Review are left out of precision and recall, and counted.
Agree your thresholds before you score. A benchmark scored this way is your own check of
the screening, not an external validation.
"""
import argparse, collections, datetime, pathlib, re, sys

try:
    from openpyxl import load_workbook
except ImportError:
    raise SystemExit("This tool needs openpyxl: py -3 -m pip install openpyxl")

TIERS = ["Exact match", "Direct candidate", "Contextual", "Unresolved", "Excluded"]


def read_book(path):
    wb = load_workbook(path, read_only=True, data_only=True)
    if "Screening" not in wb.sheetnames:
        return None
    rows = list(wb["Screening"].iter_rows(values_only=True))
    head = [str(h or "") for h in rows[0]]
    need = ["Decision (yours)", "Match tier", "Appraisal ID", "Criteria checked", "Matching endpoints (page)", "Clinical endpoints indexed"]
    if any(h not in head for h in need):
        return None
    ix = {h: i for i, h in enumerate(head)}
    records = [{h: (r[ix[h]] if ix[h] < len(r) else None) for h in head} for r in rows[1:] if r and r[ix["Appraisal ID"]]]
    about = {}
    if "About this screening" in wb.sheetnames:
        for r in wb["About this screening"].iter_rows(values_only=True):
            if r and r[0]:
                about[str(r[0])] = str(r[1] or "")
    missed = []
    if "Missed records" in wb.sheetnames:
        for r in list(wb["Missed records"].iter_rows(values_only=True))[1:]:
            if r and r[0] and str(r[0]).strip():
                missed.append(str(r[0]).strip())
    return {"file": path.name, "records": records, "about": about, "missed": missed}


def numbers(text, name):
    m = re.search(r"(\d+) " + name, text or "")
    return int(m.group(1)) if m else 0


def stamp(text):
    try:
        return datetime.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def tier_of(text):
    t = str(text or "").strip().lower()
    return next((x for x in TIERS if x.lower().startswith(t[:5])), "") if t else ""


def share(a, b):
    return f"{a}/{b} ({a / b:.0%})" if b else "n/a"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=pathlib.Path, help="folder of exported Emanica_screening_*.xlsx workbooks")
    p.add_argument("--price-in", type=float, default=None, help="USD per million input tokens (current price; none assumed)")
    p.add_argument("--price-out", type=float, default=None, help="USD per million output tokens (current price; none assumed)")
    a = p.parse_args()
    books = [b for b in (read_book(f) for f in sorted(a.folder.glob("*.xlsx"))) if b]
    if not books:
        raise SystemExit(f"No screening workbooks in {a.folder}. Export them from the PICO screening page.")
    total = collections.Counter()
    fp = collections.Counter()
    overrides = collections.Counter()
    per = []
    for b in books:
        recs = b["records"]
        c = collections.Counter()
        for r in recs:
            tier, dec = str(r["Match tier"] or ""), str(r["Decision (yours)"] or "Review")
            override = tier_of(r.get("Reviewer override (tier)"))
            top = tier in ("Exact match", "Direct candidate")
            c["candidates"] += 1
            c["unresolved"] += tier == "Unresolved"
            if override and override != tier:
                overrides[(tier, override)] += 1
            if dec == "Review":
                c["unchecked"] += 1
                continue
            inc = dec == "Include"
            if tier == "Exact match":
                c["exact"] += 1; c["exact_ok"] += inc
            if top:
                c["top"] += 1; c["top_ok"] += inc
                c["top_cited"] += bool(str(r["Matching endpoints (page)"] or "").strip()) or "rows" in str(r["Clinical endpoints indexed"] or "")
                if not inc:
                    for part in str(r["Criteria checked"] or "").split("; "):
                        part = re.sub(r"^R\d+\s+", "", part)
                        if part[:1] in "✗≠?":
                            fp[re.sub(r"\s*\(.*", "", part)] += 1
            if tier == "Excluded":
                c["excluded"] += 1; c["excluded_ok"] += not inc
            if tier == "Contextual":
                c["contextual"] += 1; c["contextual_inc"] += inc
            # eligible for recall: see the docstring
            eligible = inc and (tier != "Contextual" or override in ("Exact match", "Direct candidate"))
            c["include"] += eligible
            if eligible and top:
                c["found"] += 1
        found_ids = {str(r["Appraisal ID"]) for r in recs}
        c["missed"] = len([m for m in b["missed"] if m not in found_ids])
        about = b["about"]
        ms = numbers(about.get("Screening time", ""), "ms")
        claude = about.get("Claude", "")
        c["ms"] = ms
        t0, t1 = stamp(about.get("Screened at", "")), stamp(about.get("Exported", ""))
        c["review_s"] = int((t1 - t0).total_seconds()) if t0 and t1 and t1 >= t0 else 0
        c["timed"] = 1 if c["review_s"] else 0
        c["calls"] = numbers(claude, "calls")
        c["tok_in"] = numbers(claude, "input")
        c["tok_out"] = numbers(claude, "output")
        total.update(c)
        per.append((b, c))

    def recall(c):
        return share(c["found"], c["include"] + c["missed"])

    print(f"Questions scored: {len(books)}  ({sum(c['candidates'] for _, c in per)} candidates; {total['unchecked']} still marked Review and left out)\n")
    print("Overall")
    print("  Exact-match precision    ", share(total["exact_ok"], total["exact"]))
    print("  Exact + direct precision ", share(total["top_ok"], total["top"]))
    print("  Recall (exact + direct)  ", recall(total), f"  (includes {total['missed']} records you listed as missed)")
    print("  Exclusion precision      ", share(total["excluded_ok"], total["excluded"]), "of checked Excluded rows you did not include")
    print("  Contextual relevance     ", share(total["contextual_inc"], total["contextual"]), "of checked Contextual rows you included (kept out of recall)")
    print("  Unresolved rate          ", share(total["unresolved"], total["candidates"]))
    print("  Citation availability    ", share(total["top_cited"], total["top"]), "of exact and direct records have indexed endpoints")
    n = len(books)
    print(f"  Screening time           {total['ms'] / n:.0f} ms a question on average")
    if total["timed"]:
        avg = total['review_s'] / total['timed']
        print(f"  Review time              {avg / 60:.1f} minutes a question on average (from screening to export)" if avg >= 120 else
              f"  Review time              {avg:.0f} seconds a question on average (from screening to export)")
    print(f"  Claude                   {total['calls']} calls, {total['tok_in']} input and {total['tok_out']} output tokens"
          + (f"; about ${(total['tok_in'] * a.price_in + total['tok_out'] * a.price_out) / 1e6:.4f} in all, ${(total['tok_in'] * a.price_in + total['tok_out'] * a.price_out) / 1e6 / n:.4f} a question"
             if a.price_in is not None and a.price_out is not None else " (give --price-in and --price-out for a cost)"))
    if overrides:
        print("\n  Tiers you overrode:")
        for (a_, b_), v in overrides.most_common():
            print(f"    {v:4}  {a_} → {b_}")
    if fp:
        print("\n  Criteria behind exact or direct records you excluded:")
        for k, v in fp.most_common(10):
            print(f"    {v:4}  {k}")
    print("\nPer question")
    for b, c in per:
        q = b["about"].get("PICO question", "") or b["file"]
        print(f"  {q[:70]:70}  exact {share(c['exact_ok'], c['exact']):>12}  exact+direct {share(c['top_ok'], c['top']):>12}  recall {recall(c):>12}  unresolved {c['unresolved']}")


if __name__ == "__main__":
    main()
