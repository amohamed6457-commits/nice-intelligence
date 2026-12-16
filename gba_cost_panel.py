"""
The cost evidence of a G-BA resolution, read in full (coded by hand, or read
with the Claude API and checked figure by figure against its page): the patient
groups and their added benefit, the annual therapy costs of every regimen
with its components, the cost difference to each comparator, pack prices and
statutory rebates, dosing and consumption, preparation charges, additional
SHI services, the coder's notes on the pricing, and the register of the
resolutions behind it. Every row links to its page in the resolution.

Read from two files, both optional:

    gba_costs_handcoded.json    resolutions coded by hand
                                (python gba_cost_panel.py --export <workbook>)
    gba_costs_platform.json.gz  resolutions read with the Claude API by
                                extract_gba_costs.py that passed every check;
                                each row carries its check against its page

A resolution in both is shown from the hand coding. A record in neither keeps
the cost table the platform extracts automatically. Rows the checks could not
confirm on their page are kept out of the tables and listed apart.

    gba_cost_panel.render("G-BA", appraisal_id)     True if anything was drawn
    gba_cost_panel.appraisal_ids()                  for the Explorer's filter
"""

import datetime as dt
import html as _html
import io
import json
import os
import re
import sys
import unicodedata

import pandas as pd

try:
    import streamlit as st
except ImportError:          # the export runs without Streamlit
    st = None

COST_BUILD = "2026-12-16h"       # app3 warns when a deploy is behind this
DATA_FILE = "gba_costs_handcoded.json"
API_FILE = "gba_costs_platform.json.gz"
GREEN = {"Verified", "Verified (page corrected)", "Verified (across pages)"}
ORANGE = {"Wording found, check figures", "Not found on page"}
CHECK_HELP = {"Verified": "Figure and wording found on the cited page",
              "Verified (page corrected)": "Found on the page next to the one cited",
              "Verified (across pages)": "Verdict and patient numbers both found in the resolution, "
                                         "in different sections",
              "Figures verified, wording not found": "Figures found on the page; wording not confirmed",
              "Scanned page — checked visually": "Scanned page, read from its image"}
HERE = os.path.dirname(os.path.abspath(__file__))

# Workbook sheet -> (key, {column: field}). Header on the fifth row.
SHEETS = {
    "G-BA annual": ("annual", {
        "PDF p.": "page", "Group": "group", "Arm": "arm", "Regimen or option": "option",
        "Period": "period", "Line type": "line_type", "Drug or cost item": "item",
        "From (€)": "low", "To (€)": "high", "Status": "status", "Scope and cautions": "note",
        "Resolution": "resolution", "Line ID": "line_id"}),
    "G-BA packs": ("packs", {
        "PDF p.": "page", "Group": "group", "Arm": "arm", "Product": "product",
        "Presentation": "presentation", "Basis": "basis", "Before (€)": "before",
        "§130 (€)": "rebate_130", "§130a (€)": "rebate_130a", "After (€)": "after",
        "Check (€)": "check", "Pack notes": "note", "Resolution": "resolution"}),
    "G-BA consumption": ("consumption", {
        "PDF p.": "page", "Group": "group", "Arm": "arm", "Treatment": "treatment",
        "Period": "period", "Dose or strength": "dose", "Frequency": "frequency",
        "Days from": "days_low", "Days to": "days_high", "Qty from": "qty_low",
        "Qty to": "qty_high", "Unit": "unit", "Consumption assumptions": "note",
        "Resolution": "resolution"}),
    "G-BA preparation": ("preparation", {
        "PDF p.": "page", "Group": "group", "Arm": "arm", "Regimen or phase": "phase",
        "Drug or regimen": "drug", "Service": "service", "Per unit (€)": "unit_price",
        "Per cycle or schedule": "per_cycle", "Year from": "count_low", "Year to": "count_high",
        "Fee from (€)": "low", "Fee to (€)": "high", "Scope and cautions": "note",
        "Resolution": "resolution"}),
    "G-BA services": ("services", {
        "PDF p.": "page", "Group": "group", "Arm": "arm", "Therapy": "therapy",
        "Service or supply": "service", "Code or pack": "code", "Unit / pack (€)": "unit_price",
        "Frequency or status": "frequency", "Qty from": "qty_low", "Qty to": "qty_high",
        "Year from (€)": "low", "Year to (€)": "high", "Pricing notes": "note",
        "Resolution": "resolution"}),
    "G-BA populations": ("populations", {
        "PDF p.": "page", "Group": "group", "Population in scope": "population",
        "First count": "patients_low", "Last count": "patients_high",
        "Count basis": "count_basis", "Verdict comparator": "comparator",
        "Added benefit": "benefit", "Evidence": "certainty", "Decision p.": "decision_page",
        "Qualification": "note", "Resolution": "resolution"}),
    "G-BA differences": ("differences", {
        "PDF p.": "page", "Group": "group", "Period": "period",
        "Assessed treatment": "assessed", "Comparator": "comparator",
        "Comp. p.": "comparator_page", "A from (€)": "a_low", "A to (€)": "a_high",
        "B from (€)": "b_low", "B to (€)": "b_high", "Δ first (€)": "d_low",
        "Δ last (€)": "d_high", "Comparison scope": "note", "A line": "a_line",
        "B line": "b_line"}),
    "G-BA pricing review": ("review", {
        "PDF p.": "page", "Review area": "area",
        "What the resolution or workbook shows": "finding",
        "How to use the figures": "use", "Resolution": "resolution"}),
    "G-BA sources": ("sources", {
        "PDF p.": "page", "Link type": "link_type", "Document role": "role",
        "Resolution": "resolution", "Language": "language", "Pages": "pages",
        "Cost pp.": "cost_pages", "Patient p.": "patient_page", "Price date": "price_date",
        "Price basis": "price_basis", "Scope and use": "note", "Source URL": "url"}),
}
GUIDE = ("G-BA cost guide", {"Medicine": "medicine", "PDF p.": "cost_pages",
                             "Evidence used": "evidence_used", "Indication": "indication",
                             "Decision date": "decision_date", "Price date": "price_date"})

BENEFIT_CLASS = {"major": "b5", "considerable": "b4", "minor": "b3", "non-quantifiable": "b2",
                 "not proven": "b1", "less": "b0"}
MAIN_TYPES = ("Regimen total", "Treatment")
PART_LABEL = {"Component": "", "Subtotal": "Subtotal", "Additional SHI": "Additional SHI",
              "Add-on": "Add-on", "Alternative": "Alternative"}


# ── export from the workbook ─────────────────────────────────────────────────

def _value(v):
    if v is None:
        return None
    if isinstance(v, float):
        return None if v != v else v
    if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
        return str(pd.Timestamp(v).date())
    if isinstance(v, (int,)):
        return v
    text = str(v).strip()
    return text or None


def export(path, out=DATA_FILE):
    """The G-BA sheets of the hand-coding workbook as one JSON file, one
    entry per appraisal. Returns (appraisals, rows)."""
    book = pd.ExcelFile(path)
    data, rows = {}, 0

    def entry(aid):
        return data.setdefault(aid, {"appraisal_id": aid, **{k: [] for k, _ in SHEETS.values()}})

    name, cols = GUIDE
    if name in book.sheet_names:
        guide = book.parse(name, header=4)
        for _, r in guide.iterrows():
            aid = _value(r.get("Appraisal ID"))
            if not aid or not str(aid).startswith(("D-", "GBA")):
                continue
            entry(aid).update({field: _value(r.get(col)) for col, field in cols.items()})
    for sheet, (key, cols) in SHEETS.items():
        if sheet not in book.sheet_names:
            continue
        frame = book.parse(sheet, header=4)
        for _, r in frame.iterrows():
            aid = _value(r.get("Appraisal ID"))
            if not aid or not str(aid).startswith(("D-", "GBA")):
                continue
            rec = {field: _value(r.get(col)) for col, field in cols.items()}
            e = entry(aid)
            e["medicine"] = e.get("medicine") or _value(r.get("Medicine"))
            e[key].append(rec)
            rows += 1
    payload = {"source": "hand-coded", "workbook": os.path.basename(path),
               "generated": dt.datetime.now().isoformat(timespec="seconds"),
               "appraisals": data}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return len(data), rows


# ── the data ─────────────────────────────────────────────────────────────────

def _path(name=DATA_FILE):
    for base in (os.getcwd(), HERE):
        p = os.path.join(base, name)
        if os.path.exists(p):
            return p
    return None


def _read(stamp):
    """stamp: ((path, mtime, source), ...). Hand coding first: it wins."""
    import gzip
    out = {}
    for path, _mtime, source in stamp:
        try:
            opener = gzip.open if path.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8") as f:
                data = (json.load(f) or {}).get("appraisals") or {}
        except (OSError, ValueError, EOFError):
            continue
        for aid, a in data.items():
            if aid not in out and isinstance(a, dict):
                out[aid] = {**a, "_source": source}
    return out


if st is not None:
    _read = st.cache_resource(show_spinner=False, max_entries=2)(_read)


def appraisals():
    stamp = tuple((p, os.path.getmtime(p), source) for p, source in
                  ((_path(DATA_FILE), "hand"), (_path(API_FILE), "api")) if p)
    try:
        return _read(stamp)
    except Exception:
        return {}


def appraisal(appraisal_id):
    return appraisals().get(str(appraisal_id or "").strip())


def appraisal_ids():
    """Records with full cost evidence: priced annual lines, or groups."""
    return frozenset(aid for aid, a in appraisals().items() if a.get("annual"))


# ── formatting ───────────────────────────────────────────────────────────────

def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if v != v else float(v)
    try:
        return float(str(v).replace(",", "").replace("€", "").strip())
    except ValueError:
        return None


def eur(v, digits=2):
    f = _num(v)
    if f is None:
        return ""
    return ("−" if f < 0 else "") + f"€{abs(f):,.{digits}f}"


def span(low, high, digits=2):
    a, b = _num(low), _num(high)
    if a is None and b is None:
        return ""
    if a is None or b is None or abs(a - b) < 0.005:
        return eur(a if a is not None else b, digits)
    return f"{eur(a, digits)} – {eur(b, digits)}"


