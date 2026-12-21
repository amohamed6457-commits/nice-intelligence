import io
import re
import pandas as pd
import plotly.express as px
import streamlit as st

# The app's features live in the app3_features folder, each file moved out of
# this file unchanged:
#   app3_features/shared_helpers/ used by every page
#     hta_companions.py    the optional companion modules app3 loads, each
#                          with the stand-in it falls back to when missing
#     hta_data.py          reading the workbook and its sheets, the cached
#                          loaders, the product name and agency labels
#     hta_outcomes.py      reading a G-BA or HAS decision: outcome and rating
#                          labels, colours, therapy areas, procedure types
#     hta_search_terms.py  the condition vocabulary and query expansion
#     hta_agency_config.py methodology notes, chat prompts, AGENCY_CONFIG
#     hta_molecules.py     molecule matching, prepared agency tables and the
#                          cross-agency index
#   app3_features/gba_has_pages/  the Browse by HTA body page (G-BA and HAS
#                          share one page, set up per agency in AGENCY_CONFIG)
#     page_agency.py           the page that puts the pieces together
#     page_agency_explorer.py  sidebar guide, search box, evidence filters
#     page_agency_results.py   record view, charts, AI chat, download, tabs
#     page_agency_list.py      uploading your own list of molecules
#   app3_features/pico/          page_pico.py: the PICO precedent view
#   app3_features/screen_a_list/ page_batch.py: the Screen a list view
#   app3_features/nice/          hta_nice_tools.py: NICE helpers (similarity
#                          scoring, ICER labels, NICE chat, PDF export); NICE
#                          stays locked
# What stays here runs on every rerun: page setup, the visitor gate, the
# data load, the sidebar switches that pick the page, and the NICE page.
#
# Python only looks for imports beside app3.py, so each feature folder is
# added to its search path here. That is what lets the files keep their
# original import lines unchanged.
import os
import sys
_FEATURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app3_features")
for _folder in ("shared_helpers", "nice", "gba_has_pages", "pico", "screen_a_list"):
    _folder = os.path.join(_FEATURES, _folder)
    if _folder not in sys.path:
        sys.path.append(_folder)

# pico_panel, _pico_sim, batch_screen, source_citations, gba_cost_fix,
# has_econ_panel and gba_cost_panel are imported even where nothing below
# names them: render_build_warning() finds them through globals().
# ORG_NAME is imported for the same kind of reason: pico_simulator.py
# reads it from the running app for its evidence verification notice.
from hta_companions import (
    _BATCH_READY, _ITC_READY, _PICO_READY, _pico_sim, batch_screen, booking,
    committee_quotes, gba_cost_fix, gba_cost_panel, has_econ_panel, itc_chart,
    nice_attributes, NICE_LOCKED, NICE_LOCKED_MESSAGE, nice_sections,
    pico_panel, source_citations, visitor_gate,
)
from hta_data import (
    AGENCY_LABELS, AI_OFF_NOTE, AI_ON_NICE, data_version, load_agency_sheet,
    load_data, load_enrichment_log, load_pico_data, load_vocabulary,
    NOT_AFFILIATED, ORG_NAME, PRODUCT_NAME, vocab_options, XLSX_MIME,
)
from hta_nice_tools import (
    _guidance_status_category, ask_chat, build_chat_context,
    build_concern_frequency, calculate_similarity_score, CHAT_MAX_TURNS,
    classify_historical_icer, format_historical_icer, generate_assessment_pdf,
    has_tag_coverage, ICER_TYPE_LABELS, research_questions_from_themes,
    resolve_keyword, split_shared_unique, synthesise_themes,
)
from hta_outcomes import _md_safe, _text
from hta_agency_config import AGENCY_CONFIG
from hta_molecules import init_range_state, render_nice_cross_agency
from page_pico import render_language_switches, render_pico_page
from page_batch import render_batch_page
from page_agency import render_agency_view

st.set_page_config(
    page_title=PRODUCT_NAME,
    page_icon="💊",
    layout="wide",
)

# Keep filters and Explorer inputs when switching HTA body. Streamlit deletes a
# widget's value at the end of any run in which that widget wasn't drawn, so
# NICE → G-BA → NICE would otherwise wipe every NICE input — and, because
# hta_query_ran survives, land on a bare "Please enter an indication" warning
# instead of the results that were on screen. Re-saving keyed values at the top
# of each run is Streamlit's documented way to keep them. Only value widgets use
# the "w_" key prefix: buttons and chat inputs can't be written this way. Their
# defaults are set through session state rather than value=/index= arguments,
# which is what lets this run without widget-state warnings.
for _state_key in [k for k in st.session_state.keys() if str(k).startswith("w_")]:
    # Guarded because Streamlit refuses the write for button-like widgets
    # (button, chat_input, file_uploader, form_submit_button). Unguarded, one
    # mis-prefixed key stops the whole script on its first run, which is a
    # disproportionate failure for a convenience loop.
    try:
        st.session_state[_state_key] = st.session_state[_state_key]
    except Exception:
        pass

# Drawn before anything else writes to the sidebar, so it sits at the top of
# every page. Renders nothing at all when no booking URL is configured.
if visitor_gate is not None:
    if visitor_gate.admin_view(st):
        st.stop()
    if not visitor_gate.require_identity(st, "HTA Intelligence"):
        st.stop()

booking.sidebar_cta()


df = load_data(data_version())
VOCAB = load_vocabulary(data_version())
TOTAL_ROWS = len(df)


df["guidance_status"] = df["current_guidance_status"].apply(_guidance_status_category)


# The lowest build of each companion module this file needs. These deploy
# as separate files through one git push, and have landed out of step five
# times; a quiet caption naming the stale file turns a confusing TypeError
# into a one-line answer.
EXPECTED_BUILDS = {"pico_panel": ("PANEL_BUILD", "2026-12-14j"),
                   "_pico_sim": ("SCHEMA", "28"),
                   "batch_screen": ("BATCH_BUILD", "2026-12-16a"),
                   "source_citations": ("CITATIONS_BUILD", "2026-12-16b"),
                   "gba_cost_fix": ("FIX_VERSION", "2026-12-15b"),
                   "has_econ_panel": ("ECON_BUILD", "2026-12-18b"),
                   "gba_cost_panel": ("COST_BUILD", "2026-12-16h")}


def render_build_warning():
    behind = []
    for name, (attribute, wanted) in EXPECTED_BUILDS.items():
        module = globals().get(name)
        if module is None:
            continue
        found = str(getattr(module, attribute, "") or "missing")
        if found < wanted:
            behind.append(f"{name}.py is {found}, expected {wanted}")
    if behind:
        st.sidebar.warning("Deployed out of step: "
                           + "; ".join(behind)
                           + ". Push the remaining files, then Reboot.")


def render_view_switcher():
    """Chooses between browsing one agency and the cross-agency PICO view."""
    st.sidebar.title("\U0001F9ED View")
    render_build_warning()
    options = ["Browse by HTA body"]
    if _PICO_READY:
        options.append("\U0001F3AF PICO precedent")
    if _BATCH_READY:
        options.append("\U0001F4C4 Screen a list")
    choice = st.sidebar.radio("View", options, key="w_top_view",
                              label_visibility="collapsed")
    if choice.endswith("PICO precedent"):
        st.sidebar.caption(("G-BA and HAS at once (🔒 NICE: "
                            f"{NICE_LOCKED_MESSAGE.lower()}). " if NICE_LOCKED
                            else "All three agencies at once. ")
                           + "Give it a molecule, or an indication to find "
                             "analogues by.")
    elif choice.endswith("Screen a list"):
        st.sidebar.caption("Upload a CSV or Excel list of molecules or "
                           "appraisal IDs and screen the whole list at "
                           "once.")
    st.sidebar.divider()
    return choice


def _hta_body_changed():
    """Radio callback. Picking the locked NICE option snaps back to the body
    the user was on, and leaves a notice for the run that follows."""
    if NICE_LOCKED and st.session_state.get("hta_body") == "NICE":
        st.session_state["hta_body"] = st.session_state.get("_hta_body_last", "G-BA")
        st.session_state["_nice_lock_notice"] = True
    else:
        st.session_state["_hta_body_last"] = st.session_state.get("hta_body")


