"""The G-BA / HAS Explorer: sidebar guide, search box, evidence filters and the search itself."""
import re
import pandas as pd
import streamlit as st
from collections import Counter
from hta_companions import (
    _PICO_READY, batch_screen, evidence_filter, gba_cost_panel, has_econ_panel,
    hep, limiter,
)
from hta_data import (
    data_version, load_agency_sheet, load_has_endpoints, load_repaired_costs,
)
from hta_outcomes import _fold, _md_safe, _text, _to_datetime, AREA_ORDER
from hta_search_terms import (
    _any_term_regex, _term_pattern, expand_condition_query,
)
from hta_agency_config import AGENCY_CONFIG
from hta_molecules import (
    _inn_stem, _MOLECULE_SEPARATORS, init_range_state, molecule_set,
    outcome_order, prepare_agency_frame,
)


def agency_sidebar_guide(agency):
    """The G-BA / HAS sidebar is a short how-to. All searching and filtering
    lives in the Explorer on the page, so there's one place to look."""
    cfg = AGENCY_CONFIG[agency]
    st.sidebar.markdown("**How to use this page**")
    st.sidebar.markdown(
        f"1. **Search** in the Explorer — a drug, a condition (English or "
        f"{cfg['language']}) and/or tick therapy areas and outcomes.\n"
        f"2. **Pick a section** to read the results: the decisions, analysis, evidence, "
        f"other HTA bodies, or ask AI about them.\n"
        f"3. **Clear** the search to go back to all {cfg['noun']}.\n"
        f"4. Or **upload your own list** (Excel or CSV) under the Explorer to see "
        f"just those drugs.")
    st.sidebar.caption("Everything on the page — tables, charts, evidence and the AI chat — "
                       "covers exactly the decisions your search found.")


# ── HTA Evidence Explorer (search) ───────────────────────────────────────────

EXPLORER_FIELDS = ("drug", "condition", "areas", "outcomes", "procedures", "years", "orphan", "evidence",
                   "structured")
RESULTS_SECTIONS = ["📋 Decisions", "📊 Analysis", "🧾 Evidence", "🌍 Other HTA bodies",
                    "🎯 PICO", "💬 Ask AI"]
# The G-BA page adds one: a medicine's published costs across resolutions.
COST_SECTION = "💶 Cost history"
if not _PICO_READY:
    RESULTS_SECTIONS = [s for s in RESULTS_SECTIONS if s != "🎯 PICO"]


def _explorer_key(slug, field):
    return f"w_{slug}_q_{field}"


def _clear_agency_search(slug):
    """Button callback: back to the full catalogue, every Explorer field blank."""
    for field in EXPLORER_FIELDS:
        st.session_state.pop(_explorer_key(slug, field), None)
    st.session_state.pop(f"{slug}_query", None)


def _counted(counts):
    return lambda option: f"{option} · {counts.get(option, 0):,}"


@st.cache_data(show_spinner=False)
def gba_checked_cost_ids(version):
    """G-BA decisions whose whole cost table passed gba_cost_fix's checks:
    no row left to verify in the source, read from the resolution of the
    decision date rather than a later amendment."""
    costs = load_repaired_costs(version)
    if costs is None or not len(costs) or "cost_check" not in costs.columns:
        return frozenset()
    ids = costs["appraisal_id"].astype(str).str.strip()
    flagged = set(ids[costs["cost_check"].astype(str).str.startswith("Verify")])
    later = set()
    recent = load_agency_sheet("G-BA_Recent", version)
    if "resolution_date" in costs.columns and recent is not None and len(recent):
        # _to_datetime, not pd.to_datetime: read from the workbook (Streamlit
        # Cloud's cold start) the column mixes datetimes, blanks and text,
        # which pandas 3 refuses as "mixed timezones" even with errors="coerce"
        decided = dict(zip(recent["appraisal_id"].astype(str).str.strip(),
                           _to_datetime(recent["decision_date"])))
        printed = _to_datetime(costs["resolution_date"])
        for aid, when in zip(ids, printed):
            base = decided.get(aid)
            if not pd.isna(when) and base is not None and not pd.isna(base) \
                    and (when - base).days > 3:
                later.add(aid)
    return frozenset(set(ids) - flagged - later)