def count_span(low, high):
    a, b = _num(low), _num(high)
    fmt = lambda x: f"{x:,.1f}".rstrip("0").rstrip(".") if x is not None else ""
    if a is None and b is None:
        return ""
    if a is None or b is None or abs(a - b) < 1e-9:
        return fmt(a if a is not None else b)
    return f"{fmt(a)} – {fmt(b)}"


def _first_page(page):
    m = re.search(r"\d+", str(page or ""))
    return int(m.group(0)) if m else None


def _esc(text):
    return _html.escape(str(text or ""), quote=True)


def _url_for(a, resolution):
    """The PDF of the resolution a row came from: by its date, else the
    sampled link."""
    sources = a.get("sources") or []
    for s in sources:
        if resolution and s.get("resolution") == resolution and s.get("url"):
            return s["url"]
    for s in sources:
        if s.get("link_type") == "Sample link" and s.get("url"):
            return s["url"]
    return next((s["url"] for s in sources if s.get("url")), None)


def page_url(a, rec, page=None):
    url = _url_for(a, rec.get("resolution"))
    n = _first_page(page if page is not None else rec.get("page"))
    if not url:
        return None
    return f"{url}#page={n}" if n else url


def _date(value):
    try:
        t = pd.Timestamp(str(value or "")[:10])
    except (TypeError, ValueError):
        return ""
    return "" if pd.isna(t) else f"{t.day} {t:%b %Y}"


def _group_label(group):
    g = str(group or "").strip()
    if not g or g.lower() == "all":
        return "All patients"
    return ("Groups " if re.search(r"[,–-]", g) else "Group ") + g


# ── the pieces ───────────────────────────────────────────────────────────────

_CSS = """
<style>
.gbcp{margin:2px 0 6px;font-size:.9rem}
.gbcp-chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.gbcp-chip{font-size:.78rem;line-height:1.5;padding:1px 9px;border-radius:999px;
  border:1px solid rgba(128,128,128,.35);white-space:nowrap}
.gbcp-chip a{text-decoration:none}
.gbcp-sec{font-size:.7rem;font-weight:600;letter-spacing:.07em;text-transform:uppercase;
  opacity:.62;margin:14px 2px 6px}
.gbcp-group{border:1px solid rgba(128,128,128,.22);border-radius:10px;padding:8px 10px 6px;
  margin:0 0 10px}
.gbcp-ghead{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;margin:0 0 4px}
.gbcp-gname{font-weight:600}
.gbcp-pop{font-size:.82rem;opacity:.78;flex:1 1 320px}
.gbcp-n{font-size:.8rem;opacity:.75;white-space:nowrap;font-variant-numeric:tabular-nums}
.gbcp-ben{font-size:.76rem;padding:1px 8px;border-radius:999px;white-space:nowrap;
  border:1px solid rgba(128,128,128,.35)}
.gbcp-b5{background:rgba(30,150,70,.30);border-color:rgba(30,150,70,.8)}
.gbcp-b4{background:rgba(46,160,67,.20);border-color:rgba(46,160,67,.7)}
.gbcp-b3{background:rgba(120,190,90,.17);border-color:rgba(120,190,90,.7)}
.gbcp-b2{background:rgba(79,141,247,.15);border-color:rgba(79,141,247,.6)}
.gbcp-b1{background:rgba(128,128,128,.10)}
.gbcp-b0{background:rgba(225,60,60,.14);border-color:rgba(225,60,60,.7)}
.gbcp-vs{font-size:.8rem;opacity:.75;margin:0 0 6px}
.gbcp-period{font-size:.72rem;font-weight:600;opacity:.6;margin:8px 0 2px;
  text-transform:uppercase;letter-spacing:.05em}
.gbcp-row{display:grid;grid-template-columns:minmax(0,1fr) 190px 150px 52px;gap:10px;
  align-items:center;padding:4px 2px;border-bottom:1px solid rgba(128,128,128,.12)}
.gbcp-name{min-width:0}
.gbcp-name .gbcp-note{display:block;font-size:.76rem;opacity:.6;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.gbcp-tag{font-size:.68rem;padding:0 6px;border-radius:5px;margin-left:6px;opacity:.85;
  border:1px solid rgba(128,128,128,.4);white-space:nowrap}
.gbcp-A .gbcp-tag{border-color:#4f8df7;color:#4f8df7}
.gbcp-amt{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.gbcp-A .gbcp-amt{font-weight:600}
.gbcp-muted{opacity:.55;font-style:italic}
.gbcp-bar{position:relative;height:8px;border-radius:4px;background:rgba(128,128,128,.13)}
.gbcp-bar span{position:absolute;top:0;bottom:0;border-radius:4px;background:rgba(128,128,128,.55);
  min-width:3px}
.gbcp-A .gbcp-bar span{background:#4f8df7}
.gbcp-bar span.gbcp-faint{background:rgba(128,128,128,.36)}
.gbcp-A .gbcp-bar span.gbcp-faint{background:rgba(79,141,247,.42)}
.gbcp-dz span.gbcp-faint{opacity:.45}
.gbcp-prow{display:grid;grid-template-columns:72px minmax(0,1.5fr) 130px minmax(0,1fr) 190px 40px;
  gap:10px;align-items:baseline;padding:5px 2px;border-bottom:1px solid rgba(128,128,128,.12)}
.gbcp-phead{font-size:.72rem;opacity:.6;border-bottom:1px solid rgba(128,128,128,.25)}
.gbcp-prow .gbcp-ben{justify-self:start}
.gbcp-basis{display:block;font-size:.74rem;opacity:.6}
.gbcp-pg{text-align:right;font-size:.8rem;white-space:nowrap}
.gbcp-pg a{text-decoration:none}
.gbcp details{margin:0 0 2px 14px}
.gbcp summary{cursor:pointer;font-size:.78rem;opacity:.7;padding:2px 0;list-style:none}
.gbcp summary::-webkit-details-marker{display:none}
.gbcp summary:before{content:"▸ ";}
.gbcp details[open] summary:before{content:"▾ ";}
.gbcp-sub{font-size:.84rem}
.gbcp-sub .gbcp-amt{font-weight:400}
.gbcp-dz{position:relative;height:10px;background:rgba(128,128,128,.10);border-radius:4px}
.gbcp-dz:after{content:"";position:absolute;left:50%;top:-2px;bottom:-2px;width:1px;
  background:rgba(128,128,128,.6)}
.gbcp-dz span{position:absolute;top:1px;bottom:1px;border-radius:3px;min-width:3px}
.gbcp-up{background:rgba(230,150,0,.75)}
.gbcp-down{background:rgba(46,160,67,.75)}
.gbcp-mixed{background:rgba(128,128,128,.6)}
.gbcp-drow{display:grid;grid-template-columns:minmax(0,1fr) 210px 150px 52px;gap:10px;
  align-items:center;padding:4px 2px;border-bottom:1px solid rgba(128,128,128,.12)}
.gbcp-dval{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-weight:600}
.gbcp-foot{font-size:.78rem;opacity:.65;margin:4px 2px 0}
</style>
"""


def _chips(a):
    sample = next((s for s in a.get("sources") or [] if s.get("link_type") == "Sample link"), {})
    chips = []

    def add(text, href=None):
        if text:
            inner = (f'<a href="{_esc(href)}" target="_blank" rel="noopener">{_esc(text)}</a>'
                     if href else _esc(text))
            chips.append(f'<span class="gbcp-chip">{inner}</span>')

    add(f"Resolution of {_date(a.get('decision_date'))}" if a.get("decision_date") else "")
    add(f"Prices as of {_date(a.get('price_date'))}" if a.get("price_date") else "")
    add(sample.get("price_basis") if sample.get("price_basis") not in (None, "No cost table") else "")
    if a.get("cost_pages"):
        url = _url_for(a, a.get("decision_date"))
        n = _first_page(a.get("cost_pages"))
        add(f"Costs on pp. {a['cost_pages']}", f"{url}#page={n}" if url and n else url)
    if sample.get("language") == "EN translation":
        add("G-BA English translation")
    related = [s for s in a.get("sources") or [] if s.get("link_type") != "Sample link"]
    if related:
        add(f"+{len(related)} related resolution" + ("s" if len(related) > 1 else ""))
    return f'<div class="gbcp-chips">{"".join(chips)}</div>' if chips else ""


def _benefit(p):
    level = str(p.get("benefit") or "").strip()
    if not level:
        return ""
    cls = BENEFIT_CLASS.get(level.lower(), "")
    text = level if level.lower() in ("see subgroup", "discontinued") else (
        "No added benefit proven" if level.lower() == "not proven" else f"{level} added benefit")
    certainty = str(p.get("certainty") or "").strip()
    if certainty and certainty.lower() != "orphan assessment":
        text += f" · {certainty.lower()}"
    elif certainty:
        text += " · orphan drug"
    return f'<span class="gbcp-ben gbcp-{cls}">{_esc(text)}</span>'


def _bar(low, high, scale, cls=""):
    """A bar from zero: faint up to the lower end of a range, solid across
    the range itself (or up to a single value)."""
    a, b = _num(low), _num(high)
    if scale <= 0 or (a is None and b is None):
        return '<div class="gbcp-bar"></div>'
    a = a if a is not None else b
    b = b if b is not None else a
    left, right = sorted((max(a, 0), max(b, 0)))
    if right - left < 0.005:
        return (f'<div class="gbcp-bar"><span style="left:0;'
                f'width:{max(100 * right / scale, 0.8):.1f}%"></span></div>')
    return (f'<div class="gbcp-bar"><span class="gbcp-faint" style="left:0;'
            f'width:{100 * left / scale:.1f}%"></span><span style="left:{100 * left / scale:.1f}%;'
            f'width:{max(100 * (right - left) / scale, 0.8):.1f}%"></span></div>')


def _amount(line):
    status = str(line.get("status") or "")
    if status == "Unpriced" or (_num(line.get("low")) is None and _num(line.get("high")) is None):
        return '<span class="gbcp-muted">not priced</span>'
    if status == "Patient-specific":
        return '<span class="gbcp-muted">patient-specific</span>'
    return _esc(span(line.get("low"), line.get("high")))


def _confirmed(rows):
    return [r for r in rows or [] if r.get("check") not in ORANGE]


ROW_KEYS = ("annual", "packs", "consumption", "preparation", "services", "populations")


def _unconfirmed(a):
    return [(k, r) for k in ROW_KEYS for r in a.get(k) or [] if r.get("check") in ORANGE]