def render_agency_switcher():
    counts = {"NICE": TOTAL_ROWS}
    for agency, cfg in AGENCY_CONFIG.items():
        counts[agency] = len(load_agency_sheet(cfg["sheet"], data_version()))
    st.sidebar.title("🌍 HTA body")
    options = list(AGENCY_LABELS)
    if NICE_LOCKED:
        # The G-BA opens on arrival; NICE sits last, behind a lock. A session
        # left on NICE from before the lock is moved to the G-BA too.
        options = [k for k in options if k != "NICE"] + ["NICE"]
        if st.session_state.get("hta_body") in (None, "NICE"):
            st.session_state["hta_body"] = "G-BA"

    def label(k):
        if k == "NICE" and NICE_LOCKED:
            return f"🔒 {AGENCY_LABELS[k]} · locked"
        return f"{AGENCY_LABELS[k]} · {counts.get(k, 0):,}"

    choice = st.sidebar.radio(
        "HTA body",
        options,
        format_func=label,
        key="hta_body",
        label_visibility="collapsed",
        on_change=_hta_body_changed,
    )
    if st.session_state.pop("_nice_lock_notice", False):
        st.sidebar.warning(f"NICE: {NICE_LOCKED_MESSAGE}", icon="🔒")
        st.toast(f"🔒 NICE: {NICE_LOCKED_MESSAGE}")
    if NICE_LOCKED and choice == "NICE":
        choice = "G-BA"
    st.sidebar.caption(
        (f"🔒 NICE: {NICE_LOCKED_MESSAGE.lower()} · " if NICE_LOCKED
         else "NICE weighs cost-effectiveness for the NHS · ")
        + "the G-BA rates added clinical benefit against a comparator it sets · HAS "
          "rates clinical benefit (SMR/ASMR) and decides early access.")
    # Passage language. Drawn beside the HTA body switch, not inside the
    # citation panel, so it is visible before a record is opened. Only shown
    # when a translations.json actually exists, and never for NICE, which is
    # already English. source_citations reads this through _show_english();
    # the "w_" prefix keeps the choice when switching HTA body.
    if choice in ("G-BA", "HAS") and getattr(
            source_citations, "translations_loaded", lambda: False)():
        render_language_switches(only=choice)
    st.sidebar.divider()
    return choice


# ── HTA body switcher ────────────────────────────────────────────────────────
# Rendered first so it sits at the top of the sidebar. The NICE page below is
# the original script; the other agencies render their own page and stop the
# run here, so none of the NICE code executes for them.

_VIEW = render_view_switcher()
if _VIEW.endswith("PICO precedent"):
    render_pico_page()
    st.stop()
if _VIEW.endswith("Screen a list"):
    render_batch_page()
    st.stop()

HTA_BODY = render_agency_switcher()
# While NICE is locked the NICE page below never runs: every visit lands on
# an agency page (the G-BA by default) and stops here.
if NICE_LOCKED or HTA_BODY != "NICE":
    render_agency_view("G-BA" if HTA_BODY == "NICE" else HTA_BODY)
    st.stop()


# Header

st.title(f"💊 {PRODUCT_NAME}")
st.markdown("*NICE, G-BA and HAS appraisals — comparators, decisions and "
            "the passages behind them*")
# "Complete NICE database" was an overclaim: these are the pharmaceutical
# technology appraisals, not NICE's diagnostics, medtech, interventional
# procedures or guidelines. The counts are per agency, and each is what the
# corpus holds rather than what the agency has published.
_counts = [f"{TOTAL_ROWS:,} NICE pharmaceutical technology appraisals"]
for _label, _key in (("G-BA", "gba"), ("HAS", "has")):
    try:
        _frame = load_pico_data(data_version(),
                                getattr(_pico_sim, "SCHEMA", 0))[_key]
        _counts.append(f"{len(_frame):,} {_label}")
    except Exception:
        pass
st.caption(" · ".join(_counts))
st.caption(NOT_AFFILIATED)

tagged_total = int(df["line_of_therapy"].notna().sum())
with st.expander("Scope & coverage — read before benchmarking"):
    tagged_areas = (
        df[df["line_of_therapy"].notna()]["therapeutic_area"]
        .value_counts()
        .drop(labels=["Other / Multiple therapy areas"], errors="ignore")
        .head(5).index.tolist()
    )
    st.markdown(f"""
This tool operates at two levels of depth.

**Precedent browsing** works across all **{TOTAL_ROWS:,}** appraisals — search,
filter, decision history, rejection reasoning, and links to NICE guidance.

**Weighted similarity benchmarking** requires structured tags (line of therapy,
mechanism of action, biomarker, comparator type). These are currently populated
for **{tagged_total}** appraisals, concentrated in {', '.join(tagged_areas)}.
Outside those areas, the tool falls back to indication-keyword retrieval and says so.
Where a row has been through this tagging process, the specific basis for each tag
is available — look for "How this row's similarity tags were assigned" wherever
that appraisal appears.

**Curated reliability approach:** rather than relying solely on automated AI extraction
at scale, this dataset uses a curated review layer for key appraisal fields and retains
source/provenance information where available. Automated extraction is treated as a
starting point, not verification in itself. The aim is to prioritise traceability and
auditability over maximising the number of fields extracted automatically.

**Disease area (Therapy Area filter):** this classification covers all
{TOTAL_ROWS:,} rows and predates the tagging pass above — it isn't independently
documented in this dataset. Treat it as a useful first-pass filter rather than a
verified clinical classification, and cross-check against the indication text or
the linked NICE guidance for anything you're relying on.

**Guidance status:** {int((df['guidance_status'] == 'Replaced / withdrawn').sum())}
appraisals have an explicit note that they were later replaced or withdrawn, and
{int((df['guidance_status'] == 'Current').sum())} are confirmed still current.
The remaining {int((df['guidance_status'] == 'Not checked').sum())} were never
checked for supersession — the sidebar filter hides only the confirmed-replaced
set by default, since "not checked" and "confirmed current" are different claims.

**Published ICERs** exist for **{int(df['icer_lower'].notna().sum())}** appraisals.
Most modern NICE appraisals withhold cost-effectiveness results under confidential
commercial arrangements. Where that applies, the numeric field is deliberately left
empty and the qualitative position is recorded separately — a NICE threshold is
never encoded as if it were an observed ICER.
    """)
    log = load_enrichment_log(data_version())
    if log is not None:
        st.markdown("**Enrichment log**")
        # Cast to string: the log mixes counts and words ('Present') in one
        # column, which Arrow cannot serialise as a single type.
        st.dataframe(log.astype(str), width="stretch", hide_index=True)

st.divider()


# Sidebar filters

st.sidebar.title("🔍 Filters")

search = st.sidebar.text_input(
    "Search",
    placeholder="Drug, brand, indication or TA ID",
    help="Searches generic name, brand name, indication and appraisal ID.",
    key="w_nice_search",
)

therapeutic_areas = sorted(df["therapeutic_area"].dropna().astype(str).unique())
selected_areas = st.sidebar.multiselect(
    "Therapy / disease area", therapeutic_areas,
    help="Leave empty to include all areas.",
    key="w_nice_areas",
)

decisions = sorted(df["decision_simple"].dropna().astype(str).unique(), key=str.lower)
selected_decisions = st.sidebar.multiselect(
    "Decision", decisions, help="Leave empty to include all decisions.",
    key="w_nice_decisions",
)

st.session_state.setdefault("w_nice_hide_replaced", True)
hide_replaced = st.sidebar.checkbox(
    "Hide replaced / withdrawn guidance",
    key="w_nice_hide_replaced",
    help=(
        f"{int((df['guidance_status'] == 'Replaced / withdrawn').sum())} appraisals have an "
        f"explicit replacement or withdrawal note and are hidden by default. "
        f"{int((df['guidance_status'] == 'Not checked').sum())} appraisals were never checked "
        f"for supersession — these stay visible either way, since 'not checked' isn't the same "
        f"claim as 'confirmed current.'"
    ),
)

year_min = int(df["year_start"].min())
year_max = int(df["year_start"].max())
init_range_state("w_nice_years", year_min, year_max)
year_range = st.sidebar.slider(
    "Appraisal year range", min_value=year_min, max_value=year_max,
    step=1, key="w_nice_years",
    help="NICE fiscal years, mapped to their start year (2024/25 shows as 2024).",
)

st.sidebar.caption(
    f"Showing {year_range[0]}–{year_range[1]}. "
    "Use the handles to select a span such as the last five years."
)

filtered_df = df.copy()
if search:
    needle = re.sub(r"\s+", " ", search.strip().lower())
    filtered_df = filtered_df[
        filtered_df["search_blob"].str.contains(needle, case=False, na=False, regex=False)
    ]
if selected_areas:
    filtered_df = filtered_df[filtered_df["therapeutic_area"].isin(selected_areas)]
if selected_decisions:
    filtered_df = filtered_df[filtered_df["decision_simple"].isin(selected_decisions)]
if hide_replaced:
    filtered_df = filtered_df[filtered_df["guidance_status"] != "Replaced / withdrawn"]
filtered_df = filtered_df[
    filtered_df["year_start"].between(year_range[0], year_range[1])
]

# Evidence attributes: attach first so the filters can offer only values that
# actually occur in the current result set, then narrow. Both are no-ops when
# evidence_attributes.json is absent.
filtered_df, _ev_matched = nice_attributes.attach(filtered_df)
_ev_selections, _ev_options = nice_attributes.sidebar_filters(
    filtered_df["appraisal_id"] if "appraisal_id" in filtered_df.columns else []
)
_ev_before = len(filtered_df)
filtered_df = nice_attributes.apply_filters(
    filtered_df, _ev_selections, **_ev_options
)


