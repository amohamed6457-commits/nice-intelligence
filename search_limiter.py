import hashlib
import json
import os
import re
import tempfile
import time

import streamlit as st

STORE = os.environ.get("SEARCH_LIMIT_STORE", "search_usage.json")
LIMIT = int(os.environ.get("SEARCH_LIMIT", "8"))
WINDOW_HOURS = float(os.environ.get("SEARCH_LIMIT_HOURS", "12"))
EXEMPT_KEY = "w_limiter_bypass"
PILOT_KEY = "_pilot_unlocked"

PICO_LIMIT = int(os.environ.get("PICO_LIMIT", "1"))
UNLIMITED = 10 ** 9


def _secret(name, st_=None):
    target = st_ or st
    try:
        value = target.secrets.get(name)
    except Exception:
        value = None
    return value or os.environ.get(name)


def _listed(name, st_=None):
    raw = _secret(name, st_) or ""
    if isinstance(raw, (list, tuple)):
        parts = raw
    else:
        parts = re.split(r"[,;\s]+", str(raw))
    return {p.strip().lower() for p in parts if str(p).strip()}


def pico_limit(st_=None):
    """How many PICO profiles a trial visitor gets. Read at call time rather
    than at import, so it can be changed in Streamlit secrets without a code
    change, and 0 or less means no limit at all."""
    raw = _secret("PICO_LIMIT", st_)
    if raw is None or str(raw).strip() == "":
        return PICO_LIMIT
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return PICO_LIMIT


def search_limit(st_=None):
    """Same for the keyword search bucket. 0 or less means no limit."""
    raw = _secret("SEARCH_LIMIT", st_)
    if raw is None or str(raw).strip() == "":
        return LIMIT
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return LIMIT


def is_pilot(st_=None):
    """Pilot access comes from an email or domain allow-list, or from a code
    the visitor enters. Everyone else gets the trial quota."""
    target = st_ or st
    try:
        if target.session_state.get(PILOT_KEY):
            return True
        email = str(target.session_state.get("_visitor_email", "")).lower()
    except Exception:
        return False
    if email:
        if email in _listed("PILOT_EMAILS", target):
            return True
        domain = email.rsplit("@", 1)[-1]
        if domain and domain in _listed("PILOT_DOMAINS", target):
            return True
    return False


def unlock_box(st_, key="pilot"):
    """Lets someone with a pilot code open the locked feature in place."""
    code = _secret("PILOT_CODE", st_)
    if not code:
        return False
    given = st_.text_input("Pilot access code", key=f"w_{key}_code",
                           placeholder="Enter the code you were given",
                           type="password")
    if not st_.button("Unlock", key=f"w_{key}_unlock"):
        return False
    if str(given).strip() and str(given).strip() == str(code).strip():
        st_.session_state[PILOT_KEY] = True
        try:
            st_.rerun()
        except Exception:
            pass
        return True
    st_.warning("That code was not recognised.")
    return False


def _window():
    return WINDOW_HOURS * 3600.0


def client_key():
    """A per-visitor key. The IP is what Streamlit Cloud can see; when it is
    unavailable we fall back to a per-session id, which resets on reload."""
    try:
        ip = st.context.ip_address
    except Exception:
        ip = None
    if ip:
        return "ip:" + hashlib.sha256(str(ip).encode("utf-8")).hexdigest()[:20]
    try:
        sid = st.session_state.get("_limiter_sid")
        if not sid:
            sid = hashlib.sha256(
                f"{time.time()}{id(st.session_state)}".encode("utf-8")
            ).hexdigest()[:20]
            st.session_state["_limiter_sid"] = sid
        return "sid:" + sid
    except Exception:
        return "anon"


def _load():
    try:
        with open(STORE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    try:
        folder = os.path.dirname(os.path.abspath(STORE)) or "."
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, STORE)
    except OSError:
        pass


def _prune(data, now):
    cutoff = now - _window()
    out = {}
    for key, stamps in data.items():
        kept = [t for t in stamps if isinstance(t, (int, float)) and t > cutoff]
        if kept:
            out[key] = kept
    return out


def exempt():
    try:
        return bool(st.session_state.get(EXEMPT_KEY))
    except Exception:
        return False


def status(key=None, bucket="search", limit=None):
    """(used, remaining, seconds_until_one_frees_up) without recording a use."""
    limit = search_limit() if limit is None else limit
    if limit <= 0:
        return 0, UNLIMITED, 0.0
    if exempt():
        return 0, limit, 0.0
    now = time.time()
    key = f"{bucket}:{key or client_key()}"
    data = _prune(_load(), now)
    stamps = sorted(data.get(key, []))
    used = len(stamps)
    remaining = max(0, limit - used)
    wait = 0.0
    if remaining == 0 and stamps:
        wait = max(0.0, stamps[0] + _window() - now)
    return used, remaining, wait


def consume(key=None, bucket="search", limit=None):
    """Record one use of `bucket`. Returns (allowed, remaining, wait)."""
    limit = search_limit() if limit is None else limit
    if limit <= 0:
        return True, UNLIMITED, 0.0
    if exempt():
        return True, limit, 0.0
    now = time.time()
    key = f"{bucket}:{key or client_key()}"
    data = _prune(_load(), now)
    stamps = sorted(data.get(key, []))
    if len(stamps) >= limit:
        wait = max(0.0, stamps[0] + _window() - now)
        return False, 0, wait
    stamps.append(now)
    data[key] = stamps
    _save(data)
    return True, max(0, limit - len(stamps)), 0.0


def human_wait(seconds):
    seconds = int(max(0, seconds))
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return "under a minute"


def render_quota(container=None):
    target = container or st
    limit = search_limit()
    if limit <= 0:
        return
    used, remaining, wait = status(limit=limit)
    if exempt():
        return
    if remaining > 0:
        target.caption(f"{remaining} of {limit} searches left "
                       f"(resets {int(WINDOW_HOURS)}h after each one).")
    else:
        target.caption(f"Search limit reached. One frees up in "
                       f"{human_wait(wait)}.")


def block_message(wait, container=None):
    target = container or st
    target.warning(
        f"You have used all {LIMIT} searches for now. The next one becomes "
        f"available in {human_wait(wait)}. Results already on screen stay "
        "available, and you can keep opening appraisals and endpoints.")
    try:
        import booking
        if booking.configured():
            target.caption("Need it without the limit? Book a short call and "
                           "I will open up full access.")
            booking.button(target, label="Book a call for full access",
                           key="w_limit_booking")
    except Exception:
        pass
    try:
        import visitor_gate
        target.divider()
        visitor_gate.feedback_form(target, where="search limit reached",
                                   key="search_limit",
                                   title="Before you go — was it useful?")
    except Exception:
        pass