def coverage():
    """Resolutions with full cost evidence, by source, and their confirmed rows:
    the line in Scope & methodology."""
    full = [a for a in appraisals().values() if a.get("annual")]
    return {"resolutions": len(full),
            "hand": sum(a.get("_source") == "hand" for a in full),
            "api": sum(a.get("_source") == "api" for a in full),
            "rows": sum(len(_confirmed(a.get(k))) for a in full for k in ROW_KEYS)}


def _mark(rec):
    check = rec.get("check")
    if not check:
        return ""
    icon = "\U0001F7E2" if check in GREEN else "\U0001F7E1"
    return f' <span title="{_esc(CHECK_HELP.get(check, check))}">{icon}</span>'


def _row(a, line, scale, name, sub=False):
    arm = "A" if line.get("arm") == "Assessed" else "C"
    tag = "" if sub else f'<span class="gbcp-tag">{"Assessed" if arm == "A" else "Comparator"}</span>'
    status = str(line.get("status") or "")
    if status == "Revised":
        tag += '<span class="gbcp-tag">revised</span>'
    note = str(line.get("note") or "").strip()
    note_html = f'<span class="gbcp-note" title="{_esc(note)}">{_esc(note)}</span>' if note else ""
    link = page_url(a, line)
    page = _first_page(line.get("page"))
    pg = (f'<a href="{_esc(link)}" target="_blank" rel="noopener">p. {page}</a>'
          if link and page else "") + _mark(line)
    return (f'<div class="gbcp-row gbcp-{arm}{" gbcp-sub" if sub else ""}">'
            f'<div class="gbcp-name">{_esc(name)}{tag}{note_html}</div>'
            f'<div class="gbcp-amt">{_amount(line)}</div>{_bar(line.get("low"), line.get("high"), scale)}'
            f'<div class="gbcp-pg">{pg}</div></div>')


def _ordered(values):
    seen = []
    for v in values:
        if v not in seen:
            seen.append(v)
    return seen


def groups_html(a):
    """Patient groups, how many patients, the comparator of the benefit
    verdict and the added benefit, from the resolution's first pages."""
    pops = _confirmed(a.get("populations"))
    if not pops:
        return ""
    out = ['<div class="gbcp-sec">Patient groups and added benefit</div>',
           '<div class="gbcp-prow gbcp-phead"><div>Group</div><div>Patients in scope</div>'
           '<div>Number</div><div>Comparator in the verdict</div><div>Added benefit</div>'
           '<div></div></div>']
    for p in pops:
        n = count_span(p.get("patients_low"), p.get("patients_high"))
        basis = str(p.get("count_basis") or "")
        if basis and basis not in ("Group estimate",):
            n = f'{n}<span class="gbcp-basis" title="{_esc(p.get("note"))}">{_esc(basis.lower())}</span>' \
                if n else f'<span class="gbcp-muted">{_esc(basis.lower())}</span>'
        else:
            n = _esc(n)
        page = _first_page(p.get("decision_page")) or _first_page(p.get("page"))
        link = page_url(a, p, page)
        pg = (f'<a href="{_esc(link)}" target="_blank" rel="noopener">p. {page}</a>'
              if link and page else "") + _mark(p)
        group = str(p.get("group") or "All")
        out.append(f'<div class="gbcp-prow"><div class="gbcp-gname">'
                   f'{_esc("All" if group.lower() == "all" else group)}</div>'
                   f'<div title="{_esc(p.get("note"))}">{_esc(p.get("population"))}</div>'
                   f'<div class="gbcp-n">{n}</div><div>{_esc(p.get("comparator"))}</div>'
                   f'<div>{_benefit(p)}</div><div class="gbcp-pg">{pg}</div></div>')
    return "".join(out)


INSIDE_NAMES = {"Component": ("component", "components"), "Subtotal": ("subtotal", "subtotals"),
                "Additional SHI": ("additional SHI line", "additional SHI lines"),
                "Add-on": ("add-on", "add-ons"), "Alternative": ("alternative", "alternatives"),
                "Treatment": ("treatment line", "treatment lines")}


def _inside(parts):
    """'6 components' or '2 components, 1 add-on' for the toggle under a total."""
    counts = {}
    for l in parts:
        counts[str(l.get("line_type") or "")] = counts.get(str(l.get("line_type") or ""), 0) + 1
    bits = []
    for kind, n in counts.items():
        one, many = INSIDE_NAMES.get(kind, ("line", "lines"))
        bits.append(f"{n} {one if n == 1 else many}")
    return ", ".join(bits)


def annual_html(a):
    lines = [l for l in _confirmed(a.get("annual")) if l.get("status") != "Superseded"]
    if not lines:
        return ""
    pops = {}
    for p in _confirmed(a.get("populations")):
        pops.setdefault(str(p.get("group") or "All"), p)
    out = ['<div class="gbcp-sec">Annual therapy costs per patient</div>']
    for group in _ordered(str(l.get("group") or "All") for l in lines):
        in_group = [l for l in lines if str(l.get("group") or "All") == group]
        p = pops.get(group) or (pops.get("All") if len(pops) == 1 else None) or {}
        head = [f'<span class="gbcp-gname">{_esc(_group_label(group))}</span>']
        if p.get("population"):
            head.append(f'<span class="gbcp-pop">{_esc(p["population"])}</span>')
        n = count_span(p.get("patients_low"), p.get("patients_high"))
        if n:
            head.append(f'<span class="gbcp-n">{_esc(n)} patients</span>')
        head.append(_benefit(p))
        block = [f'<div class="gbcp-group"><div class="gbcp-ghead">{"".join(head)}</div>']
        if p.get("comparator"):
            block.append(f'<div class="gbcp-vs">Comparator in the benefit verdict: '
                         f'{_esc(p["comparator"])}</div>')
        for period in _ordered(str(l.get("period") or "") for l in in_group):
            rows = [l for l in in_group if str(l.get("period") or "") == period]
            mains_all = [l for l in rows if l.get("line_type") in MAIN_TYPES]
            scale = max([_num(l.get("high")) or _num(l.get("low")) or 0 for l in (mains_all or rows)] + [0])
            if period:
                block.append(f'<div class="gbcp-period">{_esc(period)}</div>')
            options = _ordered(str(l.get("option") or l.get("item") or "")
                               for l in sorted(rows, key=lambda l: l.get("arm") != "Assessed"))
            for option in options:
                mine = [l for l in rows if str(l.get("option") or l.get("item") or "") == option]
                mains = [l for l in mine if l.get("line_type") in MAIN_TYPES] or mine[:1]
                parts = [l for l in mine if l not in mains]
                for m in mains:
                    label = option if m.get("line_type") == "Regimen total" or m.get("item") in (None, option) \
                        else f"{option} — {m.get('item')}"
                    block.append(_row(a, m, scale, label))
                if parts:
                    block.append(f"<details><summary>{_esc(_inside(parts))}</summary>")
                    for l in parts:
                        kind = PART_LABEL.get(str(l.get("line_type") or ""), str(l.get("line_type") or ""))
                        item = str(l.get("item") or "").strip()
                        name = (item if not kind else kind if not item or item.lower() == kind.lower()
                                else f"{kind}: {item}")
                        block.append(_row(a, l, scale, name, sub=True))
                    block.append("</details>")
        block.append("</div>")
        out.append("".join(block))
    return "".join(out)


def calculated_differences(a):
    """For a resolution read by the API: assessed minus comparator per group
    and period, where the group has a single priced assessed line to pair
    with each priced comparator line. Hand-coded files carry their own."""
    lines = [l for l in _confirmed(a.get("annual")) if l.get("line_type") in MAIN_TYPES
             and l.get("status") not in ("Superseded", "Unpriced", "Patient-specific")
             and (_num(l.get("low")) is not None or _num(l.get("high")) is not None)]
    out = []
    for group in _ordered(str(l.get("group") or "All") for l in lines):
        for period in _ordered(str(l.get("period") or "") for l in lines
                               if str(l.get("group") or "All") == group):
            here = [l for l in lines if str(l.get("group") or "All") == group
                    and str(l.get("period") or "") == period]
            assessed = [l for l in here if l.get("arm") == "Assessed"]
            if len(assessed) != 1:
                continue
            A = assessed[0]
            a0 = _num(A.get("low")) if _num(A.get("low")) is not None else _num(A.get("high"))
            a1 = _num(A.get("high")) if _num(A.get("high")) is not None else a0
            for B in (l for l in here if l.get("arm") == "Comparator"):
                b0 = _num(B.get("low")) if _num(B.get("low")) is not None else _num(B.get("high"))
                b1 = _num(B.get("high")) if _num(B.get("high")) is not None else b0
                out.append({"page": A.get("page"), "group": group, "period": period,
                            "assessed": A.get("option") or A.get("item"),
                            "comparator": B.get("option") or B.get("item"),
                            "a_low": a0, "a_high": a1, "b_low": b0, "b_high": b1,
                            "d_low": a0 - b0, "d_high": a1 - b1, "resolution": A.get("resolution")})
    return out


def _differences(a):
    return a.get("differences") or (calculated_differences(a) if a.get("_source") == "api" else [])


