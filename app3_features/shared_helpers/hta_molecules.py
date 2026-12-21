"""Molecule matching, the prepared agency tables and the cross-agency index."""
import re
import pandas as pd
import streamlit as st
from hta_companions import NICE_LOCKED
from hta_data import (
    AGENCY_FLAGS, AGENCY_SORT, data_version, load_agency_sheet, load_data,
)
from hta_outcomes import (
    _fold, _fold_series, _md_link, _md_safe, _shorten, _text, _to_datetime,
    condition_label, gba_procedure_group, has_procedure_group, orphan_flag,
    outcome_family, therapy_areas,
)
from hta_agency_config import AGENCY_CONFIG


# ── Same-molecule matching across agencies ───────────────────────────────────

_MOLECULE_SEPARATORS = re.compile(
    r"\s*(?:\bin combination with\b|\bcombined with\b|\bfollowed by\b|\bwith or without\b"
    r"|\bwithout\b|\bwith\b|\bplus\b|\band\b|\bor\b|\bthen\b|\+|,|;|/|&|–|—|\s-\s)\s*",
    re.IGNORECASE)
# Words after which a drug-name part stops naming the drug ('Mepolizumab as an
# add-on…', 'Exenatide … for injection').
_DESCRIPTIVE_TAIL = re.compile(r"\b(?:for|as|in|to|after|before|versus|vs)\b")
_DESCRIPTOR_WORDS = {
    "monotherapy", "maintenance", "adjuvant", "neoadjuvant", "subcutaneous", "intravenous",
    "oral", "formulation", "tablet", "tablets", "capsule", "capsules", "injection",
    "infusion", "suspension", "solution", "prolonged", "immediate", "modified", "extended",
    "release", "high", "low", "dose", "first", "second", "third", "line", "therapy",
    "treatment", "regimen", "combination", "alone", "only", "originator", "biosimilar",
    "biosimilars", "an", "a", "the", "nd", "st", "rd", "th",
}
_SALT_WORDS = {
    "hydrochloride", "dihydrochloride", "mesylate", "mesilate", "maleate", "sodium",
    "potassium", "citrate", "tartrate", "besylate", "besilate", "fumarate",
    "hemifumarate", "succinate", "acetate", "phosphate", "sulfate", "sulphate",
    "bromide", "tosylate", "malate",
}
_NON_MOLECULES = {
    "chemotherapy", "chemoradiotherapy", "radiotherapy", "placebo", "best supportive care",
    "standard care", "standard of care", "endocrine", "hormone", "surgery", "platinum",
    "platinum based chemotherapy", "platinum containing chemotherapy", "taxane",
    "aromatase inhibitor", "sulphonylurea", "sulfonylurea",
}
_INDICATION_STOPWORDS = {
    "adults", "adult", "with", "who", "are", "the", "for", "and", "after", "least", "one",
    "more", "prior", "treating", "treatment", "treatments", "treated", "therapy",
    "therapies", "patients", "people", "previously", "disease", "not", "whose", "has",
    "have", "been", "than", "from", "that", "which", "this", "these", "their", "its", "per",
    "all", "any", "other", "such", "where", "when", "including", "only", "also", "both",
    "either", "specified", "used", "use", "had", "aged", "years", "older", "over", "under",
    "can", "cannot", "unsuitable", "suitable", "eligible", "ineligible", "listed",
    "standard", "options", "option", "systemic", "line", "lines", "first", "second", "third",
}


