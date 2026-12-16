"""
Score the API's G-BA cost extraction against the hand coding.

    python score_gba_costs.py gba_costs_handcoded.json gba_costs_extraction.json

For each record type: how many hand-coded rows the extraction found (recall),
how many extracted rows line up with a hand-coded one (precision), and for
the rows that line up, whether the arm, the patient group and (for annual
lines) the line type agree. For patient groups: whether the added benefit,
its certainty and the patient numbers agree. Then per resolution, with the
extractor's own shipping verdict beside it — the test of the shipping checks
is that the resolutions they ship are the ones that score well.

Rows line up when they belong to the same resolution and record type, their
figures agree (euro amounts within €1, other numbers within 1%) and their
labels share words. Writes gba_costs_scoring.xlsx.
"""

import json
import math
import sys

import pandas as pd
from scipy.optimize import linear_sum_assignment

import has_econ_schema as S

# record type (extraction) -> (hand-coded key, label fields, numeric fields)
TYPES = {
    "annual": ("annual", ["option", "item"], ["low", "high"]),
    "pack": ("packs", ["product", "presentation"], ["before", "after"]),
    "consumption": ("consumption", ["treatment", "dose"], ["days_low", "days_high", "qty_low", "qty_high"]),
    "preparation": ("preparation", ["drug", "phase", "service"], ["unit_price", "low", "high"]),
    "service": ("services", ["therapy", "service"], ["unit_price", "low", "high"]),
    "population": ("populations", ["group", "population"], ["patients_low", "patients_high"]),
}
EURO = {"low", "high", "before", "after", "unit_price"}


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if v != v else float(v)
    return S.to_number(v)


def _close(a, b, name):
    a, b = _num(a), _num(b)
    if a is None or b is None:
        return None
    if name in EURO:
        return abs(a - b) <= max(1.0, 0.001 * abs(a))
    return abs(a - b) <= max(0.5, 0.01 * abs(a))


def _group(g):
    return S.fold(str(g or "all")).replace("groups", "").replace("group", "").strip() or "all"


def load_gold(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f).get("appraisals") or {}
    out = []
    for aid, a in data.items():
        for rtype, (key, _labels, _nums) in TYPES.items():
            for r in a.get(key) or []:
                if r.get("status") == "Superseded":
                    continue
                out.append({**r, "type": rtype, "appraisal_id": aid})
    return out


