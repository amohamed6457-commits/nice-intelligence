import io
import json
import os
import re

import pandas as pd

import pico_simulator as sim

try:
    import pico_panel
except ImportError:
    pico_panel = None

try:
    import translate_live
except Exception:
    translate_live = None

try:
    import itc_chart
except ImportError:
    itc_chart = None

# The economic side: the G-BA's costs and the CEESP's economic opinion.
try:
    import gba_cost_panel
    if not hasattr(gba_cost_panel, "appraisal"):
        raise ImportError
except ImportError:
    gba_cost_panel = None
try:
    import has_econ_panel
    if not hasattr(has_econ_panel, "opinion"):
        raise ImportError
except ImportError:
    has_econ_panel = None

# The app sets this when model features are off for a licensing reason
# rather than a configuration one.
AI_NOTE = ""

_RATIONALE = {}
_STORES = {}


def _json_store(path):
    """A JSON file, reloaded only when it changes on disk.

    Same shape as rationale_store, which predates it; a deployment
    missing the file degrades to an empty dict rather than failing."""
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _STORES.get(path)
    if not cached or cached[0] != stamp:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            data = {}
        _STORES[path] = (stamp, data if isinstance(data, dict) else {})
    return _STORES[path][1]


def rationale_store(path="nice_rationale.json"):
    """The committee's stated reasons, keyed by appraisal, if deployed."""
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    if _RATIONALE.get("stamp") != stamp:
        try:
            with open(path, encoding="utf-8") as fh:
                _RATIONALE["data"] = json.load(fh)
        except Exception:
            _RATIONALE["data"] = {}
        _RATIONALE["stamp"] = stamp
    return _RATIONALE.get("data") or {}

# The NICE decision values as the corpus records them, commonest first.
# Grouped so that the three Terminated spellings and the two casings of
# Not recommended are one tick each rather than five.
NICE_DECISIONS = {
    "Recommended": ("recommended",),
    "Optimised": ("optimised",),
    "Not recommended": ("not recommended",),
    "Managed access": ("managed access",),
    "Only in research": ("only in research",),
    "Terminated": ("terminated",),
}


def _columns(st):
    """Shared column settings, so the three tables read identically."""
    return {
        "Source document": st.column_config.LinkColumn("Source document"),
        # Wraps, so a long comparator list is readable in place rather than
        # cut off at the column edge.
        "Comparator(s) recorded":
            st.column_config.TextColumn("Comparator(s) recorded",
                                        width="large"),
        "How many comparators":
            st.column_config.NumberColumn("#", width="small",
                                          help="How many distinct "
                                               "comparators this appraisal "
                                               "records"),
        "Why it needs review":
            st.column_config.TextColumn("Why it needs review",
                                        width="large"),
    }


# The G-BA endpoint record, in the order the Beschluss argues it: what the
# comparator was, what each endpoint category showed, then what the
# committee concluded from them. Reading order matters here - the
# conclusion is only interpretable after the four categories above it.
GBA_FIELDS = [
    ("patient_subgroup", "Patient subgroup"),
    ("comparator_therapy", "Comparator (zVT)"),
    ("mortality", "Mortality"),
    ("morbidity", "Morbidity"),
    ("quality_of_life", "Quality of life"),
    ("adverse_events", "Adverse events"),
    ("benefit_extent", "Added benefit"),
    ("certainty_raw", "Certainty of evidence"),
    ("benefit_conclusion", "Benefit conclusion"),
]

# Long prose. Shown behind their own expanders so they do not bury the
# endpoint categories, which are what a screener is reading for.
GBA_LONG = [
    ("committee_reasoning", "What the committee concluded, and why"),
    ("additional_data_requirement", "Data collection required"),
    ("quality_assured_use", "Quality-assured use"),
]


def _text(value):
    """A field's text, with pandas' nan floats read as empty."""
    text = str(value if value is not None else "").strip()
    return "" if text.lower() in ("nan", "none", "<na>") else text


def gba_endpoints(data, appraisal_id):
    """Every subgroup G-BA assessed under one appraisal, with endpoints.

    A Beschluss splits its population into subgroups and reaches a
    separate benefit verdict for each, so one appraisal carries several
    endpoint records and collapsing them to one would lose the verdict
    that applies to the user's population."""
    frame = data.get("gba")
    if frame is None or not len(frame):
        return []
    wanted = str(appraisal_id or "").strip().upper()
    if not wanted:
        return []
    ids = frame["appraisal_id"].astype(str).str.strip().str.upper()
    rows = frame[ids == wanted]
    if not len(rows):
        # D-003 and D-3 are the same decision written two ways.
        bare = re.sub(r"^([A-Z]+-)0*", r"\1", wanted)
        rows = frame[ids.str.replace(r"^([A-Z]+-)0*", r"\1", regex=True)
                     == bare]
    out = []
    for _, row in rows.iterrows():
        out.append({label: _text(row.get(field))
                    for field, label in GBA_FIELDS + GBA_LONG})
    return out


def _in_english(english, value):
    """The English of one passage, when it differs from the original."""
    shown = (english or {}).get(value)
    return shown if shown and shown.strip() != value.strip() else None


def render_gba_detail(st, data, appraisal_id, key, english=None):
    """The endpoint findings behind one G-BA row of a screening table.
    english: original -> English, when English is wanted; each finding is
    then shown in English with its original wording beneath it."""
    groups = gba_endpoints(data, appraisal_id)
    if not groups:
        st.caption(f"{appraisal_id}: no subgroup record found in the G-BA "
                   "sheet.")
        return
    plural = "subgroup" if len(groups) == 1 else "subgroups"
    st.markdown(f"**{appraisal_id} — {len(groups)} assessed "
                f"{plural}**")
    if english:
        st.caption("In English by machine translation, for reading; the "
                   "Beschluss wording beneath each finding is the evidence. "
                   "G-BA reaches a separate verdict per subgroup, so read the "
                   "one matching your population rather than the appraisal "
                   "as a whole.")
    else:
        st.caption("Verbatim from the Beschluss. G-BA reaches a separate "
                   "verdict per subgroup, so read the one matching your "
                   "population rather than the appraisal as a whole.")
    for number, group in enumerate(groups, start=1):
        head = group.get("Patient subgroup") or f"Subgroup {number}"
        head = _in_english(english, head) or head
        extent = group.get("Added benefit")
        extent = _in_english(english, extent) or extent if extent else extent
        with st.expander(f"{number}. {head}"
                         + (f" — {extent}" if extent else ""),
                         expanded=len(groups) == 1):
            original = group.get("Patient subgroup")
            if original and _in_english(english, original):
                st.caption(f"Original: {original}")
            for _field, label in GBA_FIELDS:
                if label == "Patient subgroup":
                    continue
                value = group.get(label)
                if value:
                    shown = _in_english(english, value)
                    st.markdown(f"**{label}.** {shown or value}")
                    if shown:
                        st.caption(f"Original: {value}")
            for _field, label in GBA_LONG:
                value = group.get(label)
                if value:
                    with st.expander(label):
                        shown = _in_english(english, value)
                        st.write(shown or value)
                        if shown:
                            st.caption(f"Original: {value}")


TREATMENT_LABEL = {
    "immature": "data immature",
    "uncertain": "uncertain",
    "accepted": "accepted by the committee",
    "surrogate": "treated as a surrogate",
    "crossover-adjusted": "adjusted for crossover",
}


def _key(appraisal_id):
    return re.sub(r"[^A-Za-z0-9]+", "", str(appraisal_id or "")).upper()


# Upper-case tokens the trial extraction took for trial names: genes,
# proteins, mutations, scales, agencies and abbreviations. TA1079 listed
# V600E and VEGF as trials beside FRESCO-2.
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
    "MAIC", "STC", "RWE", "RCT", "BSC", "SACT", "ERG", "EAG", "TA"}
MUTATION = re.compile(r"^[A-Z]\d{2,4}[A-Z]?$")


def clean_trials(names):
    """Trial names without the genes, mutations and abbreviations the
    extraction mistook for trials, each named once however it was spelled
    (FRESCO-2, FRESCO 2)."""
    out, seen = [], set()
    for name in names or []:
        text = " ".join(str(name or "").split())
        flat = re.sub(r"[^A-Z0-9]", "", text.upper())
        if len(flat) < 3 or flat.isdigit() or flat in NOT_A_TRIAL \
                or MUTATION.match(flat) or flat in seen:
            continue
        seen.add(flat)
        out.append(text)
    return out


def render_nice_detail(st, appraisal_id, key, store=None):
    """Outcomes, design and the committee's reasons for one NICE appraisal.

    Three stores feed this and each may be absent independently, so every
    section says when its own store is missing rather than rendering an
    empty panel that reads as 'this appraisal has no outcomes'."""
    found = (store if store is not None
             else _json_store("nice_endpoints.json")).get(_key(appraisal_id))
    reasons = rationale_store().get(_key(appraisal_id)) or {}
    st.markdown(f"**{appraisal_id}**")

    if not found and not reasons:
        st.caption(
            f"Nothing extracted for {appraisal_id}. If nice_endpoints.json "
            "is not deployed beside app3.py this is a missing store, not an "
            "appraisal without outcomes — run build_nice_endpoints.py.")
        return

    if found:
        design = found.get("study_design") or []
        phases = found.get("phases") or []
        trials = clean_trials(found.get("trials") or [])
        bits = []
        if design:
            # Every design the committee discussion mentions - the pivotal
            # trial and, say, the registry data used for a comparator - not
            # one design for the whole appraisal.
            bits.append("**Study designs discussed.** " + ", ".join(design))
        if phases:
            bits.append("**Phase.** " + ", ".join(phases))
        if trials:
            bits.append("**Trials named.** " + ", ".join(trials[:8]))
        for line in bits:
            st.markdown(line)
        if "Non-randomised" in design:
            st.caption("The committee text states explicitly that a study "
                       "was not randomised.")

        outcomes = found.get("outcomes") or []
        if outcomes:
            st.markdown("**Outcomes the committee discussed**")
            rows = []
            for record in outcomes:
                notes = [TREATMENT_LABEL.get(n, n)
                         for n in record.get("committee_treatment") or []]
                rows.append({
                    "Outcome": record.get("outcome", ""),
                    "Measured in": ", ".join(
                        clean_trials(record.get("trials") or [])),
                    "How the committee treated it": "; ".join(notes),
                    "Times discussed": record.get("mentions", 0),
                })
            st.dataframe(
                pd.DataFrame(rows), width="stretch", hide_index=True,
                column_config={
                    "Measured in":
                        st.column_config.TextColumn(
                            "Measured in", width="medium",
                            help="The trial named in the same paragraph as "
                                 "this outcome"),
                    "How the committee treated it":
                        st.column_config.TextColumn(
                            "How the committee treated it", width="large"),
                    "Times discussed":
                        st.column_config.NumberColumn("Mentions",
                                                      width="small")})
            quoted = [r for r in outcomes if r.get("quotes")]
            if quoted:
                with st.expander("The sentences those verdicts come from"):
                    for record in quoted:
                        st.markdown(f"**{record['outcome']}**")
                        for quote in record["quotes"]:
                            st.markdown(f"> {quote}")
            st.caption("A blank verdict means the outcome was discussed "
                       "without the committee stating immaturity, "
                       "uncertainty or acceptance in the same place — "
                       "not that it raised no concern.")

    methods = _methods_used(itc_chart.load() if itc_chart else {},
                            "NICE", appraisal_id)
    if methods:
        st.markdown(f"**Comparison method.** {methods}")

    if reasons.get("rationale"):
        with st.expander("Why the committee made these recommendations",
                         expanded=not found):
            st.write(reasons["rationale"])
        if reasons.get("restrictions"):
            st.caption("States a restriction on the recommendation.")


