import json
import os
import re

import pandas as pd

import pico_simulator as sim

PANEL_BUILD = "2026-12-14j"

try:
    import translate_live
except ImportError:
    translate_live = None

try:
    import divergence
except ImportError:
    divergence = None

try:
    import search_limiter
except ImportError:
    search_limiter = None

try:
    import booking
except ImportError:
    booking = None

try:
    import visitor_gate
    _GATE_ERROR = ("" if hasattr(visitor_gate, "feedback_form")
                   else "visitor_gate.py is deployed but has no "
                        "feedback_form, so it is an older copy")
except ImportError as exc:
    visitor_gate = None
    _GATE_ERROR = f"visitor_gate.py could not be imported ({exc})"


def _feedback(st, where, key, title):
    """Never fails quietly: if the form cannot be drawn the panel says so,
    rather than simply omitting it."""
    st.divider()
    if visitor_gate is None or _GATE_ERROR:
        st.caption(f"Feedback form unavailable — {_GATE_ERROR} "
                   f"(panel build {PANEL_BUILD}).")
        return
    try:
        visitor_gate.feedback_form(st, where=where, key=key, title=title)
    except Exception as exc:
        st.caption(f"Feedback form error — {type(exc).__name__}: {exc} "
                   f"(build {PANEL_BUILD}).")

ALLOWED_SIG = "_pico_allowed_sig"
USED_SIGS = "_pico_used_sigs"

CAVEAT = (
    "Assembled from what the agencies have demanded before, not a "
    "prediction of what they will demand. Validated by holding out 60 G-BA "
    "appraisals and predicting from the indication alone: the comparator "
    "G-BA actually set appeared in the top five 77% of the time "
    "(95% CI 65-86%). Half the misses were physician's-discretion "
    "comparators, which precedent cannot anticipate. Every row lists the "
    "appraisals it came from, and every G-BA row opens the resolution PDF "
    "itself. 47% carry a page number, located by matching the wording "
    "against the published passages; the column beside it shows what the "
    "PDF says there, because the database and the document often word the "
    "same comparator differently."
)

GAP_HELP = ("How often G-BA recorded no usable evidence in this category "
            "across the matched appraisals. A high figure is where "
            "real-world or PRO data is most often missing.")


def seed_from(results, query):
    drug = str((query or {}).get("drug") or "").strip()
    condition = str((query or {}).get("condition") or "").strip()
    if not drug and results is not None and len(results):
        for col in ("generic_name", "drug_name"):
            if col in results.columns:
                common = results[col].dropna().astype(str)
                if len(common):
                    drug = sim.molecule(common.iloc[0]) or ""
                    break
    if not condition and results is not None and len(results):
        if "indication" in results.columns:
            texts = results["indication"].dropna().astype(str)
            if len(texts):
                condition = texts.iloc[0][:140]
    return drug, condition


TRACE_HELP = ("Verified passage: the quotation was found on the cited page "
              "(or NICE section) of the linked document and states the "
              "comparator's role. Source located: the document is linked "
              "but the exact passage could not be confirmed in it. Requires "
              "review: the evidence could not be matched to the finding.")


def _verified(source):
    """A citation's page may be shown only once the passage is confirmed
    on it. Sources from a simulator without grading keep their page."""
    trace = (source or {}).get("trace")
    return trace is None or trace == getattr(sim, "VERIFIED", trace)


def _grade(source):
    trace = (source or {}).get("trace")
    if not trace or not hasattr(sim, "trace_label"):
        return ""
    return sim.trace_label(trace)


def _trace_counts(report):
    """How many citations behind the tables reached each level."""
    counts = {}
    for field in ("population", "comparator_gba", "comparator_has",
                  "comparator_nice"):
        for row in report.get(field) or []:
            if row.get("self"):
                continue
            for source in row.get("sources") or []:
                trace = source.get("trace")
                if trace:
                    counts[trace] = counts.get(trace, 0) + 1
    return counts


def _render_trace_legend(st, report):
    counts = _trace_counts(report)
    if not counts or not hasattr(sim, "trace_label"):
        return
    order = [getattr(sim, n) for n in ("VERIFIED", "LOCATED", "REVIEW")]
    tally = " · ".join(f"{sim.trace_label(level)} {counts.get(level, 0)}"
                       for level in order)
    st.caption(f"Citations behind these tables: {tally}. " + TRACE_HELP
               + " Pages are shown and linked only for verified passages; "
                 "otherwise the link opens the original document.")


def _cited(rows, field, label, page_only=False):
    """One row per distinct value, carrying the appraisals it came from and
    a link to the first of them."""
    live = [r for r in rows if not r.get("self")]
    hidden = 0
    if page_only:
        kept = [r for r in live if r.get("page_cited")]
        hidden = len(live) - len(kept)
        live = kept
    if not live:
        return None, 0, hidden
    ids, links, pages, found, grades = [], [], [], [], []
    for r in live:
        sources = r.get("sources") or []
        names = [s["id"] for s in sources if s.get("id")]
        shown = ", ".join(names[:3])
        extra = r.get("appraisals", len(names)) - len(names[:3])
        ids.append(shown + (f" +{extra}" if extra > 0 else ""))
        first = next((s for s in sources if s.get("url")), {})
        links.append(first.get("url", ""))
        pages.append(first.get("page") if _verified(first) else None)
        found.append(first.get("passage", "")
                     or (f"— {first.get('reason')}" if first.get("reason")
                         else ""))
        grades.append(_grade(first))
    frame = pd.DataFrame({
        label: [r[field] for r in live],
        "Times": [r["n"] for r in live],
        "Appraisals": ids,
        "Traceability": grades,
        "Page": pages,
        "On that page": found,
        "Source": links,
    })
    ignored = sum(r["n"] for r in rows if r.get("self"))
    return frame, ignored, hidden


def _with_english(frame):
    """A copy with "In English" beside "On that page", for translating
    while the passage itself stays in the original language."""
    out = frame.copy()
    if "On that page" in out.columns:
        at = list(out.columns).index("On that page") + 1
        out.insert(at, "In English", out["On that page"])
    return out


def _source_config(st, label):
    return {
        label: st.column_config.TextColumn(width="large"),
        "Times": st.column_config.NumberColumn(width="small"),
        "Appraisals": st.column_config.TextColumn(
            width="small", help="The appraisals this came from."),
        "Traceability": st.column_config.TextColumn(
            width="small", help=TRACE_HELP),
        "Page": st.column_config.NumberColumn(
            width="small", format="%d",
            help="The page of the linked document where the quotation was "
                 "confirmed. Blank means it could not be confirmed, and the "
                 "link opens the document at the start."),
        "On that page": st.column_config.TextColumn(
            width="large",
            help="What the PDF says at that page. The database and the PDF "
                 "often word the same comparator differently, so this will "
                 "not always match the text on the left word for word. "
                 "Where there is no page, this says why: 'discretion "
                 "wording' means a physician's-discretion comparator with "
                 "too few distinctive words to locate; 'no passages "
                 "published' means nothing was extracted for that "
                 "appraisal; 'not in extracted passages' means the "
                 "comparator is stated somewhere the extraction did not "
                 "reach, usually the Tragende Grunde."),
        "In English": st.column_config.TextColumn(
            width="large", help="Translation of the passage to its left, "
                                "which stays as the document words it."),
        "Source": st.column_config.LinkColumn(
            "Source", display_text="open",
            help="Opens the source for the first appraisal listed: at the "
                 "cited page when the passage is verified, otherwise the "
                 "document itself."),
    }


AGENCY_FIELDS = {
    "comparator_nice": ("nice", "decision_simple", "Decision", "indication"),
    "comparator_gba": ("gba", "benefit_extent", "Added benefit",
                       "appraised_indication"),
    "comparator_has": ("has", "SMR_rating", "SMR", "indication"),
}


def _lookup(frame, ids):
    """One row per appraisal id, in the order given."""
    if frame is None or "appraisal_id" not in frame.columns:
        return {}
    keyed = frame.copy()
    keyed["_k"] = keyed["appraisal_id"].astype(str).str.strip().str.upper()
    keyed = keyed[keyed["_k"].isin({str(i).strip().upper() for i in ids})]
    return {k: g.iloc[0] for k, g in keyed.groupby("_k")}


DATE_FIELD = {"G-BA": "decision_date", "HAS": "decision_date",
              "NICE": "year_start"}


