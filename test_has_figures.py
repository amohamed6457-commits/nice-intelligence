"""
Checks for the figures of the HAS economic evidence: the benchmark among
CEESP opinions, the scenario bars and the cost-effectiveness plane, and the
ratios placed for an opinion without a structured review. Uses the
hand-coded opinions beside it; no network.

    python test_has_figures.py
"""

import sys

import pandas as pd

import has_econ_panel as P

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


class FakeSt:
    def __init__(self):
        self.figs, self.captions, self.text = [], [], []

    def markdown(self, text, **_k):
        self.text.append(text)

    def plotly_chart(self, fig, **_k):
        self.figs.append(fig)

    def caption(self, text):
        self.captions.append(text)


def main():
    bases = P.base_cases()
    check("a base case per opinion with a QALY ICER", len(bases) >= 5, True)
    check("base cases are positive", all(v > 0 for _a, _m, v, _c in bases), True)

    op = P.opinion("CT-14927")
    head, icers, by_type, _u = P._split(op)
    drawn = P.figures(op, head, icers, by_type)
    check("three figures for a rich opinion", [t for t, _f, _c in drawn],
          ["Where this base case sits among CEESP opinions", "How the scenarios move the ratio",
           "Cost-effectiveness plane"])
    base, rows = P._scenario_rows(op, icers, by_type)
    check("scenario base case", round(base), 574390)
    bars = P.scenario_figure(base, rows)
    check("bars start at the base case", set(bars.data[0].base), {base})
    check("orange raises, blue lowers",
          all((col == P.FIG["light"]["up"]) == (dx > 0)
              for col, dx in zip(bars.data[0].marker.color, bars.data[0].x)), True)
    plane = P.plane_figure(P._plane_points(by_type))
    check("one slope line on the plane", sum(1 for t in plane.data if t.mode == "lines"), 1)

    # an opinion without a structured review: its printed ratios placed
    findings = pd.DataFrame([
        ("Reported incremental cost-effectiveness ratio", 297840.0, "EUR/QALY", 4),
        ("Reported incremental cost-effectiveness ratio", 297840.0, "EUR/QALY", 5),
        ("Reported incremental cost-effectiveness ratio", 272679.0, "EUR/AVG", 5),
        ("Reported incremental cost-effectiveness ratio", 367070.0, "EUR/QALY", 6),
        ("Willingness-to-pay threshold; not ICER", 410000.0, "EUR/QALY", 6),
        ("Reported incremental cost-effectiveness ratio", 840.0, "EUR/QALY", 61),
        ("Price basis / proposed price passage", None, "See passage", 4),
    ], columns=["finding_type", "value", "unit", "document_page"])
    fake, real = FakeSt(), P.st
    P.st = fake
    try:
        ok = P.render_reported(findings, "CT-00000")
    finally:
        P.st = real
    check("drawn", ok, True)
    mine = [t for t in fake.figs[0].data if t.name == "This opinion"][0]
    check("printed ratios placed, the split number left out", sorted(mine.x), [297840, 367070])
    check("pages in the hover", mine.customdata[0][0], "printed on pages 4, 5")
    cap = fake.captions[0]
    check("life-years listed, not plotted",
          "per life-year gained and not plotted: €272,679." in cap, True)
    check("the split number named", "€840 (the tail of a larger figure" in cap, True)
    check("willingness to pay in the legend",
          any(str(t.name).startswith("Willingness to pay cited: €410,000") for t in fake.figs[0].data), True)

    nothing = findings[findings["finding_type"].str.startswith("Price")]
    P.st = FakeSt()
    try:
        check("nothing to place: nothing drawn", P.render_reported(nothing, "CT-00000"), False)
    finally:
        P.st = real

    if FAILS:
        print("\n".join(FAILS))
        print(f"\n{len(FAILS)} failed")
        sys.exit(1)
    print("has figures: all checks passed")


if __name__ == "__main__":
    main()
