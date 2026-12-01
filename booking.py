import os

import streamlit as st

FALLBACK_URL = ""
LABEL = "Book a 20-minute call"
BLURB = ("Want the full database, no search limit, or a walkthrough? "
         "Happy to show you around.")


def url():
    """The booking link, from Streamlit secrets or the environment so it can
    change without a redeploy. Empty means the button is simply not drawn."""
    for source in ("BOOKING_URL", "TEAMS_BOOKING_URL"):
        try:
            value = st.secrets.get(source)
        except Exception:
            value = None
        if value:
            return str(value).strip()
        value = os.environ.get(source)
        if value:
            return str(value).strip()
    return FALLBACK_URL.strip()


def configured():
    link = url()
    return bool(link) and link.lower().startswith(("http://", "https://"))


def button(container=None, label=None, key=None, width="stretch"):
    if not configured():
        return False
    target = container or st
    try:
        target.link_button(label or LABEL, url(), width=width,
                           type="primary")
    except TypeError:
        target.link_button(label or LABEL, url())
    return True


def sidebar_cta():
    if not configured():
        return
    st.sidebar.link_button(LABEL, url(), width="stretch", type="primary")
    st.sidebar.caption(BLURB)
    st.sidebar.divider()


def inline_cta(container=None, blurb=None):
    if not configured():
        return
    target = container or st
    target.caption(blurb or BLURB)
    button(target)