def _latest_appraisal(report, data, only=None):
    """The newest appraisal among those matched, with its comparator.

    NICE records only a year while the G-BA and HAS record a full date, so a
    NICE appraisal is read as 1 January of its year and can lose to a German
    or French one from the same year. The banner says which date it is
    showing rather than implying the three are directly comparable."""
    best = None
    for agency, field in DATE_FIELD.items():
        if only and agency != only:
            continue
        ids = (report.get("matched_ids") or {}).get(agency) or []
        if not ids:
            continue
        frame = (data or {}).get({"G-BA": "gba", "NICE": "nice",
                                  "HAS": "has"}[agency])
        found = _lookup(frame, ids)
        for aid, record in found.items():
            raw = str(record.get(field, "") or "").strip()
            if not raw or raw.lower() == "nan":
                continue
            stamp = raw if len(raw) >= 8 else f"{raw[:4]}-01-01"
            exact = len(raw) >= 8
            if best is None or stamp > best["stamp"]:
                best = {"agency": agency, "id": aid, "stamp": stamp,
                        "shown": raw[:10], "exact": exact,
                        "record": record}
    if not best:
        return None

    field_for = {"G-BA": "comparator_gba", "NICE": "comparator_nice",
                 "HAS": "comparator_has"}[best["agency"]]
    named, url = [], ""
    for entry in report.get(field_for) or []:
        if entry.get("self"):
            continue
        for source in entry.get("sources") or []:
            if str(source.get("id", "")).strip().upper() == best["id"]:
                text = str(entry.get("comparator", "")).strip()
                # The NICE placeholder is a pointer to the document, not a
                # comparator, and announcing it in a banner states the
                # opposite of what it means.
                if text.lower().startswith("see nice"):
                    continue
                if text and text not in named:
                    named.append(text)
                url = url or str(source.get("url") or "")
    if not named:
        # The panel shows the top rows only, so an appraisal can be matched
        # and still not appear among them. Read its own comparator field
        # rather than reporting that none exists.
        own = {"G-BA": "comparator_therapy", "NICE": "comparator",
               "HAS": "comparator"}[best["agency"]]
        text = " ".join(str(best["record"].get(own, "") or "").split())
        if text and text.lower() not in ("nan", "none") and not \
                text.lower().startswith("see nice"):
            named = [text]
    best["comparators"] = named
    best["url"] = url or str(
        best["record"].get("url" if best["agency"] == "NICE"
                           else "official_source_url", "") or "")
    return best


def _latest_banner(st, report, data):
    """The most recent appraisal each agency matched, one line each.

    One banner across all three answered the wrong question: a reader asks
    "what did Germany last require", not "which of the three published most
    recently". NICE also records only a year, so a single banner was decided
    by which agencies happen to date their decisions precisely."""
    lines = []
    for agency in ("G-BA", "NICE", "HAS"):
        latest = _latest_appraisal(report, data, agency)
        if not latest:
            continue
        record = latest["record"]
        product = " ".join(sim.BOILER.sub(
            "", str(record.get("generic_name", ""))).strip().split())
        when = (latest["shown"] if latest["exact"]
                else f"{latest['shown']} (year only)")
        head = f"**{agency}** — {latest['id']}, {when}"
        if product:
            head += f" · {product}"
        text = "; ".join(latest["comparators"][:4]) if latest["comparators"] \
            else "_no comparator identified in extracted data_"
        if latest["comparators"]:
            text = _banner_english(st, agency, text)
        link = (f"  [open \u2197]({latest['url']})" if latest["url"] else "")
        lines.append(f"{head}  \n{text}{link}")
    if not lines:
        return
    st.info("**Most recent appraisal matched, by agency**\n\n"
            + "\n\n".join(lines))


def _banner_english(st, agency, text):
    """Translate the banner's comparator with the same per-agency switch as
    the tables. It was the one piece of agency wording on the page that the
    language toggle never reached."""
    if not _wants_english(st, agency) or translate_live is None:
        return text
    try:
        mapping = translate_live.translate_many(st, [text], {})
    except Exception:
        return text
    return (mapping or {}).get(text, text)



def _matched_records(st, report, data, agency, key, open_it=False):
    """The appraisals an agency matched, listed even when no comparator
    could be extracted from them.

    A tile reading "HAS appraisals 7" with an empty comparator table reads
    as a bug. The seven records are real and findable; it is the comparator
    extraction that does not reach them, and listing them lets a reader go
    and read the opinions."""
    ids = (report.get("matched_ids") or {}).get(agency) or []
    if not ids:
        return
    frame = (data or {}).get({"G-BA": "gba", "NICE": "nice",
                              "HAS": "has"}[agency])
    found = _lookup(frame, ids)
    indication_col = {"G-BA": "appraised_indication"}.get(agency,
                                                          "indication")
    verdict_col = {"G-BA": "benefit_extent", "NICE": "decision_simple",
                   "HAS": "SMR_rating"}[agency]
    url_col = "url" if agency == "NICE" else "official_source_url"

    def clean(value):
        text = str(value or "").strip()
        if text.lower() in ("nan", "none", "n/a"):
            return ""
        return " ".join(text.split())

    rows = []
    for aid in dict.fromkeys(ids):
        record = found.get(str(aid).strip().upper())
        if record is None:
            rows.append({"Appraisal": aid, "Product": "", "Indication": "",
                         "Verdict": "", "Source": ""})
            continue
        rows.append({
            "Appraisal": aid,
            "Product": clean(sim.BOILER.sub(
                "", str(record.get("generic_name", "")))),
            "Indication": clean(record.get(indication_col, "")),
            "Verdict": clean(record.get(verdict_col, "")),
            "Source": clean(record.get(url_col, "")),
        })
    title = f"The {len(rows)} {agency} appraisal(s) this matched"
    if open_it:
        title += " — no comparator could be extracted from these"
    frame_out = pd.DataFrame(rows)
    note = {}
    mapping = _englished(st, [frame_out], ["Indication"], note, agency)
    if mapping:
        frame_out = translate_live.apply_to(frame_out, ["Indication"],
                                            mapping)
    with st.expander(title, expanded=open_it):
        st.dataframe(
            frame_out, hide_index=True, width="stretch",
            column_config={
                "Source": st.column_config.LinkColumn(
                    "Source", display_text="Open \u2197"),
                "Indication": st.column_config.TextColumn("Indication",
                                                          width="large")})


def _population_detail(st, rows, event, data, page_only):
    """The clicked subgroup in full, with every appraisal that defined it.

    The table truncates a long subgroup, and the clause it truncates -
    "eligible for systemic therapy", "after other systemic therapies
    including ciclosporin" - is exactly what separates one G-BA subgroup
    from the next."""
    try:
        picked = list(event.selection.rows)
    except Exception:
        return
    if not picked:
        return
    live = [r for r in rows if not r.get("self")]
    if page_only:
        live = [r for r in live if r.get("page_cited")]
    at = picked[0]
    if at >= len(live):
        return
    row = live[at]
    st.markdown(f"**Population in full** — {row.get('subgroup', '')}")

    gba = (data or {}).get("gba")
    sources = [s for s in (row.get("sources") or []) if s.get("id")]
    if not sources:
        st.caption("No source documents recorded for that subgroup.")
        return
    ids, seen = [], set()
    for source in sources:
        aid = str(source.get("id")).strip().upper()
        if aid not in seen:
            seen.add(aid)
            ids.append(aid)
    found = _lookup(gba, ids)
    _render_study_design(st, "G-BA", ids, data, f"pop_{at}")
    st.markdown("**Where G-BA defined this population**")
    table = []
    for aid in ids:
        record = found.get(aid)
        source = next((s for s in sources
                       if str(s.get("id")).strip().upper() == aid), {})
        page = source.get("page") if _verified(source) else None
        table.append({
            "Appraisal": aid,
            "Product": " ".join(sim.BOILER.sub(
                "", str(record.get("generic_name", ""))).split())
            if record is not None else "",
            "Indication": str(record.get("appraised_indication", ""))
            if record is not None else "",
            "Added benefit": str(record.get("benefit_extent", ""))
            if record is not None else "",
            "Traceability": _grade(source),
            "Page": f"page {int(page)}" if page else "",
            "Section": str(source.get("section") or ""),
            "Passage": str(source.get("passage") or ""),
            "Source": source.get("url", ""),
        })
    st.dataframe(
        pd.DataFrame(table), hide_index=True, width="stretch",
        column_config={
            "Source": st.column_config.LinkColumn("Source",
                                                  display_text="Open \u2197"),
            "Indication": st.column_config.TextColumn("Indication",
                                                      width="large"),
        })


WHERE_FALLBACK = {
    "agency conclusion (ASMR)": "SMR/ASMR conclusion",
    "clinical (trial section)": "clinical section",
    "designated (zVT)": "zVT section of the resolution",
    "trial": "the trial's control arm, not the committee's choice",
    "committee": "the committee's own conclusion on the comparator",
    "agency (CCP)": "the avis's clinically relevant comparators section",
}

WHY_BLANK = {
    "supporting passage not extracted": "supporting passage not extracted",
    "no passages published": "supporting passage not extracted",
    "discretion wording": "left to the physician, no single passage",
    "not in extracted passages": "not found in the extracted passages",
    "page not verified against its document":
        "page not verified against its document, so not cited",
}


