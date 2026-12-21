"""The G-BA / HAS results: record view, charts, AI chat, download and the results sections."""
import inspect
import io
import re
import pandas as pd
import plotly.express as px
import streamlit as st
from hta_companions import (
    _PICO_READY, _pico_sim, endpoint_panel, gba_cost_panel, has_econ_panel,
    hep, nice_attributes, NICE_LOCKED, NICE_LOCKED_MESSAGE, pico_panel,
    source_citations,
)
from hta_data import (
    _anthropic_api_key, AGENCY_FLAGS, AI_OFF_NOTE, AI_ON_NICE, data_version,
    load_has_endpoint_links, load_has_endpoint_quotes, load_has_endpoints,
    load_pico_comparators, load_pico_data, SYNTHESIS_MAX_ITEMS, XLSX_MIME,
)
from hta_nice_tools import (
    ask_chat, CHAT_FIELD_CHARS_FULL, CHAT_FIELD_CHARS_TIGHT,
    CHAT_MAX_CONTEXT_ROWS, CHAT_MAX_TURNS,
)
from hta_outcomes import (
    _ASMR_ORDER, _md_link, _md_safe, _parse_date, _shorten, _substantive,
    _text, _theme_mode, ASMR_RAMP, FAMILY_COLORS, family_order, NEUTRAL_GREY,
    outcome_family, SINGLE_SERIES, SMR_ORDER,
)
from hta_agency_config import AGENCY_CONFIG, CROSS_AGENCY_CAVEAT
from hta_molecules import (
    _cross_agency_lines, format_eur_icer, outcome_order, prepare_agency_frame,
)
from page_agency_explorer import (
    _structured_on, COST_SECTION, describe_query, EVIDENCE_COLUMN,
    RESULTS_SECTIONS,
)


# ── Record detail & synthesis ────────────────────────────────────────────────

def render_agency_record(agency, row, docs, hits):
    cfg = AGENCY_CONFIG[agency]
    color = cfg["outcome_md_colors"].get(row["outcome"], "gray")
    label = _md_safe(str(row["outcome"]).replace("[", "(").replace("]", ")"))
    st.markdown(f"**Outcome:** :{color}[**{label}**]")
    recorded = _text(row.get("decision_simple"))
    if recorded and recorded != row["outcome"]:
        st.caption(f"Recorded as: {_md_safe(recorded)}")

    meta = [f"**Decision date:** {row['date_label']}"]
    published = _parse_date(row.get("publication_date"))
    if not pd.isna(published) and published != _parse_date(row.get("decision_date")):
        meta.append(f"**Published:** {published:%d %b %Y}")
    meta.append(f"**Procedure:** {_md_safe(row.get('procedure_type') or 'Not recorded')}")
    if row.get("orphan") == "Yes":
        meta.append("**Orphan drug**")
    st.markdown(" · ".join(meta))
    areas = ", ".join(row.get("_areas") or ()) or row.get("therapy_area_en")
    condition = _text(row.get("condition"))
    indication = _text(row.get("indication"))
    if indication == "Indication not recorded":
        indication = None
    # Where the table's condition label is just the indication trimmed, the
    # full indication below says it better — don't repeat it.
    if condition and indication and indication.startswith(condition.rstrip("…").rstrip()):
        condition = None
    st.markdown((f"**Condition:** {_md_safe(condition)} · " if condition else "")
                + f"**Therapy area:** {_md_safe(areas)}")
    assessment_type = _text(row.get("assessment_type"))
    if assessment_type and assessment_type.rstrip(";") != row.get("procedure_type"):
        st.caption(f"Procedure as recorded: {_md_safe(_shorten(assessment_type, 200))}")
    if indication:
        st.markdown(f"**Indication (as recorded):** {_md_safe(_shorten(source_citations.display_text(indication), 700))}")

    for label, col in cfg["detail_fields"]:
        value = _text(row.get(col))
        if value:
            st.markdown(f"**{label}:** "
                        f"{_md_safe(source_citations.display_text(value))}")
    # Where the CEESP opinion is structured, its base-case ICER replaces the
    # workbook's ICER range, which mixed base case and scenarios.
    base_case = has_econ_panel.headline(row.get("appraisal_id")) if agency == "HAS" else None
    if base_case:
        st.markdown(f"**CEESP base-case ICER:** {base_case}")
    else:
        icer = format_eur_icer(row)
        if icer:
            st.markdown(f"**Published ICER:** {icer}")
    note = _text(row.get("methodology_note"))
    if note:
        st.caption(_md_safe(note))

    # Silent for anything without coded attributes: every non-NICE
    # record, and the NICE appraisals with no committee discussion
    # indexed.
    nice_attributes.render_panel(row.get("appraisal_id"))

    # Cited source passages, with a link that opens the official PDF at the
    # page the text came from. Silent for NICE and for any record with no
    # indexed passages, so no guard is needed here.
    # Verdicts first, passages underneath: a reader wants the conclusion and
    # its page before the wall of source text.
    endpoint_panel.render(agency, row.get("appraisal_id"))

    # The structured CEESP opinion, when there is one, takes the place of the
    # older one-value-per-passage economic findings beneath it.
    econ_drawn = has_econ_panel.render(agency, row.get("appraisal_id"))
    # A G-BA resolution read in full shows that evidence instead of the cost
    # table read automatically from the same pages.
    costs_drawn = gba_cost_panel.render(agency, row.get("appraisal_id"))
    source_citations.render_panel(agency, row.get("appraisal_id"), econ_done=econ_drawn,
                                  costs_done=costs_drawn)

    record_docs = docs[docs["Appraisal_ID"] == str(row["appraisal_id"])]
    def _doc_date(value):
        when = _parse_date(value)
        return f" · {when:%d %b %Y}" if not pd.isna(when) else (
            f" · {_md_safe(value)}" if _text(value) else "")

    links = [
        f"- {_md_link(d['Document_Type'], d['Source_URL'])}{_doc_date(d['Date'])}"
        for _, d in record_docs.iterrows() if _text(d["Source_URL"])
    ]
    if links:
        st.markdown("**Source documents**")
        st.markdown("\n".join(links))
    elif _text(row.get("official_source_url")):
        st.markdown(_md_link(f"Open the official {agency} decision ↗", row["official_source_url"]))

    if hits is not None and not hits.empty:
        st.markdown("**Same molecule at other HTA bodies**")
        st.markdown(_cross_agency_lines(hits))