def render_has_detail(st, appraisal_id, key, english=None):
    """Study design for one HAS appraisal, from has_design.json."""
    found = _json_store("has_design.json").get(_key(appraisal_id))
    st.markdown(f"**{appraisal_id}**")
    if not found:
        st.caption(
            f"No study design extracted for {appraisal_id}. Renewal and "
            "re-registration avis describe no trial, so this is often "
            "correct rather than missing — but if has_design.json is "
            "not deployed, nothing here will ever resolve.")
        return
    design = found.get("study_design") or []
    if design:
        st.markdown("**Design.** " + ", ".join(design))
    if found.get("phases"):
        st.markdown("**Phase.** " + ", ".join(found["phases"]))
    if found.get("patients_enrolled") is not None:
        st.markdown(f"**Patients enrolled.** "
                    f"{found['patients_enrolled']:,}")
    if found.get("quote"):
        shown = _in_english(english, found["quote"])
        st.markdown(f"> {shown or found['quote']}")
        if shown:
            st.caption(f"Original: {found['quote']}")
        sources = found.get("sources") or []
        if sources:
            # Whether a design came from a methods section or a result
            # sentence changes how much it is worth, so it is shown.
            where = ("the avis methods section"
                     if any("pdf" in s for s in sources)
                     else "a quoted result passage")
            st.caption(f"From {where}.")
    if "Non-randomised" in design:
        st.caption("The avis states explicitly that a study was not "
                   "randomised.")


def _ticked(st, frame, key, label="Endpoints", help=None, extra=None):
    """Show a table with a tick column and return the rows ticked.

    st.data_editor cannot disable a checkbox per row, so every row gets
    one and the caller says what a tick yields for each agency."""
    shown = frame.copy()
    if ENGLISH_COLUMN in shown.columns and QUOTE_COLUMN in shown.columns:
        # On screen the English sits beside the quote; the export keeps it
        # after Notes so the sheet still pastes into the screening
        # workbook column for column.
        english = shown.pop(ENGLISH_COLUMN)
        shown.insert(list(shown.columns).index(QUOTE_COLUMN) + 1,
                     ENGLISH_COLUMN, english)
    shown.insert(0, label, False)
    edited = st.data_editor(
        shown, width="stretch", hide_index=True, key=key,
        disabled=[c for c in shown.columns if c != label],
        column_config=dict(
            _columns(st), **(extra or {}),
            **{label: st.column_config.CheckboxColumn(
                label, width="small",
                help=help or "Tick to pull the endpoint findings and the "
                             "committee's reasoning for this appraisal in "
                             "below the table")}))
    return edited[edited[label]]


def _pieces(text, size=1500):
    """A passage as one-line, sentence-aligned pieces: the translator
    answers one line per line, so a paragraph break or a long reasoning
    section must not reach it whole."""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(flat) <= size:
        return [flat] if flat else []
    out, current = [], ""
    for sentence in re.split(r"(?<=[.;:!?])\s+", flat):
        if current and len(current) + 1 + len(sentence) > size:
            out.append(current)
            current = sentence
        else:
            current = (current + " " + sentence).strip()
    if current:
        out.append(current)
    return out


def detail_english(st, texts):
    """original -> English for the findings a tick opens (G-BA endpoints
    and reasoning, HAS study-design quotes): the same cached, batched
    translation as the comparator passages. A passage is only given if
    every piece of it came back."""
    if translate_live is None:
        return {}
    pieces_of = {t: _pieces(t) for t in dict.fromkeys(
        str(t) for t in texts if t and len(str(t).strip()) >= 3)}
    flat = [p for ps in pieces_of.values() for p in ps]
    if not flat:
        return {}
    try:
        with st.spinner("Translating the findings\u2026"):
            mapping = _english_for(st, flat, {})
    except Exception:
        return {}
    out = {}
    for text, pieces in pieces_of.items():
        parts = [mapping.get(p) for p in pieces]
        if pieces and all(parts):
            out[text] = " ".join(parts)
    return out


def _detail_texts(data, picked):
    """Every German or French passage the ticked rows will show."""
    texts = []
    for agency, appraisal_id in zip(picked["Agency"].astype(str),
                                    picked["Appraisal ID"].astype(str)):
        if agency == "G-BA":
            for group in gba_endpoints(data, appraisal_id):
                texts += [v for v in group.values() if v]
        elif agency == "HAS":
            found = _json_store("has_design.json").get(_key(appraisal_id))
            if found and found.get("quote"):
                texts.append(found["quote"])
    return texts


def _render_picked(st, data, picked, key, english=False):
    """Findings for every ticked row, whichever agency it came from.

    Each agency publishes a different thing, so each panel shows what that
    agency actually states rather than forcing one shape on all three:
    G-BA gives per-subgroup endpoint verdicts, NICE gives outcomes with the
    committee's treatment of them, HAS gives study design. Rendered in a
    fixed agency order so a mixed tick set reads the same way every time."""
    if not len(picked):
        return
    agency_column = picked["Agency"].astype(str)
    nice_store = _json_store("nice_endpoints.json")
    # NICE is English already, and NICE text is never sent to a model.
    mapping = detail_english(st, _detail_texts(data, picked)) if english else {}
    renderers = (
        ("G-BA", lambda aid, k: render_gba_detail(st, data, aid, k, mapping)),
        ("NICE", lambda aid, k: render_nice_detail(st, aid, k, nice_store)),
        ("HAS", lambda aid, k: render_has_detail(st, aid, k, mapping)),
    )
    seen = set()
    for agency, render_one in renderers:
        rows = picked[agency_column == agency]["Appraisal ID"]
        for appraisal_id in dict.fromkeys(rows.astype(str)):
            st.divider()
            render_one(appraisal_id, f"{key}_{_key(appraisal_id)}")
        seen.add(agency)
    others = picked[~agency_column.isin(seen)]
    if len(others):
        agencies = ", ".join(sorted(set(others["Agency"].astype(str))))
        st.caption(f"No detail panel exists for {agencies}.")


ECON_COLUMNS = ["Agency", "Appraisal ID", "Product", "Agency decision",
                "Economic evidence", "Assessed medicine, annual cost",
                "Economic headline", "Prices as of", "Source document"]


def _has_icer(appraisal_id):
    """(has a structured CEESP opinion, its base-case ICER line or '')."""
    op = has_econ_panel.opinion(appraisal_id) if has_econ_panel else None
    if not op:
        return False, ""
    try:
        _head, icers, _by_type, _apart = has_econ_panel._split(op)
        priced = [r for r in icers if has_econ_panel._num(r.get("icer")) is not None]
    except Exception:
        return True, ""
    if not priced:
        return True, ""
    first = priced[0]
    text = has_econ_panel.icer_text(first.get("icer"), first.get("outcome_unit"))
    if first.get("comparator"):
        text += f" vs {first['comparator']}"
    if len(priced) > 1:
        text += f" (+{len(priced) - 1} more)"
    return True, text


def economic_rows(matched):
    """One row per appraisal for the Economic & reimbursement side: the
    agency's decision and the economic evidence behind it."""
    rows, seen = [], set()
    locked = bool(getattr(sim, "NICE_LOCKED", False))
    for _, r in matched.iterrows():
        agency, aid = _text(r.get("Agency")), _text(r.get("Appraisal ID"))
        if not aid or (agency, aid) in seen:
            continue
        seen.add((agency, aid))
        row = {"Agency": agency, "Appraisal ID": aid, "Product": _text(r.get("Product")),
               "Agency decision": _text(r.get("Agency decision")),
               "Economic evidence": "", "Assessed medicine, annual cost": "",
               "Economic headline": "", "Prices as of": None,
               "Source document": _text(r.get("Source document")) or None}
        if agency == "G-BA" and gba_cost_panel is not None:
            a = gba_cost_panel.appraisal(aid)
            if a and a.get("annual"):
                row["Economic evidence"] = ("Full cost evidence (by hand)"
                                            if a.get("_source") == "hand"
                                            else "Full cost evidence")
                row["Assessed medicine, annual cost"] = gba_cost_panel.assessed_cost(a)
                head = gba_cost_panel.headline_row(a)
                row["Economic headline"] = (gba_cost_panel.headline_text(head) or ""
                                            if head else "")
                row["Prices as of"] = gba_cost_panel._as_date(gba_cost_panel.price_date_of(a))
        elif agency == "HAS":
            has_op, icer = _has_icer(aid)
            if has_op:
                row["Economic evidence"] = ("CEESP economic opinion, base-case ICER"
                                            if icer else "CEESP economic opinion")
                row["Economic headline"] = icer
        elif agency == "NICE" and locked:
            row["Economic evidence"] = "Locked"
        rows.append(row)
    return pd.DataFrame(rows, columns=ECON_COLUMNS)


def render_economic(st, result, key):
    """The Economic & reimbursement side of a screened list."""
    table = economic_rows(result["matched"])
    if not len(table):
        st.caption("No appraisal to show.")
        return
    bits = []
    gba = table[table["Agency"] == "G-BA"]
    has = table[table["Agency"] == "HAS"]
    if len(gba):
        bits.append(f"G-BA: {int((gba['Economic evidence'] != '').sum())} of {len(gba)} "
                    "with full cost evidence")
    if len(has):
        with_op = int((has["Economic evidence"] != "").sum())
        with_icer = int((has["Economic headline"] != "").sum())
        bits.append(f"HAS: {with_op} of {len(has)} with a CEESP economic opinion"
                    + (f", {with_icer} with a base-case ICER" if with_icer else ""))
    st.markdown(f"**{len(table)} appraisal(s)**" + (" — " + " · ".join(bits) if bits else ""))
    st.caption("What each agency decided and the economic evidence behind it: for the G-BA, "
               "the assessed medicine's annual therapy cost and its cost against the "
               "comparator the benefit verdict names; for HAS, the CEESP's economic opinion "
               "and base-case ICER. Blank means no structured economic evidence yet — the "
               "record page may still show a cost table read automatically.")
    picked = _ticked(
        st, table, f"{key}_econ_tick", label="Details",
        help="Tick to open the appraisal's economic evidence below the table",
        extra={"Prices as of": st.column_config.DateColumn("Prices as of", format="D MMM YYYY"),
               "Agency decision": st.column_config.TextColumn("Agency decision", width="medium"),
               "Economic evidence": st.column_config.TextColumn("Economic evidence",
                                                                width="medium"),
               "Assessed medicine, annual cost": st.column_config.TextColumn(
                   "Assessed medicine, annual cost", width="medium"),
               "Economic headline": st.column_config.TextColumn("Economic headline",
                                                                width="large")})
    full = set(gba[gba["Economic evidence"] != ""]["Appraisal ID"])
    ticked_gba = [aid for aid in picked[picked["Agency"] == "G-BA"]["Appraisal ID"] if aid in full]
    chosen = ticked_gba or sorted(full)
    if chosen and gba_cost_panel is not None and hasattr(gba_cost_panel, "workbook_for"):
        selection = []
        for aid in chosen:
            a = gba_cost_panel.appraisal(aid)
            selection.append((aid, gba_cost_panel.default_treatments(
                a, gba_cost_panel.headline_row(a))))
        st.download_button(
            f"\U0001F4E5 Model inputs for {len(selection)} G-BA appraisal"
            f"{'s' if len(selection) != 1 else ''} (Excel)",
            data=gba_cost_panel.workbook_for(selection),
            file_name="G-BA_model_inputs_from_list.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{key}_econ_inputs")
        st.caption(("The ticked G-BA rows" if ticked_gba else
                    "Every G-BA row with full cost evidence (tick rows to narrow it)")
                   + ": the assessed medicine and the comparator its verdict names, with "
                     "annual costs, packs and rebates, dosing, preparation and SHI services, "
                     "each row with its page.")
    for _, r in picked.iterrows():
        st.divider()
        agency, aid = r["Agency"], r["Appraisal ID"]
        st.markdown(f"**{aid} · {r['Product']}**")
        drawn = False
        if agency == "G-BA" and gba_cost_panel is not None:
            drawn = gba_cost_panel.render("G-BA", aid, expanded=True)
        elif agency == "HAS" and has_econ_panel is not None:
            drawn = has_econ_panel.render("HAS", aid, expanded=True)
        if not drawn:
            st.caption("No structured economic evidence for this appraisal yet.")


