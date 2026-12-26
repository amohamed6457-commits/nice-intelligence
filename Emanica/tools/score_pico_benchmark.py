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
  recall                    share of your Include records (with the missed ones) that came
                            out Exact or Direct
  false-positive categories the criteria behind Exact or Direct records you marked Exclude
  unresolved rate           share of candidates left Unresolved
  citation availability     share of Exact and Direct records with an endpoint page
  time and API use          screening time, Claude calls and tokens; cost when you give
                            current prices (USD per million tokens) with --price-in/--price-out
Rows still marked Review are left out of precision and recall, and counted.
Agree your thresholds before you score. A benchmark scored this way is your own check of
the screening, not an external validation.
"""
import argparse, collections, pathlib, re, sys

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
    per = []
    for b in books:
        recs = b["records"]
        c = collections.Counter()
        for r in recs:
            tier, dec = str(r["Match tier"] or ""), str(r["Decision (yours)"] or "Review")
            top = tier in ("Exact match", "Direct candidate")
            c["candidates"] += 1
            c["unresolved"] += tier == "Unresolved"
            if dec == "Review":
                c["unchecked"] += 1
                continue
            inc = dec == "Include"
            c["include"] += inc
            if tier == "Exact match":
                c["exact"] += 1; c["exact_ok"] += inc
            if top:
                c["top"] += 1; c["top_ok"] += inc
                c["top_cited"] += bool(str(r["Matching endpoints (page)"] or "").strip()) or "rows" in str(r["Clinical endpoints indexed"] or "")
                if not inc:
                    for part in str(r["Criteria checked"] or "").split("; "):
                        if part[:1] in "✗≠?":
                            fp[re.sub(r"\s*\(.*", "", part)] += 1
            if inc and top:
                c["found"] += 1
        found_ids = {str(r["Appraisal ID"]) for r in recs}
        c["missed"] = len([m for m in b["missed"] if m not in found_ids])
        about = b["about"]
        ms = numbers(about.get("Screening time", ""), "ms")
        claude = about.get("Claude", "")
        c["ms"] = ms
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
    print("  Unresolved rate          ", share(total["unresolved"], total["candidates"]))
    print("  Citation availability    ", share(total["top_cited"], total["top"]), "of exact and direct records have indexed endpoints")
    n = len(books)
    print(f"  Screening time           {total['ms'] / n:.0f} ms a question on average")
    print(f"  Claude                   {total['calls']} calls, {total['tok_in']} input and {total['tok_out']} output tokens"
          + (f"; about ${(total['tok_in'] * a.price_in + total['tok_out'] * a.price_out) / 1e6:.4f} in all, ${(total['tok_in'] * a.price_in + total['tok_out'] * a.price_out) / 1e6 / n:.4f} a question"
             if a.price_in is not None and a.price_out is not None else " (give --price-in and --price-out for a cost)"))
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