def _block_subset(frame, subset):
    if subset == "favourable":
        return frame[frame["favourable"].eq(True)]
    if subset == "unfavourable":
        return frame[frame["favourable"].eq(False)]
    return frame


def render_synthesis_block(block, frame):
    """
    First substantive text among block['cols'], per row, for whichever subset
    of the frame this block covers.

    Row-by-row .iterrows() here used to cost ~1-1.5s per block at the full
    HAS catalogue (12k+ rows) — negligible at the few hundred rows this was
    built against, but five such blocks add seconds to every single rerun
    once the sheet is full-sized. Finding the first non-blank column is a
    columnwise .map() plus a fill-forward across columns in priority order,
    which is the same "first truthy in this order" logic without visiting
    rows in Python; only the rows actually kept (capped at
    SYNTHESIS_MAX_ITEMS for display) are ever turned into row objects.
    """
    subset = _block_subset(frame, block.get("subset", "all"))
    texts = pd.Series(None, index=subset.index, dtype=object)
    for c in block["cols"]:
        if c not in subset.columns:
            continue
        col_text = subset[c].map(_substantive)
        texts = texts.where(texts.notna(), col_text)
    mask = texts.notna()
    total = int(mask.sum())
    if not total:
        if block.get("empty"):
            st.markdown(f"**{block['title']}**")
            st.caption(block["empty"])
        return
    matched = subset.loc[mask]
    matched_texts = texts.loc[mask]
    with st.expander(f"{block['title']} ({total})", expanded=total <= 5):
        if block.get("caption"):
            st.caption(block["caption"])
        for idx in matched.index[:SYNTHESIS_MAX_ITEMS]:
            row = matched.loc[idx]
            text = matched_texts.loc[idx]
            about = _text(row.get("condition")) or row["indication"]
            st.markdown(f"**{_md_safe(row['appraisal_id'])} — {_md_safe(row['inn'])}** · "
                        f"{row['outcome']} · _{_md_safe(_shorten(about, 90))}_\n\n"
                        f"> {_md_safe(_shorten(text, 450))}")
        if total > SYNTHESIS_MAX_ITEMS:
            st.caption(f"Showing the {SYNTHESIS_MAX_ITEMS} most relevant of {total:,} — narrow "
                       f"your search in the Explorer to see a specific set.")


def render_economic_block(frame, agency=None):
    st.markdown("**Economic evaluation**")
    if agency == "HAS":
        ids = frame["appraisal_id"].astype(str)
        names = dict(zip(ids, frame["inn"].astype(str)))
        structured = has_econ_panel.selection_table(ids.tolist(), names)
        if len(structured):
            opinions = structured["ID"].nunique()
            st.caption(f"CEESP base-case ICERs for the {opinions} result(s) whose economic "
                       "opinion is structured — one row per ICER, with the reservation the "
                       "CEESP stated. Click a column header to sort, e.g. by ICER. Open a "
                       "record for its prices, costs, results and the CEESP's concerns, "
                       "page by page.")
            st.dataframe(structured, width="stretch", hide_index=True,
                         column_config=has_econ_panel.selection_column_config())
            frame = frame[~ids.isin(set(structured["ID"]))]
            if not frame["icer_eur_lower"].notna().any():
                return
            st.markdown("**Other results — ICER as recorded in the workbook**")
    with_icer = frame[frame["icer_eur_lower"].notna()]
    if len(with_icer):
        table = pd.DataFrame({
            "ID": with_icer["appraisal_id"],
            "Drug (INN)": with_icer["inn"],
            "Indication": with_icer["indication"],
            "ICER (€/QALY)": with_icer.apply(format_eur_icer, axis=1),
            "Outcome": with_icer["outcome"],
        })
        st.dataframe(table, width="stretch", hide_index=True)
        st.caption("Shown in €/QALY as published — not converted to £ or compared with NICE's "
                   "threshold. Neither France nor Germany applies an explicit cost-effectiveness "
                   "threshold.")
        return
    statuses = (frame["ICER_status"].map(_text).dropna().value_counts()
                if "ICER_status" in frame.columns else pd.Series(dtype=int))
    if len(statuses):
        st.caption("No ICER in the current selection. Recorded status: " + "; ".join(
            f"'{s}' ({n})" for s, n in statuses.items()) + ".")
    else:
        st.caption("No ICER in the current selection.")