def methods_available():
    """True when the indirect comparison store is deployed and non-empty."""
    return bool(itc_chart is not None and itc_chart.load())


def _methods_used(store, agency, appraisal_id):
    """The comparison methods one appraisal actually used.

    Only the used rows: a chapter that says a network meta-analysis was
    not feasible has not used one, and listing it here would put a method
    in a screening sheet that the submission never ran."""
    if agency != "NICE" or not store or itc_chart is None:
        return ""
    key = re.sub(r"[^A-Za-z0-9]+", "", str(appraisal_id or "")).upper()
    entries = [e for e in (store.get(key) or [])
               if e.get("status") in itc_chart.DID_USE]
    names = []
    for entry in itc_chart.collapse(entries):
        name = entry.get("method", "")
        if name and name not in names:
            names.append(name)
    return "; ".join(names)


def nice_decision_group(value):
    """Which tick a NICE decision belongs to.

    "Not recommended" is tested before "Recommended" because the second is
    a substring of the first, and getting that order wrong would file
    every rejection as a recommendation."""
    text = " ".join(str(value or "").split()).lower()
    if not text:
        return ""
    for label in ("Terminated", "Not recommended", "Managed access",
                  "Only in research", "Optimised", "Recommended"):
        if any(needle in text for needle in NICE_DECISIONS[label]):
            return label
    return ""

BATCH_BUILD = "2026-12-18a"

# Matches the Platform_search sheet in the screening workbooks, so a result
# pastes straight in without re-ordering columns.
SHEET_COLUMNS = ["#", "Agency", "Appraisal ID", "Product",
                 "Indication as the agency wrote it",
                 "Agency decision",
                 "Comparison method",
                 "How many comparators",
                 "Comparator(s) recorded",
                 "Basis (scope / clinical / economic)",
                 "Source document", "Page or section",
                 # The passage is the evidence, not an annotation. In Notes
                 # it sat beside mode warnings and got truncated together
                 # with them; a reader checking a comparator against its
                 # source needs it as its own field.
                 "Quote supporting the comparator",
                 "Screening decision", "Notes"]

# After the sheet's own columns, so a result still pastes into the
# screening workbook without re-ordering: the evidence grade and its reason.
QUOTE_COLUMN = "Quote supporting the comparator"
ENGLISH_COLUMN = "Quote in English"
TRACE_COLUMNS = [ENGLISH_COLUMN, "Traceability", "Traceability note",
                 "From your row", "Asked as"]


def _graded(traces):
    """(label, note) for an appraisal row from its citations' grades: the
    weakest grade stands for the row, because one unmatched comparator is
    enough to send it to a reviewer."""
    traces = [(t, w) for t, w in traces if t]
    if not traces or not hasattr(sim, "trace_label"):
        return "", ""
    levels = [t for t, _ in traces]
    if sim.REVIEW in levels:
        level = sim.REVIEW
    elif all(t == sim.VERIFIED for t in levels):
        level = sim.VERIFIED
    else:
        level = sim.LOCATED
    notes = []
    for t, why in traces:
        if t == level and why and why not in notes:
            notes.append(why)
    return sim.trace_label(level), "; ".join(notes[:2])

# The same options the screening workbooks offer, so a decision made here
# and one made there are the same value and reconcile without mapping.
TERMINATED = re.compile(r"terminat|withdraw|suspend|superseded|replaced",
                        re.I)

# The three agencies say different things, so the filter groups outcomes by
# what they mean commercially rather than listing every raw value. The raw
# value always stays in the Agency decision column; this only decides what
# is shown.
OUTCOME_GROUPS = ("Positive", "Restricted", "Negative", "Terminated")

OUTCOME_HELP = {
    "Positive": "NICE recommended; G-BA any added benefit; HAS ASMR I-IV",
    "Restricted": "NICE optimised, managed access or only in research; "
                  "HAS ASMR V, reimbursed with no added clinical value",
    "Negative": "NICE not recommended; G-BA no added benefit proven or "
                "lesser benefit; HAS SMR insuffisant",
    "Terminated": "Terminated, withdrawn or superseded appraisals",
}

_POSITIVE_NICE = re.compile(r"^recommended", re.I)
_RESTRICTED_NICE = re.compile(r"optimis|managed access|only in research",
                              re.I)
_NEGATIVE_NICE = re.compile(r"not\s+recommended", re.I)
_POSITIVE_GBA = re.compile(r"added benefit", re.I)
_NEGATIVE_GBA = re.compile(r"no added benefit|lesser benefit", re.I)
_ASMR = re.compile(r"asmr\s*(i{1,3}|iv|v)\b", re.I)


def _groups_of(decisions, item):
    key = (item["agency"], re.sub(r"[^A-Za-z0-9]+", "", item["id"]).upper())
    return outcome_groups(item["agency"], decisions.get(key, ""))


def outcome_groups(agency, decision):
    """Which outcome groups a decision falls in - possibly more than one.

    A G-BA resolution carrying "Considerable added benefit; No added
    benefit proven" across its subgroups genuinely is both, and collapsing
    it to one would hide the subgroup split that makes it interesting."""
    text = str(decision or "")
    if not text.strip():
        return set()
    found = set()
    if TERMINATED.search(text):
        found.add("Terminated")
    if agency == "NICE":
        if _NEGATIVE_NICE.search(text):
            found.add("Negative")
        elif _POSITIVE_NICE.search(text):
            found.add("Positive")
        if _RESTRICTED_NICE.search(text):
            found.add("Restricted")
    elif agency == "G-BA":
        if _NEGATIVE_GBA.search(text):
            found.add("Negative")
        # Checked after the negative test and on the remaining text, so
        # that "No added benefit proven" is not also read as positive.
        if _POSITIVE_GBA.search(_NEGATIVE_GBA.sub("", text)):
            found.add("Positive")
    else:
        if re.search(r"smr\s+insuffisant", text, re.I):
            found.add("Negative")
        for grade in _ASMR.findall(text):
            if grade.upper() == "V":
                found.add("Restricted")
            else:
                found.add("Positive")
    return found

DECISIONS = ["Include",
             "Exclude: population",
             "Exclude: intervention",
             "Exclude: no comparator recorded",
             "Exclude: record type",
             "Exclude: withdrawn, superseded or terminated",
             "Exclude: duplicate of another record",
             "Unclear: cannot tell from the record"]

MOLECULE_HINTS = ("molecule", "drug", "product", "intervention", "inn",
                  "generic", "substance", "compound", "active")
INDICATION_HINTS = ("indication", "population", "disease", "condition",
                    "tumour", "tumor", "setting")
ID_HINTS = ("appraisal", "ta number", "ta_id", "reference", "guidance",
            "id", "code", "beschluss", "avis")

AGENCY_OF_FIELD = {"comparator_gba": "G-BA", "comparator_has": "HAS",
                   "comparator_nice": "NICE"}

FRAME_OF_AGENCY = {"G-BA": "gba", "HAS": "has", "NICE": "nice"}

INDICATION_COLUMN = {"G-BA": "appraised_indication", "HAS": "indication",
                     "NICE": "indication"}

ALL_AGENCIES = ("NICE", "G-BA", "HAS")

# The identifier formats the three corpora actually use: TA1206, D-624,
# CT-15634, HAS-c_12345. Recognised by shape wherever they appear, so an
# identifier pasted into a molecule column is still read as an identifier
# rather than searched for as a drug name and reported as not found.
ID_PATTERN = re.compile(
    r"^(?:ta|hst|gid[-\s]?ta|d|ct|has[-\s]?c)[-_\s]?\d+$", re.I)


def looks_like_id(value):
    return bool(ID_PATTERN.match(str(value or "").strip()))


# "See NICE guidance evidence/committee discussion" is the placeholder on
# 1,222 of 1,442 NICE rows - the gap the committee-text extraction exists to
# fill. It is not a comparator and must never reach a screening sheet as
# one.
NICE_PLACEHOLDER = re.compile(
    r"^\s*(?:see\s+(?:the\s+)?(?:nice\s+)?(?:scope|guidance|committee)"
    r"\b.*|not\s+(?:stated|reported|specified)|n/?a|none|unknown|tbc)\s*$",
    re.I)


def read_table(buffer, name=""):
    """A CSV or Excel upload as a DataFrame, with every value a string.

    Appraisal identifiers are the reason for the dtype: read as numbers,
    "1206" loses its leading context and TA1206 never matches."""
    lowered = str(name).lower()
    if lowered.endswith((".xlsx", ".xlsm", ".xls")):
        frame = pd.read_excel(buffer, dtype=str)
    else:
        try:
            frame = pd.read_csv(buffer, dtype=str)
        except UnicodeDecodeError:
            buffer.seek(0)
            frame = pd.read_csv(buffer, dtype=str, encoding="latin-1")
    frame = frame.fillna("")
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame


def pasted_frame(text):
    """A typed or pasted list as a one-column frame.

    Split on newlines, commas and semicolons, so a column copied out of
    Excel and a comma-separated line both work."""
    parts = [p.strip() for p in re.split(r"[\r\n;,]+", str(text or ""))]
    return pd.DataFrame({"Search": [p for p in parts if p]})


def _score(column, hints):
    text = str(column).strip().lower()
    for position, hint in enumerate(hints):
        if text == hint:
            return 100 - position
        if hint in text:
            return 50 - position
    return 0


def guess_columns(frame):
    """Best guess at which uploaded column holds what.

    A guess, not a decision - the caller shows it and lets the person
    correct it, because a wrong molecule column silently screens the
    wrong list."""
    out = {}
    for field, hints in (("molecule", MOLECULE_HINTS),
                         ("indication", INDICATION_HINTS),
                         ("appraisal_id", ID_HINTS)):
        best, best_score = "", 0
        for column in frame.columns:
            value = _score(column, hints)
            if value > best_score:
                best, best_score = column, value
        out[field] = best
    # One column cannot be two things. The molecule column wins ties
    # because a list with no molecule is not a screening list at all.
    if out["indication"] and out["indication"] == out["molecule"]:
        out["indication"] = ""
    if out["appraisal_id"] in (out["molecule"], out["indication"]):
        out["appraisal_id"] = ""
    return out


def _decision_index(data):
    """Each agency's own verdict, keyed by appraisal.

    G-BA records a benefit extent per patient subgroup, not per appraisal,
    and one resolution routinely carries several. The distinct values are
    kept together rather than the first one taken, because an appraisal
    that proved considerable added benefit in one subgroup and none in
    another is the case an analyst most needs to see whole."""
    out = {}
    nice = (data or {}).get("nice")
    if nice is not None and "decision_simple" in getattr(nice, "columns", []):
        for _, row in nice.iterrows():
            aid = re.sub(r"[^A-Za-z0-9]+", "",
                         str(row.get("appraisal_id", ""))).upper()
            value = _clean(row.get("decision_simple"))
            if aid and value:
                out[("NICE", aid)] = value

    gba = (data or {}).get("gba")
    if gba is not None and "benefit_extent" in getattr(gba, "columns", []):
        buckets = {}
        for _, row in gba.iterrows():
            aid = re.sub(r"[^A-Za-z0-9]+", "",
                         str(row.get("appraisal_id", ""))).upper()
            value = _clean(row.get("benefit_extent"))
            if aid and value and value.lower() not in ("nan", "none"):
                seen = buckets.setdefault(aid, [])
                if value not in seen:
                    seen.append(value)
        for aid, values in buckets.items():
            out[("G-BA", aid)] = "; ".join(values[:4])

    has = (data or {}).get("has")
    if has is not None and "appraisal_id" in getattr(has, "columns", []):
        for _, row in has.iterrows():
            aid = re.sub(r"[^A-Za-z0-9]+", "",
                         str(row.get("appraisal_id", ""))).upper()
            if not aid:
                continue
            smr = _clean(row.get("SMR_rating"))
            asmr = _clean(row.get("ASMR_rating"))
            parts = [f"SMR {smr}" if smr else "",
                     f"ASMR {asmr}" if asmr else ""]
            value = "; ".join(p for p in parts if p)
            if value:
                out[("HAS", aid)] = value
    return out


