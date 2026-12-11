import collections
import json
import os
import re

ITC_BUILD = "2026-12-11a"

STORE = "nice_itc_methods.json"

# Only these two mean a submission actually ran the method. The rest name a
# method that was refused, asked for, or only referred to - 40% of rows in
# the first full build - so a chart that pools every row would overstate
# what companies submitted by two thirds.
DID_USE = ("used", "used, critiqued")

STATUS_ORDER = ["used", "used, critiqued", "not used", "requested",
                "mentioned"]

# "Indirect treatment comparison" is an umbrella term, and chapters use it
# in the same breath as the specific method - "the company's indirect
# treatment comparison... the MAIC showed...". Left in, it is the largest
# bar in the chart (407 rows against MAIC's 108) while naming nothing, and
# most of it double-counts appraisals already represented by a named
# method. So it is kept only where nothing more specific was found, which
# is itself worth knowing: the chapter says an ITC was done and never says
# which kind.
UMBRELLA = "Indirect comparison (unspecified)"
UMBRELLA_ALONE = "Indirect comparison, kind not stated"


def collapse(entries):
    """Drop the umbrella term where a specific method is named too."""
    specific = [e for e in entries if e.get("method") != UMBRELLA]
    if specific:
        return specific
    renamed = []
    for entry in entries:
        item = dict(entry)
        item["method"] = UMBRELLA_ALONE
        renamed.append(item)
    return renamed

_CACHE = {}


def load(path=None):
    """The method store, reloaded when the file on disk changes.

    The path is resolved at call time, not bound as a default: a default
    freezes STORE as it was when this module was imported, which silently
    ignores any later change and makes the loader impossible to point at a
    test file."""
    path = path or STORE
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    if _CACHE.get("stamp") != stamp:
        try:
            with open(path, encoding="utf-8") as fh:
                _CACHE["data"] = json.load(fh)
        except Exception:
            _CACHE["data"] = {}
        _CACHE["stamp"] = stamp
    return _CACHE.get("data") or {}


def _key(value):
    return re.sub(r"[^A-Za-z0-9]+", "", str(value or "")).upper()


def counts(ids, store=None, used_only=True):
    """(method -> count, appraisals covered, appraisals with nothing).

    Counted once per appraisal per method, never once per sentence: an
    appraisal that discusses its MAIC in six paragraphs is one submission
    using one method, and counting the paragraphs would make the most
    argued-over methods look the most popular."""
    store = load() if store is None else store
    wanted = [_key(i) for i in ids if _key(i)]
    tally = collections.Counter()
    covered, empty = 0, 0
    for aid in dict.fromkeys(wanted):
        entries = store.get(aid) or []
        kept = collapse([e for e in entries
                         if not used_only or e.get("status") in DID_USE])
        if kept:
            covered += 1
            for entry in kept:
                tally[entry.get("method", "?")] += 1
        else:
            empty += 1
    return tally, covered, empty


def status_counts(ids, store=None):
    """method -> {status: count}, for the stacked view."""
    store = load() if store is None else store
    out = collections.defaultdict(collections.Counter)
    for aid in dict.fromkeys(_key(i) for i in ids if _key(i)):
        for entry in store.get(aid) or []:
            out[entry.get("method", "?")][entry.get("status", "?")] += 1
    return out


def rows_for(ids, store=None, used_only=True):
    """Flat rows for an export or a table, one per appraisal per method."""
    store = load() if store is None else store
    out = []
    for aid in dict.fromkeys(_key(i) for i in ids if _key(i)):
        entries = collapse([e for e in (store.get(aid) or [])
                            if not used_only
                            or e.get("status") in DID_USE])
        for entry in entries:
            out.append({"Appraisal ID": aid,
                        "Method": entry.get("method", ""),
                        "Status": entry.get("status", ""),
                        "Section": entry.get("section", ""),
                        "Quote": entry.get("quote", ""),
                        "Source": entry.get("url", "")})
    return out


def render(st, ids, key="itc", title="Indirect comparison methods"):
    """A bar chart of the methods used by a given set of appraisals.

    Returns silently when the store is missing, so a deployment without
    nice_itc_methods.json simply does not show the section rather than
    showing an empty chart that reads as "no methods were used"."""
    ids = [i for i in ids if _key(i)]
    if not ids:
        return
    store = load()
    if not store:
        # Said out loud rather than rendered as nothing. Hiding the section
        # when the store is absent looked identical to "these appraisals
        # used no methods", and cost a quarter of an hour of wondering why
        # a chart would not appear when the only fault was an uncommitted
        # data file.
        st.caption(f"Indirect comparison methods are not shown: {STORE} is "
                   "not in this deployment. Build it with "
                   "build_itc_methods.py and commit the file.")
        return

    import pandas as pd

    st.markdown(f"**{title}**")
    used_only = not st.checkbox(
        "Include methods the submission did not use (refused, requested "
        "or only referred to)", value=False, key=f"w_{key}_all")

    tally, covered, empty = counts(ids, store, used_only=used_only)
    if not tally:
        st.caption(f"None of these {len(set(_key(i) for i in ids))} "
                   "appraisals has a method recorded.")
        return

    frame = pd.DataFrame(
        sorted(tally.items(), key=lambda kv: kv[1], reverse=True),
        columns=["Method", "Appraisals"]).set_index("Method")
    try:
        st.bar_chart(frame, horizontal=True, height=min(460,
                                                        60 + 34 * len(frame)))
    except TypeError:
        # Older Streamlit has no horizontal bar chart. A vertical one is
        # worse to read with long method names but better than no chart.
        st.bar_chart(frame)

    # Said every time, not only when it is flattering: a count of methods
    # across appraisals means nothing without the denominator it came from.
    total = len(set(_key(i) for i in ids))
    line = (f"{covered} of {total} appraisals carry "
            + ("a recorded method" if used_only
               else "any method mention") + ".")
    if empty:
        line += (f" {empty} carr{'ies' if empty == 1 else 'y'} none, and are not in the bars — "
                 "absent from the chart is not the same as no method used.")
    st.caption(line + " Counted once per appraisal per method, not once "
                      "per mention.")