def _where_text(source, detail, basis, agency):
    """Always say something true about where the comparator came from.

    A blank cell reads as "we do not know", when in most cases we do: the
    page where one was located, the section of the document otherwise, and
    the reason when even the section cannot be pinned down."""
    # Either dict may carry it: the panel passes a detail, the batch
    # screener has only the source. Reading one and not the other is how
    # "Cost effectiveness 3.2" became "committee discussion".
    section = detail.get("section") or source.get("section")
    if section:
        return section
    page = source.get("page")
    if page:
        return f"page {int(page)}"
    reason = str(source.get("reason") or "").strip()
    if reason:
        note = WHY_BLANK.get(reason, reason)
        base = WHERE_FALLBACK.get(basis, "")
        return f"{base} — {note}" if base else note
    fallback = WHERE_FALLBACK.get(basis)
    if fallback:
        return fallback
    if agency == "NICE":
        # Name the chapter at least. A bare "committee discussion" sends a
        # reader to a document with no idea which part of it to open.
        chapter = re.search(r"/chapter/(\d+)",
                            str(source.get("url") or ""), re.I)
        return (f"committee discussion, chapter {chapter.group(1)}"
                if chapter else "committee discussion")
    return ""



# ---------------------------------------------------------------------------
# Study design, shown first when a comparator or population row is ticked:
# which trials the agency's decision rests on, their phase and design, then
# the comparator table. Self-contained, so it does not depend on which build
# of batch_screen is deployed.
_STORES = {}


def _store(path):
    """A JSON store, reloaded only when the file changes; {} if absent."""
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _STORES.get(path)
    if not cached or cached[0] != stamp:
        try:
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
        except Exception:
            loaded = {}
        _STORES[path] = (stamp, loaded if isinstance(loaded, dict) else {})
    return _STORES[path][1]


# Upper-case tokens that are not trials: genes, proteins, mutations, scales,
# agencies and abbreviations. TA1079 listed V600E and VEGF beside FRESCO-2.
NOT_A_TRIAL = {
    "VEGF", "VEGFR", "VEGFR2", "EGFR", "HER2", "HER3", "ERBB2", "BRAF",
    "KRAS", "NRAS", "RAS", "ALK", "ROS1", "MET", "RET", "NTRK", "FGFR",
    "FGFR1", "FGFR2", "FGFR3", "PDGFR", "PDGFRA", "KIT", "BRCA", "BRCA1",
    "BRCA2", "PDL1", "PD1", "CTLA4", "CD19", "CD20", "CD30", "CD33", "CD38",
    "BCMA", "TNF", "IL6", "IL17", "IL23", "JAK", "JAK2", "BTK", "BCL2",
    "PARP", "HRD", "MSI", "MSIH", "MMR", "DMMR", "PMMR", "TMB", "HLA",
    "CDK4", "CDK6", "CDK46", "PIK3CA", "AKT", "MTOR", "IDH1", "IDH2",
    "FLT3", "NPM1", "TP53", "ESR1", "EXON", "ECOG", "WHO", "NICE", "NHS",
    "FDA", "EMA", "MHRA", "CDF", "QALY", "ICER", "OS", "PFS", "DFS", "EFS",
    "ORR", "HRQOL", "EQ5D", "EQ5D5L", "EQ5D3L", "QLQC30", "EORTC", "FACT",
    "SF36", "SMR", "ASMR", "GBA", "HAS", "IQWIG", "UK", "US", "EU", "NSCLC",
    "SCLC", "RCC", "HCC", "CRC", "MCRC", "AML", "CLL", "MM", "DLBCL",
    "TNBC", "HIV", "HCV", "HBV", "COPD", "RRMS", "SPMS", "ITC", "NMA",
    "MAIC", "STC", "RWE", "RCT", "BSC", "SACT", "ERG", "EAG", "TA",
    "ITT", "UE", "SUE", "SUES", "AE", "AES", "SAE", "CTCAE", "MEDDRA",
    "PRO", "PROS", "AIS", "ATC", "ZVT", "EPAR", "SGB", "AMNOG", "AM", "RL",
    "MCID", "LOCF", "MMRM", "HR", "KI", "RR", "OR", "SMD", "PT", "SOC"}
MUTATION = re.compile(r"^[A-Z]\d{2,4}[A-Z]?$")
# Stems that stay non-trials with a number on: HIV-1, IL-17, CYP3A4,
# SGLT2, CD20, NYHA III.
NOT_A_TRIAL_STEM = {"HIV", "HCV", "HBV", "IL", "CYP", "CYPA", "GLP",
                    "SGLT", "DPP", "COVID", "SARSCOV", "CD", "CDK", "FGFR",
                    "HER", "IDH", "BRCA", "JAK", "PDL", "PD", "CTLA", "EQ",
                    "SF", "HADS", "NYHA", "GOLD", "CKD", "KPS", "ISS",
                    "RISS", "IPSS", "TNM", "VEGFR", "FLT", "FVIII", "FIX"}


def clean_trials(names):
    """Trial names once each, without genes, mutations or abbreviations."""
    out, seen = [], set()
    for name in names or []:
        text = " ".join(str(name or "").split()).strip(" ,.;:")
        flat = re.sub(r"[^A-Z0-9]", "", text.upper())
        stems = {re.sub(r"\d+[A-Z]?\d*$", "", flat),
                 re.sub(r"(?:IV|I{1,3})$", "", flat)}
        if len(flat) < 3 or flat.isdigit() or flat in NOT_A_TRIAL \
                or MUTATION.match(flat) or stems & NOT_A_TRIAL_STEM \
                or flat in seen:
            continue
        seen.add(flat)
        out.append(text)
    return out


# G-BA's decision text names its studies - "die Studie KOMET", "die
# Zulassungsstudien CLARITY und CLARITY EXTENSION" - and states their
# phase and design in German. Read deterministically; nothing is inferred.
_GBA_STUDY = re.compile(
    r"\b(?:Zulassungsstudie|Hauptstudie|Studie|Teilstudie|Extensionsstudie)"
    r"n?\s+((?:[A-Z][A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)*(?:\s+(?:IV|I{1,3})\b)?)"
    r"(?:\s+(?:und|sowie|bzw\.?|oder)\s+[A-Z][A-Za-z0-9]*"
    r"(?:[-/][A-Za-z0-9]+)*(?:\s+(?:IV|I{1,3})\b)?|\s+[A-Z]{3,}\b|"
    r",\s*[A-Z][A-Z0-9]+(?:[-/][A-Za-z0-9]+)*(?:\s+(?:IV|I{1,3})\b)?)*)")
_NAMED_TRIAL = re.compile(r"\b[A-Z][A-Z0-9]{2,}(?:-[A-Z0-9]+)*-\d{1,4}[a-z]?\b")
_PHASE = re.compile(r"\bphase[- ]?(iv|iii|ii|i|[1-4])(?:\s*[/-]\s*(iii|ii|i|[1-4]))?"
                    r"(?![a-z])")
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}
_DESIGN_WORDS = [
    ("Non-randomised", r"nicht[- ]randomisiert|non[- ]randomi[sz]ed|"
                       r"non randomisee"),
    ("Randomised", r"(?<!nicht )(?<!nicht-)randomisiert|(?<!non-)(?<!non )"
                   r"randomi[sz]ed|(?<!non )randomisee"),
    ("Double-blind", r"doppelblind|double[- ]blind|double aveugle"),
    ("Open-label", r"open[- ]label|unverblindet|offene[nr]? (?:\w+ )?studie|"
                   r"ouverte"),
    ("Placebo-controlled", r"placebo[- ]?kontrolliert|placebo[- ]controlled|"
                           r"contre placebo|versus placebo"),
    ("Active-controlled", r"aktiv[- ]?kontrolliert|active[- ]controlled"),
    ("Single-arm", r"einarmig|single[- ]arm|bras unique"),
    ("Indirect comparison", r"indirekte[nr]? vergleich|indirect comparison|"
                            r"comparaison indirecte"),
    ("Registry", r"registerdaten|registerstudie|registry|registre"),
    ("Observational", r"beobachtungsstudie|nicht[- ]interventionell|"
                      r"observational|observationnelle"),
]


def _gba_design(rows):
    """Trials, phases and design words from G-BA's decision text."""
    cols = ["committee_reasoning", "benefit_conclusion", "mortality",
            "morbidity", "quality_of_life", "adverse_events"]
    text = " ".join(str(v) for c in cols if c in rows.columns
                    for v in rows[c].dropna().astype(str))
    if not text.strip():
        return None
    names = []
    for match in _GBA_STUDY.finditer(text):
        for part in re.split(r"\s+(?:und|sowie|bzw\.?|oder)\s+|,\s*|/",
                             match.group(1)):
            part = part.strip()
            # A study name is written in capitals or carries a digit;
            # "Studie Die" or "Studie Patienten" is ordinary German.
            if sum(c.isupper() or c.isdigit() for c in part) >= 3:
                names.append(part)
    names += _NAMED_TRIAL.findall(text)
    folded = sim._fold(text)
    phases = []
    for match in _PHASE.finditer(folded):
        first = _ROMAN.get(match.group(1), match.group(1))
        second = _ROMAN.get(match.group(2) or "", match.group(2) or "")
        label = f"Phase {first}" + (f"/{second}" if second else "")
        if label not in phases:
            phases.append(label)
    design = [label for label, pattern in _DESIGN_WORDS
              if re.search(pattern, folded)]
    return {"trials": clean_trials(names), "phases": phases,
            "design": design, "patients": None,
            "from": "G-BA decision text"}