STRUCTURED_FILTER = {
    "HAS": ("💶 Only decisions with a structured CEESP economic opinion",
            "The economic opinion read figure by figure, each figure checked against its page: "
            "prices, costs, results, uncertainty, budget impact and the CEESP's concerns."),
    "G-BA": ("€ Only decisions with a fully checked cost table",
             "Every row of the annual treatment-cost table matched its printed line, in the "
             "resolution of the decision date."),
}

# The HAS arm offers a choice rather than a tick box: any structured CEESP
# opinion, or only those with a cost-effectiveness result, a base-case ICER.
CEESP_ANY, CEESP_OPINION, CEESP_ICER = "Any", "Economic opinion", "Cost-effectiveness (ICER)"
CEESP_CHOICES = (CEESP_ANY, CEESP_OPINION, CEESP_ICER)
GBA_CHECKED, GBA_FULL = "Checked cost table", "Full cost evidence"
GBA_CHOICES = (CEESP_ANY, GBA_CHECKED, GBA_FULL)
GBA_HELP = ("Checked cost table: every row of the annual treatment-cost table matched its "
            "printed line, in the resolution of the decision date. Full cost evidence: the "
            "resolution read in full — patient groups and added benefit, every regimen with its "
            "components, cost differences, packs and rebates, dosing, preparation and SHI "
            "services — each figure found on its page and the sums checked (totals against "
            "their components, prices after rebates, preparation fees).")
CEESP_HELP = ("Economic opinion: the CEESP's opinion read figure by figure, each figure "
              "checked against its page (prices, costs, results, uncertainty, budget impact, "
              "concerns). Cost-effectiveness (ICER): only those whose conclusion gives a "
              "base-case incremental cost-effectiveness ratio, confirmed on its page.")


def structured_ids(agency, version, choice=None):
    if agency == "HAS":
        if choice == CEESP_ICER:
            return has_econ_panel.ids_with_icer()
        return has_econ_panel.appraisal_ids()
    if agency == "G-BA":
        if choice == GBA_FULL:
            return gba_cost_panel.appraisal_ids()
        return gba_checked_cost_ids(version)
    return frozenset()


# ── what a decision carries beyond its verdict and description ──────────────

EVIDENCE_ALL = "All decisions"
EVIDENCE_ANY = "With any evidence beyond the verdict"
EVIDENCE_FOCUS = {"HAS": "With CEESP economic evidence", "G-BA": "With cost evidence"}
EVIDENCE_COLUMN = "Evidence beyond the verdict"
_NO_TEXT = {"", "nan", "none", "<na>", "—", "-"}


@st.cache_data(show_spinner=False)
def evidence_sources(agency, version):
    """{kind: appraisal IDs} for the evidence a decision can carry beyond its
    verdict and description, whatever the search. Cached per data version."""
    def ids(frame):
        if frame is None or not len(frame) or "appraisal_id" not in frame.columns:
            return frozenset()
        return frozenset(frame["appraisal_id"].astype(str).str.strip())

    out = {}
    if agency == "HAS":
        # the CEESP's avis d'efficience, read as pages and findings
        out["ceesp_text"] = (ids(load_agency_sheet("Economic_Findings", version))
                             | ids(load_agency_sheet("HAS_Economic_Pages", version)))
        designs = {}
        try:
            if batch_screen is not None and hasattr(batch_screen, "_json_store"):
                designs = batch_screen._json_store("has_design.json") or {}
        except Exception:
            designs = {}
        out["design"] = frozenset(
            re.sub(r"[^A-Za-z0-9]+", "", str(k)).upper() for k, v in designs.items()
            if isinstance(v, dict) and (v.get("study_design") or v.get("phases")
                                        or v.get("patients_enrolled") is not None or v.get("quote")))
    elif agency == "G-BA":
        sub = load_agency_sheet("GBA_Subgroups", version)
        cols = [c for c in ("mortality", "morbidity", "quality_of_life", "adverse_events")
                if sub is not None and c in sub.columns]
        if cols:
            filled = sub[cols].apply(lambda c: ~c.astype(str).str.strip().str.lower().isin(_NO_TEXT))
            out["endpoints"] = frozenset(sub.loc[filled.any(axis=1), "appraisal_id"]
                                         .astype(str).str.strip())
    return out