def _record_index(data):
    """appraisal id (normalised) -> (agency, row) for all three agencies."""
    out = {}
    for agency, key in FRAME_OF_AGENCY.items():
        frame = (data or {}).get(key)
        if frame is None or "appraisal_id" not in getattr(frame, "columns",
                                                          []):
            continue
        for _, row in frame.iterrows():
            aid = re.sub(r"[^A-Za-z0-9]+", "",
                         str(row.get("appraisal_id", ""))).upper()
            if aid and aid not in out:
                out[aid] = (agency, row)
    return out


CLEAR_BASIS = ("scope", "clinical", "economic", "designated (zvt)",
               "agency conclusion (asmr)")

REVIEW_REASONS = [
    ("the basis of the comparator is unclear",
     lambda r: not any(b in str(r.get(
         "Basis (scope / clinical / economic)", "")).lower()
         for b in CLEAR_BASIS)),
    # Only where the comparator was read out of prose. The G-BA publishes
    # its zVT as a field: a missing passage there costs a page citation,
    # not the fact itself, and flagging all 32 of them would bury the most
    # authoritative comparators in the platform under a review queue.
    ("no supporting passage was captured",
     lambda r: r.get("Agency") != "G-BA"
     and not str(r.get("Quote supporting the comparator", "")).strip()),
    ("the indication could not be applied to this agency",
     lambda r: "indication not applied" in str(r.get("Notes", "")).lower()),
    ("matched as a drug class, not this exact molecule",
     lambda r: "matched as a drug class" in str(r.get("Notes", "")).lower()),
    ("a trial comparator, not one the agency required",
     lambda r: "trial section" in str(r.get(
         "Basis (scope / clinical / economic)", "")).lower()),
    ("the supporting evidence could not be matched to the comparator",
     lambda r: "Requires review" in str(r.get("Traceability", ""))),
]


def review_reason(row):
    """Why a matched row needs a human eye before it is used, or "".

    Everything the platform cannot stand behind on its own goes here
    rather than into the included table. A row with no passage, or whose
    basis could not be read, is not wrong - it is unverified, and those
    are different things that an analyst needs kept apart."""
    hits = [why for why, test in REVIEW_REASONS if test(row)]
    return "; ".join(hits)


def split_results(matched):
    """(included, needs review) from the matched rows."""
    if matched is None or not len(matched):
        empty = matched if matched is not None else pd.DataFrame()
        return empty, empty
    reasons = matched.apply(review_reason, axis=1)
    flagged = matched.copy()
    flagged.insert(len(flagged.columns), "Why it needs review", reasons)
    included = flagged[reasons == ""].drop(columns=["Why it needs review"])
    review = flagged[reasons != ""]
    return included, review


# Words that join a regimen rather than name anything in it. Dropped from
# both sides so "Pomalidomide plus dexamethasone" matches "Dexamethasone
# plus Pomalidomide": a comparator is a set of ingredients, and the order
# an agency happens to write them in carries no meaning.
JOINERS = {"plus", "and", "with", "the", "alone", "monotherapy", "therapy",
           "combination", "association", "und", "mit", "oder", "avec",
           "seul", "seule", "een", "der", "des", "les", "las"}


def _letters(text):
    """Content words of a comparator, accents folded.

    HAS writes dexaméthasone where NICE writes dexamethasone. Without
    folding, the same drug fails to match itself across two agencies."""
    import unicodedata
    flat = unicodedata.normalize("NFKD", str(text or "").lower())
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]{3,}", flat)
            if w not in JOINERS}


def comparator_query(text):
    """A comparator filter as alternatives of required words.

    "A plus B OR C" means every record naming both A and B, plus every
    record naming C. Splitting on OR first keeps the two independent."""
    out = []
    for part in re.split(r"\s+OR\s+|\s*\|\s*", str(text or ""), flags=re.I):
        words = _letters(part)
        if words:
            out.append(words)
    return out


def query_matches(name, query):
    """True when a comparator satisfies any alternative in the query."""
    if not query:
        return True
    have = _letters(name)
    return any(words <= have for words in query)


def _fold(name):
    """One comparator's identity, ignoring case, plural and punctuation.

    "TNF-alpha inhibitor", "TNF-alpha inhibitors" and "Tnf-Alpha
    Inhibitors" are one comparator written three ways, and listing all
    three makes an appraisal look like it had more comparators than it
    did."""
    text = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    words = [w[:-1] if len(w) > 4 and w.endswith("s") else w
             for w in text.split()]
    return " ".join(words)


def dedupe(names):
    """Distinct comparators, first spelling kept."""
    seen, out = set(), []
    for name in names:
        text = " ".join(str(name or "").split())
        key = _fold(text)
        if text and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def _clean(value, limit=0):
    text = " ".join(str(value or "").split())
    return text[:limit] if limit and len(text) > limit else text


def _by_appraisal(report, keep_ids=None):
    """Comparator rows from a report, regrouped one entry per appraisal.

    The panel lists comparators and their sources; a screening sheet lists
    appraisals and their comparators. Same facts, transposed."""
    found = {}
    for field, agency in AGENCY_OF_FIELD.items():
        for entry in report.get(field) or []:
            name = _clean(entry.get("comparator"))
            if not name:
                continue
            if agency == "NICE" and NICE_PLACEHOLDER.match(name):
                continue
            for source in entry.get("sources") or []:
                aid = str(source.get("id") or "").strip()
                if not aid:
                    continue
                norm = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
                if keep_ids is not None and norm not in keep_ids:
                    continue
                basis = _clean(source.get("basis"))
                where = ""
                if pico_panel is not None:
                    where = pico_panel._where_text(source, {}, basis, agency)
                bucket = found.setdefault((agency, norm), {
                    "agency": agency, "id": aid, "url": "",
                    "comparators": [], "basis": [], "where": [],
                    "quotes": [], "traces": []})
                bucket["traces"].append((source.get("trace"),
                                         source.get("trace_why")))
                bucket["url"] = bucket["url"] or _clean(source.get("url"))
                bucket["comparators"].append(name)
                for store, value in (("basis", basis), ("where", where)):
                    if value and value not in bucket[store]:
                        bucket[store].append(value)
                quote = _clean(source.get("passage"), 300)
                if quote and quote not in bucket["quotes"]:
                    bucket["quotes"].append(quote)
    return list(found.values())


def direct_entry(data, merged, agency, row):
    """Everything recorded against one named appraisal, read off the record.

    A named appraisal is not a ranked search and must not be answered with
    one: tally cites at most twelve appraisals per comparator, so an
    appraisal sharing a common zVT with fifty others falls outside the
    citation list and comes back as "no comparator recorded" when its
    resolution states one plainly."""
    aid = str(row.get("appraisal_id", ""))
    norm = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
    url = _clean(row.get("resolution_source_url")
                 or row.get("official_source_url") or "")
    bucket = {"agency": agency, "id": aid, "url": url, "comparators": [],
              "basis": [], "where": [], "quotes": [], "traces": []}

    def grade(source, index, name):
        # The same grading the panel applies, so a named appraisal and a
        # searched one carry the same verdict on the same evidence.
        if hasattr(sim, "trace_source"):
            sim.trace_source(source, index, name)
            bucket["traces"].append((source.get("trace"),
                                     source.get("trace_why")))
        return source

    if agency == "G-BA":
        text = _clean(row.get("comparator_therapy"))
        if text:
            bucket["comparators"].append(text)
            bucket["basis"].append("designated (zVT)")
            located = sim.locate_page(data.get("gba_pages") or {}, aid,
                                      text) or {}
            cited = grade({"id": aid, "url": located.get("url") or url,
                           "page": located.get("page"),
                           "passage": located.get("passage", "")},
                          data.get("gba_pages") or {}, text)
            page = cited.get("page")
            bucket["where"].append(
                f"page {int(page)}" if page
                else "zVT section of the resolution")
            bucket["url"] = cited.get("url") or bucket["url"]
            quote = _clean(located.get("passage"), 300)
            if quote:
                bucket["quotes"].append(quote)
    elif agency == "HAS":
        for name in (merged.get(norm) or {}):
            bucket["comparators"].append(_clean(name))
            basis = (sim.BASIS.get(norm) or {}).get(name, "")
            if basis and basis not in bucket["basis"]:
                bucket["basis"].append(basis)
            quote = _clean((sim.QUOTES.get(norm) or {}).get(name, ""), 300)
            if quote:
                bucket["quotes"].append(quote)
            bucket["where"].append("SMR/ASMR conclusion")
            grade({"id": aid, "url": url,
                   "passage": ("[Not located in the linked document] "
                               + quote) if quote else ""},
                  data.get("has_pages") or {}, name)
    else:
        for item in ((data.get("nice_extracted") or {}).get(norm)
                     or (data.get("nice_extracted") or {}).get(aid) or []):
            name = _clean(item.get("comparator"))
            if not name or NICE_PLACEHOLDER.match(name):
                continue
            bucket["comparators"].append(name)
            for store, value in (("basis", _clean(item.get("basis"))),
                                 ("where", _clean(item.get("section")))):
                if value and value not in bucket[store]:
                    bucket[store].append(value)
            quote = _clean(item.get("quote"), 300)
            if quote:
                bucket["quotes"].append(quote)
            bucket["url"] = bucket["url"] or _clean(item.get("url"))
            grade({"id": aid, "url": _clean(item.get("url")) or url,
                   "section": _clean(item.get("section")),
                   "passage": _clean(item.get("quote"))}, None, name)

    bucket["comparators"] = dedupe(bucket["comparators"])
    bucket["where"] = bucket["where"][:3]
    return bucket if bucket["comparators"] else None


def _ask(data, comparators, molecule, indication, population, top, memo):
    """One simulate call per distinct question, cached across input rows.

    The indication is also fed to the population narrowing. simulate only
    reads `indication` when it has to fall back to analogue matching, so a
    row asking for pembrolizumab in NSCLC would otherwise come back with
    every pembrolizumab appraisal across every tumour type - which is the
    wrong answer to a screening question, and a confident-looking one."""
    narrowing = " ".join(x for x in (population, indication) if x).strip()
    key = (molecule.lower(), indication.lower(), narrowing.lower())
    if key not in memo:
        memo[key] = sim.simulate(data, comparators,
                                 drug=molecule or None,
                                 indication=indication or None,
                                 top=top,
                                 population=narrowing or None)
    return memo[key]


