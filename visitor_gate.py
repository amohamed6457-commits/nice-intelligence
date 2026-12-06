import hashlib
import json
import os
import re
import tempfile
import time

import streamlit as st

STORE = os.environ.get("VISITOR_STORE", "visitors.json")
FEEDBACK_STORE = os.environ.get("FEEDBACK_STORE", "feedback.json")
SENT = "_feedback_sent"

USEFUL = ["Would use it", "Interesting, not for my work", "Not useful yet"]
PASSED = "_visitor_ok"
SHOWN_AT = "_visitor_shown_at"
MIN_SECONDS = 2.0

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
FREE_MAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
             "icloud.com", "aol.com", "proton.me", "protonmail.com",
             "live.com", "msn.com", "gmx.com", "mail.com"}

TITLE = "Before you start"
BLURB = ("This is a working tool I maintain on my own, shown to people in "
         "market access and HEOR. Telling me who you are keeps the bots out "
         "and lets me see which organisations find it useful.")
PRIVACY = ("Stored so I know who has used the tool, and to get back to you "
           "if you ask for access. Not shared with anyone, no marketing "
           "lists. Ask me and I will delete it.")


def _client():
    try:
        ip = st.context.ip_address
    except Exception:
        ip = None
    if not ip:
        return ""
    return hashlib.sha256(str(ip).encode("utf-8")).hexdigest()[:16]


def _append(record, path=None):
    """Best effort. Streamlit Cloud's disk does not survive a redeploy, so
    this is a running log for the current deployment, not an archive."""
    path = path or STORE
    try:
        rows = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, list):
                rows = loaded
        rows.append(record)
        folder = os.path.dirname(os.path.abspath(path)) or "."
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except (OSError, ValueError):
        pass


def _webhook(record):
    """Optional durable copy. Set VISITOR_WEBHOOK in secrets to any endpoint
    that accepts JSON - a form service, a sheet relay, anything."""
    url = None
    for name in ("VISITOR_WEBHOOK",):
        try:
            url = st.secrets.get(name)
        except Exception:
            url = None
        url = url or os.environ.get(name)
    if not url:
        return
    try:
        import requests
        requests.post(str(url), json=record, timeout=5)
    except Exception:
        pass


def read_log(path=None):
    try:
        with open(path or STORE, encoding="utf-8") as fh:
            rows = json.load(fh)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _looks_like_a_person(name, org, email, elapsed, trap):
    if trap:
        return False, ""
    if elapsed is not None and elapsed < MIN_SECONDS:
        return False, ""
    if len(name.split()) < 2 or len(name) < 4:
        return False, "Please give your full name."
    if not re.search(r"[A-Za-zÀ-ÿ]", name):
        return False, "Please give your full name."
    if email and not EMAIL.match(email):
        return False, "That email address does not look right."
    if not org and not email:
        return False, "Please add either your organisation or your email."
    if email and not org:
        domain = email.rsplit("@", 1)[-1].lower()
        if domain in FREE_MAIL:
            return False, ("Please add your organisation as well as a "
                           "personal email address.")
    return True, ""


def feedback_form(st_, where="", key="fb", title="Was this useful?",
                  compact=False):
    """A two-field form: how useful, and anything they want to say. Short on
    purpose — a long form gets no answers. Stored beside the visitor log and
    posted to the webhook if one is set."""
    slot = f"{SENT}_{key}"
    if st_.session_state.get(slot):
        st_.caption("Thanks — that went straight to me.")
        return True

    container = st_.expander(title, expanded=False) if compact else st_
    if not compact:
        container.markdown(f"**{title}**")
    with container.form(f"w_feedback_{key}", clear_on_submit=False):
        verdict = st_.radio("How it landed", USEFUL, key=f"w_{key}_verdict",
                            horizontal=True, index=None,
                            label_visibility="collapsed")
        note = st_.text_area(
            "Anything you would want it to do?", key=f"w_{key}_note",
            placeholder="What was missing, wrong, or worth building next.",
            height=90)
        sent = st_.form_submit_button("Send", type="primary")
    if not sent:
        return False
    note = (note or "").strip()
    if not verdict and not note:
        st_.warning("Pick one or write a line, then send.")
        return False

    record = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "kind": "feedback",
        "where": where,
        "verdict": verdict or "",
        "note": note,
        "name": st_.session_state.get("_visitor_name", ""),
        "organisation": st_.session_state.get("_visitor_org", ""),
        "email": st_.session_state.get("_visitor_email", ""),
        "client": _client(),
    }
    _append(record, FEEDBACK_STORE)
    _webhook(record)
    st_.session_state[slot] = True
    st_.success("Thanks — that went straight to me.")
    return True