# Metrics — one card per decision category so they reconcile

st.metric("Total Appraisals", len(filtered_df))
metric_cols = st.columns(len(decisions))
for col, decision in zip(metric_cols, decisions):
    with col:
        st.metric(decision, int((filtered_df["decision_simple"] == decision).sum()))

if nice_attributes.available():
    _n_coded, _n_total = nice_attributes.coverage(filtered_df["appraisal_id"])
    _note = (f"Evidence attributes coded for {_n_coded} of these {_n_total} "
             f"appraisals.")
    if _ev_selections:
        _note += (f" Attribute filters narrowed {_ev_before} → "
                  f"{len(filtered_df)}.")
    _note += (" Values marked ~ are where two independent extraction passes "
              "disagreed — about 11% of cells, mostly the stance fields.")
    st.caption(_note)

st.divider()

if _ITC_READY:
    itc_chart.render(st, filtered_df["appraisal_id"].tolist(),
                     key="nice_itc",
                     title="Indirect comparison methods in these appraisals")
    st.divider()

export_cols = [c for c in filtered_df.columns if c != "search_blob"]
buffer = io.BytesIO()
filtered_df[export_cols].to_excel(buffer, index=False)
st.download_button(
    "📥 Download Filtered Results",
    data=buffer.getvalue(),
    file_name="nice_filtered.xlsx",
    mime=XLSX_MIME,
)

st.caption(f"Showing {len(filtered_df):,} of {TOTAL_ROWS:,} appraisals")

table_cols = ["appraisal_id", "drug_name", "brand_name", "indication",
              "therapeutic_area", "decision_simple", "year_label", "url"]
st.dataframe(
    filtered_df[table_cols].rename(columns={
        "appraisal_id": "TA ID",
        "drug_name": "Drug (INN)",
        "brand_name": "Brand",
        "indication": "Indication",
        "therapeutic_area": "Therapy Area",
        "decision_simple": "Decision",
        "year_label": "Year",
        "url": "NICE Link",
    }),
    width="stretch", hide_index=True,
)

st.divider()
st.subheader("📋 Drug Detail")
drug_options = sorted(filtered_df["drug_name"].dropna().unique().tolist())
if drug_options:
    selected_drug = st.selectbox("Select a drug", drug_options)
    render_nice_cross_agency(filtered_df[filtered_df["drug_name"] == selected_drug])
    for _, row in filtered_df[filtered_df["drug_name"] == selected_drug].iterrows():
        with st.expander(f"{row['appraisal_id']} - {row['indication']}"):
            c1, c2, c3 = st.columns(3)
            c1.metric("Decision", row["decision_simple"])
            c2.metric("Year", row["year_label"])
            c3.metric("Appraisal Type", row["appraisal_type"])
            brand = row.get("brand_name")
            if pd.notna(brand) and str(brand).strip().lower() != "not specified":
                st.caption(f"Brand name: {brand}")

            status_note = row.get("current_guidance_status")
            if row["guidance_status"] == "Replaced / withdrawn" and pd.notna(status_note):
                st.warning(f"Guidance status: {status_note}")
            elif row["guidance_status"] == "Current":
                st.caption("Guidance status: current — no replacement or withdrawal recorded.")
            else:
                st.caption("Guidance status: not checked for supersession in this dataset.")

            tag_basis = row.get("tag_basis")
            if pd.notna(tag_basis):
                with st.expander("How this row's similarity tags were assigned"):
                    st.caption(tag_basis)

            if pd.notna(row.get("rejection_reasoning")):
                st.caption(str(row["rejection_reasoning"])[:300])
            st.markdown(f"[View NICE Guidance]({row['url']})")
else:
    st.info("No appraisals match the current filters.")


# Analysis charts

st.divider()
st.subheader("📊 Analysis")


def _nice_extracted_for(appraisal_id):
    """Comparators pulled from the committee discussion for this appraisal."""
    try:
        data = load_pico_data(data_version(), getattr(_pico_sim, "SCHEMA", 0))
        store = data.get("nice_extracted") or {}
    except Exception:
        return []
    return store.get(str(appraisal_id).strip().upper()) or []


def render_nice_record(row):
    """The detail behind one appraisal, in the shape the G-BA record uses.

    Everything here was already in the dataset and never shown: the table
    gave drug, decision and indication, and a reader had to open NICE to
    learn the ICER, the comparator or why it was turned down."""
    aid = _text(row.get("appraisal_id"))
    title = " · ".join(x for x in (aid, _text(row.get("drug_name"))) if x)
    brand = _text(row.get("brand_name"))
    st.markdown(f"#### {_md_safe(title)}"
                + (f" ({_md_safe(brand)})" if brand else ""))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Decision", _text(row.get("decision_simple")) or "—")
    m2.metric("Year", _text(row.get("year_label")) or "—")
    m3.metric("Type", _text(row.get("appraisal_type")) or "—")
    m4.metric("Status", _text(row.get("current_guidance_status")) or "Current")

    indication = _text(row.get("indication"))
    if indication:
        st.markdown(f"**Indication** — {_md_safe(indication)}")

    # An ICER tile would read "—" on 97% of appraisals, which says the tool
    # failed to find a number rather than that NICE never recorded one here.
    # Shown as a line only where there is a figure.
    low, high = row.get("icer_lower"), row.get("icer_upper")
    low = low if pd.notna(low) else None
    high = high if pd.notna(high) else None
    if low or high:
        if low and high and low != high:
            figure = f"£{low:,.0f}–£{high:,.0f}"
        else:
            figure = f"£{(low or high):,.0f}"
        st.markdown(f"**ICER per QALY** — {figure}")

    st.markdown("**Comparator**")
    extracted = _nice_extracted_for(aid)
    if extracted:
        frame = pd.DataFrame([{
            "Comparator": item.get("comparator", ""),
            "Mentions": item.get("mentions", 0),
            "Ruled out": item.get("ruled_out", 0),
            "What the committee said": item.get("quote", ""),
            "Source": item.get("url", ""),
        } for item in extracted])
        st.dataframe(
            frame, hide_index=True, width="stretch",
            column_config={
                "Source": st.column_config.LinkColumn("Source",
                                                      display_text="Open ↗"),
                "What the committee said": st.column_config.TextColumn(
                    "What the committee said", width="large"),
                "Ruled out": st.column_config.NumberColumn(
                    "Ruled out", help="Times the committee named this "
                                      "therapy only to exclude it as a "
                                      "comparator.", format="%d"),
            })
        st.caption("Extracted from the committee discussion, not a NICE "
                   "database field. The quote is what it was read from.")
    else:
        field = _text(row.get("comparator"))
        kind = _text(row.get("comparator_type"))
        if field and not field.lower().startswith("see nice"):
            st.markdown(_md_safe(field) + (f" · _{_md_safe(kind)}_"
                                           if kind else ""))
        else:
            st.caption("No comparator identified in extracted data for this appraisal — its "
                       "committee discussion is not published in a form the "
                       "extraction can read.")

    reason = _text(row.get("primary_reason_category"))
    detail = (_text(row.get("rejection_reasoning"))
              or _text(row.get("detailed_reasoning")))
    short = _text(row.get("rejection_reason"))
    if reason or detail or short:
        st.markdown("**Why the committee decided this**")
        if reason:
            st.markdown(f"_{_md_safe(reason)}_")
        if short and short != reason:
            st.markdown(_md_safe(short))
        if detail:
            st.markdown(_md_safe(detail))

    restriction = _text(row.get("restriction_note")) or _text(
        row.get("restriction_type"))
    if restriction:
        st.markdown(f"**Restriction** — {_md_safe(restriction)}")

    economics = [x for x in (_text(row.get("economic_evidence_source")),
                             _text(row.get("icer_evidence_note")),
                             _text(row.get("high_cost_note"))) if x]
    if economics:
        with st.expander("Economic evidence"):
            for line in economics:
                st.markdown(_md_safe(line))

    provenance = [x for x in (_text(row.get("decision_reason_source_basis")),
                              _text(row.get("reasoning_verification")),
                              _text(row.get("tag_basis"))) if x]
    if provenance:
        with st.expander("Where this came from"):
            for line in provenance:
                st.markdown(_md_safe(line))

    links = []
    if _text(row.get("url")):
        links.append(f"[NICE guidance ↗]({_text(row['url'])})")
    if _text(row.get("committee_material_or_source_url")):
        links.append("[Committee material ↗]"
                     f"({_text(row['committee_material_or_source_url'])})")
    if links:
        st.markdown(" · ".join(links))


COLORS = {
    "Recommended": "#2ecc71",
    "Not Recommended": "#e74c3c",
    "Managed Access": "#f39c12",
    "Optimised": "#3498db",
    "Terminated": "#95a5a6",
    "Only in Research": "#9b59b6",
}