def _design_for(agency, aid, data):
    """{'trials', 'phases', 'design', 'patients', 'from'} or None."""
    key = re.sub(r"[^A-Za-z0-9]+", "", str(aid or "")).upper()
    if agency == "NICE":
        found = _store("nice_endpoints.json").get(key)
        if not found:
            return None
        return {"trials": clean_trials(found.get("trials")),
                "phases": list(found.get("phases") or []),
                "design": list(found.get("study_design") or []),
                "patients": None, "from": "NICE committee discussion"}
    if agency == "HAS":
        found = _store("has_design.json").get(key)
        if not found:
            return None
        return {"trials": clean_trials(found.get("trials")),
                "phases": list(found.get("phases") or []),
                "design": list(found.get("study_design") or []),
                "patients": found.get("patients_enrolled"),
                "from": "HAS avis"}
    frame = (data or {}).get("gba")
    if frame is None or "appraisal_id" not in frame.columns:
        return None
    rows = frame[frame["appraisal_id"].astype(str).str.strip().str.upper()
                 == str(aid).strip().upper()]
    return _gba_design(rows) if len(rows) else None


# What the agency itself said about the design and its weaknesses, quoted
# word for word from its own text. Sentences are classed by their wording
# alone; nothing is paraphrased or inferred.
_DESIGN_CUE = re.compile(
    r"randomisiert|randomi[sz]ed|randomise|doppelblind|double[- ]blind|"
    r"double aveugle|\bphase[- ]?(?:iv|iii|ii|i|[1-4])\b|einarmig|"
    r"single[- ]arm|bras unique|open[- ]label|en ouvert|"
    r"placebo[- ]?kontrolliert|placebo[- ]controlled|contre placebo|"
    r"kontrollierte[nr]? studie|controlled trial|zulassungsstudie|pivotal|"
    r"multizentrisch|multicent|etude (?:comparative|de phase)|"
    r"(?:trial|study|studie|etude) (?:was|is|ist|war|est)\b")
_LIMIT_CUE = re.compile(
    # German
    r"limitation|unsicherheit|\bunsicher|verzerrungspotenzial|aussagekraft|"
    r"ungeeignet|nicht verwertbar|nicht bewertbar|keine (?:geeigneten|"
    r"verwertbaren|bewertbaren) daten|nicht umgesetzt|unverblindet|"
    r"ubertragbarkeit|unreif|behandlungswechsel|nicht ausreichend|"
    r"methodische[nr]? (?:mangel|schwach|einschrank)|geringe[nr]? "
    r"(?:fallzahl|patientenzahl|anzahl)|kurze[nr]? (?:beobachtungs|studien)"
    r"dauer|nicht (?:geeignet|aussagekraftig) .{0,40}(?:studie|daten|"
    r"vergleich)|(?:studie|daten|vergleich).{0,60}nicht geeignet|"
    # French
    r"\blimites?\b(?!\s+(?:superieure|inferieure))|incertitude|"
    r"faible effectif|etude (?:ouverte|en ouvert)|"
    r"absence de (?:comparaison|donnees? comparative|demonstration)|"
    r"non comparative|\bbiais|immature|transposabilite|reserves?\b|"
    # English
    r"\buncertain|immature|small (?:number|sample|trial|study)|"
    r"single[- ]arm|open[- ]label|generalis|\bbias|crossover|cross-over|"
    r"indirect comparison|not robust|confound|exploratory|post hoc|"
    r"short follow[- ]up|limitations?\b|not randomi[sz]ed")


def _sentences(text):
    """Sentences of an agency's text, as written. G-BA's database text runs
    sentences together ("Fruquintinib.Das hier ..."), so a full stop
    followed directly by a capital also ends one."""
    body = str(text or "")
    # Abbreviations keep their full stop out of the way of the splitter:
    # "CLARITY (Cladribin vs. Placebo)" is one sentence, not two.
    body = re.sub(r"\b(vs|bzw|ggf|ca|inkl|evtl|bspw|Nr|Abs|etc|cf|ie|eg|"
                  r"resp|approx|p|n)\.(?=\s)", "\\1\u2024", body)
    body = re.sub(r"\b([a-zA-Z])\.([a-zA-Z])\.", "\\1\u2024\\2\u2024", body)
    body = re.sub(r"(?<=[a-zäöüßéèàç0-9)\]])\.(?=[A-ZÄÖÜÉÈ„])", ". ", body)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜÉÈÀ„\"(])|\n+|"
                     r"\s+[-–•]\s+(?=\w)", body)
    out = []
    for part in parts:
        part = " ".join(part.replace("\u2024", ".").split()).strip(" -–•;")
        if len(part.split()) >= 6:
            out.append(part if len(part) <= 450 else part[:447] + "…")
    return out


def _classed(sentences, trials=()):
    """(design sentences, limitation sentences), each without repeats."""
    names = [t.lower() for t in trials or [] if len(t) >= 4]
    design, limits, seen = [], [], set()
    for sentence in sentences:
        key = sentence.lower()
        if key in seen:
            continue
        seen.add(key)
        folded = sim._fold(sentence)
        if _LIMIT_CUE.search(folded):
            limits.append(sentence)
        elif _DESIGN_CUE.search(folded) or any(n in key for n in names):
            if _DESIGN_CUE.search(folded):
                design.append(sentence)
    return design, limits


def _design_quotes(agency, aid, data, found=None):
    """[(kind, quote, read from)] for one appraisal: up to two sentences on
    the design and three on its limitations, in the agency's words."""
    key = re.sub(r"[^A-Za-z0-9]+", "", str(aid or "")).upper()
    trials = (found or {}).get("trials") or []
    pools = []
    if agency == "G-BA":
        frame = (data or {}).get("gba")
        if frame is not None and "appraisal_id" in frame.columns:
            rows = frame[frame["appraisal_id"].astype(str).str.strip()
                         .str.upper() == str(aid).strip().upper()]
            # The committee's reasoning first, then each endpoint verdict
            # under its own name, so "Es liegen keine bewertbaren Daten
            # vor" says which endpoint it is about.
            for column, where in (
                    ("committee_reasoning", "G-BA decision text"),
                    ("benefit_conclusion", "G-BA decision text"),
                    ("mortality", "G-BA verdict on mortality"),
                    ("morbidity", "G-BA verdict on morbidity"),
                    ("quality_of_life", "G-BA verdict on quality of life"),
                    ("adverse_events", "G-BA verdict on adverse events")):
                if column not in rows.columns:
                    continue
                texts = list(dict.fromkeys(
                    rows[column].dropna().astype(str)))
                pools.append((where, [x for t in texts
                                      for x in _sentences(t)]))
    elif agency == "NICE":
        record = _store("nice_endpoints.json").get(key) or {}
        said = [q for o in record.get("outcomes") or []
                for q in o.get("quotes") or []]
        pools.append(("NICE committee discussion",
                      [x for q in said for x in _sentences(q)]))
        why = (_store("nice_rationale.json").get(key) or {}).get("rationale")
        if why:
            pools.append(("NICE: why the committee made these "
                          "recommendations", _sentences(why)))
    elif agency == "HAS":
        record = _store("has_design.json").get(key) or {}
        if record.get("quote"):
            pools.append(("HAS avis", _sentences(record["quote"])
                          or [record["quote"]]))
        # Pages of the avis already indexed for this appraisal, each cited
        # by its page: the "Prenant en compte" paragraphs that weigh the
        # evidence are often among them.
        for entry in ((data or {}).get("has_pages") or {}).get(str(aid), []):
            if len(entry) > 4 and not entry[4]:
                continue
            page = entry[0]
            found = _sentences(entry[3] if len(entry) > 3 else "")
            # An indexed page is an excerpt: its last sentence can stop
            # mid-word, and a cut sentence is not a quote.
            if found and not re.search(r"[.;:!?,)»]$", found[-1]):
                found = found[:-1]
            pools.append((f"HAS avis, page {page}", found))
        frame = (data or {}).get("has")
        if frame is not None and "appraisal_id" in frame.columns:
            rows = frame[frame["appraisal_id"].astype(str) == str(aid)]
            texts = list(dict.fromkeys(
                str(v) for c in ("decision_reasoning", "indication")
                if c in rows.columns for v in rows[c].dropna().astype(str)))
            pools.append(("HAS opinion",
                          [x for t in texts for x in _sentences(t)]))
    out, used = [], set()
    for where, sentences in pools:
        design, limits = _classed(sentences, trials)
        for kind, items, cap in (("Design", design, 2),
                                 ("Limitation", limits, 3)):
            taken = sum(1 for k, _, _ in out if k == kind)
            for sentence in items:
                if taken >= cap or sentence.lower() in used:
                    continue
                used.add(sentence.lower())
                out.append((kind, sentence, where))
                taken += 1
    order = {"Design": 0, "Limitation": 1}
    return sorted(out, key=lambda item: order[item[0]])


