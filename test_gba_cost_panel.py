"""Checks for gba_cost_panel: formatting, the cost blocks, the differences,
the detail tables and, given the hand-coding workbook, the export.

    python test_gba_cost_panel.py
    GBA_GOLD=CE_extraction_check_2026-12-14.xlsx python test_gba_cost_panel.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gba_cost_panel as G

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


URL = "https://www.g-ba.de/downloads/39-261-1/2015-11-05_AM-RL-XII_Test_D-999_BAnz.pdf"
OLD = "https://www.g-ba.de/downloads/39-261-0/2014-01-01_AM-RL-XII_Test_D-999_BAnz.pdf"
SAMPLE = {
    "appraisal_id": "D-999", "medicine": "Testinib", "decision_date": "2015-11-05",
    "price_date": "2015-10-01", "cost_pages": "13–14", "indication": "Test cancer",
    "sources": [
        {"link_type": "Sample link", "role": "Final decision", "resolution": "2015-11-05",
         "language": "German", "price_basis": "After statutory rebates", "url": URL},
        {"link_type": "Same ID • related", "role": "Original decision", "resolution": "2014-01-01",
         "language": "German", "url": OLD}],
    "populations": [
        {"group": "a", "population": "Adults, untreated", "patients_low": 1530.0,
         "patients_high": 3590.0, "count_basis": "Group estimate", "comparator": "Cisplatin",
         "benefit": "Major", "certainty": "Indication", "decision_page": 2, "resolution": "2015-11-05"},
        {"group": "b", "population": "Adults, pretreated", "patients_low": 360.0,
         "patients_high": 840.0, "count_basis": "Nested in a", "comparator": "Docetaxel",
         "benefit": "Not proven", "decision_page": 3, "resolution": "2015-11-05"}],
    "annual": [
        {"page": 13, "group": "a", "arm": "Assessed", "option": "Testinib + X", "period": "Annual",
         "line_type": "Regimen total", "item": "Total", "low": 95519.49, "high": 98941.69,
         "status": "Published", "resolution": "2015-11-05", "line_id": "DE-1"},
        {"page": 13, "group": "a", "arm": "Assessed", "option": "Testinib + X", "period": "Annual",
         "line_type": "Component", "item": "Testinib", "low": 52849.64, "high": 52849.64,
         "status": "Published", "resolution": "2015-11-05", "line_id": "DE-2"},
        {"page": 13, "group": "a", "arm": "Assessed", "option": "Testinib + X", "period": "Annual",
         "line_type": "Additional SHI", "item": "Additional SHI", "low": 330.72, "high": 426.66,
         "status": "Published", "resolution": "2015-11-05", "line_id": "DE-3"},
        {"page": 14, "group": "a", "arm": "Comparator", "option": "Cisplatin", "period": "Annual",
         "line_type": "Treatment", "item": "Cisplatin", "low": 6849.64, "high": 8546.24,
         "status": "Published", "resolution": "2014-01-01", "line_id": "DE-4"},
        {"page": 14, "group": "a", "arm": "Comparator", "option": "Old price", "period": "Annual",
         "line_type": "Treatment", "item": "Old price", "low": 1.0, "high": 2.0,
         "status": "Superseded", "resolution": "2015-11-05", "line_id": "DE-5"},
        {"page": 14, "group": "a", "arm": "Comparator", "option": "Watchful waiting", "period": "Annual",
         "line_type": "Treatment", "item": "Watchful waiting", "low": None, "high": None,
         "status": "Unpriced", "resolution": "2015-11-05", "line_id": "DE-6"}],
    "differences": [
        {"page": 13, "group": "a", "period": "Annual", "assessed": "Testinib + X",
         "comparator": "Cisplatin", "a_low": 95519.49, "a_high": 98941.69, "b_low": 6849.64,
         "b_high": 8546.24, "d_low": 88669.85, "d_high": 90395.45, "resolution": "2015-11-05"},
        {"page": 6, "group": "a", "period": "Year 1", "assessed": "Testinib + X",
         "comparator": "Ranibizumab", "a_low": 3145.35, "a_high": 12581.4, "b_low": 3605.22,
         "b_high": 14420.88, "d_low": -459.87, "d_high": -1839.48, "resolution": "2015-11-05"}],
    "packs": [{"page": 16, "group": "All", "arm": "Assessed", "product": "Testinib",
               "presentation": "28 × 40 mg", "basis": "Pharmacy retail", "before": 2797.37,
               "rebate_130": 1.77, "rebate_130a": 156.49, "after": 2639.11, "note": None,
               "resolution": "2015-11-05"}],
    "consumption": [], "preparation": [], "services": [], "review": [],
}


def main():
    check("euro", [G.eur(2960.5), G.eur(-459.87, 0), G.eur(None)], ["€2,960.50", "−€460", ""])
    check("span", [G.span(1, 1), G.span(6849.64, 8546.24), G.span(None, 5)],
          ["€1.00", "€6,849.64 – €8,546.24", "€5.00"])
    check("count span", [G.count_span(1530.0, 3590.0), G.count_span(17.4, 17.4)],
          ["1,530 – 3,590", "17.4"])
    check("first page", [G._first_page("4–6"), G._first_page(13), G._first_page(None)], [4, 13, None])
    check("group label", [G._group_label("All"), G._group_label("a"), G._group_label("a–d")],
          ["All patients", "Group a", "Groups a–d"])
    check("row links to its own resolution",
          G.page_url(SAMPLE, SAMPLE["annual"][3]), OLD + "#page=14")
    check("row links to the sample by default",
          G.page_url(SAMPLE, {"page": "4–5"}), URL + "#page=4")

    html = G.annual_html(SAMPLE)
    check("superseded prices hidden", "Old price" in html, False)
    check("unpriced shown as such", "not priced" in html, True)
    check("components behind a toggle", "<summary>1 component, 1 additional SHI line</summary>" in html, True)
    check("no doubled label", "Additional SHI: Additional SHI" in html, False)
    check("assessed first", html.index('>Testinib + X<span class="gbcp-tag">')
          < html.index('>Cisplatin<span class="gbcp-tag">'), True)
    groups = G.groups_html(SAMPLE)
    check("benefit chips", ("Major added benefit · indication" in groups,
                            "No added benefit proven" in groups), (True, True))
    check("nested count says so", "nested in a" in groups, True)
    diff = G.differences_html(SAMPLE)
    check("differences signed", ("+€88,670 to +€90,395" in diff, "−€460 to −€1,839" in diff), (True, True))
    check("differences say they are calculated", "Calculated for comparison" in diff, True)
    check("headline", G.headline_from(SAMPLE), "€88,670–€90,395 a year more than Cisplatin")
    frame = G._frame(SAMPLE, SAMPLE["packs"], dict((k, c) for _l, k, c in G.DETAIL_TABS)["packs"])
    check("empty columns dropped", "Notes" in frame.columns, False)
    check("pack page link", frame.iloc[0]["Page"], URL + "#page=16")
    check("pack rebates", (frame.iloc[0]["§130 rebate (€)"], frame.iloc[0]["After rebates (€)"]),
          ("€1.77", "€2,639.11"))

    gold = os.environ.get("GBA_GOLD")
    if gold and os.path.exists(gold):
        tmp = tempfile.mkdtemp(prefix="gba_cost_test_")
        try:
            out = os.path.join(tmp, "x.json")
            n, k = G.export(gold, out)
            data = json.load(open(out, encoding="utf-8"))["appraisals"]
            check("export: every sampled appraisal", n, 30)
            check("export: rows", k > 1400, True)
            check("export: guide fields", (data["D-163"]["price_date"], data["D-163"]["cost_pages"]),
                  ("2015-10-01", "13–22"))
            for aid, a in data.items():          # every appraisal renders
                G.annual_html(a), G.groups_html(a), G.differences_html(a)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    if FAILS:
        print("\n".join(FAILS))
        print(f"\n{len(FAILS)} failed")
        sys.exit(1)
    print("gba_cost_panel: all checks passed")


if __name__ == "__main__":
    main()
