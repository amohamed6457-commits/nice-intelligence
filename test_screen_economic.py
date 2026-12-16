"""
Checks for the Economic & reimbursement side of Screen a list: one row per
appraisal with the G-BA's costs or the CEESP's opinion, and its sheet in
the export. Uses the hand-coded files beside it; no network, no key.

    python test_screen_economic.py
"""

import io
import sys

import pandas as pd

import batch_screen as B
import gba_cost_panel as G

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    rows = [{"Agency": "G-BA", "Appraisal ID": "D-163", "Product": "Afatinib",
             "Agency decision": "Major added benefit"},
            {"Agency": "G-BA", "Appraisal ID": "D-163", "Product": "Afatinib",
             "Agency decision": "Major added benefit"},
            {"Agency": "G-BA", "Appraisal ID": "D-000", "Product": "Nothing",
             "Agency decision": "No added benefit proven"}]
    if B.has_econ_panel is not None and B.has_econ_panel.ids_with_icer():
        rows.append({"Agency": "HAS", "Appraisal ID": sorted(B.has_econ_panel.ids_with_icer())[0],
                     "Product": "x", "Agency decision": "SMR important"})
    table = B.economic_rows(pd.DataFrame(rows))
    check("one row per appraisal", list(table["Appraisal ID"])[:2], ["D-163", "D-000"])
    first = table.iloc[0]
    check("G-BA evidence", first["Economic evidence"], "Full cost evidence (by hand)")
    check("G-BA assessed cost", first["Assessed medicine, annual cost"], "€34,403 · group 1")
    check("G-BA headline is the verdict's comparator", first["Economic headline"],
          "€38,185–€38,653 a year less than Cisplatin + Pemetrexed")
    check("G-BA price date", str(first["Prices as of"]), "2015-10-01")
    check("nothing structured stays blank", (table.iloc[1]["Economic evidence"],
                                             table.iloc[1]["Economic headline"]), ("", ""))
    if len(table) > 2:
        check("HAS ICER", table.iloc[2]["Economic headline"].endswith("/QALY") or
              "/QALY vs" in table.iloc[2]["Economic headline"] or "/LY" in table.iloc[2]["Economic headline"],
              True)

    sheet_row = {c: "" for c in B.SHEET_COLUMNS}
    sheet_row.update(rows[0])
    data = B.to_workbook({"matched": pd.DataFrame([sheet_row]),
                          "unmatched": pd.DataFrame(columns=["Search"]), "settings": {}})
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    check("export has the economic sheet", "Economic and reimbursement" in wb.sheetnames, True)
    ws = wb["Economic and reimbursement"]
    check("economic sheet row", [c.value for c in ws[2]][:5],
          ["G-BA", "D-163", "Afatinib", "Major added benefit", "Full cost evidence (by hand)"])

    a = G.appraisal("D-163")
    check("list export: assessed and verdict comparator",
          G.default_treatments(a, G.headline_row(a)), ["Afatinib", "Cisplatin + Pemetrexed"])
    book = load_workbook(io.BytesIO(G.model_inputs_workbook(
        [("D-163", G.default_treatments(a, G.headline_row(a))), ("D-226", None)])))
    check("two resolutions in one workbook",
          sorted({c.value for (c,) in book["Annual costs"].iter_rows(min_row=2, max_col=1)}),
          ["D-163", "D-226"])

    if FAILS:
        print("\n".join(FAILS))
        print(f"\n{len(FAILS)} failed")
        sys.exit(1)
    print("screen economic side: all checks passed")


if __name__ == "__main__":
    main()
