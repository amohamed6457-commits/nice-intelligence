"""
The economic opinion behind a HAS record (the CEESP's avis d'efficience or
avis économique) as structured evidence, with a page reference for every
figure.

Read from two files, both optional:

    has_econ_handcoded.json    opinions coded by hand and checked page by page
                               (python score_has_econ.py --export <workbook>)
    has_econ_platform.json.gz  opinions read from the PDF with the Claude API by
                               extract_has_econ.py that passed every check: each
                               figure was checked against the text of its page.
                               Opinions that did not pass are never in this file.

An opinion in both is shown from the hand coding. A record whose opinion is
in neither keeps the economic findings it always had, and nothing here draws.

Each figure is graded on what could be checked, as in the PICO panel:

    🟢  the figure and its wording were found on the cited page, or it was
        coded by hand from that page
    🟡  the figures are on the page but the wording was not confirmed, or the
        page is a scan read from its image
    🟠  a figure is not on the cited page. Kept out of the tables and listed
        apart, to check before use.

    has_econ_panel.render("HAS", appraisal_id)       True if anything was drawn
    has_econ_panel.headline(appraisal_id)            the base-case ICER, one line
    has_econ_panel.selection_table(ids, names)       one row per base-case ICER
"""

import gzip
import html as _html
import json
import os
import re

import pandas as pd
import streamlit as st

import has_econ_schema as S

ECON_BUILD = "2026-12-16d"     # app3 warns when a deploy is behind this
HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = (("has_econ_handcoded.json", "hand"),
           ("has_econ_platform.json.gz", "api"),
           ("has_econ_platform.json", "api"))

VERIFIED, LOCATED, REVIEW = "verified", "located", "review"
ICON = {VERIFIED: "\U0001F7E2", LOCATED: "\U0001F7E1", REVIEW: "\U0001F7E0"}
CHECKS = {
    "Hand-coded": (VERIFIED, "Coded by hand from the cited page"),
    "Verified": (VERIFIED, "Figures and wording found on the cited page"),
    "Verified (page corrected)": (VERIFIED, "Found on the page next to the one cited; "
                                            "the page has been corrected"),
    "Figures verified, wording not found": (LOCATED, "Figures found on the cited page; "
                                                     "the wording was not confirmed"),
    "Scanned page — checked visually": (LOCATED, "Scanned page, read from its image; "
                                                 "not checked automatically"),
    "Wording found, check figures": (REVIEW, "Wording found, but a figure is not on the "
                                             "cited page"),
    "Not found on page": (REVIEW, "Not confirmed on the cited page"),
}
GRADE_HELP = ("🟢 found on the cited page, or coded by hand from it · 🟡 figures on the "
              "page but the wording not confirmed, or a scanned page · 🟠 not confirmed "
              "(listed apart, below the tables)")

TABS = (("Results", ("model_result", "cost_by_arm")),
        ("Prices and costs", ("pack_price", "annual_cost", "treatment_input",
                              "dispensing_fee", "care_cost")),
        ("Uncertainty", ("scenario", "probability", "cost_range")),
        ("Budget impact", ("budget_impact",)),
        ("CEESP concerns", ("pricing_review",)))

NOTES = {
    "model_result": "Use: Conclusion is the analysis the CEESP retains; Supporting covers "
                    "subgroups and other comparators; Rejected, LY only and No conclusion "
                    "are as the CEESP judged them; HAS scenario is the HAS's own reanalysis.",
    "cost_by_arm": "Per patient over the model horizon. Δ is A minus B, only where printed.",
    "pack_price": "HT excludes tax and TTC includes it; 'with fees' adds dispensing fees as "
                  "the opinion shows them. Masked: blacked out in the published opinion. "
                  "Bundled: paid within the hospital tariff.",
    "scenario": "Price change as a share of the claimed price (−50% = price halved).",
    "cost_range": "Deterministic sensitivity analysis on cost inputs.",
}
USE_ORDER = ["Conclusion", "Supporting", "LY only", "HAS scenario", "No conclusion", "Rejected"]
RESERVATION_CLASS = {"none": "ok", "minor": "ok", "important": "warn", "major": "bad"}