def screen(data, comparators, frame, mapping, population="", top=8,
           allow_analogue=False, max_per_row=40, agencies=None,
           comparator_contains="", default_indication="", outcomes=None,
           nice_decisions=None):
    """Screen an uploaded list against the three agencies.

    Returns matched rows in the screening-sheet shape and, separately,
    every input row that produced nothing with the reason why. The
    unmatched list is not a diagnostic - it is half the output. A firm
    uploading 40 molecules needs to see which 12 the corpus does not
    cover, or it will read 28 results as complete."""
    index = _record_index(data)
    decisions = _decision_index(data)
    wanted_outcomes = set(outcomes or OUTCOME_GROUPS)
    # Applies to NICE rows only. G-BA and HAS have no equivalent vocabulary
    # and pass through untouched rather than being filtered by a tick that
    # cannot mean anything for them.
    wanted_nice = set(nice_decisions) if nice_decisions else None
    methods = itc_chart.load() if itc_chart is not None else {}
    rows, unmatched, memo = [], [], {}
    counter = 0
    emitted = set()
    wanted_agencies = set(agencies or ALL_AGENCIES)
    query = comparator_query(comparator_contains)
    needle = _clean(comparator_contains)
    # Populates sim.QUOTES and sim.BASIS, which direct_entry reads for HAS.
    merged = sim.merged_has_comparators(comparators, data.get("has"))

    for position, record in frame.iterrows():
        line = int(position) + 2
        molecule = _clean(record.get(mapping.get("molecule"), ""))
        # A typed indication applies to the whole run. A file carrying its
        # own indication column is more specific, so it wins per row, and
        # the typed one fills the rows where that column is blank.
        row_indication = _clean(record.get(mapping.get("indication"), ""))
        indication = row_indication or _clean(default_indication)
        given_id = _clean(record.get(mapping.get("appraisal_id"), ""))
        # An identifier is recognised by its shape wherever it was typed.
        # People paste a column of TA numbers under a heading like "Drug",
        # and mapping it as a molecule turns every one of them into "not
        # found" for a reason that has nothing to do with coverage.
        if not given_id and looks_like_id(molecule):
            given_id, molecule = molecule, ""
        asked = molecule or given_id or indication
        if not asked:
            continue

        keep_ids, mode_note, direct = None, "", None
        if given_id:
            norm = re.sub(r"[^A-Za-z0-9]+", "", given_id).upper()
            hit = index.get(norm)
            if not hit:
                unmatched.append({"Row": line, "Asked as": given_id,
                                  "Why": "no appraisal with that identifier "
                                         "in the corpus"})
                continue
            if hit[0] == "NICE" and getattr(sim, "NICE_LOCKED", False):
                unmatched.append({"Row": line, "Asked as": given_id,
                                  "Why": "NICE is locked until the NICE "
                                         "licence is in place"})
                continue
            keep_ids = {norm}
            if not molecule:
                molecule = _clean(hit[1].get("generic_name", ""))
            mode_note = f"looked up {given_id}"
            direct = direct_entry(data, merged, hit[0], hit[1])

        if given_id:
            # Answered off the record itself, not through the ranked
            # search above. No simulate call, no truncation, and the
            # answer is about the appraisal that was asked for.
            if direct is None:
                others = 0
                if molecule:
                    try:
                        others = len(_by_appraisal(
                            _ask(data, comparators, molecule, indication,
                                 population, top, memo)))
                    except Exception:
                        others = 0
                if hit[0] == "NICE" and not (data.get("nice_extracted")
                                             or {}):
                    # Distinct from "this appraisal states none". The
                    # store being absent is a deployment fault, and
                    # reporting it as missing coverage would send someone
                    # looking in the wrong place.
                    unmatched.append({
                        "Row": line, "Asked as": asked,
                        "Why": "the NICE comparator extraction is not "
                               "loaded in this deployment "
                               "(nice_comparators.json)"})
                    continue
                why = f"{given_id} records no comparator"
                if others:
                    why += (f"; {others} other appraisal(s) of {molecule} "
                            "do — search the molecule instead")
                unmatched.append({"Row": line, "Asked as": asked,
                                  "Why": why})
                continue
            report, found, mode = {}, [direct], "precedent"
        elif not molecule:
            unmatched.append({"Row": line, "Asked as": asked,
                              "Why": "no molecule or drug class given, and "
                                     "indication alone is not screened in "
                                     "batch"})
            continue
        else:
            try:
                report = _ask(data, comparators, molecule, indication,
                              population, top, memo)
            except Exception as exc:
                unmatched.append({
                    "Row": line, "Asked as": asked,
                    "Why": f"search failed: {type(exc).__name__}"})
                continue
            mode = report.get("mode")
            found = None

        if mode == "analogue" and not allow_analogue:
            # Deliberately not a silent substitution. An analogue result
            # answers a different question from the one the row asked, and
            # pasting it into a screening sheet as though it were a hit is
            # the failure this feature exists to avoid.
            unmatched.append({
                "Row": line, "Asked as": asked,
                "Why": "no appraisal names this molecule; only similar "
                       "products were found"})
            continue

        if found is None:
            found = _by_appraisal(report, keep_ids)
        before_filters = len(found)
        if wanted_agencies != set(ALL_AGENCIES):
            found = [f for f in found if f["agency"] in wanted_agencies]
        if query:
            found = [f for f in found
                     if any(query_matches(c, query)
                            for c in f["comparators"])]
        if wanted_nice is not None:
            found = [f for f in found
                     if f["agency"] != "NICE"
                     or nice_decision_group(decisions.get(
                         ("NICE", re.sub(r"[^A-Za-z0-9]+", "", f["id"])
                          .upper()), "")) in wanted_nice]
        if wanted_outcomes != set(OUTCOME_GROUPS):
            # An appraisal with no recorded decision is kept rather than
            # dropped: the filter is about outcomes, and "not recorded" is
            # not an outcome. Dropping it would hide records silently.
            found = [f for f in found
                     if not _groups_of(decisions, f)
                     or (_groups_of(decisions, f) & wanted_outcomes)]
        if before_filters and not found:
            # Separated from a genuine miss: the corpus had something, the
            # filters excluded it. Reporting both the same way would make a
            # tick box look like missing coverage.
            bits = []
            if wanted_agencies != set(ALL_AGENCIES):
                bits.append("agency filter")
            if query:
                bits.append(f"comparator filter {comparator_contains!r}")
            if wanted_outcomes != set(OUTCOME_GROUPS):
                bits.append("outcome filter")
            if wanted_nice is not None:
                bits.append("NICE decision filter")
            why = (f"{before_filters} appraisal(s) found, all excluded "
                   f"by the {' and '.join(bits)}")
            if query:
                # Say what was actually there. "Nothing found" and "found,
                # but your text did not match these" are different answers,
                # and only one of them tells you what to type instead.
                had = []
                for item in _by_appraisal(report, keep_ids) \
                        if not given_id else [direct]:
                    for name in (item or {}).get("comparators", []):
                        if name not in had:
                            had.append(name)
                if had:
                    why += (". Comparators on those appraisals: "
                            + "; ".join(had[:8])
                            + ("; …" if len(had) > 8 else ""))
            unmatched.append({"Row": line, "Asked as": asked, "Why": why})
            continue
        if not found:
            counts = report.get("counts") or {}
            reached = sum(int(v or 0) for v in counts.values())
            if reached:
                why = (f"{reached} appraisal(s) matched but none carries an "
                       "extracted comparator")
            else:
                why = "no appraisal matched"
            unmatched.append({"Row": line, "Asked as": asked, "Why": why})
            continue

        if len(found) > max_per_row:
            found = found[:max_per_row]
            mode_note = (mode_note + "; " if mode_note else "") + \
                f"first {max_per_row} appraisals only"

        # An agency whose indications are not in English cannot be narrowed
        # by an English one, so simulate leaves it whole and names it. In a
        # screening sheet that silently puts a colorectal appraisal under a
        # lung query, so the rows carry the warning with them.
        narrowing = report.get("population_filter") or {}
        left_whole = set(narrowing.get("unnarrowed") or []) \
            if narrowing.get("phrase") else set()

        for item in found:
            agency = item["agency"]
            key = FRAME_OF_AGENCY.get(agency)
            record_row = index.get(
                re.sub(r"[^A-Za-z0-9]+", "", item["id"]).upper())
            agency_row = record_row[1] if record_row else None
            counter += 1
            # Prefilled only where the exclusion is a fact already on the
            # record, never where it is a judgement against criteria this
            # tool has not seen. Include, and exclusions on population or
            # intervention, stay blank for the analyst.
            decision = ""
            seen_key = (agency, item["id"].strip().upper())
            if seen_key in emitted:
                decision = "Exclude: duplicate of another record"
            elif agency_row is not None and TERMINATED.search(
                    str(agency_row.get("decision_simple", "") or "")):
                decision = "Exclude: withdrawn, superseded or terminated"
            emitted.add(seen_key)

            # Notes now carries only the warnings. The passage moved to its
            # own column, and repeating it here would push a mode warning
            # past the 500-character cut on exactly the rows that need it.
            note = ""
            if mode == "class":
                note = (note + " | " if note else "") + "matched as a drug "\
                    "class, not this exact molecule"
            if agency in left_whole:
                note = (note + " | " if note else "") + (
                    f"indication not applied — {agency} indications "
                    "could not be separated by those terms, so this row may "
                    "be a different setting")
            if mode_note:
                note = (note + " | " if note else "") + mode_note
            rows.append({
                "#": counter,
                "Agency": agency,
                "Appraisal ID": item["id"],
                "Product": _clean(agency_row.get("generic_name", ""))
                if agency_row is not None else molecule,
                "Indication as the agency wrote it":
                    _clean(agency_row.get(INDICATION_COLUMN[agency], ""), 300)
                    if agency_row is not None else "",
                "Agency decision": decisions.get(
                    (agency, re.sub(r"[^A-Za-z0-9]+", "",
                                    item["id"]).upper()), ""),
                # NICE only: the method store is built from NICE committee
                # chapters. Blank on a G-BA or HAS row means not extracted
                # for that agency, not that no method was used.
                "Comparison method": _methods_used(methods, agency,
                                                   item["id"]),
                # Newline-separated, not a semicolon run-on. Excel and the
                # results table both wrap on newlines, so eleven
                # comparators read as eleven lines instead of one
                # unreadable paragraph in a cell.
                "Comparator(s) recorded": "\n".join(
                    dedupe(item["comparators"])),
                "How many comparators": len(dedupe(item["comparators"])),
                "Basis (scope / clinical / economic)":
                    "; ".join(item["basis"]),
                "Source document": item["url"],
                "Page or section": "; ".join(item["where"][:3]),
                "Quote supporting the comparator":
                    "\n".join(item["quotes"][:2]),
                "Screening decision": decision,
                "Notes": note[:500],
                # Filled in render() when English is asked for: screen()
                # itself makes no model call.
                ENGLISH_COLUMN: "",
                "Traceability": _graded(item.get("traces") or [])[0],
                "Traceability note": _graded(item.get("traces") or [])[1],
                "From your row": line,
                "Asked as": asked,
            })

    matched = pd.DataFrame(rows, columns=SHEET_COLUMNS + TRACE_COLUMNS) \
        if rows else pd.DataFrame(columns=SHEET_COLUMNS + TRACE_COLUMNS)
    missing = pd.DataFrame(unmatched, columns=["Row", "Asked as", "Why"]) \
        if unmatched else pd.DataFrame(columns=["Row", "Asked as", "Why"])
    asked_rows = len(matched["From your row"].unique()) + len(missing)
    return {
        "matched": matched,
        "unmatched": missing,
        "stats": {
            "input_rows": int(asked_rows),
            "rows_with_results": int(len(matched["From your row"].unique())),
            "rows_without": int(len(missing)),
            "appraisals": int(len(matched)),
            "agencies": sorted(matched["Agency"].unique().tolist())
            if len(matched) else [],
        },
    }