def require_identity(st_, app_name="this tool"):
    """Returns True once the visitor has identified themselves. Renders the
    form and returns False otherwise, so the caller stops there."""
    if st_.session_state.get(PASSED):
        return True

    st_.markdown(f"### {TITLE}")
    st_.write(BLURB)
    with st_.form("w_visitor_gate", clear_on_submit=False):
        name = st_.text_input("Your name", key="w_gate_name",
                              placeholder="Jane Okafor")
        org = st_.text_input("Organisation", key="w_gate_org",
                             placeholder="e.g. a consultancy, pharma, NHS, "
                                         "university")
        email = st_.text_input("Work email (optional)", key="w_gate_email",
                               placeholder="jane@example.com")
        trap = st_.text_input("Leave this field empty", key="w_gate_trap",
                              label_visibility="collapsed",
                              placeholder="")
        submitted = st_.form_submit_button("Open the tool", type="primary")
    st_.caption(PRIVACY)

    if SHOWN_AT not in st_.session_state:
        st_.session_state[SHOWN_AT] = time.time()

    if not submitted:
        return False

    name = (name or "").strip()
    org = (org or "").strip()
    email = (email or "").strip()
    elapsed = time.time() - st_.session_state.get(SHOWN_AT, 0)
    ok, message = _looks_like_a_person(name, org, email, elapsed,
                                       (trap or "").strip())
    if not ok:
        if message:
            st_.warning(message)
        else:
            st_.warning("Something went wrong with that submission. "
                        "Please try again.")
        return False

    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "name": name, "organisation": org, "email": email,
              "client": _client(), "app": app_name}
    _append(record)
    _webhook(record)
    st_.session_state[PASSED] = True
    st_.session_state["_visitor_name"] = name
    st_.session_state["_visitor_org"] = org
    # Pilot access is granted by email or domain, so it has to be readable
    # from the session after sign-in.
    st_.session_state["_visitor_email"] = email
    try:
        st_.rerun()
    except Exception:
        pass
    return True


def admin_view(st_):
    """Shown only when ?admin=<ADMIN_KEY> matches the secret. Returns True
    when it rendered, so the caller can stop."""
    try:
        secret = st_.secrets.get("ADMIN_KEY")
    except Exception:
        secret = None
    secret = secret or os.environ.get("ADMIN_KEY")
    if not secret:
        return False
    try:
        given = st_.query_params.get("admin")
    except Exception:
        return False
    if not given or str(given) != str(secret):
        return False

    rows = read_log()
    st_.markdown("### Who has opened the tool")
    st_.caption(f"{len(rows)} entries in this deployment. The file resets "
                "when the app redeploys, so treat it as a running log.")
    if not rows:
        st_.info("No entries yet.")
        return True
    import pandas as pd
    frame = pd.DataFrame(rows)
    order = [c for c in ("at", "name", "organisation", "email", "client")
             if c in frame.columns]
    frame = frame[order].sort_values("at", ascending=False)
    st_.dataframe(frame, hide_index=True, width="stretch")
    st_.download_button("Download CSV", frame.to_csv(index=False),
                        file_name="visitors.csv", mime="text/csv")

    notes = read_log(FEEDBACK_STORE)
    st_.markdown("### Feedback")
    if not notes:
        st_.info("No feedback yet.")
        return True
    fb = pd.DataFrame(notes)
    cols = [c for c in ("at", "where", "verdict", "note", "name",
                        "organisation", "email") if c in fb.columns]
    fb = fb[cols].sort_values("at", ascending=False)
    st_.dataframe(fb, hide_index=True, width="stretch")
    st_.download_button("Download feedback CSV", fb.to_csv(index=False),
                        file_name="feedback.csv", mime="text/csv")
    return True
