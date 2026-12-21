"""The PICO precedent view and its chat."""
import json
import streamlit as st
from hta_companions import (
    _PICO_READY, _pico_sim, NICE_LOCKED, pico_panel, source_citations,
)
from hta_data import (
    _anthropic_api_key, AI_ON_NICE, data_version, load_pico_comparators,
    load_pico_data,
)
from hta_nice_tools import ask_chat


def render_language_switches(only=None):
    """One switch per agency that publishes in another language.

    A reader often wants the German translated and the French left alone, or
    the other way round, so a single shared toggle cannot say what they
    mean. NICE has no switch because it is already English."""
    rows = [("G-BA", "German", "w_lang_gba"),
            ("HAS", "French", "w_lang_has")]
    if only:
        rows = [r for r in rows if r[0] == only]
    if not rows:
        return
    st.sidebar.markdown("**\U0001F310 Passage language**")
    for agency, language, key in rows:
        st.sidebar.radio(
            f"{agency} passages",
            ["Original", "English"],
            horizontal=True,
            key=key,
            help=f"{language} is the official record for {agency}.",
        )
    st.sidebar.caption(
        "English is a machine translation shown for reading only \u2014 "
        "quotes and page links always use the original.")


PICO_SYSTEM = (
    "You answer questions about one PICO precedent search across three HTA "
    "agencies: NICE (England), the G-BA (Germany) and HAS (France). You are "
    "given the search's own result state, including why each agency returned "
    "what it did. Answer only from that state and the coverage facts given. "
    "If the state does not explain something, say so plainly rather than "
    "speculating. Be concise and concrete. When a table is empty, say which "
    "of the given reasons applies. Never invent an appraisal number, a "
    "comparator or a figure."
)

COVERAGE_FACTS = (
    "Corpus coverage, as measured:\n"
    "- NICE: 1,442 appraisals. Comparators are extracted from committee "
    "discussion text, covering essentially every appraisal that publishes "
    "such a chapter; withdrawn, terminated and pre-2010 appraisals do not.\n"
    "- G-BA: 1,392 resolutions. The comparator is the zVT the G-BA sets. "
    "About 47% of rows can be located on a specific page of the resolution "
    "PDF; the rest link to the document without a page.\n"
    "- HAS: 12,370 opinions. HAS's own comparator field is populated on 5 "
    "of them, so comparators are recovered from an endpoint extraction that "
    "currently covers about 2,354 appraisals, roughly 19% of the corpus "
    "(about 25% of lung cancer opinions). An appraisal outside that "
    "extraction has no comparator to show, which is a coverage limit and "
    "not a matching failure.\n"
    "- Population narrowing matches English, French and German terms through "
    "a curated table. A term outside that table falls back to literal "
    "matching, so an agency may be left unnarrowed."
)


def _pico_context(report):
    """The search's own state, as text the model can answer from."""
    if not report:
        return "No search has been run yet."
    lines = [f"Mode: {report.get('mode')}"]
    query = report.get("query") or {}
    for name in ("drug", "indication", "population"):
        if query.get(name):
            lines.append(f"{name.title()} entered: {query[name]}")
    classes = report.get("classes")
    if classes:
        lines.append("Drug classes resolved: "
                     + ", ".join(classes.get("matched") or [])
                     + f" ({classes.get('molecules')} molecules)")
    counts = report.get("counts") or {}
    lines.append(f"Records matched — G-BA subgroups {counts.get('gba_subgroups')}, "
                 f"NICE appraisals {counts.get('nice_appraisals')}, "
                 f"HAS appraisals {counts.get('has_appraisals')}")
    narrowing = report.get("population_filter")
    if narrowing:
        lines.append(
            f"Population narrowing: {narrowing.get('before')} records to "
            f"{narrowing.get('after')}; applied to "
            f"{', '.join(narrowing.get('narrowed') or []) or 'no agency'}; "
            f"left whole for "
            f"{', '.join(narrowing.get('unnarrowed') or []) or 'none'}")
    has_note = report.get("has_source")
    if has_note:
        lines.append(
            f"HAS comparator source: endpoint file present="
            f"{has_note.get('file')}, HAS records matched="
            f"{has_note.get('records')}, of which covered by the extraction="
            f"{has_note.get('covered')}")
    nice_note = report.get("nice_source")
    if nice_note:
        lines.append(f"NICE comparator source: {nice_note.get('from')}, "
                     f"{nice_note.get('covered')} of {nice_note.get('of')} "
                     "appraisals carry an extracted comparator")
    for field, label in (("comparator_gba", "G-BA"),
                         ("comparator_has", "HAS"),
                         ("comparator_nice", "NICE")):
        rows = report.get(field) or []
        lines.append(f"{label} comparator rows returned: {len(rows)}")
        for entry in rows[:8]:
            ids = ", ".join(x.get("id", "") for x in
                            (entry.get("sources") or [])[:4])
            lines.append(f"   - {entry.get('comparator')} "
                         f"(n={entry.get('n')}; {ids})")
    pop = report.get("population") or []
    if pop:
        lines.append(f"G-BA subgroups returned: {len(pop)}")
        for entry in pop[:6]:
            lines.append(f"   - {entry.get('subgroup')}")
    return "\n".join(lines) + "\n\n" + COVERAGE_FACTS