def _render_suggestions(st, result, criteria, ask, key):
    """Opt-in eligibility suggestions over the rows just returned."""
    st.divider()
    st.markdown("**Screen against your PICOS**")
    if ask is None:
        # Set by the app when a licence, not a missing key, is the reason.
        # Saying "needs an API key" when the real answer is a licence sends
        # someone to fix the wrong thing.
        st.caption(AI_NOTE or "Needs an ANTHROPIC_API_KEY in this app's "
                              "Streamlit secrets.")
        return
    if not criteria.strip():
        st.caption("Paste your eligibility criteria above and this will "
                   "suggest a decision for each record returned.")
        return
    st.caption("Suggestions only. Your own Screening decision column stays "
               "empty, and the export carries an Agreement formula so "
               "screening as you normally would measures how often these "
               "are right. Nothing here has been validated yet — treat "
               "a suggestion as a starting point, not a verdict.")
    frame = result["matched"]
    already = ("Suggested decision" in frame.columns
               and (frame["Suggested decision"] != "").any())
    pressed = st.button("Suggest a decision for each record",
                        key=f"{key}_suggest")
    if pressed:
        status = st.empty()
        frame, errors = suggest_decisions(
            result["matched"], criteria, ask,
            progress=lambda i, n: status.caption(
                f"Screening batch {i} of {n}..."))
        status.empty()
        for message in errors:
            st.warning(message)
        result["matched"] = frame
        st.session_state["_batch_last_result"] = result
    elif not already:
        return
    # Suggestions already made are redrawn rather than recomputed. They
    # cost an API call each, so a rerun caused by a chat question must not
    # quietly buy them again.

    filled = frame[frame["Suggested decision"] != ""]
    if not len(filled):
        st.warning("No suggestions came back.")
        return
    counts = filled["Suggested decision"].value_counts()
    st.caption(f"{len(filled)} of {len(frame)} records screened: "
               + ", ".join(f"{n}× {d}" for d, n in counts.items()))
    st.dataframe(
        filled[["Agency", "Appraisal ID", "Product", "Agency decision",
                "Suggested decision", "Why (suggested)"]],
        width="stretch", hide_index=True)
    st.download_button(
        "\U0001F4E5 Download with suggestions",
        data=to_workbook(result),
        file_name=f"HTA_precedent_screen_suggestions_{__import__('datetime').date.today().isoformat()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
        key=f"{key}_download_suggested")


NOTE = re.compile(r"^\s*\[[^\]]*\]\s*")


def _passages(cell):
    """The separate passages in a quote cell, without the platform's own
    bracketed note, which is English already."""
    out = []
    for part in str(cell or "").split("\n"):
        body = NOTE.sub("", part).strip()
        if len(body) >= 3:
            out.append(body)
    return out


ENGLISH_WORDS = re.compile(
    r"\b(?:the|and|with|for|of|after|who|have|has|or|nor|an|to|is|are|not|"
    r"each|which|that|been|received|appropriate)\b", re.I)
OTHER_WORDS = re.compile(
    r"\b(?:der|die|das|und|mit|für|nach|oder|bei|les|des|avec|pour|dans|"
    r"une|du|au|aux|est|sont)\b", re.I)


def _looks_english(text):
    """G-BA publishes some resolutions in English (the _EN.pdf files), so
    a G-BA passage can already be English and needs no call."""
    english = len(ENGLISH_WORDS.findall(text))
    other = len(OTHER_WORDS.findall(text))
    return english >= 2 and english >= 3 * other


def _english_for(st, passages, status):
    """original -> English for every passage: cached ones first, the rest
    in parallel batches so a long list is not translated one call at a
    time. Falls back to translate_many if translate_live is older."""
    tl = translate_live
    unique = list(dict.fromkeys(p for p in passages if len(p) >= 3))
    status["requested"] = len(unique)
    english = {p: p for p in unique if _looks_english(p)}
    unique = [p for p in unique if p not in english]
    needed = ("_call", "_key", "_api_key", "_prebuilt", "MAX_ITEMS",
              "MAX_CHARS")
    if not all(hasattr(tl, name) for name in needed):
        out = {}
        for _ in range(8):
            todo = [p for p in unique if p not in out]
            if not todo:
                break
            got = tl.translate_many(st, todo, {})
            if not set(got) - set(out):
                break
            out.update(got)
        return {**english, **out}
    out, pending = dict(english), []
    for body in unique:
        hit = None
        try:
            hit = tl._prebuilt(body) or st.session_state.get(tl._key(body))
        except Exception:
            hit = None
        if hit:
            out[body] = hit
        else:
            pending.append(body)
    if not pending:
        return out
    api_key = tl._api_key(st)
    if not api_key:
        status["error"] = ("ANTHROPIC_API_KEY is not reaching st.secrets, "
                           "so the passages could not be translated")
        return out
    batches, batch, size = [], [], 0
    for body in pending:
        if batch and (len(batch) >= tl.MAX_ITEMS
                      or size + len(body) > tl.MAX_CHARS):
            batches.append(batch)
            batch, size = [], 0
        batch.append(body)
        size += len(body)
    if batch:
        batches.append(batch)
    if len(batches) > 8:
        status["capped"] = sum(len(b) for b in batches[8:])
        batches = batches[:8]
    from concurrent.futures import ThreadPoolExecutor
    failed = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(tl._call, api_key, b) for b in batches]
        for job in jobs:
            try:
                fresh = job.result()
            except Exception as exc:
                failed.append(type(exc).__name__)
                continue
            for body, english in fresh.items():
                out[body] = english
                try:
                    st.session_state[tl._key(body)] = english
                except Exception:
                    pass
    if failed:
        status["error"] = (f"{len(failed)} of {len(batches)} translation "
                           f"call(s) failed ({', '.join(sorted(set(failed)))})")
    return out


def _english_cell(cell, mapping):
    """The quote cell in English, passage by passage, keeping the
    platform's note in front of any passage that carried one."""
    out = []
    for part in str(cell or "").split("\n"):
        note = NOTE.match(part)
        body = NOTE.sub("", part).strip()
        english = mapping.get(body)
        if english:
            out.append((note.group(0).strip() + " " if note else "")
                       + english)
    return "\n".join(out)


PASSAGE_COLUMNS = ["Agency", "Appraisal ID", "Comparator(s) recorded",
                   "Language", "Original passage", "English",
                   "Traceability", "Source document"]


def passage_table(result):
    """Every German and French passage beside its English, one row per
    passage. The quote cell can hold two passages; here each has its own
    row, so an original is never more than one cell away from its English."""
    matched = (result or {}).get("matched")
    mapping = (result or {}).get("english_map") or {}
    rows = []
    if matched is None or not len(matched) or QUOTE_COLUMN not in matched:
        return pd.DataFrame(columns=PASSAGE_COLUMNS)
    for _, record in matched.iterrows():
        agency = str(record.get("Agency", ""))
        if agency not in ("G-BA", "HAS"):
            continue
        for part in str(record.get(QUOTE_COLUMN) or "").split("\n"):
            note = NOTE.match(part)
            body = NOTE.sub("", part).strip()
            if len(body) < 3:
                continue
            english = mapping.get(body, "")
            if english and note:
                english = note.group(0).strip() + " " + english
            rows.append({
                "Agency": agency,
                "Appraisal ID": record.get("Appraisal ID", ""),
                "Comparator(s) recorded": record.get(
                    "Comparator(s) recorded", ""),
                "Language": ("English" if _looks_english(body) else
                             "German" if agency == "G-BA" else "French"),
                "Original passage": part.strip(),
                "English": english,
                "Traceability": record.get("Traceability", ""),
                "Source document": record.get("Source document", ""),
            })
    return pd.DataFrame(rows, columns=PASSAGE_COLUMNS)


def _render_passages(st, result, key):
    """The passages and their English side by side, open by default."""
    table = passage_table(result)
    if not len(table):
        return
    translated = int((table["English"].astype(str).str.strip() != "").sum())
    with st.expander(f"\U0001F310 German and French passages with English "
                     f"({translated} of {len(table)} translated)",
                     expanded=True):
        st.dataframe(
            table, hide_index=True, width="stretch",
            column_config={
                "Original passage": st.column_config.TextColumn(
                    "Original passage", width="large",
                    help="As the document words it. This is the evidence."),
                "English": st.column_config.TextColumn(
                    "English", width="large",
                    help="Machine translation, for reading."),
                "Comparator(s) recorded": st.column_config.TextColumn(
                    "Comparator(s) recorded", width="medium"),
                "Source document": st.column_config.LinkColumn(
                    "Source document", display_text="open"),
            },
            key=f"{key}_passages")
        st.caption("Also in the Excel download, on its own sheet: "
                   "Passages in English.")


def _add_english(st, result, key):
    """Fills the English column beside each German or French passage, for
    the table on screen and the Excel export alike.

    G-BA and HAS only: NICE writes in English, and NICE text must not be
    sent to a model while AI use of NICE content is unlicensed."""
    matched = result.get("matched")
    if matched is None or not len(matched) or \
            ENGLISH_COLUMN not in matched.columns:
        return
    wanted = st.checkbox(
        "Add English translations beside German and French passages",
        value=True, key=f"{key}_english",
        help="Adds a Quote in English column to the results and the "
             "Excel download, and shows the findings you tick (G-BA "
             "endpoints and reasoning, HAS study design) in English. The "
             "original wording stays beside it and remains the evidence.")
    foreign = matched["Agency"].isin(["G-BA", "HAS"])
    result["english_map"] = {}
    if not wanted:
        matched[ENGLISH_COLUMN] = ""
        return
    passages = [p for cell in matched.loc[foreign, QUOTE_COLUMN]
                for p in _passages(cell)]
    if not passages:
        matched[ENGLISH_COLUMN] = ""
        st.caption("No German or French passage was captured for these "
                   "appraisals, so there is nothing to translate.")
        return
    if translate_live is None:
        st.caption("translate_live.py is not deployed beside app3.py, so "
                   "the passages could not be translated.")
        return
    status = {}
    total = len(set(passages))
    with st.spinner(f"Translating {total} German and French "
                    f"passage{'s' if total != 1 else ''}\u2026"):
        mapping = _english_for(st, passages, status)
    result["english_map"] = mapping
    matched[ENGLISH_COLUMN] = [
        _english_cell(cell, mapping) if is_foreign else ""
        for cell, is_foreign in zip(matched[QUOTE_COLUMN], foreign)]
    done = sum(1 for p in set(passages) if mapping.get(p))
    if not done:
        st.warning("English was requested but none of the "
                   f"{total} passages came back translated"
                   + (f": {status['error']}." if status.get("error") else
                      ". The translation call returned nothing usable.")
                   + " The originals are unchanged.")
        return
    st.caption(f"English added for {done} of {total} German and French "
               "passages, in the Quote in English column. It is a machine "
               "translation for reading; the original passage is the "
               "evidence. NICE passages are already in English.")
    if status.get("error"):
        st.warning("Some passages were left untranslated: "
                   + status["error"] + ".")
    elif status.get("capped"):
        st.caption(f"{status['capped']} further passages were left "
                   "untranslated to keep the wait short; run the list in "
                   "parts to translate them.")


