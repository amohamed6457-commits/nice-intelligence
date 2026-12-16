"""
Score the HAS economic extraction against the hand-coded workbook.

    python score_has_econ.py CE_extraction_check.xlsx has_econ_extraction.json
    python score_has_econ.py --export CE_extraction_check.xlsx

--export writes the hand coding as has_econ_handcoded.json, in the
extraction's own format, for the platform: an opinion coded by hand is shown
from the hand coding rather than the extraction.

Records are lined up inside each opinion and record type: same page (±1),
overlapping label words, and figures that agree within 1% (or €1 / 0.011
for small numbers). Reported per record type: recall (hand-coded rows the
extraction found), precision (extracted rows that line up with a hand-coded
row), and value accuracy (figures that agree, on rows that line up), each
with a 95% Wilson interval. The bar is the same as for G-BA: 90%.
"""

import datetime as dt
import json
import math
import os
import sys

import pandas as pd
from scipy.optimize import linear_sum_assignment

import has_econ_schema as S


# ── the hand-coded workbook ──────────────────────────────────────────────────

def _cell(value):
    if value is None or (isinstance(value, float) and value != value):
        return None
    text = str(value).strip()
    return text or None


def _from_row(record_type, row, columns):
    spec = S.BY_TYPE[record_type]
    out = {}
    for name, column, kind, values, _note in spec["fields"]:
        col = columns.get(column.strip().lower())
        raw = row.get(col) if col else None
        if kind in ("eur", "number"):
            out[name] = S.to_number(raw)
        else:
            out[name] = _cell(raw)
    return out


def load_gold(path):
    """Every hand-coded row as a record in the extractor's own shape."""
    book = pd.ExcelFile(path)
    records = []

    sheet = S.BY_TYPE["opinion"]["sheet"]
    frame = book.parse(sheet)
    columns = {str(c).strip().lower(): c for c in frame.columns}
    for _, row in frame.iterrows():
        aid = _cell(row.get(columns.get("appraisal id")))
        if not aid or aid.upper() == "EXAMPLE":
            continue
        rec = {"type": "opinion", "appraisal_id": aid, "page": None, "table": "",
               "quote": "", **_from_row("opinion", row, columns)}
        records.append(rec)

    sheet = S.BY_TYPE["icer"]["sheet"]
    frame = book.parse(sheet)
    columns = {str(c).strip().lower(): c for c in frame.columns}
    for _, row in frame.iterrows():
        aid = _cell(row.get(columns.get("appraisal id")))
        order = _cell(row.get(columns.get("order")))
        if not aid or aid.upper() == "EXAMPLE" or (order or "").lower().startswith("ex"):
            continue
        page, table = S.page_ref(row.get(columns.get("page")))
        rec = {"type": "icer", "appraisal_id": aid, "page": page, "table": table,
               "quote": _cell(row.get(columns.get("sentence as written (copy)"))) or "",
               **_from_row("icer", row, columns)}
        if rec["icer"] is None and not rec["population"]:
            continue
        records.append(rec)

    for spec in S.RECORD_TYPES:
        if spec["type"] in ("opinion", "icer") or spec["sheet"] not in book.sheet_names:
            continue
        frame = book.parse(spec["sheet"], header=4)
        columns = {str(c).strip().lower(): c for c in frame.columns}
        aid_col = columns.get("appraisal id")
        page_col = columns.get("pdf page")
        if aid_col is None:
            continue
        for _, row in frame.iterrows():
            aid = _cell(row.get(aid_col))
            if not aid or not aid.upper().startswith(("CT", "HAS", "AP")):
                continue
            page, table = S.page_ref(row.get(page_col))
            rec = {"type": spec["type"], "appraisal_id": aid, "page": page,
                   "table": table, "quote": "", **_from_row(spec["type"], row, columns)}
            records.append(rec)
    return records


def export_gold(path, out="has_econ_handcoded.json"):
    """The hand-coded workbook in the extraction's own format, for the
    platform panel. Returns the number of opinions written."""
    records = load_gold(path)
    frame = pd.ExcelFile(path).parse(S.BY_TYPE["opinion"]["sheet"])
    columns = {str(c).strip().lower(): c for c in frame.columns}
    meta = {}
    for _, row in frame.iterrows():
        aid = _cell(row.get(columns.get("appraisal id")))
        if not aid or aid.upper() == "EXAMPLE":
            continue
        when = row.get(columns.get("opinion date (from file name)"))
        try:
            when = "" if when is None or pd.isna(when) else str(pd.Timestamp(when).date())
        except (TypeError, ValueError):
            when = _cell(when) or ""
        meta[aid] = {"appraisal_id": aid,
                     "medicine": _cell(row.get(columns.get("medicine"))) or "",
                     "url": _cell(row.get(columns.get("economic opinion pdf"))) or "",
                     "opinion_date": when}
    by_opinion = {}
    for rec in records:
        by_opinion.setdefault(rec["appraisal_id"], []).append({**rec, "check": "Hand-coded"})
    opinions = [{**m, "source": "hand-coded", "records": by_opinion.get(aid, [])}
                for aid, m in meta.items()]
    data = {"source": "hand-coded", "workbook": os.path.basename(path),
            "generated": dt.datetime.now().isoformat(timespec="seconds"),
            "opinions": opinions}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return len(opinions), sum(len(o["records"]) for o in opinions)