def differences_html(a, marked=None):
    """marked: the difference the headline shows, tagged in the list."""
    rows = _differences(a)
    if not rows:
        return ""
    scale = max([abs(_num(r.get(k)) or 0) for r in rows for k in ("d_low", "d_high")] + [0])
    out = ['<div class="gbcp-sec">Cost difference to each comparator, per patient</div>']
    for group in _ordered(str(r.get("group") or "All") for r in rows):
        out.append(f'<div class="gbcp-period">{_esc(_group_label(group))}</div>')
        for r in [r for r in rows if str(r.get("group") or "All") == group]:
            d0, d1 = _num(r.get("d_low")), _num(r.get("d_high"))
            vals = [v for v in (d0, d1) if v is not None]
            if not vals:
                continue
            lo, hi = min(vals), max(vals)
            cls = "gbcp-up" if lo > 0 else "gbcp-down" if hi < 0 else "gbcp-mixed"
            pos = lambda v: 50 + 50 * v / scale if scale else 50
            # from zero: faint up to the nearer end of a range, solid across it
            near, far = (lo, hi) if lo > 0 else (hi, lo) if hi < 0 else (lo, hi)
            faint = ""
            if lo > 0 or hi < 0:
                a0, a1 = sorted((50.0, pos(near)))
                if a1 - a0 > 0.05:
                    faint = (f'<span class="{cls} gbcp-faint" style="left:{a0:.1f}%;'
                             f'width:{a1 - a0:.1f}%"></span>')
            left = min(pos(lo), pos(hi))
            width = max(abs(pos(hi) - pos(lo)), 0.8)
            fmt = lambda v: ("+" if v > 0 else "") + eur(v, 0)
            value = fmt(d0) if d1 is None or abs(d0 - d1) < 0.5 else f"{fmt(d0)} to {fmt(d1)}"
            link = page_url(a, r)
            page = _first_page(r.get("page"))
            pg = (f'<a href="{_esc(link)}" target="_blank" rel="noopener">p. {page}</a>'
                  if link and page else "")
            period = str(r.get("period") or "")
            who = (f'{_esc(r.get("assessed"))} <span class="gbcp-muted">vs</span> '
                   f'{_esc(r.get("comparator"))}'
                   + ('<span class="gbcp-tag">headline</span>' if marked is not None and r is marked
                      else ""))
            note = (f'<span class="gbcp-note">{_esc(period)} · {_esc(span(r.get("a_low"), r.get("a_high"), 0))}'
                    f' vs {_esc(span(r.get("b_low"), r.get("b_high"), 0))}</span>')
            out.append(f'<div class="gbcp-drow"><div class="gbcp-name">{who}{note}</div>'
                       f'<div class="gbcp-dval">{_esc(value)}</div>'
                       f'<div class="gbcp-dz">{faint}<span class="{cls}" style="left:{left:.1f}%;'
                       f'width:{width:.1f}%"></span></div><div class="gbcp-pg">{pg}</div></div>')
    out.append('<div class="gbcp-foot">Assessed minus comparator, period by period, from the '
               'printed ranges: lowest against lowest and highest against highest. Calculated '
               'for comparison here; the G-BA does not print these differences, and they say '
               'nothing about value for money.</div>')
    return "".join(out)


def _frame(a, rows, columns):
    """rows -> DataFrame with display columns; columns: [(label, fn(rec))]."""
    data = []
    for r in _confirmed(rows):
        rec = {"✓": ("\U0001F7E2" if r.get("check") in GREEN else "\U0001F7E1") if r.get("check") else ""}
        for label, fn in columns:
            value = fn(r)
            rec[label] = "" if value is None else value
        rec["Page"] = page_url(a, r)
        data.append(rec)
    frame = pd.DataFrame(data)
    keep = [c for c in frame.columns
            if c == "Page" or frame[c].map(lambda v: bool(str(v or "").strip())).any()]
    return frame[keep]


DETAIL_TABS = (
    ("Packs and rebates", "packs", [
        ("Product", lambda r: r.get("product")), ("Presentation", lambda r: r.get("presentation")),
        ("Arm", lambda r: r.get("arm")), ("Group", lambda r: r.get("group")),
        ("Basis", lambda r: r.get("basis")), ("Price (€)", lambda r: eur(r.get("before"))),
        ("§130 rebate (€)", lambda r: eur(r.get("rebate_130"))),
        ("§130a rebate (€)", lambda r: eur(r.get("rebate_130a"))),
        ("After rebates (€)", lambda r: eur(r.get("after"))), ("Notes", lambda r: r.get("note"))]),
    ("Dosing", "consumption", [
        ("Treatment", lambda r: r.get("treatment")), ("Arm", lambda r: r.get("arm")),
        ("Group", lambda r: r.get("group")), ("Period", lambda r: r.get("period")),
        ("Dose", lambda r: r.get("dose")), ("Frequency", lambda r: r.get("frequency")),
        ("Treatment days", lambda r: count_span(r.get("days_low"), r.get("days_high"))),
        ("Quantity", lambda r: " ".join(x for x in (count_span(r.get("qty_low"), r.get("qty_high")),
                                                     str(r.get("unit") or "")) if x)),
        ("Assumptions", lambda r: r.get("note"))]),
    ("Preparation", "preparation", [
        ("Drug or regimen", lambda r: r.get("drug")), ("Phase", lambda r: r.get("phase")),
        ("Arm", lambda r: r.get("arm")), ("Group", lambda r: r.get("group")),
        ("Service", lambda r: r.get("service")), ("Per unit (€)", lambda r: eur(r.get("unit_price"))),
        ("Per cycle", lambda r: r.get("per_cycle")),
        ("Per year", lambda r: count_span(r.get("count_low"), r.get("count_high"))),
        ("Fee per year (€)", lambda r: span(r.get("low"), r.get("high"))),
        ("Notes", lambda r: r.get("note"))]),
    ("SHI services", "services", [
        ("Therapy", lambda r: r.get("therapy")), ("Service or supply", lambda r: r.get("service")),
        ("Arm", lambda r: r.get("arm")), ("Group", lambda r: r.get("group")),
        ("Code or pack", lambda r: r.get("code")), ("Unit (€)", lambda r: eur(r.get("unit_price"))),
        ("Frequency", lambda r: r.get("frequency")),
        ("Quantity", lambda r: count_span(r.get("qty_low"), r.get("qty_high"))),
        ("Per year (€)", lambda r: span(r.get("low"), r.get("high"))),
        ("Notes", lambda r: r.get("note"))]),
    ("Pricing notes", "review", [
        ("Area", lambda r: r.get("area")), ("What the resolution shows", lambda r: r.get("finding")),
        ("How to use the figures", lambda r: r.get("use"))]),
    ("Sources", "sources", [
        ("Document", lambda r: r.get("role")), ("Resolution", lambda r: _date(r.get("resolution"))),
        ("Language", lambda r: r.get("language")), ("Pages", lambda r: r.get("pages")),
        ("Cost pages", lambda r: r.get("cost_pages")), ("Prices as of", lambda r: _date(r.get("price_date"))),
        ("Price basis", lambda r: r.get("price_basis")), ("Scope and use", lambda r: r.get("note"))]),
)


def _column_config():
    return {"Page": st.column_config.LinkColumn("Page ↗", display_text=r"page=(\d+)$",
                                                width="small", help="Opens the resolution at this page"),
            "✓": st.column_config.TextColumn("✓", width="small",
                                             help="🟢 figure and wording found on the cited page · "
                                                  "🟡 figures on the page, wording not confirmed")}


# Words that name no medicine: they never decide which drug a row is about.
STOP_WORDS = set("""
plus with without and oder und mit ohne sowie combination kombination combined followed then
dann gefolgt therapy therapie treatment treatments behandlung patient patients patienten
individual individuelle patientenindividuelle appropriate comparator zweckmassige
vergleichstherapie best supportive care watchful waiting monotherapy monotherapie regimen
regime option options alternative alternatives year years jahr jahre cycle cycles zyklus zyklen
tablet tablets tablette tabletten filmtabletten film coated capsule capsules kapsel kapseln vial
vials durchstechflasche durchstechflaschen infusion infusions injection injections solution
losung pulver powder concentrate konzentrat herstellung preparation pack packs packung
packungen drug drugs medicine medicines arzneimittel physician choice arztes wahl other others
weitere either first second line induction maintenance consolidation phase total subtotal
additional costs cost kosten dose doses dosis daily taglich weekly week weeks woche wochen
""".split())


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def drug_words(text):
    """The words of a regimen or product name that can name a medicine:
    'Cisplatin in combination with pemetrexed' -> {'cisplatin', 'pemetrexed'}."""
    return {w for w in _fold(text).split()
            if len(w) >= 4 and not w.isdigit() and w not in STOP_WORDS}


def headline_rows(a):
    """The cost differences a headline can be drawn from, in print order."""
    return [r for r in _differences(a)
            if _num(r.get("d_low")) is not None or _num(r.get("d_high")) is not None]


def verdict_index(a, rows):
    """Which difference is against the comparator the benefit verdict names:
    the first patient group whose verdict names a priced comparator, the
    closest name in that group. None when no verdict names one (a verdict
    'against the appropriate comparator therapy' names no medicine)."""
    for p in _confirmed(a.get("populations")):
        named = drug_words(p.get("comparator"))
        if not named:
            continue
        group = str(p.get("group") or "All").lower()
        best, score = None, None
        for i, r in enumerate(rows):
            words = drug_words(r.get("comparator"))
            hit = len(words & named)
            if not hit:
                continue
            g = str(r.get("group") or "All").lower()
            same = g == group or group.startswith(g) or g.startswith(group) or "all" in (g, group)
            s = (same, words <= named, hit)
            if score is None or s > score:
                best, score = i, s
        if best is not None:
            return best
    return None


def headline_text(r):
    """'€38,185–€38,653 a year less than Cisplatin + Pemetrexed' for one difference."""
    d0, d1 = _num(r.get("d_low")), _num(r.get("d_high"))
    vals = sorted(v for v in (d0, d1) if v is not None)
    if not vals:
        return None
    word = "more" if vals[0] >= 0 else "less" if vals[-1] <= 0 else None
    sizes = sorted(abs(v) for v in vals)
    if word is None:
        amount, word = f"{eur(vals[0], 0)} to {eur(vals[-1], 0)}", "against"
    elif sizes[-1] - sizes[0] < 0.5:
        amount = eur(sizes[0], 0)
    else:
        amount = f"{eur(sizes[0], 0)}–{eur(sizes[-1], 0)}"
    period = str(r.get("period") or "")
    than = " than" if word != "against" else ""
    if period in ("Annual", ""):
        return f"{amount} a year {word}{than} {r.get('comparator')}"
    return f"{amount} {word}{than} {r.get('comparator')} in {period[:1].lower() + period[1:]}"


def headline(appraisal_id, index=None):
    """The record's cost headline: against the verdict's comparator unless
    another difference is asked for by index, else the first; None if none."""
    a = appraisal(appraisal_id)
    return headline_from(a, index) if a else None


def headline_from(a, index=None):
    rows = headline_rows(a)
    if not rows:
        return None
    if index is None or not 0 <= index < len(rows):
        index = verdict_index(a, rows)
    return headline_text(rows[index if index is not None else 0])


def headline_row(a):
    """The difference the headline is drawn from: the verdict's comparator,
    else the first; None when the resolution has no priced pair."""
    rows = headline_rows(a)
    if not rows:
        return None
    index = verdict_index(a, rows)
    return rows[index if index is not None else 0]