def _coverage_line(frame, docs):
    n = len(frame)

    def count(col):
        return int(frame[col].map(_substantive).notna().sum()) if col in frame.columns else 0

    with_docs = int(frame["appraisal_id"].astype(str).isin(set(docs["Appraisal_ID"])).sum())
    return (
        f"Coverage in this selection — reasoning {count('decision_reasoning')}/{n} · "
        f"comparator {count('comparator')}/{n} · patient population "
        f"{count('patient_population')}/{n} · source documents {with_docs}/{n} · "
        f"published ICER {int(frame['icer_eur_lower'].notna().sum())}/{n}")


# ── Charts ───────────────────────────────────────────────────────────────────

def _integer_axis(fig, axis, max_value):
    """Whole-number ticks — counts of 1–5 otherwise get 0.5 steps."""
    update = fig.update_yaxes if axis == "y" else fig.update_xaxes
    update(rangemode="tozero", tickformat=",d", dtick=1 if max_value <= 8 else None)


CHART_OPTIONS = {
    "G-BA": ["Outcome breakdown (table)", "Outcome mix", "Decisions over time",
             "By therapy area", "Certainty of evidence"],
    "HAS": ["Outcome breakdown (table)", "Outcome mix", "Decisions over time",
            "By therapy area", "SMR & ASMR ratings", "Clinical endpoints"],
}
CHART_DEFAULTS = ["Outcome breakdown (table)", "Outcome mix"]
MAX_AREA_BARS = 12


def _style_bars(fig, height):
    """Thin bars with rounded data ends, recessive chrome, legend above."""
    fig.update_layout(height=height, margin={"l": 8, "r": 8, "t": 36, "b": 8},
                      legend={"orientation": "h", "yanchor": "bottom", "y": 1.02,
                              "xanchor": "left", "x": 0, "title": None},
                      barcornerradius=4)
    return fig


def outcome_breakdown_table(agency, frame):
    """Every outcome on the agency's full scale, with its share — the readable
    form for a 12–13-class scale, and the table view behind the charts."""
    counts = frame["outcome"].value_counts()
    order = [o for o in outcome_order(agency, frame) if counts.get(o)]
    n = len(frame)
    return pd.DataFrame({
        "Outcome": order,
        "Group": [outcome_family(agency, o) for o in order],
        "Decisions": [int(counts[o]) for o in order],
        "Share": [counts[o] / n * 100 if n else 0 for o in order],
    })


def render_outcome_table(agency, frame, key):
    table = outcome_breakdown_table(agency, frame)
    st.dataframe(
        table,
        column_config={
            "Decisions": st.column_config.NumberColumn("Decisions", format="%d"),
            "Share": st.column_config.ProgressColumn("Share", format="%.0f%%", min_value=0,
                                                     max_value=100),
        },
        hide_index=True, width="stretch", height=35 * (len(table) + 1) + 3, key=key)