def load_extraction(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for opinion in data.get("opinions", []):
        for rec in opinion.get("records", []):
            out.append(rec)
    return out


# ── matching ─────────────────────────────────────────────────────────────────

def _labels(rec):
    return " ".join(str(rec.get(f) or "") for f in S.MATCH_LABELS[rec["type"]])


def _numbers(record_type):
    spec = S.BY_TYPE[record_type]
    return [(f[0], f[2]) for f in spec["fields"] if f[2] in ("eur", "number")]


def compare(g, e):
    """(eligible, weight, figures both have, figures that agree)."""
    record_type = g["type"]
    gap = (abs(g["page"] - e["page"]) if g.get("page") and e.get("page") else 0)
    if gap > (2 if record_type == "pricing_review" else 1):
        return False, 0, 0, 0
    gt, et = S.tokens(_labels(g)), S.tokens(_labels(e))
    sim = len(gt & et) / len(gt | et) if gt | et else 0.0
    both = agree = 0
    for name, kind in _numbers(record_type):
        a, b = g.get(name), e.get(name)
        if a is None or b is None:
            continue
        both += 1
        agree += S.close(a, b, "eur" if kind == "eur" else "number")
    if both:
        eligible = (agree >= 1 and sim >= 0.1) or (agree == both and both >= 2)
    else:
        eligible = sim >= (0.2 if record_type == "pricing_review" else 0.34)
    weight = 100 * agree + 50 * sim + 10 * (gap == 0)
    return eligible, weight, both, agree


def match(gold, extracted):
    """[(gold record, extracted record or None, figures both, figures agree)]
    plus the extracted records nothing lined up with."""
    pairs, unmatched = [], []
    keys = {(r["appraisal_id"], r["type"]) for r in gold} | \
           {(r["appraisal_id"], r["type"]) for r in extracted}
    for aid, record_type in sorted(keys):
        gs = [r for r in gold if r["appraisal_id"] == aid and r["type"] == record_type]
        es = [r for r in extracted if r["appraisal_id"] == aid and r["type"] == record_type]
        if record_type == "opinion":
            for g in gs:
                pairs.append((g, es[0] if es else None, 0, 0))
            continue
        if not gs:
            unmatched.extend(es)
            continue
        if not es:
            pairs.extend((g, None, 0, 0) for g in gs)
            continue
        w = [[-1e9] * len(es) for _ in gs]
        info = {}
        for i, g in enumerate(gs):
            for j, e in enumerate(es):
                ok, weight, both, agree = compare(g, e)
                if ok:
                    w[i][j] = weight
                    info[i, j] = (both, agree)
        rows, cols = linear_sum_assignment([[-x for x in r] for r in w])
        taken = set()
        hit = {}
        for i, j in zip(rows, cols):
            if w[i][j] > -1e9:
                hit[i] = j
                taken.add(j)
        for i, g in enumerate(gs):
            if i in hit:
                both, agree = info[i, hit[i]]
                pairs.append((g, es[hit[i]], both, agree))
            else:
                pairs.append((g, None, 0, 0))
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


OPINION_FIELDS = ["opinion_type", "base_case_icers", "reservation_level", "icer_interpretable",
                  "price_used", "model_type", "time_horizon", "perspective", "discount_rate"]


def _same_value(field, a, b):
    if a is None or b is None:
        return None
    if field in ("base_case_icers", "discount_rate"):
        x, y = S.to_number(a), S.to_number(b)
        return None if x is None or y is None else abs(x - y) < 0.051
    if field == "time_horizon":
        fa, fb = S.fold(a), S.fold(b)
        if "life" in fa or "vie" in fa:
            return "life" in fb or "vie" in fb
        return S.to_number(a) == S.to_number(b)
    return S.fold(a).strip() == S.fold(b).strip()


def score(gold, extracted, opinions=None):
    """One row per record type, plus opinion-field accuracy."""
    if opinions:
        gold = [r for r in gold if r["appraisal_id"] in opinions]
        extracted = [r for r in extracted if r["appraisal_id"] in opinions]
    pairs, unmatched = match(gold, extracted)
    rows = []
    for spec in S.RECORD_TYPES:
        t = spec["type"]
        if t == "opinion":
            continue
        tp = [p for p in pairs if p[0]["type"] == t]
        found = [p for p in tp if p[1] is not None]
        ext_n = sum(1 for r in extracted if r["type"] == t)
        both = sum(p[2] for p in found)
        agree = sum(p[3] for p in found)
        rows.append({"Record type": spec["sheet"], "Hand-coded": len(tp), "Extracted": ext_n,
                     "Found": len(found), "Recall": wilson(len(found), len(tp)),
                     "Precision": wilson(len(found), ext_n),
                     "Value accuracy": wilson(agree, both), "_agree": (agree, both)})
    fields = []
    op = [p for p in pairs if p[0]["type"] == "opinion"]
    for f in OPINION_FIELDS:
        k = n = 0
        for g, e, _, _ in op:
            if e is None:
                if g.get(f) is not None:
                    n += 1
                continue
            same = _same_value(f, g.get(f), e.get(f))
            if same is None:
                continue
            n += 1
            k += bool(same)
        fields.append({"Opinion field": f, "Agree": k, "Compared": n, "Accuracy": wilson(k, n)})
    return rows, fields, pairs, unmatched


def by_opinion(pairs, unmatched, extracted, path=None):
    """One row per opinion: how its extraction compares with the hand coding,
    and whether the extractor's own checks would ship it — the test of those
    checks is that the opinions they ship are the ones that score well."""
    shipping = {}
    if path:
        try:
            import extract_has_econ as E
            limits = {"min_verified": E.MIN_VERIFIED, "max_unconfirmed": E.MAX_UNCONFIRMED,
                      "max_scanned": E.MAX_SCANNED}
            with open(path, encoding="utf-8") as f:
                for op in json.load(f).get("opinions", []):
                    q = op.get("quality")
                    shipping[str(op.get("appraisal_id"))] = (
                        E.ready(q, limits) if q else (None, ["no quality record: run --revalidate"]))
        except Exception:
            shipping = {}
    stats = {}
    for g, e, both, agree in pairs:
        if g["type"] == "opinion":
            continue
        row = stats.setdefault(g["appraisal_id"], [0, 0, 0, 0])
        row[0] += 1
        row[1] += e is not None
        row[2] += both
        row[3] += agree
    extracted_n = {}
    for r in extracted:
        if r["type"] != "opinion":
            extracted_n[r["appraisal_id"]] = extracted_n.get(r["appraisal_id"], 0) + 1
    repeated = repeats(extracted)
    rows = []
    for aid in sorted(stats):
        coded, found, both, agree = stats[aid]
        n_ext = extracted_n.get(aid, 0)
        ships, why = shipping.get(aid, (None, []))
        rows.append({"Appraisal ID": aid, "Hand-coded": coded, "Extracted": n_ext, "Found": found,
                     "Recall": found / coded if coded else None,
                     "Precision": found / n_ext if n_ext else None,
                     "Value accuracy": agree / both if both else None,
                     "Repeats": repeated.get(aid, 0),
                     "Would ship": {True: "Yes", False: "No", None: ""}[ships],
                     "Why not": "; ".join(why)})
    return rows


def write_sample(path, opinions, out="has_econ_sample.json"):
    """The extraction of the hand-coded opinions alone: a small file to send
    for a closer look, instead of the whole extraction."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["opinions"] = [o for o in data.get("opinions", []) if o.get("appraisal_id") in opinions]
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _figures(rec):
    return [float(rec[n]) for n, _k in _numbers(rec["type"])
            if isinstance(rec.get(n), (int, float)) and rec.get(n) != 0]


def elsewhere(g, extracted):
    """For a hand-coded record the extraction did not match: the extracted
    records of the same opinion that hold one of its figures — the same
    figure on another page, or filed under another record type."""
    figures = _figures(g)
    if not figures:
        return []
    hits = []
    for e in extracted:
        if e["appraisal_id"] != g["appraisal_id"] or e["type"] == "opinion":
            continue
        if any(S.close(a, b) for a in figures for b in _figures(e)):
            hits.append(e)
    return hits


def repeats(extracted):
    """Per opinion, extracted records that repeat an earlier record's type
    and figures (a table from the summary again in the annex)."""
    seen, out = set(), {}
    for e in extracted:
        figures = tuple(sorted(round(x, 2) for x in _figures(e)))
        if not figures:
            continue
        key = (e["appraisal_id"], e["type"], figures)
        if key in seen:
            out[e["appraisal_id"]] = out.get(e["appraisal_id"], 0) + 1
        seen.add(key)
    return out


def _fmt(t):
    p, lo, hi = t
    return "—" if p != p else f"{p:6.1%} ({lo:.0%}–{hi:.0%})"


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--export":
        n, k = export_gold(sys.argv[2])
        print(f"{n} hand-coded opinions, {k:,} records -> has_econ_handcoded.json")
        return
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    gold = load_gold(sys.argv[1])
    everything = load_extraction(sys.argv[2])
    # Only the opinions coded by hand can be scored: an extraction of all 229
    # must not count the other opinions' records against the hand coding.
    opinions = sorted({r["appraisal_id"] for r in gold} & {r["appraisal_id"] for r in everything})
    extracted = [r for r in everything if r["appraisal_id"] in set(opinions)]
    rows, fields, pairs, unmatched = score(gold, extracted, set(opinions))
    write_sample(sys.argv[2], set(opinions))
    print(f"{len(opinions)} opinions scored\n")
    print(f"{'Record type':<26}{'coded':>6}{'found':>7}{'extr.':>7}  "
          f"{'recall':<22}{'precision':<22}{'values'}")
    for r in rows:
        print(f"{r['Record type']:<26}{r['Hand-coded']:>6}{r['Found']:>7}{r['Extracted']:>7}  "
              f"{_fmt(r['Recall']):<22}{_fmt(r['Precision']):<22}{_fmt(r['Value accuracy'])}")
    print()
    for f in fields:
        print(f"{f['Opinion field']:<22}{f['Agree']:>4}/{f['Compared']:<4} {_fmt(f['Accuracy'])}")
    per_opinion = by_opinion(pairs, unmatched, extracted, sys.argv[2])
    for label, want in (("would ship", "Yes"), ("held back", "No")):
        group = [r for r in per_opinion if r["Would ship"] == want]
        if group:
            coded = sum(r["Hand-coded"] for r in group)
            found = sum(r["Found"] for r in group)
            ext = sum(r["Extracted"] for r in group)
            print(f"Opinions that {label}: {len(group):>2} · recall {found / coded:.0%} · "
                  f"precision {found / ext if ext else 0:.0%}")
    out = sys.argv[3] if len(sys.argv) > 3 else "has_econ_scoring.xlsx"
    misses, where = [], {"same type, other page": 0, "other record type": 0,
                         "figures not extracted": 0, "no figures to compare": 0}
    for g, e, _, _ in pairs:
        if e is not None or g["type"] == "opinion":
            continue
        hits = elsewhere(g, extracted)
        same = [h for h in hits if h["type"] == g["type"]]
        if not _figures(g):
            where["no figures to compare"] += 1
        elif same:
            where["same type, other page"] += 1
        elif hits:
            where["other record type"] += 1
        else:
            where["figures not extracted"] += 1
        misses.append({"Type": g["type"], "Appraisal": g["appraisal_id"], "Page": g.get("page"),
                       "Label": _labels(g)[:120],
                       "Figures": ", ".join(f"{n}={g.get(n)}" for n, _ in _numbers(g["type"])
                                            if g.get(n) is not None),
                       "Same figures extracted as": "; ".join(
                           f"{h['type']} p.{h.get('page')} ({_labels(h)[:50]})" for h in hits[:3])})
    missed_n = sum(where.values())
    if missed_n:
        print("\nWhere the missed records went: " + " · ".join(
            f"{k} {v} ({v / missed_n:.0%})" for k, v in where.items() if v))
    n_ext = sum(1 for e in extracted if e["type"] != "opinion")
    n_rep = sum(repeats(extracted).values())
    if n_ext:
        print(f"{n_rep:,} of {n_ext:,} extracted records ({n_rep / n_ext:.0%}) repeat a record "
              "already extracted with the same figures")
    extra = [{"Type": e["type"], "Appraisal": e["appraisal_id"], "Page": e.get("page"),
              "Label": _labels(e)[:120], "Status": e.get("check", ""),
              "Quote": (e.get("quote") or "")[:200]} for e in unmatched]
    with pd.ExcelWriter(out) as xw:
        pd.DataFrame([{k: (_fmt(v) if isinstance(v, tuple) and len(v) == 3 else v)
                       for k, v in r.items() if not k.startswith("_")} for r in rows]
                     ).to_excel(xw, sheet_name="By record type", index=False)
        pd.DataFrame([{k: (_fmt(v) if isinstance(v, tuple) else v) for k, v in f.items()}
                      for f in fields]).to_excel(xw, sheet_name="Opinion fields", index=False)
        pd.DataFrame(per_opinion).to_excel(xw, sheet_name="By opinion", index=False)
        pd.DataFrame(misses).to_excel(xw, sheet_name="Missed", index=False)
        pd.DataFrame(extra).to_excel(xw, sheet_name="Not in hand coding", index=False)
    print(f"\ndetail -> {out}; the extraction of these {len(opinions)} opinions -> "
          "has_econ_sample.json")


if __name__ == "__main__":
    main()