def molecule_set(*names):
    """
    Active substances named in drug-name strings, as letters-only keys.

    NICE names regimens and formulations in many ways — 'Trastuzumab in
    combination with paclitaxel', 'Trastuzumab monotherapy', 'Pembrolizumab
    plus chemotherapy with or without bevacizumab', 'Nivolumab–relatlimab',
    'High-dose imatinib' — and its generic_name column carries an extraction
    note in brackets. So names are split on regimen separators, bracketed text
    and descriptive tails are dropped, formulation words ignored, and each
    remaining part becomes a letters-only key: 'Lutetium-177 vipivotide
    tetraxetan' and 'Lutetium (177Lu) vipivotide tetraxetan' give the same key.
    Matching is on whole keys, so 'trastuzumab' never matches 'trastuzumab
    deruxtecan'.
    """
    keys = set()
    for name in names:
        # Long dashes join regimens ('Nivolumab–relatlimab'); read them as
        # separators before folding turns them into plain hyphens.
        s = _fold((_text(name) or "").replace("–", ";").replace("—", ";"))
        if not s:
            continue
        # Accents folded first ('lénalidomide' was read as 'l' + 'nalidomide'),
        # and a line break separates substances like any other separator.
        s = re.sub(r"\([^)]*\)|\([^)]*$", " ", s).replace("\n", ";").replace("\r", ";")
        for part in _MOLECULE_SEPARATORS.split(s):
            part = _DESCRIPTIVE_TAIL.split(part, maxsplit=1)[0]
            words = [w for w in re.findall(r"[a-z]+", part)
                     if w not in _SALT_WORDS and w not in _DESCRIPTOR_WORDS]
            key = "".join(words)
            if len(key) >= 4 and " ".join(words) not in _NON_MOLECULES:
                keys.add(_inn_stem(key))
    return frozenset(keys)


def _inn_stem(key):
    """German and French INNs differ from English by a final 'e' — Enzalutamid /
    enzalutamide, céfazoline / cefazolin — so keys drop it for matching."""
    return key[:-1] if len(key) > 5 and key.endswith("e") else key


def _indication_tokens(text):
    s = _text(text)
    if not s:
        return set()
    return {w[:5] for w in re.findall(r"[a-z0-9]+", s.lower())
            if len(w) >= 3 and w not in _INDICATION_STOPWORDS}


def indication_overlap(a, b):
    """Rough 0–1 overlap of two indication texts — used only to list the closest
    same-molecule appraisal first, never to include or exclude one."""
    ta, tb = _indication_tokens(a), _indication_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ── Frames ───────────────────────────────────────────────────────────────────

# Columns every agency view reads. Missing ones are added empty, so renaming or
# dropping a column in the workbook degrades gracefully instead of crashing a
# view — including the NICE view, which reads these rows for "Also assessed by".
AGENCY_BASE_COLUMNS = [
    "appraisal_id", "drug_name", "generic_name", "brand_name", "indication",
    "therapeutic_area", "decision_raw", "decision_simple", "decision_date",
    "publication_date", "assessment_type", "patient_population", "decision_reasoning",
    "ICER_status", "official_source_url", "methodology_note",
]


_PRODUCTION_NOTE = re.compile(
    r"\s*\(\([^()]*\)\)|\s*\((?:mammif|humain|bact[eé]r|levure|v[eé]g[eé]tal|origine)[^()]*\)",
    re.IGNORECASE)


def _clean_inn(name):
    """HAS INNs can carry the production system in brackets — 'isatuximab
    ((MAMMIFERE/HAMSTER/CELLULES CHO))' — which is noise in a table."""
    if not name:
        return name
    return _PRODUCTION_NOTE.sub("", name).strip() or name