def render_agency_charts(agency, frame):
    """The Analysis section: a checklist of views, each a fixed, readable size."""
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    mode = _theme_mode()
    colors = FAMILY_COLORS[mode]
    families = family_order(agency)
    key = f"w_{slug}_charts"
    defaults = list(CHART_DEFAULTS)
    if agency == "HAS":
        defaults.append("Clinical endpoints")
    st.session_state.setdefault(key, defaults)
    shown = st.pills("Show — tick the views you want", CHART_OPTIONS[agency],
                     selection_mode="multi", key=key) or []
    if not shown:
        st.caption("Tick a view above to show it.")
        return
    fam = frame["outcome_family"]

    if "Outcome breakdown (table)" in shown:
        st.markdown("**Outcome breakdown**")
        render_outcome_table(agency, frame, key=f"{slug}_analysis_outcomes")
        st.caption("Group is how the outcome is coloured in the charts below.")

    if "Outcome mix" in shown:
        st.markdown("**Outcome mix**")
        counts = fam.value_counts().reindex(families).fillna(0).astype(int)
        counts = counts[counts > 0]
        data = pd.DataFrame({"Group": counts.index, "Decisions": counts.to_numpy()})
        data["label"] = [f"{v:,}  ({v / len(frame) * 100:.0f}%)" for v in data["Decisions"]]
        fig = px.bar(data, x="Decisions", y="Group", orientation="h", color="Group",
                     color_discrete_map=colors, text="label",
                     category_orders={"Group": families})
        fig.update_traces(textposition="outside", cliponaxis=False, showlegend=False,
                          hovertemplate="%{y}: %{x:,}<extra></extra>")
        fig.update_layout(xaxis_title=None, yaxis_title=None, bargap=0.45,
                          xaxis={"range": [0, data["Decisions"].max() * 1.25]})
        _integer_axis(fig, "x", data["Decisions"].max())
        st.plotly_chart(_style_bars(fig, 44 * len(data) + 70), width="stretch",
                        key=f"{slug}_mix")

    if "Decisions over time" in shown:
        st.markdown(f"**{cfg['noun_title']} over time**")
        dated = frame.dropna(subset=["decision_dt"])
        if dated.empty:
            st.caption("No decision dates recorded in this selection.")
        else:
            by_year = (dated.assign(Year=dated["decision_dt"].dt.year.astype(int),
                                    Group=dated["outcome_family"])
                       .groupby(["Year", "Group"]).size().reset_index(name="Decisions"))
            fig = px.bar(by_year, x="Year", y="Decisions", color="Group",
                         color_discrete_map=colors, category_orders={"Group": families})
            fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title=None,
                              bargap=0.35, xaxis={"dtick": 1 if by_year["Year"].nunique() <= 12
                                                  else 2})
            _integer_axis(fig, "y", by_year.groupby("Year")["Decisions"].sum().max())
            st.plotly_chart(_style_bars(fig, 340), width="stretch", key=f"{slug}_time")

    if "By therapy area" in shown:
        st.markdown("**By therapy area**")
        # Every area a decision is filed under, so bar lengths match the counts
        # the Explorer's therapy-area checklist filters on.
        exploded = (frame.assign(Area=frame["_areas"].map(list), Group=fam)
                    [["Area", "Group"]].explode("Area"))
        area_totals = exploded["Area"].value_counts()
        kept = list(area_totals.head(MAX_AREA_BARS).index)
        exploded["Area"] = exploded["Area"].where(exploded["Area"].isin(kept), "Other areas")
        by_area = exploded.groupby(["Area", "Group"]).size().reset_index(name="Decisions")
        fig = px.bar(by_area, x="Decisions", y="Area", color="Group", orientation="h",
                     color_discrete_map=colors, category_orders={"Group": families})
        fig.update_layout(barmode="stack", yaxis={"categoryorder": "total ascending",
                                                  "title": None},
                          xaxis_title=None, bargap=0.4)
        _integer_axis(fig, "x", by_area.groupby("Area")["Decisions"].sum().max())
        st.plotly_chart(_style_bars(fig, 30 * by_area["Area"].nunique() + 110),
                        width="stretch", key=f"{slug}_areas")
        note = ("A decision filed under several areas counts in each, as it does in the "
                "Explorer's checklist.")
        if len(area_totals) > MAX_AREA_BARS:
            note = (f"The {MAX_AREA_BARS} largest of {len(area_totals)} therapy areas; the rest "
                    f"are grouped as 'Other areas'. " + note)
        st.caption(note)

    if "Certainty of evidence" in shown and agency == "G-BA":
        st.markdown("**Positive ratings by certainty of evidence**")
        rated = frame[frame["certainty"].notna() & frame["favourable"].eq(True)]
        if rated.empty:
            st.caption("No positive rating with a stated certainty in this selection.")
        else:
            levels = [c for c in ("Proof", "Indication", "Hint") if c in set(rated["certainty"])]
            table = pd.crosstab(rated["outcome"], rated["certainty"]).reindex(columns=levels)
            table = table.reindex([o for o in outcome_order(agency, frame) if o in table.index])
            st.dataframe(table.rename_axis(index="Outcome", columns=None),
                         width=150 + 110 * len(levels) + 180)
            st.caption("For mixed resolutions, certainty refers to the subgroup that received "
                       "a positive rating.")

    if "SMR & ASMR ratings" in shown and agency == "HAS":
        smr = frame[frame["_smr"].notna()]
        asmr = frame[frame["_asmr"].notna()]
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**SMR (actual clinical benefit)**")
            if len(smr):
                counts = smr["_smr"].value_counts().reindex(
                    [s for s in SMR_ORDER if s in set(smr["_smr"])]
                    + sorted(set(smr["_smr"]) - set(SMR_ORDER))).reset_index()
                counts.columns = ["SMR", "Decisions"]
                fig = px.bar(counts, x="SMR", y="Decisions", text="Decisions",
                             color_discrete_sequence=[SINGLE_SERIES[mode]])
                fig.update_traces(textposition="outside", cliponaxis=False,
                                  texttemplate="%{text:,}")
                fig.update_layout(xaxis_title=None, yaxis_title=None, bargap=0.45)
                _integer_axis(fig, "y", counts["Decisions"].max())
                st.plotly_chart(_style_bars(fig, 300), width="stretch", key=f"{slug}_smr")
            else:
                st.caption("No SMR ratings in this selection.")
        with c2:
            st.markdown("**ASMR (improvement in clinical benefit)**")
            if len(asmr):
                levels = [lv for lv in _ASMR_ORDER if lv in set(asmr["_asmr"])]
                counts = asmr["_asmr"].value_counts().reindex(levels).reset_index()
                counts.columns = ["ASMR", "Decisions"]
                counts["ASMR"] = "ASMR " + counts["ASMR"]
                ramp = dict(zip(["ASMR I", "ASMR II", "ASMR III", "ASMR IV"], ASMR_RAMP[mode]))
                ramp["ASMR V"] = NEUTRAL_GREY[mode]
                fig = px.bar(counts, x="ASMR", y="Decisions", color="ASMR", text="Decisions",
                             color_discrete_map=ramp)
                fig.update_traces(textposition="outside", cliponaxis=False,
                                  texttemplate="%{text:,}", showlegend=False)
                fig.update_layout(xaxis_title=None, yaxis_title=None, bargap=0.45)
                _integer_axis(fig, "y", counts["Decisions"].max())
                st.plotly_chart(_style_bars(fig, 300), width="stretch", key=f"{slug}_asmr")
                st.caption("ASMR I = major improvement … V = none (grey).")
            else:
                st.caption("No ASMR ratings in this selection.")

    if "Clinical endpoints" in shown and agency == "HAS":
        st.markdown("**Clinical endpoints reported by the committee**")
        _v = data_version()
        hep.render_endpoint_table(st, load_has_endpoints(_v),
                                  load_has_endpoint_links(_v), frame,
                                  quotes=load_has_endpoint_quotes(_v))