if filtered_df.empty:
    st.info("No data to chart with the current filters.")
else:
    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown("**Decision Breakdown**")
        st.plotly_chart(
            px.pie(filtered_df, names="decision_simple", color="decision_simple",
                   color_discrete_map=COLORS, hole=0.4),
            width="stretch",
        )

    with col_right:
        st.markdown("**Approvals Over Time**")
        # Sorted on numeric year_start, not the label string — otherwise
        # publication-dated rows sort alphabetically ahead of the fiscal years.
        yearly = (
            filtered_df[filtered_df["decision_simple"].isin(
                ["Recommended", "Not Recommended", "Managed Access", "Optimised"])]
            .groupby(["year_start", "year_label", "decision_simple"])
            .size().reset_index(name="count")
            .sort_values("year_start")
        )
        fig2 = px.line(yearly, x="year_label", y="count", color="decision_simple",
                       color_discrete_map=COLORS, markers=True)
        fig2.update_layout(
            xaxis_tickangle=-45,
            xaxis={"categoryorder": "array",
                   "categoryarray": yearly.sort_values("year_start")["year_label"].unique()},
        )
        st.plotly_chart(fig2, width="stretch")

    st.markdown("**Decision by Appraisal Type**")
    td = filtered_df.groupby(["appraisal_type", "decision_simple"]).size().reset_index(name="count")
    st.plotly_chart(
        px.bar(td, x="appraisal_type", y="count", color="decision_simple",
               color_discrete_map=COLORS, barmode="stack"),
        width="stretch",
    )


# HTA Evidence Explorer

st.divider()
st.subheader("🔎 HTA Evidence Explorer")
st.markdown(f"*Structured retrieval and synthesis of comparable NICE appraisals — "
            f"{TOTAL_ROWS:,} decisions indexed*")

col_a, col_b = st.columns(2)
with col_a:
    drug_name = st.text_input(
        "Drug Name (optional)", placeholder="e.g. Adagrasib",
        help="Leave blank to search for analogues by indication alone, without a named "
             "product in mind.",
        key="w_nice_drug_name")
    indication = st.text_input("Indication", placeholder="e.g. Advanced NSCLC",
                               key="w_nice_indication")
    st.session_state.setdefault("w_nice_icer_provided", True)
    icer_provided = st.checkbox(
        "I have an ICER estimate",
        help="Uncheck to search precedent first and see the ICER range achieved, "
             "without committing to a figure upfront.",
        key="w_nice_icer_provided")
    if icer_provided:
        st.session_state.setdefault("w_nice_icer_low", 50000)
        st.session_state.setdefault("w_nice_icer_high", 0)
        cost_col1, cost_col2 = st.columns(2)
        with cost_col1:
            estimated_cost_low = st.number_input(
                "Estimated ICER (£/QALY)", min_value=0, max_value=500000,
                step=5000, key="w_nice_icer_low")
        with cost_col2:
            estimated_cost_high = st.number_input(
                "Upper estimate (optional)", min_value=0, max_value=500000,
                step=5000, key="w_nice_icer_high",
                help="Leave at 0 for a single figure. Set above the lower estimate to "
                     "submit a range instead of one exact number.")
    else:
        estimated_cost_low = estimated_cost_high = None
        st.caption("No ICER entered — results will show comparable precedent and the "
                   "ICER range they achieved, without a risk-signal comparison.")
with col_b:
    st.session_state.setdefault("w_nice_eol", "No")
    end_of_life = st.radio("End of Life Indication?", ["Yes", "No", "Not specified"],
                           key="w_nice_eol")
    comparator = st.text_input("Main Comparator", placeholder="e.g. Docetaxel",
                               key="w_nice_comparator")
    appraisal_type = st.radio("Appraisal Type", ["STA", "MTA", "Not specified"],
                              key="w_nice_appraisal_type")
    keyword = st.text_input("Indication keyword for benchmarking",
                            placeholder="e.g. lung, breast, immunology, diabetes",
                            key="w_nice_keyword")
    st.caption("Abbreviations and phrases both work — 'NSCLC', 'Advanced NSCLC' and "
               "'non-small cell lung cancer' all resolve to the same retrieval set. "
               "Leave blank to search using the Indication field above instead.")

with st.expander("Advanced profile (improves similarity matching where tagged data is available)"):
    st.caption(
        f"Options are read from the Tag_Vocabulary sheet, so they always match the "
        f"tagged data exactly. {tagged_total} of {TOTAL_ROWS:,} appraisals carry these "
        f"tags — currently {', '.join(tagged_areas)}. Filling these in sharpens the "
        f"similarity score for those indications; elsewhere the tool falls back to "
        f"indication-keyword matching."
    )
    p1, p2 = st.columns(2)
    with p1:
        line_of_therapy_input = st.selectbox(
            "Line of therapy",
            vocab_options(VOCAB, "line_of_therapy",
                          ["Not specified", "First line", "Second line", "Third line+"]),
            key="w_nice_line_of_therapy")
        mechanism_input = st.selectbox(
            "Mechanism of action",
            vocab_options(VOCAB, "mechanism_of_action", ["Not specified"]),
            key="w_nice_mechanism")
        patient_population_size_input = st.selectbox(
            "Patient population size",
            vocab_options(VOCAB,"patient_population_size",["Not specified"]),
            key="w_nice_population_size")
    with p2:
        biomarker_input = st.selectbox(
            "Biomarker", vocab_options(VOCAB, "biomarker", ["Not specified"]),
            key="w_nice_biomarker")
        comparator_type_input = st.selectbox(
            "Comparator type",
            vocab_options(VOCAB, "comparator_type", ["Not specified"]),
            key="w_nice_comparator_type")

if "hta_query_ran" not in st.session_state:
    st.session_state.hta_query_ran = False
if "chat_signature" not in st.session_state:
    st.session_state.chat_signature = None
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

if st.button("Retrieve Comparable Appraisals", type="primary"):
    st.session_state.hta_query_ran = True
    # A genuinely new query resets the chat — its grounding data has changed.
    new_signature = (drug_name, indication, keyword, mechanism_input,
                      line_of_therapy_input, biomarker_input, comparator_type_input, patient_population_size_input)
    if new_signature != st.session_state.chat_signature:
        st.session_state.chat_history = []
        st.session_state.chat_signature = new_signature