def evidence_labels(agency, version, results):
    """For each decision, what it carries beyond the verdict and description,
    as short labels joined by ' · ' ('' when nothing): the CEESP's economic
    opinion, extracted endpoints and study design for HAS; cost evidence and
    endpoint findings for the G-BA."""
    if agency not in ("HAS", "G-BA") or results is None or not len(results):
        return pd.Series("", index=getattr(results, "index", None), dtype=object)
    src = evidence_sources(agency, version)
    ids = results["appraisal_id"].astype(str).str.strip()
    labels = []
    if agency == "HAS":
        structured, with_icer = has_econ_panel.appraisal_ids(), has_econ_panel.ids_with_icer()
        counts = [0] * len(results)
        try:
            found = hep.endpoint_counts(load_has_endpoints(version))
            column = hep.counts_for_frame(found, results) if found else None
            if column is not None:
                counts = list(column.to_numpy())
        except Exception:
            pass
        for aid, n in zip(ids, counts):
            bits = []
            if aid in with_icer:
                bits.append("CEESP ICER")
            elif aid in structured:
                bits.append("CEESP opinion")
            elif aid in src.get("ceesp_text", ()):
                bits.append("CEESP opinion text")
            try:
                n = int(n)
            except (TypeError, ValueError):
                n = 0
            if n > 0:
                bits.append(f"{n} endpoint{'s' if n != 1 else ''}")
            if re.sub(r"[^A-Za-z0-9]+", "", aid).upper() in src.get("design", ()):
                bits.append("Study design")
            labels.append(" · ".join(bits))
    else:
        full = gba_cost_panel.appraisal_ids()
        try:
            checked = gba_checked_cost_ids(version)
        except Exception:
            checked = frozenset()
        for aid in ids:
            bits = []
            if aid in full:
                bits.append("Full cost evidence")
            elif aid in checked:
                bits.append("Checked cost table")
            if aid in src.get("endpoints", ()):
                bits.append("Endpoint findings")
            labels.append(" · ".join(bits))
    return pd.Series(labels, index=results.index, dtype=object)


def render_evidence_filter(agency, slug, results, labels):
    """All decisions, those with any evidence beyond the verdict, or those
    with the agency's economic evidence: (kept results, note for the header)."""
    if agency not in EVIDENCE_FOCUS or not len(results):
        return results, None
    focus = EVIDENCE_FOCUS[agency]
    has_any = labels.astype(str) != ""
    in_focus = labels.astype(str).str.contains("CEESP" if agency == "HAS" else "cost evidence|cost table",
                                               regex=True)
    counts = {EVIDENCE_ALL: len(results), EVIDENCE_ANY: int(has_any.sum()), focus: int(in_focus.sum())}
    options = [EVIDENCE_ALL, EVIDENCE_ANY, focus]
    key = f"w_{slug}_evidence"
    if st.session_state.get(key) not in options:
        st.session_state[key] = EVIDENCE_ALL
    what = ("the CEESP's economic opinion (structured, or its text), extracted clinical "
            "endpoints, or the study design" if agency == "HAS" else
            "full or checked cost evidence, or endpoint findings")
    choice = st.radio("Show", options, key=key, horizontal=True,
                      format_func=lambda o: f"{o} ({counts[o]:,})",
                      help=f"Evidence beyond the verdict and description: {what}. The "
                           f"'{EVIDENCE_COLUMN}' column of the decisions table says which "
                           "each decision has.")
    if choice == EVIDENCE_ANY:
        kept = results[has_any]
    elif choice == focus:
        kept = results[in_focus]
    else:
        return results, None
    return kept, f"Showing the {len(kept):,} of {len(results):,} {choice[0].lower() + choice[1:]}."


def _structured_on(query):
    """The structured-evidence filter's setting, False when it is off: the G-BA
    tick box stores True or False, the HAS choice one of CEESP_CHOICES."""
    value = query.get("structured")
    return value if value not in (None, False, "", CEESP_ANY) else False