# ── Grounded chat over the current selection ─────────────────────────────────



def _matches_by_record(matches):
    """{record row index: its same-molecule matches}, from the long match table."""
    return {src: group for src, group in matches.groupby("_src", sort=False)}


def build_agency_chat_context(agency, frame, matches):
    """Same shape as the NICE chat context: an outcome mix for pattern
    questions, then every selected record (up to the cost ceiling), each with
    the same molecule's decisions at other agencies so cross-country questions
    can be answered from the data rather than from memory."""
    cfg = AGENCY_CONFIG[agency]
    by_record = _matches_by_record(matches)
    rows = frame.head(CHAT_MAX_CONTEXT_ROWS)
    field_chars = CHAT_FIELD_CHARS_FULL if len(rows) <= 20 else CHAT_FIELD_CHARS_TIGHT
    mix = ", ".join(f"{k}: {v}" for k, v in frame["outcome"].value_counts().items())
    truncated = len(frame) - len(rows)
    coverage = (f"Selected {agency} records — all {len(rows)}:" if truncated <= 0 else
                f"Selected {agency} records ({len(rows)} of {len(frame)}; {truncated} omitted "
                f"for length — say so if a question needs them):")

    blocks = [
        f"{agency} {cfg['noun']} currently selected: {len(frame)}. Outcome mix: {mix}.",
        "",
        coverage,
    ]
    for idx, row in rows.iterrows():
        brand = f" ({row['brand']})" if row["brand"] else ""
        parts = [f"[{row['appraisal_id']}] {row['inn']}{brand} — {row['indication']} — "
                 f"Outcome: {row['outcome']} (recorded as: "
                 f"{_text(row.get('decision_simple')) or 'not recorded'}; decision date "
                 f"{row['date_label']})"]
        for label, col in cfg["chat_fields"]:
            value = _text(row.get(col))
            if value:
                parts.append(f"  {label}: {value[:field_chars]}")
        icer = format_eur_icer(row)
        if icer:
            parts.append(f"  Published ICER: {icer}")
        hits = by_record.get(idx)
        if hits is not None:
            for _, h in hits.head(4).iterrows():
                parts.append(
                    f"  Same molecule at {h['body']}: [{h['appraisal_id']}] {h['drug']} — "
                    f"{_shorten(h['indication'], 140)} — {h['decision']} ({h['when']})")
        blocks.append("\n".join(parts))
    return "\n\n".join(blocks)


def render_agency_chat(agency, frame, matches):
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    # G-BA and HAS are separate rights holders and their own terms govern
    # them; only the NICE surface is switched off here.
    if agency == "NICE" and not AI_ON_NICE:
        st.caption(AI_OFF_NOTE)
        return
    st.markdown(f"**Ask AI about the {len(frame):,} {cfg['noun']} your search found**")

    api_key = _anthropic_api_key()
    if not api_key:
        st.info("Chat isn't configured yet — needs an ANTHROPIC_API_KEY in this app's "
                "Streamlit secrets.")
        return

    # The selection IS the grounding data, so a different selection starts a
    # fresh conversation — the NICE chat resets on a new query for the same reason.
    history_key, signature_key = f"chat_history_{slug}", f"chat_signature_{slug}"
    signature = tuple(frame.index)
    if st.session_state.get(signature_key) != signature:
        st.session_state[history_key] = []
        st.session_state[signature_key] = signature
    history = st.session_state[history_key]

    shown = min(len(frame), CHAT_MAX_CONTEXT_ROWS)
    other_body = ("HAS" if agency == "G-BA" else "the G-BA") if NICE_LOCKED else "NICE"
    st.caption(
        f"e.g. \"which comparators came up most?\" or \"how did {other_body} decide on the same "
        "molecules?\". Answers use only these results — the "
        + (f"{shown} most relevant of {len(frame):,}" if shown < len(frame) else f"{shown}")
        + " — and say so if something isn't covered, rather than guessing. Narrow the search "
          "to put a specific set in front of it.")
    turns_used = len(history) // 2
    counter = st.empty()   # filled in again below once a new answer has landed
    counter.caption(f"{turns_used}/{CHAT_MAX_TURNS} questions used for this selection.")

    for msg in history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if turns_used >= CHAT_MAX_TURNS:
        st.warning("Question limit reached for these results. Run a new search to start a "
                   "new conversation.")
        return

    question = st.chat_input(f"Ask about these {agency} {cfg['noun']}...",
                             key=f"chat_input_{slug}")
    if question:
        history.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)
        context = build_agency_chat_context(agency, frame, matches)
        with st.chat_message("assistant"):
            with st.spinner(f"Checking the selected {agency} {cfg['noun']}..."):
                answer, error = ask_chat(api_key, context, history[:-1], question,
                                         system_prompt=cfg["chat_prompt"])
            if error:
                st.error(error)
                history.pop()  # don't count a failed turn
            else:
                st.markdown(answer)
                history.append({"role": "assistant", "content": answer})
                counter.caption(f"{len(history) // 2}/{CHAT_MAX_TURNS} questions used for "
                                f"this selection.")