def render(st, data, comparators, key="batch", ask=None):
    st.title("\U0001F4C4 Screen a list")
    st.markdown(
        "*Upload a list of molecules or appraisal identifiers and get back "
        "what the three agencies required for each, with the document "
        "behind every row.*")
    st.caption("Uploaded files are read into memory for this session only "
               "and never written to disk or logged. If you use the chat "
               "below, the results of your run — not the file — "
               f"are sent to the model. (batch build {BATCH_BUILD})")

    typed = st.text_area(
        "Molecules, drug classes or appraisal IDs — one per line",
        key=f"w_{key}_typed", height=120,
        placeholder="pembrolizumab\nTA1206\nD-624\nTNF and IL-17 inhibitors",
        help="Mixed freely. Identifiers are recognised by their shape, so "
             "you do not have to say which is which.")

    # Every one of these is typed, not picked. They are search terms, not
    # column names: the earlier version offered the file's column headings
    # here, which reads as a search box that rejects everything you type.
    indication = st.text_input(
        "Indication", key=f"w_{key}_indication",
        placeholder="e.g. moderate-to-severe plaque psoriasis",
        help="Applied to every entry in the list. Narrows a molecule "
             "appraised across several diseases to the one you are asking "
             "about.")
    population = st.text_input(
        "Population or line of therapy", key=f"w_{key}_population",
        placeholder="e.g. relapsed or refractory, at least one prior therapy")
    comparator_contains = st.text_input(
        "Only comparators containing", key=f"w_{key}_comparator",
        placeholder="e.g. pomalidomide plus dexamethasone OR teclistamab",
        help="Every word must appear in the comparator, in any order, so "
             "\"pomalidomide plus dexamethasone\" also finds "
             "\"dexamethasone plus pomalidomide\". OR separates "
             "alternatives. Accents are ignored, so dexamethasone matches "
             "the French dexam\u00e9thasone.")

    criteria = st.text_area(
        "Your PICOS eligibility criteria (optional)",
        key=f"w_{key}_criteria", height=140,
        placeholder="Population: adults with moderate-to-severe plaque "
                    "psoriasis\nIntervention: any systemic biologic or "
                    "targeted synthetic therapy\nComparator: any active "
                    "systemic comparator or best supportive care\n"
                    "Outcomes: PASI 75/90, ICER where reported\n"
                    "Study design: RCT evidence\nExclude: paediatric "
                    "populations, psoriatic arthritis",
        help="Paste the criteria as you would write them in a protocol. "
             "Used only if you ask for suggested decisions after the "
             "search.")

    upload = st.file_uploader("Or upload a CSV or Excel list",
                              type=["csv", "xlsx", "xlsm"],
                              key=f"{key}_file")

    frame, mapping = None, {}
    if typed.strip():
        frame = pasted_frame(typed)
        mapping = {"molecule": "Search", "indication": "", "appraisal_id": ""}
        ids = int(frame["Search"].map(looks_like_id).sum())
        st.caption(f"{len(frame):,} entries"
                   + (f", {ids} recognised as appraisal identifiers."
                      if ids else "."))
    elif upload is not None:
        try:
            frame = read_table(upload, upload.name)
        except Exception as exc:
            st.warning(f"Could not read that file: "
                       f"{type(exc).__name__}: {exc}")
            return
        if frame.empty:
            st.warning("That file has no rows.")
            return
        # Columns are detected rather than asked about. The only question
        # worth putting to someone is which column to read when the guess
        # is wrong, and that belongs behind a fold, not in the search path.
        mapping = guess_columns(frame)
        note = f"{len(frame):,} rows."
        if mapping.get("molecule"):
            note += f" Reading '{mapping['molecule']}'."
        if mapping.get("indication"):
            note += (f" Taking the indication from '{mapping['indication']}' "
                     "where it is filled in"
                     + (", and the box above otherwise."
                        if indication.strip() else "."))
        st.caption(note)
        st.dataframe(frame.head(5), width="stretch", hide_index=True)
        with st.expander("Wrong columns? Set them here"):
            options = [""] + list(frame.columns)
            left, middle, right = st.columns(3)
            for field, column, label in (
                    ("molecule", left, "Molecule or identifier column"),
                    ("indication", middle, "Indication column"),
                    ("appraisal_id", right, "Separate ID column")):
                current = mapping.get(field, "")
                mapping[field] = column.selectbox(
                    label, options,
                    index=options.index(current) if current in options else 0,
                    key=f"w_{key}_col_{field}")
    else:
        st.info("Type a list above, or upload one. Molecules, drug classes "
                "and appraisal identifiers such as TA1206, D-624 or "
                "CT-15634 all work, and can be mixed in the same list.")
        return

    st.caption("Agencies")
    boxes = st.columns(3)
    locked = bool(getattr(sim, "NICE_LOCKED", False))
    chosen = [name for name, column in zip(ALL_AGENCIES, boxes)
              if column.checkbox(
                  name + (" \U0001F512" if locked and name == "NICE"
                          else ""),
                  value=not (locked and name == "NICE"),
                  disabled=locked and name == "NICE",
                  key=f"w_{key}_agency_{name}",
                  help=("Locked until the NICE licence is in place."
                        if locked and name == "NICE" else None))]
    if locked:
        chosen = [name for name in chosen if name != "NICE"]

    st.caption("Outcome")
    outcome_boxes = st.columns(4)
    wanted_outcomes = [name for name, column
                       in zip(OUTCOME_GROUPS, outcome_boxes)
                       if column.checkbox(name, value=True,
                                          key=f"w_{key}_outcome_{name}",
                                          help=OUTCOME_HELP[name])]
    chosen_nice = None
    if "NICE" in chosen:
        st.caption("NICE decision — applies to NICE rows only")
        labels = list(NICE_DECISIONS)
        picked = []
        for row_start in (0, 3):
            cols = st.columns(3)
            for label, column in zip(labels[row_start:row_start + 3], cols):
                if column.checkbox(label, value=True,
                                   key=f"w_{key}_nice_{label}"):
                    picked.append(label)
        if not picked:
            st.info("Tick at least one NICE decision.")
            return
        if len(picked) < len(labels):
            chosen_nice = picked

    analogue = st.checkbox(
        "Also return similar products where a molecule has no appraisal of "
        "its own", value=False, key=f"w_{key}_analogue",
        help="Off by default. An analogue answers a different question "
             "from the one the row asked, so it is reported as unmatched "
             "rather than filled in silently.")

    if not chosen:
        st.info("Tick at least one agency.")
        return
    if not wanted_outcomes:
        st.info("Tick at least one outcome.")
        return
    if not (mapping.get("molecule") or mapping.get("appraisal_id")):
        st.info("No column in that file looks like molecules or appraisal "
                "identifiers. Open \"Wrong columns?\" above and say which "
                "one to read.")
        return

    # Everything the run depended on. Anything typed into the chat below
    # reruns this whole script, and a button reports False on a rerun it
    # did not cause - so without a stored result the screen emptied itself
    # and the page snapped back to the search box every time a question
    # was asked.
    signature = json.dumps({
        "rows": frame.to_csv(index=False), "map": mapping,
        "indication": indication, "population": population,
        "comparator": comparator_contains, "agencies": chosen,
        "outcomes": wanted_outcomes, "nice": chosen_nice,
        "analogue": analogue}, sort_keys=True, default=str)

    pressed = st.button("Screen this list", type="primary",
                        key=f"{key}_run")
    stored = st.session_state.get("_batch_last_result")
    same_inputs = (isinstance(stored, dict)
                   and stored.get("signature") == signature)

    if pressed:
        with st.spinner(f"Screening {len(frame):,} rows..."):
            result = screen(data, comparators, frame, mapping,
                            population=population, allow_analogue=analogue,
                            agencies=chosen,
                            comparator_contains=comparator_contains,
                            default_indication=indication,
                            outcomes=wanted_outcomes,
                            nice_decisions=chosen_nice)
        result["signature"] = signature
    elif same_inputs:
        # Redrawn from the stored run, so asking a question does not throw
        # the results away.
        result = stored
    else:
        if isinstance(stored, dict):
            st.caption("Inputs have changed since the last run. Press "
                       "Screen this list to search again.")
        return

    stats = result["stats"]
    a, b, c = st.columns(3)
    a.metric("Rows with results", stats["rows_with_results"])
    b.metric("Appraisals returned", stats["appraisals"])
    c.metric("Rows with nothing", stats["rows_without"])

    if stats["appraisals"]:
        _add_english(st, result, key)
        included, review = split_results(result["matched"])
        result["included"], result["review"] = included, review
        clinical, economic = st.tabs(["\U0001FA7A Clinical",
                                      "\U0001F4B6 Economic & reimbursement"])
        with economic:
            render_economic(st, result, key)
        clinical.caption("Comparators and their evidence. Tick Endpoints to read "
                         "each appraisal's endpoint findings and what the committee "
                         "concluded from them, including its concerns about the "
                         "evidence.")
        with clinical:
            if len(included):
                st.markdown(f"**Included — {len(included)} appraisal(s)**")
                st.caption("A comparator with readable provenance: a basis "
                           "the extraction could place, and a passage behind "
                           "it. This is about the evidence, not about your "
                           "PICOS \u2014 whether a row meets your criteria is "
                           "the Screening decision column, and the PICOS panel "
                           "below suggests one.")
                picked = _ticked(st, included, f"{key}_inc_tick")
                _render_picked(st, data, picked, f"{key}_inc",
                               english=bool(st.session_state.get(f"{key}_english")))

            if len(review):
                st.markdown(f"**Needs review — {len(review)} "
                            "appraisal(s)**")
                st.caption("Found, but not something the platform can stand "
                           "behind on its own. The last column says why for "
                           "each row. Unverified is not the same as wrong.")
                picked = _ticked(st, review, f"{key}_rev_tick")
                _render_picked(st, data, picked, f"{key}_rev",
                               english=bool(st.session_state.get(f"{key}_english")))
            _render_passages(st, result, key)
            if itc_chart is not None:
                nice_ids = result["matched"]
                nice_ids = nice_ids[nice_ids["Agency"] == "NICE"]["Appraisal ID"]
                if len(nice_ids):
                    itc_chart.render(
                        st, nice_ids.tolist(), key=f"{key}_itc",
                        title="Indirect comparison methods in these NICE "
                              "appraisals")
                    if methods_available():
                        st.caption("NICE only — the method store is built "
                                   "from NICE committee chapters, so a blank "
                                   "Comparison method on a G-BA or HAS row "
                                   "means not extracted, not none used.")

    # Shown whether or not anything matched, and never collapsed: a list
    # that returns 28 of 40 rows and says nothing about the other 12 reads
    # as complete coverage.
    if stats["rows_without"]:
        st.markdown(f"**Not matched — {stats['rows_without']} row(s)**")
        st.caption("These are outside the corpus or carry no extracted "
                   "comparator. They are part of the result, not an error.")
        st.dataframe(result["unmatched"], width="stretch", hide_index=True)
    elif stats["appraisals"]:
        st.caption("Every row in the list returned at least one appraisal.")

    if stats["appraisals"] or stats["rows_without"]:
        st.download_button(
            "\U0001F4E5 Download as Excel",
            data=to_workbook(result),
            file_name=f"HTA_precedent_screen_{__import__('datetime').date.today().isoformat()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet",
            key=f"{key}_download")
        st.caption("Sheets: Platform_search in the screening-workbook "
                   "column order, Economic and reimbursement, Not matched, "
                   "and About this export with the date and the "
                   "verification notice.")
        if hasattr(sim, "evidence_notice"):
            st.caption(sim.evidence_notice())

    if stats["appraisals"]:
        _render_suggestions(st, result, criteria, ask, key)

    result["signature"] = signature
    result["settings"] = {"indication": indication,
                          "population": population,
                          "comparator": comparator_contains,
                          "agencies": chosen,
                          "outcomes": wanted_outcomes,
                          "nice decisions": chosen_nice}
    st.session_state["_batch_last_result"] = result
    return result


SUGGESTION_COLUMNS = ["Suggested decision", "Why (suggested)"]

PICOS_SYSTEM = (
    "You screen HTA appraisal records against a reviewer's PICOS "
    "eligibility criteria. You are given the criteria and a numbered list "
    "of records, each with its agency, identifier, product, the indication "
    "in the agency's own words, the agency's decision and the comparator "
    "it recorded.\n"
    "Judge each record only on what its line states. Never assume a detail "
    "that is not there - not the line of therapy, not the population's "
    "severity, not the trial design. A record whose line does not carry "
    "enough to decide is 'Unclear: cannot tell from the record', and that "
    "is the correct answer rather than a weak guess: a reviewer can check "
    "an unclear record in a minute, but a wrong include or exclude is only "
    "caught by redoing the work.\n"
    "Reply with one line per record and nothing else, in the form:\n"
    "<number> | <decision> | <reason in at most 15 words>\n"
    "The decision must be exactly one of:\n"
    + "\n".join(DECISIONS) +
    "\nThe reason must point at what in the record's own line decided it."
)


def suggestion_prompt(criteria, chunk):
    """The criteria and one batch of records, as the model will see them."""
    lines = ["PICOS eligibility criteria, as the reviewer wrote them:",
             str(criteria).strip(), "", "Records to screen:"]
    for number, (_, row) in enumerate(chunk.iterrows(), 1):
        lines.append(
            f"{number} | {row['Agency']} {row['Appraisal ID']} | "
            f"product: {row['Product'] or 'not stated'} | "
            f"indication: {row['Indication as the agency wrote it'] or 'not stated'} | "
            f"agency decision: {row['Agency decision'] or 'not recorded'} | "
            f"comparator: {row['Comparator(s) recorded'] or 'none recorded'}")
    return "\n".join(lines)