@st.cache_data
def prepare_agency_frame(agency, version):
    """One agency's sheet with the columns every view relies on added:
    inn, brand, comparator, EUR ICER bounds, decision_dt / year / date_label,
    outcome, outcome_family, favourable, therapy_area_en (+ _areas, every
    area), procedure_type, condition, orphan, _molecules, and accent-folded
    search text (_primary_text: names, condition, indication, category;
    _secondary_text: decision wording and the start of the reasoning), plus
    any agency-specific derived fields. The row index is kept as the record
    key, so two rows sharing an ID (e.g. an initial decision and its renewal)
    stay two records everywhere."""
    cfg = AGENCY_CONFIG[agency]
    raw = load_agency_sheet(cfg["sheet"], version)
    if raw.empty:
        return raw
    frame = raw.copy()
    frame.columns = [str(c).strip() for c in frame.columns]
    for col in AGENCY_BASE_COLUMNS + cfg["extra_columns"]:
        if col not in frame.columns:
            frame[col] = None

    # Blank IDs get the Excel row number so every record can still be traced.
    frame["appraisal_id"] = [_text(v) or f"{agency} row {n + 2}"
                             for n, v in enumerate(frame["appraisal_id"])]
    frame["assessment_type"] = frame["assessment_type"].map(_text)
    frame["indication"] = frame["indication"].map(lambda v: _text(v) or "Indication not recorded")
    frame["inn"] = [
        _clean_inn(_text(g)) or (_text(d).title() if _text(d) else "Unknown")
        for g, d in zip(frame["generic_name"], frame["drug_name"])
    ]
    frame["brand"] = [_text(b) or "" for b in frame["brand_name"]]
    frame["comparator"] = frame[cfg["comparator_col"]]
    frame["icer_eur_lower"] = pd.to_numeric(frame[cfg["icer_lower_col"]], errors="coerce")
    frame["icer_eur_upper"] = (pd.to_numeric(frame[cfg["icer_upper_col"]], errors="coerce")
                               if cfg["icer_upper_col"] else float("nan"))

    decided = _to_datetime(frame["decision_date"])
    frame["decision_dt"] = decided.fillna(_to_datetime(frame["publication_date"]))
    frame["year"] = frame["decision_dt"].dt.year
    frame["date_label"] = frame["decision_dt"].dt.strftime("%d %b %Y").fillna("Date not recorded")

    # The per-record classifiers take one plain dict per row, built once: a
    # row-wise DataFrame.apply builds a 45-column Series for every row on every
    # pass, which made this step ~14s on the 12k-row HAS sheet.
    records = frame.to_dict("records")

    def per_record(name, fn):
        values = [fn(r) for r in records]
        for r, value in zip(records, values):
            r[name] = value
        frame[name] = values

    per_record("outcome", cfg["outcome_fn"])
    for name, fn in cfg["derived"].items():
        per_record(name, fn)
    per_record("favourable", cfg["favourable_fn"])
    frame["outcome_family"] = [outcome_family(agency, o) for o in frame["outcome"]]

    atc = frame["ATC_codes"] if "ATC_codes" in frame.columns else [None] * len(frame)
    areas = [therapy_areas(agency, a, c) for a, c in zip(frame["therapeutic_area"], atc)]
    frame["therapy_area_en"] = [primary for primary, _ in areas]
    frame["_areas"] = [every for _, every in areas]
    frame["procedure_type"] = ([gba_procedure_group(r) for r in records] if agency == "G-BA"
                               else frame["assessment_type"].map(has_procedure_group))
    frame["condition"] = [condition_label(agency, r) for r in records]
    frame["orphan"] = (frame["orphan_status"].map(orphan_flag)
                       if "orphan_status" in frame.columns else None)

    def folded(cols):
        joined = None
        for col in (c for c in cols if c in frame.columns):
            part = frame[col].map(lambda v: _text(v) or "").astype(str)
            joined = part if joined is None else joined + " | " + part
        return _fold_series(joined) if joined is not None else pd.Series("", index=frame.index)

    name_cols = ["inn", "brand", "drug_name", "generic_name", "source_title",
                 "title_generic_name"]
    frame["_drug_text"] = folded(name_cols)
    # The therapy-area tag is searched too: G-BA's names the disease
    # ('Mammakarzinom (onkologische Erkrankungen)'), HAS's often does ('Sein/
    # Cancer du sein'). HAS's anatomical ones ('Appareil digestif/Œsophage,
    # estomac, intestin') are why CONDITION_TERMS uses disease phrases
    # ('cancer de l'oesophage'), never a bare organ word, for its cancers.
    frame["_primary_text"] = folded(
        ["appraisal_id"] + name_cols + ["condition", "indication", "therapeutic_area"])
    secondary_cols = [c for c in ("decision_simple", "decision_raw", "added_benefit_assessment",
                                  "patient_population", "comparator") if c in frame.columns]
    frame["_secondary_text"] = (folded(secondary_cols) + " | "
                                + _fold_series(frame["decision_reasoning"], limit=700))
    frame["_molecules"] = [
        molecule_set(g) if _text(g) else molecule_set(d)
        for g, d in zip(frame["generic_name"], frame["drug_name"])
    ]
    return frame