# ── The agency page ──────────────────────────────────────────────────────────

def _agency_footer(agency, total):
    cfg = AGENCY_CONFIG[agency]
    st.divider()
    st.caption(
        f"Built with Python & Streamlit | {total:,} {cfg['noun']} sourced from "
        f"{cfg['source_label']} | Preliminary intelligence tool — not a substitute for full "
        f"evidence review or professional market access advice")


def _records_matched(matches, body=None):
    """How many records (rows, not IDs) have at least one match, optionally at one body."""
    subset = matches if body is None else matches[matches["body"] == body]
    return int(subset["_src"].nunique())


@st.cache_data
def _agency_export_bytes(agency, version, index_tuple):
    """
    The .xlsx download for the current filter selection.

    Writing this with openpyxl takes ~9-10s at the full HAS catalogue (12k+
    rows, ~40 columns) — fine once, but the call site used to rebuild it on
    every rerun, including ones that have nothing to do with the filters
    (opening a detail expander, asking the chat a question, switching to
    another agency tab and back). Keying the cache on the filtered row
    index means it's only rebuilt when the actual selection changes, and
    re-fetching prepare_agency_frame here is cheap — it's already cached by
    (agency, version) — so this doesn't need the (large, slower-to-hash)
    filtered frame passed in directly.
    """
    frame = prepare_agency_frame(agency, version)
    subset = frame.loc[list(index_tuple)]
    export = subset.drop(columns=[c for c in subset.columns
                                  if c.startswith("_") or c == "search_blob"])
    buffer = io.BytesIO()
    export.to_excel(buffer, index=False)
    return buffer.getvalue()


def _supports_deferred_download():
    """Streamlit 1.49+ can build a download's bytes only when it's clicked."""
    try:
        import streamlit.elements.widgets.button as _button
        return "Callable" in str(getattr(_button, "DownloadButtonDataType", ""))
    except Exception:
        return False


DEFERRED_DOWNLOADS = _supports_deferred_download()
EAGER_EXPORT_MAX_ROWS = 1500    # older Streamlit: above this, build the file on request


def render_download(agency, version, results):
    """Excel export of exactly the search results, in ranked order. At the full
    HAS catalogue the file takes ~10s to write, so it's never built just to
    draw the page: on click where Streamlit supports it, else on request."""
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    index = tuple(results.index)
    label = f"📥 Download these {len(results):,} as Excel"
    kwargs = {"file_name": f"{slug}_search_results.xlsx", "mime": XLSX_MIME,
              "key": f"download_{slug}"}
    if DEFERRED_DOWNLOADS:
        st.download_button(label, data=lambda: _agency_export_bytes(agency, version, index),
                           **kwargs)
    elif len(results) <= EAGER_EXPORT_MAX_ROWS or st.session_state.get(f"{slug}_export") == index:
        st.download_button(label, data=_agency_export_bytes(agency, version, index), **kwargs)
    elif st.button(f"📥 Prepare Excel file ({len(results):,} rows)", key=f"{slug}_prepare"):
        st.session_state[f"{slug}_export"] = index
        st.rerun()


def _is_narrowed(frame, query):
    years = query.get("years")
    bounds = ((int(frame["year"].min()), int(frame["year"].max()))
              if frame["year"].notna().any() else None)
    return bool(_text(query.get("drug")) or _text(query.get("condition"))
                or query.get("areas") or query.get("outcomes") or query.get("procedures")
                or query.get("orphan") not in (None, "All") or _structured_on(query)
                or (years and bounds and tuple(int(y) for y in years) != bounds))