def assessed_cost(a):
    """The assessed medicine's annual cost for a one-line summary: the first
    priced line in print order, with its period and, when there are several
    groups, its group."""
    lines = [l for l in _confirmed(a.get("annual")) if l.get("arm") == "Assessed"
             and l.get("line_type") in MAIN_TYPES
             and l.get("status") not in ("Superseded", "Unpriced", "Patient-specific")
             and (_num(l.get("low")) is not None or _num(l.get("high")) is not None)]
    if not lines:
        return ""
    first = lines[0]
    text = span(first.get("low"), first.get("high"), 0)
    period = str(first.get("period") or "")
    if period not in ("", "Annual"):
        text += f" ({period[:1].lower() + period[1:]})"
    if len(_ordered(str(l.get("group") or "All") for l in lines)) > 1:
        text += f" · group {first.get('group')}"
    return text


def headline_label(r, verdict=False):
    """One choice in the headline selector."""
    group = str(r.get("group") or "All")
    where = "All patients" if group.lower() == "all" else f"Group {group}"
    period = str(r.get("period") or "")
    text = headline_text(r) or ""
    return (f"{where}{' · ' + period if period not in ('', 'Annual') else ''} · {text}"
            + (" · comparator of the benefit verdict" if verdict else ""))


# ── model inputs: one workbook for a cost model ──────────────────────────────

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def treatments(a):
    """The regimens one resolution prices, assessed first, in print order:
    [(name, arm)]. What an analyst picks for a model."""
    out, seen = [], set()
    lines = _confirmed(a.get("annual"))
    arms = ["Assessed", "Comparator"] + _ordered(str(l.get("arm") or "") for l in lines
                                                  if l.get("arm") not in ("Assessed", "Comparator"))
    for arm in arms:
        for l in lines:
            if str(l.get("arm") or "") != arm:
                continue
            name = str(l.get("option") or l.get("item") or "").strip()
            if name and _fold(name) not in seen:
                seen.add(_fold(name))
                out.append((name, arm))
    return out


def default_treatments(a, head=None):
    """The assessed regimens and the comparator the headline is drawn against."""
    options = treatments(a)
    names = [n for n, arm in options if arm == "Assessed"]
    if head and head.get("comparator"):
        want = _fold(head["comparator"])
        match = next((n for n, _arm in options if _fold(n) == want), None)
        if match is None:          # a hand-coded label: the closest regimen by its medicines
            words = drug_words(head["comparator"])
            scored = sorted(((len(drug_words(n) & words), -len(drug_words(n) ^ words), n)
                             for n, arm in options if arm != "Assessed"), reverse=True)
            match = scored[0][2] if scored and scored[0][0] else None
        if match and match not in names:
            names.append(match)
    return names


# the field naming the medicine a row is about, per kind of row
NAME_FIELD = {"packs": "product", "consumption": "treatment", "preparation": "drug",
              "services": "therapy"}


def chosen_rows(a, key, names=None):
    """The rows of one kind that belong to the chosen regimens (all of them
    when none are chosen). Annual lines by their regimen; packs, dosing,
    preparation and services by the medicines they name; a row naming no
    medicine ('no additional services') stays in."""
    if key == "differences":
        rows = _differences(a)
    elif key == "sources":
        rows = a.get("sources") or []
    else:
        rows = _confirmed(a.get(key))
    if not names or key in ("populations", "review", "sources"):
        return list(rows)
    folded = {_fold(n) for n in names}
    if key == "annual":
        return [r for r in rows if _fold(r.get("option") or r.get("item")) in folded]
    if key == "differences":
        return [r for r in rows if _fold(r.get("comparator")) in folded]
    words = set().union(*(drug_words(n) for n in names))
    field = NAME_FIELD.get(key)
    out = []
    for r in rows:
        own = drug_words(r.get(field)) if field else set()
        if not own or own & words:
            out.append(r)
    return out


EXPORT_SHEETS = (
    ("Annual costs", "annual", [
        ("Group", "group", "text"), ("Period", "period", "text"), ("Arm", "arm", "text"),
        ("Regimen", "option", "text"), ("Line", "line_type", "text"), ("Item", "item", "text"),
        ("Low (€)", "low", "eur"), ("High (€)", "high", "eur"), ("Status", "status", "text"),
        ("Notes", "note", "text")]),
    ("Packs and rebates", "packs", [
        ("Group", "group", "text"), ("Arm", "arm", "text"), ("Product", "product", "text"),
        ("Presentation", "presentation", "text"), ("Price basis", "basis", "text"),
        ("Price before rebates (€)", "before", "eur"), ("§130 rebate (€)", "rebate_130", "eur"),
        ("§130a rebate (€)", "rebate_130a", "eur"), ("After rebates (€)", "after", "eur"),
        ("Notes", "note", "text")]),
    ("Dosing and consumption", "consumption", [
        ("Group", "group", "text"), ("Arm", "arm", "text"), ("Treatment", "treatment", "text"),
        ("Period", "period", "text"), ("Dose", "dose", "text"), ("Frequency", "frequency", "text"),
        ("Treatment days (low)", "days_low", "num"), ("Treatment days (high)", "days_high", "num"),
        ("Quantity a year (low)", "qty_low", "num"), ("Quantity a year (high)", "qty_high", "num"),
        ("Unit", "unit", "text"), ("Notes", "note", "text")]),
    ("Preparation", "preparation", [
        ("Group", "group", "text"), ("Arm", "arm", "text"), ("Drug or regimen", "drug", "text"),
        ("Phase", "phase", "text"), ("Service", "service", "text"),
        ("Fee per unit (€)", "unit_price", "eur"), ("Per cycle", "per_cycle", "text"),
        ("Count a year (low)", "count_low", "num"), ("Count a year (high)", "count_high", "num"),
        ("Fees a year, low (€)", "low", "eur"), ("Fees a year, high (€)", "high", "eur"),
        ("Notes", "note", "text")]),
    ("SHI services", "services", [
        ("Group", "group", "text"), ("Arm", "arm", "text"), ("Therapy", "therapy", "text"),
        ("Service or supply", "service", "text"), ("Code or pack", "code", "text"),
        ("Unit price (€)", "unit_price", "eur"), ("Frequency", "frequency", "text"),
        ("Quantity a year (low)", "qty_low", "num"), ("Quantity a year (high)", "qty_high", "num"),
        ("Cost a year, low (€)", "low", "eur"), ("Cost a year, high (€)", "high", "eur"),
        ("Notes", "note", "text")]),
    ("Patient groups", "populations", [
        ("Group", "group", "text"), ("Population", "population", "text"),
        ("Patients (low)", "patients_low", "int"), ("Patients (high)", "patients_high", "int"),
        ("Count basis", "count_basis", "text"),
        ("Comparator named in the verdict", "comparator", "text"),
        ("Added benefit", "benefit", "text"), ("Certainty", "certainty", "text"),
        ("Notes", "note", "text")]),
    ("Cost differences", "differences", [
        ("Group", "group", "text"), ("Period", "period", "text"), ("Assessed", "assessed", "text"),
        ("Comparator", "comparator", "text"), ("Assessed, low (€)", "a_low", "eur"),
        ("Assessed, high (€)", "a_high", "eur"), ("Comparator, low (€)", "b_low", "eur"),
        ("Comparator, high (€)", "b_high", "eur"), ("Difference, low (€)", "d_low", "eur"),
        ("Difference, high (€)", "d_high", "eur"), ("Notes", "note", "text")]),
    ("Pricing notes", "review", [
        ("Area", "area", "text"), ("What the resolution shows", "finding", "text"),
        ("How to use the figures", "use", "text")]),
)
FORMATS = {"eur": '"€"#,##0.00;-"€"#,##0.00', "int": "#,##0", "num": "General",
           "date": "d mmm yyyy"}
_WIDE = {"Notes": 46, "As printed": 46, "Population": 46, "What the resolution shows": 60,
         "How to use the figures": 46, "Comparator named in the verdict": 34}


def _xl(value):
    if value is None:
        return None
    if isinstance(value, float) and value != value:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = _XML_ILLEGAL.sub("", str(value)).strip()
    return text or None


def _as_date(value):
    try:
        t = pd.Timestamp(str(value or "")[:10])
    except (TypeError, ValueError):
        return None
    return None if pd.isna(t) else t.date()


def price_date_of(a, rec=None):
    """The price date (Lauer-Taxe) of the resolution a row came from."""
    res = (rec or {}).get("resolution")
    for s in a.get("sources") or []:
        if res and s.get("resolution") == res and s.get("price_date"):
            return s["price_date"]
    return a.get("price_date")


def check_label(a, rec):
    c = rec.get("check")
    if isinstance(c, str) and c.strip():
        return c.strip()
    return "Coded by hand" if a.get("_source") == "hand" else None


def _cell_value(value, kind):
    if kind in ("eur", "int", "num"):
        return _num(value)
    return _xl(value)