@st.cache_data
def cross_agency_index(version):
    """Every NICE, G-BA and HAS record in one light frame, carrying the
    active-substance keys used to line the same molecule up across agencies.
    While NICE is locked its records are left out, so no G-BA or HAS page
    shows a NICE match."""
    frames = []
    if not NICE_LOCKED:
        nice = load_data(data_version())
        frames.append(pd.DataFrame({
            "body": "NICE",
            "appraisal_id": nice["appraisal_id"].astype(str),
            "drug": nice["drug_name"].astype(str),
            "indication": nice["indication"],
            "decision": nice["decision_simple"],
            "when": nice["year_label"].astype(str),
            "url": nice["url"],
            "_molecules": [molecule_set(d, g)
                           for d, g in zip(nice["drug_name"], nice["generic_name"])],
        }))
    for agency in AGENCY_CONFIG:
        f = prepare_agency_frame(agency, version)
        if f.empty:
            continue
        frames.append(pd.DataFrame({
            "body": agency,
            "appraisal_id": f["appraisal_id"].astype(str),
            "drug": [f"{i} ({b})" if b else i for i, b in zip(f["inn"], f["brand"])],
            "indication": f["indication"],
            "decision": f["outcome"],
            "when": f["date_label"],
            "url": f["official_source_url"],
            "_molecules": f["_molecules"],
        }))
    if not frames:
        return pd.DataFrame(columns=["body", "appraisal_id", "drug", "indication",
                                     "decision", "when", "url", "_molecules"])
    return pd.concat(frames, ignore_index=True)


MATCH_COLUMNS = ["_src", "body", "appraisal_id", "drug", "indication", "decision", "when",
                 "url", "_body_sort", "_overlap"]


@st.cache_data
def agency_match_table(agency, version):
    """
    Every same-molecule match for one agency's rows, as one long table sorted
    by record, then agency, then closest indication. _src is the record's row
    index in prepare_agency_frame. Built once through an inverted molecule
    index and cached — scanning every record against every other on each
    rerun took seconds once the sheets reach ~1,000 rows.
    """
    frame = prepare_agency_frame(agency, version)
    if frame.empty:
        return pd.DataFrame(columns=MATCH_COLUMNS)
    index = cross_agency_index(version)
    others = index[index["body"] != agency]
    by_molecule, details = {}, {}
    for pos, body, aid, drug, ind, decision, when, url, molecules in zip(
            others.index, others["body"], others["appraisal_id"], others["drug"],
            others["indication"], others["decision"], others["when"], others["url"],
            others["_molecules"]):
        details[pos] = (body, aid, drug, ind, decision, when, url)
        for key in molecules:
            by_molecule.setdefault(key, []).append(pos)
    records = []
    for src, molecules, indication in zip(frame.index, frame["_molecules"], frame["indication"]):
        for pos in sorted({p for key in molecules for p in by_molecule.get(key, ())}):
            body, aid, drug, ind, decision, when, url = details[pos]
            records.append((src, body, aid, drug, ind, decision, when, url,
                            AGENCY_SORT.get(body, 9), indication_overlap(indication, ind)))
    table = pd.DataFrame.from_records(records, columns=MATCH_COLUMNS)
    return table.sort_values(["_src", "_body_sort", "_overlap"], ascending=[True, True, False],
                             kind="stable").reset_index(drop=True)