def render_results_header(agency, frame, results, query, labels, matches, from_list=None,
                          note=None):
    cfg = AGENCY_CONFIG[agency]
    n, total = len(results), len(frame)
    if from_list:
        st.markdown(f"### {n:,} {cfg['noun']} from your list")
        narrowed = _is_narrowed(frame, query)
        st.caption(f"Matched from **{_md_safe(from_list)}**"
                   + (f", then narrowed by your search: {describe_query(agency, query, labels, frame)}."
                      if narrowed else ".")
                   + " In your list's order.")
    elif _is_narrowed(frame, query):
        st.markdown(f"### {n:,} of {total:,} {cfg['noun']} found")
        split = ""
        if _text(query.get("drug")) and n:
            mentioned = int(results["_why"].str.startswith("Drug (mentioned)").sum())
            if mentioned:
                split = (f" {n - mentioned:,} are of the drug itself; {mentioned:,} more mention "
                         f"it — as the comparator, a combination partner or a prior therapy "
                         f"(see 'Matched on').")
        st.caption(f"Searched {describe_query(agency, query, labels, frame)}. "
                   + ("Most relevant first." if (_text(query.get("drug"))
                                                 or _text(query.get("condition")))
                      else "Newest first.") + split)
    else:
        st.markdown(f"### All {total:,} {cfg['noun']}, newest first")
        st.caption("No search yet — use the Explorer above to narrow this down.")
    if note:
        st.caption(note)
    if not n:
        return
    tiles = [(f"{cfg['noun_title']} found", f"{n:,}", None)] + cfg["headlines_fn"](results)
    # Four tiles fit the page width without truncating; the NICE overlap has its
    # own section when an agency already fills the row.
    if len(tiles) < 4 and NICE_LOCKED:
        tiles.append(("Same molecule at NICE", "🔒 Locked", NICE_LOCKED_MESSAGE + "."))
    elif len(tiles) < 4:
        tiles.append(("Same molecule at NICE", f"{_records_matched(matches, 'NICE'):,}/{n:,}",
                      "Results whose active substance also appears in the NICE data — see "
                      "'Other HTA bodies'."))
    for col, (label, value, help_text) in zip(st.columns(len(tiles)), tiles):
        col.metric(label, value, help=help_text)


def _sections_for(agency):
    if agency == "G-BA" and hasattr(gba_cost_panel, "render_history"):
        at = RESULTS_SECTIONS.index("📊 Analysis") + 1 if "📊 Analysis" in RESULTS_SECTIONS else 1
        return RESULTS_SECTIONS[:at] + [COST_SECTION] + RESULTS_SECTIONS[at:]
    return RESULTS_SECTIONS


def _section_nav(slug, agency=None):
    sections = _sections_for(agency)
    key = f"w_{slug}_section"
    if st.session_state.get(key) not in sections:
        st.session_state[key] = sections[0]
    if "required" in inspect.signature(st.segmented_control).parameters:
        choice = st.segmented_control("Results section", sections, key=key,
                                      required=True, label_visibility="collapsed")
    else:
        choice = st.radio("Results section", sections, key=key, horizontal=True,
                          label_visibility="collapsed")
    return choice or sections[0]


def render_results_costs(agency, results, query):
    """The G-BA's Cost history section: one medicine's printed costs across
    resolutions, starting from the medicine searched for."""
    ids = results["appraisal_id"].astype(str).str.strip().tolist()
    typed = _text(query.get("drug")) if isinstance(query, dict) else ""
    if typed and {"brand", "inn"} <= set(results.columns):
        # the cost tables name the active substance: a brand searched for
        # starts the history on its INN
        hit = results[results["brand"].astype(str).str.lower().str.contains(
            re.escape(typed.lower()), na=False)]
        if len(hit) and _text(hit["inn"].iloc[0]):
            typed = _text(hit["inn"].iloc[0])
    try:
        gba_cost_panel.render_history(ids=ids, query=typed, key=f"{AGENCY_CONFIG[agency]['slug']}_hist")
    except Exception as exc:
        st.warning(f"Could not draw the cost history ({type(exc).__name__}: {str(exc)[:160]}).")






def render_results_pico(agency, results, query):
    if not _PICO_READY:
        st.caption("PICO panel not deployed.")
        return
    version = data_version()
    try:
        schema = getattr(_pico_sim, "SCHEMA", 0)
        data = load_pico_data(version, schema)
        comparators = load_pico_comparators(version, schema)
    except Exception as exc:
        st.warning(f"Could not load the PICO data: {type(exc).__name__}")
        return
    pico_panel.render(st, data, comparators, results=results, query=query,
                      key=f"pico_{AGENCY_CONFIG[agency]['slug']}")


def _results_signature(results):
    """Changes whenever the search does, so a stale row selection never carries over."""
    return abs(hash((len(results), tuple(results.index[:200])))) % 10**10