# Summary fields the API reads less reliably than the hand coding (pilot of 30
# opinions, 16 Dec: "ICER interpretable" agreed 27%, perspective 83%; the rest
# 90–100%). They are shown for hand-coded opinions only; the base-case ICERs
# themselves are shown either way, each checked against its page.
API_HIDDEN_FIELDS = {"icer_interpretable", "perspective"}

_CSS = """
<style>
.hece{margin:2px 0 8px}
.hece-chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.hece-chip{font-size:.78rem;line-height:1.5;padding:1px 9px;border-radius:999px;
  border:1px solid rgba(128,128,128,.35);white-space:nowrap}
.hece-ok{border-color:rgba(46,160,67,.65);background:rgba(46,160,67,.13)}
.hece-warn{border-color:rgba(230,150,0,.75);background:rgba(230,150,0,.15)}
.hece-bad{border-color:rgba(225,60,60,.75);background:rgba(225,60,60,.14)}
.hece-t{width:100%;border-collapse:collapse;font-size:.9rem;margin:0 0 4px;
  border:none!important}
.hece-t tr{border:none!important;background:transparent!important}
.hece-t td{padding:5px 8px;border:none!important;
  border-bottom:1px solid rgba(128,128,128,.16)!important;vertical-align:top;line-height:1.35}
.hece-sec td{padding:10px 8px 4px;font-size:.7rem;font-weight:600;letter-spacing:.07em;
  text-transform:uppercase;opacity:.6;border-bottom:none!important}
.hece-who{width:52%}
.hece-sub{display:block;font-size:.8rem;opacity:.68}
.hece-icer{text-align:right;white-space:nowrap;font-weight:600;
  font-variant-numeric:tabular-nums}
.hece-range{white-space:nowrap;font-size:.82rem;opacity:.72;text-align:right;
  font-variant-numeric:tabular-nums}
.hece-pg{white-space:nowrap;text-align:right;font-size:.82rem}
.hece-pg a{text-decoration:none}
.hece-note{font-size:.84rem;opacity:.8;margin:6px 2px 0}
</style>
"""


# ── the data ─────────────────────────────────────────────────────────────────

def _path(name):
    for base in (os.getcwd(), HERE):
        path = os.path.join(base, name)
        if os.path.exists(path):
            return path
    return None


def _stamp():
    """The files to read, with their modification times, so a new extraction
    is picked up on the next run without a reboot."""
    found, have_api = [], False
    for name, source in SOURCES:
        if source == "api" and have_api:
            continue
        path = _path(name)
        if path:
            found.append((path, os.path.getmtime(path), source))
            have_api = have_api or source == "api"
    return tuple(found)


@st.cache_resource(show_spinner=False, max_entries=3)
def _load(stamp):
    out = {}
    for path, _mtime, source in stamp:
        try:
            opener = gzip.open if path.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, EOFError):
            continue
        listed = data.get("opinions") if isinstance(data, dict) else None
        for op in listed or []:
            if not isinstance(op, dict):
                continue
            key = str(op.get("appraisal_id") or "").strip()
            if not key or key in out:
                continue
            records = [r for r in op.get("records") or []
                       if isinstance(r, dict) and r.get("type") in S.BY_TYPE]
            out[key] = {**op, "records": records, "_source": source,
                        "_model": op.get("model") or data.get("model")}
    return out


def opinions():
    try:
        return _load(_stamp())
    except Exception:
        return {}


def opinion(appraisal_id):
    return opinions().get(str(appraisal_id or "").strip())


def appraisal_ids():
    """Every HAS record with a structured opinion: for the Explorer's filter."""
    return frozenset(opinions())


_ICER_IDS = {}


def ids_with_icer():
    """HAS records whose CEESP conclusion gives at least one base-case ICER
    confirmed on its page: the Explorer's cost-effectiveness choice."""
    ops = opinions()
    if id(ops) not in _ICER_IDS:
        _ICER_IDS.clear()
        _ICER_IDS[id(ops)] = frozenset(
            aid for aid, op in ops.items()
            if any(_num(r.get("icer")) is not None for r in _split(op)[1]))
    return _ICER_IDS[id(ops)]