def render_agency_explorer(agency, frame):
    """
    The search form. Nothing is filtered until Search is pressed, so ticking
    several boxes doesn't rerun the page each time; the submitted search is
    kept in session state and drives every results section below.
    """
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    st.subheader("🔎 HTA Evidence Explorer")
    st.caption(
        f"Search the {len(frame):,} {agency} {cfg['noun']} by drug, condition or therapy area. "
        f"English, {cfg['language']} and abbreviations all work — e.g. "
        f"{cfg['search_examples']}. Leave everything blank to see every {cfg['noun'][:-1]}, "
        f"newest first.")

    area_counts = Counter(a for areas in frame["_areas"] for a in areas)
    area_options = [a for a in AREA_ORDER if area_counts.get(a)]
    outcome_counts = frame["outcome"].value_counts().to_dict()
    outcome_options = outcome_order(agency, frame)
    procedure_counts = frame["procedure_type"].value_counts().to_dict()
    procedure_options = [p for p in cfg["procedure_order"] if procedure_counts.get(p)]
    years = frame["year"].dropna()
    year_bounds = (int(years.min()), int(years.max())) if len(years) else None
    if year_bounds and year_bounds[0] < year_bounds[1]:
        init_range_state(_explorer_key(slug, "years"), *year_bounds)

    with st.form(f"{slug}_explorer_form"):
        c1, c2 = st.columns(2)
        c1.text_input(
            "Drug or active substance", key=_explorer_key(slug, "drug"),
            placeholder="e.g. pembrolizumab or Keytruda",
            help="Optional. INN or brand name; combination regimens match on any of their "
                 "active substances.")
        c2.text_input(
            "Condition or keyword", key=_explorer_key(slug, "condition"),
            placeholder=cfg["condition_placeholder"],
            help=f"Optional. English terms are translated to the {cfg['language']} used in "
                 f"the {agency} records, so 'breast cancer' also finds "
                 + ("'Mammakarzinom'." if agency == "G-BA" else "'cancer du sein'."))
        st.pills(
            "Therapy areas — tick to narrow (none ticked = all areas)", area_options,
            selection_mode="multi", format_func=_counted(area_counts),
            key=_explorer_key(slug, "areas"),
            help="One English vocabulary shared with the NICE and "
                 + ("HAS" if agency == "G-BA" else "G-BA") + " pages. A decision filed under "
                 "several areas counts in each.")
        st.pills(
            "Outcomes — tick to narrow (none ticked = all outcomes)", outcome_options,
            selection_mode="multi", format_func=_counted(outcome_counts),
            key=_explorer_key(slug, "outcomes"))
        st.pills(
            "Procedure type — tick to narrow (none ticked = all)", procedure_options,
            selection_mode="multi", format_func=_counted(procedure_counts),
            key=_explorer_key(slug, "procedures"),
            help=("New indication and re-assessment are read from the procedure title; "
                  "everything else is a standard benefit assessment." if agency == "G-BA"
                  else "HAS records ~700 free-text procedure names; these are the kinds "
                       "of procedure behind them. Tick First listing and Extension of "
                       "indication to leave out routine renewals."))
        _evidence_options = evidence_filter.options_for(agency)
        if _evidence_options:
            st.pills(
                "Evidence available — tick to narrow (none ticked = all)",
                _evidence_options, selection_mode="multi",
                format_func=_counted(evidence_filter.counts_for(agency)),
                key=_explorer_key(slug, "evidence"),
                help=evidence_filter.help_for(agency))
        if agency in STRUCTURED_FILTER:
            # Nothing in here may raise: inside the form, an error would also
            # cost the form its Search button.
            ids = frame["appraisal_id"].astype(str).str.strip()
            try:
                with_evidence = structured_ids(agency, data_version())
                with_icer = (structured_ids(agency, data_version(), CEESP_ICER)
                             if agency == "HAS" else frozenset())
            except Exception:
                with_evidence = with_icer = frozenset()
            on_page = int(ids.isin(with_evidence).sum())
            key = _explorer_key(slug, "structured")
            if on_page and agency == "HAS":
                if st.session_state.get(key) not in CEESP_CHOICES:   # an older tick box
                    st.session_state[key] = CEESP_OPINION if st.session_state.get(key) else CEESP_ANY
                counts = {CEESP_OPINION: on_page, CEESP_ICER: int(ids.isin(with_icer).sum())}
                st.radio("💶 CEESP economic evidence", CEESP_CHOICES, key=key, horizontal=True,
                         format_func=lambda c: c if c == CEESP_ANY else f"{c} · {counts[c]:,}",
                         help=CEESP_HELP)
            elif on_page:
                try:
                    full = int(ids.isin(structured_ids(agency, data_version(), GBA_FULL)).sum())
                except Exception:
                    full = 0
                if full:
                    if st.session_state.get(key) not in GBA_CHOICES:   # an older tick box
                        st.session_state[key] = GBA_CHECKED if st.session_state.get(key) else CEESP_ANY
                    counts = {GBA_CHECKED: on_page, GBA_FULL: full}
                    st.radio("€ G-BA cost evidence", GBA_CHOICES, key=key, horizontal=True,
                             format_func=lambda c: c if c == CEESP_ANY else f"{c} · {counts[c]:,}",
                             help=GBA_HELP)
                else:
                    if not isinstance(st.session_state.get(key, False), bool):
                        st.session_state[key] = False
                    label, tip = STRUCTURED_FILTER[agency]
                    st.checkbox(f"{label} · {on_page:,}", key=key, help=tip)
        c3, c4 = st.columns([3, 2])
        with c3:
            if year_bounds and year_bounds[0] < year_bounds[1]:
                st.slider("Decision years", min_value=year_bounds[0],
                          max_value=year_bounds[1], step=1, key=_explorer_key(slug, "years"))
        with c4:
            if agency == "G-BA" and frame["orphan"].notna().any():
                st.session_state.setdefault(_explorer_key(slug, "orphan"), "All")
                st.radio("Orphan drugs", ["All", "Orphan only", "Non-orphan only"],
                         horizontal=True, key=_explorer_key(slug, "orphan"))
        b1, b2, _ = st.columns([1, 1, 4])
        submitted = b1.form_submit_button("🔎 Search", type="primary", width="stretch")
        b2.form_submit_button("Clear", on_click=_clear_agency_search, args=(slug,),
                              width="stretch")

    limiter.render_quota()

    if submitted:
        allowed, _remaining, wait = limiter.consume()
        if allowed:
            st.session_state[f"{slug}_query"] = {
                field: st.session_state.get(_explorer_key(slug, field))
                for field in EXPLORER_FIELDS}
            # A new search opens on its decisions, not the last section viewed.
            st.session_state[f"w_{slug}_section"] = RESULTS_SECTIONS[0]
        else:
            limiter.block_message(wait)
    return st.session_state.get(f"{slug}_query") or {}


