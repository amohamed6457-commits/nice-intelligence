"""
The cost evidence of a G-BA resolution, coded in full by hand: the patient
groups and their added benefit, the annual therapy costs of every regimen
with its components, the cost difference to each comparator, pack prices and
statutory rebates, dosing and consumption, preparation charges, additional
SHI services, the coder's notes on the pricing, and the register of the
resolutions behind it. Every row links to its page in the resolution.

Read from gba_costs_handcoded.json, which

    python gba_cost_panel.py --export CE_extraction_check_2026-12-14.xlsx

writes from the G-BA sheets of the hand-coding workbook. A record without an
entry keeps the cost table the platform extracts automatically.

    gba_cost_panel.render("G-BA", appraisal_id)     True if anything was drawn
    gba_cost_panel.appraisal_ids()                  for the Explorer's filter
"""

import datetime as dt
import html as _html
import json
import os
import re
import sys

import pandas as pd

try:
    import streamlit as st
except ImportError:          # the export runs without Streamlit
    st = None

COST_BUILD = "2026-12-16a"       # app3 warns when a deploy is behind this
DATA_FILE = "gba_costs_handcoded.json"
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

def _path():
    for base in (os.getcwd(), HERE):
        p = os.path.join(base, DATA_FILE)
        if os.path.exists(p):
            return p
    return None


def _read(path, mtime):
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f) or {}).get("appraisals") or {}
    except (OSError, ValueError):
        return {}


if st is not None:
    _read = st.cache_resource(show_spinner=False, max_entries=2)(_read)


def appraisals():
    path = _path()
    return _read(path, os.path.getmtime(path)) if path else {}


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
          if link and page else "")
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
    pops = a.get("populations") or []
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
              if link and page else "")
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
    lines = [l for l in a.get("annual") or [] if l.get("status") != "Superseded"]
    if not lines:
        return ""
    pops = {}
    for p in a.get("populations") or []:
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


def differences_html(a):
    rows = a.get("differences") or []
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
                   f'{_esc(r.get("comparator"))}')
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
    for r in rows:
        rec = {}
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
                                                width="small", help="Opens the resolution at this page")}


def headline(appraisal_id):
    """'€52,850 a year more than trastuzumab + FEC → docetaxel' style line:
    the first cost difference, else None."""
    a = appraisal(appraisal_id)
    return headline_from(a) if a else None


def headline_from(a):
    for r in a.get("differences") or []:
        d0, d1 = _num(r.get("d_low")), _num(r.get("d_high"))
        if d0 is None and d1 is None:
            continue
        vals = sorted(v for v in (d0, d1) if v is not None)
        word = "more" if vals[0] >= 0 else "less" if vals[-1] <= 0 else None
        sizes = sorted(abs(v) for v in vals)
        if word is None:
            amount, word = f"{eur(vals[0], 0)} to {eur(vals[-1], 0)}", "against"
        elif sizes[-1] - sizes[0] < 0.5:
            amount = eur(sizes[0], 0)
        else:
            amount = f"{eur(sizes[0], 0)}–{eur(sizes[-1], 0)}"
        period = str(r.get("period") or "")
        if period in ("Annual", ""):
            return f"{amount} a year {word}{' than' if word != 'against' else ''} {r.get('comparator')}"
        return (f"{amount} {word}{' than' if word != 'against' else ''} {r.get('comparator')} "
                f"in {period[:1].lower() + period[1:]}")
    return None


def render(agency, appraisal_id, expanded=False):
    """The full cost evidence of one G-BA record. Draws nothing, and returns
    False, for another agency or a record not coded in full."""
    if agency != "G-BA" or st is None:
        return False
    a = appraisal(appraisal_id)
    if not a or not (a.get("annual") or a.get("populations")):
        return False
    title = "💶 Cost evidence — coded in full from the resolution"
    lead = headline(appraisal_id)
    if lead:
        short = lead if len(lead) <= 70 else lead[:68].rstrip() + "…"
        title += f" · {short}"
    with st.expander(title, expanded=expanded):
        st.markdown(_CSS + '<div class="gbcp">' + _chips(a) + groups_html(a) + annual_html(a)
                    + differences_html(a) + "</div>", unsafe_allow_html=True)
        tabs = [(label, key, cols) for label, key, cols in DETAIL_TABS if a.get(key)]
        if tabs:
            names = [f"{label} ({len(a[key])})" for label, key, _cols in tabs]
            for tab, (_label, key, cols) in zip(st.tabs(names), tabs):
                with tab:
                    frame = _frame(a, a[key], cols)
                    st.dataframe(frame, hide_index=True, width="stretch",
                                 height=int(min(420, 38 + 35 * max(len(frame), 1))),
                                 column_config=_column_config())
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