def _appraisal_link(agency, aid, data):
    try:
        docs = (data or {}).get("documents") or {}
        if docs.get(aid):
            return docs[aid]
        frame = (data or {}).get({"NICE": "nice", "HAS": "has",
                                  "G-BA": "gba"}[agency])
        row = frame[frame["appraisal_id"].astype(str) == str(aid)]
        column = "url" if agency == "NICE" else "official_source_url"
        if len(row) and column in row.columns:
            return str(row.iloc[0][column] or "")
    except Exception:
        pass
    return ""


def _render_design_quotes(st, agency, ids, data, found_by_id):
    """The agency's own sentences on design and limitations, with English
    beside them when that agency's English switch is on."""
    quoted = {aid: _design_quotes(agency, aid, data, found_by_id.get(aid))
              for aid in ids}
    quoted = {aid: q for aid, q in quoted.items() if q}
    if not quoted:
        st.caption("No sentence on the study design or its limitations was "
                   "found in the extracted text for these appraisals.")
        return
    english = {}
    if agency in ("G-BA", "HAS") and translate_live is not None \
            and _wants_english(st, agency):
        try:
            english = translate_live.translate_many(
                st, [q for items in quoted.values() for _, q, _ in items],
                {}) or {}
        except Exception:
            english = {}
    total = sum(len(q) for q in quoted.values())
    with st.expander(f"What {agency} said about the design and its "
                     f"limitations ({total} quote{'s' if total != 1 else ''})",
                     expanded=len(quoted) <= 3):
        for aid, items in quoted.items():
            link = _appraisal_link(agency, aid, data)
            st.markdown(f"**{aid}**" + (f" · [open ↗]({link})"
                                         if link else ""))
            for kind, quote, where in items:
                st.markdown(f"*{kind}* — {where}  \n> {quote}")
                if english.get(quote) and english[quote] != quote:
                    st.caption(f"English: {english[quote]}")
        st.caption("Quoted word for word from the agency's own text and "
                   "classed by their wording: 'Limitation' sentences are "
                   "those stating uncertainty, bias, immaturity or "
                   "unsuitability. Nothing is paraphrased.")


def _render_study_design(st, agency, ids, data, key):
    """The trials behind the ticked row, before its comparator table."""
    table, found_by_id = [], {}
    for aid in ids:
        found = _design_for(agency, aid, data) or {}
        found_by_id[aid] = found
        patients = found.get("patients")
        table.append({
            "Appraisal": aid,
            "Trials": ", ".join(found.get("trials") or []) or "—",
            "Phase": ", ".join(found.get("phases") or []) or "—",
            "Study design": ", ".join(found.get("design") or []) or "—",
            "Patients": f"{int(patients):,}" if isinstance(
                patients, (int, float)) and patients == patients else "",
            "Read from": found.get("from") or "not extracted",
        })
    if not table:
        return
    st.markdown("**Study design**")
    frame = pd.DataFrame(table)
    if not frame["Patients"].astype(str).str.strip().any():
        frame = frame.drop(columns=["Patients"])
    # No key: a plain table is not a widget, and the panel can be drawn
    # under more than one agency tab in the same run.
    st.dataframe(
        frame, hide_index=True, width="stretch",
        column_config={
            "Trials": st.column_config.TextColumn(
                "Trials", width="medium",
                help="The studies the agency's decision names."),
            "Study design": st.column_config.TextColumn(
                "Study design", width="medium",
                help="Every design the decision text mentions: the pivotal "
                     "trial and, where discussed, supporting evidence such "
                     "as registry data or an indirect comparison."),
            "Read from": st.column_config.TextColumn("Read from",
                                                     width="small"),
        })
    _render_design_quotes(st, agency, ids, data, found_by_id)


def _row_sources(st, rows, event, label, page_only, data, field):
    agency = FIELD_AGENCY.get(field, "NICE")
    """Every appraisal behind the clicked row, as a table.

    The Appraisals cell shows three then "+9", and a dataframe cell holds one
    link, so the rest were a number you could not reach. Twelve links is no
    better than nine hidden ones, so this joins each appraisal to what it
    decided, for which product, and where in the document it says so."""
    try:
        picked = list(event.selection.rows)
    except Exception:
        return
    if not picked:
        return
    live = [r for r in rows if not r.get("self")]
    if page_only:
        live = [r for r in live if r.get("page_cited")]
    at = picked[0]
    if at >= len(live):
        return
    row = live[at]
    sources = [s for s in (row.get("sources") or []) if s.get("id")]
    if not sources:
        st.caption("No source documents recorded for that row.")
        return

    key, decision_col, decision_label, indication_col = AGENCY_FIELDS.get(
        field, ("nice", "decision_simple", "Decision", "indication"))
    frame = (data or {}).get(key)
    ids, seen = [], set()
    for source in sources:
        aid = str(source.get("id")).strip().upper()
        if aid not in seen:
            seen.add(aid)
            ids.append(aid)
    found = _lookup(frame, ids)
    extracted = (data or {}).get("nice_extracted") or {}
    comparator = row.get("comparator", "")

    table = []
    for source in sources:
        aid = str(source.get("id")).strip().upper()
        if aid in {t["Appraisal"] for t in table}:
            continue
        record = found.get(aid)
        detail = {}
        for item in (extracted.get(aid) or []):
            if str(item.get("comparator", "")) == str(comparator):
                detail = item
                break
        # Only NICE has a per-appraisal extraction store; G-BA and HAS
        # carry their provenance on the source itself, and reading it only
        # from the NICE store left both of them blank.
        basis = detail.get("basis") or source.get("basis") or {
            "G-BA": "designated (zVT)"}.get(agency, "")
        shown_source = source if _verified(source) else dict(source,
                                                               page=None)
        where = _where_text(shown_source, detail, basis, agency)
        # The citation's own passage first: it is what the grade was given
        # on. The NICE store quote is the same sentence when it exists.
        says = (source.get("passage", "") or detail.get("quote")
                or source.get("reason", ""))
        table.append({
            "Appraisal": aid,
            "Product": sim.BOILER.sub(
                "", str(record.get("generic_name", ""))).strip()
            if record is not None else "",
            "Indication": str(record.get(indication_col, "")) if record is
            not None else "",
            decision_label: str(record.get(decision_col, "")) if record is
            not None else "",
            "Comparator role": sim.comparator_role(basis, comparator)
            if hasattr(sim, "comparator_role") else "",
            "Basis": basis,
            "Traceability": _grade(source),
            "Document": str(source.get("document") or ""),
            "Where it says so": where,
            "What it says": says,
            "Traceability note": str(source.get("trace_why") or ""),
            "Source": source.get("url", ""),
        })

    st.markdown(f"**{comparator}** — {len(table)} appraisal(s)")
    _render_study_design(st, agency, [t["Appraisal"] for t in table], data,
                         f"{field}_{at}")
    st.markdown("**" + {"G-BA": "Appropriate comparator therapy (zVT)",
                        "HAS": "Comparators named by HAS",
                        "NICE": "Comparators NICE recorded"}.get(
                            agency, "Comparators") + "**")
    frame_out = pd.DataFrame(table)
    note = {}
    mapping = _englished(st, [frame_out], ["Indication", "What it says"],
                         note, agency)
    if mapping:
        # The quotation stays in the agency's own words; English sits
        # beside it, never in its place.
        at = list(frame_out.columns).index("What it says") + 1
        frame_out.insert(at, "In English", frame_out["What it says"])
        frame_out = translate_live.apply_to(
            frame_out, ["Indication", "In English"], mapping)
    st.dataframe(
        frame_out, hide_index=True, width="stretch",
        column_config={
            "Source": st.column_config.LinkColumn("Source",
                                                  display_text="Open \u2197"),
            "What it says": st.column_config.TextColumn(
                "What it says", width="large",
                help="The passage as the document words it, in its "
                     "original language."),
            "In English": st.column_config.TextColumn("In English",
                                                      width="large"),
            "Traceability": st.column_config.TextColumn(
                "Traceability", width="small", help=TRACE_HELP),
            "Traceability note": st.column_config.TextColumn(
                "Traceability note", width="medium"),
            "Indication": st.column_config.TextColumn("Indication",
                                                      width="medium"),
            "Comparator role": st.column_config.TextColumn(
                "Comparator role", width="medium",
                help="Agency-designated (zVT, HAS clinically relevant "
                     "comparators, ASMR, NICE scope), clinical trial "
                     "comparator, economic model comparator, or "
                     "Unclassified where the extraction did not record "
                     "which. Comparators an agency ruled out are listed "
                     "above the results, not here."),
            "Basis": st.column_config.TextColumn(
                "Basis", help="Where the extraction read it: the raw value "
                              "the role is derived from."),
        })
    missing = int(row.get("appraisals", len(table))) - len(table)
    if missing > 0:
        st.caption(f"{missing} further appraisal(s) counted in Times but "
                   "carrying no source record.")