def load_extraction(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out, quality = [], {}
    for res in data.get("resolutions") or []:
        quality[res["appraisal_id"]] = res.get("quality")
        out.extend(r for r in res.get("records", []) if r.get("type") in TYPES)
    return out, quality


def compare(g, e):
    rtype = g["type"]
    _key, labels, nums = TYPES[rtype]
    if rtype == "population":
        same = _group(g.get("group")) == _group(e.get("group"))
        return same, (200 if same else 0), 0, 0
    gt = S.tokens(" ".join(str(g.get(f) or "") for f in labels))
    et = S.tokens(" ".join(str(e.get(f) or "") for f in labels))
    sim = len(gt & et) / len(gt | et) if gt | et else 0.0
    both = agree = 0
    for n in nums:
        c = _close(g.get(n), e.get(n), n)
        if c is None:
            continue
        both += 1
        agree += c
    if both:
        eligible = (agree == both and (sim >= 0.1 or agree >= 2)) or (agree >= 1 and sim >= 0.34)
    else:
        eligible = sim >= 0.5
    if g.get("arm") and e.get("arm") and g["arm"] != e["arm"]:
        eligible = eligible and agree == both and both >= 2
    return eligible, 100 * agree + 50 * sim + 5 * (_group(g.get("group")) == _group(e.get("group"))), \
        both, agree


def match(gold, extracted):
    pairs, unmatched = [], []
    keys = {(r["appraisal_id"], r["type"]) for r in gold} | {(r["appraisal_id"], r["type"]) for r in extracted}
    for aid, rtype in sorted(keys):
        gs = [r for r in gold if r["appraisal_id"] == aid and r["type"] == rtype]
        es = [r for r in extracted if r["appraisal_id"] == aid and r["type"] == rtype]
        if not gs:
            unmatched.extend(es)
            continue
        if not es:
            pairs.extend((g, None) for g in gs)
            continue
        w = [[-1e9] * len(es) for _ in gs]
        for i, g in enumerate(gs):
            for j, e in enumerate(es):
                ok, weight, _b, _a = compare(g, e)
                if ok:
                    w[i][j] = weight
        rows, cols = linear_sum_assignment([[-x for x in r] for r in w])
        hit, taken = {}, set()
        for i, j in zip(rows, cols):
            if w[i][j] > -1e9:
                hit[i] = j
                taken.add(j)
        pairs.extend((g, es[hit[i]] if i in hit else None) for i, g in enumerate(gs))
        unmatched.extend(e for j, e in enumerate(es) if j not in taken)
    return pairs, unmatched


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return p, (c - h) / d, (c + h) / d


def _fmt(t):
    p, lo, hi = t
    return "—" if p != p else f"{p:.1%} ({lo:.0%}–{hi:.0%})"


def _agree(found, field, same=lambda a, b: a == b):
    k = n = 0
    for g, e in found:
        if g.get(field) in (None, "") or e.get(field) in (None, ""):
            continue
        n += 1
        k += bool(same(g[field], e[field]))
    return k, n


def score(gold, extracted):
    pairs, unmatched = match(gold, extracted)
    rows = []
    for rtype in TYPES:
        tp = [(g, e) for g, e in pairs if g["type"] == rtype]
        found = [(g, e) for g, e in tp if e is not None]
        ext_n = sum(1 for r in extracted if r["type"] == rtype)
        row = {"Record type": rtype, "Hand-coded": len(tp), "Extracted": ext_n, "Found": len(found),
               "Recall": wilson(len(found), len(tp)), "Precision": wilson(len(found), ext_n)}
        if rtype == "population":
            k, n = _agree(found, "benefit")
            row["Added benefit agrees"] = wilson(k, n)
            k2, n2 = _agree(found, "certainty")
            row["Certainty agrees"] = wilson(k2, n2)
            k3, n3 = _agree(found, "patients_low", lambda a, b: _close(a, b, "patients_low"))
            row["Patients agree"] = wilson(k3, n3)
        else:
            k, n = _agree(found, "arm")
            row["Arm agrees"] = wilson(k, n)
            if rtype == "annual":
                k2, n2 = _agree(found, "line_type")
                row["Line type agrees"] = wilson(k2, n2)
        rows.append(row)
    return rows, pairs, unmatched


def by_resolution(pairs, extracted, quality):
    import extract_gba_costs as E
    limits = {"min_verified": E.MIN_VERIFIED, "max_unconfirmed": E.MAX_UNCONFIRMED,
              "min_arithmetic": E.MIN_ARITHMETIC, "max_scanned": E.MAX_SCANNED}
    stats = {}
    for g, e in pairs:
        s = stats.setdefault(g["appraisal_id"], [0, 0])
        s[0] += 1
        s[1] += e is not None
    ext = {}
    for r in extracted:
        ext[r["appraisal_id"]] = ext.get(r["appraisal_id"], 0) + 1
    out = []
    for aid in sorted(stats):
        coded, found = stats[aid]
        q = quality.get(aid)
        ships, why = E.ready(q, limits) if q else (None, ["not extracted"])
        out.append({"Appraisal ID": aid, "Hand-coded": coded, "Extracted": ext.get(aid, 0),
                    "Found": found, "Recall": found / coded if coded else None,
                    "Precision": found / ext[aid] if ext.get(aid) else None,
                    "Would ship": {True: "Yes", False: "No", None: ""}[ships], "Why not": "; ".join(why)})
    return out


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    gold = load_gold(sys.argv[1])
    extracted, quality = load_extraction(sys.argv[2])
    ids = {r["appraisal_id"] for r in gold} & set(quality)
    gold = [r for r in gold if r["appraisal_id"] in ids]
    extracted = [r for r in extracted if r["appraisal_id"] in ids]
    rows, pairs, unmatched = score(gold, extracted)
    print(f"{len(ids)} resolutions scored\n")
    print(f"{'Record type':<13}{'coded':>6}{'found':>7}{'extr.':>7}  {'recall':<20}{'precision':<20}extra")
    for r in rows:
        extra = "  ".join(f"{k.lower()} {_fmt(v)}" for k, v in r.items()
                          if k.endswith("agrees") or k == "Patients agree")
        print(f"{r['Record type']:<13}{r['Hand-coded']:>6}{r['Found']:>7}{r['Extracted']:>7}  "
              f"{_fmt(r['Recall']):<20}{_fmt(r['Precision']):<20}{extra}")
    per = by_resolution(pairs, extracted, quality)
    for label, want in (("would ship", "Yes"), ("held back", "No")):
        group = [r for r in per if r["Would ship"] == want]
        if group:
            coded = sum(r["Hand-coded"] for r in group)
            found = sum(r["Found"] for r in group)
            ext = sum(r["Extracted"] for r in group)
            print(f"Resolutions that {label}: {len(group):>2} · recall {found / coded:.0%} · "
                  f"precision {found / ext if ext else 0:.0%}")
    out = sys.argv[3] if len(sys.argv) > 3 else "gba_costs_scoring.xlsx"
    with pd.ExcelWriter(out) as xw:
        pd.DataFrame([{k: (_fmt(v) if isinstance(v, tuple) else v) for k, v in r.items()} for r in rows]
                     ).to_excel(xw, sheet_name="By record type", index=False)
        pd.DataFrame(per).to_excel(xw, sheet_name="By resolution", index=False)
        pd.DataFrame([{"Type": g["type"], "Appraisal": g["appraisal_id"], "Page": g.get("page"),
                       "Group": g.get("group"), "Arm": g.get("arm"),
                       "Label": " · ".join(str(g.get(f) or "") for f in TYPES[g["type"]][1])[:120],
                       "Figures": ", ".join(f"{n}={g.get(n)}" for n in TYPES[g["type"]][2]
                                            if g.get(n) is not None)}
                      for g, e in pairs if e is None]).to_excel(xw, sheet_name="Missed", index=False)
        pd.DataFrame([{"Type": e["type"], "Appraisal": e["appraisal_id"], "Page": e.get("page"),
                       "Group": e.get("group"), "Arm": e.get("arm"),
                       "Label": " · ".join(str(e.get(f) or "") for f in TYPES[e["type"]][1])[:120],
                       "Check": e.get("check"), "Quote": (e.get("quote") or "")[:200]}
                      for e in unmatched]).to_excel(xw, sheet_name="Not in hand coding", index=False)
    print(f"\ndetail -> {out}")


if __name__ == "__main__":
    main()
