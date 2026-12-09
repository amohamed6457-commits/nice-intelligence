import hashlib
import json
import os
import re

MODEL = "claude-haiku-4-5-20251001"
MAX_ITEMS = 40
MAX_CHARS = 9000

SYSTEM = ("Translate each numbered line from German or French into English. "
          "These are health technology assessment terms: comparator "
          "therapies, patient subgroups and committee text. Keep every "
          "drug name, number, unit and abbreviation exactly as written. "
          "Return one line per input, in the same order, each as "
          "<number>|<translation> and nothing else. If a line is already "
          "English, repeat it unchanged.")


LANG_KEYS = {"G-BA": "w_lang_gba", "HAS": "w_lang_has"}


def wants_english(st, agency=None):
    """Whether to show English, per agency.

    G-BA is German and HAS is French, and a reader often wants one of them
    translated and not the other, so each has its own switch. Called without
    an agency it answers for any of them, which keeps the older call sites
    working."""
    try:
        state = st.session_state
    except Exception:
        return False
    legacy = state.get("w_src_lang_mode", "Original") == "English"
    if agency:
        key = LANG_KEYS.get(agency)
        if key is None:
            return False
        return state.get(key, "Original") == "English" or (
            key not in state and legacy)
    return legacy or any(state.get(k, "Original") == "English"
                         for k in LANG_KEYS.values())


def _key(text):
    return "_tr_" + hashlib.sha1(str(text).encode("utf-8")).hexdigest()[:16]


def _prebuilt(text):
    try:
        import source_citations
        return source_citations.translation_for(text)
    except Exception:
        return None


def _api_key(st):
    for name in ("ANTHROPIC_API_KEY",):
        try:
            value = st.secrets.get(name)
        except Exception:
            value = None
        if value:
            return value
        value = os.environ.get(name)
        if value:
            return value
    return None


def _call(api_key, lines, timeout=30):
    import requests
    numbered = "\n".join(f"{i + 1}|{t}" for i, t in enumerate(lines))
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 4000, "system": SYSTEM,
              "messages": [{"role": "user", "content": numbered}]},
        timeout=timeout)
    resp.raise_for_status()
    body = "".join(b.get("text", "") for b in resp.json().get("content", [])
                   if b.get("type") == "text")
    out = {}
    for row in body.splitlines():
        match = re.match(r"\s*(\d+)\s*\|\s*(.+)$", row)
        if not match:
            continue
        index = int(match.group(1)) - 1
        if 0 <= index < len(lines):
            out[lines[index]] = match.group(2).strip()
    return out


def translate_many(st, texts, status=None):
    """original -> English for every text that could be translated. Checks
    the prebuilt translations file first, then makes ONE batched call for
    whatever is left, cached in the session so re-rendering is free.

    `status` is an optional dict filled in with what happened, so a caller
    can tell the user why nothing was translated instead of silently
    showing the original."""
    note = status if status is not None else {}
    note.clear()
    note["stage"] = "start"
    unique, seen = [], set()
    for text in texts:
        body = str(text or "").strip()
        if not body or body in seen or len(body) < 3:
            continue
        seen.add(body)
        unique.append(body)
    if not unique:
        note["stage"] = "nothing to translate"
        return {}
    note["requested"] = len(unique)

    out, pending = {}, []
    for body in unique:
        hit = _prebuilt(body)
        if hit:
            out[body] = hit
            continue
        try:
            cached = st.session_state.get(_key(body))
        except Exception:
            cached = None
        if cached:
            out[body] = cached
        else:
            pending.append(body)

    note["from_file"] = len(out)
    if not pending:
        note["stage"] = "all from cache"
        return out
    note["pending"] = len(pending)
    api_key = _api_key(st)
    if not api_key:
        note["stage"] = "no API key"
        note["error"] = ("ANTHROPIC_API_KEY is not reaching st.secrets, so "
                         "live translation cannot run.")
        return out

    budget, batch = 0, []
    for body in pending:
        if len(batch) >= MAX_ITEMS or budget + len(body) > MAX_CHARS:
            break
        batch.append(body)
        budget += len(body)
    try:
        fresh = _call(api_key, batch)
    except Exception as exc:
        note["stage"] = "call failed"
        note["error"] = f"{type(exc).__name__}: {exc}"
        return out
    note["translated"] = len(fresh)
    note["stage"] = "ok" if fresh else "call returned nothing"
    for body, english in fresh.items():
        out[body] = english
        try:
            st.session_state[_key(body)] = english
        except Exception:
            pass
    return out


def apply_to(frame, columns, mapping):
    """Replaces the given columns in place with their English rendering,
    leaving anything untranslated exactly as it was."""
    if frame is None or frame.empty or not mapping:
        return frame
    out = frame.copy()
    for column in columns:
        if column in out.columns:
            out[column] = out[column].map(
                lambda v: mapping.get(str(v or "").strip(), v))
    return out