if st.session_state.hta_query_ran:
    if not indication:
        st.warning("Please enter an indication.")
        st.stop()

    # 'Not specified' EOL status defaults to the standard threshold — flagged
    # explicitly rather than silently assuming end-of-life status either way.
    if end_of_life == "Yes":
        threshold = 50000
    else:
        threshold = 30000
    eol_unspecified = (end_of_life == "Not specified")

    # Single source of truth for how the submitted ICER (or its absence) is
    # displayed and compared. icer_provided (set by the checkbox above) gates
    # every verdict/threshold section below; estimated_cost stays a plain
    # number (the midpoint of a range, if one was given) so the existing
    # comparison math needs no further changes — only the sections that
    # render it to the user need to check icer_provided first.
    cost_is_range = bool(estimated_cost_high and estimated_cost_high > estimated_cost_low) \
        if icer_provided else False
    if icer_provided:
        estimated_cost = (
            (estimated_cost_low + estimated_cost_high) / 2 if cost_is_range
            else estimated_cost_low
        )
        cost_display = (f"£{estimated_cost_low:,}–£{estimated_cost_high:,}" if cost_is_range
                        else f"£{estimated_cost:,}")
    else:
        estimated_cost = 0
        cost_display = "Not provided"

    keyword_search, matched_synonym = resolve_keyword(keyword)
    used_indication_fallback = False
    if not keyword_search and indication:
        # The 'Indication' field is descriptive only and was never wired to
        # search — leaving 'keyword' blank meant benchmarking against the
        # ENTIRE database with no filter, which reads as "broken" to anyone
        # who assumed the Indication field itself was doing the searching.
        keyword_search, matched_synonym = resolve_keyword(indication)
        used_indication_fallback = True

    if keyword_search:
        similar = df[df["indication"].str.contains(
            keyword_search, case=False, na=False, regex=False)]
        if used_indication_fallback:
            st.caption(
                f"No benchmarking keyword entered — used the Indication field "
                f"('{indication.strip()}') instead, interpreted as '{keyword_search}'.")
        elif matched_synonym and matched_synonym != keyword_search:
            st.caption(f"Interpreted '{keyword.strip()}' as '{keyword_search}' for retrieval.")
    else:
        similar = df

    inferred_area = None
    if len(similar) > 0:
        area_mode = similar["therapeutic_area"].dropna()
        if len(area_mode) > 0:
            inferred_area = area_mode.mode().iloc[0]

    query_profile = {
        "_drug_name": drug_name,
        "therapeutic_area": inferred_area,
        "mechanism_of_action": mechanism_input,
        "line_of_therapy": line_of_therapy_input,
        "comparator_type": comparator_type_input,
        "biomarker": biomarker_input,
        "orphan_status": None,
        "appraisal_type": appraisal_type,
        "patient_population_size": patient_population_size_input
    }
    # Fields that represent genuinely optional profile depth. therapeutic_area
    # is auto-inferred (never a user choice) and appraisal_type is a required
    # radio that's always STA/MTA — including either here made this check
    # permanently True, so scoring silently activated even when the user
    # never touched the Advanced profile at all.
    OPTIONAL_PROFILE_FIELDS = (
        "mechanism_of_action", "line_of_therapy", "comparator_type",
        "biomarker", "orphan_status","patient_population_size"
    )
    query_has_tags = any(
        query_profile.get(k) and query_profile.get(k) != "Not specified"
        for k in OPTIONAL_PROFILE_FIELDS
    )

    if len(similar) > 0:
        dataset_max_year = int(similar["year_start"].max()) if similar["year_start"].notna().any() else None
        results = similar.apply(
            lambda r: calculate_similarity_score(query_profile, r, dataset_max_year), axis=1)
        similar = similar.copy()
        similar["_similarity_score"] = [r[0] for r in results]
        similar["_similarity_breakdown"] = [r[1] for r in results]
        similar["_similarity_max"] = [r[2] for r in results]
        similar["_same_drug"] = [r[3] for r in results]
        if similar["_similarity_score"].notna().any():
            similar = similar.sort_values("_similarity_score", ascending=False,
                                          na_position="last")

    total_similar = len(similar)
    recommended_count = int((similar["decision_simple"] == "Recommended").sum())
    optimised_count = int((similar["decision_simple"] == "Optimised").sum())
    rejected_count = int((similar["decision_simple"] == "Not Recommended").sum())
    managed_count = int((similar["decision_simple"] == "Managed Access").sum())
    terminated_count = int((similar["decision_simple"] == "Terminated").sum())
    approval_rate = ((recommended_count + optimised_count) / total_similar * 100
                     if total_similar else 0)
    termination_rate = (terminated_count / total_similar * 100) if total_similar else 0

    if total_similar == 0:
        st.warning(
            f"No appraisals matched '{keyword.strip()}'. Try a broader term — "
            f"'lung', 'breast', 'colorectal', 'myeloma' — or leave the keyword blank "
            f"to benchmark against the full database."
        )
        st.stop()

    st.markdown("---")
    assessment_label = drug_name if drug_name else f"analogue search — {indication}"
    st.markdown(f"### Assessment for {assessment_label}")

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("WTP Threshold", f"£{threshold:,}")
    r2.metric("Your ICER" if icer_provided else "ICER Status", cost_display)
    r3.metric("Similar Appraisals", total_similar)
    r4.metric("Recommendation Proportion (retrieved set)", f"{approval_rate:.0f}%")

    s1, s2, s3, s4, s5 = st.columns(5)
    s1.metric("Recommended", recommended_count)
    s2.metric("Optimised", optimised_count)
    s3.metric("Not Recommended", rejected_count)
    s4.metric("Managed Access", managed_count)
    s5.metric("Terminated", terminated_count)

    patterns = []
    scoring_active = query_has_tags and has_tag_coverage(similar)

    st.markdown("**Similar appraisals found:**")
    if not query_has_tags:
        st.caption(
            "Ranked by indication keyword match only — fill in the Advanced profile "
            "above to enable weighted similarity scoring against tagged appraisals.")
    elif not has_tag_coverage(similar):
        st.caption(
            f"Advanced profile fields were entered, but none of the retrieved appraisals "
            f"in this indication carry structured tags. Weighted scoring covers "
            f"{tagged_total} tagged appraisals ({', '.join(tagged_areas)}). "
            f"Showing keyword-matched results instead.")
    else:
        st.caption(
            "Ranked by weighted similarity score where tags are available on both sides. "
            "Expand a row below to see which factors matched and what each was worth.")

    rename_map = {
        "drug_name": "Drug", "brand_name": "Brand", "decision_simple": "Decision",
        "indication": "Indication", "year_label": "Year", "appraisal_id": "Appraisal ID",
    }

    if scoring_active:
        disp = similar.head(10).copy()
        disp["Similarity"] = disp["_similarity_score"].apply(
            lambda x: f"{x:.0f}%" if pd.notna(x) else "—")
        # The percentage is computed over whatever COULD be scored, so a
        # sparsely-tagged appraisal can outrank a well-matched one on a much
        # smaller denominator. Showing the denominator keeps that visible
        # rather than letting a thin match masquerade as a strong one.
        disp["Scored on"] = disp["_similarity_max"].apply(
            lambda x: f"{x:.0f}/100 pts" if pd.notna(x) and x else "—")
        disp["Drug"] = disp.apply(
            lambda r: (r["drug_name"] + " 🔁") if r.get("_same_drug") else r["drug_name"], axis=1)
        _picked = st.dataframe(
            disp[["Drug", "brand_name", "decision_simple", "indication",
                  "year_label", "appraisal_id", "Similarity",
                  "Scored on"]].rename(columns=rename_map),
            width="stretch", hide_index=True, on_select="rerun",
            selection_mode="single-row", key="w_nice_similar_scored")
        st.caption(
            "**Scored on** is how many of the 100 possible points were actually "
            "assessable for that appraisal. A high percentage on a low denominator "
            "means few factors were comparable — not a strong match. Compare "
            "appraisals with similar denominators.")
        if disp["_same_drug"].any():
            st.caption("🔁 = same drug name as your query, appraised previously under a "
                       "different TA number.")

        st.markdown("**Similarity breakdown by appraisal:**")
        st.caption(
            "Points earned / points possible per factor. Factors your query didn't "
            "specify are omitted entirely — not counted as a miss.")
        for _, row in similar[similar["_similarity_score"].notna()].head(5).iterrows():
            tag = " 🔁 same drug, prior appraisal" if row.get("_same_drug") else ""
            with st.expander(
                f"{row['drug_name']} ({row['appraisal_id']}) — "
                f"{row['_similarity_score']:.0f}% overall similarity "
                f"(scored on {row['_similarity_max']:.0f}/100 possible points){tag}"
            ):
                for f in row["_similarity_breakdown"]:
                    if f["status"] == "not_available":
                        st.markdown(f"⬜ **{f['label']}** — not tagged for this appraisal (excluded)")
                    else:
                        mark = ("✅" if f["points"] >= f["weight"] * 0.99
                                else "🟡" if f["points"] > 0 else "❌")
                        st.markdown(f"{mark} **{f['label']}**: {f['points']:g}/{f['weight']}")
                if pd.notna(row.get("tag_basis")):
                    st.caption(f"Tagging basis: {row['tag_basis']}")
    else:
        disp = similar.head(10).copy()
        # _same_drug is computed for every row regardless of scoring mode —
        # only the scored branch was checking it. Without this, querying an
        # already-approved drug silently includes its own real NICE decision
        # in the "similar precedent" table with no indication that's what
        # happened, which can make the recommendation-proportion figure look
        # more reassuring than the actual comparator evidence supports.
        disp["Drug"] = disp.apply(
            lambda r: (r["drug_name"] + " 🔁") if r.get("_same_drug") else r["drug_name"], axis=1)
        _picked = st.dataframe(
            disp[["Drug", "brand_name", "decision_simple", "indication",
                  "year_label", "appraisal_id"]].rename(columns=rename_map).head(10),
            width="stretch", hide_index=True, on_select="rerun",
            selection_mode="single-row", key="w_nice_similar_plain")
        if disp["_same_drug"].any():
            st.caption("🔁 = same drug name as your query, appraised previously under a "
                       "different TA number — this is that drug's own precedent, not an "
                       "independent comparator.")

    _chosen = []
    try:
        _chosen = list(_picked.selection.rows)
    except Exception:
        _chosen = []
    if len(disp):
        _at = _chosen[0] if _chosen and _chosen[0] < len(disp) else 0
        st.divider()
        render_nice_record(disp.iloc[_at])
        if not _chosen:
            st.caption("Showing the top result — click any row above to "
                       "open another.")

    # ── Era trend ──────────────────────────────────────────
    if total_similar >= 3:
        era_df = similar.dropna(subset=["year_start"]).copy()
        if len(era_df) >= 3:
            # Bin edges and labels now agree; the previous build labelled the
            # (1998, 2010] bin as "2005-2010" while it held rows from 2001.
            era_df["_era"] = pd.cut(
                era_df["year_start"],
                bins=[1999, 2010, 2016, 2022, 2030],
                labels=["2000–2010", "2011–2016", "2017–2022", "2023–2026"],
            )
            era_stats = (
                era_df.groupby("_era", observed=True)
                .agg(n=("decision_simple", "size"),
                     rate=("decision_simple",
                           lambda s: s.isin(["Recommended", "Optimised"]).sum() / len(s) * 100))
                .dropna()
            )
            if len(era_stats) > 0:
                st.markdown("**Recommendation rate by era (retrieved set):**")
                fig_era = px.bar(
                    x=era_stats.index.astype(str), y=era_stats["rate"],
                    labels={"x": "Era", "y": "Recommendation rate (%)"},
                    text=[f"{r:.0f}% (n={int(n)})"
                          for r, n in zip(era_stats["rate"], era_stats["n"])],
                    color_discrete_sequence=["#3498db"])
                fig_era.update_traces(textposition="outside")
                fig_era.update_layout(height=300, margin=dict(t=20, b=10), yaxis_range=[0, 105])
                st.plotly_chart(fig_era, width="stretch")
                st.caption(
                    "Recommendation rate = Recommended + Optimised as a share of retrieved "
                    "appraisals in that era; 'n' is the count behind each bar. Treat small-n "
                    "eras as indicative only — earlier eras may not reflect current NICE "
                    "methods, managed access frameworks, or NHS treatment pathways.")

    # ── Economic evidence ──────────────────────────────────
    st.markdown("**Economic evidence in this retrieved set**")

    with_icer = similar[similar["icer_lower"].notna()]
    has_note = similar["icer_evidence_note"].notna() & (
        similar["icer_evidence_note"].astype(str).str.strip().str.lower() != "not specified")
    note_only = similar[has_note & similar["icer_lower"].isna()]

    e1, e2, e3 = st.columns(3)
    e1.metric("Public numeric ICER", len(with_icer))
    e2.metric("Qualitative / confidential only", len(note_only))
    e3.metric("No economic detail extracted",
              total_similar - len(with_icer) - len(note_only))

    if len(with_icer) > 0:
        with_icer = with_icer.copy()

        with_icer["_icer_type"] = with_icer.apply(classify_historical_icer,axis=1)
        # Aggregate statistics must only use genuine point estimates
        point_icers = with_icer[with_icer["_icer_type"] == "point_estimate"]
        approved_point_icers = point_icers[
            point_icers["decision_simple"].isin(["Recommended", "Optimised"])]

        if len(approved_point_icers) > 0:
            i1, i2, i3 = st.columns(3)

            i1.metric(
                "Lowest point-estimate ICER",
                f"£{approved_point_icers['icer_lower'].min():,.0f}")
            i2.metric(
                "Highest point-estimate ICER",
                f"£{approved_point_icers['icer_lower'].max():,.0f}")

            avg = point_icers["icer_lower"].mean()

            if icer_provided:
                i3.metric(
                    "Your ICER vs point-estimate mean",
                    f"{'Above' if estimated_cost > avg else 'Below'} (£{avg:,.0f})")
            else:
                i3.metric(
                    "Mean point-estimate ICER",
                    f"£{avg:,.0f}")
        else:
            st.caption(
                "No confirmed point-estimate ICERs are available for aggregate benchmarking "
                "in this retrieved set."
            )

        icer_display = with_icer.copy()

        icer_display["ICER"] = icer_display.apply(
            lambda r: format_historical_icer(r, include_type=False),
            axis=1)

        icer_display["ICER Type"] = icer_display.apply(
            lambda r: ICER_TYPE_LABELS[classify_historical_icer(r)],
            axis=1)

        icer_cols = [
            "appraisal_id",
            "drug_name",
            "indication",
            "ICER",
            "ICER Type",
            "decision_simple",
            "economic_source_document_type",]

        st.dataframe(
            icer_display[icer_cols].rename(columns={
                "appraisal_id": "TA ID",
                "drug_name": "Drug",
                "indication": "Indication",
                "decision_simple": "Decision",
                "economic_source_document_type": "Source Document",
            }),
            width="stretch",
            hide_index=True)
        st.caption(
            "Published figures are not consistently labelled as company base-case, "
            "EAG-corrected, or committee-preferred. Treat as indicative published values, "
            "not confirmed accepted ICERs.")

    if len(note_only) > 0:
        with st.expander(
            f"Appraisals with a qualitative economic position only ({len(note_only)})"
        ):
            st.caption(
                "Cost-effectiveness results withheld under confidential commercial "
                "arrangements. The qualitative position is recorded; no numeric ICER is "
                "imputed, and a stated NICE threshold is never treated as an observed ICER.")
            for _, row in note_only.head(10).iterrows():
                st.markdown(f"**{row['appraisal_id']} — {row['drug_name']}**")
                st.markdown(f"> {row['icer_evidence_note']}")

    # ── Rejection reasoning ────────────────────────────────
    patterns = []
    rejected_similar = similar[similar["decision_simple"] == "Not Recommended"]

    if len(rejected_similar) > 0:
        ranked_themes, theme_sample, theme_sources = synthesise_themes(rejected_similar, query_profile = query_profile, all_comparables=similar,indication=indication)
        patterns = [(label, count) for label, (emoji, count) in ranked_themes]
        if ranked_themes:
            st.markdown(f"**Common themes across {theme_sample} rejected comparable appraisals:**")
            st.dataframe(
                pd.DataFrame([{"Theme": f"{emoji} {label}",
                               "Frequency": (
                                   # Two labels are counted over every
                                   # comparable, the rest over the
                                   # rejected subset. Spell the basis out
                                   # or the column mixes denominators.
                                   f"{count} of {len(similar)} comparable"
                                   if label in (
                                       "Treatment effect waning / durability uncertainty",
                                       "Population mismatch with retrieved precedent",
                                   )
                                   else f"{count} of {theme_sample} rejected"
                               )}
                              for label, (emoji, count) in ranked_themes]),
                width="stretch", hide_index=True)

            for label, (emoji, count) in ranked_themes:
                with st.expander(f"Where '{label}' was raised"):
                    for aid in theme_sources.get(label, []):
                        qr = similar[similar["appraisal_id"] == aid]
                        fallback = None
                        if len(qr) > 0:
                            source_row = qr.iloc[0]
                            # Preference order still holds - the committee's own
                            # comment beats a generated summary - but only when
                            # it is COMPLETE. original_nice_comment is stored
                            # pre-truncated at 80 chars with the ellipsis baked
                            # into the value, so taking the first non-stub
                            # candidate showed 80 characters while 700 sat
                            # unused in the next column.
                            def _looks_truncated(text):
                                t = str(text).rstrip()
                                return t.endswith("...") or t.endswith("\u2026")

                            _cands = []
                            for col in ("original_nice_comment", "detailed_reasoning",
                                        "rejection_reasoning"):
                                value = source_row.get(col)
                                if pd.notna(value) and not committee_quotes.is_stub(value):
                                    _cands.append(str(value).strip())
                            _whole = [c for c in _cands if not _looks_truncated(c)]
                            if _whole:
                                fallback = _whole[0]
                            elif _cands:
                                # Everything available is cut off; show the most
                                # of it rather than the first of it.
                                fallback = max(_cands, key=len)
                        committee_quotes.render_theme_evidence(
                            aid, label, fallback_text=fallback, limit=1,
                            max_chars=900, fallback_chars=1600)

            st.caption(
                "Synthesised from committee reasoning across the rejected appraisals shown "
                "below. A theme count reflects how many of these specific appraisals raised "
                "that concern — not a general base rate for the indication.")

        has_detail_col = "primary_reason_category" in rejected_similar.columns
        with_reasoning = rejected_similar[rejected_similar["rejection_reasoning"].notna()]

        if len(with_reasoning) > 0:
            all_cards, concern_counter, comparison_size = build_concern_frequency(
                with_reasoning, has_detail_col)

            st.markdown("**Individual rejected appraisals:**")
            if comparison_size > 1:
                st.caption(
                    f"Each appraisal's concerns are compared against the other "
                    f"{comparison_size - 1} rejected appraisal(s) in this set, so you can "
                    f"see what's a shared pattern versus specific to that drug.")

            for row, card in all_cards[:5]:
                with st.expander(f"{row['drug_name']} - {row['indication']} ({row['year_label']})"):
                    st.markdown("**Committee conclusion**")
                    st.write(card["conclusion"])

                    if comparison_size > 1:
                        shared, unique = split_shared_unique(
                            card["concerns"], concern_counter, comparison_size)
                        if shared:
                            st.markdown("**Shared concerns** _(also raised in other rejected "
                                        "appraisals here)_")
                            for c, freq in shared:
                                st.markdown(f"- {c} — shared with {freq}/{comparison_size} appraisals")
                        if unique:
                            st.markdown("**Unique to this appraisal**")
                            for c in unique:
                                st.markdown(f"- {c}")
                        if not shared and not unique:
                            st.write("Specific concerns not itemised in source text — "
                                     "see full guidance below.")
                    else:
                        st.markdown("**Key evidence concerns**")
                        for c in card["concerns"]:
                            st.markdown(f"- {c}")

                    st.markdown("**Reported ICER**")
                    st.write(card["icer_line"])

                    with st.expander("Show full source text"):
                        st.write(card["raw"])

                    if pd.notna(row.get("url")):
                        st.markdown(f"[View NICE guidance — full committee discussion]({row['url']})")

    # ── Optimised set ──────────────────────────────────────
    optimised_similar = similar[similar["decision_simple"] == "Optimised"]
    if len(optimised_similar) > 0:
        has_restrictions = (
            "restriction_type" in optimised_similar.columns
            and optimised_similar["restriction_type"].notna().any()
        )
        st.markdown(f"**Optimised appraisals in this retrieved set ({len(optimised_similar)}):**")

        if has_restrictions:
            tagged_restr = optimised_similar[optimised_similar["restriction_type"].notna()]
            untagged_restr = len(optimised_similar) - len(tagged_restr)
            st.caption(
                "Recommended only within a restricted population or under specific "
                "conditions. Restriction type is extracted from committee guidance where "
                "available." + (
                    f" {untagged_restr} appraisal(s) below aren't yet tagged — review those "
                    f"directly in NICE guidance." if untagged_restr else ""
                )
            )
            for _, row in optimised_similar.head(10).iterrows():
                rtype = row.get("restriction_type")
                label = (
                    f"{row['drug_name']} — {rtype}"
                    if pd.notna(rtype) and rtype not in ("Not applicable", "Not specified")
                    else f"{row['drug_name']} — restriction not yet extracted"
                )
                with st.expander(f"{label} ({row['appraisal_id']})"):
                    st.markdown(f"**Indication:** {row['indication']}")
                    note = row.get("restriction_note")
                    if pd.notna(note) and str(note).strip().lower() not in (
                        "not applicable", "not specified"):
                        st.write(note)
                    else:
                        st.caption("No structured restriction detail extracted for this "
                                   "appraisal — see full guidance below.")
                    if pd.notna(row.get("url")):
                        st.markdown(f"[View NICE guidance]({row['url']})")
        else:
            # No tagged rows in this retrieved set at all — same fallback as before.
            st.caption(
                "Recommended only within a restricted population or under specific "
                "conditions. Structured restriction-type data is not yet extracted for "
                "this indication — review the specific restrictions directly in NICE "
                "guidance.")
            st.dataframe(
                optimised_similar[["drug_name", "indication", "year_label", "appraisal_id", "url"]]
                .head(10).rename(columns={
                    "drug_name": "Drug", "indication": "Indication", "year_label": "Year",
                    "appraisal_id": "Appraisal ID", "url": "NICE Link"}),
                width="stretch", hide_index=True)

    # ── Evidence gaps ──────────────────────────────────────
    nonroutine = similar[similar["decision_simple"].isin(
        ["Not Recommended", "Terminated", "Managed Access"])]
    if len(nonroutine) >= 3:
        gap_themes, gap_sample, _ = synthesise_themes(
            nonroutine, query_profile=query_profile, all_comparables=similar,
            indication=indication, max_examples=15)
        if gap_themes:
            st.markdown("**Evidence gaps suggested by historical precedent:**")
            st.caption(
                f"Based on {gap_sample} non-routine appraisals in this set. This does not "
                f"mean NICE will raise the same issues for this submission — it indicates "
                f"areas that have historically required careful justification.")
            for label, (emoji, count) in gap_themes:
                st.markdown(f"☑ {label}")

    # ── Evidence completeness ──────────────────────────────
    st.markdown("### Evidence Completeness")
    st.caption("How much of this assessment rests on solid data versus a thin or "
               "keyword-only match — read this before the sections below.")

    similarity_conf = 9 if scoring_active else (4 if query_has_tags else 2)
    icer_coverage = int(similar["icer_lower"].notna().sum())
    icer_conf = round(min(icer_coverage / max(total_similar, 1), 1.0) * 10)
    detail_coverage = int(similar["detailed_reasoning"].notna().sum())
    reasoning_conf = (round(min(detail_coverage / max(rejected_count, 1), 1.0) * 10)
                      if rejected_count > 0 else 5)
    sample_conf = round(min(total_similar / 10, 1.0) * 10)

    def _bar(n):
        return "█" * n + "░" * (10 - n)

    avg_conf = (similarity_conf + sample_conf + icer_conf + reasoning_conf) / 4
    confidence_label = "High" if avg_conf >= 7 else "Moderate" if avg_conf >= 4 else "Low"

    st.markdown(f"**Similarity match quality** `{_bar(similarity_conf)}` {similarity_conf}/10")
    st.markdown(f"**Clinical precedent (sample size)** `{_bar(sample_conf)}` {sample_conf}/10 "
                f"— {total_similar} appraisals retrieved")
    st.markdown(f"**Economic precedent (published ICER)** `{_bar(icer_conf)}` {icer_conf}/10 "
                f"— {icer_coverage}/{total_similar} with a reported ICER")
    if rejected_count > 0:
        st.markdown(f"**Committee reasoning detail** `{_bar(reasoning_conf)}` "
                    f"{reasoning_conf}/10 — {detail_coverage}/{rejected_count} rejections "
                    f"with structured detail")
    else:
        st.markdown("**Committee reasoning detail** — no rejected appraisals in this set")
    st.markdown(f"**Overall confidence: {confidence_label}**")

    # ── Evidence summary ───────────────────────────────────
    st.markdown("### Evidence Summary")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"""
**Retrieved appraisal set (by indication keyword match):**
- {total_similar} appraisals identified
- {recommended_count} recommended
- {optimised_count} optimised
- {rejected_count} not recommended
- {managed_count} managed access
- {terminated_count} terminated
- Recommendation proportion within this set: {approval_rate:.0f}%
        """)
        st.caption("Descriptive only — the proportion of retrieved appraisals that were "
                   "recommended, not a predicted probability for this drug.")
    with c2:
        icer_lines = (
            f"- Submitted ICER: {cost_display}/QALY\n"
            f"- WTP reference threshold: £{threshold:,}/QALY\n"
            f"- Position vs threshold: {((estimated_cost / threshold) - 1) * 100:+.0f}%\n"
            if icer_provided else
            f"- ICER: not provided — analogue/precedent search only\n"
            f"- WTP reference threshold (for reference): £{threshold:,}/QALY\n"
        )
        st.markdown(f"""
**Your submitted profile (hypothetical):**
{icer_lines}- Comparator: {comparator or 'Not specified'}
- Appraisal type: {appraisal_type}
        """)
        st.caption("These are the figures you entered, not historical or verified NICE values.")

    # ── Contextual considerations ──────────────────────────
    # Built completely BEFORE rendering. The previous build appended the
    # high-termination warning after the render loop, so it never appeared
    # in the app but was still passed into the PDF — the report carried a
    # risk flag the dashboard didn't show.
    st.markdown("**Contextual considerations:**")
    warnings_list = []
    context_facts = []

    yrs = similar["year_start"].dropna()
    if len(yrs) > 0:
        oldest, newest = int(yrs.min()), int(yrs.max())
        span = newest - oldest
        if span >= 10:
            warnings_list.append(
                f"Retrieved appraisals span {oldest} to {newest} ({span} years). NICE methods, "
                f"treatment pathways, comparator prices, and clinical practice have likely "
                f"changed materially over that period.")
        else:
            context_facts.append(f"Retrieved appraisals span {oldest} to {newest} ({span} years).")

    GENERIC_DRUGS = ["omeprazole", "lansoprazole", "metformin", "atorvastatin", "amlodipine",
                     "ramipril", "lisinopril", "simvastatin", "docetaxel", "paclitaxel",
                     "carboplatin", "cisplatin", "capecitabine", "oxaliplatin", "gemcitabine"]
    if comparator and any(g in comparator.lower() for g in GENERIC_DRUGS):
        warnings_list.append(
            f"{comparator} is now a low-cost generic. Historical ICERs using it as a "
            f"comparator may understate the true incremental cost burden versus current "
            f"NHS pricing.")

    if total_similar < 5:
        warnings_list.append(
            f"Small retrieval set — only {total_similar} similar appraisal(s) found. Treat "
            f"any pattern drawn from this set with caution.")
    else:
        context_facts.append(f"Retrieval set size: {total_similar} appraisals.")

    if not keyword_search:
        warnings_list.append(
            "No indication could be resolved from your search terms — benchmarking against "
            "the full database rather than a targeted indication match.")
    elif used_indication_fallback:
        context_facts.append(
            "No benchmarking keyword was entered — the Indication field was used for retrieval "
            "instead.")

    icer_pct = icer_coverage / total_similar * 100
    if icer_pct < 20:
        warnings_list.append(
            f"Only {icer_coverage} of {total_similar} retrieved appraisals ({icer_pct:.0f}%) "
            f"have a publicly reported ICER — most modern appraisals keep this commercially "
            f"confidential, so ICER-based benchmarking here is necessarily thin.")
    else:
        context_facts.append(
            f"Published ICER available for {icer_coverage} of {total_similar} retrieved "
            f"appraisals ({icer_pct:.0f}%).")

    if total_similar >= 3:
        area_counts = similar["therapeutic_area"].dropna().value_counts()
        if len(area_counts) > 0:
            top_pct = area_counts.iloc[0] / total_similar * 100
            if top_pct >= 60:
                context_facts.append(
                    f"{top_pct:.0f}% of retrieved appraisals are in {area_counts.index[0]} — "
                    f"precedent is concentrated in this area.")

    if termination_rate > 50:
        warnings_list.append(
            f"High termination rate: {terminated_count} of {total_similar} similar appraisals "
            f"({termination_rate:.0f}%) were terminated without a submitted evidence package. "
            f"This often signals manufacturers were unable to agree a commercially viable "
            f"price with NICE — a submitted ICER below threshold does not on its own overcome "
            f"that pattern.")

    for w in warnings_list:
        st.warning(w)
    if context_facts:
        st.markdown("_Additional context:_")
        for c in context_facts:
            st.markdown(f"- {c}")
    if not warnings_list and not context_facts:
        st.info("No major contextual concerns identified.")

    # ── Risk signal ────────────────────────────────────────
    if termination_rate == 100 and total_similar >= 2:
        signal = "high_commercial_risk"
    elif termination_rate > 75 and total_similar >= 3:
        signal = "high_commercial_risk"
    elif not icer_provided:
        signal = "no_icer"
    elif estimated_cost <= threshold:
        signal = "low"
    elif estimated_cost <= threshold * 1.5:
        signal = "moderate"
    else:
        signal = "high"

    verdict = {
        "high_commercial_risk": "High Commercial Risk",
        "no_icer": "Precedent Reference Only",
        "low": "Likely Recommended",
        "moderate": "Borderline",
        "high": "Unlikely to be Recommended",
    }[signal]

    st.markdown("**Historical precedent review**")
    st.caption(
        "A descriptive signal based on your submitted ICER versus the reference threshold and "
        "retrieved precedent — not a prediction of the committee's decision. A recommendation "
        "cannot be inferred without the full evidence package, model structure, "
        "committee-preferred assumptions, and any confidential commercial arrangement.")

    if signal == "high_commercial_risk":
        st.error(f"""
Position: High commercial/pricing risk pattern in historical precedent

{termination_rate:.0f}% of retrieved appraisals in this indication were terminated
without a submitted evidence package, regardless of where an ICER might land.
This pattern is more often associated with pricing/commercial disagreement than
with the cost-effectiveness case itself.

Possible next steps:
- Investigate Highly Specialised Technologies pathway eligibility, if applicable
- Seek early NICE scientific advice before a formal submission
- Model list price vs net price scenarios explicitly
- Consider a patient access scheme or managed access route
- Assess commercial viability of UK launch independent of the ICER position
        """)
    elif signal == "no_icer":
        st.info(f"""
Position: No ICER submitted — this is a precedent reference, not a risk signal.

{approval_rate:.0f}% of the {total_similar} retrieved appraisals were recommended or
optimised. Review the ICER range under "Economic evidence" above for a sense of what
comparable submissions achieved — enter an estimate above to get a threshold-based
risk signal instead.

Possible next steps:
- Use the reported ICER range from comparable precedent as a starting benchmark
- Identify which comparator(s) NICE accepted in this indication
- Review the restriction conditions on any Optimised appraisals in this set — these
  often shape what a viable submission actually looks like
        """)
    elif signal == "low":
        st.success(f"""
Position: Submitted ICER is at or below the {'end-of-life' if end_of_life == 'Yes' else 'standard'} reference threshold of £{threshold:,}/QALY.

Possible next steps:
- Stress-test the clinical evidence base versus {comparator or 'the stated comparator'}
- {'Confirm end-of-life criteria are met and evidenced explicitly' if end_of_life == 'Yes' else 'Consider whether CDF/managed access is a fallback if evidence is still maturing'}
- Anticipate that a confidential commercial arrangement is often expected even below threshold
- Note: {optimised_count} appraisal(s) here were approved only with conditions — review what those were
        """)
    elif signal == "moderate":
        st.warning(f"""
Position: Submitted ICER exceeds the reference threshold by {((estimated_cost / threshold) - 1) * 100:.0f}%.

Possible next steps:
- Review the principal drivers of incremental cost and QALY gain in the model
- Test alternative, evidence-supported assumptions (survival extrapolation, utilities, retreatment)
- Model price or commercial-arrangement scenarios that would bring the ICER within range
- Assess whether {comparator or 'the stated comparator'} reflects current NHS practice
- Explore Cancer Drugs Fund / managed access as a contingency route
        """)
    else:
        st.error(f"""
Position: Submitted ICER exceeds the reference threshold by {((estimated_cost / threshold) - 1) * 100:.0f}%.

Possible next steps:
- Review the principal drivers of incremental cost and QALY gain — is the model biased toward a favourable case?
- Re-examine whether the clinical evidence is mature enough to support the QALY estimate
- Test alternative retreatment, extrapolation, and utility assumptions for sensitivity
- Assess whether the comparator reflects current NHS practice and pricing
- Seek NICE scientific advice before a formal submission
        """)

    st.caption(
        "This assessment is a preliminary, evidence-retrieval-based signal only. It does not "
        "constitute a prediction of a NICE committee decision and should not replace full "
        "economic modelling, evidence review, or professional market access advice.")

    st.markdown("---")
    research_questions = research_questions_from_themes(patterns)
    pdf_buffer = generate_assessment_pdf(
        drug_name, indication, estimated_cost, end_of_life, comparator, threshold,
        appraisal_type, total_similar, recommended_count, optimised_count,
        rejected_count, managed_count, terminated_count, approval_rate,
        similar, patterns, warnings_list, verdict, icer_provided, cost_display, research_questions
    )
    pdf_filename_base = drug_name if drug_name else re.sub(r"\s+", "_", indication.strip())[:40]
    st.download_button(
        "📥 Download PDF Report",
        data=pdf_buffer,
        file_name=f"{pdf_filename_base.replace(' ', '_')}_market_access_report.pdf",
        mime="application/pdf",
        type="primary",
    )

    # ── Chat over this retrieved set ─────────────────────
    # NICE precedent, and it augments the context with committee
    # section text, so it is the most NICE-heavy model surface in the
    # app. Wrapped rather than guarded by an early return: this block
    # sits at module level inside an if, not in a function, so a
    # `return` here is a SyntaxError that only appears on import.
    if not AI_ON_NICE:
        st.markdown("---")
        st.caption(AI_OFF_NOTE)
    else:
        st.markdown("---")
        st.markdown("### 💬 Ask about this precedent set")

        try:
            api_key = st.secrets.get("ANTHROPIC_API_KEY")
        except Exception:
            # Raised when no secrets.toml exists at all, not just when the key
            # is absent from it — this is the expected state before secrets
            # are configured, so it must degrade gracefully, not crash.
            api_key = None

        if not api_key:
            st.info(
                "Chat isn't configured yet — needs an ANTHROPIC_API_KEY in this app's Streamlit "
                "secrets."
            )
        else:
            st.caption(
                "Ask questions about the appraisals retrieved above — e.g. \"what's driving the "
                "rejections here?\" Answers are grounded only in this specific retrieved set and "
                "will say so if something isn't covered by it, rather than guessing."
            )

            turns_used = len(st.session_state.chat_history) // 2
            st.caption(f"{turns_used}/{CHAT_MAX_TURNS} questions used for this query.")

            for msg in st.session_state.chat_history:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])

            if turns_used >= CHAT_MAX_TURNS:
                st.warning(
                    "Question limit reached for this query. Run a new search above to reset it."
                )
            else:
                user_question = st.chat_input("Ask a question about these results...")
                if user_question:
                    st.session_state.chat_history.append(
                        {"role": "user", "content": user_question})
                    with st.chat_message("user"):
                        st.markdown(user_question)

                    context = build_chat_context(
                        similar, drug_name, indication, icer_provided, cost_display,
                        threshold, comparator)
                    # Deepens the existing retrieved set with the committee's own
                    # words; returns the context untouched if nothing is indexed.
                    context = nice_sections.augment_context(
                        context, similar["appraisal_id"], user_question)
                    with st.chat_message("assistant"):
                        with st.spinner("Checking the retrieved precedent..."):
                            answer, error = ask_chat(
                                api_key, context, st.session_state.chat_history[:-1], user_question)
                        if error:
                            st.error(error)
                            st.session_state.chat_history.pop()  # don't count a failed turn
                        else:
                            st.markdown(answer)
                            st.session_state.chat_history.append(
                                {"role": "assistant", "content": answer})

st.divider()
st.caption(
    f"Built with Python & Streamlit | {TOTAL_ROWS:,} appraisals sourced from NICE Technology "
    f"Appraisals | Preliminary intelligence tool — not a substitute for full economic "
    f"modelling or professional market access advice"
)