def render_pico_chat(report):
    """A grounded chat over the current PICO result.

    The common question is why a table is empty, and the panel already knows
    the answer - which agency was narrowed, whether the HAS extraction
    covers these records, whether a class resolved. That state is the
    grounding, so the model explains rather than guesses."""
    # Cross-agency: every PICO result carries NICE rows, so this is off
    # with the NICE AI features rather than per agency.
    if not AI_ON_NICE:
        return
    st.divider()
    st.markdown("**Ask about this result**")
    api_key = _anthropic_api_key()
    if not api_key:
        st.info("Chat isn't configured yet — needs an ANTHROPIC_API_KEY in "
                "this app's Streamlit secrets.")
        return
    if not report:
        st.caption("Run a search above, then ask about what came back. "
                   f"(panel build {getattr(pico_panel, 'PANEL_BUILD', '?')})")
        return

    signature = json.dumps(report.get("query") or {}, sort_keys=True)
    if st.session_state.get("_pico_chat_sig") != signature:
        st.session_state["_pico_chat_sig"] = signature
        st.session_state["_pico_chat_history"] = []
    history = st.session_state.get("_pico_chat_history") or []

    for turn in history:
        with st.chat_message(turn["role"]):
            st.markdown(turn["content"])

    st.caption("Grounded in this search's own result state — what matched, "
               "what was narrowed, and what each agency's coverage allows. "
               "It will say when the state does not explain something.")
    # Deliberately NOT a "w_" key. The state-preservation loop at the top of
    # the script re-writes every "w_" key, and Streamlit refuses that on a
    # chat input - the submitted text was being thrown away before this line
    # could read it, so the question vanished and the page redrew from the
    # search box. The two agency chats use plain keys for the same reason.
    question = st.chat_input("e.g. why are there no HAS comparators?",
                             key="pico_chat_input")
    if not question:
        return
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Reading the result..."):
            answer, error = ask_chat(api_key, _pico_context(report),
                                     history, question, PICO_SYSTEM)
        if error:
            st.warning(error)
            return
        st.markdown(answer)
    history = history + [{"role": "user", "content": question},
                         {"role": "assistant", "content": answer}]
    st.session_state["_pico_chat_history"] = history[-12:]


def render_pico_page():
    """PICO as its own destination rather than a tab inside one agency.

    It answers a question about all three agencies at once, so presenting it
    underneath a single-agency selection misdescribes what it does - and it
    was the hardest thing in the app to find."""
    st.title("\U0001F3AF PICO precedent across G-BA and HAS" if NICE_LOCKED
             else "\U0001F3AF PICO precedent across NICE, G-BA and HAS")
    st.markdown(
        f"*What population, comparator and endpoints the "
        f"{'agencies' if NICE_LOCKED else 'three agencies'} have "
        "actually required in comparable cases — every row traced to the "
        "document it came from.*")
    if not _PICO_READY:
        st.warning("The PICO panel is not deployed in this build.")
        return
    if getattr(source_citations, "translations_loaded", lambda: False)():
        render_language_switches()
    version = data_version()
    try:
        schema = getattr(_pico_sim, "SCHEMA", 0)
        data = load_pico_data(version, schema)
        comparators = load_pico_comparators(version, schema)
    except Exception as exc:
        st.warning(f"Could not load the PICO data: {type(exc).__name__}: "
                   f"{exc}")
        return
    report = pico_panel.render(st, data, comparators, results=None,
                               query=None, key="pico_standalone")
    render_pico_chat(report if isinstance(report, dict) else
                     st.session_state.get("_pico_last_report"))