def coverage():
    ops = opinions().values()
    return {"opinions": len(ops),
            "hand": sum(o["_source"] == "hand" for o in ops),
            "api": sum(o["_source"] == "api" for o in ops),
            "records": sum(len(o["records"]) for o in ops)}


# ── formatting ───────────────────────────────────────────────────────────────

def _num(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if value != value else float(value)
    return S.to_number(value)


def eur(value, digits=None):
    """'€2,960.50', '€574,390', '−€1,234.56'; '' when there is no number."""
    f = _num(value)
    if f is None:
        return ""
    if digits is None:
        whole = abs(f - round(f)) < 0.005
        digits = 0 if (abs(f) >= 1000 and whole) or abs(f) >= 100_000 else 2
    return ("−" if f < 0 else "") + f"€{abs(f):,.{digits}f}"


def plain(value, digits=3):
    f = _num(value)
    if f is None:
        return ""
    text = f"{f:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace("-", "−")


def pct(value, signed=False):
    """Fractions (0.8, -0.1) as percentages; a value above 1 is read as a
    percentage already."""
    f = _num(value)
    if f is None:
        return ""
    if abs(f) <= 1.0:
        f *= 100
    text = plain(f, 1) + "%"
    return ("+" + text) if signed and f > 0 else text


def _unit(outcome):
    text = str(outcome or "").strip()
    return {"QALY": "QALY", "Life-year": "LY", "": "QALY"}.get(text, "")


def icer_text(value, outcome="QALY"):
    money = eur(value, 0)
    unit = _unit(outcome)
    return f"{money}/{unit}" if money and unit else money


def fmt(rec, name, kind):
    """One field of a record as the panel prints it."""
    value = rec.get(name)
    rtype = rec.get("type")
    if kind == "eur":
        return eur(value)
    if kind == "number":
        if (rtype, name) == ("probability", "probability"):
            return pct(value)
        if (rtype, name) == ("scenario", "price_change"):
            return pct(value, signed=True)
        if (rtype, name) == ("scenario", "result"):
            unit = str(rec.get("result_unit") or "")
            if unit in ("€/QALY", "€/LY"):
                return eur(value, 0) + unit[1:] if _num(value) is not None else ""
            if unit == "€ budget":
                return eur(value)
            if unit.startswith("%"):
                return pct(value, signed=True)
            return plain(value)
        if name == "discount_rate":
            return plain(value, 2) + "%" if _num(value) is not None else ""
        if name == "base_case_icers":
            return plain(value, 0)
        return plain(value)
    return "" if value is None else str(value).strip()


def _label(column):
    """A workbook column name without its coding hints: 'Population (as
    written, short)' -> 'Population'. Units in brackets stay: 'HT (€)'."""
    text = re.sub(r"\s*\((?![^)]*€)[^)]*\)", "", str(column)).strip()
    return text or str(column)


def page_url(url, page):
    u = str(url or "").strip()
    if not u:
        return None
    try:
        n = int(page)
    except (TypeError, ValueError):
        return u
    if n < 1:
        return u
    return f"{u}&page={n}" if "#" in u else f"{u}#page={n}"


def _md(text):
    """Text from a document, safe inside st.markdown."""
    return (str(text or "").replace("\\", "\\\\").replace("$", "\\$")
            .replace("[", "\\[").replace("]", "\\]").replace("*", "\\*"))


def _esc(text):
    return _html.escape(str(text or ""), quote=True)


def grade(rec):
    return CHECKS.get(str(rec.get("check") or ""), (LOCATED, "Not checked"))


def _order(rec):
    use = rec.get("use")
    rank = USE_ORDER.index(use) if use in USE_ORDER else len(USE_ORDER)
    page = rec.get("page")
    return (rank, page if isinstance(page, int) else 10_000, str(rec.get("table") or ""))


# ── the pieces ───────────────────────────────────────────────────────────────

def _repeat_key(rec):
    """Records with the same type, labels and figures say the same thing (a
    table from the summary again in the annex): shown once."""
    figures = tuple(sorted(round(f, 2) for f in (
        _num(rec.get(name)) for name in S.numeric_fields(rec["type"])) if f is not None))
    words = " ".join(str(rec.get(f) or "") for f in S.MATCH_LABELS.get(rec["type"], []))
    if not figures and rec["type"] == "pricing_review":
        words += " " + str(rec.get("finding") or "")[:120]
    return rec["type"], figures, S.fold(re.sub(r"\s+", " ", words)).strip()


def _split(op):
    """(opinion record or None, ICERs, other records by type, unconfirmed).
    A record repeating an earlier one is dropped, the better-checked copy kept."""
    head, icers, by_type, unconfirmed = None, [], {}, []
    rank = {VERIFIED: 0, LOCATED: 1, REVIEW: 2}
    ordered = sorted(op["records"], key=lambda r: (rank[grade(r)[0]], _order(r)))
    seen = set()
    for rec in ordered:
        rtype = rec["type"]
        if rtype == "opinion":
            head = head or rec
            continue
        key = _repeat_key(rec)
        if key in seen:
            continue
        seen.add(key)
        if grade(rec)[0] == REVIEW:
            unconfirmed.append(rec)
            continue
        if rtype == "icer":
            icers.append(rec)
        else:
            by_type.setdefault(rtype, []).append(rec)
    icers.sort(key=_order)
    return head, icers, by_type, unconfirmed


def _date_text(value):
    try:
        when = pd.Timestamp(str(value or "")[:10])
    except (TypeError, ValueError):
        return ""
    return "" if pd.isna(when) else f"{when.day} {when:%B %Y}"


def _chips(head, when="", source="hand"):
    if not head:
        return ""
    if source == "api":
        head = {k: v for k, v in head.items() if k not in API_HIDDEN_FIELDS}
    chips = []

    def add(text, cls=""):
        if text:
            chips.append(f'<span class="hece-chip{" hece-" + cls if cls else ""}">'
                         f"{_esc(text)}</span>")

    kind = str(head.get("opinion_type") or "").strip()
    dated = _date_text(when)
    add(f"{kind} · {dated}" if kind and dated else (kind or (f"Opinion of {dated}" if dated else "")))
    level = str(head.get("reservation_level") or "").strip()
    if level and level != "Not stated":
        add("No methodological reservation" if level == "None"
            else f"{level} methodological reservation", RESERVATION_CLASS.get(level.lower(), ""))
    usable = str(head.get("icer_interpretable") or "").strip()
    if usable == "Yes":
        add("ICER interpretable", "ok")
    elif usable == "No":
        add("ICER not interpretable", "bad")
    price = str(head.get("price_used") or "").strip()
    if price and price != "Not stated":
        add(price)
    model = str(head.get("model_type") or "").strip()
    if model and model != "Not stated":
        add(model if model == "Other" else f"{model} model")
    horizon = str(head.get("time_horizon") or "").strip()
    if horizon:
        number = _num(horizon)
        add(f"{plain(number, 1)}-year horizon" if number is not None and re.fullmatch(
            r"[\d.,\s]+", horizon) else f"{horizon} horizon")
    perspective = str(head.get("perspective") or "").strip()
    if perspective and perspective not in ("Not stated", "Other"):
        add(f"{perspective} perspective")
    if _num(head.get("discount_rate")) is not None:
        add(f"{plain(head.get('discount_rate'), 2)}% discount rate")
    return f'<div class="hece-chips">{"".join(chips)}</div>' if chips else ""


def _icer_rows(icers, url):
    rows = []
    ranged = any(eur(r.get("range_lower")) or eur(r.get("range_upper")) for r in icers)
    for rec in icers:
        g, why = grade(rec)
        who = _esc(rec.get("population") or "Base case")
        vs = rec.get("comparator")
        sub = f'<span class="hece-sub">vs {_esc(vs)}</span>' if vs else ""
        value = icer_text(rec.get("icer"), rec.get("outcome_unit")) or "Not reported"
        low, high = eur(rec.get("range_lower"), 0), eur(rec.get("range_upper"), 0)
        span = f"{low} – {high}" if low and high else (low or high)
        page = rec.get("page")
        link = page_url(url, page)
        pg = (f'<a href="{_esc(link)}" target="_blank" rel="noopener">p. {int(page)}</a>'
              if page and link else (f"p. {page}" if page else ""))
        spread = (f'<td class="hece-range" title="Range stated in the conclusion">'
                  f"{_esc(span)}</td>") if ranged else ""
        rows.append(f'<tr><td class="hece-who">{who}{sub}</td>'
                    f'<td class="hece-icer">{_esc(value)}</td>{spread}'
                    f'<td class="hece-pg" title="{_esc(why)}">{pg} {ICON[g]}</td></tr>')
    return rows


def summary_html(op):
    head, icers, _by_type, _unconfirmed = _split(op)
    parts = [_CSS, '<div class="hece">', _chips(head, op.get("opinion_date"), op.get("_source"))]
    if head and op.get("_source") == "api" and head.get("check") in CHECKS:
        g, why = grade(head)
        page = head.get("page")
        link = page_url(op.get("url"), page) if page else None
        where = (f'<a href="{_esc(link)}" target="_blank" rel="noopener">p. {int(page)}</a>'
                 if link else "the opinion")
        say = ("Summary read from " + where if g != REVIEW else
               f"The wording behind this summary was not found on {where}: check before use")
        parts.append(f'<div class="hece-note" title="{_esc(why)}">{ICON[g]} {say}</div>')
    rows = _icer_rows(icers, op.get("url"))
    if rows:
        parts.append('<table class="hece-t"><tr class="hece-sec"><td colspan="4">'
                     "Base-case ICERs in the CEESP conclusion</td></tr>"
                     + "".join(rows) + "</table>")
    elif head and op.get("_source") == "hand" and str(head.get("icer_interpretable") or "") == "No":
        parts.append('<div class="hece-note">The CEESP did not retain an interpretable '
                     "base-case ICER.</div>")
    note = str((head or {}).get("notes") or "").strip()
    if note:
        parts.append(f'<div class="hece-note">{_esc(note)}</div>')
    parts.append("</div>")
    return "".join(parts)


def _frame(records, url, rtype):
    spec = S.BY_TYPE[rtype]
    rows = []
    for rec in sorted(records, key=_order):
        g, _why = grade(rec)
        row = {"✓": ICON[g]}
        for name, column, kind, _values, _note in spec["fields"]:
            row[_label(column)] = fmt(rec, name, kind)
        row["Page"] = page_url(url, rec.get("page")) if rec.get("page") else None
        row["Table"] = str(rec.get("table") or "")
        row["As printed"] = str(rec.get("quote") or "")
        rows.append(row)
    frame = pd.DataFrame(rows)
    keep = [c for c in frame.columns
            if c == "✓" or frame[c].map(lambda v: bool(str(v or "").strip())).any()]
    if rtype == "scenario" and all(str(r.get("result_unit") or "") in ("€/QALY", "€/LY", "")
                                   for r in records):
        keep = [c for c in keep if c != "Result unit"]   # the result already says it
    return frame[keep]


def _column_config():
    return {
        "✓": st.column_config.TextColumn("✓", width="small", help=GRADE_HELP),
        "Page": st.column_config.LinkColumn("Page ↗", display_text=r"page=(\d+)$",
                                            width="small",
                                            help="Opens the HAS PDF at this page"),
        "Table": st.column_config.TextColumn("Table", width="small"),
        "As printed": st.column_config.TextColumn("As printed (French)", width="large"),
    }


def _height(n):
    return int(min(420, 38 + 35 * max(n, 1)))


def _concerns(records, url):
    for rec in sorted(records, key=_order):
        g, why = grade(rec)
        page = rec.get("page")
        link = page_url(url, page) if page else None
        where = f"[p. {int(page)}]({link})" if link else (f"p. {page}" if page else "")
        head = " · ".join(x for x in (f"**{_md(rec.get('issue') or 'Observation')}**",
                                      _md(rec.get("source_type") or ""), where) if x)
        body = _md(rec.get("finding") or "")
        implication = str(rec.get("implication") or "").strip()
        if implication:
            body += f"  \n*Implication:* {_md(implication)}"
        st.markdown(f"{ICON[g]} {head}  \n{body}")


def _section(rtype, records, url):
    spec = S.BY_TYPE[rtype]
    st.markdown(f"**{spec['title']}** · {len(records)}")
    if NOTES.get(rtype):
        st.caption(NOTES[rtype])
    if rtype == "pricing_review":
        _concerns(records, url)
        return
    frame = _frame(records, url, rtype)
    st.dataframe(frame, hide_index=True, width="stretch", height=_height(len(frame)),
                 column_config=_column_config())


def _unconfirmed_frame(records, url):
    rows = []
    for rec in sorted(records, key=_order):
        spec = S.BY_TYPE[rec["type"]]
        labels = [fmt(rec, f, "text") for f in S.MATCH_LABELS.get(rec["type"], [])]
        if rec["type"] == "icer":
            labels = [str(rec.get("population") or ""), str(rec.get("comparator") or "")]
        figures = [f"{_label(column)} {fmt(rec, name, kind)}"
                   for name, column, kind, _v, _n in spec["fields"]
                   if kind in ("eur", "number") and fmt(rec, name, kind)]
        rows.append({"✓": ICON[REVIEW], "What": spec["title"],
                     "Label": " · ".join(x for x in labels if x),
                     "Figures": "; ".join(figures),
                     "Why": grade(rec)[1],
                     "Page": page_url(url, rec.get("page")) if rec.get("page") else None,
                     "As printed": str(rec.get("quote") or "")})
    return pd.DataFrame(rows)


def _provenance(op, counts):
    pages = op.get("pages")
    scanned = len(op.get("scanned_pages") or [])
    url = op.get("url")
    doc = f"[the HAS opinion]({url})" if url else "the HAS opinion"
    if op["_source"] == "hand":
        text = (f"Coded by hand from {doc} and checked page by page. "
                "Page links open the PDF at the page cited.")
    else:
        when = str(op.get("extracted") or "")[:10]
        model = str(op.get("_model") or "Claude")
        size = (f" ({pages} pages" + (f", {scanned} scanned" if scanned else "") + ")"
                if pages else "")
        text = (f"Read from {doc}{size} with the Claude API ({_md(model)}"
                + (f", {when}" if when else "") + "). Every figure was then checked "
                "against the text of the page it cites: "
                + " · ".join(f"{ICON[g]} {counts.get(g, 0)}" for g in (VERIFIED, LOCATED, REVIEW))
                + ". Page links open the PDF at the page cited.")
    st.caption(text)


# ── public ───────────────────────────────────────────────────────────────────

def headline(appraisal_id):
    """'€574,390/QALY vs standard care (+4 more below)' for the record's
    header line, from the CEESP conclusion. None without structured data or
    without a confirmed base-case ICER."""
    op = opinion(appraisal_id)
    if not op:
        return None
    _head, icers, _by_type, _unconfirmed = _split(op)
    priced = [r for r in icers if _num(r.get("icer")) is not None]
    if not priced:
        return None
    first = priced[0]
    text = icer_text(first.get("icer"), first.get("outcome_unit"))
    if first.get("comparator"):
        text += f" vs {_md(first['comparator'])}"
    if len(priced) > 1:
        text += f" (+{len(priced) - 1} more below)"
    return text


def has_evidence(agency, appraisal_id):
    return agency == "HAS" and opinion(appraisal_id) is not None


def render(agency, appraisal_id, expanded=False):
    """The CEESP opinion of one HAS record. Draws nothing, and returns False,
    for another agency or a record with no structured opinion."""
    if agency != "HAS":
        return False
    op = opinion(appraisal_id)
    if not op or not op["records"]:
        return False
    head, icers, by_type, unconfirmed = _split(op)
    counts = {}
    for rec in op["records"]:
        if rec["type"] != "opinion":
            g = grade(rec)[0]
            counts[g] = counts.get(g, 0) + 1

    title = "💶 Economic evidence — CEESP opinion"
    level = str((head or {}).get("reservation_level") or "")
    bits = []
    priced = [r for r in icers if _num(r.get("icer")) is not None]
    if priced:
        lead = icer_text(priced[0].get("icer"), priced[0].get("outcome_unit"))
        versus = str(priced[0].get("comparator") or "").strip()
        if versus:
            lead += " vs " + _md(versus if len(versus) <= 40 else versus[:38].rstrip() + "…")
        if len(priced) > 1:
            lead += f" (+{len(priced) - 1} more)"
        bits.append(lead)
    if level and level not in ("Not stated", "None"):
        bits.append(f"{level.lower()} reservation")
    if bits:
        title += " · " + " · ".join(bits)

    with st.expander(title, expanded=expanded):
        st.markdown(summary_html(op), unsafe_allow_html=True)
        tabs = [(label, [t for t in types if by_type.get(t)]) for label, types in TABS]
        tabs = [(label, types) for label, types in tabs if types]
        if tabs:
            names = [f"{label} ({sum(len(by_type[t]) for t in types)})" for label, types in tabs]
            for tab, (_label_text, types) in zip(st.tabs(names), tabs):
                with tab:
                    for rtype in types:
                        _section(rtype, by_type[rtype], op.get("url"))
        if unconfirmed:
            with st.expander(f"{ICON[REVIEW]} {len(unconfirmed)} figure(s) not confirmed on "
                             "their page — check before use"):
                frame = _unconfirmed_frame(unconfirmed, op.get("url"))
                st.dataframe(frame, hide_index=True, width="stretch",
                             height=_height(len(frame)), column_config=_column_config())
        _provenance(op, counts)
    return True


def selection_table(appraisal_ids, names=None):
    """One row per base-case ICER (or per opinion without one) for the given
    records, for the Evidence section. Empty when none has structured data."""
    names = names or {}
    rows = []
    for aid in appraisal_ids:
        op = opinion(aid)
        if not op:
            continue
        head, icers, _by_type, _unconfirmed = _split(op)
        head = head or {}
        if op.get("_source") == "api":
            head = {k: v for k, v in head.items() if k not in API_HIDDEN_FIELDS}
        base = {"ID": str(aid), "Drug": names.get(str(aid)) or op.get("medicine") or "",
                "Reservation": str(head.get("reservation_level") or ""),
                "Interpretable": str(head.get("icer_interpretable") or ""),
                "Price used": str(head.get("price_used") or "")}
        if not icers:
            rows.append({**base, "Population": "", "Comparator": "", "ICER (€)": None,
                         "Per": "none retained" if base["Interpretable"] == "No" else "",
                         "✓": "", "Page": None})
        for rec in icers:
            rows.append({**base, "Population": str(rec.get("population") or ""),
                         "Comparator": str(rec.get("comparator") or ""),
                         "ICER (€)": _num(rec.get("icer")),
                         "Per": _unit(rec.get("outcome_unit")) or str(rec.get("outcome_unit") or ""),
                         "✓": ICON[grade(rec)[0]],
                         "Page": page_url(op.get("url"), rec.get("page")) if rec.get("page") else None})
    columns = ["ID", "Drug", "Population", "Comparator", "ICER (€)", "Per", "Reservation",
               "Interpretable", "Price used", "✓", "Page"]
    return pd.DataFrame(rows, columns=columns)


def selection_column_config():
    config = _column_config()
    return {"✓": config["✓"], "Page": config["Page"],
            "ICER (€)": st.column_config.NumberColumn(
                "ICER (€)", format="localized",
                help="Base-case incremental cost-effectiveness ratio in the CEESP conclusion, "
                     "in euros per QALY or life-year (see Per). Click the header to sort.")}