def run_agency_search(agency, frame, query):
    """
    The records a search finds, most relevant first, with _score and _why.

    Filters (areas, outcomes, procedure types, years, orphan status) narrow;
    drug and condition terms must match; qualifiers and recency only rank. A
    drug match counts most, then a condition named in the record's own title,
    indication or category, then one found only in the decision wording or
    reasoning. With no drug or condition the newest decisions come first.
    """
    result = frame
    areas = set(query.get("areas") or [])
    if areas:
        result = result[result["_areas"].map(lambda values: bool(areas & set(values)))]
    if query.get("outcomes"):
        result = result[result["outcome"].isin(query["outcomes"])]
    if query.get("procedures"):
        result = result[result["procedure_type"].isin(query["procedures"])]
    _evidence_ids = evidence_filter.ids_for(agency, query.get("evidence"))
    if _evidence_ids is not None:
        result = result[result["appraisal_id"].astype(str).str.strip()
                        .isin(_evidence_ids)]
    years = query.get("years")
    if years and len(years) == 2 and result["year"].notna().any():
        lo, hi = int(years[0]), int(years[1])
        bounds = (int(frame["year"].min()), int(frame["year"].max()))
        if (lo, hi) != bounds:
            result = result[result["year"].between(lo, hi)]
    orphan = query.get("orphan")
    if orphan == "Orphan only":
        result = result[result["orphan"].eq("Yes")]
    elif orphan == "Non-orphan only":
        result = result[result["orphan"].eq("No")]

    score = pd.Series(0.0, index=result.index)
    why = pd.Series("", index=result.index)
    drug = _fold(query.get("drug"))
    if drug:
        # Ranked by where the drug appears: as the record's own active
        # substance or brand first — for a combination query, more of the named
        # substances ranks higher — then merely mentioned (as a partner or prior
        # therapy) in the indication or decision text.
        keys = molecule_set(query.get("drug"))
        own_share = (result["_molecules"].map(lambda m: len(m & keys) / len(keys))
                     if keys else pd.Series(0.0, index=result.index))
        name_hit = result["_drug_text"].str.contains(_term_pattern(drug), regex=True)
        own = (own_share > 0) | name_hit
        pattern = _any_term_regex([drug] + [k for k in keys if len(k) > 4])
        mentioned = ~own & (result["_primary_text"].str.contains(pattern, regex=True)
                            | result["_secondary_text"].str.contains(pattern, regex=True))
        hit = own | mentioned
        result, score, why = result[hit], score[hit], why[hit]
        own_share, name_hit, own = own_share[hit], name_hit[hit], own[hit]
        score = score + own.map({True: 80, False: 30}) + own_share * 40 + name_hit * 10
        why = why + own.map({True: "Drug", False: "Drug (mentioned)"})
        # A combination query ('nivolumab + ipilimumab') ranks records naming
        # more of its substances anywhere — G-BA often lists only the assessed
        # drug as the substance and the partner in the indication.
        parts = [p.strip() for p in _MOLECULE_SEPARATORS.split(drug) if len(p.strip()) >= 4]
        if len(parts) > 1:
            for part in parts:
                pattern = _term_pattern(_inn_stem(part))
                score = score + (result["_primary_text"].str.contains(pattern, regex=True)
                                 | result["_secondary_text"].str.contains(pattern, regex=True)) * 15

    groups, labels, extra = expand_condition_query(agency, query.get("condition"))
    if groups:
        in_primary = pd.Series(True, index=result.index)
        matched = pd.Series(True, index=result.index)
        for terms in groups:
            pattern = _any_term_regex(terms)
            primary = result["_primary_text"].str.contains(pattern, regex=True)
            secondary = result["_secondary_text"].str.contains(pattern, regex=True)
            matched &= primary | secondary
            in_primary &= primary
        result, score, why = result[matched], score[matched], why[matched]
        in_primary = in_primary[matched]
        score = score + in_primary.map({True: 60, False: 25})
        joiner = why.map(lambda w: " + " if w else "")
        why = why + joiner + in_primary.map({True: "Condition",
                                             False: "Condition (in decision text)"})
    for word in extra:
        pattern = _term_pattern(word)
        score = score + result["_primary_text"].str.contains(pattern, regex=True) * 5 \
                      + result["_secondary_text"].str.contains(pattern, regex=True) * 2

    dated = result["decision_dt"]
    if dated.notna().any():
        lo, hi = dated.min(), dated.max()
        span = max((hi - lo).days, 1)
        score = score + ((dated - lo).dt.days / span * 10).fillna(0)
    result = result.assign(_score=score, _why=why)
    return result.sort_values(["_score", "decision_dt"], ascending=[False, False],
                              na_position="last", kind="stable"), labels