def model_inputs_workbook(selection, today=None):
    """selection: [(appraisal_id, [regimen names] or None for every one)]
    -> the bytes of an .xlsx: annual costs, packs and rebates, dosing and
    consumption, preparation, SHI services, patient groups, cost
    differences and pricing notes for those regimens, each row with its
    resolution, price date, check, page link and the words it was read from."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    items = []
    for appraisal_id, names in selection:
        a = appraisal(appraisal_id)
        if a:
            items.append((a, [n for n in (names or []) if n]))
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    body, bold = Font(name="Arial", size=10), Font(name="Arial", size=10, bold=True)
    head_fill = PatternFill("solid", fgColor="E8EEF7")
    link_font = Font(name="Arial", size=10, color="1F5FBF", underline="single")
    when = today or dt.date.today()
    lines = [("G-BA model inputs", True),
             (f"Exported from the HTA Precedent Explorer on {when.day} {when:%b %Y}.", False), ("", False)]
    for a, names in items:
        how = ("coded by hand from the resolution" if a.get("_source") == "hand" else
               "read with the Claude API, each figure checked against its page")
        price = _as_date(price_date_of(a))
        lines.append((f"{a.get('appraisal_id')} · {a.get('medicine') or ''} — resolution of "
                      f"{_date(a.get('decision_date')) or 'date not given'}"
                      + (f", prices as of {price.day} {price:%b %Y}" if price else ", price date not recorded")
                      + f"; {how}.", False))
        lines.append(("    Treatments: " + ("; ".join(names) if names else "all in the resolution"),
                      False))
    lines += [("", False), ("How to use these figures", True)]
    lines += [(t, False) for t in (
        "• Figures are those the G-BA printed, at the resolution's price date (Lauer-Taxe), after "
        "the statutory rebates the resolution deducts. Nothing is inflated, converted or recalculated.",
        "• Use a regimen's total or its components, never both: components sit beside their total "
        "in Annual costs.",
        "• Low and high are the printed range (for example, by body weight or number of cycles); "
        "a single value fills both.",
        "• Cost differences are calculated by the platform, assessed minus comparator, lowest "
        "against lowest and highest against highest. The G-BA does not print them.",
        "• Each row links to its page in the resolution (Link). As printed holds the words the "
        "figure was read from.",
        "• Check: Verified = figure and wording found on the cited page; Verified (page "
        "corrected) = found on the next page; Verified (across pages) = verdict and patient "
        "numbers found in different sections; Figures verified, wording not found = figures on "
        "the page only; Coded by hand = from the hand-coded set. Rows the checks could not "
        "confirm are left out.")]
    for text, strong in lines:
        readme.append([text])
        cell = readme.cell(row=readme.max_row, column=1)
        cell.font = (Font(name="Arial", bold=True, size=13 if text == "G-BA model inputs" else 11)
                     if strong else body)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    readme.column_dimensions["A"].width = 110

    def printable(sheet):               # prints one page wide, landscape
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True

    printable(readme)

    for sheet_name, key, cols in EXPORT_SHEETS:
        rows = [(a, r) for a, names in items for r in chosen_rows(a, key, names)]
        if not rows:
            continue
        ws = wb.create_sheet(sheet_name)
        headers = (["Appraisal", "Medicine", "Resolution", "Prices as of"] + [c[0] for c in cols]
                   + ["Check", "Page", "Link", "As printed"])
        kinds = ["text", "text", "date", "date"] + [c[2] for c in cols] + ["text", "int", "text", "text"]
        ws.append(headers)
        link_col = headers.index("Link") + 1
        for a, r in rows:
            page = _first_page(r.get("decision_page")) or _first_page(r.get("page"))
            link = page_url(a, r, page)
            check = (check_label(a, r) if key != "differences" else
                     "Calculated from the annual lines" if a.get("_source") == "api" else "Coded by hand")
            values = ([_xl(a.get("appraisal_id")), _xl(a.get("medicine")),
                       _as_date(r.get("resolution") or a.get("decision_date")),
                       _as_date(price_date_of(a, r))]
                      + [_cell_value(r.get(field), kind) for _h, field, kind in cols]
                      + [check, page, (f"p. {page}" if page else "PDF") if link else None,
                         _xl(r.get("quote"))])
            ws.append(values)
            for cell in ws[ws.max_row]:
                cell.font = body
            if link:
                cell = ws.cell(row=ws.max_row, column=link_col)
                cell.hyperlink = link
                cell.font = link_font
        for i, (title, kind) in enumerate(zip(headers, kinds), start=1):
            letter = get_column_letter(i)
            head = ws.cell(row=1, column=i)
            head.font, head.fill = bold, head_fill
            head.alignment = Alignment(vertical="top", wrap_text=True)
            if kind in FORMATS:
                for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                    cell.number_format = FORMATS[kind]
            longest = max([len(str(c.value)) for (c,) in ws.iter_rows(min_row=2, min_col=i, max_col=i)
                           if c.value is not None] + [len(title) * 0.8, 8])
            ws.column_dimensions[letter].width = min(_WIDE.get(title, 30), max(9, longest + 2))
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = ws.dimensions
        printable(ws)

    ws = wb.create_sheet("Sources")
    ws.append(["Appraisal", "Medicine", "Document", "Resolution", "Prices as of", "Language",
               "Pages", "Cost pages", "Link"])
    for a, _names in items:
        for s in a.get("sources") or []:
            ws.append([_xl(a.get("appraisal_id")), _xl(a.get("medicine")), _xl(s.get("role")),
                       _as_date(s.get("resolution")), _as_date(s.get("price_date") or a.get("price_date")),
                       _xl(s.get("language")), _xl(s.get("pages")),
                       _xl(s.get("cost_pages") or a.get("cost_pages")), "PDF" if s.get("url") else None])
            for cell in ws[ws.max_row]:
                cell.font = body
            if s.get("url"):
                cell = ws.cell(row=ws.max_row, column=9)
                cell.hyperlink = s["url"]
                cell.font = link_font
    for i, width in enumerate((11, 22, 16, 13, 13, 16, 7, 11, 8), start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
        ws.cell(row=1, column=i).font, ws.cell(row=1, column=i).fill = bold, head_fill
    for col in ("D", "E"):
        for (cell,) in ws.iter_rows(min_row=2, min_col=ord(col) - 64, max_col=ord(col) - 64):
            cell.number_format = FORMATS["date"]
    printable(ws)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _workbook_bytes(selection, stamp):
    """Cached per selection and data version: the button needs the bytes on
    every rerun of the page."""
    return model_inputs_workbook([(aid, list(names) if names else None) for aid, names in selection])


if st is not None:
    _workbook_bytes = st.cache_data(show_spinner=False, max_entries=64)(_workbook_bytes)


def workbook_for(selection):
    """Model-input workbook bytes for [(appraisal_id, [regimen names])],
    cached per selection and data version."""
    return _workbook_bytes(tuple((aid, tuple(names or ())) for aid, names in selection), _stamp())


def _stamp():
    return tuple((p, os.path.getmtime(p)) for p in (_path(DATA_FILE), _path(API_FILE)) if p)


def _safe_key(appraisal_id):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(appraisal_id or ""))


def render_model_inputs(a, head=None, key=None):
    """The analyst's export inside the cost panel: pick regimens, download
    their inputs."""
    names = [n for n, _arm in treatments(a)]
    if not names:
        return
    safe = key or _safe_key(a.get("appraisal_id"))
    tkey = f"gbcp_tx_{safe}"
    st.markdown("**📥 Model inputs for a cost model**")
    help_text = ("Exports the annual costs of the chosen regimens with their packs and rebates, "
                 "dosing and consumption, preparation charges, additional SHI services, the patient "
                 "groups and the cost differences, each row with its page link. Leave it empty to "
                 "export every regimen.")
    if tkey in st.session_state:
        st.session_state[tkey] = [n for n in st.session_state[tkey] if n in names]
        chosen = st.multiselect("Treatments to export", names, key=tkey, help=help_text)
    else:
        chosen = st.multiselect("Treatments to export", names, key=tkey, help=help_text,
                                default=default_treatments(a, head))
    data = _workbook_bytes(((a.get("appraisal_id"), tuple(chosen)),), _stamp())
    st.download_button("📥 Download model inputs (Excel)", data=data, mime=XLSX,
                       file_name=f"G-BA_{safe}_model_inputs.xlsx", key=f"gbcp_dl_{safe}")
    st.caption("Annual costs, packs and rebates, dosing, preparation, SHI services, patient "
               "groups and cost differences, one sheet each, every row with its page.")


# ── one medicine's published costs across resolutions ───────────────────────

ROLE_COLORS = {"light": {"Assessed": "#257de0", "Comparator": "#f47230"},     # palette slots 1, 2
               "dark": {"Assessed": "#338ced", "Comparator": "#e76624"}}
SURFACE = {"light": "#ffffff", "dark": "#0e1117"}
LINE_KIND = {"Treatment": "on its own", "Component": "part of a regimen",
             "Regimen total": "regimen total"}


def cost_history(query, ids=None):
    """(annual, packs): every annual cost and pack the G-BA printed for one
    medicine, across the resolutions with full cost evidence, oldest first.
    One medicine (an INN) is found on its own and inside regimens; several
    medicines find the regimen made of exactly those. ids: only these."""
    want = drug_words(query)
    annual, packs = [], []
    if not want:
        return annual, packs
    for aid, a in appraisals().items():
        if ids is not None and aid not in ids:
            continue
        pops = {}
        for p in _confirmed(a.get("populations")):
            pops.setdefault(str(p.get("group") or "All").lower(), p)
        for line in _confirmed(a.get("annual")):
            kind = line.get("line_type")
            if line.get("status") == "Superseded":
                continue
            if len(want) == 1:
                ok = kind in ("Treatment", "Component") and \
                    want <= drug_words(line.get("item") or line.get("option"))
            else:
                ok = kind in ("Treatment", "Regimen total") and \
                    drug_words(line.get("option") or line.get("item")) == want
            if not ok:
                continue
            group = str(line.get("group") or "All")
            pop = pops.get(group.lower()) or (next(iter(pops.values())) if len(pops) == 1 else {})
            annual.append({
                "Resolution": _as_date(line.get("resolution") or a.get("decision_date")),
                "Prices as of": _as_date(price_date_of(a, line)),
                "Appraisal": aid, "Assessed medicine": a.get("medicine") or "",
                "Role": line.get("arm") or "",
                "Regimen": line.get("option") or line.get("item") or "",
                "Line": LINE_KIND.get(kind, kind or ""), "Period": line.get("period") or "",
                "Low (€)": _num(line.get("low")), "High (€)": _num(line.get("high")),
                "Group": group, "Population": pop.get("population") or "",
                "Status": line.get("status") or "", "Check": check_label(a, line) or "",
                "Page": page_url(a, line), "As printed": line.get("quote") or ""})
        seen = set()
        for pack in _confirmed(a.get("packs")):
            words = drug_words(pack.get("product"))
            if not (want <= words if len(want) == 1 else want & words):
                continue
            sig = (_fold(pack.get("product")), _fold(pack.get("presentation")),
                   _num(pack.get("before")), _num(pack.get("after")))
            if sig in seen:
                continue
            seen.add(sig)
            packs.append({
                "Resolution": _as_date(pack.get("resolution") or a.get("decision_date")),
                "Prices as of": _as_date(price_date_of(a, pack)),
                "Appraisal": aid, "Assessed medicine": a.get("medicine") or "",
                "Role": pack.get("arm") or "", "Product": pack.get("product") or "",
                "Presentation": pack.get("presentation") or "",
                "Before rebates (€)": _num(pack.get("before")), "§130 (€)": _num(pack.get("rebate_130")),
                "§130a (€)": _num(pack.get("rebate_130a")), "After rebates (€)": _num(pack.get("after")),
                "Price basis": pack.get("basis") or "",
                "Check": check_label(a, pack) or "", "Page": page_url(a, pack),
                "As printed": pack.get("quote") or ""})
    order = lambda r: (r["Resolution"] or dt.date.min, r["Appraisal"])
    return sorted(annual, key=order), sorted(packs, key=order)


def history_chart(rows, mode="light"):
    """Each printed annual cost as a dot at its resolution's date, its
    printed range as a bar; assessed and comparator roles in two colours."""
    import plotly.graph_objects as go
    fig = go.Figure()
    colors = ROLE_COLORS.get(mode, ROLE_COLORS["light"])
    for role, name in (("Assessed", "As the medicine assessed"), ("Comparator", "As a comparator")):
        pts = [r for r in rows if r["Role"] == role
               and (r["Low (€)"] is not None or r["High (€)"] is not None)]
        if not pts:
            continue
        lo = [r["Low (€)"] if r["Low (€)"] is not None else r["High (€)"] for r in pts]
        hi = [r["High (€)"] if r["High (€)"] is not None else r["Low (€)"] for r in pts]
        mid = [(x + y) / 2 for x, y in zip(lo, hi)]
        fig.add_trace(go.Scatter(
            x=[r["Resolution"] for r in pts], y=mid, mode="markers", name=name,
            marker={"size": 9, "color": colors[role], "line": {"width": 2, "color": SURFACE.get(mode)}},
            error_y={"type": "data", "symmetric": False, "array": [h - m for h, m in zip(hi, mid)],
                     "arrayminus": [m - l for m, l in zip(mid, lo)], "thickness": 2, "width": 0,
                     "color": colors[role]},
            customdata=[[r["Appraisal"], r["Assessed medicine"], r["Group"],
                         (r["Population"] or "")[:90], r["Period"] or "", r["Regimen"],
                         _date(r["Prices as of"]) or "not recorded",
                         span(r["Low (€)"], r["High (€)"], 0), r["Line"]] for r in pts],
            hovertemplate=("<b>%{customdata[7]}</b> a year · %{customdata[4]}<br>"
                           "%{customdata[5]} (%{customdata[8]})<br>"
                           "%{customdata[0]} %{customdata[1]} · resolution of %{x|%-d %b %Y}<br>"
                           "Prices as of %{customdata[6]} · group %{customdata[2]}<br>"
                           "%{customdata[3]}<extra></extra>")))
    fig.update_layout(
        height=380, margin={"l": 8, "r": 8, "t": 36, "b": 8}, hovermode="closest",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0,
                "title": None},
        yaxis={"title": "Annual cost per patient", "tickprefix": "€", "tickformat": ",.0f",
               "rangemode": "tozero", "automargin": True},
        xaxis={"title": None, "automargin": True})
    return fig


def history_bars(rows, mode="light"):
    """One bar per resolution (and role): faint from zero to the lowest
    annual cost the resolution prints for the medicine, solid across its
    printed range, or solid up to a single value. The resolutions in date
    order, evenly spaced; several lines of one resolution (groups, regimens,
    periods) become that resolution's range."""
    import plotly.graph_objects as go
    colors = ROLE_COLORS.get(mode, ROLE_COLORS["light"])
    surface = SURFACE.get(mode, SURFACE["light"])
    bars = {}
    for r in rows:
        lo, hi = r["Low (€)"], r["High (€)"]
        if lo is None and hi is None:
            continue
        lo, hi = (lo if lo is not None else hi), (hi if hi is not None else lo)
        k = (r["Resolution"] or dt.date.min, r["Appraisal"], r["Role"])
        b = bars.setdefault(k, {"lo": lo, "hi": hi, "rows": []})
        b["lo"], b["hi"] = min(b["lo"], lo), max(b["hi"], hi)
        b["rows"].append(r)
    both = {(when, aid) for (when, aid, role) in bars
            if (when, aid, "Assessed") in bars and (when, aid, "Comparator") in bars}

    def label(k):
        when, aid, role = k
        text = f"{when:%b %Y} · {aid}" if when != dt.date.min else aid
        return text + (f" · {role.lower()}" if (when, aid) in both else "")

    order = [label(k) for k in sorted(bars)]
    fig = go.Figure()
    for role, name in (("Assessed", "As the medicine assessed"), ("Comparator", "As a comparator")):
        keys = sorted(k for k in bars if k[2] == role)
        if not keys:
            continue
        lo = [bars[k]["lo"] for k in keys]
        hi = [bars[k]["hi"] for k in keys]
        single = [h - l < 0.5 for l, h in zip(lo, hi)]
        custom = []
        for k in keys:
            b = bars[k]
            first = b["rows"][0]
            groups = ", ".join(_ordered(str(r["Group"]) for r in b["rows"]))
            periods = ", ".join(_ordered(str(r["Period"] or "—") for r in b["rows"]))
            n = len(b["rows"])
            custom.append([span(b["lo"], b["hi"], 0), k[1], first["Assessed medicine"],
                           _date(k[0]) if k[0] != dt.date.min else "date not given",
                           _date(first["Prices as of"]) or "not recorded",
                           f"{n} printed line{'s' if n != 1 else ''}", groups, periods])
        hover = ("<b>%{customdata[0]}</b> a year<br>%{customdata[1]} %{customdata[2]} · "
                 "resolution of %{customdata[3]}<br>Prices as of %{customdata[4]}<br>"
                 "%{customdata[5]} · group %{customdata[6]} · %{customdata[7]}<extra></extra>")
        x = [label(k) for k in keys]
        line = {"width": 2, "color": surface}
        fig.add_trace(go.Bar(                 # faint: from zero to the lowest printed cost
            x=x, y=[0 if s else l for s, l in zip(single, lo)], base=0, legendgroup=role,
            showlegend=False, marker={"color": colors[role], "opacity": 0.35, "line": line},
            customdata=custom, hovertemplate=hover))
        fig.add_trace(go.Bar(                 # solid: across the range, or up to a single value
            x=x, y=[h if s else h - l for s, l, h in zip(single, lo, hi)],
            base=[0 if s else l for s, l in zip(single, lo)], name=name, legendgroup=role,
            marker={"color": colors[role], "line": line, "cornerradius": 4},
            customdata=custom, hovertemplate=hover))
    fig.update_layout(
        barmode="overlay", bargap=0.35, height=400, margin={"l": 8, "r": 8, "t": 36, "b": 8},
        hovermode="closest",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0,
                "title": None},
        yaxis={"title": "Annual cost per patient", "tickprefix": "€", "tickformat": ",.0f",
               "rangemode": "tozero", "automargin": True},
        xaxis={"title": None, "type": "category", "categoryorder": "array", "categoryarray": order,
               "tickangle": -45 if len(order) > 8 else 0, "automargin": True})
    if len(order) > 16:                       # crowded: every nth label, its date only
        step = -(-len(order) // 16)
        fig.update_xaxes(tickvals=order[::step], ticktext=[o.split(" · ")[0] for o in order[::step]])
    return fig


CHART_KINDS = ("Dots and ranges", "Bars")
HISTORY_FORMATS = {"Resolution": "date", "Prices as of": "date", "Low (€)": "eur", "High (€)": "eur",
                   "Before rebates (€)": "eur", "§130 (€)": "eur", "§130a (€)": "eur",
                   "After rebates (€)": "eur"}


def history_workbook(query, annual, packs, today=None):
    """The history as a workbook: annual costs and pack prices, oldest first,
    each row with its page link."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    body, bold = Font(name="Arial", size=10), Font(name="Arial", size=10, bold=True)
    fill = PatternFill("solid", fgColor="E8EEF7")
    link_font = Font(name="Arial", size=10, color="1F5FBF", underline="single")
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    when = today or dt.date.today()
    for text, strong in (
            (f"Published costs of {query.strip()} in G-BA resolutions", True),
            (f"Exported from the HTA Precedent Explorer on {when.day} {when:%b %Y}.", False), ("", False),
            ("• One row per printed annual cost line or pack, oldest resolution first. Figures are "
             "those printed at each resolution's price date (Lauer-Taxe), after the statutory rebates "
             "it deducts; nothing is inflated or recalculated, so figures from different years are "
             "not directly comparable.", False),
            ("• Annual costs depend on the population and dosing of each resolution (group, period "
             "and regimen are on every row); 'part of a regimen' is the medicine's own share of a "
             "combination.", False),
            ("• Role says whether the medicine was the one assessed or a comparator in that "
             "resolution. Page links open the resolution at the page cited.", False)):
        readme.append([text])
        cell = readme.cell(row=readme.max_row, column=1)
        cell.font = Font(name="Arial", size=12, bold=True) if strong else body
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    readme.column_dimensions["A"].width = 110
    for name, rows in (("Annual cost history", annual), ("Pack price history", packs)):
        if not rows:
            continue
        ws = wb.create_sheet(name)
        headers = [h for h in rows[0] if h != "Page"] + ["Page", "Link"]
        ws.append(headers)
        for r in rows:
            link = r.get("Page")
            page = _first_page((re.search(r"#page=(\d+)", link or "") or [None, None])[1])
            ws.append([_xl(r.get(h)) if not isinstance(r.get(h), dt.date) else r.get(h)
                       for h in headers[:-2]] + [page, (f"p. {page}" if page else "PDF") if link else None])
            for cell in ws[ws.max_row]:
                cell.font = body
            if link:
                cell = ws.cell(row=ws.max_row, column=len(headers))
                cell.hyperlink, cell.font = link, link_font
        for i, h in enumerate(headers, start=1):
            head = ws.cell(row=1, column=i)
            head.font, head.fill = bold, fill
            kind = HISTORY_FORMATS.get(h)
            if kind:
                for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                    cell.number_format = FORMATS[kind]
            longest = max([len(str(c.value)) for (c,) in ws.iter_rows(min_row=2, min_col=i, max_col=i)
                           if c.value is not None] + [len(h), 8])
            ws.column_dimensions[get_column_letter(i)].width = min(_WIDE.get(h, 34), longest + 2)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _theme():
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def render_history(ids=None, query="", key="gba_hist"):
    """The Cost history section of the G-BA page: one medicine's published
    costs across every resolution with full cost evidence."""
    st.markdown("#### 💶 A medicine's published costs across G-BA resolutions")
    st.caption("Every annual cost and pack price the G-BA printed for one medicine, in every "
               "resolution with full cost evidence — as the medicine assessed and as a comparator — "
               "with each resolution's price date and patient group.")
    left, right = st.columns([3, 2])
    qkey, seed = f"w_{key}_q", f"_{key}_seed"
    if st.session_state.get(seed) != (query or ""):      # a new search above starts the box again
        st.session_state[seed] = query or ""
        st.session_state[qkey] = query or ""
    with left:
        q = st.text_input("Medicine (INN) or regimen", key=qkey,
                          placeholder="e.g. pembrolizumab, or cisplatin + pemetrexed",
                          help="One active substance finds it on its own and inside regimens. "
                               "Several, joined by +, find the regimen made of exactly those.")
    only = False
    if ids is not None:
        with right:
            st.write("")
            only = st.toggle("Only the decisions in these results", value=False, key=f"w_{key}_only")
    if not q.strip():
        st.info("Type an active substance, for example pembrolizumab or cisplatin.")
        return
    annual, packs = cost_history(q, set(ids) if only and ids is not None else None)
    if not annual and not packs:
        st.warning(f"No printed cost of '{q.strip()}' in the {coverage()['resolutions']:,} resolutions "
                   "with full cost evidence. Try the active substance (INN) rather than the brand.")
        return
    dates = [r["Resolution"] for r in annual + packs if r["Resolution"]]
    n_res = len({r["Appraisal"] for r in annual + packs})
    span_years = f" · {min(dates):%Y}–{max(dates):%Y}" if dates else ""
    st.markdown(f"**{q.strip()}** · {n_res} resolution{'s' if n_res != 1 else ''}{span_years} · "
                f"{len(annual)} annual cost line{'s' if len(annual) != 1 else ''} · "
                f"{len(packs)} pack{'s' if len(packs) != 1 else ''}")
    periods = _ordered(r["Period"] for r in annual)
    shown = annual
    left, right = st.columns([3, 2])
    if len(periods) > 1:
        with left:
            pkey, tip = f"w_{key}_periods", "Year 1 and later years are printed separately where they differ."
            if pkey in st.session_state:          # another medicine: keep only periods it has
                st.session_state[pkey] = [x for x in st.session_state[pkey] if x in periods] or periods
                picked = st.multiselect("Periods", periods, key=pkey, help=tip)
            else:
                picked = st.multiselect("Periods", periods, default=periods, key=pkey, help=tip)
        shown = [r for r in annual if r["Period"] in picked]
    if shown:
        with right:
            kind = st.radio("Chart", CHART_KINDS, horizontal=True, key=f"w_{key}_chart",
                            help="Dots: every printed line at its resolution's date. Bars: one bar "
                                 "per resolution, spanning the costs it prints.")
        if kind == CHART_KINDS[1]:
            st.plotly_chart(history_bars(shown, _theme()), width="stretch", key=f"{key}_bars")
            st.caption("One bar per resolution, in date order: faint from zero to the lowest annual "
                       "cost it prints for this medicine, solid across its printed range (or up to a "
                       "single value). Several groups, regimens or periods of one resolution make up "
                       "its range; the dots and the table below show each line. Figures are at each "
                       "resolution's price date and are not inflated — hover for the details.")
        else:
            st.plotly_chart(history_chart(shown, _theme()), width="stretch", key=f"{key}_chart")
            st.caption("Each dot is one printed annual cost, at the date of its resolution; a bar "
                       "spans a printed range (for example by body weight). Figures are at each "
                       "resolution's price date and are not inflated, and they depend on the "
                       "population and dosing of that resolution — hover for both.")
    money = {h: st.column_config.NumberColumn(h, format="€%,.2f") for h in HISTORY_FORMATS
             if h.endswith("(€)")}
    dates_cfg = {h: st.column_config.DateColumn(h, format="D MMM YYYY") for h in ("Resolution", "Prices as of")}
    link_cfg = {"Page": st.column_config.LinkColumn("Page ↗", display_text=r"page=(\d+)$", width="small")}
    tab_a, tab_p = st.tabs([f"Annual costs ({len(shown)})", f"Pack prices ({len(packs)})"])
    ticked = pd.DataFrame()
    with tab_a:
        if shown:
            frame = pd.DataFrame(shown).drop(columns=["As printed"])
            frame.insert(0, "Inputs", False)
            edited = st.data_editor(
                frame, hide_index=True, width="stretch", key=f"{key}_annual",
                disabled=[c for c in frame.columns if c != "Inputs"],
                column_config={"Inputs": st.column_config.CheckboxColumn(
                    "Inputs", width="small", help="Tick rows to export their full model inputs"),
                    **money, **dates_cfg, **link_cfg})
            ticked = edited[edited["Inputs"]]
        else:
            st.caption("No annual cost line for the periods chosen.")
    with tab_p:
        if packs:
            st.dataframe(pd.DataFrame(packs).drop(columns=["As printed"]), hide_index=True,
                         width="stretch", column_config={**money, **dates_cfg, **link_cfg})
        else:
            st.caption("No pack of this medicine is printed in these resolutions.")
    one, two = st.columns(2)
    with one:
        st.download_button("📥 Download this history (Excel)",
                           data=history_workbook(q, shown, packs), mime=XLSX,
                           file_name=f"G-BA_cost_history_{_safe_key(q.strip())}.xlsx",
                           key=f"{key}_dl_history")
    with two:
        if len(ticked):
            selection = {}
            for aid, regimen in zip(ticked["Appraisal"], ticked["Regimen"]):
                selection.setdefault(aid, [])
                if regimen and regimen not in selection[aid]:
                    selection[aid].append(regimen)
            pairs = tuple((aid, tuple(names)) for aid, names in selection.items())
            st.download_button(f"📥 Model inputs for {len(ticked)} ticked row"
                               f"{'s' if len(ticked) != 1 else ''} (Excel)",
                               data=_workbook_bytes(pairs, _stamp()), mime=XLSX,
                               file_name=f"G-BA_model_inputs_{_safe_key(q.strip())}.xlsx",
                               key=f"{key}_dl_inputs")
        else:
            st.caption("Tick rows under Inputs to export their packs, dosing, preparation and "
                       "services as model inputs.")


def render(agency, appraisal_id, expanded=False):
    """The full cost evidence of one G-BA record. Draws nothing, and returns
    False, for another agency or a record not coded in full."""
    if agency != "G-BA" or st is None:
        return False
    a = appraisal(appraisal_id)
    if not a or not (a.get("annual") or a.get("populations")):
        return False
    api = a.get("_source") == "api"
    title = ("💶 Cost evidence — read from the resolution" if api
             else "💶 Cost evidence — coded in full from the resolution")
    safe = _safe_key(appraisal_id)
    rows = headline_rows(a)
    verdict = verdict_index(a, rows) if rows else None
    labels = [headline_label(r, i == verdict) for i, r in enumerate(rows)]
    hkey = f"gbcp_head_{safe}"
    if hkey in st.session_state and st.session_state[hkey] not in labels:
        del st.session_state[hkey]
    index = (labels.index(st.session_state[hkey]) if hkey in st.session_state
             else verdict if verdict is not None else 0)
    head = rows[index] if rows else None
    lead = headline_text(head) if head else None
    if lead:
        short = lead if len(lead) <= 70 else lead[:68].rstrip() + "…"
        title += f" · {short}"
    with st.expander(title, expanded=expanded):
        if len(rows) > 1:
            st.selectbox("Headline comparison", labels, key=hkey,
                         **({} if hkey in st.session_state else {"index": index}),
                         help="The comparison in the title. It starts on the comparator the "
                              "benefit verdict names, for the first patient group that names one.")
        st.markdown(_CSS + '<div class="gbcp">' + _chips(a) + groups_html(a) + annual_html(a)
                    + differences_html(a, marked=head) + "</div>", unsafe_allow_html=True)
        tabs = [(label, key, cols) for label, key, cols in DETAIL_TABS if _confirmed(a.get(key))]
        if tabs:
            names = [f"{label} ({len(_confirmed(a[key]))})" for label, key, _cols in tabs]
            for tab, (_label, key, cols) in zip(st.tabs(names), tabs):
                with tab:
                    frame = _frame(a, a[key], cols)
                    st.dataframe(frame, hide_index=True, width="stretch",
                                 height=int(min(420, 38 + 35 * max(len(frame), 1))),
                                 column_config=_column_config())
        apart = _unconfirmed(a)
        if apart:
            with st.expander(f"\U0001F7E0 {len(apart)} row(s) not confirmed on their page — "
                             "check before use"):
                st.dataframe(pd.DataFrame([{
                    "What": key, "Group": r.get("group"), "Arm": r.get("arm"),
                    "Label": " · ".join(str(r.get(f) or "") for f in
                                        ("option", "item", "product", "treatment", "drug",
                                         "service", "population") if r.get(f))[:120],
                    "Figures": span(r.get("low"), r.get("high")) or eur(r.get("after")),
                    "As printed": r.get("quote") or "", "Page": page_url(a, r)} for key, r in apart]),
                    hide_index=True, width="stretch", column_config=_column_config())
        render_model_inputs(a, head, safe)
        if api:
            q = a.get("quality") or {}
            sums = (f" {q.get('arithmetic_checked', 0) - q.get('arithmetic_failed', 0)} of "
                    f"{q.get('arithmetic_checked')} sums add up (totals and their components, "
                    "prices after rebates, preparation fees)." if q.get("arithmetic_checked") else "")
            st.caption(f"Read from the resolution with the Claude API ({a.get('model') or 'Claude'}"
                       f"{', ' + str(a.get('extracted'))[:10] if a.get('extracted') else ''}). Every "
                       f"figure was checked against the text of its page.{sums} Cost differences are "
                       "calculated by the platform from the annual lines. Page links open the PDF "
                       "at the page cited.")
        else:
            st.caption("Coded by hand from the resolution and checked line by line. Prices are "
                       "those of the resolution's date, without inflation adjustment or inferred "
                       "rebates. Use a regimen's total or its components, never both. Page links "
                       "open the PDF at the page cited.")
    return True


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--export":
        n, k = export(sys.argv[2])
        print(f"{n} G-BA appraisals, {k:,} rows -> {DATA_FILE}")
    else:
        raise SystemExit(__doc__)