def _every_source(st, rows, title):
    """Every appraisal behind the table, each with its own link.

    The Source column can only hold one link per row, so a comparator shared
    by nine appraisals showed one of the nine and the other eight were
    unreachable from the screen even though the data carried them."""
    seen = {}
    for row in rows or []:
        if row.get("self"):
            continue
        for source in row.get("sources") or []:
            aid, url = source.get("id"), source.get("url")
            if aid and url and aid not in seen:
                page = source.get("page") if _verified(source) else None
                seen[aid] = (url, page, _grade(source),
                             str(source.get("document") or ""))
    if len(seen) < 2:
        return
    with st.expander(f"Every source document behind this table "
                     f"({len(seen)})", expanded=False):
        for aid, (url, page, grade, kind) in sorted(seen.items()):
            where = f" — page {int(page)}" if page else ""
            what = f" ({kind})" if kind else ""
            mark = f" {grade}" if grade else ""
            st.markdown(f"- [{aid}]({url}){what}{where}{mark}")



FIELD_AGENCY = {"comparator_gba": "G-BA", "comparator_has": "HAS",
                "comparator_nice": "NICE"}


def _wants_english(st, agency=None):
    """Per-agency language choice, tolerant of an older translate_live.

    The two files deploy independently, and a signature change that assumes
    they land together takes the whole panel down with a TypeError when they
    do not. Falls back to the single shared switch."""
    if translate_live is None:
        return False
    try:
        return translate_live.wants_english(st, agency)
    except TypeError:
        try:
            return translate_live.wants_english(st)
        except Exception:
            return False
    except Exception:
        return False



def _englished(st, frames, columns, status=None, agency=None):
    """One batched translation covering every table on the page, so the
    panel costs a single call rather than one per table."""
    note = status if status is not None else {}
    # Translation is a model call, so NICE text must not reach it while AI
    # on NICE content is unlicensed. NICE publishes in English, so nothing
    # is lost - but the code path existed, and an unused path is still a
    # path.
    if str(agency or "").upper() == "NICE":
        note["stage"] = "not translated"
        return None
    if translate_live is None:
        note["stage"] = "module missing"
        note["error"] = ("translate_live.py is not deployed beside app3.py, "
                         "so the language toggle cannot reach these tables.")
        return None
    if not _wants_english(st, agency):
        note["stage"] = "original"
        return None
    texts = []
    for frame in frames:
        if frame is None or frame.empty:
            continue
        for column in columns:
            if column in frame.columns:
                texts.extend(frame[column].astype(str).tolist())
    if not texts:
        note["stage"] = "no translatable text in these tables"
        return None
    note["stage"] = "calling"
    return translate_live.translate_many(st, texts, note)


def _design_label(data, agency, aid):
    """"NICE TA1079 · Fruquintinib · 2024/25" for the appraisal picker."""
    try:
        frame = (data or {}).get({"NICE": "nice", "HAS": "has",
                                  "G-BA": "gba"}[agency])
        row = frame[frame["appraisal_id"].astype(str) == str(aid)]
        if len(row):
            record = row.iloc[0]
            if agency == "NICE":
                name = sim.BOILER.sub("", str(record.get("drug_name") or ""))
                when = str(record.get("year_label") or "")
            elif agency == "HAS":
                name = str(record.get("source_title")
                           or record.get("generic_name") or "")
                when = str(record.get("decision_date") or "")[:10]
            else:
                name = str(record.get("generic_name") or "")
                when = str(record.get("decision_date") or "")[:10]
            name = " ".join(name.split())[:60]
            return " · ".join(x for x in (f"{agency} {aid}", name, when)
                              if x and x != "NaT")
    except Exception:
        pass
    return f"{agency} {aid}"


def _render_design(st, report, data, key):
    """Study design, trials and endpoints for one matched appraisal at a
    time: NICE's committee discussion, HAS's avis, G-BA's per-subgroup
    endpoint verdicts. The same panels Screen a list opens from its tick
    column, here for the appraisals this search kept."""
    ids = report.get("matched_ids") or {}
    options = [(agency, aid) for agency in ("NICE", "HAS", "G-BA")
               for aid in dict.fromkeys(str(x) for x in
                                        ids.get(agency) or [])]
    if not options:
        return
    st.markdown("**S — study design and endpoints, appraisal by "
                "appraisal**")
    try:
        import batch_screen as detail
    except Exception as exc:
        st.caption("The study design panel needs batch_screen.py beside "
                   f"app3.py ({type(exc).__name__}).")
        return
    labels = [_design_label(data, a, i) for a, i in options]
    pick = st.selectbox(
        "Appraisal", labels, index=0, key=f"w_{key}_design_pick",
        help="Every appraisal this search kept, NICE first. NICE shows the "
             "outcomes its committee discussed and how it treated them; "
             "HAS the design stated in the avis; G-BA its verdict on each "
             "endpoint category per subgroup.")
    agency, aid = options[labels.index(pick)] if pick in labels \
        else options[0]
    if agency == "NICE":
        detail.render_nice_detail(st, aid, f"{key}_design")
    elif agency == "HAS":
        detail.render_has_detail(st, aid, f"{key}_design")
    else:
        detail.render_gba_detail(st, data, aid, f"{key}_design")


def _render_divergence(st, report, data, mapping=None):
    """Which comparators the agencies agree on, and which only one of them
    asked for. Separated from a missing record, which is not disagreement."""
    st.markdown("**Where the agencies diverge on comparators**")
    if divergence is None:
        st.warning("divergence.py is not deployed beside app3.py, so this "
                   f"section cannot be built (panel build {PANEL_BUILD}).")
        return
    if str(getattr(divergence, "DIVERGENCE_BUILD", "")) < "2026-12-14d":
        st.warning("divergence.py is an older build than this panel: its "
                   "rows carry no traceability grade. Push divergence.py.")
    try:
        frame, summary = divergence.build(report, data)
    except Exception as exc:
        st.warning(f"Could not build the divergence matrix — "
                   f"{type(exc).__name__}: {exc} (build {PANEL_BUILD})")
        return
    if frame is None or frame.empty:
        st.caption("No comparator in this selection could be resolved to a "
                   "drug or a recognised concept, so there is nothing to "
                   f"compare (build {PANEL_BUILD}).")
        return
    present = summary.get("agencies") or []
    informative = summary.get("informative") or []
    silent = summary.get("silent") or []
    st.caption(f"{len(informative)} of {len(present)} agencies with matched "
               f"appraisals contributed usable comparator evidence"
               + (f": {', '.join(informative)}." if informative else "."))
    for agency in silent:
        st.warning(f"{agency}: no eligible comparator data for this "
                   "selection. It cannot be shown to agree or disagree, and "
                   "an absence here is not a payer decision.")
    if not summary.get("comparable"):
        st.caption("Only one agency contributed comparator evidence, so "
                   "there is nothing to compare against.")
    else:
        shared, rows = summary["shared"], summary["rows"]
        st.caption(f"{shared} of {rows} comparators were identified across "
                   f"all contributing agencies. The rest are potential "
                   f"comparator divergence: identified in some agencies' "
                   f"extracted evidence and not in others'.")
    recorded = summary.get("recorded") or {}
    missing = summary.get("unrecorded") or {}
    if missing:
        bits = ", ".join(f"{a} left {n} of its entries without a named "
                         f"comparator" for a, n in missing.items())
        st.caption(f"Coverage: {bits}. Those are gaps in the record, not "
                   "disagreement, and are excluded from the table.")

    display = frame
    if mapping and "As written" in frame.columns:
        display = frame.copy()
        display["In English"] = display["As written"]
        display = translate_live.apply_to(display, ["In English"], mapping)
    st.dataframe(
        display, hide_index=True, width="stretch", height=320,
        column_config={
            "Comparator": st.column_config.TextColumn(width="medium"),
            "Type": st.column_config.TextColumn(width="small"),
            "Agencies": st.column_config.NumberColumn(
                width="small",
                help="How many of the contributing agencies identified it."),
            "Divergence": st.column_config.TextColumn(width="medium"),
            "As written": st.column_config.TextColumn(
                width="large",
                help="The comparator as one agency actually worded it."),
            "Traceability": st.column_config.TextColumn(
                width="small", help=TRACE_HELP),
            "In English": st.column_config.TextColumn(width="large"),
            "Source": st.column_config.LinkColumn("Source",
                                                  display_text="open"),
        })
    held = summary.get("held_back") or {}
    if held:
        ids = ", ".join(f"{a} {', '.join(v)}" for a, v in held.items())
        st.caption(f"Not counted here: {ids}. Their population does not state "
                   "the line of therapy or setting you asked about, so they "
                   "are not treated as eligible precedent.")
    st.caption("Agency columns count appraisals (G-BA: decisions) whose "
               "eligible population named the comparator, not mentions in "
               "the text. Named drugs and regimens come first; drug-class "
               "rows follow and show agreement at class level only.")
    st.caption("Comparators are matched across languages by the drugs they "
               "name. Alternatives are separate rows; a combination is one "
               "regimen, with its drugs in alphabetical order, so "
               "\"exemestane + everolimus\" and \"everolimus plus "
               "exemestane\" are the same row in any language.")