def find_same_molecule(index, molecules, exclude_body, ref_indication=None):
    """Records at other agencies sharing an active substance, closest indication first."""
    if not molecules:
        return index.iloc[0:0]
    hits = index[(index["body"] != exclude_body)
                 & index["_molecules"].map(lambda m: bool(m & molecules))]
    if hits.empty:
        return hits
    hits = hits.assign(
        _body_sort=hits["body"].map(AGENCY_SORT),
        _overlap=hits["indication"].map(lambda t: indication_overlap(ref_indication, t)),
    )
    return hits.sort_values(["_body_sort", "_overlap"], ascending=[True, False])


def _cross_agency_lines(hits, limit=8):
    lines = []
    for _, h in hits.head(limit).iterrows():
        link = f" · {_md_link('source', h['url'])}" if _text(h["url"]) else ""
        lines.append(
            f"- {AGENCY_FLAGS.get(h['body'], '')} **{h['body']} {h['appraisal_id']}** · "
            f"{_md_safe(h['drug'])} — {h['decision']} ({h['when']}) — "
            f"_{_md_safe(_shorten(h['indication'], 110))}_{link}")
    if len(hits) > limit:
        lines.append(f"- …and {len(hits) - limit} more")
    return "\n".join(lines)


def render_nice_cross_agency(nice_rows):
    """
    'Also assessed by' lines for the drug open in the NICE Drug Detail panel,
    so a NICE-first user sees the G-BA / HAS verdicts on the same molecule
    without switching views. Guarded: a problem in the G-BA / HAS sheets must
    never take the NICE view down with it.
    """
    if nice_rows.empty:
        return
    try:
        molecules = frozenset().union(*(
            molecule_set(d, g) for d, g in zip(nice_rows["drug_name"], nice_rows["generic_name"])))
        hits = find_same_molecule(cross_agency_index(data_version()), molecules, "NICE",
                                  " ".join(nice_rows["indication"].astype(str)))
    except Exception:
        st.caption("Couldn't check the G-BA / HAS sheets for this drug — open those views "
                   "from the sidebar to see what's wrong.")
        return
    if hits.empty:
        return
    st.markdown("**Also assessed by other HTA bodies**")
    st.markdown(_cross_agency_lines(hits))
    st.caption("Matched on active substance, not indication. Switch HTA body in the sidebar "
               "for the full record.")


def format_eur_icer(row):
    lo, hi = row.get("icer_eur_lower"), row.get("icer_eur_upper")
    if lo is None or pd.isna(lo):
        return None
    if hi is None or pd.isna(hi) or float(hi) == float(lo):
        return f"€{float(lo):,.0f}/QALY"
    return f"€{float(lo):,.0f}–€{float(hi):,.0f}/QALY"


def outcome_order(agency, frame):
    """Outcome categories present in the data, in the agency's scale order."""
    order = AGENCY_CONFIG[agency]["outcome_order"]
    present = set(frame["outcome"].dropna())
    return [o for o in order if o in present] + sorted(present - set(order), key=str.lower)


# ── Sidebar ──────────────────────────────────────────────────────────────────

def init_range_state(key, lo, hi):
    """Default a range slider to its full span, and pull a remembered range back
    inside the data's bounds (the workbook can change under a live session)."""
    current = st.session_state.get(key)
    if not (isinstance(current, (tuple, list)) and len(current) == 2):
        st.session_state[key] = (lo, hi)
        return
    a = max(lo, min(int(current[0]), hi))
    b = max(lo, min(int(current[1]), hi))
    if (min(a, b), max(a, b)) != tuple(current):
        st.session_state[key] = (min(a, b), max(a, b))