def _query_key(query):
    """A hashable, order-stable form of the submitted search."""
    key = []
    for field in EXPLORER_FIELDS:
        value = query.get(field)
        if isinstance(value, (list, tuple)):
            value = tuple(value)
        elif isinstance(value, str):
            value = value.strip() or None
        key.append((field, value))
    return tuple(key)


@st.cache_data(max_entries=64)
def _search_ranking(agency, version, query_key):
    """Cached result of one search: (row index, score, why, condition labels).
    Only the ranking is cached, not the rows, so a hit costs a slice of the
    already-cached frame. A condition search over the 12k HAS records takes up
    to ~1s, and without this it would repeat on every click in the results."""
    frame = prepare_agency_frame(agency, version)
    ranked, labels = run_agency_search(agency, frame, dict(query_key))
    return (list(ranked.index), ranked["_score"].tolist(), ranked["_why"].tolist(), labels)


def cached_agency_search(agency, version, query):
    frame = prepare_agency_frame(agency, version)
    index, score, why, labels = _search_ranking(agency, version, _query_key(query))
    results = frame.loc[index].assign(_score=score, _why=why)
    return results, labels


def describe_query(agency, query, labels, frame=None):
    """One line saying what was searched, including how the condition was read."""
    parts = []
    if _text(query.get("drug")):
        parts.append(f"drug **{_md_safe(query['drug'].strip())}**")
    if _text(query.get("condition")):
        read_as = (f" (read as: {', '.join(labels)})" if labels else "")
        parts.append(f"condition **{_md_safe(query['condition'].strip())}**{read_as}")
    for field, label in (("areas", "areas"), ("outcomes", "outcomes"),
                         ("evidence", "evidence"),
                         ("procedures", "procedure types")):
        if query.get(field):
            parts.append(f"{label}: {', '.join(query[field])}")
    years = query.get("years")
    full = ((int(frame["year"].min()), int(frame["year"].max()))
            if frame is not None and frame["year"].notna().any() else None)
    if years and len(years) == 2 and tuple(int(y) for y in years) != full:
        parts.append(f"years {years[0]}–{years[1]}")
    if query.get("orphan") and query["orphan"] != "All":
        parts.append(query["orphan"].lower())
    structured = _structured_on(query)
    if structured:
        parts.append("with full cost evidence" if structured == GBA_FULL
                     else "with a fully checked cost table" if agency != "HAS"
                     else "with a CEESP base-case ICER" if structured == CEESP_ICER
                     else "with a structured CEESP economic opinion")
    return " · ".join(parts)