def _pico_limit(st):
    """The trial allowance, 0 or less meaning none. Read from secrets here as
    well as inside search_limiter, so a stale copy of that module on the
    server cannot keep the limit switched on after the secret is changed."""
    raw = None
    try:
        raw = st.secrets.get("PICO_LIMIT")
    except Exception:
        raw = None
    if raw in (None, ""):
        raw = os.environ.get("PICO_LIMIT")
    if raw not in (None, ""):
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            pass
    if hasattr(search_limiter, "pico_limit"):
        return search_limiter.pico_limit(st)
    return getattr(search_limiter, "PICO_LIMIT", 1)


def _allowed(st, drug, condition, key):
    """One PICO profile per visitor unless they have pilot access. Counted
    per distinct query, so re-sorting or filtering the same profile is free
    and only a genuinely new question uses the allowance."""
    if search_limiter is None:
        return True
    if search_limiter.is_pilot(st):
        return True

    limit = _pico_limit(st)
    if limit <= 0:
        return True

    signature = f"{drug.strip().lower()}|{condition.strip().lower()}"
    used = list(st.session_state.get(USED_SIGS) or [])
    if signature in used:
        return True

    # Counted in the session as well as on disk. The disk store is shared
    # across visitors but is lost on redeploy and silently does nothing if
    # the directory is not writable, so it cannot be the only record.
    wait = 0.0
    allowed = len(used) < limit
    if allowed and hasattr(search_limiter, "consume"):
        try:
            ok, _left, wait = search_limiter.consume(bucket="pico",
                                                     limit=limit)
            allowed = bool(ok)
        except TypeError:
            pass
    if allowed:
        used.append(signature)
        st.session_state[USED_SIGS] = used
        st.session_state[ALLOWED_SIG] = signature
        left = max(0, limit - len(used))
        st.caption(f"{len(used)} of {limit} trial PICO "
                   f"{'profile' if limit == 1 else 'profiles'} used"
                   + ("." if left else " — further molecules need pilot "
                      "access."))
        return True

    st.warning(
        f"PICO precedent is limited to {limit} profile on the trial. "
        f"Yours was used, and the allowance frees up in "
        f"{search_limiter.human_wait(wait)}.")
    st.caption("Pilot users get it unlocked, across every molecule and "
               "indication, with the comparator divergence matrix.")
    left, right = st.columns(2)
    with left:
        if booking is not None and getattr(booking, "configured",
                                           lambda: False)():
            # Not a "w_" key: app3 re-writes those on every run and
            # Streamlit refuses that on a button, which is what broke the
            # PICO chat input.
            booking.button(st, label="Ask about pilot access",
                           key="pico_booking")
    with right:
        search_limiter.unlock_box(st, key="pico")
    _feedback(st, "pico limit reached", "pico_limit",
              "Before you go — was it useful?")
    return False