def _nearest_decision(text):
    """Map a returned decision onto the reviewer's own vocabulary.

    Anything that does not land on one of their values becomes Unclear
    rather than a near-miss string, so the column only ever holds values
    their dropdown offers and a miscommunication never reads as a verdict."""
    cleaned = " ".join(str(text or "").split()).strip().strip(".")
    for option in DECISIONS:
        if cleaned.lower() == option.lower():
            return option
    for option in DECISIONS:
        if cleaned.lower().startswith(option.lower()[:18]):
            return option
    return "Unclear: cannot tell from the record"


def parse_suggestions(text, chunk):
    """Model output back onto appraisal identifiers.

    Keyed by the record's position in the batch, which is what the model
    was given. A line it did not return simply has no suggestion; nothing
    is carried over from a neighbouring record."""
    out = {}
    ids = [row["Appraisal ID"] for _, row in chunk.iterrows()]
    agencies = [row["Agency"] for _, row in chunk.iterrows()]
    for line in str(text or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2:
            continue
        head = re.match(r"^\D*(\d+)", parts[0] or "")
        if not head:
            continue
        position = int(head.group(1)) - 1
        if not 0 <= position < len(ids):
            continue
        why = " ".join(parts[2].split()) if len(parts) > 2 else ""
        out[(agencies[position], ids[position])] = (
            _nearest_decision(parts[1]), why[:160])
    return out


def suggest_decisions(matched, criteria, ask, batch=20, progress=None):
    """Suggested eligibility for every returned record.

    Returns (frame, errors). The reviewer's own Screening decision column
    is never touched: a suggestion sits beside it so the two can be
    compared, which is the only way to find out how often this is right."""
    frame = matched.copy()
    for column in SUGGESTION_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    errors = []
    if frame.empty:
        return frame, []
    if not str(criteria or "").strip():
        return frame, ["No criteria given."]

    total = (len(frame) + batch - 1) // batch
    for index in range(total):
        chunk = frame.iloc[index * batch:(index + 1) * batch]
        if progress:
            progress(index + 1, total)
        answer, error = ask(PICOS_SYSTEM,
                            suggestion_prompt(criteria, chunk))
        if error:
            errors.append(f"Batch {index + 1} of {total}: {error}")
            continue
        for (agency, aid), (decision, why) in parse_suggestions(
                answer, chunk).items():
            mask = (frame["Agency"] == agency) & (frame["Appraisal ID"] == aid)
            frame.loc[mask, "Suggested decision"] = decision
            frame.loc[mask, "Why (suggested)"] = why
    return frame, errors


def chat_context(result, settings=None):
    """The run's own state, as text a model can answer questions from.

    Built from the result rather than from the uploaded file: the rows that
    matched, the rows that did not and why, and the filters in force. The
    unmatched reasons are the valuable part, because the usual question is
    why something is missing."""
    settings = settings or {}
    matched, missing = result["matched"], result["unmatched"]
    stats = result["stats"]
    lines = ["Batch screening run.",
             f"Entries asked: {stats['input_rows']}; "
             f"with results: {stats['rows_with_results']}; "
             f"with nothing: {stats['rows_without']}; "
             f"appraisals returned: {stats['appraisals']}."]
    for label, value in (("Indication applied", "indication"),
                         ("Population applied", "population"),
                         ("Comparator filter", "comparator"),
                         ("Agencies", "agencies"),
                         ("Outcomes", "outcomes")):
        shown = settings.get(value)
        if shown:
            if isinstance(shown, (list, tuple, set)):
                shown = ", ".join(str(x) for x in shown)
            lines.append(f"{label}: {shown}")

    if len(matched):
        lines.append("")
        lines.append("Appraisals returned. Each entry gives agency, id, "
                     "decision, comparison method, comparator, basis, "
                     "where it says so, which list entry it came from, "
                     "and then the agency's own words where they were "
                     "captured:")
        for _, row in matched.head(80).iterrows():
            basis = row["Basis (scope / clinical / economic)"] or "not stated"
            where = row["Page or section"] or "not stated"
            decision = row["Agency decision"] or "no decision recorded"
            method = row.get("Comparison method") or "not extracted"
            names = [c for c in
                     str(row["Comparator(s) recorded"]).split("\n") if c]
            lines.append(
                f"- {row['Agency']} | {row['Appraisal ID']} | {decision} | "
                f"method: {method} | {basis} | {where} | "
                f"{row['Asked as']}")
            # Listed rather than run together, so the model can name one
            # comparator without reciting the whole string back.
            lines.append("    comparators recorded ("
                         + str(len(names)) + "): "
                         + "; ".join(names))
            # The agency's own sentence, which the context used to drop.
            # Without it the model had the comparator but never the
            # wording behind it, so it could not quote a committee even
            # where the quote was sitting in the row it was reading.
            quote = " ".join(str(row.get("Notes") or "").split())
            if quote:
                lines.append(f"    said: {quote[:400]}")
            suggested = str(row.get("Suggested decision") or "").strip()
            if suggested:
                lines.append(f"    suggested screening decision: "
                             f"{suggested} ({row.get('Why (suggested)')})")
        if len(matched) > 120:
            lines.append(f"...and {len(matched) - 120} more rows not listed "
                         "here.")
        by_agency = matched.groupby("Agency").size().to_dict()
        lines.append("Rows per agency: "
                     + ", ".join(f"{k} {v}" for k, v in by_agency.items()))

    # The committee's own stated reasons, for the NICE appraisals in this
    # run. This is the only part of an appraisal that says why a decision
    # went the way it did, so without it the chat can report an Optimised
    # decision but never what the optimisation was.
    reasons = rationale_store()
    if reasons and len(matched):
        nice_ids = [i for i in matched[matched["Agency"] == "NICE"]
                    ["Appraisal ID"].tolist()]
        shown = []
        for aid in dict.fromkeys(nice_ids):
            entry = reasons.get(re.sub(r"[^A-Za-z0-9]+", "", aid).upper())
            if entry and entry.get("rationale"):
                shown.append((aid, entry))
        if shown:
            lines.append("")
            lines.append("Why the NICE committee made these "
                         "recommendations, in its own words:")
            for aid, entry in shown[:25]:
                lines.append(f"- {aid}: {entry['rationale'][:1500]}")
                for note in entry.get("restrictions") or []:
                    lines.append(f"    restriction: {note}")

    if len(missing):
        lines.append("")
        lines.append("Entries that returned nothing, with the reason:")
        for _, row in missing.head(60).iterrows():
            lines.append(f"- {row['Asked as']}: {row['Why']}")
    return "\n".join(lines)


def to_workbook(result):
    """An .xlsx of the result, built in memory and never written to disk.

    Screening decision ships empty, with the same dropdown the screening
    workbooks use. Retrieval and eligibility are different jobs: the tool
    can say what an agency recorded and where, but whether a record meets a
    protocol's criteria is a judgement against criteria the tool has never
    seen. Filling it in would also make any benchmark circular, since the
    screening decision is the thing being compared."""
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        result["matched"].to_excel(writer, sheet_name="Platform_search",
                                   index=False)
        passages = passage_table(result)
        if len(passages):
            passages.to_excel(writer, sheet_name="Passages in English",
                              index=False)
            from openpyxl.styles import Alignment
            ws = writer.book["Passages in English"]
            ws.freeze_panes = "A2"
            widths = {"A": 8, "B": 14, "C": 34, "D": 10, "E": 70, "F": 70,
                      "G": 20, "H": 40}
            for letter, width in widths.items():
                ws.column_dimensions[letter].width = width
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = Alignment(wrap_text=True,
                                               vertical="top")
        try:
            economic = economic_rows(result["matched"])
        except Exception:
            economic = pd.DataFrame()
        if len(economic):
            economic.to_excel(writer, sheet_name="Economic and reimbursement",
                              index=False)
            ws = writer.book["Economic and reimbursement"]
            ws.freeze_panes = "C2"
            for letter, width in {"A": 8, "B": 12, "C": 22, "D": 34, "E": 30,
                                  "F": 26, "G": 52, "H": 13, "I": 40}.items():
                ws.column_dimensions[letter].width = width
            for (cell,) in ws.iter_rows(min_row=2, min_col=8, max_col=8):
                cell.number_format = "d mmm yyyy"
        result["unmatched"].to_excel(writer, sheet_name="Not matched",
                                     index=False)
        pd.DataFrame({"Screening decision": DECISIONS}).to_excel(
            writer, sheet_name="Dropdown options", index=False)
        # The notice and the date travel with the file, because an export is
        # read away from the screen that carried the caveats.
        import datetime
        about = [("Exported", datetime.date.today().isoformat()),
                 ("Agencies", "G-BA and HAS only: NICE is locked until the "
                  "NICE licence is in place."
                  if getattr(sim, "NICE_LOCKED", False)
                  else "NICE, G-BA and HAS"),
                 ("Notice", sim.evidence_notice()
                  if hasattr(sim, "evidence_notice") else ""),
                 ("Passages in English",
                  "Each German and French passage on its own row, the "
                  "original beside its English, with the appraisal, the "
                  "comparator, the traceability grade and the source."),
                 (ENGLISH_COLUMN,
                  "Machine translation of the German and French passages "
                  "beside them, for reading only: the original passage in "
                  "the Quote supporting the comparator column is the "
                  "evidence. NICE passages are English and are not "
                  "translated. Blank when English was not requested."),
                 ("Economic and reimbursement",
                  "One row per appraisal: the agency's decision and the "
                  "economic evidence behind it. G-BA: the assessed "
                  "medicine's annual therapy cost and its cost against the "
                  "comparator the benefit verdict names, at the "
                  "resolution's price date. HAS: the CEESP economic "
                  "opinion and its base-case ICER. Blank: no structured "
                  "economic evidence yet."),
                 ("Traceability",
                  "Verified passage: the quotation was found on the cited "
                  "page (or NICE section) of the linked document and states "
                  "the comparator's role. Source located: the document is "
                  "linked but the passage could not be confirmed in it. "
                  "Requires review: the evidence could not be matched to "
                  "the finding. A row takes the weakest grade among its "
                  "comparators.")]
        for name, value in (result.get("settings") or {}).items():
            if value not in (None, "", [], {}):
                about.append((f"Search: {name}", str(value)))
        pd.DataFrame(about, columns=["Field", "Value"]).to_excel(
            writer, sheet_name="About this export", index=False)

        sheet = writer.book["Platform_search"]
        sheet.freeze_panes = "A2"
        matched = result["matched"]
        rows = len(matched)
        headers = list(matched.columns)
        if rows and "Screening decision" in headers:
            mine = get_column_letter(headers.index("Screening decision") + 1)
            rule = DataValidation(
                type="list",
                formula1=f"='Dropdown options'!$A$2:$A${len(DECISIONS) + 1}",
                allow_blank=True)
            sheet.add_data_validation(rule)
            rule.add(f"{mine}2:{mine}{rows + 1}")

            # Agreement is computed in the sheet rather than here, because
            # the reviewer's column is empty at export. Screening as usual
            # then measures the suggestions as a by-product, which is the
            # only honest way to find out how good they are.
            if "Suggested decision" in headers:
                theirs = get_column_letter(
                    headers.index("Suggested decision") + 1)
                column = len(headers) + 1
                sheet.cell(row=1, column=column).value = "Agreement"
                for line in range(2, rows + 2):
                    sheet.cell(row=line, column=column).value = (
                        f'=IF(OR(${mine}{line}="",${theirs}{line}=""),"",'
                        f'IF(EXACT(${mine}{line},${theirs}{line}),'
                        f'"agree","disagree"))')
    buffer.seek(0)
    return buffer.getvalue()
