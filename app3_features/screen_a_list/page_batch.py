"""The Screen a list view and its chat."""
import inspect
import json
import streamlit as st
from hta_companions import _BATCH_READY, _pico_sim, batch_screen
from hta_data import (
    _anthropic_api_key, AI_OFF_NOTE, AI_ON_NICE, data_version,
    load_pico_comparators, load_pico_data,
)
from hta_nice_tools import ask_chat


BATCH_SYSTEM = (
    "You answer questions about one batch screening run against three HTA "
    "agencies: NICE (England), the G-BA (Germany) and HAS (France). You are "
    "given that run's own result state: the appraisals returned with their "
    "decision, comparator, basis and source, the entries that returned "
    "nothing with the reason, and the filters in force. Answer only from "
    "that state. Never invent an appraisal number, a comparator, a decision "
    "or a figure, and never guess at a record that is not listed. When "
    "asked why something is missing, quote the recorded reason. You do not "
    "make eligibility decisions: if asked whether a record should be "
    "included, say what the record shows and that the screening decision "
    "is the analyst's."
)


def render_batch_chat(result):
    """A grounded chat over the batch run that just completed."""
    # A screened list spans all three agencies, so the same rule applies.
    if not AI_ON_NICE:
        return
    st.divider()
    st.markdown("**Ask about this run**")
    api_key = _anthropic_api_key()
    if not api_key:
        st.info("Chat isn't configured yet — needs an ANTHROPIC_API_KEY in "
                "this app's Streamlit secrets.")
        return
    if not result or not isinstance(result, dict):
        st.caption("Screen a list above, then ask about what came back.")
        return

    stats = result.get("stats") or {}
    signature = json.dumps({"s": stats, "f": result.get("settings")},
                           sort_keys=True, default=str)
    if st.session_state.get("_batch_chat_sig") != signature:
        st.session_state["_batch_chat_sig"] = signature
        st.session_state["_batch_chat_history"] = []
    history = st.session_state.get("_batch_chat_history") or []

    for turn in history:
        with st.chat_message(turn["role"]):
            st.markdown(turn["content"])

    st.caption("Grounded in this run's own results — what matched, what did "
               "not and why. It will say when the run does not answer "
               "something rather than guessing.")
    # Plain key, never "w_": the loop at the top of this script re-writes
    # those and Streamlit refuses that on a chat input.
    question = st.chat_input("e.g. which of these were rejected, and why?",
                             key="batch_chat_input")
    if not question:
        return
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Reading the run..."):
            context = batch_screen.chat_context(result,
                                                result.get("settings"))
            answer, error = ask_chat(api_key, context, history, question,
                                     BATCH_SYSTEM)
        if error:
            st.warning(error)
            return
        st.markdown(answer)
    st.session_state["_batch_chat_history"] = (
        history + [{"role": "user", "content": question},
                   {"role": "assistant", "content": answer}])[-12:]


def render_batch_page():
    """Screen a whole uploaded list rather than one molecule at a time."""
    if not _BATCH_READY:
        st.warning("Batch screening is not deployed in this build.")
        return
    version = data_version()
    try:
        schema = getattr(_pico_sim, "SCHEMA", 0)
        data = load_pico_data(version, schema)
        comparators = load_pico_comparators(version, schema)
    except Exception as exc:
        st.warning(f"Could not load the data: {type(exc).__name__}: {exc}")
        return
    api_key = _anthropic_api_key()

    def ask(system_prompt, question):
        return ask_chat(api_key, "", [], question, system_prompt)

    # Called by what the deployed batch_screen actually accepts, not by
    # what this file expects it to. The two deploy as separate files and
    # have landed out of step repeatedly; an older module should cost the
    # newest feature, not the whole page.
    try:
        accepts = inspect.signature(batch_screen.render).parameters
    except (TypeError, ValueError):
        accepts = {}
    # PICOS suggestions send NICE indications and comparators to a model,
    # so they are off for the same reason the chats are.
    setattr(batch_screen, "AI_NOTE", "" if AI_ON_NICE else AI_OFF_NOTE)
    extra = {}
    if "ask" in accepts:
        extra["ask"] = ask if (api_key and AI_ON_NICE) else None
    elif api_key:
        st.caption("PICOS suggestions need a newer batch_screen.py than "
                   "this deployment has.")
    # The chart for this page is drawn inside batch_screen, directly under
    # the matched table where it belongs, not appended after the unmatched
    # rows and the download.
    result = batch_screen.render(st, data, comparators, **extra)
    render_batch_chat(result if isinstance(result, dict)
                      else st.session_state.get("_batch_last_result"))