def render(st, data, comparators, results=None, query=None, key="pico"):
    st.caption("What population, comparator and endpoints the three agencies "
               "have actually required in comparable cases.")

    drug_seed, condition_seed = seed_from(results, query)
    left, right = st.columns(2)
    drug = left.text_input("Molecule or drug class", value=drug_seed,
                           key=f"w_{key}_drug",
                           placeholder="e.g. pembrolizumab, or TNF and "
                                       "IL-17 inhibitors",
                           help="A molecule name, or an intervention stated "
                                "as drug classes the way a protocol writes "
                                "it — \"TNF inhibitors, IL-17, IL-23 and "
                                "IL-12/23 inhibitors, PDE4, TYK2, JAK\". "
                                "Classes are resolved through the mechanism "
                                "recorded on every NICE appraisal, then "
                                "matched across all three agencies.")
    condition = right.text_input("Indication", value=condition_seed,
                                 key=f"w_{key}_condition",
                                 placeholder="e.g. advanced renal cell carcinoma")
    population = st.text_input(
        "Population or line of therapy (optional)", value="",
        key=f"w_{key}_population",
        placeholder="e.g. relapsed or refractory, at least one prior therapy",
        help="Narrows a molecule appraised across several settings to the "
             "one you are asking about. Scored on the terms that separate "
             "those settings, so a disease name shared by every appraisal "
             "is ignored. An agency whose indications it cannot separate "
             "is left whole and named underneath.")

    if not (drug.strip() or condition.strip()):
        st.info("Enter a molecule or an indication. Your current search "
                "fills these in automatically when it can.")
        return

    if not _allowed(st, drug, condition, key):
        return

    locked = bool(getattr(sim, "NICE_LOCKED", False))
    if locked:
        st.caption("\U0001F512 " + getattr(sim, "NICE_LOCK_NOTE",
                                            "NICE is locked."))
    try:
        historical = False if locked else st.checkbox(
            "Include superseded NICE appraisals",
            value=False, key=f"w_{key}_historical",
            help="Off by default: an appraisal NICE records as replaced - "
                 "a Cancer Drugs Fund recommendation updated after its "
                 "evidence review - is left out so a decision is not "
                 "counted twice. Tick to see historical decisions too.")
        try:
            report = sim.simulate(
                data, comparators, drug=drug.strip() or None,
                indication=condition.strip() or None, top=8,
                population=population.strip() or None,
                include_historical=historical)
        except TypeError:
            # An older pico_simulator.py without the parameter; the build
            # warning in the sidebar says which file is behind.
            report = sim.simulate(
                data, comparators, drug=drug.strip() or None,
                indication=condition.strip() or None, top=8,
                population=population.strip() or None)
        # Kept so a caller can still ground a chat after one of the early
        # returns below - a spent quota or a result with no matches - where
        # render exits before handing the report back.
        st.session_state["_pico_last_report"] = report
    except Exception as exc:
        st.warning(f"Could not build a PICO profile: {type(exc).__name__}")
        return

    classes = report.get("classes")
    if classes and classes.get("matched"):
        st.caption("Read as a drug class search: "
                   + ", ".join(classes["matched"])
                   + f" — {classes['molecules']} molecules across the three "
                     "agencies.")

    narrowing = report.get("population_filter")
    if narrowing:
        if narrowing.get("narrowed"):
            line = (f"Narrowed to the stated population: "
                    f"{narrowing['before']} records to {narrowing['after']}, "
                    f"in {', '.join(narrowing['narrowed'])}.")
            if narrowing.get("unnarrowed"):
                line += (f" {', '.join(narrowing['unnarrowed'])} left whole "
                         "— their indications are not in English, so the "
                         "population terms could not separate them.")
            st.caption(line)
        else:
            st.caption("The population box changed nothing: no agency's "
                       "indications could be separated on those terms, so "
                       "every record is still shown.")

    eligibility = report.get("eligibility") or {}
    removed = eligibility.get("removed") or []
    unstated = eligibility.get("unstated") or []
    replaced = [r for r in removed
                if str(r.get("why", "")).startswith("superseded")]
    # Shown whether or not the question stated a line or setting: a plain
    # drug search that leaves out TA493 as superseded by TA616 has to say
    # so, or the appraisal simply looks missing.
    if eligibility.get("asked") or removed or unstated:
        parts = []
        if eligibility.get("asked"):
            asked = "; ".join(f"{facet}: {value}" for facet, value
                              in eligibility["asked"].items())
            line = f"Eligibility applied from your question ({asked})."
            stated = len(removed) - len(replaced)
            if stated:
                line += (f" {stated} population"
                         f"{'s' if stated != 1 else ''} excluded because "
                         "they state a different line of therapy, setting "
                         "or menopausal status.")
            parts.append(line)
        if replaced:
            named = ", ".join(f"{r['id']} ({r['why']})" for r in replaced)
            parts.append(f"Left out as superseded NICE guidance: {named}. "
                         "Tick \u201cInclude superseded NICE appraisals\u201d "
                         "to show "
                         + ("it." if len(replaced) == 1 else "them."))
        st.caption(" ".join(parts))
        if removed or unstated:
            with st.expander(f"Excluded ({len(removed)}) and unconfirmed "
                             f"({len(unstated)}) populations"):
                for row in removed:
                    reason = (row["why"] if row in replaced
                              else f"states {row['why']}")
                    st.markdown(f"**{row['agency']} {row['id']}**, excluded, "
                                f"{reason}  \n"
                                f"<span style='opacity:.75'>{row['text']}"
                                f"</span>", unsafe_allow_html=True)
                for row in unstated:
                    st.markdown(f"**{row['agency']} {row['id']}**, kept but "
                                f"unconfirmed: its population does not state "
                                f"the {', '.join(row['facets'])}. It is listed "
                                "below but left out of the divergence table.")

    for agency, field, where in (("NICE", "nice_ruled_out", "section"),
                                 ("HAS", "has_ruled_out", "page")):
        ruled = report.get(field) or []
        if not ruled:
            continue
        mark = "\u00a7" if where == "section" else "p."
        named = "; ".join(
            f"{r['comparator']} ({r['id']}"
            + (f" {mark}{r[where]}" if r.get(where) else "") + ")"
            for r in ruled)
        st.caption(f"Ruled out by {agency}, so not counted as "
                   f"comparators: {named}.")

    _latest_banner(st, report, data)

    counts = report["counts"]
    tiles = st.columns(4)
    tiles[0].metric("Mode", {"precedent": "Precedent", "class": "Drug class",
                             "analogue": "Analogue"}.get(report["mode"],
                                                         "Analogue"),
                    help="Precedent when this molecule has been appraised. "
                         "Drug class when the intervention was stated as "
                         "classes. Analogue when neither, matching on "
                         "indication text alone.")
    tiles[1].metric("G-BA subgroups", f"{counts['gba_subgroups']:,}")
    if report.get("nice_locked"):
        tiles[2].metric("NICE appraisals", "Locked",
                        help="Locked until the NICE licence is in place.")
    else:
        tiles[2].metric("NICE appraisals",
                        f"{counts['nice_appraisals']:,}")
    tiles[3].metric("HAS appraisals", f"{counts['has_appraisals']:,}")
    if report.get("matched_on"):
        st.caption(f"Matched on {report['matched_on']}.")
    if report.get("has_matched_on"):
        st.caption(f"French appraisals reached by {report['has_matched_on']}.")

    if not any(counts.values()):
        st.info("No records matched the selected criteria. Try a broader indication, "
                "or the molecule on its own.")
        st.caption(CAVEAT)
        return

    page_only = st.checkbox(
        "Only show rows with a verified passage",
        key=f"w_{key}_page_only",
        help="Rows whose quotation was confirmed on a page of the linked "
             "document. The rest link to the document without a page.")
    _render_trace_legend(st, report)

    pop_frame = pop_hidden = None
    if report.get("population"):
        pop_frame, _, pop_hidden = _cited(report["population"], "subgroup",
                                          "Patient subgroup", page_only)

    built = []
    for field, title, label in [("comparator_gba",
                                 "C — comparators G-BA demanded (zVT)",
                                 "Comparator"),
                                ("comparator_has",
                                 "C — comparators named in HAS opinions",
                                 "Comparator"),
                                ("comparator_nice",
                                 "C — comparators NICE recorded",
                                 "Comparator")]:
        rows = report.get(field)
        if not rows:
            continue
        built.append((title, label, rows, field) + _cited(
            rows, "comparator", label, page_only))

    status = {}
    # One mapping per agency: the switches are independent, because G-BA in
    # English with HAS left in French is a normal thing to want and a single
    # shared translation cannot express it. NICE is already English.
    mappings = {}
    for _title, _label, _raw, field, frame, _ignored, _hidden in built:
        agency = FIELD_AGENCY.get(field)
        if agency in (None, "NICE") or frame is None:
            continue
        mappings[field] = _englished(
            st, [frame], ["Comparator", "On that page"], status, agency)
    mapping = _englished(st, [pop_frame],
                         ["Patient subgroup", "On that page"], status,
                         "G-BA")

    englished = sorted({FIELD_AGENCY[f] for f, m in mappings.items() if m})
    if englished:
        st.caption("Showing English for " + ", ".join(englished)
                   + ". The original wording is in the document the Source "
                     "column opens.")

    english_on = _wants_english(st)
    if not englished and (english_on or status.get("error")):
        # Every path that leaves the tables untranslated says so. A silent
        # failure here is indistinguishable from the feature not existing.
        detail = (status.get("error") or status.get("stage")
                  or "no reason recorded")
        st.warning(f"English is selected but the tables were not translated "
                   f"— {detail} (panel build {PANEL_BUILD})")
    elif translate_live is None:
        st.warning("translate_live.py is not deployed, so the language "
                   f"toggle cannot reach these tables (build {PANEL_BUILD})")

    if pop_frame is not None or pop_hidden:
        st.markdown("**P — populations G-BA has defined**")
        if pop_hidden:
            st.caption(f"{pop_hidden} row(s) hidden — no page citation.")
        if pop_frame is not None:
            shown = (translate_live.apply_to(
                _with_english(pop_frame), ["Patient subgroup", "In English"],
                mapping) if mapping else pop_frame)
            config = _source_config(st, "Patient subgroup")
            # A G-BA subgroup is a full sentence - "Erwachsene mit
            # mittelschwerer bis schwerer Plaque-Psoriasis, die für eine
            # systemische Therapie in Frage kommen" - and the qualifying
            # clause is the part that distinguishes one subgroup from
            # another, so it must not be the part that gets cut off.
            config["Patient subgroup"] = st.column_config.TextColumn(
                "Patient subgroup", width="large")
            picked_pop = st.dataframe(
                shown, hide_index=True, width="stretch", height=260,
                column_config=config, on_select="rerun",
                selection_mode="single-row", key=f"w_{key}_pop_tbl")
            _population_detail(st, report.get("population") or [],
                               picked_pop, data, page_only)

    shown_any = False
    for title, label, raw, field, frame, ignored, hidden in built:
        if frame is None:
            if hidden:
                shown_any = True
                st.markdown(f"**{title}**")
                st.caption(f"All {hidden} row(s) here lack a page citation, "
                           "so none are shown while the filter is on.")
            continue
        shown_any = True
        st.markdown(f"**{title}**")
        own = mappings.get(field)
        display = (translate_live.apply_to(_with_english(frame),
                                           [label, "In English"], own)
                   if own else frame)
        chosen = st.dataframe(
            display, hide_index=True, width="stretch",
            column_config=_source_config(st, label),
            on_select="rerun", selection_mode="single-row",
            # Deterministic: Python randomises hash() per process, so a
            # key built from it is a different widget after every restart.
            key=f"w_{key}_tbl_{field}")
        _row_sources(st, raw, chosen, label, page_only,
                     data, field)
        _every_source(st, raw, title)
        notes = []
        if ignored:
            notes.append(f"{ignored} dose or schedule arms of the molecule "
                         "itself excluded")
        if hidden:
            notes.append(f"{hidden} row(s) hidden with no page citation")
        if notes:
            st.caption("; ".join(notes) + ".")
    if not shown_any:
        st.caption("No comparator identified in extracted data for the matched appraisals.")

    # Opened by default where that agency produced no comparator rows: the
    # records are the only thing left to show, so hiding them behind a
    # closed expander leaves a count tile pointing at nothing.
    empty = {"G-BA": not (report.get("comparator_gba") or []),
             "NICE": not (report.get("comparator_nice") or []),
             "HAS": not (report.get("comparator_has") or [])}
    for agency in ("G-BA", "NICE", "HAS"):
        _matched_records(st, report, data, agency, key, empty[agency])

    has_note = report.get("has_source")
    if has_note and not (report.get("comparator_has") or []):
        if not has_note["file"]:
            st.warning("HAS comparators are unavailable: the endpoint "
                       "extraction file is not deployed beside app3.py "
                       f"(build {PANEL_BUILD}).")
        elif not has_note["covered"]:
            st.info(f"HAS matched {has_note['records']} appraisal(s), but "
                    "none of them are in the endpoint extraction, so no "
                    "comparator could be shown. The extraction covers "
                    "2,548 of 12,370 HAS appraisals.")
        else:
            st.info(f"HAS matched {has_note['records']} appraisal(s), "
                    f"{has_note['covered']} of them extracted, but no "
                    "comparator was named in those opinions.")

    if report.get("outcomes_gba"):
        st.markdown("**O — endpoint categories, and where the evidence ran out**")
        gaps = report["outcomes_gba"]
        st.dataframe(
            pd.DataFrame({
                "Category": [sim.CATEGORY_LABEL[c] for c in gaps],
                "No usable evidence": [
                    f"{v['no_usable']}/{v['rows']}" for v in gaps.values()],
                "Share": [v["share"] for v in gaps.values()],
            }),
            hide_index=True, width="stretch",
            column_config={"Share": st.column_config.ProgressColumn(
                "Share", min_value=0.0, max_value=1.0, format="%.0f%%",
                help=GAP_HELP)})

    _render_design(st, report, data, key)

    _render_divergence(st, report, data, mapping)
    if hasattr(sim, "evidence_notice"):
        st.caption(sim.evidence_notice())

    verdicts = [("verdicts_gba", "G-BA added benefit"),
                ("verdicts_nice", "NICE decisions"),
                ("verdicts_has", "HAS ASMR")]
    live = [(f, t) for f, t in verdicts if report.get(f)]
    if live:
        st.markdown("**What happened in those appraisals**")
        for col, (field, title) in zip(st.columns(len(live)), live):
            col.caption(title)
            col.dataframe(
                pd.DataFrame({"Verdict": list(report[field].keys()),
                              "n": list(report[field].values())}),
                hide_index=True, width="stretch")

    st.caption(CAVEAT)
    _feedback(st, "pico panel", "pico_panel", "Was this useful?")
    # Returned so a caller can ground a chat in what this search actually
    # produced, rather than asking a model to guess at an empty table.
    return report
