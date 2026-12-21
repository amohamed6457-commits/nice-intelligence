"""The G-BA / HAS page that puts the pieces together."""
import streamlit as st
from hta_companions import (
    endpoint_panel, evidence_filter, gba_cost_panel, has_econ_panel,
    NICE_LOCKED, NICE_LOCKED_MESSAGE, source_citations,
)
from hta_data import (
    data_version, load_agency_sheet, load_document_index, load_enrichment_log,
    load_repaired_costs, SMALL_AGENCY_SET,
)
from hta_outcomes import _date_span, _md_safe, _text
from hta_agency_config import AGENCY_CONFIG
from hta_molecules import agency_match_table, prepare_agency_frame
from page_agency_explorer import (
    _structured_on, agency_sidebar_guide, cached_agency_search, COST_SECTION,
    EVIDENCE_FOCUS, evidence_labels, render_agency_explorer,
    render_evidence_filter, structured_ids,
)
from page_agency_results import (
    _agency_footer, _is_narrowed, _records_matched, _section_nav,
    render_agency_charts, render_agency_chat, render_results_costs,
    render_results_decisions, render_results_evidence, render_results_header,
    render_results_other_bodies, render_results_pico,
)
from page_agency_list import render_agency_list


def render_agency_view(agency):
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    version = data_version()
    frame = prepare_agency_frame(agency, version)

    st.title(cfg["title"])
    if frame.empty:
        st.info(f"No {agency} records in this workbook yet — add rows to the "
                f"'{cfg['sheet']}' sheet and they'll appear here with no code changes.")
        return

    doc_index = load_document_index(version)
    # Index the three page-cited passage sheets for this run. Each is absent
    # from the 6-sheet build of the workbook, in which case load_agency_sheet
    # returns an empty frame and the citation panel renders nothing.
    source_citations.attach(
        load_agency_sheet("GBA_Decision_Passages", version),
        load_agency_sheet("HAS_Economic_Pages", version),
        load_agency_sheet("Economic_Findings", version),
        load_repaired_costs(version) if agency == "G-BA" else None,
    )
    # The endpoint panel needs the AIS subgroup rows and the same passages,
    # which it parses for each resolution's endpoint-category summary table.
    endpoint_panel.attach(
        load_agency_sheet("GBA_Subgroups", version),
        load_agency_sheet("GBA_Decision_Passages", version),
    )
    # Which appraisals had assessable evidence at all. G-BA reads this
    # from the subgroup verdicts; HAS from whether an SMR grade exists.
    evidence_filter.attach_gba(load_agency_sheet("GBA_Subgroups", version)
                               if agency == "G-BA" else None)
    evidence_filter.attach_has(load_agency_sheet("HAS_Ratings", version)
                               if agency == "HAS" else None)
    docs = doc_index[doc_index["Institution"] == agency]
    total = len(frame)
    all_matches = agency_match_table(agency, version)

    st.markdown(f"*{_md_safe(cfg['subtitle_fn'](frame))} — {_date_span(frame['decision_dt'])}*")
    if total < SMALL_AGENCY_SET:
        st.info(f"Small dataset so far — {total} {cfg['noun']}. Counts, charts and patterns "
                f"below are illustrative until more {agency} decisions are loaded.")
    with st.expander("Scope & methodology" if NICE_LOCKED
                     else "Scope & methodology — read before comparing with NICE"):
        st.markdown(cfg["methodology_md"])
        documented = int(frame["appraisal_id"].astype(str).isin(set(docs["Appraisal_ID"])).sum())
        nice_overlap = (f"NICE comparisons: {NICE_LOCKED_MESSAGE.lower()}." if NICE_LOCKED
                        else f"the same active substance also appears in the NICE data for "
                             f"{_records_matched(all_matches, 'NICE'):,} of {total:,}.")
        st.markdown(
            f"**Coverage.** {total:,} {cfg['noun']} dated {_date_span(frame['decision_dt'])} · "
            f"{len(docs):,} official source documents indexed for {documented:,} of them · "
            f"{nice_overlap}")
        if agency == "HAS":
            econ = has_econ_panel.coverage()
            if econ["opinions"]:
                how = " and ".join(x for x in (
                    f"{econ['hand']} coded by hand" if econ["hand"] else "",
                    f"{econ['api']} read with the Claude API and checked figure by figure "
                    "against their pages" if econ["api"] else "") if x)
                st.markdown(f"**CEESP economic evidence.** {econ['opinions']} economic opinions "
                            f"structured ({how}): {econ['records']:,} prices, costs, results, "
                            "uncertainty and budget-impact figures and CEESP concerns, each "
                            "with its page.")
        if agency == "G-BA":
            try:
                costs = gba_cost_panel.coverage()
            except Exception:
                costs = {}
            if costs.get("resolutions"):
                how = " and ".join(x for x in (
                    f"{costs['hand']} coded by hand" if costs.get("hand") else "",
                    f"{costs['api']:,} read with the Claude API, each figure checked against its "
                    "page and the sums checked" if costs.get("api") else "") if x)
                st.markdown(f"**G-BA cost evidence.** {costs['resolutions']:,} resolutions read in "
                            f"full ({how}): {costs['rows']:,} rows of patient groups and added "
                            "benefit, annual costs with their components, packs and rebates, "
                            "dosing, preparation and SHI services, each with its page.")
        for note in frame["methodology_note"].map(_text).dropna().unique():
            st.caption(f"Workbook methodology note: {_md_safe(note)}")
        log = load_enrichment_log(data_version())
        if log is not None and "Area" in log.columns:
            area = log["Area"].astype(str)
            rows = log[area.str.contains(cfg["log_keyword"], case=False, regex=False)
                       | area.str.contains("document index", case=False, regex=False)]
            if len(rows):
                st.markdown("**Enrichment log**")
                st.dataframe(rows.astype(str), width="stretch", hide_index=True)

    agency_sidebar_guide(agency)
    query = render_agency_explorer(agency, frame)
    listed = render_agency_list(agency, version)
    results, labels = cached_agency_search(agency, version, query)
    structured = _structured_on(query)
    if structured:
        try:
            keep = structured_ids(agency, version, structured)
        except Exception:
            keep = None
        if keep is not None:
            results = results[results["appraisal_id"].astype(str).str.strip().isin(keep)]
    if listed is not None:
        # The list decides which decisions; the Explorer's filters still
        # narrow them. Shown in the list's own order.
        rank = {idx: k for k, idx in enumerate(listed[0])}
        results = results[results.index.isin(rank)]
        results = (results.assign(_list_rank=results.index.map(rank))
                   .sort_values("_list_rank", kind="stable").drop(columns="_list_rank"))

    st.divider()
    note = None
    if agency in EVIDENCE_FOCUS and len(results):
        try:
            evidence = evidence_labels(agency, version, results)
            results, note = render_evidence_filter(agency, slug, results, evidence)
            results = results.assign(_evidence=evidence.reindex(results.index).fillna(""))
        except Exception as exc:
            st.caption(f"The evidence filter is unavailable ({type(exc).__name__}).")
    matches = all_matches[all_matches["_src"].isin(results.index)]
    render_results_header(agency, frame, results, query, labels, matches,
                          from_list=listed[2] if listed is not None else None, note=note)
    if results.empty and note:
        st.warning("None of these decisions has that evidence. Choose 'All decisions' above "
                   "to see them all.")
        _agency_footer(agency, total)
        return
    if results.empty:
        st.warning(f"Nothing on your list was found at the {agency}{' with that search' if _is_narrowed(frame, query) else ''}. "
                   "Check the list report above." if listed is not None else
                   "Nothing matches that search. Try a broader condition (e.g. 'lymphoma' "
                   "rather than a subtype), fewer ticked boxes, or a wider year range.")
        _agency_footer(agency, total)
        return

    section = _section_nav(slug, agency)
    if section == "📋 Decisions":
        render_results_decisions(agency, version, results, docs, matches, query)
    elif section == "📊 Analysis":
        render_agency_charts(agency, results)
    elif section == COST_SECTION:
        render_results_costs(agency, results, query)
    elif section == "🧾 Evidence":
        render_results_evidence(agency, results, docs)
    elif section == "🌍 Other HTA bodies":
        render_results_other_bodies(agency, results, matches)
    elif section == "🎯 PICO":
        render_results_pico(agency, results, query)
    else:
        render_agency_chat(agency, results, matches)
    _agency_footer(agency, total)