def render_results_decisions(agency, version, results, docs, matches, query):
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    top, bottom = st.columns([3, 2])
    with top:
        st.caption("Click a row to open its full record below.")
    with bottom:
        render_download(agency, version, results)

    table = pd.DataFrame(index=results.index)
    if _text(query.get("drug")) or _text(query.get("condition")):
        table["Matched on"] = results["_why"]
    table["ID"] = results["appraisal_id"]
    table["Drug"] = results["inn"]
    table["Brand"] = results["brand"]
    table["Outcome"] = results["outcome"]
    table["Decided"] = results["decision_dt"]
    table["Condition"] = results["condition"]
    table["Therapy area"] = results["therapy_area_en"]
    if agency == "G-BA":
        table["Certainty"] = results["certainty"].fillna("—")
    else:
        table["SMR"] = results["SMR_rating"].map(lambda v: _shorten(_text(v), 40)
                                                 if _text(v) else "—")
        table["ASMR"] = results["ASMR_rating"].map(lambda v: _shorten(_text(v), 30)
                                                   if _text(v) else "—")
        table["Procedure"] = results["procedure_type"]
    if agency == "HAS":
        _counts = hep.endpoint_counts(load_has_endpoints(version))
        if _counts:
            _col = hep.counts_for_frame(_counts, results)
            if _col is not None:
                table["Endpoints"] = _col.to_numpy()
    if "_evidence" in results.columns:
        table[EVIDENCE_COLUMN] = results["_evidence"].map(lambda v: _text(v) or "—").to_numpy()
    table["Source"] = results["official_source_url"]
    event = st.dataframe(
        table.reset_index(drop=True),
        column_config={
            "Decided": st.column_config.DateColumn("Decided", format="D MMM YYYY"),
            "Condition": st.column_config.TextColumn("Condition", width="medium"),
            "Source": st.column_config.LinkColumn("Source", display_text="Open ↗"),
            EVIDENCE_COLUMN: st.column_config.TextColumn(
                EVIDENCE_COLUMN, width="medium",
                help="What the record holds beyond the verdict and description. HAS: the "
                     "CEESP's economic opinion (ICER, structured opinion, or its text), "
                     "extracted endpoints, study design. G-BA: full or checked cost evidence, "
                     "endpoint findings. '—': the verdict and description only."),
            "Endpoints": st.column_config.NumberColumn(
                "Endpoints", help="Clinical endpoints extracted from the "
                                  "committee opinion, cited to the page. "
                                  "Shown in full under the record below.",
                format="%d"),
        },
        hide_index=True, width="stretch", height=420, on_select="rerun",
        selection_mode="single-row", key=f"{slug}_results_{_results_signature(results)}")

    rows = []
    try:
        rows = list(event.selection.rows)
    except Exception:
        pass
    position = rows[0] if rows and rows[0] < len(results) else 0
    row = results.iloc[position]
    st.divider()
    st.markdown(f"#### {_md_safe(row['appraisal_id'])} · {_md_safe(row['inn'])}"
                + (f" ({_md_safe(row['brand'])})" if row["brand"] else ""))
    if not rows:
        st.caption("Showing the top result — click any row in the table to open another.")
    by_record = _matches_by_record(matches[matches["_src"] == row.name])
    render_agency_record(agency, row, docs, by_record.get(row.name))
    if agency == "HAS":
        hep.render_record_endpoints(st, load_has_endpoints(version),
                                    load_has_endpoint_links(version), row,
                                    quotes=load_has_endpoint_quotes(version))


def render_results_evidence(agency, results, docs):
    cfg = AGENCY_CONFIG[agency]
    st.caption(f"What the {len(results):,} {cfg['noun']} your search found say — up to "
               f"{SYNTHESIS_MAX_ITEMS} per heading, most relevant first. "
               + _coverage_line(results, docs) + ".")
    for block in cfg["synthesis_blocks"]:
        render_synthesis_block(block, results)
    render_economic_block(results, agency)


def render_results_other_bodies(agency, results, matches):
    """Same molecule at NICE and the other agency. Widely appraised molecules
    (pembrolizumab has dozens of NICE TAs) would swamp the table, so by default
    each result shows only its closest-indication matches."""
    cfg = AGENCY_CONFIG[agency]
    if NICE_LOCKED:
        st.caption(f"🔒 NICE: {NICE_LOCKED_MESSAGE}. Matches below are from "
                   f"{'HAS' if agency == 'G-BA' else 'the G-BA'} only.")
    per_record = 3
    show_all = False
    if len(matches) and matches.groupby("_src").size().max() > per_record:
        show_all = st.checkbox(
            f"Show every same-molecule match (default: the {per_record} closest indications "
            f"per result)", key=f"w_{cfg['slug']}_all_matches")
    shown = matches if show_all else matches.groupby("_src", sort=False).head(per_record)
    if not len(shown):
        st.info("None of these molecules appear at another HTA body in this workbook yet.")
        return
    source = results.loc[shown["_src"]]
    comparison = pd.DataFrame({
        "Molecule": source["inn"].to_numpy(),
        f"{agency} ID": source["appraisal_id"].to_numpy(),
        f"{agency} outcome": source["outcome"].to_numpy(),
        "Other body": [f"{AGENCY_FLAGS.get(b, '')} {b}" for b in shown["body"]],
        "Other ID": shown["appraisal_id"].to_numpy(),
        "Other decision": shown["decision"].to_numpy(),
        "Other drug / regimen": shown["drug"].to_numpy(),
        "Other indication": shown["indication"].to_numpy(),
        "When": shown["when"].to_numpy(),
        "Link": shown["url"].to_numpy(),
    })
    st.markdown(f"**{_records_matched(matches):,} of {len(results):,}** results have a "
                f"decision on the same active substance at another HTA body.")
    st.dataframe(comparison,
                 column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open ↗")},
                 width="stretch", hide_index=True)
    st.caption(CROSS_AGENCY_CAVEAT)