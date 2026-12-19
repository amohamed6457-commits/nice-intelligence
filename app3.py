import inspect
import hashlib
import io
import json
import os
import re
import warnings
import requests
from collections import Counter
from datetime import date, datetime

import pandas as pd
import plotly.express as px
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# Committee discussion sections for the NICE chat. Entirely optional: if the
# module or its index is absent - a deployment that did not ship them, say -
# the app must still run exactly as it did before, so the import cannot be
# allowed to fail hard.
try:
    import nice_sections
    # A directory of the same name on sys.path imports as an EMPTY namespace
    # package rather than raising, so a successful import is not proof the
    # real module loaded. Touch an attribute to find out.
    if not hasattr(nice_sections, "CITATION_RULES"):
        raise ImportError("nice_sections resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoChapters:
        """Stand-in so a missing nice_sections.py cannot take the app down."""
        CITATION_RULES = ""

        @staticmethod
        def augment_context(context, *_args, **_kwargs):
            return context

        @staticmethod
        def available():
            return False

        @staticmethod
        def status():
            return "Committee sections: nice_sections.py not deployed"

    nice_sections = _NoChapters()

# --- committee quotes (optional) ---------------------------------------
# Checked by attribute, not by a bare import: a module whose name collides
# with a directory imports as an empty namespace package, which succeeds and
# then fails on first use.
try:
    import committee_quotes
    if not hasattr(committee_quotes, "render_theme_evidence"):
        raise ImportError("committee_quotes resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoQuotes:
        @staticmethod
        def available():
            return False

        # Same strictness as the real module. A weak test here would make
        # the degraded path reproduce the exact bug this patch removes:
        # "Negative recommendation." quoted as committee reasoning.
        _STUB_RE = re.compile(
            r"^\W*((negative|positive|favourable|unfavourable)\s+recommendation"
            r"|not?\s+recommend(ed|ation)?|recommend(ed|ation)?"
            r"|(terminated|withdrawn|discontinued)(\s+\w+)?"
            r"|rejected|approved|restricted|see\s+(full\s+)?guidance"
            r"|n/?a|none|unknown"
            r"|not\s+(applicable|specified|recorded|stated|available))\W*$",
            re.IGNORECASE)

        

        @staticmethod
        def is_stub(text):
            if text is None:
                return True
            s = str(text).strip()
            if not s or s.lower() == "nan":
                return True
            # Over ~90 chars it is a sentence, not a label.
            return len(s) <= 90 and bool(_NoQuotes._STUB_RE.match(s))

        @staticmethod
        def _trim(text, limit):
            # Never mid-word: a quote ending "were not acce" reads as a bug
            # even when the underlying text is complete.
            s = str(text).strip()
            if len(s) <= limit:
                return s
            w = s[:limit]
            end = max(w.rfind(". "), w.rfind("? "), w.rfind("! "))
            if end > limit * 0.6:
                return w[: end + 1]
            return w.rsplit(" ", 1)[0].rstrip(",;:") + " …"

        @staticmethod
        def render_theme_evidence(appraisal_id, theme_label,
                                  fallback_text=None, fallback_chars=1600,
                                  **kw):
            import streamlit as _st
            _st.markdown(f"**{appraisal_id}**")
            if fallback_text and not _NoQuotes.is_stub(fallback_text):
                _st.markdown(f"> {_NoQuotes._trim(fallback_text, fallback_chars)}")
                return True
            _st.caption("No committee text available for this theme.")
            return False

    committee_quotes = _NoQuotes()

# --- evidence attributes (optional) ------------------------------------
# A module whose name matches a data file or directory can import as an empty
# namespace package, which succeeds and then fails on first use. So check for
# a known attribute rather than trusting the import.
# NB: must not be written as a bare expression - Streamlit's magic would
# render it to the page.
try:
    import nice_attributes
    if not hasattr(nice_attributes, "FIELDS"):
        raise ImportError("nice_attributes resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoAttributes:
        FIELDS = []

        @staticmethod
        def available():
            return False

        @staticmethod
        def attach(frame, *a, **k):
            return frame, 0

        @staticmethod
        def sidebar_filters(*a, **k):
            return {}, {}

        @staticmethod
        def apply_filters(frame, *a, **k):
            return frame

        @staticmethod
        def render_panel(*a, **k):
            return None

        @staticmethod
        def render_status_caption(*a, **k):
            return None

        @staticmethod
        def coverage(ids):
            return 0, len(list(ids))

    nice_attributes = _NoAttributes()

# --- page-level source citation for G-BA / HAS (optional) ---------------
# Imported HERE, above the HTA body switcher, and not with the other optional
# modules further down: render_agency_view() runs at module level and is
# followed by st.stop(), so a name bound after that point does not exist when
# a G-BA or HAS record renders. A module whose name matches a data file or
# directory can also import as an empty namespace package, which succeeds and
# then fails on first use, so check for a known attribute rather than
# trusting the import.
try:
    import source_citations
    if not hasattr(source_citations, "render_panel"):
        raise ImportError("source_citations resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoCitations:
        @staticmethod
        def attach(*a, **k):
            return None

        @staticmethod
        def is_attached():
            return False

        @staticmethod
        def has_sources(*a, **k):
            return False

        @staticmethod
        def coverage():
            return {}

        @staticmethod
        def render_panel(*a, **k):
            return False

    source_citations = _NoCitations()


# --- filter by whether anything was assessable (optional) ---------------
try:
    import evidence_filter
    if not hasattr(evidence_filter, "ids_for"):
        raise ImportError("evidence_filter resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoEvidenceFilter:
        @staticmethod
        def attach_gba(*a, **k):
            return None

        @staticmethod
        def attach_has(*a, **k):
            return None

        @staticmethod
        def options_for(*a, **k):
            return []

        @staticmethod
        def counts_for(*a, **k):
            return {}

        @staticmethod
        def ids_for(*a, **k):
            return None

        @staticmethod
        def help_for(*a, **k):
            return ""

    evidence_filter = _NoEvidenceFilter()


# --- endpoint verdicts, with the resolution page behind them (optional) ---
# Same guard as above: imported before the HTA body switcher, and checked
# with hasattr because a namespace package imports fine and fails on use.
try:
    import endpoint_panel
    if not hasattr(endpoint_panel, "render"):
        raise ImportError("endpoint_panel resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoEndpoints:
        @staticmethod
        def attach(*a, **k):
            return None

        @staticmethod
        def is_attached():
            return False

        @staticmethod
        def render(*a, **k):
            return None

    endpoint_panel = _NoEndpoints()


# --- the CEESP economic opinion of a HAS record, structured (optional) ---
# Reads has_econ_handcoded.json / has_econ_extraction.json; draws nothing for
# a record whose opinion is in neither. Without the module, ECON_BUILD "0"
# makes the deploy check name the missing file.
try:
    import has_econ_panel
    if not hasattr(has_econ_panel, "render"):
        raise ImportError("has_econ_panel resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoEconPanel:
        ECON_BUILD = "0 (file missing)"

        @staticmethod
        def render(*a, **k):
            return False

        @staticmethod
        def headline(*a, **k):
            return None

        @staticmethod
        def coverage():
            return {"opinions": 0, "hand": 0, "api": 0, "records": 0}

        @staticmethod
        def selection_table(*a, **k):
            return pd.DataFrame()

        @staticmethod
        def selection_column_config():
            return {}

        @staticmethod
        def appraisal_ids():
            return frozenset()

        @staticmethod
        def ids_with_icer():
            return frozenset()

    has_econ_panel = _NoEconPanel()


# --- the full cost evidence of a G-BA resolution (optional) ---
# Reads gba_costs_handcoded.json (coded by hand) and gba_costs_platform.json.gz
# (read with the Claude API, passed every check); draws nothing for a record
# in neither.
try:
    import gba_cost_panel
    if not hasattr(gba_cost_panel, "render"):
        raise ImportError("gba_cost_panel resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoCostPanel:
        COST_BUILD = "0 (file missing)"

        @staticmethod
        def render(*a, **k):
            return False

        @staticmethod
        def appraisal_ids():
            return frozenset()

        @staticmethod
        def coverage():
            return {"resolutions": 0, "hand": 0, "api": 0, "rows": 0}

    gba_cost_panel = _NoCostPanel()


DATA_FILE = "NICE_HAS_GBA_updated_2026-11-07.xlsx"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def data_version():
    """
    Cache key for the workbook: its path and last-modified time. Every loader
    below takes this as an argument, so replacing the workbook — or pointing
    DATA_FILE at a new one — refreshes every view on the next run instead of
    serving rows cached from the old file.
    """
    try:
        stamp = os.path.getmtime(DATA_FILE)
    except OSError:
        stamp = None
    try:
        stamp = (stamp, os.path.getmtime(os.path.join(PARQUET_DIR,
                                                      "manifest.json")))
    except OSError:
        pass
    return (DATA_FILE, stamp)


@st.cache_resource
def _workbook(version):
    """
    Open the workbook once per (path, mtime) and hand back the same ExcelFile
    for every sheet. Each independent pd.read_excel(path, sheet_name=...) call
    re-parses the *entire* file — harmless at a few hundred rows, but at the
    full HAS/G-BA catalogue (12k+ and 1k+ rows, a 40k-row document index) six
    separate full-file parses is where a cold load stops feeling instant.
    Reading every sheet off one shared handle turns six parses of the whole
    file into one open plus six cheap per-sheet parses.

    python-calamine (if installed) is roughly an order of magnitude faster
    at opening a large .xlsx than the default openpyxl engine; if it isn't
    available, this falls back to the default engine and still gets the
    single-open benefit.
    """
    path = version[0]
    try:
        return pd.ExcelFile(path, engine="calamine")
    except (ImportError, ValueError):
        return pd.ExcelFile(path)


PARQUET_DIR = "data_parquet"


def _parquet_manifest():
    """The prebuilt Parquet copy of the workbook, if it is present and not
    older than the workbook itself. Reading a sheet from Parquet is roughly
    fifty times faster than parsing it out of the .xlsx, which is most of a
    cold start on Streamlit Cloud. A stale or missing build is ignored, so
    the workbook always remains the source of truth."""
    path = os.path.join(PARQUET_DIR, "manifest.json")
    try:
        with open(path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        built_for = manifest.get("workbook_mtime")
        if built_for is None:
            return None
        if os.path.getmtime(DATA_FILE) > float(built_for) + 1:
            return None
        return manifest
    except (OSError, ValueError, TypeError):
        return None


def _read_sheet(version, sheet_name):
    manifest = _parquet_manifest()
    if manifest:
        name = (manifest.get("sheets") or {}).get(sheet_name)
        if name:
            try:
                return pd.read_parquet(os.path.join(PARQUET_DIR, name))
            except Exception:
                pass
    return _workbook(version).parse(sheet_name)

# The product name describes what the tool does. The agencies are named as
# data sources, never as part of the brand: a title reading like a NICE
# product implies an endorsement that does not exist, and NICE content is
# reused under licence rather than supplied by them.
# NICE's open content licence does not cover using AI on its content: that
# needs a Syndication API licence, which has not been granted. So every
# surface that would send NICE material to a model is off. Flip this to
# True once the licence is in place - the code is intact, not deleted, and
# the cross-agency surfaces come back with it because they carry NICE rows.
AI_ON_NICE = False

AI_OFF_NOTE = ("AI features over NICE content are switched off pending a "
               "NICE Syndication API licence. NICE's open content licence "
               "does not cover AI use in a platform.")

PRODUCT_NAME = "HTA Precedent Explorer"
ORG_NAME = "Precedent Health Economics"
NOT_AFFILIATED = (f"A {ORG_NAME} tool. Not affiliated with, endorsed by, "
                  "or supplied by NICE, the G-BA or HAS.")

st.set_page_config(
    page_title=PRODUCT_NAME,
    page_icon="💊",
    layout="wide",
)

# Keep filters and Explorer inputs when switching HTA body. Streamlit deletes a
# widget's value at the end of any run in which that widget wasn't drawn, so
# NICE → G-BA → NICE would otherwise wipe every NICE input — and, because
# hta_query_ran survives, land on a bare "Please enter an indication" warning
# instead of the results that were on screen. Re-saving keyed values at the top
# of each run is Streamlit's documented way to keep them. Only value widgets use
# the "w_" key prefix: buttons and chat inputs can't be written this way. Their
# defaults are set through session state rather than value=/index= arguments,
# which is what lets this run without widget-state warnings.
for _state_key in [k for k in st.session_state.keys() if str(k).startswith("w_")]:
    # Guarded because Streamlit refuses the write for button-like widgets
    # (button, chat_input, file_uploader, form_submit_button). Unguarded, one
    # mis-prefixed key stops the whole script on its first run, which is a
    # disproportionate failure for a convenience loop.
    try:
        st.session_state[_state_key] = st.session_state[_state_key]
    except Exception:
        pass


# --- PICO precedent panel (optional) -----------------------------------
# Needs pico_simulator + pico_panel beside app3.py. Absent, the section is
# dropped from the nav rather than erroring when someone clicks it.
try:
    import pico_simulator as _pico_sim
    import pico_panel
    _PICO_READY = hasattr(pico_panel, "render") and hasattr(_pico_sim,
                                                            "simulate")
except Exception:
    _pico_sim = None
    pico_panel = None
    _PICO_READY = False

# NICE stays locked until the NICE content licence is in place: no NICE page,
# no NICE matches beside G-BA or HAS records, and no NICE rows in PICO
# precedent or Screen a list. One switch for the whole app, shared with
# pico_simulator; locked if that module is missing. When the licence lands,
# set pico_simulator.NICE_LOCKED = False.
NICE_LOCKED = bool(getattr(_pico_sim, "NICE_LOCKED", True))
NICE_LOCKED_MESSAGE = "Locked until licensing is provided"

# Repairs to the G-BA annual-cost rows (ranges re-read from the printed line,
# roles filled by rule). Optional: without it the rows are shown as parsed.
try:
    import gba_cost_fix
except Exception:
    gba_cost_fix = None

# Batch screening of an uploaded list. Depends on the PICO engine, so it is
# only offered when that loaded.
try:
    import batch_screen
    _BATCH_READY = _PICO_READY and hasattr(batch_screen, "render")
except Exception:
    batch_screen = None
    _BATCH_READY = False

# Indirect comparison methods. Optional: without nice_itc_methods.json the
# section simply does not appear, rather than drawing an empty chart that
# would read as "no methods were used".
try:
    import itc_chart
    _ITC_READY = bool(itc_chart.load())
except Exception:
    itc_chart = None
    _ITC_READY = False


# --- Visitor sign-in (optional) ----------------------------------------
# Renders before anything else and stops the script until the visitor says
# who they are. Absent, the app simply opens as before.
try:
    import visitor_gate
    if not hasattr(visitor_gate, "require_identity"):
        raise ImportError("visitor_gate resolved to a namespace package")
except (ImportError, AttributeError):
    visitor_gate = None


# --- Book-a-call link (optional) ---------------------------------------
try:
    import booking
    if not hasattr(booking, "sidebar_cta"):
        raise ImportError("booking resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoBooking:
        @staticmethod
        def configured():
            return False

        @staticmethod
        def sidebar_cta(*a, **k):
            return None

        @staticmethod
        def button(*a, **k):
            return False

        @staticmethod
        def inline_cta(*a, **k):
            return None

    booking = _NoBooking()

# Drawn before anything else writes to the sidebar, so it sits at the top of
# every page. Renders nothing at all when no booking URL is configured.
if visitor_gate is not None:
    if visitor_gate.admin_view(st):
        st.stop()
    if not visitor_gate.require_identity(st, "HTA Intelligence"):
        st.stop()

booking.sidebar_cta()


# --- Search rate limit (optional) --------------------------------------
try:
    import search_limiter as limiter
    if not hasattr(limiter, "consume"):
        raise ImportError("search_limiter resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoLimit:
        LIMIT = 0

        @staticmethod
        def consume(*a, **k):
            return True, 0, 0.0

        @staticmethod
        def render_quota(*a, **k):
            return None

        @staticmethod
        def block_message(*a, **k):
            return None

    limiter = _NoLimit()


# --- HAS clinical endpoints (optional) ---------------------------------
# Same defensive shape as the modules above: a deployment without
# has_endpoints_panel.py or has_endpoints_full.json must still run.
try:
    import has_endpoints_panel as hep
    if not hasattr(hep, "render_endpoint_table"):
        raise ImportError("has_endpoints_panel resolved to a namespace package")
except (ImportError, AttributeError):
    class _NoEndpoints:
        CAVEAT = ""

        @staticmethod
        def read_endpoints(*a, **k):
            return pd.DataFrame()

        @staticmethod
        def read_links(*a, **k):
            return {}

        @staticmethod
        def render_endpoint_table(st_, *a, **k):
            st_.caption("Clinical endpoints: has_endpoints_panel.py not deployed.")

        @staticmethod
        def render_record_endpoints(*a, **k):
            return None

        @staticmethod
        def endpoint_counts(*a, **k):
            return {}

        @staticmethod
        def read_quotes(*a, **k):
            return {}

        @staticmethod
        def count_for_row(*a, **k):
            return 0

    hep = _NoEndpoints()


# Data loading

@st.cache_data
def load_data(version):
    return _read_sheet(version, "Sheet1")


@st.cache_data
def load_enrichment_log(version):
    try:
        return _read_sheet(version, "Enrichment_Log")
    except Exception:
        return None

@st.cache_data
def load_vocabulary(version):
    """
    Build dropdown options from the Tag_Vocabulary sheet.

    The previous build hardcoded these lists in the selectbox calls, which
    silently drifted from the data: 85 of 137 tagged appraisals carried a
    value no user could select. Because the similarity scorer treats a
    value mismatch as a MISS (not an exclusion), those rows were being
    actively penalised — e.g. every HER2-positive breast appraisal scored
    zero on biomarker because only 'HER2 mutation-positive' was offered.
    Driving the options off the vocabulary sheet makes that drift
    impossible by construction.
    """
    try:
        vocab = _read_sheet(version, "Tag_Vocabulary")
    except Exception:
        return {}

    options = {}
    for field, group in vocab.groupby("Field"):
        values = [
            str(v).strip()
            for v in group["Allowed value"].dropna().tolist()
            if str(v).strip() and str(v).strip().lower() != "nan"
        ]
        values = [v for v in dict.fromkeys(values) if v.lower() != "not specified"]
        options[field] = ["Not specified"] + sorted(values, key=str.lower)
    return options


def vocab_options(vocab, field, fallback):
    return vocab.get(field, fallback)


df = load_data(data_version())
VOCAB = load_vocabulary(data_version())
TOTAL_ROWS = len(df)


def _guidance_status_category(text):
    """
    Bucket the free-text current_guidance_status into something filterable.

    The field is unstructured (~90 distinct one-off strings like 'Replaced
    by TA375' or 'Guidance withdrawn because...'), so this only classifies
    on keyword presence — it doesn't attempt to extract the replacement ID.
    Rows never checked for this stay 'Not checked' rather than being
    assumed current, since that's a materially different claim.
    """
    if pd.isna(text):
        return "Not checked"
    t = str(text).lower()
    if "no separate supersession" in t:
        return "Current"
    if any(k in t for k in ("replaced", "superseded", "withdrawn", "incorporated", "moved to static")):
        return "Replaced / withdrawn"
    return "Current"


df["guidance_status"] = df["current_guidance_status"].apply(_guidance_status_category)


# Similarity scoring

SIMILARITY_WEIGHTS = {
    "therapeutic_area": ("Disease area", 30),
    "mechanism": ("Mechanism of action", 20),
    "line_of_therapy": ("Line of therapy", 15),
    "comparator_type": ("Comparator type", 15),
    "biomarker": ("Biomarker", 10),
    "appraisal_type": ("Appraisal type", 5),
    "orphan_status": ("Orphan status", 5),
    "patient_population_size": ("Population size", 5)
}
RECENCY_MAX_POINTS = 5

FIELD_MAP = {
    "therapeutic_area": "therapeutic_area",
    "mechanism": "mechanism_of_action",
    "line_of_therapy": "line_of_therapy",
    "comparator_type": "comparator_type",
    "biomarker": "biomarker",
    "appraisal_type": "appraisal_type",
    "orphan_status": "orphan_status",
    "patient_population_size": "patient_population_size"
}


def calculate_similarity_score(query, candidate_row, dataset_max_year=None):
    """
    Weighted similarity (0-100) between a hypothetical drug profile and a
    historical appraisal, using structured tags where both sides have them.

    Factors the query didn't specify are skipped entirely rather than
    counted as misses. A small recency component breaks ties inside a
    coarse categorical cluster without inventing precision.

    Returns (score, breakdown, max_possible, same_drug).
    """

    def _val(x):
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return None
        s = str(x).strip()
        return s if s and s.lower() != "not specified" else None

    score = 0
    max_possible = 0
    breakdown = []

    for key, (label, weight) in SIMILARITY_WEIGHTS.items():
        field = FIELD_MAP[key]
        q_val = _val(query.get(field))
        c_val = _val(candidate_row.get(field))

        if q_val is None:
            continue

        if c_val is None:
            breakdown.append(
                {"label": label, "weight": weight, "status": "not_available", "points": 0}
            )
            continue

        max_possible += weight
        if q_val.lower() == c_val.lower():
            score += weight
            breakdown.append(
                {"label": label, "weight": weight, "status": "match", "points": weight}
            )
        else:
            breakdown.append(
                {"label": label, "weight": weight, "status": "no_match", "points": 0}
            )

    if max_possible == 0:
        return None, breakdown, 0, False

    candidate_year = candidate_row.get("year_start")
    if dataset_max_year and pd.notna(candidate_year):
        year_gap = max(dataset_max_year - int(candidate_year), 0)
        recency_points = round(max(RECENCY_MAX_POINTS - (year_gap * 0.3), 0), 1)
        max_possible += RECENCY_MAX_POINTS
        score += recency_points
        breakdown.append(
            {
                "label": "Recency",
                "weight": RECENCY_MAX_POINTS,
                "status": "match" if recency_points >= RECENCY_MAX_POINTS * 0.7 else "no_match",
                "points": recency_points,
            }
        )

    same_drug = False
    query_drug = query.get("_drug_name")
    if query_drug:
        cand = str(candidate_row.get("drug_name", "")).strip().lower()
        q = query_drug.strip().lower()
        same_drug = bool(q) and (q in cand or cand in q)

    pct = round(score / max_possible * 100, 1) if max_possible > 0 else None
    return pct, breakdown, max_possible, same_drug


def has_tag_coverage(similar_df):
    if "mechanism_of_action" not in similar_df.columns:
        return False
    return similar_df["mechanism_of_action"].notna().sum() > 0


# Keyword resolution

SEARCH_SYNONYMS = {
    "non-small cell lung cancer": "lung",
    "non small cell lung cancer": "lung",
    "small cell lung cancer": "lung",
    "multiple myeloma": "myeloma",
    "colorectal cancer": "colorectal",
    "bowel cancer": "colorectal",
    "breast cancer": "breast",
    "ulcerative colitis": "colitis",
    "rheumatoid arthritis": "rheumatoid",
    "crohn's": "crohn",
    "crohns": "crohn",
    "nsclc": "lung",
    "sclc": "lung",
    "crc": "colorectal",
    "tnbc": "breast",
    "mbc": "breast",
    "ibd": "colitis",
    "uc": "colitis",
    "cll": "lymphocytic",
    "cml": "leukaemia",
    "ra": "rheumatoid",
}


def resolve_keyword(keyword):
    """
    Map an indication keyword onto a term that actually appears in the
    data. The previous build used a plain dict lookup, so anything but a
    bare token fell straight through: 'NSCLC' resolved to 'lung' and
    returned 96 rows, but 'Advanced NSCLC' — the app's own placeholder
    text — resolved to nothing and returned zero.

    Longest phrases are tested first so 'small cell lung cancer' isn't
    shadowed by a shorter key.
    """
    if not keyword:
        return "", None
    cleaned = re.sub(r"\s+", " ", keyword.strip().lower())
    if not cleaned:
        return "", None

    if cleaned in SEARCH_SYNONYMS:
        return SEARCH_SYNONYMS[cleaned], cleaned

    for term in sorted(SEARCH_SYNONYMS, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", cleaned):
            return SEARCH_SYNONYMS[term], term

    return cleaned, None


# Grounded chat over the retrieved comparator set

CHAT_MODEL = "claude-sonnet-5"
CHAT_MAX_TURNS = 8
CHAT_MAX_CONTEXT_ROWS = 60   # safety ceiling only — normally the full retrieved set
CHAT_FIELD_CHARS_FULL = 400  # per-field budget for small sets
CHAT_FIELD_CHARS_TIGHT = 250 # per-field budget once the set gets large

CHAT_SYSTEM_PROMPT = """You are answering questions about a specific, already-retrieved set \
of NICE Technology Appraisal precedents for a market access consultant. You are NOT a general \
NICE or market-access assistant.

Rules, no exceptions:
1. Answer ONLY using the appraisal data provided below. Do not use outside knowledge of NICE, \
drugs, or clinical practice beyond what's in this context, even if you know it.
2. If the retrieved appraisals don't contain enough information to answer, say so plainly — \
never fill the gap with a plausible-sounding guess.
3. Never state a numeric ICER, cost, or percentage that isn't explicitly present in the data below.
4. When you draw a conclusion, name which appraisal(s) it comes from (by TA ID) so it can be \
checked against the source.
5. Keep answers short and direct — a consultant is scanning this, not reading an essay.
6. This is a descriptive summary of retrieved precedent, not a prediction of a NICE decision. \
If asked to predict an outcome, say that's outside what this data can support."""

# Extends rule 4 (cite by TA ID) down to section level when committee
# discussion sections are present in the context.
CHAT_SYSTEM_PROMPT += nice_sections.CITATION_RULES

def classify_historical_icer(row):
    lower = row.get("icer_lower")
    upper = row.get("icer_upper")

    if pd.isna(lower):
        return "not_reported"

    note = str(row.get("icer_evidence_note") or "").lower()
    same_value = pd.isna(upper) or float(upper) == float(lower)

    # Strong evidence that the values are scenarios/sensitivity analyses
    if any(term in note for term in (
        "scenario",
        "sensitivity",
        "alternative survival",
        "exploration",
    )):
        return "scenario_point" if same_value else "scenario_range"

    if same_value:
        return "point_estimate"

    # Multiple published estimates, but not necessarily a scenario range
    if any(term in note for term in (
        "ranged from",
        "probabilistic",
        "deterministic",
        "most plausible",
        " versus ",
    )):
        return "reported_range"

    # We have lower + upper, but cannot safely claim what they represent
    return "range_basis_unconfirmed"


ICER_TYPE_LABELS = {
    "point_estimate": "Point estimate",
    "scenario_point": "Scenario / indicative estimate",
    "scenario_range": "Scenario / sensitivity range",
    "reported_range": "Reported range / multiple estimates",
    "range_basis_unconfirmed": "Reported range — basis not confirmed",
    "not_reported": "Not reported",
}


def format_historical_icer(row, include_type=True):
    kind = classify_historical_icer(row)

    if kind == "not_reported":
        return "Not reported"

    lower = float(row.get("icer_lower"))
    upper = row.get("icer_upper")

    if pd.isna(upper) or float(upper) == lower:
        value = f"£{lower:,.0f}/QALY"
    else:
        value = f"£{lower:,.0f}–£{float(upper):,.0f}/QALY"

    if include_type:
        return f"{ICER_TYPE_LABELS[kind]}: {value}"

    return value

def build_chat_context(similar_df, drug_name, indication, icer_provided, cost_display,
                       threshold, comparator):
    """
    Structured context for the chat model, covering the WHOLE retrieved set
    rather than a fixed top-10 slice.

    The previous 10-row cap was invisible from the UI: a query showing 28
    similar appraisals was answered from the first 10, so any question about
    the wider pattern ("what drives rejections here?") was silently answered
    from a third of the evidence. CHAT_MAX_CONTEXT_ROWS is now a cost ceiling,
    not an editorial choice, and per-field text is tightened as the set grows
    so a large retrieval doesn't blow up the prompt.
    """
    rows = similar_df.head(CHAT_MAX_CONTEXT_ROWS)
    field_chars = CHAT_FIELD_CHARS_FULL if len(rows) <= 20 else CHAT_FIELD_CHARS_TIGHT

    query_label = drug_name if drug_name else "an unnamed hypothetical product"
    icer_line = (f"Submitted ICER {cost_display}/QALY vs a £{threshold:,}/QALY reference "
                 f"threshold." if icer_provided else
                 "No ICER submitted — this is a precedent/analogue search only.")

    # Decision mix up front so pattern questions can be answered from the
    # whole set without the model having to tally rows itself.
    counts = similar_df["decision_simple"].value_counts()
    mix = ", ".join(f"{k}: {v}" for k, v in counts.items())

    truncated = len(similar_df) - len(rows)
    coverage = (f"Retrieved precedent — all {len(rows)} appraisals in this set:"
                if truncated <= 0 else
                f"Retrieved precedent ({len(rows)} of {len(similar_df)}; "
                f"{truncated} omitted for length — say so if a question needs them):")

    blocks = [
        f"Hypothetical query: {query_label} for {indication}. {icer_line} "
        f"Comparator: {comparator or 'not specified'}.",
        f"Decision mix across the full retrieved set ({len(similar_df)}): {mix}.",
        "",
        coverage,
    ]
    for _, row in rows.iterrows():
        parts = [f"[{row['appraisal_id']}] {row['drug_name']} — {row['indication']} "
                 f"— Decision: {row['decision_simple']} ({row.get('year_label', '')})"]
        for label, col in [
            ("Rejection reasoning", "rejection_reasoning"),
            ("Detail", "detailed_reasoning"),
            ("Restriction", "restriction_note"),
            ("ICER position", "icer_evidence_note"),
            ("Committee comment", "original_nice_comment"),
        ]:
            val = row.get(col)
            if pd.notna(val) and str(val).strip().lower() not in ("", "not specified", "not applicable"):
                parts.append(f"  {label}: {str(val)[:field_chars]}")
        if pd.notna(row.get("icer_lower")):
            parts.append(f"  Reported ICER: {format_historical_icer(row)}")
        blocks.append("\n".join(parts))
    return "\n\n".join(blocks)


def ask_chat(api_key, context, history, question, system_prompt=None):
    """
    One grounded turn. Returns (answer_text, error_message) — exactly one
    is None. Uses the raw HTTP API rather than a client library, since it's
    the only Anthropic call this app makes and keeps the dependency list
    unchanged. system_prompt defaults to the NICE prompt; the G-BA and HAS
    views pass their own.
    """
    messages = list(history) + [{"role": "user", "content": question}]
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": CHAT_MODEL,
                "max_tokens": 2000,
                "system": ((system_prompt or CHAT_SYSTEM_PROMPT)
                           + "\n\n--- Retrieved precedent data ---\n" + context),
                "messages": messages,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return text.strip() or "No response text returned.", None
    except requests.exceptions.HTTPError as e:
        if resp.status_code == 401:
            return None, "API key was rejected — check it's correctly set in Streamlit secrets."
        if resp.status_code == 429:
            return None, "Rate limited — wait a moment and try again."
        return None, f"API error ({resp.status_code})."
    except requests.exceptions.RequestException:
        return None, "Couldn't reach the API — check your connection and try again."


# Reasoning synthesis

RESEARCH_QUESTIONS_BY_THEME = {
    "Comparator did not reflect NHS practice": [
        "Does the comparator reflect current NHS practice?",
        "Would the cost-effectiveness result change against the most relevant NHS comparator?",
    ],

    "Treatment effect waning / durability uncertainty": [
        "How durable is the treatment effect over longer follow-up?",
        "How sensitive are cost-effectiveness results to assumptions about treatment-effect waning?",
    ],

    "Population mismatch with retrieved precedent": [
        "Is the available evidence representative of the target patient population?",
        "Do outcomes differ materially across population size or disease-severity groups?",
    ],

    "Immature survival / follow-up evidence": [
        "How do clinical outcomes change with longer follow-up?",
        "Does additional follow-up reduce uncertainty in survival estimates?",
    ],

    "Insufficient clinical-effectiveness evidence": [
        "What additional clinical evidence is needed to establish comparative effectiveness?",
    ],

    "Indirect treatment comparison uncertainty": [
        "How robust are the results to alternative indirect-comparison methods or assumptions?",
    ],

    "Evidential or modelling uncertainty": [
        "Which model assumptions contribute most to decision uncertainty?",
    ],

    "Utility value uncertainty": [
        "How sensitive are results to alternative health-state utility estimates?",
    ],

    "Long-term extrapolation uncertainty": [
        "How sensitive are results to alternative long-term extrapolation assumptions?",
    ],

    "Survival benefit not established": [
        "Is there sufficient evidence to establish a long-term survival benefit?",
    ],

    "Treatment duration assumptions unsupported": [
        "What treatment duration is supported by the available evidence?",
    ],

    "Stopping rule assumptions unsupported": [
        "How do alternative stopping-rule assumptions affect cost effectiveness?",
    ],

    "Cost-effectiveness exceeded acceptable NHS value": [
        "Which assumptions or cost drivers contribute most to the unfavourable cost-effectiveness result?",
    ],

    "Restricted to a narrower subgroup": [
        "Which patient subgroup is most likely to benefit and be cost effective?",
    ],
}

THEME_TAGS = [
    ("cost effectiveness / value for money", "💰", "Cost-effectiveness exceeded acceptable NHS value"),
    ("appropriate use of nhs resources", "💰", "Cost-effectiveness exceeded acceptable NHS value"),
    ("immature", "⚠️", "Immature survival / follow-up evidence"),
    ("insufficient evidence", "⚠️", "Insufficient clinical-effectiveness evidence"),
    ("no direct evidence", "⚠️", "Insufficient clinical-effectiveness evidence"),
    ("indirect comparison", "⚠️", "Indirect treatment comparison uncertainty"),
    ("indirect treatment comparison", "⚠️", "Indirect treatment comparison uncertainty"),
    ("uncertain", "⚠️", "Evidential or modelling uncertainty"),
    ("utility", "⚠️", "Utility value uncertainty"),
    ("comparator", "⚠️", "Comparator did not reflect NHS practice"),
    ("subgroup", "⚠️", "Restricted to a narrower subgroup"),
    ("extrapolation", "⚠️", "Long-term extrapolation uncertainty"),
    ("survival", "⚠️", "Survival benefit not established"),
    ("treatment duration", "⚠️", "Treatment duration assumptions unsupported"),
    ("stopping rule", "⚠️", "Stopping rule assumptions unsupported"),
    # Waning treatment
    ("duration of treatment effect", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("long-term relative treatment effect", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("duration of gene-therapy benefit", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("durability", "⚠️", "Treatment effect waning / durability uncertainty"),
]

FALLBACK_CONCERN = "Specific concerns not itemised in source text — see full guidance"

def research_questions_from_themes(patterns):
    questions = []

    for theme, _count in patterns:
        questions.extend(RESEARCH_QUESTIONS_BY_THEME.get(theme, []))

    return list(dict.fromkeys(questions))

WANING_KEYWORDS = [
    "duration of treatment effect",
    "long-term relative treatment effect",
    "duration of gene-therapy benefit",
    "durability",
]


def extract_severity(text):
    if not text:
        return None

    text = str(text).lower()

    for severity in [
        "moderately severe",
        "severe",
        "moderate",
        "mild",
    ]:
        if severity in text:
            return severity

    return None

def synthesise_themes(rejected_df, query_profile=None, all_comparables=None, indication=None, max_examples=8):
    """Theme -> (count, supporting appraisal_ids) across a set of appraisals."""
    has_detail = "detailed_reasoning" in rejected_df.columns
    texts_with_ids = []
    for _, row in rejected_df.head(max_examples).iterrows():
        text = (
            row.get("detailed_reasoning")
            if has_detail and pd.notna(row.get("detailed_reasoning"))
            else row.get("rejection_reasoning")
        )
        texts_with_ids.append(
            (str(text).lower() if pd.notna(text) else "", row.get("appraisal_id", "?"))
        )

    total = len(texts_with_ids)
    if total == 0:
        return [], 0, {}

    seen_labels = {}
    theme_sources = {}
    for key, emoji, label in THEME_TAGS:
        matching = [aid for t, aid in texts_with_ids if key in t]
        if not matching:
            continue
        if label not in seen_labels or len(matching) > seen_labels[label][1]:
            seen_labels[label] = (emoji, len(matching))
            theme_sources[label] = matching
        elif label in theme_sources:
            theme_sources[label] = list(dict.fromkeys(theme_sources[label] + matching))
    
        # NEW — structured population mismatch
    if query_profile:
        user_population = query_profile.get("patient_population_size")
        if (user_population and user_population != "Not specified" and "patient_population_size" in rejected_df.columns):
            mismatched_ids = []
            for _, row in rejected_df.head(max_examples).iterrows():
                appraisal_population = row.get("patient_population_size")
                if (pd.notna(appraisal_population) 
                    and str(appraisal_population).strip()
                    and str(appraisal_population).lower() != "not specified"
                    and str(appraisal_population).strip().lower()
                    != str(user_population).strip().lower()):
                    mismatched_ids.append(row.get("appraisal_id", "?"))
            if mismatched_ids:
                label = "Population mismatch with retrieved precedent"
                seen_labels[label] = ("⚠️",len(mismatched_ids))
                theme_sources[label] = mismatched_ids
 # NEW — disease severity mismatch
    if indication and all_comparables is not None:
        user_severity = extract_severity(indication)

        if user_severity:
            severity_mismatches = []

            for _, row in all_comparables.head(max_examples).iterrows():
                appraisal_severity = extract_severity(row.get("indication"))

                if (
                    appraisal_severity
                    and appraisal_severity != user_severity
                ):
                    severity_mismatches.append(
                        row.get("appraisal_id", "?")
                    )

            if severity_mismatches:
                label = "Population mismatch with retrieved precedent"

                existing_sources = theme_sources.get(label, [])

                combined_sources = list(dict.fromkeys(
                    existing_sources + severity_mismatches
                ))

                seen_labels[label] = (
                    "⚠️",
                    len(combined_sources)
                )

                theme_sources[label] = combined_sources


    # NEW — treatment-effect waning across ALL retrieved comparables
    if all_comparables is not None:
        waning_matches = []

        for _, row in all_comparables.iterrows():
            detailed = row.get("detailed_reasoning")
            rejection = row.get("rejection_reasoning")

            text = " ".join([
                str(detailed) if pd.notna(detailed) else "",
                str(rejection) if pd.notna(rejection) else "",
            ]).lower()

            if any(keyword in text for keyword in WANING_KEYWORDS):
                waning_matches.append(
                    row.get("appraisal_id", "?")
                )

        if waning_matches:
            label = "Treatment effect waning / durability uncertainty"

            seen_labels[label] = (
                "⚠️",
                len(waning_matches)
            )

            theme_sources[label] = list(
                dict.fromkeys(waning_matches)
            )
    ranked = sorted(seen_labels.items(), key=lambda x: x[1][1], reverse=True)
    return ranked, total, theme_sources


def structure_reasoning_card(row, has_detail_col):
    """Split one rejection into conclusion / concerns / ICER line."""
    conclusion = None
    if has_detail_col and pd.notna(row.get("primary_reason_category")):
        conclusion = row["primary_reason_category"]

    raw = (
        row.get("detailed_reasoning")
        if has_detail_col and pd.notna(row.get("detailed_reasoning"))
        else row.get("rejection_reasoning")
    )
    raw = str(raw) if pd.notna(raw) else ""
    lower = raw.lower()

    if not conclusion:
        if "appropriate use of nhs resources" in lower or "value for money" in lower:
            conclusion = (
                "Not recommended because the incremental health benefit did not "
                "justify the additional NHS cost"
            )
        elif "insufficient" in lower or "no direct evidence" in lower:
            conclusion = "Not recommended due to insufficient clinical-effectiveness evidence"
        else:
            conclusion = "Not recommended (see full committee guidance for stated reason)"

    concerns = []
    if has_detail_col and pd.notna(row.get("secondary_factors")):
        concerns = [f.strip() for f in str(row["secondary_factors"]).split(";") if f.strip()]
    if not concerns:
        for token, label in [
            ("immature", "Immature clinical/survival evidence"),
            ("uncertain", "Evidential or modelling uncertainty"),
            ("utility", "Utility value uncertainty"),
            ("comparator", "Comparator concerns"),
        ]:
            if token in lower:
                concerns.append(label)
        if not concerns:
            concerns.append(FALLBACK_CONCERN)

    # Prefer the curated evidence note over regex-scraping the prose.
    icer_line = None
    note = row.get("icer_evidence_note")

    if pd.notna(row.get("icer_lower")):
        icer_line = format_historical_icer(row)

        if pd.notna(note) and str(note).strip().lower() not in ("", "not specified"):
            icer_line += f" — {str(note).strip()}"

    elif pd.notna(note) and str(note).strip().lower() not in ("", "not specified"):
        icer_line = str(note).strip()

    elif "no publishable numeric icer" in lower or "no publishable icer" in lower:
        icer_line = "No publishable ICER available"

    elif "£" in raw:
        matches = re.findall(r"£[\d,]+(?:\s*per\s*QALY|/QALY)?", raw)
        icer_line = "; ".join(dict.fromkeys(matches[:3])) if matches else None

    return {
        "conclusion": conclusion,
        "concerns": concerns,
        "icer_line": icer_line or "Not reported in source text",
        "raw": raw,
    }


def build_concern_frequency(rejected_df, has_detail_col, max_rows=15):
    cards = [
        (row, structure_reasoning_card(row, has_detail_col))
        for _, row in rejected_df.head(max_rows).iterrows()
    ]
    counter = Counter()
    for _, card in cards:
        for c in set(card["concerns"]):
            counter[c] += 1
    return cards, counter, len(cards)


def split_shared_unique(card_concerns, counter, sample_size):
    """Split one appraisal's concerns into shared vs unique across the set."""
    shared, unique = [], []
    for c in card_concerns:
        if c == FALLBACK_CONCERN:
            continue
        if counter.get(c, 1) > 1:
            shared.append((c, counter[c]))
        else:
            unique.append(c)
    return shared, unique


# PDF report

def generate_assessment_pdf(
    drug_name, indication, estimated_cost, end_of_life, comparator, threshold,
    appraisal_type, total_similar, recommended_count, optimised_count,
    rejected_count, managed_count, terminated_count, approval_rate,
    similar, patterns, warnings_list, verdict, icer_provided, cost_display, research_questions
):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=1.5 * cm, leftMargin=1.5 * cm,
        topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )

    heading = ParagraphStyle("heading", fontSize=12, spaceAfter=4, spaceBefore=8,
                             fontName="Helvetica-Bold", textColor=colors.HexColor("#2c3e50"))
    body = ParagraphStyle("body", fontSize=9, spaceAfter=3, fontName="Helvetica", leading=12)
    small = ParagraphStyle("small", fontSize=8, spaceAfter=3, fontName="Helvetica",
                           textColor=colors.grey)

    verdict_color = (
        colors.HexColor("#27ae60") if "Likely" in verdict
        else colors.HexColor("#e67e22") if "Borderline" in verdict
        else colors.HexColor("#7f8c8d") if "Precedent" in verdict
        else colors.HexColor("#e74c3c")
    )

    content = []
    pdf_drug_label = drug_name if drug_name else f"Analogue search — {indication}"

    header = Table(
        [[
            Paragraph(f"<b>{pdf_drug_label}</b>", ParagraphStyle(
                "h", fontSize=16, fontName="Helvetica-Bold", textColor=colors.white)),
            Paragraph(
                f"Market Access Intelligence Report<br/><font size=9>{indication}</font>",
                ParagraphStyle("hr", fontSize=11, fontName="Helvetica",
                               textColor=colors.white, alignment=TA_RIGHT)),
        ]],
        colWidths=[9 * cm, 9 * cm],
    )
    header.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#2c3e50")),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    content.append(header)
    content.append(Spacer(1, 0.2 * cm))

    content.append(Paragraph(
        f"Generated: {date.today().strftime('%d %B %Y')}   |   "
        f"Comparator: {comparator or 'Not specified'}   |   "
        f"End of Life: {end_of_life}   |   CONFIDENTIAL", small))
    content.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.2 * cm))

    verdict_text = (
        "RISK SIGNAL: LOW - submitted ICER within reference threshold" if "Likely" in verdict
        else "RISK SIGNAL: MODERATE - submitted ICER exceeds threshold" if "Borderline" in verdict
        else "RISK SIGNAL: HIGH COMMERCIAL/PRICING RISK PATTERN" if "Commercial" in verdict
        else "PRECEDENT REFERENCE ONLY - no ICER submitted" if "Precedent" in verdict
        else "RISK SIGNAL: HIGH - submitted ICER substantially exceeds threshold"
    )
    vt = Table([[Paragraph(verdict_text, ParagraphStyle(
        "vb", fontSize=10, fontName="Helvetica-Bold", textColor=colors.white))]],
        colWidths=[18 * cm])
    vt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), verdict_color),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
    ]))
    content.append(vt)
    content.append(Spacer(1, 0.3 * cm))

    verdict_plain = {
        "High Commercial Risk": "high commercial/pricing risk",
        "Precedent Reference Only": "no ICER submitted — precedent reference only",
        "Likely Recommended": "low risk",
        "Borderline": "moderate risk",
        "Unlikely to be Recommended": "high risk",
    }.get(verdict, verdict.lower())

    content.append(Paragraph("Executive Summary", heading))
    if icer_provided:
        icer_summary = (
            f"The submitted ICER of {cost_display}/QALY sits "
            f"{((estimated_cost / threshold) - 1) * 100:+.0f}% relative to the "
            f"£{threshold:,}/QALY reference threshold, producing an initial risk "
            f"signal of <b>{verdict_plain}</b>."
        )
    else:
        icer_summary = (
            f"No ICER was submitted for this query, so this is a precedent reference "
            f"only (<b>{verdict_plain}</b>) rather than a threshold-based risk signal."
        )
    content.append(Paragraph(
        f"{pdf_drug_label} for {indication} has been benchmarked against {total_similar} NICE "
        f"technology appraisals retrieved by indication keyword match. {icer_summary} "
        f"Within the retrieved set, {approval_rate:.0f}% of appraisals were recommended or "
        f"optimised ({recommended_count} recommended, {optimised_count} optimised, "
        f"{rejected_count} not recommended) — this is descriptive of the retrieved precedent "
        f"only and is not a predicted probability of a NICE decision for this submission.",
        body))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.2 * cm))

    content.append(Paragraph("Economic Profile & Appraisal Landscape", heading))

    econ_data = [
        ["Parameter", "Value"],
        ["Estimated ICER", f"{cost_display}/QALY" if icer_provided else "Not provided"],
        ["WTP Threshold", f"£{threshold:,}/QALY"],
        ["Position vs Threshold",
         f"{((estimated_cost / threshold) - 1) * 100:+.0f}%" if icer_provided else "N/A"],
        ["Comparator", comparator or "Not specified"],
        ["End of Life", end_of_life],
        # Previously hardcoded to "STA" regardless of the user's selection.
        ["Appraisal Type", appraisal_type],
    ]

    def _pct(n):
        return f"{n / total_similar * 100:.0f}%" if total_similar > 0 else "N/A"

    # Terminated is included so the rows reconcile against Total Similar.
    landscape_data = [
        ["Decision", "Count", "%"],
        ["Recommended", str(recommended_count), _pct(recommended_count)],
        ["Optimised", str(optimised_count), _pct(optimised_count)],
        ["Not Recommended", str(rejected_count), _pct(rejected_count)],
        ["Managed Access", str(managed_count), _pct(managed_count)],
        ["Terminated", str(terminated_count), _pct(terminated_count)],
        ["Total Similar", str(total_similar), "100%"],
        ["Recommendation proportion", f"{approval_rate:.0f}%", ""],
    ]

    ts = TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ])

    econ_table = Table(econ_data, colWidths=[4.5 * cm, 4 * cm])
    econ_table.setStyle(ts)
    land_table = Table(landscape_data, colWidths=[4 * cm, 2 * cm, 2 * cm])
    land_table.setStyle(ts)

    two_col = Table([[econ_table, land_table]], colWidths=[9 * cm, 9 * cm])
    two_col.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(two_col)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))

    content.append(Paragraph("Similar NICE Appraisals (Top 10)", heading))
    sim_data = [["Drug", "Decision", "Indication", "Year", "TA ID", "Historical ICER"]]
    for _, row in similar.head(10).iterrows():
        sim_data.append([
            str(row["drug_name"])[:16],
            str(row["decision_simple"]),
            str(row["indication"])[:30],
            str(row.get("year_label", row.get("year", ""))),
            str(row["appraisal_id"]),
            format_historical_icer(row)
            if pd.notna(row.get("icer_lower"))
            else "Not reported",
        ])
    sim_table = Table(
    sim_data,
    colWidths=[
        2.8 * cm,
        2.6 * cm,
        5.2 * cm,
        1.5 * cm,
        1.5 * cm,
        4.4 * cm,
    ])
    sim_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
    ]))
    content.append(sim_table)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))

    content.append(Paragraph("Rejection Risk Analysis & Contextual Considerations", heading))

    if patterns:
        pat_data = [["Rejection Theme", "Freq"]] + [[p, str(c)] for p, c in patterns]
        pat_table = Table(pat_data, colWidths=[6.5 * cm, 1.5 * cm])
        pat_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#c0392b")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.HexColor("#fdf2f2"), colors.white]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ]))
    else:
        pat_table = Paragraph("No common rejection patterns identified.", body)

    warn_rows = [[Paragraph(f"- {w}", small)] for w in warnings_list] or [
        [Paragraph("No major contextual concerns identified.", small)]
    ]
    warn_table = Table(warn_rows, colWidths=[9 * cm])
    warn_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef9e7")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#f39c12")),
    ]))

    two_col2 = Table([[pat_table, warn_table]], colWidths=[9 * cm, 9 * cm])
    two_col2.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(two_col2)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))
    content.append(Paragraph("Research Questions", heading))
    if research_questions:
        question_rows = [
            [Paragraph(f"{i + 1}. {question}", body)]
            for i, question in enumerate(research_questions)
        ]
    else:
        question_rows = [[
            Paragraph(
                "No specific research questions were generated because no matching "
                "risk themes were identified in the retrieved appraisal set.",
                body
            )
        ]]
    question_table = Table(
        question_rows,
        colWidths=[18 * cm]
    )
    question_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eaf4fb")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#2980b9")),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#d6eaf8")),
    ]))
    content.append(question_table)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.1 * cm))
    content.append(Paragraph(
        "Disclaimer: This report was generated automatically based on historical NICE appraisal "
        "data. It is intended as a preliminary intelligence tool only. Further economic "
        "modelling and expert review is strongly recommended before drawing conclusions or "
        f"making submission decisions. {NOT_AFFILIATED} "
        f"Generated by {PRODUCT_NAME} | "
        f"{date.today().strftime('%d %B %Y')}", small))

    doc.build(content)
    buffer.seek(0)
    return buffer


# ═════════════════════════════════════════════════════════════════════════════
# Multi-agency support — G-BA (Germany) and HAS (France)
#
# G-BA and HAS don't answer NICE's question. The G-BA rates added clinical
# benefit against a comparator it sets itself (AMNOG); HAS rates clinical
# benefit (SMR/ASMR) and decides early access. Neither produces an ICER in
# these records, so their views are built around their own outcome scales
# rather than squeezed into the NICE ICER-vs-threshold frame. Everything below
# is driven by AGENCY_CONFIG, so loading more rows into the G-BA_Recent /
# HAS_Recent sheets needs no code changes.
# ═════════════════════════════════════════════════════════════════════════════

AGENCY_LABELS = {
    "NICE": "🇬🇧 NICE — England",
    "G-BA": "🇩🇪 G-BA — Germany",
    "HAS": "🇫🇷 HAS — France",
}
AGENCY_FLAGS = {"NICE": "🇬🇧", "G-BA": "🇩🇪", "HAS": "🇫🇷"}
AGENCY_SORT = {"NICE": 0, "G-BA": 1, "HAS": 2}
SMALL_AGENCY_SET = 20       # below this, a view carries an "illustrative only" note
SYNTHESIS_MAX_ITEMS = 15    # per evidence-synthesis block before "narrow the selection"
DOC_INDEX_COLUMNS = ["Institution", "Appraisal_ID", "Document_Type",
                     "Document_Title", "Date", "Source_URL", "Notes"]


@st.cache_data
def load_agency_sheet(sheet_name, version):
    """Raw rows for a non-NICE agency. A missing sheet yields an empty frame, so
    an older workbook still opens — the NICE view never depends on these."""
    try:
        return _read_sheet(version, sheet_name)
    except Exception:
        return pd.DataFrame()


@st.cache_data(show_spinner=False)
def load_repaired_costs(version):
    """GBA_Treatment_Costs with gba_cost_fix applied. The workbook keeps the
    parser's own output; the repair runs here because the deployed app reads
    the workbook, not the repaired parquet copy, after a fresh clone."""
    costs = load_agency_sheet("GBA_Treatment_Costs", version)
    if gba_cost_fix is None or costs is None or not len(costs):
        return costs
    try:
        return gba_cost_fix.ensure_fixed(costs, load_agency_sheet("G-BA_Recent", version))
    except Exception:
        return costs


@st.cache_data
def load_has_endpoints(version):
    """Extracted HAS clinical endpoints. Absent file yields an empty frame."""
    fast = os.path.join(PARQUET_DIR, "has_endpoints.parquet")
    if _parquet_manifest() and os.path.exists(fast):
        try:
            return pd.read_parquet(fast)
        except Exception:
            pass
    try:
        return hep.read_endpoints("has_endpoints_full.json")
    except Exception:
        return pd.DataFrame()


@st.cache_data
def load_has_endpoint_quotes(version):
    """Source sentences located in the avis for each extracted endpoint."""
    try:
        return hep.read_quotes("has_endpoint_quotes.json")
    except Exception:
        return {}


@st.cache_data
def load_has_endpoint_links(version):
    """Appraisal_ID -> official source PDF, for the #page= citation links."""
    try:
        return hep.read_links(load_agency_sheet("Appraisal_Documents", version))
    except Exception:
        return {}


@st.cache_data
def load_document_index(version):
    """Appraisal_Documents: one row per official source document, all agencies."""
    try:
        docs = _read_sheet(version, "Appraisal_Documents")
    except Exception:
        return pd.DataFrame(columns=DOC_INDEX_COLUMNS)
    for col in ("Institution", "Appraisal_ID"):
        docs[col] = docs[col].astype(str).str.strip()
    return docs


# ── Text helpers ─────────────────────────────────────────────────────────────

_PLACEHOLDER_VALUES = {"", "nan", "none", "n/a", "na", "-", "—", "not specified", "not reported",
                       "sans objet", "non applicable", "non évalué", "non evalue"}
# Notes that are useful on one record but say nothing across a set — English and
# French forms, since HAS rows may be entered either way.
_NOTE_PREFIXES = ("not applicable", "not assessed", "not reported", "not recorded",
                  "non applicable", "non évalué", "non evalue", "non renseigné",
                  "non renseigne", "non disponible", "sans objet", "n/a")


def _text(value):
    """Stripped string, or None for blank / NaN / bare placeholder values."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    s = str(value).strip()
    return None if s.lower() in _PLACEHOLDER_VALUES else s


def _substantive(value):
    """Like _text, but also drops 'Not applicable — …' / 'Not assessed …' notes.
    Those are worth showing on a single record but are noise in a cross-set
    synthesis ('Comparator: not applicable' three times says nothing)."""
    s = _text(value)
    if s and s.lower().startswith(_NOTE_PREFIXES):
        return None
    return s


def _shorten(text, limit):
    s = str(text)
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + "…"


def _md_safe(text):
    """Stop '$' in source text being rendered as LaTeX by st.markdown."""
    return str(text).replace("$", "\\$")


def _md_link(label, url):
    """Markdown link that survives brackets in the label and parentheses in the URL."""
    label = str(label).replace("[", "(").replace("]", ")")
    url = str(url).strip().replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"[{label}]({url})"


def _parse_date(value):
    """
    One workbook date → Timestamp (NaT if unreadable).

    ISO text ('2026-09-03') is read as ISO; anything else day-first, because
    G-BA and HAS dates are European — '03.09.2026' and '03/09/2026' are 3
    September, not 9 March. Real Excel dates pass straight through, and bare
    Excel serial numbers (46268) are converted rather than read as 1970.

    Some cells hold a short history of dates rather than one (e.g. a G-BA
    procedure's original resolution and a later amendment, joined by blank
    lines: '2017-03-16\\n\\n2016-09-15'). Handing that whole blob to the
    parser lets it misread the leftover text as a time/timezone fragment
    (observed: '2017-03-16 20:16:00-15:00', a tz-aware artifact that then
    crashes the column cast against its naive neighbours) — so only the
    first date in the cell is parsed, on the assumption it's the current
    one. The tz strip below is a second safety net for any other cell that
    parses to something tz-aware despite that.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return pd.NaT
    if isinstance(value, (pd.Timestamp, datetime)):
        result = pd.Timestamp(value)
        return result.tz_localize(None) if result.tzinfo is not None else result
    if isinstance(value, (int, float)):
        if 20000 <= value <= 80000:
            return pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(value))
        return pd.NaT
    s = str(value).strip()
    if not s or s.lower() in _PLACEHOLDER_VALUES:
        return pd.NaT
    first = re.split(r"[\n;]+", s, maxsplit=1)[0].strip()
    if first:
        s = first
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if re.match(r"^\d{4}-\d{1,2}-\d{1,2}(?:[ T]|$)", s):
            result = pd.to_datetime(s[:10], format="%Y-%m-%d", errors="coerce")
        else:
            result = pd.to_datetime(s, dayfirst=True, errors="coerce")
    if isinstance(result, pd.Timestamp) and result.tzinfo is not None:
        result = result.tz_localize(None)
    return result


def _to_datetime(series):
    return pd.Series([_parse_date(v) for v in series], index=series.index,
                     dtype="datetime64[ns]")


def _date_span(dates):
    d = dates.dropna()
    if d.empty:
        return "decision dates not recorded"
    lo, hi = d.min(), d.max()
    if (lo.year, lo.month) == (hi.year, hi.month):
        return f"{lo:%B %Y}"
    if lo.year == hi.year:
        return f"{lo:%b}–{hi:%b %Y}"
    return f"{lo:%b %Y}–{hi:%b %Y}"


def _decision_text(row):
    return " ".join(
        _text(row.get(c)) or "" for c in ("decision_simple", "decision_raw")
    ).lower()


# ── G-BA outcome scale ───────────────────────────────────────────────────────

GBA_DEEMED = "Added benefit deemed proven"
GBA_NOT_EXTRACTED = "Concluded — outcome not extracted"
GBA_OUTCOME_ORDER = [
    "Major added benefit",
    "Considerable added benefit",
    "Minor added benefit",
    "Non-quantifiable added benefit",
    GBA_DEEMED,
    "Mixed by subgroup",
    "No added benefit proven",
    "Lesser benefit",
    "In progress",
    "Discontinued",
    "Exempted from assessment",
    GBA_NOT_EXTRACTED,
    "Unclassified",
]
GBA_POSITIVE = {
    "Major added benefit", "Considerable added benefit",
    "Minor added benefit", "Non-quantifiable added benefit",
}
# Procedures that haven't produced an extent rating, named for what they are
# instead of all landing in 'Unclassified'. Keys are the G-BA's own
# procedure_status wording (Verfahrensstand), lower-cased.
GBA_STATUS_OUTCOMES = {
    "verfahren begonnen": "In progress",
    "beschlussfassung wird vorbereitet": "In progress",
    "stellungnahmeverfahren eröffnet": "In progress",
    "verfahrensstart verschoben": "In progress",
    "verfahren ausgesetzt": "In progress",
    "verfahren eingestellt": "Discontinued",
    "wurde freigestellt": "Exempted from assessment",
}
GBA_NO_RATING = set(GBA_STATUS_OUTCOMES.values()) | {GBA_NOT_EXTRACTED, "Unclassified"}
# Reserve antibiotics (§35a(1c) SGB V): the added benefit is deemed proven by law
# and no extent is rated.
_GBA_DEEMED_PATTERN = r"gilt als belegt|deemed (?:established|proven)"
GBA_MD_COLORS = {
    "Major added benefit": "green", "Considerable added benefit": "green",
    "Minor added benefit": "green", "Non-quantifiable added benefit": "blue",
    GBA_DEEMED: "green", "Mixed by subgroup": "orange", "No added benefit proven": "red",
    "Lesser benefit": "red",
}


_GBA_EXTENT_PATTERNS = [
    # Whole-word patterns, so 'majority' never reads as 'major'. English as the
    # workbook records it, plus the German forms used in the resolutions.
    ("Lesser benefit", r"\bless(?:er)? benefit\b|\bgeringere[nr]? nutzen\b"),
    ("No added benefit proven",
     r"\bno (?:added|additional) benefit\b|\bnot proven\b|\bnicht belegt\b"
     r"|\bkein zusatznutzen\b"),
    ("Major added benefit", r"\bmajor\b|\berheblich(?:e[nrs]?)?\b"),
    ("Considerable added benefit", r"\bconsiderable\b|\bbeträchtlich(?:e[nrs]?)?\b"),
    ("Non-quantifiable added benefit",
     r"\bnon-quantifiable\b|\bnot quantifiable\b|\bnicht quantifizierbar(?:e[nrs]?)?\b"),
    ("Minor added benefit", r"\bminor\b|\bgering(?:e[nrs]?)?\b"),
]
_GBA_CERTAINTY_PATTERNS = [
    ("Proof", r"\bproof\b|\bbeleg für\b"),
    ("Indication", r"\bindication (?:of|for)\b|\bindication\s*[,)]|:\s*indication\b|\bhinweis\b"),
    ("Hint", r"\bhint\b|\banhaltspunkt\b"),
]


def _clauses(value):
    """Split free text into clauses — one per subgroup finding, usually."""
    s = _text(value)
    if not s:
        return []
    return [c.strip().lower() for c in re.split(r"[;\n|]|(?<=[A-Za-z0-9)])\.\s+", s)
            if c.strip()]


def _extents_in(value):
    found = []
    for clause in _clauses(value):
        for extent, pattern in _GBA_EXTENT_PATTERNS:
            if re.search(pattern, clause) and extent not in found:
                found.append(extent)
    return found


def _gba_extents(row):
    """(extents named in the curated decision fields, extents in the added-benefit text)."""
    decision = []
    for col in ("decision_simple", "decision_raw"):
        for extent in _extents_in(row.get(col)):
            if extent not in decision:
                decision.append(extent)
    return decision, _extents_in(row.get("added_benefit_assessment"))


def gba_outcome(row):
    """
    Bucket a G-BA resolution onto the AMNOG extent-of-added-benefit scale.

    decision_simple is curated free text ('Added benefit: hint,
    non-quantifiable', 'Mixed: no added benefit for most groups; one subgroup
    has a hint'). That reads well but would give every new phrasing its own
    metric card, so each clause is matched against the six statutory extents.
    A resolution naming different extents for different subgroups — or saying
    'mixed' outright — is 'Mixed by subgroup', whether or not the word appears.
    The curated decision fields are preferred; the longer added-benefit text is
    only used when they name no extent. The recorded wording is always shown
    alongside, so the bucketing never hides anything.
    """
    decision, detail = _gba_extents(row)
    extents = decision or detail
    mixed = re.search(r"\bmixed\b|\bby subgroup\b|\bdiffers? by\b", _decision_text(row))
    if mixed or len(extents) > 1:
        return "Mixed by subgroup"
    return extents[0] if extents else "Unclassified"


def gba_certainty(row):
    """
    Certainty of evidence behind a rating: proof / indication / hint.

    Read from the clauses that actually carry a rating (decision fields first),
    so 'indication' in its therapeutic sense elsewhere in the text is never
    taken for the AMNOG certainty level. None where no benefit was found.
    """
    if row.get("outcome") in {"No added benefit proven", GBA_DEEMED} | GBA_NO_RATING:
        return None
    rated = GBA_POSITIVE | {"Lesser benefit"}
    decision_clauses = (_clauses(row.get("decision_simple"))
                        + _clauses(row.get("decision_raw")))
    detail_clauses = _clauses(row.get("added_benefit_assessment"))

    def first_certainty(clauses, rated_only):
        for clause in clauses:
            if rated_only and not any(
                    re.search(p, clause) for e, p in _GBA_EXTENT_PATTERNS if e in rated):
                continue
            for level, pattern in _GBA_CERTAINTY_PATTERNS:
                if re.search(pattern, clause):
                    return level
        return None

    return (first_certainty(decision_clauses, True)
            or first_certainty(detail_clauses, True)
            or first_certainty(decision_clauses, False))


def gba_favourable(row):
    """
    True where at least one patient subgroup received an added benefit; False
    where every named rating is 'no added benefit' or 'lesser benefit'; None
    where nothing is named.

    For single-outcome rows only the curated decision fields count, so a
    manufacturer's claim quoted in the longer text can't flip the result. Mixed
    rows also read the added-benefit text, which is where the subgroup ratings
    are usually spelled out.
    """
    decision, detail = _gba_extents(row)
    mixed = row.get("outcome") == "Mixed by subgroup"
    named = set(decision)
    if mixed or not named:
        named |= set(detail)
    if named & GBA_POSITIVE:
        return True
    # 'One subgroup has a hint' names a certainty level but not its extent — it
    # could be a hint of benefit or of lesser benefit, so leave it undetermined.
    if mixed and "Lesser benefit" not in named and any(
            re.search(pattern, clause)
            for clause in _clauses(row.get("decision_simple")) + _clauses(row.get("decision_raw"))
            for _, pattern in _GBA_CERTAINTY_PATTERNS):
        return None
    return False if named else None


def gba_outcome_with_status(row):
    """
    gba_outcome, plus a name for every procedure that has no extent rating.

    On the full catalogue about one assessment in five had no rating, and
    reading them all as 'Unclassified' made them look like a data problem.
    Most are simply not rated (yet): the procedure is still running, was
    discontinued or exempted, or it's a reserve antibiotic whose added
    benefit is deemed proven by law. What's left is a concluded procedure
    whose resolution isn't in the extract, and it's labelled as that.
    """
    outcome = gba_outcome(row)
    if outcome != "Unclassified":
        return outcome
    text = f"{_decision_text(row)} {_text(row.get('added_benefit_assessment')) or ''}"
    if re.search(_GBA_DEEMED_PATTERN, text, re.IGNORECASE):
        return GBA_DEEMED
    status = (_text(row.get("procedure_status")) or "").lower()
    if status in GBA_STATUS_OUTCOMES:
        return GBA_STATUS_OUTCOMES[status]
    if status == "verfahren abgeschlossen":
        return GBA_NOT_EXTRACTED
    return "Unclassified"


def gba_favourable_with_status(row):
    if row.get("outcome") == GBA_DEEMED:
        return True
    if row.get("outcome") in GBA_NO_RATING:
        return None
    return gba_favourable(row)


def gba_subtitle(frame):
    return f"{len(frame):,} AMNOG early benefit assessments (§35a SGB V)"


def gba_headlines(frame):
    rated = frame[~frame["outcome"].isin(GBA_NO_RATING)]
    n = len(rated)
    positive = int(rated["favourable"].eq(True).sum())
    none_proven = int(rated["favourable"].eq(False).sum())
    pct = (lambda k: f" ({k / n * 100:.0f}%)" if n else "")
    return [
        ("Added benefit in ≥1 subgroup", f"{positive:,}/{n:,}{pct(positive)}",
         "Of the assessments with a rating: major, considerable, minor or non-quantifiable "
         "added benefit, benefit deemed proven, plus mixed resolutions where at least one "
         "subgroup received a positive rating. Procedures still in progress, discontinued, "
         "exempted or without an extracted outcome are left out of the count. Not equivalent "
         "to NICE's recommendation proportion: a medicine without added benefit is still "
         "reimbursed in Germany; the rating shapes its negotiated price."),
        ("No added benefit proven", f"{none_proven:,}/{n:,}{pct(none_proven)}",
         "Of the assessments with a rating: no added benefit proven for any subgroup, or a "
         "lesser benefit — including mixed resolutions where every subgroup's rating was "
         "negative. Mixed resolutions naming only a certainty level, not an extent, are in "
         "neither count."),
    ]


# ── HAS outcome scale ────────────────────────────────────────────────────────

HAS_NO_RATING = "No SMR/ASMR recorded"
HAS_OUTCOME_ORDER = [
    "Early access granted",
    "Early access renewed",
    "Early access refused",
    "Early access — other",
    "ASMR I", "ASMR II", "ASMR III", "ASMR IV", "ASMR V",
    "SMR sufficient, no ASMR recorded",
    "SMR mixed by population",
    "SMR insufficient",
    HAS_NO_RATING,
]
HAS_MD_COLORS = {
    "Early access granted": "green", "Early access renewed": "blue",
    "Early access refused": "red", "ASMR I": "green", "ASMR II": "green",
    "ASMR III": "green", "ASMR IV": "green", "ASMR V": "gray",
    "SMR sufficient, no ASMR recorded": "violet", "SMR mixed by population": "orange",
    "SMR insufficient": "red",
}
SMR_ORDER = ["Important", "Moderate", "Low", "Mixed", "Insufficient"]
_SMR_PATTERNS = [
    ("Insufficient", r"insuffis|insuffic"),
    ("Important", r"\bimportant\b"),
    ("Moderate", r"\bmodér|\bmoder"),
    ("Low", r"\bfaible\b|\blow\b"),
]
_ASMR_ORDER = ["I", "II", "III", "IV", "V"]
_HAS_EA_NEGATIVE = (r"\brefus|\bnot renewed\b|\bnon[- ]?renouvel|\bnot granted\b"
                    r"|\bdéfavorable\b|\bdefavorable\b|\bunfavou?rable\b|\brejected\b")


def has_is_early_access(row):
    """Decided by assessment_type where it's filled in — a Transparency Committee
    opinion that merely mentions a past early-access period is still an opinion.
    Falls back to the decision wording only when the type is blank."""
    source = _text(row.get("assessment_type")) or _decision_text(row)
    t = source.lower()
    return any(k in t for k in ("early access", "early-access", "accès précoce", "acces precoce"))


def asmr_level(value):
    """'ASMR IV (mineure)' → 'IV'. Where different populations got different
    levels, the best one (the headline counts 'improvement for ≥1 population').
    None where not assessed, not applicable or unparseable."""
    s = _substantive(value)
    if not s:
        return None
    levels = re.findall(r"\b(IV|V|I{1,3})\b", s.upper())
    return min(levels, key=_ASMR_ORDER.index) if levels else None


def smr_level(value):
    """'SMR important' / 'modéré' / 'insuffisant' → a fixed English label;
    'Mixed' where populations differ; None for anything unreadable, so a note
    like 'Non évalué — accès précoce' is never counted as a rating."""
    s = _substantive(value)
    if not s:
        return None
    t = s.lower()
    levels = [label for label, pattern in _SMR_PATTERNS if re.search(pattern, t)]
    if not levels:
        return None
    return levels[0] if len(levels) == 1 else "Mixed"


def has_outcome(row):
    """
    Early-access decisions → granted / renewed / refused; reimbursement opinions
    → ASMR level, 'SMR insufficient', or an SMR-only bucket. Negative wording is
    tested first: 'not renewed' contains 'renewed' and 'défavorable' contains
    'favorable'. Anything unreadable is 'Unclassified' (the recorded wording is
    still shown), rather than every new phrasing becoming its own category.
    """
    t = _decision_text(row)
    if has_is_early_access(row):
        if re.search(_HAS_EA_NEGATIVE, t):
            return "Early access refused"
        if re.search(r"\brenew|\brenouvel", t):
            return "Early access renewed"
        if re.search(r"\bgrant|\bauthori[sz]|\boctro[iy]|\baccord[ée]e?\b|\bfavou?rable\b", t):
            return "Early access granted"
        return "Early access — other"
    smr = smr_level(row.get("SMR_rating"))
    if smr == "Insufficient":
        return "SMR insufficient"
    level = asmr_level(row.get("ASMR_rating"))
    if level:
        return f"ASMR {level}"
    if smr == "Mixed":
        return "SMR mixed by population"
    if smr:
        return "SMR sufficient, no ASMR recorded"
    return "Unclassified"


def has_outcome_labelled(row):
    """has_outcome, with 'Unclassified' named for what it is on the real
    catalogue: mostly renewals, label changes and delistings that carry no
    SMR/ASMR rating in the source metadata."""
    outcome = has_outcome(row)
    return HAS_NO_RATING if outcome == "Unclassified" else outcome


def has_favourable(row):
    """ASMR V (no improvement) is neutral, not a refusal: the medicine can still
    be reimbursed, it just gains no price premium."""
    outcome = row.get("outcome")
    if outcome in ("Early access granted", "Early access renewed",
                   "ASMR I", "ASMR II", "ASMR III", "ASMR IV"):
        return True
    if outcome in ("Early access refused", "SMR insufficient"):
        return False
    # No SMR/ASMR in the metadata, but the opinion itself was against listing.
    if outcome == HAS_NO_RATING and re.search(
            r"\bunfavou?rable\b|\bd[ée]favorable\b", _decision_text(row)):
        return False
    return None


def has_ratings_text(row):
    smr, asmr = _substantive(row.get("SMR_rating")), _substantive(row.get("ASMR_rating"))
    parts = ([f"SMR: {smr}"] if smr else []) + ([f"ASMR: {asmr}"] if asmr else [])
    return " · ".join(parts) or None


def has_subtitle(frame):
    early = int(frame["_early_access"].sum())
    other = len(frame) - early
    parts = ([f"{early} early access"] if early else []) + (
        [f"{other} Transparency Committee / CEESP"] if other else [])
    return f"{len(frame):,} HAS decisions ({', '.join(parts)})"


def has_headlines(frame):
    out = []
    early = frame[frame["_early_access"]]
    if len(early):
        ok = int(early["outcome"].isin(["Early access granted", "Early access renewed"]).sum())
        out.append(("Early access granted", f"{ok:,}/{len(early):,}",
                    "Early-access decisions in this selection that granted access, including "
                    "renewals of an earlier authorisation."))
    asmr = frame[frame["_asmr"].notna()]
    if len(asmr):
        ok = int(asmr["_asmr"].isin(["I", "II", "III", "IV"]).sum())
        out.append(("ASMR I–IV", f"{ok:,}/{len(asmr):,}",
                    "Reimbursement opinions recognising some improvement in clinical benefit "
                    "(ASMR V = none)."))
    smr = frame[frame["_smr"].notna()]
    if len(smr):
        ok = int((smr["_smr"] != "Insufficient").sum())
        out.append(("Sufficient SMR", f"{ok:,}/{len(smr):,}",
                    "Opinions rating the actual clinical benefit sufficient for reimbursement "
                    "in at least one population."))
    return out


# ── Outcome families (charts) ────────────────────────────────────────────────
# Each agency's full outcome scale has 12–13 classes — past the ~7 at which
# colour can carry meaning, so the full scale is shown as a table and the
# charts group it into a few families. Colours are validated for colour-vision
# separation against Streamlit's own light (#ffffff) and dark (#0e1117)
# backgrounds, with a separate dark-mode step for each hue; 'no rating' is a
# recessive grey rather than a hue.

OUTCOME_FAMILIES = {
    "G-BA": [
        ("Added benefit", GBA_POSITIVE | {GBA_DEEMED}),
        ("Mixed by subgroup", {"Mixed by subgroup"}),
        ("No added benefit", {"No added benefit proven", "Lesser benefit"}),
    ],
    "HAS": [
        ("Improvement (ASMR I–IV)", {"ASMR I", "ASMR II", "ASMR III", "ASMR IV"}),
        ("No improvement (ASMR V)", {"ASMR V"}),
        ("SMR only, no ASMR", {"SMR sufficient, no ASMR recorded", "SMR mixed by population"}),
        ("SMR insufficient", {"SMR insufficient"}),
        ("Early access", {"Early access granted", "Early access renewed", "Early access refused",
                          "Early access — other"}),
    ],
}
FAMILY_NO_RATING = {"G-BA": "No rating (yet)", "HAS": "No rating recorded"}
FAMILY_COLORS = {
    "light": {
        "Added benefit": "#008300", "Mixed by subgroup": "#2a78d6", "No added benefit": "#e34948",
        "Improvement (ASMR I–IV)": "#008300", "No improvement (ASMR V)": "#e87ba4",
        "SMR only, no ASMR": "#4a3aa7", "SMR insufficient": "#e34948", "Early access": "#2a78d6",
        "No rating (yet)": "#a8a7a1", "No rating recorded": "#a8a7a1",
    },
    "dark": {
        "Added benefit": "#008300", "Mixed by subgroup": "#3987e5", "No added benefit": "#e66767",
        "Improvement (ASMR I–IV)": "#008300", "No improvement (ASMR V)": "#d55181",
        "SMR only, no ASMR": "#9085e9", "SMR insufficient": "#e66767", "Early access": "#3987e5",
        "No rating (yet)": "#62615c", "No rating recorded": "#62615c",
    },
}
# ASMR I–IV is an ordered scale: one green ramp, strongest step = ASMR I.
ASMR_RAMP = {"light": ["#0f5a1f", "#1d7a2e", "#2f9a42", "#5cbf6a"],
             "dark": ["#a3e0ab", "#74cc80", "#4cb45c", "#2f9a42"]}
SINGLE_SERIES = {"light": "#2a78d6", "dark": "#3987e5"}
NEUTRAL_GREY = {"light": "#a8a7a1", "dark": "#62615c"}


def family_order(agency):
    return [name for name, _ in OUTCOME_FAMILIES[agency]] + [FAMILY_NO_RATING[agency]]


def outcome_family(agency, outcome):
    for name, members in OUTCOME_FAMILIES[agency]:
        if outcome in members:
            return name
    return FAMILY_NO_RATING[agency]


def _theme_mode():
    """'dark' or 'light' — the viewer's current Streamlit theme."""
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


# ── Harmonised therapy areas ─────────────────────────────────────────────────
# One English vocabulary for all three bodies, close to NICE's own, so a
# checklist tick means the same thing on every page. G-BA files each
# assessment under a German Therapiegebiet; HAS under one or more French
# 'System/Specific' pairs, with cancers filed inside their body system (breast
# cancer under 'Sein') — so any HAS pair naming a cancer is read as Oncology
# first. HAS rows with no category (mostly pre-2011) fall back to the ATC code.

AREA_ORDER = [
    "Oncology", "Haematology", "Immunology / Inflammatory", "Infectious disease",
    "Endocrine / Metabolic", "Neurology", "Mental health", "Cardiovascular", "Respiratory",
    "Gastroenterology / Hepatology", "Renal / Urology", "Musculoskeletal", "Dermatology",
    "Ophthalmology", "Reproductive & sexual health", "Pain & inflammation",
    "Rare / Genetic diseases", "Other", "Not classified",
]
_FOLD_TABLE = str.maketrans({
    "à": "a", "á": "a", "â": "a", "ä": "a", "ã": "a", "å": "a", "ç": "c", "è": "e", "é": "e",
    "ê": "e", "ë": "e", "ì": "i", "í": "i", "î": "i", "ï": "i", "ñ": "n", "ò": "o", "ó": "o",
    "ô": "o", "ö": "o", "õ": "o", "ù": "u", "ú": "u", "û": "u", "ü": "u", "ý": "y", "ÿ": "y",
    "œ": "oe", "æ": "ae", "ß": "ss", "’": "'", "‘": "'", "´": "'", "β": "beta", "–": "-",
    "—": "-", " ": " ",
})


def _fold(value):
    """Lower-case, accent-free text, so 'Myélome', 'myelome' and 'MYÉLOME' match."""
    s = _text(value)
    return s.lower().translate(_FOLD_TABLE) if s else ""


def _fold_series(series, limit=None):
    s = series.map(_text).fillna("")
    if limit:
        s = s.str.slice(0, limit)
    return s.str.lower().str.translate(_FOLD_TABLE)


_GBA_AREA_EN = {
    "onkologische erkrankungen": "Oncology",
    "stoffwechselkrankheiten": "Endocrine / Metabolic",
    "infektionskrankheiten": "Infectious disease",
    "krankheiten des nervensystems": "Neurology",
    "krankheiten des blutes und der blutbildenden organe": "Haematology",
    "hauterkrankungen": "Dermatology",
    "krankheiten des muskel-skelett-systems": "Musculoskeletal",
    "krankheiten des atmungssystems": "Respiratory",
    "krankheiten des verdauungssystems": "Gastroenterology / Hepatology",
    "herz-kreislauf-erkrankungen": "Cardiovascular",
    "augenerkrankungen": "Ophthalmology",
    "krankheiten des urogenitalsystems": "Renal / Urology",
    "psychische erkrankungen": "Mental health",
    "koloniestimulierende faktoren": "Haematology",
    "sonstiges": "Other",
}
_HAS_SYSTEM_EN = {
    "douleur - inflammation": "Pain & inflammation",
    "peau et tissu conjonctif": "Dermatology",
    "appareil digestif": "Gastroenterology / Hepatology",
    "maladies genetiques, rares, congenitales": "Rare / Genetic diseases",
    "infections": "Infectious disease",
    "appareil respiratoire": "Respiratory",
    "sang et lymphe": "Haematology",
    "metabolisme et systeme endocrinien": "Endocrine / Metabolic",
    "appareil genital": "Reproductive & sexual health",
    "grossesse et reproduction": "Reproductive & sexual health",
    "sein": "Reproductive & sexual health",
    "appareil locomoteur": "Musculoskeletal",
    "systeme immunitaire": "Immunology / Inflammatory",
    "coeur": "Cardiovascular",
    "vaisseaux sanguins": "Cardiovascular",
    "oeil": "Ophthalmology",
    "troubles mentaux et comportementaux": "Mental health",
    "systeme nerveux": "Neurology",
    "systeme urinaire": "Renal / Urology",
    "cancers - divers": "Oncology",
    "bouche et dents": "Other",
    "iatrogenie - intoxications": "Other",
    "orl": "Other",
    "handicap": "Other",
}
# English labels already in the workbook (early tester rows), by first word.
_ENGLISH_AREA_EN = {
    "oncology": "Oncology", "cancer": "Oncology", "haematology": "Haematology",
    "hematology": "Haematology", "immunology": "Immunology / Inflammatory",
    "infectious": "Infectious disease", "endocrine": "Endocrine / Metabolic",
    "metabolic": "Endocrine / Metabolic", "neurology": "Neurology", "mental": "Mental health",
    "cardiovascular": "Cardiovascular", "respiratory": "Respiratory",
    "gastroenterology": "Gastroenterology / Hepatology", "renal": "Renal / Urology",
    "musculoskeletal": "Musculoskeletal", "dermatology": "Dermatology",
    "ophthalmology": "Ophthalmology", "rare": "Rare / Genetic diseases",
}
# First matching ATC prefix wins, so the specific groups come before their letter.
_ATC_AREA_RULES = [
    ("L01", "Oncology"), ("L02", "Oncology"), ("L03", "Immunology / Inflammatory"),
    ("L04", "Immunology / Inflammatory"), ("A10", "Endocrine / Metabolic"),
    ("A11", "Endocrine / Metabolic"), ("A12", "Endocrine / Metabolic"),
    ("A16", "Rare / Genetic diseases"), ("A", "Gastroenterology / Hepatology"),
    ("B05", "Other"), ("B", "Haematology"), ("C", "Cardiovascular"), ("D", "Dermatology"),
    ("G04", "Renal / Urology"), ("G", "Reproductive & sexual health"),
    ("H", "Endocrine / Metabolic"), ("J", "Infectious disease"), ("P", "Infectious disease"),
    ("M", "Musculoskeletal"), ("N01", "Pain & inflammation"), ("N02", "Pain & inflammation"),
    ("N05", "Mental health"), ("N06", "Mental health"), ("N07B", "Mental health"),
    ("N", "Neurology"), ("R", "Respiratory"), ("S01", "Ophthalmology"), ("S", "Other"),
    ("V", "Other"),
]
_ATC_CODE = re.compile(r"\b([A-Z]\d{2}[A-Z]{0,2}\d{0,2})\b")


def _english_area(text):
    first = re.split(r"[\s/,(]+", _fold(text), maxsplit=1)[0]
    return _ENGLISH_AREA_EN.get(first)


def therapy_areas(agency, raw_area, atc=None):
    """
    (primary area, every area) in the shared English vocabulary.

    G-BA: the trailing parenthetical Therapiegebiet — 'Melanom (onkologische
    Erkrankungen)' → Oncology. HAS: each 'System/Specific' pair, with any pair
    that names a cancer read as Oncology; Oncology is the primary area whenever
    it's among them. No category at all → the ATC code, if any.
    """
    text = _text(raw_area)
    areas = []
    if text and agency == "G-BA":
        m = re.search(r"\(([^()]+)\)\s*$", text)
        group = _fold(m.group(1)) if m else _fold(text)
        area = _GBA_AREA_EN.get(group) or _english_area(text)
        areas.append(area or "Other")
    elif text and agency == "HAS":
        for pair in text.split(";"):
            folded = _fold(pair).strip()
            if not folded:
                continue
            system = folded.split("/")[0].strip()
            if "cancer" in folded:
                area = "Oncology"
            else:
                area = _HAS_SYSTEM_EN.get(system) or _english_area(pair) or "Other"
            if area not in areas:
                areas.append(area)
    elif text:
        areas.append(_english_area(text) or "Other")
    if not areas and atc:
        m = _ATC_CODE.search(str(atc).upper())
        if m:
            code = m.group(1)
            areas.append(next((a for p, a in _ATC_AREA_RULES if code.startswith(p)), "Other"))
    if not areas:
        return "Not classified", ("Not classified",)
    primary = "Oncology" if "Oncology" in areas else areas[0]
    return primary, tuple(areas)


# ── Procedure types, condition labels, orphan status ─────────────────────────

def has_procedure_group(value):
    """HAS records ~720 different free-text procedure names; these are the eight
    kinds of procedure behind them."""
    t = _fold(value)
    if not t:
        return "Not recorded"
    if "acces precoce" in t or "early access" in t:
        return "Early access"
    if re.search(r"extensions? d.?indications?", t):
        return "Extension of indication"
    if "renouvellement" in t[:60]:
        return "Renewal"
    if "reevaluation" in t or "nouvel examen" in t or "reexamen" in t:
        return "Re-evaluation"
    if "radiation" in t:
        return "Delisting"
    if "modification" in t:
        return "Label or listing change"
    if "inscription" in t:
        return "First listing"
    return "Other"


HAS_PROCEDURE_ORDER = ["First listing", "Extension of indication", "Early access",
                       "Re-evaluation", "Renewal", "Label or listing change", "Delisting",
                       "Other", "Not recorded"]
GBA_PROCEDURE_ORDER = ["Benefit assessment", "New indication", "Re-assessment"]


def gba_procedure_group(row):
    t = _fold(row.get("indication"))
    if re.search(r"neubewertung|erneute (?:nutzen)?bewertung|fristablauf"
                 r"|neuer wissenschaftlicher erkenntnisse|uberschreitung", t):
        return "Re-assessment"
    if "neues anwendungsgebiet" in t:
        return "New indication"
    return "Benefit assessment"


def condition_label(agency, row):
    """A short name for the condition, for tables. G-BA: the disease in its
    therapy-area tag ('Mammakarzinom'); HAS: the condition in the opinion title
    ('COLUMVI (glofitamab) - Lymphome diffus à grande cellule B'), else the
    specific part of its category."""
    if agency == "G-BA":
        area = _text(row.get("therapeutic_area")) or ""
        if re.search(r"\([^()]+\)\s*$", area):
            return re.sub(r"\s*\([^()]*\)\s*$", "", area).strip() or area
        # No German tag (early English rows): the indication, trimmed.
        return _shorten(_text(row.get("indication")) or area, 80)
    title = _text(row.get("source_title")) or ""
    m = re.search(r"\)\s+-\s+(.+)$", title)
    if m:
        return m.group(1).strip()
    area = _text(row.get("therapeutic_area"))
    if area:
        first = area.split(";")[0]
        return first.split("/")[-1].strip()
    return ""


def orphan_flag(value):
    tokens = set(re.findall(r"[a-z0-9]+", _fold(value)))
    if tokens & {"ja", "yes", "1", "true"}:
        return "Yes"
    if tokens & {"nein", "no", "0", "false"}:
        return "No"
    return None


# ── Search: English terms → the German / French the records are written in ───
# G-BA and HAS describe conditions in German and French, so an English search
# for 'breast cancer' found 3 of the ~50 G-BA breast-cancer assessments
# ('Mammakarzinom'). Each entry has triggers (what a user might type — any
# language, abbreviations included) and the terms searched for in each
# language. The longest trigger in a query wins and consumes its words, so
# 'chronic lymphocytic leukaemia' is the CLL entry, not CLL plus every
# leukaemia, and 'small cell lung cancer' isn't swallowed by 'lung'. Terms
# are accent-free (_fold) and match at a word start ('myelom' also finds
# 'Myeloms'); terms of four letters or fewer must be whole words; a term
# starting 're:' is a regular expression (used to keep 'non-Hodgkin' out of
# Hodgkin, or pulmonary hypertension out of hypertension). Add rows freely.

CONDITION_TERMS = [
    # ── Oncology: specific entries before the family they belong to
    {"label": "Triple-negative breast cancer",
     "triggers": ["tnbc", "triple negative breast", "triple-negative breast"],
     "en": ["triple-negative", "triple negative", "tnbc"],
     "de": ["triple-negativ", "tnbc"], "fr": ["triple negatif", "triple-negatif", "tnbc"]},
    {"label": "Breast cancer",
     "triggers": ["breast cancer", "breast carcinoma", "breast", "mbc", "her2-positive breast",
                  "her2 positive breast", "hr-positive breast"],
     "en": ["breast cancer", "breast carcinoma"], "de": ["mammakarzinom", "brustkrebs"],
     "fr": ["cancer du sein", "cancers du sein", "carcinome mammaire", "cancer mammaire"]},
    {"label": "Non-small cell lung cancer",
     "triggers": ["nsclc", "non-small cell lung cancer", "non small cell lung cancer",
                  "non-small-cell lung cancer", "non-small cell", "non small cell"],
     "en": ["nsclc", "non-small cell lung", "non-small-cell lung", "non small cell lung"],
     "de": ["nsclc", "nicht-kleinzellig", "nicht kleinzellig"],
     "fr": ["cbnpc", "non a petites cellules"]},
    {"label": "Small cell lung cancer",
     "triggers": ["sclc", "small cell lung cancer", "small-cell lung cancer", "small cell lung"],
     "en": ["sclc", r"re:(?<!non-)(?<!non )small[- ]cell lung"],
     "de": ["sclc", r"re:(?<!nicht-)(?<!nicht )kleinzellig"],
     "fr": ["cbpc", r"re:(?<!non )a petites cellules"]},
    {"label": "Lung cancer",
     "triggers": ["lung cancer", "lung carcinoma", "lung tumour", "lung tumor"],
     "en": ["lung cancer", "lung carcinoma", "nsclc", "sclc"],
     "de": ["lungenkarzinom", "bronchialkarzinom", "lungenkrebs", "nsclc", "sclc"],
     "fr": ["cancer bronchique", "cancer du poumon", "cancer pulmonaire", "cbnpc", "cbpc",
            "cancer de l'appareil respiratoire"]},
    {"label": "Multiple myeloma", "triggers": ["myeloma", "multiple myeloma", "mm"],
     "en": ["myeloma"], "de": ["myelom"], "fr": ["myelome"]},
    {"label": "Melanoma", "triggers": ["melanoma"], "en": ["melanoma"], "de": ["melanom"],
     "fr": ["melanome"]},
    {"label": "Prostate cancer",
     "triggers": ["prostate cancer", "prostate", "mcrpc", "crpc", "mhspc", "nmcrpc"],
     "en": ["prostate cancer", "prostate carcinoma", "mcrpc", "crpc", "mhspc"],
     "de": ["prostatakarzinom", "prostatakrebs"],
     "fr": ["cancer de la prostate", "cancers de la prostate", "adenocarcinome de la prostate",
            "carcinome de la prostate"]},
    {"label": "Colorectal cancer",
     "triggers": ["colorectal", "colorectal cancer", "bowel cancer", "colon cancer",
                  "rectal cancer", "crc", "mcrc"],
     "en": ["colorectal", "colon cancer", "rectal cancer", "mcrc"],
     "de": ["kolorektal", "kolonkarzinom", "rektumkarzinom", "darmkrebs"],
     "fr": ["colorectal", "cancer du colon", "cancer du rectum"]},
    {"label": "Renal cell carcinoma",
     "triggers": ["renal cell", "renal cell carcinoma", "kidney cancer", "rcc"],
     "en": ["renal cell", "rcc"], "de": ["nierenzellkarzinom"],
     "fr": ["cancer du rein", "carcinome renal", "carcinome a cellules renales"]},
    {"label": "Urothelial / bladder cancer",
     "triggers": ["urothelial", "urothelial carcinoma", "bladder cancer"],
     "en": ["urothelial", "bladder cancer"],
     "de": ["urothelkarzinom", "harnblasenkarzinom", "blasenkarzinom"],
     "fr": ["urothelial", "cancer de la vessie"]},
    {"label": "Ovarian cancer", "triggers": ["ovarian", "ovarian cancer"],
     "en": ["ovarian cancer", "ovarian carcinoma"], "de": ["ovarialkarzinom", "eierstockkrebs"],
     "fr": ["cancer de l'ovaire", "cancers de l'ovaire", "carcinome de l'ovaire",
            "cancer ovarien", "carcinome ovarien"]},
    {"label": "Endometrial cancer", "triggers": ["endometrial", "endometrial cancer"],
     "en": ["endometrial cancer", "endometrial carcinoma"], "de": ["endometriumkarzinom"],
     "fr": ["cancer de l'endometre", "carcinome de l'endometre"]},
    {"label": "Cervical cancer", "triggers": ["cervical cancer"], "en": ["cervical cancer"],
     "de": ["zervixkarzinom"], "fr": ["cancer du col de l'uterus", "col de l'uterus"]},
    {"label": "Gastric / oesophageal cancer",
     "triggers": ["gastric", "gastric cancer", "stomach cancer", "gastro-oesophageal",
                  "gastroesophageal", "gej", "oesophageal", "esophageal", "oesophageal cancer",
                  "esophageal cancer"],
     "en": ["gastric cancer", "gastric adenocarcinoma", "stomach cancer", "oesophageal cancer",
            "esophageal cancer", "gastroesophageal junction", "gastro-oesophageal junction"],
     "de": ["magenkarzinom", "adenokarzinom des magens", "karzinom des magens",
            "osophaguskarzinom", "karzinom des osophagus", "plattenepithelkarzinom des osophagus",
            "gastroosophagealen ubergangs"],
     "fr": ["cancer de l'estomac", "cancer gastrique", "adenocarcinome gastrique",
            "cancer de l'oesophage", "carcinome epidermoide de l'oesophage",
            "jonction oesogastrique", "jonction oeso-gastrique"]},
    {"label": "Liver cancer (HCC)",
     "triggers": ["hepatocellular", "hepatocellular carcinoma", "hcc", "liver cancer"],
     "en": ["hepatocellular", "hcc", "liver cancer"],
     "de": ["hepatozellular", "leberzellkarzinom"], "fr": ["hepatocellulaire", "chc"]},
    {"label": "Primary biliary cholangitis",
     "triggers": ["primary biliary cholangitis", "primary biliary cirrhosis", "pbc"],
     "en": ["primary biliary cholangitis", "primary biliary cirrhosis", "pbc"],
     "de": ["primar biliare cholangitis", "primare biliare cholangitis", "pbc"],
     "fr": ["cholangite biliaire primitive", "cirrhose biliaire primitive", "cbp"]},
    {"label": "Biliary tract cancer",
     "triggers": ["biliary", "biliary tract cancer", "biliary cancer", "cholangiocarcinoma",
                  "bile duct cancer"],
     "en": ["biliary tract cancer", "biliary cancer", "cholangiocarcinoma", "bile duct cancer"],
     "de": ["cholangiokarzinom", "gallengangskarzinom", "biliares karzinom",
            "karzinom der gallenwege", "gallenwegskarzinom"],
     "fr": ["cancer des voies biliaires", "cancers des voies biliaires", "cholangiocarcinome",
            "carcinome des voies biliaires"]},
    {"label": "Pancreatic cancer", "triggers": ["pancreatic", "pancreatic cancer"],
     "en": ["pancreatic cancer", "pancreatic adenocarcinoma", "pancreatic ductal"],
     "de": ["pankreaskarzinom", "adenokarzinom des pankreas", "karzinom des pankreas"],
     "fr": ["cancer du pancreas", "adenocarcinome du pancreas", "adenocarcinome pancreatique",
            "adenocarcinome canalaire pancreatique"]},
    {"label": "Head and neck cancer",
     "triggers": ["head and neck", "head and neck cancer", "hnscc", "scchn"],
     "en": ["head and neck", "hnscc", "scchn"], "de": ["kopf-hals", "kopf- und hals"],
     "fr": ["tete et du cou", "voies aerodigestives superieures"]},
    {"label": "Thyroid cancer", "triggers": ["thyroid cancer"],
     "en": ["thyroid cancer", "thyroid carcinoma"],
     "de": ["schilddrusenkarzinom", "schilddrusenneoplasie"],
     "fr": ["cancer de la thyroide", "carcinome thyroidien", "cancer thyroidien"]},
    {"label": "Brain tumours",
     "triggers": ["glioma", "glioblastoma", "brain tumour", "brain tumor"],
     "en": ["glioma", "glioblastoma", "brain tumour", "brain tumor"],
     "de": ["gliom", "glioblastom"], "fr": ["gliome", "glioblastome"]},
    {"label": "Chronic lymphocytic leukaemia",
     "triggers": ["cll", "chronic lymphocytic", "chronic lymphocytic leukaemia",
                  "chronic lymphocytic leukemia"],
     "en": ["chronic lymphocytic", "cll"],
     "de": ["chronische lymphatische leukamie", "chronisch lymphatische leukamie", "cll"],
     "fr": ["leucemie lymphoide chronique", "llc"]},
    {"label": "Acute myeloid leukaemia",
     "triggers": ["aml", "acute myeloid", "acute myeloid leukaemia", "acute myeloid leukemia"],
     "en": ["acute myeloid", "aml"],
     "de": ["akute myeloische leukamie", "leukamie, myeloische, akute", "aml"],
     "fr": ["leucemie aigue myeloide", "lam"]},
    {"label": "Chronic myeloid leukaemia",
     "triggers": ["cml", "chronic myeloid", "chronic myeloid leukaemia",
                  "chronic myeloid leukemia"],
     "en": ["chronic myeloid", "cml"], "de": ["chronische myeloische leukamie", "cml"],
     "fr": ["leucemie myeloide chronique", "lmc"]},
    {"label": "Acute lymphoblastic leukaemia",
     "triggers": ["acute lymphoblastic", "acute lymphocytic", "acute lymphoblastic leukaemia",
                  "acute lymphoblastic leukemia", "b-all", "t-all"],
     "en": ["acute lymphoblastic", "acute lymphocytic"],
     "de": ["akute lymphatische leukamie", "akute lymphoblastische leukamie",
            "lymphatische b-zell-leukamie", "b-zell-vorlaufer"],
     "fr": ["leucemie aigue lymphoblastique", "lal"]},
    {"label": "Leukaemia", "triggers": ["leukaemia", "leukemia"],
     "en": ["leukaemia", "leukemia"], "de": ["leukamie"], "fr": ["leucemie"]},
    {"label": "Diffuse large B-cell lymphoma",
     "triggers": ["dlbcl", "diffuse large b", "diffuse large b-cell lymphoma",
                  "diffuse large b cell lymphoma"],
     "en": ["diffuse large b", "dlbcl"], "de": ["grosszellig", "dlbcl"],
     "fr": ["grandes cellules b", "grande cellule b", "ldgcb"]},
    {"label": "Follicular lymphoma", "triggers": ["follicular", "follicular lymphoma", "fl"],
     "en": ["follicular lymphoma"], "de": ["follikulares lymphom", "follikulares b-zell"],
     "fr": ["lymphome folliculaire"]},
    {"label": "Mantle cell lymphoma",
     "triggers": ["mantle cell", "mantle cell lymphoma", "mcl"],
     "en": ["mantle cell"], "de": ["mantelzell"], "fr": ["cellules du manteau"]},
    {"label": "Non-Hodgkin lymphoma", "triggers": ["non-hodgkin", "non hodgkin", "nhl"],
     "en": ["non-hodgkin", "non hodgkin"], "de": ["non-hodgkin"],
     "fr": ["non hodgkinien", "non-hodgkinien", "lnh"]},
    {"label": "Hodgkin lymphoma",
     "triggers": ["hodgkin", "hodgkin lymphoma", "hodgkin's lymphoma", "classical hodgkin"],
     "en": [r"re:(?<!non-)(?<!non )hodgkin"], "de": [r"re:(?<!non-)(?<!non )hodgkin"],
     "fr": [r"re:(?<!non-)(?<!non )hodgkin"]},
    {"label": "Lymphoma", "triggers": ["lymphoma"], "en": ["lymphoma"], "de": ["lymphom"],
     "fr": ["lymphome"]},
    {"label": "Sarcoma / GIST", "triggers": ["sarcoma", "gist"], "en": ["sarcoma", "gist"],
     "de": ["sarkom", "stromatumor"], "fr": ["sarcome", "tumeurs stromales"]},
    {"label": "Solid tumours (tumour-agnostic)",
     "triggers": ["solid tumour", "solid tumor", "solid tumours", "solid tumors", "ntrk"],
     "en": ["solid tumour", "solid tumor", "ntrk"], "de": ["solide tumor", "ntrk"],
     "fr": ["tumeurs solides", "ntrk"]},
    {"label": "Bone metastases",
     "triggers": ["bone metastases", "bone metastasis", "skeletal-related"],
     "en": ["bone metastases", "skeletal-related"],
     "de": ["knochenmetastasen", "skelettbezogen"], "fr": ["metastases osseuses"]},
    # ── Metabolic, infectious, neurological, immune and other
    {"label": "Type 1 diabetes",
     "triggers": ["type 1 diabetes", "type 1 diabetes mellitus", "t1d", "t1dm"],
     "en": ["type 1 diabetes"],
     "de": ["diabetes mellitus typ 1", "typ-1-diabetes", "typ 1 diabetes"],
     "fr": ["diabete de type 1"]},
    {"label": "Type 2 diabetes",
     "triggers": ["type 2 diabetes", "type 2 diabetes mellitus", "t2dm", "t2d"],
     "en": ["type 2 diabetes"],
     "de": ["diabetes mellitus typ 2", "typ-2-diabetes", "typ 2 diabetes"],
     "fr": ["diabete de type 2"]},
    {"label": "Diabetes", "triggers": ["diabetes"], "en": ["diabetes"], "de": ["diabetes"],
     "fr": ["diabete"]},
    {"label": "Obesity", "triggers": ["obesity", "weight management", "overweight"],
     "en": ["obesity", "weight management"], "de": ["adipositas", "ubergewicht"],
     "fr": ["obesite", "surpoids"]},
    {"label": "Cystic fibrosis", "triggers": ["cystic fibrosis", "cf"],
     "en": ["cystic fibrosis"], "de": ["zystische fibrose", "mukoviszidose"],
     "fr": ["mucoviscidose"]},
    {"label": "HIV", "triggers": ["hiv"], "en": ["hiv"], "de": ["hiv"], "fr": ["vih", "hiv"]},
    {"label": "Hepatitis C", "triggers": ["hepatitis c", "hcv"], "en": ["hepatitis c", "hcv"],
     "de": ["hepatitis c", "hcv"], "fr": ["hepatite c", "vhc"]},
    {"label": "Hepatitis B / D",
     "triggers": ["hepatitis b", "hepatitis d", "hepatitis delta", "hbv", "hdv"],
     "en": ["hepatitis b", "hepatitis d", "hepatitis delta", "hbv", "hdv"],
     "de": ["hepatitis b", "hepatitis d", "hepatitis delta"],
     "fr": ["hepatite b", "hepatite d", "hepatite delta", "vhb"]},
    {"label": "COVID-19", "triggers": ["covid", "covid-19", "sars-cov-2"],
     "en": ["covid", "sars-cov-2"], "de": ["covid", "coronavirus"], "fr": ["covid"]},
    {"label": "RSV", "triggers": ["rsv", "respiratory syncytial"],
     "en": ["rsv", "respiratory syncytial"], "de": ["rsv", "synzytial"],
     "fr": ["vrs", "virus respiratoire syncytial"]},
    {"label": "Bacterial infections",
     "triggers": ["bacterial infection", "bacterial infections", "antibiotic", "antibiotics",
                  "pneumonia"],
     "en": ["bacterial infection", "antibiotic", "pneumonia"],
     "de": ["bakterielle infektion", "pneumonie", "antibiot"],
     "fr": ["infection bacterienne", "infections bacteriennes", "antibiot", "pneumonie"]},
    {"label": "Vaccines",
     "triggers": ["vaccine", "vaccines", "vaccination", "immunisation", "immunization"],
     "en": ["vaccine", "vaccination"], "de": ["impfstoff", "impfung", "immunisierung"],
     "fr": ["vaccin"]},
    {"label": "Multiple sclerosis",
     "triggers": ["multiple sclerosis", "relapsing multiple sclerosis", "ms", "rrms"],
     "en": ["multiple sclerosis", "rrms"], "de": ["multiple sklerose", "multipler sklerose"],
     "fr": ["sclerose en plaques"]},
    {"label": "Epilepsy", "triggers": ["epilepsy", "seizure", "seizures", "dravet", "lennox"],
     "en": ["epilepsy", "seizure", "dravet", "lennox"],
     "de": ["epilepsie", "anfall", "anfalle", "dravet", "lennox"],
     "fr": ["epilepsie", "dravet", "lennox"]},
    {"label": "Migraine", "triggers": ["migraine"], "en": ["migraine"], "de": ["migrane"],
     "fr": ["migraine"]},
    {"label": "Alzheimer's / dementia", "triggers": ["alzheimer", "alzheimer's", "dementia"],
     "en": ["alzheimer", "dementia"], "de": ["alzheimer", "demenz"],
     "fr": ["alzheimer", "demence"]},
    {"label": "Parkinson's disease", "triggers": ["parkinson", "parkinson's"],
     "en": ["parkinson"], "de": ["parkinson"], "fr": ["parkinson"]},
    {"label": "Spinal muscular atrophy", "triggers": ["spinal muscular atrophy", "sma"],
     "en": ["spinal muscular atrophy"],
     "de": ["spinale muskelatrophie", "spinaler muskelatrophie"],
     "fr": ["amyotrophie spinale"]},
    {"label": "Duchenne muscular dystrophy", "triggers": ["duchenne", "dmd"],
     "en": ["duchenne"], "de": ["duchenne"], "fr": ["duchenne"]},
    {"label": "Myasthenia gravis", "triggers": ["myasthenia", "myasthenia gravis"],
     "en": ["myasthenia"], "de": ["myasthenia", "myasthenie"], "fr": ["myasthenie"]},
    {"label": "Depression",
     "triggers": ["depression", "depressive", "major depressive disorder", "mdd"],
     "en": ["depression", "depressive"], "de": ["depression", "depressive"],
     "fr": ["depression", "depressif"]},
    {"label": "Schizophrenia", "triggers": ["schizophrenia"], "en": ["schizophrenia"],
     "de": ["schizophrenie"], "fr": ["schizophrenie"]},
    {"label": "Psoriasis / psoriatic arthritis",
     "triggers": ["psoriasis", "psoriatic", "psoriatic arthritis", "plaque psoriasis"],
     "en": ["psoriasis", "psoriatic"], "de": ["psoriasis"],
     "fr": ["psoriasis", "psoriasique"]},
    {"label": "Atopic dermatitis", "triggers": ["atopic dermatitis", "eczema"],
     "en": ["atopic dermatitis", "eczema"],
     "de": ["atopische dermatitis", "neurodermitis", "ekzem"],
     "fr": ["dermatite atopique", "eczema"]},
    {"label": "Rheumatoid arthritis",
     "triggers": ["rheumatoid", "rheumatoid arthritis", "ra"],
     "en": ["rheumatoid"], "de": ["rheumatoide arthritis", "rheumatoider arthritis"],
     "fr": ["polyarthrite rhumatoide"]},
    {"label": "Axial spondyloarthritis",
     "triggers": ["ankylosing spondylitis", "axial spondyloarthritis", "axspa"],
     "en": ["ankylosing spondylitis", "spondyloarthritis", "axspa"],
     "de": ["spondylitis", "spondyloarthritis"], "fr": ["spondylarthrite", "spondyloarthrite"]},
    {"label": "Ulcerative colitis", "triggers": ["ulcerative colitis", "uc"],
     "en": ["ulcerative colitis"], "de": ["colitis ulcerosa"],
     "fr": ["rectocolite hemorragique", "rch"]},
    {"label": "Crohn's disease", "triggers": ["crohn", "crohn's", "crohn's disease"],
     "en": ["crohn"], "de": ["crohn"], "fr": ["crohn"]},
    {"label": "Inflammatory bowel disease", "triggers": ["ibd", "inflammatory bowel"],
     "en": ["inflammatory bowel", "ulcerative colitis", "crohn"],
     "de": ["colitis ulcerosa", "crohn"], "fr": ["rectocolite hemorragique", "crohn"]},
    {"label": "Asthma", "triggers": ["asthma"], "en": ["asthma"], "de": ["asthma"],
     "fr": ["asthme"]},
    {"label": "COPD", "triggers": ["copd"], "en": ["copd"],
     "de": ["copd", "chronisch obstruktive"],
     "fr": ["bpco", "bronchopneumopathie chronique", "broncho-pneumopathie chronique"]},
    {"label": "Idiopathic pulmonary fibrosis",
     "triggers": ["pulmonary fibrosis", "idiopathic pulmonary fibrosis", "ipf"],
     "en": ["pulmonary fibrosis"], "de": ["lungenfibrose"], "fr": ["fibrose pulmonaire"]},
    {"label": "Pulmonary hypertension",
     "triggers": ["pulmonary hypertension", "pulmonary arterial hypertension", "pah"],
     "en": ["pulmonary hypertension", "pulmonary arterial hypertension", "pah"],
     "de": ["pulmonale hypertonie", "pulmonalen hypertonie", "pulmonal arterielle hypertonie",
            "pulmonal arteriellen hypertonie"],
     "fr": ["hypertension arterielle pulmonaire", "hypertension pulmonaire", "htap"]},
    {"label": "Heart failure", "triggers": ["heart failure", "hf", "hfref", "hfpef"],
     "en": ["heart failure"], "de": ["herzinsuffizienz"], "fr": ["insuffisance cardiaque"]},
    {"label": "Hypercholesterolaemia",
     "triggers": ["hypercholesterolaemia", "hypercholesterolemia", "cholesterol",
                  "dyslipidaemia", "dyslipidemia", "ldl"],
     "en": ["hypercholesterolaemia", "hypercholesterolemia", "dyslipidaemia", "dyslipidemia"],
     "de": ["hypercholesterinamie", "dyslipidamie", "cholesterin"],
     "fr": ["hypercholesterolemie", "dyslipidemie", "cholesterol"]},
    {"label": "Hypertension",
     "triggers": ["hypertension", "high blood pressure", "arterial hypertension",
                  "essential hypertension"],
     # English puts the qualifier first ('pulmonary hypertension'); French, whose
     # 'hypertension' this also matches, puts it after ('hypertension oculaire').
     "en": [r"re:(?<!pulmonary arterial )(?<!pulmonary )(?<!ocular )(?<!portal )"
            r"(?<!intracranial )hypertension(?! arterielle pulmonaire)(?! pulmonaire)"
            r"(?! oculaire)(?! intraoculaire)(?! intra-oculaire)(?! portale)"
            r"(?! intracranienne)(?! arterielle pulmonaire)"],
     "de": [r"re:(?<!pulmonal )(?<!pulmonale )arterielle hypertonie",
            "essentielle hypertonie", "bluthochdruck"],
     "fr": [r"re:hypertension arterielle(?! pulmonaire)", "hta"]},
    {"label": "Thrombosis / anticoagulation",
     "triggers": ["thrombosis", "vte", "dvt", "pulmonary embolism", "anticoagulant",
                  "anticoagulation"],
     "en": ["thrombosis", "vte", "dvt", "pulmonary embolism", "anticoagula"],
     "de": ["thrombose", "embolie"], "fr": ["thrombose", "embolie", "mtev"]},
    {"label": "Atrial fibrillation / stroke", "triggers": ["atrial fibrillation", "af", "stroke"],
     "en": ["atrial fibrillation", "stroke"], "de": ["vorhofflimmern", "schlaganfall"],
     "fr": ["fibrillation atriale", "fibrillation auriculaire",
            "accident vasculaire cerebral", "avc"]},
    {"label": "Haemophilia", "triggers": ["haemophilia", "hemophilia"],
     "en": ["haemophilia", "hemophilia"], "de": ["hamophilie"], "fr": ["hemophilie"]},
    {"label": "Sickle cell / thalassaemia",
     "triggers": ["sickle cell", "sickle cell disease", "thalassaemia", "thalassemia"],
     "en": ["sickle cell", "thalassaemia", "thalassemia"],
     "de": ["sichelzell", "thalassamie"], "fr": ["drepanocytose", "thalassemie"]},
    {"label": "PNH", "triggers": ["pnh", "paroxysmal nocturnal"],
     "en": ["pnh", "paroxysmal nocturnal"], "de": ["hamoglobinurie", "pnh"],
     "fr": ["hemoglobinurie", "hpn"]},
    {"label": "Amyloidosis", "triggers": ["amyloidosis", "attr"], "en": ["amyloidosis", "attr"],
     "de": ["amyloidose"], "fr": ["amylose"]},
    {"label": "Macular degeneration / oedema", "triggers": ["macular", "amd", "dme"],
     "en": ["macular"], "de": ["makuladegeneration", "makulaodem", "makula"],
     "fr": ["degenerescence maculaire", "dmla", "oedeme maculaire", "maculaire"]},
    {"label": "Hereditary angioedema", "triggers": ["angioedema", "hae"],
     "en": ["angioedema"], "de": ["angioodem"], "fr": ["angioedeme", "angio-oedeme"]},
    {"label": "Lysosomal storage disorders",
     "triggers": ["fabry", "pompe", "gaucher", "mucopolysaccharidosis", "mps"],
     "en": ["fabry", "pompe", "gaucher", "mucopolysaccharidosis"],
     "de": ["fabry", "pompe", "gaucher", "mukopolysaccharidose", "mucopolysaccharidose"],
     "fr": ["fabry", "pompe", "gaucher", "mucopolysaccharidose"]},
    {"label": "Chronic kidney disease",
     "triggers": ["chronic kidney disease", "ckd", "kidney disease"],
     "en": ["chronic kidney disease", "ckd"],
     "de": ["chronische nierenerkrankung", "niereninsuffizienz"],
     "fr": ["maladie renale chronique", "insuffisance renale"]},
    {"label": "Osteoporosis", "triggers": ["osteoporosis"], "en": ["osteoporosis"],
     "de": ["osteoporose"], "fr": ["osteoporose"]},
    {"label": "Urticaria", "triggers": ["urticaria"], "en": ["urticaria"], "de": ["urtikaria"],
     "fr": ["urticaire"]},
    {"label": "Lupus", "triggers": ["lupus", "sle"], "en": ["lupus"], "de": ["lupus"],
     "fr": ["lupus"]},
    {"label": "Graft-versus-host disease",
     "triggers": ["graft-versus-host", "graft versus host", "gvhd"],
     "en": ["graft-versus-host", "graft versus host", "gvhd"],
     "de": ["graft-versus-host", "gvhd"],
     "fr": ["greffon contre l'hote", "maladie du greffon", "gvh"]},
    {"label": "Transplantation", "triggers": ["transplant", "transplantation"],
     "en": ["transplant"], "de": ["transplantation"], "fr": ["greffe", "transplantation"]},
    {"label": "Pain", "triggers": ["pain", "analgesic"], "en": ["pain", "analgesic"],
     "de": ["schmerz"], "fr": ["douleur", "antalgique"]},
    {"label": "Neurofibromatosis", "triggers": ["neurofibromatosis", "nf1"],
     "en": ["neurofibromatosis", "nf1"], "de": ["neurofibromatose"],
     "fr": ["neurofibromatose"]},
    {"label": "Glaucoma", "triggers": ["glaucoma"], "en": ["glaucoma"], "de": ["glaukom"],
     "fr": ["glaucome"]},
    {"label": "Insomnia / sleep", "triggers": ["insomnia", "sleep disorder", "narcolepsy"],
     "en": ["insomnia", "sleep disorder", "narcolepsy"],
     "de": ["schlafstorung", "insomnie", "narkolepsie"],
     "fr": ["insomnie", "troubles du sommeil", "narcolepsie"]},
    {"label": "Contraception", "triggers": ["contraception", "contraceptive"],
     "en": ["contracepti"], "de": ["kontrazeption", "verhutung"],
     "fr": ["contraception", "contraceptif"]},
    {"label": "Growth hormone deficiency", "triggers": ["growth hormone"],
     "en": ["growth hormone"], "de": ["wachstumshormon"], "fr": ["hormone de croissance"]},
]
# Qualifiers that narrow an English search but don't name a condition; they
# can't be matched against German or French text, so they only rank results.
# Plurals are caught by _is_stopword.
_QUERY_STOPWORDS = {
    "and", "or", "the", "for", "with", "without", "in", "of", "to", "a", "an", "adult", "adults",
    "patient", "patients", "treatment", "therapy", "advanced", "metastatic", "metastasis",
    "metastases", "locally", "unresectable", "relapsed", "refractory", "first", "second",
    "third", "line", "chronic", "acute", "severe", "moderate", "disease", "disorder",
    "syndrome", "cancer", "carcinoma", "tumour", "tumor", "positive", "negative", "mutation",
    "mutated", "type", "stage", "early", "previously", "untreated", "treated", "children",
    "child", "paediatric", "pediatric", "infection", "deficiency", "condition", "primary",
    "secondary", "maintenance", "adjuvant", "neoadjuvant", "combination", "monotherapy",
}


def _is_stopword(word):
    return (word in _QUERY_STOPWORDS
            or (word.endswith("s") and word[:-1] in _QUERY_STOPWORDS)
            or (word.endswith("es") and word[:-2] in _QUERY_STOPWORDS))


def _term_body(term):
    """A term that must start a word; very short ones (abbreviations) must also
    end it. 're:' terms are regular expressions, used as written."""
    if term.startswith("re:"):
        return term[3:]
    return re.escape(term) + (r"(?![a-z0-9])" if len(term) <= 4 else "")


def _term_pattern(term):
    return rf"(?<![a-z0-9]){_term_body(term)}"


def _any_term_regex(terms):
    """One pattern for all terms, with the shared word-start check hoisted out of
    the alternation — several times faster over 12k HAS records than repeating
    it per term."""
    if not terms:
        return None
    ordered = sorted(set(terms), key=len, reverse=True)
    return r"(?<![a-z0-9])(?:" + "|".join(_term_body(t) for t in ordered) + ")"


_ALL_ENTRY = next(e for e in CONDITION_TERMS if e["label"] == "Acute lymphoblastic leukaemia")


def expand_condition_query(agency, query):
    """
    ([term groups], [condition labels], [ranking words]) for a condition search.

    Each recognised condition is one group of terms (any one matches), and a
    record must match every group — 'HIV hepatitis' means both. Qualifiers and
    words the dictionary doesn't know only rank, since English words can't be
    expected in German or French text. When nothing is recognised, each
    distinctive word must match, cut to a stem so English Latin roots still
    meet their German and French cousins: 'myelodysplastic' → 'myelodyspla'
    finds 'myelodysplastische' and 'myélodysplasiques'. Abbreviations that are
    ambiguous in running text (UC, RA, MS, MM, …) are listed as triggers only,
    never as search terms.
    """
    raw = _text(query) or ""
    q = re.sub(r"\s+", " ", _fold(raw)).strip()
    if not q:
        return [], [], []
    lang = "de" if agency == "G-BA" else "fr"
    remaining = f" {q} "
    groups, labels = [], []

    def take(entry):
        if entry["label"] not in labels:
            labels.append(entry["label"])
            groups.append([t for t in dict.fromkeys(entry["en"] + entry[lang])])

    # 'ALL' in capitals is acute lymphoblastic leukaemia; 'all' is just a word.
    if re.search(r"(?<![A-Za-z])ALL(?![A-Za-z])", raw):
        take(_ALL_ENTRY)
        remaining = re.sub(r"(?<![a-z0-9])all(?![a-z0-9])", " ", remaining)
    triggers = sorted(((trigger, entry) for entry in CONDITION_TERMS
                       for trigger in entry["triggers"] + entry["en"] + entry["de"] + entry["fr"]
                       if not trigger.startswith("re:")),
                      key=lambda pair: -len(pair[0]))
    for trigger, entry in triggers:
        pattern = rf"(?<![a-z0-9]){re.escape(trigger)}(?![a-z0-9])"
        if re.search(pattern, remaining):
            remaining = re.sub(pattern, " ", remaining)
            take(entry)
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", remaining) if len(w) >= 2]
    distinct = [w if len(w) <= 5 else w[:max(6, len(w) - 4)] for w in words
                if not _is_stopword(w)]
    if groups:
        return groups, labels, distinct
    return [[w] for w in distinct], labels, []


# ── Methodology text & chat prompts ──────────────────────────────────────────

GBA_METHODOLOGY = """
**What the G-BA decides.** Under AMNOG (§35a SGB V) the G-BA rates the *added clinical
benefit* of a new medicine against an **appropriate comparator therapy (zVT)** that the
G-BA itself specifies — normally after an IQWiG dossier assessment, written statements
and an oral hearing. The resolution feeds the price negotiation with the
GKV-Spitzenverband. It is not a cost-effectiveness judgement.

**How outcomes are shown.** The extent of added benefit is one of major, considerable,
minor, non-quantifiable, no added benefit proven, or lesser benefit. Each positive rating
carries a certainty of evidence (proof, indication or hint), and resolutions are often
split by patient subgroup. The *Outcome* column maps each resolution onto that scale,
using *Mixed by subgroup* where subgroups differ. The wording recorded in the workbook is
always shown alongside it. Procedures without an extent rating are named for why:
*In progress*, *Discontinued*, *Exempted from assessment*, *Added benefit deemed proven*
(reserve antibiotics under §35a(1c) SGB V, where no extent is rated) or *Concluded —
outcome not extracted* (a finished procedure whose resolution isn't in this extract).
Headline percentages count only assessments with a rating.

**Therapy areas and search.** Therapy areas use one English vocabulary for NICE, the G-BA
and HAS, mapped from the G-BA's own therapy-area tag. The resolutions describe conditions
in German, so English searches are translated (breast cancer → Mammakarzinom, myeloma →
Myelom); German terms work as typed.

**What doesn't carry over from the NICE view.** There is no ICER, willingness-to-pay
threshold or threshold-based risk signal here, because the G-BA doesn't assess
cost-effectiveness in this procedure. The closest headline to NICE's recommendation
proportion is **added benefit in at least one subgroup**, but the two aren't equivalent: a
medicine without added benefit stays reimbursable in Germany. The rating shapes its
negotiated price, which is anchored to the cost of the comparator therapy.
"""

HAS_METHODOLOGY = """
**What HAS decides.** The Transparency Committee (CT) rates **SMR**, the actual clinical
benefit, which informs whether a medicine is listed for reimbursement and at what rate. It
also rates **ASMR**, the improvement in clinical benefit from I (major) to V (none), which
informs the price negotiation with the CEPS. The CT's opinions are advisory: the ministry
decides listing and the health insurance union (UNCAM) sets the reimbursement rate. For
some products the CEESP adds an efficiency opinion with an ICER in €/QALY. HAS also decides
**early access** (accès précoce) for presumed-innovative medicines in serious, rare or
disabling diseases that have no appropriate treatment.

**How outcomes are shown.** Early-access decisions appear as granted, renewed or refused,
and reimbursement opinions by ASMR level (or *SMR insufficient*). Early-access decisions
carry no SMR/ASMR rating or ICER, so those fields read "Not assessed" rather than being
inferred. Opinions with no SMR or ASMR in the source metadata — mostly renewals, label
changes and delistings — show as *No SMR/ASMR recorded*.

**Therapy areas and search.** Therapy areas use one English vocabulary for NICE, the G-BA
and HAS, mapped from HAS's own categories. HAS files cancers under their body system (breast
cancer under *Sein*), so any category naming a cancer counts as Oncology; where HAS gives no
category (mostly opinions before 2011) the area comes from the ATC code. The opinions are
in French, so English searches are translated (myeloma → myélome, breast cancer → cancer du
sein); French terms work as typed.

**What doesn't carry over from the NICE view.** France has no explicit cost-effectiveness
threshold, so there's no threshold-based risk signal. Where a CEESP ICER exists it's
shown in €/QALY as published — never converted to £ or compared with NICE's threshold.
"""

_AGENCY_CHAT_RULES = """
Rules, no exceptions:
1. Answer ONLY using the {records} provided below. Do not use outside knowledge of {bodies}, \
drugs or clinical practice beyond what's in this context, even if you know it.
2. If the provided records don't contain enough information to answer, say so plainly — \
never fill the gap with a plausible-sounding guess.
3. {economics}
4. When you draw a conclusion, name which record(s) it comes from (by ID, e.g. {example_id}) \
so it can be checked against the source.
5. Keep answers short and direct — a consultant is scanning this, not reading an essay.
6. This is a descriptive summary of past decisions, not a prediction of {prediction}. If \
asked to predict an outcome, say that's outside what this data can support.
7. Where the data lists the same molecule's decision at another HTA body, you may compare \
them, but say that NICE, the G-BA and HAS answer different questions (cost-effectiveness, \
added clinical benefit, clinical benefit / early access), so a different outcome is not a \
contradiction."""

GBA_CHAT_PROMPT = (
    "You are answering questions about a specific, already-selected set of G-BA early "
    "benefit assessments (AMNOG, §35a SGB V) for a market access consultant. You are NOT "
    "a general G-BA, IQWiG or market-access assistant.\n"
    + _AGENCY_CHAT_RULES.format(
        records="assessment data",
        bodies="the G-BA, IQWiG, AMNOG price negotiations",
        economics=("The G-BA rates added clinical benefit against an appropriate comparator "
                   "therapy; it does not assess cost-effectiveness. Never state an ICER, "
                   "price, reimbursement amount or percentage that isn't explicitly present "
                   "in the data below."),
        example_id="D-1305",
        prediction="a G-BA resolution or a negotiated price",
    )
)

HAS_CHAT_PROMPT = (
    "You are answering questions about a specific, already-selected set of HAS decisions "
    "(early access decisions, Transparency Committee opinions with SMR/ASMR ratings and/or "
    "CEESP efficiency opinions) for a market access consultant. You are NOT a general HAS "
    "or market-access assistant.\n"
    + _AGENCY_CHAT_RULES.format(
        records="decision data",
        bodies="HAS, the Transparency Committee, the CEESP, CEPS pricing",
        economics=("Never state an SMR or ASMR level, ICER, price or percentage that isn't "
                   "explicitly present in the data below. Early access decisions carry no "
                   "SMR/ASMR rating; don't infer one."),
        example_id="AP607",
        prediction="a HAS decision or a negotiated price",
    )
)

CROSS_AGENCY_CAVEAT = (
    "Matched on active substance (including combination regimens), not on indication — "
    "check the indication before comparing outcomes. The bodies answer different questions: "
    "NICE weighs cost-effectiveness for the NHS, the G-BA rates added clinical benefit "
    "against a comparator it sets, and HAS rates clinical benefit (SMR/ASMR) and decides "
    "early access. A different outcome is expected, not a contradiction."
)


# ── Agency configuration ─────────────────────────────────────────────────────

AGENCY_CONFIG = {
    "G-BA": {
        "sheet": "G-BA_Recent",
        "slug": "gba",
        "title": "🇩🇪 G-BA Benefit Assessment Intelligence",
        "noun": "assessments",
        "noun_title": "Assessments",
        "detail_title": "📋 Assessment Detail",
        "search_examples": "'breast cancer', 'NSCLC', 'Mammakarzinom'",
        "language": "German",
        "condition_placeholder": "e.g. breast cancer, NSCLC, myeloma, Mammakarzinom",
        "procedure_order": GBA_PROCEDURE_ORDER,
        "source_label": "official G-BA resolutions and IQWiG assessments",
        "log_keyword": "G-BA",
        "extra_columns": ["comparator_therapy", "added_benefit_assessment", "ICER_EUR_per_QALY",
                          "procedure_status", "orphan_status"],
        "comparator_col": "comparator_therapy",
        "icer_lower_col": "ICER_EUR_per_QALY",
        "icer_upper_col": None,
        "outcome_fn": gba_outcome_with_status,
        "favourable_fn": gba_favourable_with_status,
        "derived": {"certainty": gba_certainty},
        "outcome_order": GBA_OUTCOME_ORDER,
        "outcome_md_colors": GBA_MD_COLORS,
        "subtitle_fn": gba_subtitle,
        "headlines_fn": gba_headlines,
        "show_recorded_decision": True,
        "table_extra": [("certainty", "Evidence certainty")],
        "detail_fields": [
            ("Added benefit (as recorded)", "added_benefit_assessment"),
            ("Evidence certainty", "certainty"),
            ("Appropriate comparator therapy (zVT)", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Economic evaluation", "ICER_status"),
        ],
        "synthesis_blocks": [
            {"title": "Appropriate comparator therapy (zVT) set by the G-BA",
             "cols": ["comparator"], "subset": "all",
             "caption": "The comparator the G-BA required for each assessment — the input that "
                        "most shapes a German dossier. Where it differs by subgroup, the "
                        "resolution lists each subgroup's comparator."},
            {"title": "Where an added benefit was found",
             "cols": ["added_benefit_assessment", "decision_reasoning"], "subset": "favourable",
             "caption": "Positive ratings, including mixed resolutions where at least one "
                        "subgroup received one.",
             "empty": "No positive rating in the current selection."},
            {"title": "Where no added benefit was proven",
             "cols": ["added_benefit_assessment", "decision_reasoning"], "subset": "unfavourable",
             "caption": "As recorded in the workbook. For the full rationale, open the G-BA "
                        "'Reasons for decision' (Tragende Gründe) linked in each assessment's "
                        "detail.",
             "empty": "No negative outcome in the current selection."},
            {"title": "Target population size",
             "cols": ["patient_population"], "subset": "all",
             "caption": "Patient numbers as stated in the G-BA resolution."},
        ],
        "chat_fields": [
            ("Assessment type", "assessment_type"),
            ("Appropriate comparator therapy", "comparator"),
            ("Added benefit", "added_benefit_assessment"),
            ("Evidence certainty", "certainty"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Economic evaluation", "ICER_status"),
        ],
        "chat_prompt": GBA_CHAT_PROMPT,
        "methodology_md": GBA_METHODOLOGY,
    },
    "HAS": {
        "sheet": "HAS_Recent",
        "slug": "has",
        "title": "🇫🇷 HAS Appraisal Intelligence",
        "noun": "decisions",
        "noun_title": "Decisions",
        "detail_title": "📋 Decision Detail",
        "search_examples": "'myeloma', 'lymphoma', 'cancer du sein'",
        "language": "French",
        "condition_placeholder": "e.g. myeloma, lung cancer, psoriasis, cancer du sein",
        "procedure_order": HAS_PROCEDURE_ORDER,
        "source_label": "official HAS decisions and Transparency Committee documents",
        "log_keyword": "HAS",
        "extra_columns": ["comparator", "SMR_rating", "ASMR_rating", "ICER_lower_EUR_per_QALY",
                          "ICER_upper_EUR_per_QALY", "current_status", "source_title",
                          "ATC_codes"],
        "comparator_col": "comparator",
        "icer_lower_col": "ICER_lower_EUR_per_QALY",
        "icer_upper_col": "ICER_upper_EUR_per_QALY",
        "outcome_fn": has_outcome_labelled,
        "favourable_fn": has_favourable,
        "derived": {
            "_early_access": has_is_early_access,
            "_smr": lambda r: smr_level(r.get("SMR_rating")),
            "_asmr": lambda r: asmr_level(r.get("ASMR_rating")),
            "_ratings": has_ratings_text,
        },
        "outcome_order": HAS_OUTCOME_ORDER,
        "outcome_md_colors": HAS_MD_COLORS,
        "subtitle_fn": has_subtitle,
        "headlines_fn": has_headlines,
        "show_recorded_decision": False,
        "table_extra": [("SMR_rating", "SMR"), ("ASMR_rating", "ASMR")],
        "detail_fields": [
            ("SMR", "SMR_rating"),
            ("ASMR", "ASMR_rating"),
            ("Comparator", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Current status", "current_status"),
            ("Economic evaluation", "ICER_status"),
        ],
        "synthesis_blocks": [
            {"title": "Refusals and insufficient SMR",
             "cols": ["decision_reasoning"], "subset": "unfavourable",
             "caption": "Reasons as recorded from the public decision — see the linked HAS "
                        "documents for the full opinion.",
             "empty": "No refusal or insufficient SMR in the current selection."},
            {"title": "Where HAS granted, renewed or rated an improvement",
             "cols": ["decision_reasoning"], "subset": "favourable",
             "empty": "No favourable decision in the current selection."},
            {"title": "Status notes",
             "cols": ["current_status"], "subset": "all",
             "caption": "Later changes recorded against each decision — e.g. a product leaving "
                        "the early-access scheme."},
            {"title": "Clinical benefit ratings (SMR / ASMR)",
             "cols": ["_ratings"], "subset": "all",
             "empty": "None of the selected records carry SMR/ASMR ratings — early-access "
                      "decisions don't assign them."},
            {"title": "Comparator", "cols": ["comparator"], "subset": "all"},
        ],
        "chat_fields": [
            ("Assessment type", "assessment_type"),
            ("SMR", "SMR_rating"),
            ("ASMR", "ASMR_rating"),
            ("Comparator", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Current status", "current_status"),
            ("Economic evaluation", "ICER_status"),
        ],
        "chat_prompt": HAS_CHAT_PROMPT,
        "methodology_md": HAS_METHODOLOGY,
    },
}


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


# The lowest build of each companion module this file needs. These deploy
# as separate files through one git push, and have landed out of step five
# times; a quiet caption naming the stale file turns a confusing TypeError
# into a one-line answer.
EXPECTED_BUILDS = {"pico_panel": ("PANEL_BUILD", "2026-12-14j"),
                   "_pico_sim": ("SCHEMA", "28"),
                   "batch_screen": ("BATCH_BUILD", "2026-12-16a"),
                   "source_citations": ("CITATIONS_BUILD", "2026-12-16b"),
                   "gba_cost_fix": ("FIX_VERSION", "2026-12-15b"),
                   "has_econ_panel": ("ECON_BUILD", "2026-12-18b"),
                   "gba_cost_panel": ("COST_BUILD", "2026-12-16h")}


def render_build_warning():
    behind = []
    for name, (attribute, wanted) in EXPECTED_BUILDS.items():
        module = globals().get(name)
        if module is None:
            continue
        found = str(getattr(module, attribute, "") or "missing")
        if found < wanted:
            behind.append(f"{name}.py is {found}, expected {wanted}")
    if behind:
        st.sidebar.warning("Deployed out of step: "
                           + "; ".join(behind)
                           + ". Push the remaining files, then Reboot.")


def render_view_switcher():
    """Chooses between browsing one agency and the cross-agency PICO view."""
    st.sidebar.title("\U0001F9ED View")
    render_build_warning()
    options = ["Browse by HTA body"]
    if _PICO_READY:
        options.append("\U0001F3AF PICO precedent")
    if _BATCH_READY:
        options.append("\U0001F4C4 Screen a list")
    choice = st.sidebar.radio("View", options, key="w_top_view",
                              label_visibility="collapsed")
    if choice.endswith("PICO precedent"):
        st.sidebar.caption(("G-BA and HAS at once (🔒 NICE: "
                            f"{NICE_LOCKED_MESSAGE.lower()}). " if NICE_LOCKED
                            else "All three agencies at once. ")
                           + "Give it a molecule, or an indication to find "
                             "analogues by.")
    elif choice.endswith("Screen a list"):
        st.sidebar.caption("Upload a CSV or Excel list of molecules or "
                           "appraisal IDs and screen the whole list at "
                           "once.")
    st.sidebar.divider()
    return choice


def _hta_body_changed():
    """Radio callback. Picking the locked NICE option snaps back to the body
    the user was on, and leaves a notice for the run that follows."""
    if NICE_LOCKED and st.session_state.get("hta_body") == "NICE":
        st.session_state["hta_body"] = st.session_state.get("_hta_body_last", "G-BA")
        st.session_state["_nice_lock_notice"] = True
    else:
        st.session_state["_hta_body_last"] = st.session_state.get("hta_body")


def render_agency_switcher():
    counts = {"NICE": TOTAL_ROWS}
    for agency, cfg in AGENCY_CONFIG.items():
        counts[agency] = len(load_agency_sheet(cfg["sheet"], data_version()))
    st.sidebar.title("🌍 HTA body")
    options = list(AGENCY_LABELS)
    if NICE_LOCKED:
        # The G-BA opens on arrival; NICE sits last, behind a lock. A session
        # left on NICE from before the lock is moved to the G-BA too.
        options = [k for k in options if k != "NICE"] + ["NICE"]
        if st.session_state.get("hta_body") in (None, "NICE"):
            st.session_state["hta_body"] = "G-BA"

    def label(k):
        if k == "NICE" and NICE_LOCKED:
            return f"🔒 {AGENCY_LABELS[k]} · locked"
        return f"{AGENCY_LABELS[k]} · {counts.get(k, 0):,}"

    choice = st.sidebar.radio(
        "HTA body",
        options,
        format_func=label,
        key="hta_body",
        label_visibility="collapsed",
        on_change=_hta_body_changed,
    )
    if st.session_state.pop("_nice_lock_notice", False):
        st.sidebar.warning(f"NICE: {NICE_LOCKED_MESSAGE}", icon="🔒")
        st.toast(f"🔒 NICE: {NICE_LOCKED_MESSAGE}")
    if NICE_LOCKED and choice == "NICE":
        choice = "G-BA"
    st.sidebar.caption(
        (f"🔒 NICE: {NICE_LOCKED_MESSAGE.lower()} · " if NICE_LOCKED
         else "NICE weighs cost-effectiveness for the NHS · ")
        + "the G-BA rates added clinical benefit against a comparator it sets · HAS "
          "rates clinical benefit (SMR/ASMR) and decides early access.")
    # Passage language. Drawn beside the HTA body switch, not inside the
    # citation panel, so it is visible before a record is opened. Only shown
    # when a translations.json actually exists, and never for NICE, which is
    # already English. source_citations reads this through _show_english();
    # the "w_" prefix keeps the choice when switching HTA body.
    if choice in ("G-BA", "HAS") and getattr(
            source_citations, "translations_loaded", lambda: False)():
        render_language_switches(only=choice)
    st.sidebar.divider()
    return choice


def agency_sidebar_guide(agency):
    """The G-BA / HAS sidebar is a short how-to. All searching and filtering
    lives in the Explorer on the page, so there's one place to look."""
    cfg = AGENCY_CONFIG[agency]
    st.sidebar.markdown("**How to use this page**")
    st.sidebar.markdown(
        f"1. **Search** in the Explorer — a drug, a condition (English or "
        f"{cfg['language']}) and/or tick therapy areas and outcomes.\n"
        f"2. **Pick a section** to read the results: the decisions, analysis, evidence, "
        f"other HTA bodies, or ask AI about them.\n"
        f"3. **Clear** the search to go back to all {cfg['noun']}.\n"
        f"4. Or **upload your own list** (Excel or CSV) under the Explorer to see "
        f"just those drugs.")
    st.sidebar.caption("Everything on the page — tables, charts, evidence and the AI chat — "
                       "covers exactly the decisions your search found.")


# ── HTA Evidence Explorer (search) ───────────────────────────────────────────

EXPLORER_FIELDS = ("drug", "condition", "areas", "outcomes", "procedures", "years", "orphan", "evidence",
                   "structured")
RESULTS_SECTIONS = ["📋 Decisions", "📊 Analysis", "🧾 Evidence", "🌍 Other HTA bodies",
                    "🎯 PICO", "💬 Ask AI"]
# The G-BA page adds one: a medicine's published costs across resolutions.
COST_SECTION = "💶 Cost history"
if not _PICO_READY:
    RESULTS_SECTIONS = [s for s in RESULTS_SECTIONS if s != "🎯 PICO"]


def _explorer_key(slug, field):
    return f"w_{slug}_q_{field}"


def _clear_agency_search(slug):
    """Button callback: back to the full catalogue, every Explorer field blank."""
    for field in EXPLORER_FIELDS:
        st.session_state.pop(_explorer_key(slug, field), None)
    st.session_state.pop(f"{slug}_query", None)


def _counted(counts):
    return lambda option: f"{option} · {counts.get(option, 0):,}"


@st.cache_data(show_spinner=False)
def gba_checked_cost_ids(version):
    """G-BA decisions whose whole cost table passed gba_cost_fix's checks:
    no row left to verify in the source, read from the resolution of the
    decision date rather than a later amendment."""
    costs = load_repaired_costs(version)
    if costs is None or not len(costs) or "cost_check" not in costs.columns:
        return frozenset()
    ids = costs["appraisal_id"].astype(str).str.strip()
    flagged = set(ids[costs["cost_check"].astype(str).str.startswith("Verify")])
    later = set()
    recent = load_agency_sheet("G-BA_Recent", version)
    if "resolution_date" in costs.columns and recent is not None and len(recent):
        # _to_datetime, not pd.to_datetime: read from the workbook (Streamlit
        # Cloud's cold start) the column mixes datetimes, blanks and text,
        # which pandas 3 refuses as "mixed timezones" even with errors="coerce"
        decided = dict(zip(recent["appraisal_id"].astype(str).str.strip(),
                           _to_datetime(recent["decision_date"])))
        printed = _to_datetime(costs["resolution_date"])
        for aid, when in zip(ids, printed):
            base = decided.get(aid)
            if not pd.isna(when) and base is not None and not pd.isna(base) \
                    and (when - base).days > 3:
                later.add(aid)
    return frozenset(set(ids) - flagged - later)


STRUCTURED_FILTER = {
    "HAS": ("💶 Only decisions with a structured CEESP economic opinion",
            "The economic opinion read figure by figure, each figure checked against its page: "
            "prices, costs, results, uncertainty, budget impact and the CEESP's concerns."),
    "G-BA": ("€ Only decisions with a fully checked cost table",
             "Every row of the annual treatment-cost table matched its printed line, in the "
             "resolution of the decision date."),
}

# The HAS arm offers a choice rather than a tick box: any structured CEESP
# opinion, or only those with a cost-effectiveness result, a base-case ICER.
CEESP_ANY, CEESP_OPINION, CEESP_ICER = "Any", "Economic opinion", "Cost-effectiveness (ICER)"
CEESP_CHOICES = (CEESP_ANY, CEESP_OPINION, CEESP_ICER)
GBA_CHECKED, GBA_FULL = "Checked cost table", "Full cost evidence"
GBA_CHOICES = (CEESP_ANY, GBA_CHECKED, GBA_FULL)
GBA_HELP = ("Checked cost table: every row of the annual treatment-cost table matched its "
            "printed line, in the resolution of the decision date. Full cost evidence: the "
            "resolution read in full — patient groups and added benefit, every regimen with its "
            "components, cost differences, packs and rebates, dosing, preparation and SHI "
            "services — each figure found on its page and the sums checked (totals against "
            "their components, prices after rebates, preparation fees).")
CEESP_HELP = ("Economic opinion: the CEESP's opinion read figure by figure, each figure "
              "checked against its page (prices, costs, results, uncertainty, budget impact, "
              "concerns). Cost-effectiveness (ICER): only those whose conclusion gives a "
              "base-case incremental cost-effectiveness ratio, confirmed on its page.")


def structured_ids(agency, version, choice=None):
    if agency == "HAS":
        if choice == CEESP_ICER:
            return has_econ_panel.ids_with_icer()
        return has_econ_panel.appraisal_ids()
    if agency == "G-BA":
        if choice == GBA_FULL:
            return gba_cost_panel.appraisal_ids()
        return gba_checked_cost_ids(version)
    return frozenset()


# ── what a decision carries beyond its verdict and description ──────────────

EVIDENCE_ALL = "All decisions"
EVIDENCE_ANY = "With any evidence beyond the verdict"
EVIDENCE_FOCUS = {"HAS": "With CEESP economic evidence", "G-BA": "With cost evidence"}
EVIDENCE_COLUMN = "Evidence beyond the verdict"
_NO_TEXT = {"", "nan", "none", "<na>", "—", "-"}


@st.cache_data(show_spinner=False)
def evidence_sources(agency, version):
    """{kind: appraisal IDs} for the evidence a decision can carry beyond its
    verdict and description, whatever the search. Cached per data version."""
    def ids(frame):
        if frame is None or not len(frame) or "appraisal_id" not in frame.columns:
            return frozenset()
        return frozenset(frame["appraisal_id"].astype(str).str.strip())

    out = {}
    if agency == "HAS":
        # the CEESP's avis d'efficience, read as pages and findings
        out["ceesp_text"] = (ids(load_agency_sheet("Economic_Findings", version))
                             | ids(load_agency_sheet("HAS_Economic_Pages", version)))
        designs = {}
        try:
            if batch_screen is not None and hasattr(batch_screen, "_json_store"):
                designs = batch_screen._json_store("has_design.json") or {}
        except Exception:
            designs = {}
        out["design"] = frozenset(
            re.sub(r"[^A-Za-z0-9]+", "", str(k)).upper() for k, v in designs.items()
            if isinstance(v, dict) and (v.get("study_design") or v.get("phases")
                                        or v.get("patients_enrolled") is not None or v.get("quote")))
    elif agency == "G-BA":
        sub = load_agency_sheet("GBA_Subgroups", version)
        cols = [c for c in ("mortality", "morbidity", "quality_of_life", "adverse_events")
                if sub is not None and c in sub.columns]
        if cols:
            filled = sub[cols].apply(lambda c: ~c.astype(str).str.strip().str.lower().isin(_NO_TEXT))
            out["endpoints"] = frozenset(sub.loc[filled.any(axis=1), "appraisal_id"]
                                         .astype(str).str.strip())
    return out


def evidence_labels(agency, version, results):
    """For each decision, what it carries beyond the verdict and description,
    as short labels joined by ' · ' ('' when nothing): the CEESP's economic
    opinion, extracted endpoints and study design for HAS; cost evidence and
    endpoint findings for the G-BA."""
    if agency not in ("HAS", "G-BA") or results is None or not len(results):
        return pd.Series("", index=getattr(results, "index", None), dtype=object)
    src = evidence_sources(agency, version)
    ids = results["appraisal_id"].astype(str).str.strip()
    labels = []
    if agency == "HAS":
        structured, with_icer = has_econ_panel.appraisal_ids(), has_econ_panel.ids_with_icer()
        counts = [0] * len(results)
        try:
            found = hep.endpoint_counts(load_has_endpoints(version))
            column = hep.counts_for_frame(found, results) if found else None
            if column is not None:
                counts = list(column.to_numpy())
        except Exception:
            pass
        for aid, n in zip(ids, counts):
            bits = []
            if aid in with_icer:
                bits.append("CEESP ICER")
            elif aid in structured:
                bits.append("CEESP opinion")
            elif aid in src.get("ceesp_text", ()):
                bits.append("CEESP opinion text")
            try:
                n = int(n)
            except (TypeError, ValueError):
                n = 0
            if n > 0:
                bits.append(f"{n} endpoint{'s' if n != 1 else ''}")
            if re.sub(r"[^A-Za-z0-9]+", "", aid).upper() in src.get("design", ()):
                bits.append("Study design")
            labels.append(" · ".join(bits))
    else:
        full = gba_cost_panel.appraisal_ids()
        try:
            checked = gba_checked_cost_ids(version)
        except Exception:
            checked = frozenset()
        for aid in ids:
            bits = []
            if aid in full:
                bits.append("Full cost evidence")
            elif aid in checked:
                bits.append("Checked cost table")
            if aid in src.get("endpoints", ()):
                bits.append("Endpoint findings")
            labels.append(" · ".join(bits))
    return pd.Series(labels, index=results.index, dtype=object)


def render_evidence_filter(agency, slug, results, labels):
    """All decisions, those with any evidence beyond the verdict, or those
    with the agency's economic evidence: (kept results, note for the header)."""
    if agency not in EVIDENCE_FOCUS or not len(results):
        return results, None
    focus = EVIDENCE_FOCUS[agency]
    has_any = labels.astype(str) != ""
    in_focus = labels.astype(str).str.contains("CEESP" if agency == "HAS" else "cost evidence|cost table",
                                               regex=True)
    counts = {EVIDENCE_ALL: len(results), EVIDENCE_ANY: int(has_any.sum()), focus: int(in_focus.sum())}
    options = [EVIDENCE_ALL, EVIDENCE_ANY, focus]
    key = f"w_{slug}_evidence"
    if st.session_state.get(key) not in options:
        st.session_state[key] = EVIDENCE_ALL
    what = ("the CEESP's economic opinion (structured, or its text), extracted clinical "
            "endpoints, or the study design" if agency == "HAS" else
            "full or checked cost evidence, or endpoint findings")
    choice = st.radio("Show", options, key=key, horizontal=True,
                      format_func=lambda o: f"{o} ({counts[o]:,})",
                      help=f"Evidence beyond the verdict and description: {what}. The "
                           f"'{EVIDENCE_COLUMN}' column of the decisions table says which "
                           "each decision has.")
    if choice == EVIDENCE_ANY:
        kept = results[has_any]
    elif choice == focus:
        kept = results[in_focus]
    else:
        return results, None
    return kept, f"Showing the {len(kept):,} of {len(results):,} {choice[0].lower() + choice[1:]}."


def _structured_on(query):
    """The structured-evidence filter's setting, False when it is off: the G-BA
    tick box stores True or False, the HAS choice one of CEESP_CHOICES."""
    value = query.get("structured")
    return value if value not in (None, False, "", CEESP_ANY) else False


def render_agency_explorer(agency, frame):
    """
    The search form. Nothing is filtered until Search is pressed, so ticking
    several boxes doesn't rerun the page each time; the submitted search is
    kept in session state and drives every results section below.
    """
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    st.subheader("🔎 HTA Evidence Explorer")
    st.caption(
        f"Search the {len(frame):,} {agency} {cfg['noun']} by drug, condition or therapy area. "
        f"English, {cfg['language']} and abbreviations all work — e.g. "
        f"{cfg['search_examples']}. Leave everything blank to see every {cfg['noun'][:-1]}, "
        f"newest first.")

    area_counts = Counter(a for areas in frame["_areas"] for a in areas)
    area_options = [a for a in AREA_ORDER if area_counts.get(a)]
    outcome_counts = frame["outcome"].value_counts().to_dict()
    outcome_options = outcome_order(agency, frame)
    procedure_counts = frame["procedure_type"].value_counts().to_dict()
    procedure_options = [p for p in cfg["procedure_order"] if procedure_counts.get(p)]
    years = frame["year"].dropna()
    year_bounds = (int(years.min()), int(years.max())) if len(years) else None
    if year_bounds and year_bounds[0] < year_bounds[1]:
        init_range_state(_explorer_key(slug, "years"), *year_bounds)

    with st.form(f"{slug}_explorer_form"):
        c1, c2 = st.columns(2)
        c1.text_input(
            "Drug or active substance", key=_explorer_key(slug, "drug"),
            placeholder="e.g. pembrolizumab or Keytruda",
            help="Optional. INN or brand name; combination regimens match on any of their "
                 "active substances.")
        c2.text_input(
            "Condition or keyword", key=_explorer_key(slug, "condition"),
            placeholder=cfg["condition_placeholder"],
            help=f"Optional. English terms are translated to the {cfg['language']} used in "
                 f"the {agency} records, so 'breast cancer' also finds "
                 + ("'Mammakarzinom'." if agency == "G-BA" else "'cancer du sein'."))
        st.pills(
            "Therapy areas — tick to narrow (none ticked = all areas)", area_options,
            selection_mode="multi", format_func=_counted(area_counts),
            key=_explorer_key(slug, "areas"),
            help="One English vocabulary shared with the NICE and "
                 + ("HAS" if agency == "G-BA" else "G-BA") + " pages. A decision filed under "
                 "several areas counts in each.")
        st.pills(
            "Outcomes — tick to narrow (none ticked = all outcomes)", outcome_options,
            selection_mode="multi", format_func=_counted(outcome_counts),
            key=_explorer_key(slug, "outcomes"))
        st.pills(
            "Procedure type — tick to narrow (none ticked = all)", procedure_options,
            selection_mode="multi", format_func=_counted(procedure_counts),
            key=_explorer_key(slug, "procedures"),
            help=("New indication and re-assessment are read from the procedure title; "
                  "everything else is a standard benefit assessment." if agency == "G-BA"
                  else "HAS records ~700 free-text procedure names; these are the kinds "
                       "of procedure behind them. Tick First listing and Extension of "
                       "indication to leave out routine renewals."))
        _evidence_options = evidence_filter.options_for(agency)
        if _evidence_options:
            st.pills(
                "Evidence available — tick to narrow (none ticked = all)",
                _evidence_options, selection_mode="multi",
                format_func=_counted(evidence_filter.counts_for(agency)),
                key=_explorer_key(slug, "evidence"),
                help=evidence_filter.help_for(agency))
        if agency in STRUCTURED_FILTER:
            # Nothing in here may raise: inside the form, an error would also
            # cost the form its Search button.
            ids = frame["appraisal_id"].astype(str).str.strip()
            try:
                with_evidence = structured_ids(agency, data_version())
                with_icer = (structured_ids(agency, data_version(), CEESP_ICER)
                             if agency == "HAS" else frozenset())
            except Exception:
                with_evidence = with_icer = frozenset()
            on_page = int(ids.isin(with_evidence).sum())
            key = _explorer_key(slug, "structured")
            if on_page and agency == "HAS":
                if st.session_state.get(key) not in CEESP_CHOICES:   # an older tick box
                    st.session_state[key] = CEESP_OPINION if st.session_state.get(key) else CEESP_ANY
                counts = {CEESP_OPINION: on_page, CEESP_ICER: int(ids.isin(with_icer).sum())}
                st.radio("💶 CEESP economic evidence", CEESP_CHOICES, key=key, horizontal=True,
                         format_func=lambda c: c if c == CEESP_ANY else f"{c} · {counts[c]:,}",
                         help=CEESP_HELP)
            elif on_page:
                try:
                    full = int(ids.isin(structured_ids(agency, data_version(), GBA_FULL)).sum())
                except Exception:
                    full = 0
                if full:
                    if st.session_state.get(key) not in GBA_CHOICES:   # an older tick box
                        st.session_state[key] = GBA_CHECKED if st.session_state.get(key) else CEESP_ANY
                    counts = {GBA_CHECKED: on_page, GBA_FULL: full}
                    st.radio("€ G-BA cost evidence", GBA_CHOICES, key=key, horizontal=True,
                             format_func=lambda c: c if c == CEESP_ANY else f"{c} · {counts[c]:,}",
                             help=GBA_HELP)
                else:
                    if not isinstance(st.session_state.get(key, False), bool):
                        st.session_state[key] = False
                    label, tip = STRUCTURED_FILTER[agency]
                    st.checkbox(f"{label} · {on_page:,}", key=key, help=tip)
        c3, c4 = st.columns([3, 2])
        with c3:
            if year_bounds and year_bounds[0] < year_bounds[1]:
                st.slider("Decision years", min_value=year_bounds[0],
                          max_value=year_bounds[1], step=1, key=_explorer_key(slug, "years"))
        with c4:
            if agency == "G-BA" and frame["orphan"].notna().any():
                st.session_state.setdefault(_explorer_key(slug, "orphan"), "All")
                st.radio("Orphan drugs", ["All", "Orphan only", "Non-orphan only"],
                         horizontal=True, key=_explorer_key(slug, "orphan"))
        b1, b2, _ = st.columns([1, 1, 4])
        submitted = b1.form_submit_button("🔎 Search", type="primary", width="stretch")
        b2.form_submit_button("Clear", on_click=_clear_agency_search, args=(slug,),
                              width="stretch")

    limiter.render_quota()

    if submitted:
        allowed, _remaining, wait = limiter.consume()
        if allowed:
            st.session_state[f"{slug}_query"] = {
                field: st.session_state.get(_explorer_key(slug, field))
                for field in EXPLORER_FIELDS}
            # A new search opens on its decisions, not the last section viewed.
            st.session_state[f"w_{slug}_section"] = RESULTS_SECTIONS[0]
        else:
            limiter.block_message(wait)
    return st.session_state.get(f"{slug}_query") or {}


def run_agency_search(agency, frame, query):
    """
    The records a search finds, most relevant first, with _score and _why.

    Filters (areas, outcomes, procedure types, years, orphan status) narrow;
    drug and condition terms must match; qualifiers and recency only rank. A
    drug match counts most, then a condition named in the record's own title,
    indication or category, then one found only in the decision wording or
    reasoning. With no drug or condition the newest decisions come first.
    """
    result = frame
    areas = set(query.get("areas") or [])
    if areas:
        result = result[result["_areas"].map(lambda values: bool(areas & set(values)))]
    if query.get("outcomes"):
        result = result[result["outcome"].isin(query["outcomes"])]
    if query.get("procedures"):
        result = result[result["procedure_type"].isin(query["procedures"])]
    _evidence_ids = evidence_filter.ids_for(agency, query.get("evidence"))
    if _evidence_ids is not None:
        result = result[result["appraisal_id"].astype(str).str.strip()
                        .isin(_evidence_ids)]
    years = query.get("years")
    if years and len(years) == 2 and result["year"].notna().any():
        lo, hi = int(years[0]), int(years[1])
        bounds = (int(frame["year"].min()), int(frame["year"].max()))
        if (lo, hi) != bounds:
            result = result[result["year"].between(lo, hi)]
    orphan = query.get("orphan")
    if orphan == "Orphan only":
        result = result[result["orphan"].eq("Yes")]
    elif orphan == "Non-orphan only":
        result = result[result["orphan"].eq("No")]

    score = pd.Series(0.0, index=result.index)
    why = pd.Series("", index=result.index)
    drug = _fold(query.get("drug"))
    if drug:
        # Ranked by where the drug appears: as the record's own active
        # substance or brand first — for a combination query, more of the named
        # substances ranks higher — then merely mentioned (as a partner or prior
        # therapy) in the indication or decision text.
        keys = molecule_set(query.get("drug"))
        own_share = (result["_molecules"].map(lambda m: len(m & keys) / len(keys))
                     if keys else pd.Series(0.0, index=result.index))
        name_hit = result["_drug_text"].str.contains(_term_pattern(drug), regex=True)
        own = (own_share > 0) | name_hit
        pattern = _any_term_regex([drug] + [k for k in keys if len(k) > 4])
        mentioned = ~own & (result["_primary_text"].str.contains(pattern, regex=True)
                            | result["_secondary_text"].str.contains(pattern, regex=True))
        hit = own | mentioned
        result, score, why = result[hit], score[hit], why[hit]
        own_share, name_hit, own = own_share[hit], name_hit[hit], own[hit]
        score = score + own.map({True: 80, False: 30}) + own_share * 40 + name_hit * 10
        why = why + own.map({True: "Drug", False: "Drug (mentioned)"})
        # A combination query ('nivolumab + ipilimumab') ranks records naming
        # more of its substances anywhere — G-BA often lists only the assessed
        # drug as the substance and the partner in the indication.
        parts = [p.strip() for p in _MOLECULE_SEPARATORS.split(drug) if len(p.strip()) >= 4]
        if len(parts) > 1:
            for part in parts:
                pattern = _term_pattern(_inn_stem(part))
                score = score + (result["_primary_text"].str.contains(pattern, regex=True)
                                 | result["_secondary_text"].str.contains(pattern, regex=True)) * 15

    groups, labels, extra = expand_condition_query(agency, query.get("condition"))
    if groups:
        in_primary = pd.Series(True, index=result.index)
        matched = pd.Series(True, index=result.index)
        for terms in groups:
            pattern = _any_term_regex(terms)
            primary = result["_primary_text"].str.contains(pattern, regex=True)
            secondary = result["_secondary_text"].str.contains(pattern, regex=True)
            matched &= primary | secondary
            in_primary &= primary
        result, score, why = result[matched], score[matched], why[matched]
        in_primary = in_primary[matched]
        score = score + in_primary.map({True: 60, False: 25})
        joiner = why.map(lambda w: " + " if w else "")
        why = why + joiner + in_primary.map({True: "Condition",
                                             False: "Condition (in decision text)"})
    for word in extra:
        pattern = _term_pattern(word)
        score = score + result["_primary_text"].str.contains(pattern, regex=True) * 5 \
                      + result["_secondary_text"].str.contains(pattern, regex=True) * 2

    dated = result["decision_dt"]
    if dated.notna().any():
        lo, hi = dated.min(), dated.max()
        span = max((hi - lo).days, 1)
        score = score + ((dated - lo).dt.days / span * 10).fillna(0)
    result = result.assign(_score=score, _why=why)
    return result.sort_values(["_score", "decision_dt"], ascending=[False, False],
                              na_position="last", kind="stable"), labels


def _query_key(query):
    """A hashable, order-stable form of the submitted search."""
    key = []
    for field in EXPLORER_FIELDS:
        value = query.get(field)
        if isinstance(value, (list, tuple)):
            value = tuple(value)
        elif isinstance(value, str):
            value = value.strip() or None
        key.append((field, value))
    return tuple(key)


@st.cache_data(max_entries=64)
def _search_ranking(agency, version, query_key):
    """Cached result of one search: (row index, score, why, condition labels).
    Only the ranking is cached, not the rows, so a hit costs a slice of the
    already-cached frame. A condition search over the 12k HAS records takes up
    to ~1s, and without this it would repeat on every click in the results."""
    frame = prepare_agency_frame(agency, version)
    ranked, labels = run_agency_search(agency, frame, dict(query_key))
    return (list(ranked.index), ranked["_score"].tolist(), ranked["_why"].tolist(), labels)


def cached_agency_search(agency, version, query):
    frame = prepare_agency_frame(agency, version)
    index, score, why, labels = _search_ranking(agency, version, _query_key(query))
    results = frame.loc[index].assign(_score=score, _why=why)
    return results, labels


def describe_query(agency, query, labels, frame=None):
    """One line saying what was searched, including how the condition was read."""
    parts = []
    if _text(query.get("drug")):
        parts.append(f"drug **{_md_safe(query['drug'].strip())}**")
    if _text(query.get("condition")):
        read_as = (f" (read as: {', '.join(labels)})" if labels else "")
        parts.append(f"condition **{_md_safe(query['condition'].strip())}**{read_as}")
    for field, label in (("areas", "areas"), ("outcomes", "outcomes"),
                         ("evidence", "evidence"),
                         ("procedures", "procedure types")):
        if query.get(field):
            parts.append(f"{label}: {', '.join(query[field])}")
    years = query.get("years")
    full = ((int(frame["year"].min()), int(frame["year"].max()))
            if frame is not None and frame["year"].notna().any() else None)
    if years and len(years) == 2 and tuple(int(y) for y in years) != full:
        parts.append(f"years {years[0]}–{years[1]}")
    if query.get("orphan") and query["orphan"] != "All":
        parts.append(query["orphan"].lower())
    structured = _structured_on(query)
    if structured:
        parts.append("with full cost evidence" if structured == GBA_FULL
                     else "with a fully checked cost table" if agency != "HAS"
                     else "with a CEESP base-case ICER" if structured == CEESP_ICER
                     else "with a structured CEESP economic opinion")
    return " · ".join(parts)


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

def _anthropic_api_key():
    try:
        return st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:
        # No secrets.toml at all is the normal state before chat is configured.
        return None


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


@st.cache_resource(show_spinner=False)
def load_pico_data(version, schema):
    """Frames the PICO panel matches against. `schema` is pico_simulator's
    own version marker, so changing that module invalidates this cache
    rather than serving a dict built by the previous version."""
    return _pico_sim.load()


@st.cache_data(show_spinner=False)
def load_pico_comparators(version, schema):
    """HAS_Recent.comparator is empty, so the French comparators come from
    the endpoint extraction instead."""
    return _pico_sim.has_comparators()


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


# ── Your own list (CSV / Excel) on an agency page ────────────────────────────
# The list a person would give "Screen a list", applied to one agency's page:
# each row (a drug, a drug and an indication, or an appraisal ID) is matched
# to this agency's decisions, and everything on the page — decisions,
# analysis, evidence, PICO, the chat — then covers exactly those. The file is
# held in session memory only, so the same list carries from the G-BA page to
# the HAS page and back, and is gone when the session ends.

LIST_STATE = "_agency_list"      # {"name", "data", "sig"}: session memory only
LIST_OWNER = "_agency_list_owner"
LIST_NONCE = "_agency_list_nonce"
_ID_PREFIXES = ("D", "GBAPROC", "GBA", "CT", "CTAP", "HASC", "HASP", "AP", "TA", "HST", "GIDTA")


def _id_norm(value):
    """'D-080', 'd80' and 'D 080' all read as D80; 'HAS-c_398948' as HASC398948."""
    s = re.sub(r"[\s\-_]", "", str(value or "").upper())
    s = re.sub(r"(?<=[A-Z])0+(?=\d)", "", s)
    m = re.fullmatch(r"([A-Z]+)(\d+)", s)
    return s if m and m.group(1) in _ID_PREFIXES else None


def _read_list(name, data):
    buffer = io.BytesIO(data)
    if batch_screen is not None and hasattr(batch_screen, "read_table"):
        return batch_screen.read_table(buffer, name)
    frame = (pd.read_excel(buffer, dtype=str)
             if str(name).lower().endswith((".xlsx", ".xlsm", ".xls"))
             else pd.read_csv(buffer, dtype=str))
    frame = frame.fillna("")
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame


def _guess_list_columns(table):
    if batch_screen is not None and hasattr(batch_screen, "guess_columns"):
        return batch_screen.guess_columns(table)
    return {"molecule": table.columns[0] if len(table.columns) else "",
            "indication": "", "appraisal_id": ""}


@st.cache_data(show_spinner="Matching your list…")
def match_agency_list(agency, version, table, molecule_col, indication_col, id_col, strict):
    """(row index of each matched decision, in list order; one report row per
    list row). A drug matches the decisions whose own active substance or
    brand it is — not ones that merely mention it. With an indication, the
    drug's decisions are narrowed by the page's own condition search (English
    terms find German and French text); if none match, the drug's decisions
    are kept and flagged, unless strict."""
    frame = prepare_agency_frame(agency, version)
    by_id, by_key = {}, {}
    for idx, aid, molecules in zip(frame.index, frame["appraisal_id"], frame["_molecules"]):
        norm = _id_norm(aid)
        if norm:
            by_id.setdefault(norm, []).append(idx)
        for key in molecules:
            by_key.setdefault(key, []).append(idx)
    newest = frame["decision_dt"]

    order, seen, report = [], set(), []
    for pos, (_, r) in enumerate(table.iterrows(), start=1):
        drug = _text(r.get(molecule_col)) if molecule_col else None
        indication = _text(r.get(indication_col)) if indication_col else None
        ident = _text(r.get(id_col)) if id_col else None
        if not ident and drug and _id_norm(drug):
            ident, drug = drug, None
        if not (drug or ident):
            continue
        hits, how = [], "Not found"
        if ident:
            norm = _id_norm(ident)
            hits = list(by_id.get(norm, [])) if norm else []
            if hits:
                how = "Appraisal ID"
            elif norm and norm.startswith(("TA", "HST", "GIDTA")):
                how = f"NICE ID — {NICE_LOCKED_MESSAGE.lower()}" if NICE_LOCKED else "NICE ID"
            else:
                how = f"ID not at the {agency}"
        else:
            own = {i for key in molecule_set(drug) for i in by_key.get(key, ())}
            folded = _fold(drug)
            if folded and len(folded) >= 4:
                own |= set(frame.index[frame["_drug_text"].str.contains(
                    _term_pattern(folded), regex=True)])
            own = sorted(own, key=lambda i: newest.get(i, pd.NaT), reverse=True)
            if own and indication:
                ranked, _ = run_agency_search(agency, frame.loc[own], {"condition": indication})
                if len(ranked):
                    hits, how = list(ranked.index), "Drug + indication"
                elif not strict:
                    hits, how = own, "Drug only — indication not matched"
                else:
                    how = "Drug found, indication not matched"
            elif own:
                hits, how = own, "Drug"
        for i in hits:
            if i not in seen:
                seen.add(i)
                order.append(i)
        ids = [str(frame.at[i, "appraisal_id"]) for i in hits]
        report.append({"Row": pos, "Your drug": drug or "", "Your indication": indication or "",
                       "Your ID": ident or "", "Found": len(hits), "Matched on": how,
                       "Decisions": ", ".join(ids[:15]) + (" …" if len(ids) > 15 else "")})
    return order, pd.DataFrame(report)


def _list_report_xlsx(report):
    buffer = io.BytesIO()
    report.to_excel(buffer, index=False, sheet_name="List report")
    return buffer.getvalue()


def render_agency_list(agency, version):
    """The upload box under the Explorer. Returns (row indices, report, file
    name) when a list is in use, else None."""
    cfg = AGENCY_CONFIG[agency]
    slug = cfg["slug"]
    stored = st.session_state.get(LIST_STATE)
    owner = st.session_state.get(LIST_OWNER)
    nonce = st.session_state.get(LIST_NONCE, 0)
    with st.expander("📄 Your own list — Excel or CSV", expanded=bool(stored)):
        st.caption(
            f"Upload the drugs you care about — with indications or appraisal IDs if "
            f"you have them — and the page shows exactly the {cfg['noun']} the "
            f"{agency} has for them. The same list carries over to the "
            f"{'HAS' if agency == 'G-BA' else 'G-BA'} page. Read into memory for this "
            f"session only; never written to disk or logged.")
        upload = st.file_uploader("Upload a CSV or Excel list", type=["csv", "xlsx", "xlsm"],
                                  key=f"{slug}_list_file_{nonce}",
                                  label_visibility="collapsed")
        if upload is not None:
            data = upload.getvalue()
            sig = hashlib.sha1(data).hexdigest()[:12]
            if not stored or stored.get("sig") != sig:
                stored = {"name": upload.name, "data": data, "sig": sig}
                st.session_state[LIST_STATE] = stored
            st.session_state[LIST_OWNER] = slug
        elif owner == slug and stored:
            # Cleared with the uploader's own × on the page it was added on.
            st.session_state.pop(LIST_STATE, None)
            st.session_state.pop(LIST_OWNER, None)
            stored = None
        elif owner and owner != slug:
            # That page's uploader is gone; the list itself stays.
            st.session_state.pop(LIST_OWNER, None)
        if not stored:
            return None
        try:
            table = _read_list(stored["name"], stored["data"])
        except Exception as exc:
            st.warning(f"Could not read {stored['name']}: {type(exc).__name__}: {exc}")
            return None
        if table.empty:
            st.warning(f"{stored['name']} has no rows.")
            return None

        guess = _guess_list_columns(table)
        options = ["(none)"] + list(table.columns)
        picked = {}
        columns = st.columns(3)
        for col, (field, label, help_text) in zip(columns, (
                ("molecule", "Drug column", "INN or brand name. Appraisal IDs in this "
                                            "column are recognised by their shape."),
                ("indication", "Indication column (optional)",
                 "Narrows a drug appraised for several diseases to the one on your "
                 "list. English is fine on both pages."),
                ("appraisal_id", "Appraisal ID column (optional)",
                 "D-1239, CT-15634, HAS-c_398948 …"))):
            key = f"w_list_{field}_{stored['sig']}"
            if st.session_state.get(key) not in options:
                st.session_state[key] = guess.get(field) or "(none)"
            choice = col.selectbox(label, options, key=key, help=help_text)
            picked[field] = "" if choice == "(none)" else choice
        st.session_state.setdefault("w_list_strict", False)
        strict = st.checkbox("Only decisions that match the indication as well",
                             key="w_list_strict",
                             help="Off: a drug whose indication isn't found keeps all its "
                                  "decisions, flagged in the report. On: it is left out.")
        if not (picked["molecule"] or picked["appraisal_id"]):
            st.info("Pick the column that holds the drug names or appraisal IDs.")
            return None

        order, report = match_agency_list(agency, version, table, picked["molecule"],
                                          picked["indication"], picked["appraisal_id"], strict)
        found = int((report["Found"] > 0).sum()) if len(report) else 0
        st.markdown(f"**{found:,} of {len(report):,}** list rows found at the {agency} — "
                    f"**{len(order):,}** {cfg['noun']} below.")
        if len(report):
            st.dataframe(report, hide_index=True, width="stretch",
                         height=min(36 * (len(report) + 1) + 4, 320))
        a, b = st.columns([3, 1])
        a.download_button("Download the list report (.xlsx)", data=_list_report_xlsx(report),
                          file_name=f"{slug}_list_report.xlsx", key=f"{slug}_list_download")
        if b.button("Remove list", key=f"{slug}_list_remove", width="stretch"):
            st.session_state.pop(LIST_STATE, None)
            st.session_state.pop(LIST_OWNER, None)
            st.session_state[LIST_NONCE] = nonce + 1
            st.rerun()
    return order, report, stored["name"]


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


# ── HTA body switcher ────────────────────────────────────────────────────────
# Rendered first so it sits at the top of the sidebar. The NICE page below is
# the original script; the other agencies render their own page and stop the
# run here, so none of the NICE code executes for them.

_VIEW = render_view_switcher()
if _VIEW.endswith("PICO precedent"):
    render_pico_page()
    st.stop()
if _VIEW.endswith("Screen a list"):
    render_batch_page()
    st.stop()

HTA_BODY = render_agency_switcher()
# While NICE is locked the NICE page below never runs: every visit lands on
# an agency page (the G-BA by default) and stops here.
if NICE_LOCKED or HTA_BODY != "NICE":
    render_agency_view("G-BA" if HTA_BODY == "NICE" else HTA_BODY)
    st.stop()


# Header

st.title(f"💊 {PRODUCT_NAME}")
st.markdown("*NICE, G-BA and HAS appraisals — comparators, decisions and "
            "the passages behind them*")
# "Complete NICE database" was an overclaim: these are the pharmaceutical
# technology appraisals, not NICE's diagnostics, medtech, interventional
# procedures or guidelines. The counts are per agency, and each is what the
# corpus holds rather than what the agency has published.
_counts = [f"{TOTAL_ROWS:,} NICE pharmaceutical technology appraisals"]
for _label, _key in (("G-BA", "gba"), ("HAS", "has")):
    try:
        _frame = load_pico_data(data_version(),
                                getattr(_pico_sim, "SCHEMA", 0))[_key]
        _counts.append(f"{len(_frame):,} {_label}")
    except Exception:
        pass
st.caption(" · ".join(_counts))
st.caption(NOT_AFFILIATED)

tagged_total = int(df["line_of_therapy"].notna().sum())
with st.expander("Scope & coverage — read before benchmarking"):
    tagged_areas = (
        df[df["line_of_therapy"].notna()]["therapeutic_area"]
        .value_counts()
        .drop(labels=["Other / Multiple therapy areas"], errors="ignore")
        .head(5).index.tolist()
    )
    st.markdown(f"""
This tool operates at two levels of depth.

**Precedent browsing** works across all **{TOTAL_ROWS:,}** appraisals — search,
filter, decision history, rejection reasoning, and links to NICE guidance.

**Weighted similarity benchmarking** requires structured tags (line of therapy,
mechanism of action, biomarker, comparator type). These are currently populated
for **{tagged_total}** appraisals, concentrated in {', '.join(tagged_areas)}.
Outside those areas, the tool falls back to indication-keyword retrieval and says so.
Where a row has been through this tagging process, the specific basis for each tag
is available — look for "How this row's similarity tags were assigned" wherever
that appraisal appears.

**Curated reliability approach:** rather than relying solely on automated AI extraction
at scale, this dataset uses a curated review layer for key appraisal fields and retains
source/provenance information where available. Automated extraction is treated as a
starting point, not verification in itself. The aim is to prioritise traceability and
auditability over maximising the number of fields extracted automatically.

**Disease area (Therapy Area filter):** this classification covers all
{TOTAL_ROWS:,} rows and predates the tagging pass above — it isn't independently
documented in this dataset. Treat it as a useful first-pass filter rather than a
verified clinical classification, and cross-check against the indication text or
the linked NICE guidance for anything you're relying on.

**Guidance status:** {int((df['guidance_status'] == 'Replaced / withdrawn').sum())}
appraisals have an explicit note that they were later replaced or withdrawn, and
{int((df['guidance_status'] == 'Current').sum())} are confirmed still current.
The remaining {int((df['guidance_status'] == 'Not checked').sum())} were never
checked for supersession — the sidebar filter hides only the confirmed-replaced
set by default, since "not checked" and "confirmed current" are different claims.

**Published ICERs** exist for **{int(df['icer_lower'].notna().sum())}** appraisals.
Most modern NICE appraisals withhold cost-effectiveness results under confidential
commercial arrangements. Where that applies, the numeric field is deliberately left
empty and the qualitative position is recorded separately — a NICE threshold is
never encoded as if it were an observed ICER.
    """)
    log = load_enrichment_log(data_version())
    if log is not None:
        st.markdown("**Enrichment log**")
        # Cast to string: the log mixes counts and words ('Present') in one
        # column, which Arrow cannot serialise as a single type.
        st.dataframe(log.astype(str), width="stretch", hide_index=True)

st.divider()


# Sidebar filters

st.sidebar.title("🔍 Filters")

search = st.sidebar.text_input(
    "Search",
    placeholder="Drug, brand, indication or TA ID",
    help="Searches generic name, brand name, indication and appraisal ID.",
    key="w_nice_search",
)

therapeutic_areas = sorted(df["therapeutic_area"].dropna().astype(str).unique())
selected_areas = st.sidebar.multiselect(
    "Therapy / disease area", therapeutic_areas,
    help="Leave empty to include all areas.",
    key="w_nice_areas",
)

decisions = sorted(df["decision_simple"].dropna().astype(str).unique(), key=str.lower)
selected_decisions = st.sidebar.multiselect(
    "Decision", decisions, help="Leave empty to include all decisions.",
    key="w_nice_decisions",
)

st.session_state.setdefault("w_nice_hide_replaced", True)
hide_replaced = st.sidebar.checkbox(
    "Hide replaced / withdrawn guidance",
    key="w_nice_hide_replaced",
    help=(
        f"{int((df['guidance_status'] == 'Replaced / withdrawn').sum())} appraisals have an "
        f"explicit replacement or withdrawal note and are hidden by default. "
        f"{int((df['guidance_status'] == 'Not checked').sum())} appraisals were never checked "
        f"for supersession — these stay visible either way, since 'not checked' isn't the same "
        f"claim as 'confirmed current.'"
    ),
)

year_min = int(df["year_start"].min())
year_max = int(df["year_start"].max())
init_range_state("w_nice_years", year_min, year_max)
year_range = st.sidebar.slider(
    "Appraisal year range", min_value=year_min, max_value=year_max,
    step=1, key="w_nice_years",
    help="NICE fiscal years, mapped to their start year (2024/25 shows as 2024).",
)

st.sidebar.caption(
    f"Showing {year_range[0]}–{year_range[1]}. "
    "Use the handles to select a span such as the last five years."
)

filtered_df = df.copy()
if search:
    needle = re.sub(r"\s+", " ", search.strip().lower())
    filtered_df = filtered_df[
        filtered_df["search_blob"].str.contains(needle, case=False, na=False, regex=False)
    ]
if selected_areas:
    filtered_df = filtered_df[filtered_df["therapeutic_area"].isin(selected_areas)]
if selected_decisions:
    filtered_df = filtered_df[filtered_df["decision_simple"].isin(selected_decisions)]
if hide_replaced:
    filtered_df = filtered_df[filtered_df["guidance_status"] != "Replaced / withdrawn"]
filtered_df = filtered_df[
    filtered_df["year_start"].between(year_range[0], year_range[1])
]

# Evidence attributes: attach first so the filters can offer only values that
# actually occur in the current result set, then narrow. Both are no-ops when
# evidence_attributes.json is absent.
filtered_df, _ev_matched = nice_attributes.attach(filtered_df)
_ev_selections, _ev_options = nice_attributes.sidebar_filters(
    filtered_df["appraisal_id"] if "appraisal_id" in filtered_df.columns else []
)
_ev_before = len(filtered_df)
filtered_df = nice_attributes.apply_filters(
    filtered_df, _ev_selections, **_ev_options
)


# Metrics — one card per decision category so they reconcile

st.metric("Total Appraisals", len(filtered_df))
metric_cols = st.columns(len(decisions))
for col, decision in zip(metric_cols, decisions):
    with col:
        st.metric(decision, int((filtered_df["decision_simple"] == decision).sum()))

if nice_attributes.available():
    _n_coded, _n_total = nice_attributes.coverage(filtered_df["appraisal_id"])
    _note = (f"Evidence attributes coded for {_n_coded} of these {_n_total} "
             f"appraisals.")
    if _ev_selections:
        _note += (f" Attribute filters narrowed {_ev_before} → "
                  f"{len(filtered_df)}.")
    _note += (" Values marked ~ are where two independent extraction passes "
              "disagreed — about 11% of cells, mostly the stance fields.")
    st.caption(_note)

st.divider()

if _ITC_READY:
    itc_chart.render(st, filtered_df["appraisal_id"].tolist(),
                     key="nice_itc",
                     title="Indirect comparison methods in these appraisals")
    st.divider()

export_cols = [c for c in filtered_df.columns if c != "search_blob"]
buffer = io.BytesIO()
filtered_df[export_cols].to_excel(buffer, index=False)
st.download_button(
    "📥 Download Filtered Results",
    data=buffer.getvalue(),
    file_name="nice_filtered.xlsx",
    mime=XLSX_MIME,
)

st.caption(f"Showing {len(filtered_df):,} of {TOTAL_ROWS:,} appraisals")

table_cols = ["appraisal_id", "drug_name", "brand_name", "indication",
              "therapeutic_area", "decision_simple", "year_label", "url"]
st.dataframe(
    filtered_df[table_cols].rename(columns={
        "appraisal_id": "TA ID",
        "drug_name": "Drug (INN)",
        "brand_name": "Brand",
        "indication": "Indication",
        "therapeutic_area": "Therapy Area",
        "decision_simple": "Decision",
        "year_label": "Year",
        "url": "NICE Link",
    }),
    width="stretch", hide_index=True,
)

st.divider()
st.subheader("📋 Drug Detail")
drug_options = sorted(filtered_df["drug_name"].dropna().unique().tolist())
if drug_options:
    selected_drug = st.selectbox("Select a drug", drug_options)
    render_nice_cross_agency(filtered_df[filtered_df["drug_name"] == selected_drug])
    for _, row in filtered_df[filtered_df["drug_name"] == selected_drug].iterrows():
        with st.expander(f"{row['appraisal_id']} - {row['indication']}"):
            c1, c2, c3 = st.columns(3)
            c1.metric("Decision", row["decision_simple"])
            c2.metric("Year", row["year_label"])
            c3.metric("Appraisal Type", row["appraisal_type"])
            brand = row.get("brand_name")
            if pd.notna(brand) and str(brand).strip().lower() != "not specified":
                st.caption(f"Brand name: {brand}")

            status_note = row.get("current_guidance_status")
            if row["guidance_status"] == "Replaced / withdrawn" and pd.notna(status_note):
                st.warning(f"Guidance status: {status_note}")
            elif row["guidance_status"] == "Current":
                st.caption("Guidance status: current — no replacement or withdrawal recorded.")
            else:
                st.caption("Guidance status: not checked for supersession in this dataset.")

            tag_basis = row.get("tag_basis")
            if pd.notna(tag_basis):
                with st.expander("How this row's similarity tags were assigned"):
                    st.caption(tag_basis)

            if pd.notna(row.get("rejection_reasoning")):
                st.caption(str(row["rejection_reasoning"])[:300])
            st.markdown(f"[View NICE Guidance]({row['url']})")
else:
    st.info("No appraisals match the current filters.")


# Analysis charts

st.divider()
st.subheader("📊 Analysis")


def _nice_extracted_for(appraisal_id):
    """Comparators pulled from the committee discussion for this appraisal."""
    try:
        data = load_pico_data(data_version(), getattr(_pico_sim, "SCHEMA", 0))
        store = data.get("nice_extracted") or {}
    except Exception:
        return []
    return store.get(str(appraisal_id).strip().upper()) or []


def render_nice_record(row):
    """The detail behind one appraisal, in the shape the G-BA record uses.

    Everything here was already in the dataset and never shown: the table
    gave drug, decision and indication, and a reader had to open NICE to
    learn the ICER, the comparator or why it was turned down."""
    aid = _text(row.get("appraisal_id"))
    title = " · ".join(x for x in (aid, _text(row.get("drug_name"))) if x)
    brand = _text(row.get("brand_name"))
    st.markdown(f"#### {_md_safe(title)}"
                + (f" ({_md_safe(brand)})" if brand else ""))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Decision", _text(row.get("decision_simple")) or "—")
    m2.metric("Year", _text(row.get("year_label")) or "—")
    m3.metric("Type", _text(row.get("appraisal_type")) or "—")
    m4.metric("Status", _text(row.get("current_guidance_status")) or "Current")

    indication = _text(row.get("indication"))
    if indication:
        st.markdown(f"**Indication** — {_md_safe(indication)}")

    # An ICER tile would read "—" on 97% of appraisals, which says the tool
    # failed to find a number rather than that NICE never recorded one here.
    # Shown as a line only where there is a figure.
    low, high = row.get("icer_lower"), row.get("icer_upper")
    low = low if pd.notna(low) else None
    high = high if pd.notna(high) else None
    if low or high:
        if low and high and low != high:
            figure = f"£{low:,.0f}–£{high:,.0f}"
        else:
            figure = f"£{(low or high):,.0f}"
        st.markdown(f"**ICER per QALY** — {figure}")

    st.markdown("**Comparator**")
    extracted = _nice_extracted_for(aid)
    if extracted:
        frame = pd.DataFrame([{
            "Comparator": item.get("comparator", ""),
            "Mentions": item.get("mentions", 0),
            "Ruled out": item.get("ruled_out", 0),
            "What the committee said": item.get("quote", ""),
            "Source": item.get("url", ""),
        } for item in extracted])
        st.dataframe(
            frame, hide_index=True, width="stretch",
            column_config={
                "Source": st.column_config.LinkColumn("Source",
                                                      display_text="Open ↗"),
                "What the committee said": st.column_config.TextColumn(
                    "What the committee said", width="large"),
                "Ruled out": st.column_config.NumberColumn(
                    "Ruled out", help="Times the committee named this "
                                      "therapy only to exclude it as a "
                                      "comparator.", format="%d"),
            })
        st.caption("Extracted from the committee discussion, not a NICE "
                   "database field. The quote is what it was read from.")
    else:
        field = _text(row.get("comparator"))
        kind = _text(row.get("comparator_type"))
        if field and not field.lower().startswith("see nice"):
            st.markdown(_md_safe(field) + (f" · _{_md_safe(kind)}_"
                                           if kind else ""))
        else:
            st.caption("No comparator identified in extracted data for this appraisal — its "
                       "committee discussion is not published in a form the "
                       "extraction can read.")

    reason = _text(row.get("primary_reason_category"))
    detail = (_text(row.get("rejection_reasoning"))
              or _text(row.get("detailed_reasoning")))
    short = _text(row.get("rejection_reason"))
    if reason or detail or short:
        st.markdown("**Why the committee decided this**")
        if reason:
            st.markdown(f"_{_md_safe(reason)}_")
        if short and short != reason:
            st.markdown(_md_safe(short))
        if detail:
            st.markdown(_md_safe(detail))

    restriction = _text(row.get("restriction_note")) or _text(
        row.get("restriction_type"))
    if restriction:
        st.markdown(f"**Restriction** — {_md_safe(restriction)}")

    economics = [x for x in (_text(row.get("economic_evidence_source")),
                             _text(row.get("icer_evidence_note")),
                             _text(row.get("high_cost_note"))) if x]
    if economics:
        with st.expander("Economic evidence"):
            for line in economics:
                st.markdown(_md_safe(line))

    provenance = [x for x in (_text(row.get("decision_reason_source_basis")),
                              _text(row.get("reasoning_verification")),
                              _text(row.get("tag_basis"))) if x]
    if provenance:
        with st.expander("Where this came from"):
            for line in provenance:
                st.markdown(_md_safe(line))

    links = []
    if _text(row.get("url")):
        links.append(f"[NICE guidance ↗]({_text(row['url'])})")
    if _text(row.get("committee_material_or_source_url")):
        links.append("[Committee material ↗]"
                     f"({_text(row['committee_material_or_source_url'])})")
    if links:
        st.markdown(" · ".join(links))


COLORS = {
    "Recommended": "#2ecc71",
    "Not Recommended": "#e74c3c",
    "Managed Access": "#f39c12",
    "Optimised": "#3498db",
    "Terminated": "#95a5a6",
    "Only in Research": "#9b59b6",
}

if filtered_df.empty:
    st.info("No data to chart with the current filters.")
else:
    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown("**Decision Breakdown**")
        st.plotly_chart(
            px.pie(filtered_df, names="decision_simple", color="decision_simple",
                   color_discrete_map=COLORS, hole=0.4),
            width="stretch",
        )

    with col_right:
        st.markdown("**Approvals Over Time**")
        # Sorted on numeric year_start, not the label string — otherwise
        # publication-dated rows sort alphabetically ahead of the fiscal years.
        yearly = (
            filtered_df[filtered_df["decision_simple"].isin(
                ["Recommended", "Not Recommended", "Managed Access", "Optimised"])]
            .groupby(["year_start", "year_label", "decision_simple"])
            .size().reset_index(name="count")
            .sort_values("year_start")
        )
        fig2 = px.line(yearly, x="year_label", y="count", color="decision_simple",
                       color_discrete_map=COLORS, markers=True)
        fig2.update_layout(
            xaxis_tickangle=-45,
            xaxis={"categoryorder": "array",
                   "categoryarray": yearly.sort_values("year_start")["year_label"].unique()},
        )
        st.plotly_chart(fig2, width="stretch")

    st.markdown("**Decision by Appraisal Type**")
    td = filtered_df.groupby(["appraisal_type", "decision_simple"]).size().reset_index(name="count")
    st.plotly_chart(
        px.bar(td, x="appraisal_type", y="count", color="decision_simple",
               color_discrete_map=COLORS, barmode="stack"),
        width="stretch",
    )


# HTA Evidence Explorer

st.divider()
st.subheader("🔎 HTA Evidence Explorer")
st.markdown(f"*Structured retrieval and synthesis of comparable NICE appraisals — "
            f"{TOTAL_ROWS:,} decisions indexed*")

col_a, col_b = st.columns(2)
with col_a:
    drug_name = st.text_input(
        "Drug Name (optional)", placeholder="e.g. Adagrasib",
        help="Leave blank to search for analogues by indication alone, without a named "
             "product in mind.",
        key="w_nice_drug_name")
    indication = st.text_input("Indication", placeholder="e.g. Advanced NSCLC",
                               key="w_nice_indication")
    st.session_state.setdefault("w_nice_icer_provided", True)
    icer_provided = st.checkbox(
        "I have an ICER estimate",
        help="Uncheck to search precedent first and see the ICER range achieved, "
             "without committing to a figure upfront.",
        key="w_nice_icer_provided")
    if icer_provided:
        st.session_state.setdefault("w_nice_icer_low", 50000)
        st.session_state.setdefault("w_nice_icer_high", 0)
        cost_col1, cost_col2 = st.columns(2)
        with cost_col1:
            estimated_cost_low = st.number_input(
                "Estimated ICER (£/QALY)", min_value=0, max_value=500000,
                step=5000, key="w_nice_icer_low")
        with cost_col2:
            estimated_cost_high = st.number_input(
                "Upper estimate (optional)", min_value=0, max_value=500000,
                step=5000, key="w_nice_icer_high",
                help="Leave at 0 for a single figure. Set above the lower estimate to "
                     "submit a range instead of one exact number.")
    else:
        estimated_cost_low = estimated_cost_high = None
        st.caption("No ICER entered — results will show comparable precedent and the "
                   "ICER range they achieved, without a risk-signal comparison.")
with col_b:
    st.session_state.setdefault("w_nice_eol", "No")
    end_of_life = st.radio("End of Life Indication?", ["Yes", "No", "Not specified"],
                           key="w_nice_eol")
    comparator = st.text_input("Main Comparator", placeholder="e.g. Docetaxel",
                               key="w_nice_comparator")
    appraisal_type = st.radio("Appraisal Type", ["STA", "MTA", "Not specified"],
                              key="w_nice_appraisal_type")
    keyword = st.text_input("Indication keyword for benchmarking",
                            placeholder="e.g. lung, breast, immunology, diabetes",
                            key="w_nice_keyword")
    st.caption("Abbreviations and phrases both work — 'NSCLC', 'Advanced NSCLC' and "
               "'non-small cell lung cancer' all resolve to the same retrieval set. "
               "Leave blank to search using the Indication field above instead.")

with st.expander("Advanced profile (improves similarity matching where tagged data is available)"):
    st.caption(
        f"Options are read from the Tag_Vocabulary sheet, so they always match the "
        f"tagged data exactly. {tagged_total} of {TOTAL_ROWS:,} appraisals carry these "
        f"tags — currently {', '.join(tagged_areas)}. Filling these in sharpens the "
        f"similarity score for those indications; elsewhere the tool falls back to "
        f"indication-keyword matching."
    )
    p1, p2 = st.columns(2)
    with p1:
        line_of_therapy_input = st.selectbox(
            "Line of therapy",
            vocab_options(VOCAB, "line_of_therapy",
                          ["Not specified", "First line", "Second line", "Third line+"]),
            key="w_nice_line_of_therapy")
        mechanism_input = st.selectbox(
            "Mechanism of action",
            vocab_options(VOCAB, "mechanism_of_action", ["Not specified"]),
            key="w_nice_mechanism")
        patient_population_size_input = st.selectbox(
            "Patient population size",
            vocab_options(VOCAB,"patient_population_size",["Not specified"]),
            key="w_nice_population_size")
    with p2:
        biomarker_input = st.selectbox(
            "Biomarker", vocab_options(VOCAB, "biomarker", ["Not specified"]),
            key="w_nice_biomarker")
        comparator_type_input = st.selectbox(
            "Comparator type",
            vocab_options(VOCAB, "comparator_type", ["Not specified"]),
            key="w_nice_comparator_type")

if "hta_query_ran" not in st.session_state:
    st.session_state.hta_query_ran = False
if "chat_signature" not in st.session_state:
    st.session_state.chat_signature = None
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

if st.button("Retrieve Comparable Appraisals", type="primary"):
    st.session_state.hta_query_ran = True
    # A genuinely new query resets the chat — its grounding data has changed.
    new_signature = (drug_name, indication, keyword, mechanism_input,
                      line_of_therapy_input, biomarker_input, comparator_type_input, patient_population_size_input)
    if new_signature != st.session_state.chat_signature:
        st.session_state.chat_history = []
        st.session_state.chat_signature = new_signature

if st.session_state.hta_query_ran:
    if not indication:
        st.warning("Please enter an indication.")
        st.stop()

    # 'Not specified' EOL status defaults to the standard threshold — flagged
    # explicitly rather than silently assuming end-of-life status either way.
    if end_of_life == "Yes":
        threshold = 50000
    else:
        threshold = 30000
    eol_unspecified = (end_of_life == "Not specified")

    # Single source of truth for how the submitted ICER (or its absence) is
    # displayed and compared. icer_provided (set by the checkbox above) gates
    # every verdict/threshold section below; estimated_cost stays a plain
    # number (the midpoint of a range, if one was given) so the existing
    # comparison math needs no further changes — only the sections that
    # render it to the user need to check icer_provided first.
    cost_is_range = bool(estimated_cost_high and estimated_cost_high > estimated_cost_low) \
        if icer_provided else False
    if icer_provided:
        estimated_cost = (
            (estimated_cost_low + estimated_cost_high) / 2 if cost_is_range
            else estimated_cost_low
        )
        cost_display = (f"£{estimated_cost_low:,}–£{estimated_cost_high:,}" if cost_is_range
                        else f"£{estimated_cost:,}")
    else:
        estimated_cost = 0
        cost_display = "Not provided"

    keyword_search, matched_synonym = resolve_keyword(keyword)
    used_indication_fallback = False
    if not keyword_search and indication:
        # The 'Indication' field is descriptive only and was never wired to
        # search — leaving 'keyword' blank meant benchmarking against the
        # ENTIRE database with no filter, which reads as "broken" to anyone
        # who assumed the Indication field itself was doing the searching.
        keyword_search, matched_synonym = resolve_keyword(indication)
        used_indication_fallback = True

    if keyword_search:
        similar = df[df["indication"].str.contains(
            keyword_search, case=False, na=False, regex=False)]
        if used_indication_fallback:
            st.caption(
                f"No benchmarking keyword entered — used the Indication field "
                f"('{indication.strip()}') instead, interpreted as '{keyword_search}'.")
        elif matched_synonym and matched_synonym != keyword_search:
            st.caption(f"Interpreted '{keyword.strip()}' as '{keyword_search}' for retrieval.")
    else:
        similar = df

    inferred_area = None
    if len(similar) > 0:
        area_mode = similar["therapeutic_area"].dropna()
        if len(area_mode) > 0:
            inferred_area = area_mode.mode().iloc[0]

    query_profile = {
        "_drug_name": drug_name,
        "therapeutic_area": inferred_area,
        "mechanism_of_action": mechanism_input,
        "line_of_therapy": line_of_therapy_input,
        "comparator_type": comparator_type_input,
        "biomarker": biomarker_input,
        "orphan_status": None,
        "appraisal_type": appraisal_type,
        "patient_population_size": patient_population_size_input
    }
    # Fields that represent genuinely optional profile depth. therapeutic_area
    # is auto-inferred (never a user choice) and appraisal_type is a required
    # radio that's always STA/MTA — including either here made this check
    # permanently True, so scoring silently activated even when the user
    # never touched the Advanced profile at all.
    OPTIONAL_PROFILE_FIELDS = (
        "mechanism_of_action", "line_of_therapy", "comparator_type",
        "biomarker", "orphan_status","patient_population_size"
    )
    query_has_tags = any(
        query_profile.get(k) and query_profile.get(k) != "Not specified"
        for k in OPTIONAL_PROFILE_FIELDS
    )

    if len(similar) > 0:
        dataset_max_year = int(similar["year_start"].max()) if similar["year_start"].notna().any() else None
        results = similar.apply(
            lambda r: calculate_similarity_score(query_profile, r, dataset_max_year), axis=1)
        similar = similar.copy()
        similar["_similarity_score"] = [r[0] for r in results]
        similar["_similarity_breakdown"] = [r[1] for r in results]
        similar["_similarity_max"] = [r[2] for r in results]
        similar["_same_drug"] = [r[3] for r in results]
        if similar["_similarity_score"].notna().any():
            similar = similar.sort_values("_similarity_score", ascending=False,
                                          na_position="last")

    total_similar = len(similar)
    recommended_count = int((similar["decision_simple"] == "Recommended").sum())
    optimised_count = int((similar["decision_simple"] == "Optimised").sum())
    rejected_count = int((similar["decision_simple"] == "Not Recommended").sum())
    managed_count = int((similar["decision_simple"] == "Managed Access").sum())
    terminated_count = int((similar["decision_simple"] == "Terminated").sum())
    approval_rate = ((recommended_count + optimised_count) / total_similar * 100
                     if total_similar else 0)
    termination_rate = (terminated_count / total_similar * 100) if total_similar else 0

    if total_similar == 0:
        st.warning(
            f"No appraisals matched '{keyword.strip()}'. Try a broader term — "
            f"'lung', 'breast', 'colorectal', 'myeloma' — or leave the keyword blank "
            f"to benchmark against the full database."
        )
        st.stop()

    st.markdown("---")
    assessment_label = drug_name if drug_name else f"analogue search — {indication}"
    st.markdown(f"### Assessment for {assessment_label}")

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("WTP Threshold", f"£{threshold:,}")
    r2.metric("Your ICER" if icer_provided else "ICER Status", cost_display)
    r3.metric("Similar Appraisals", total_similar)
    r4.metric("Recommendation Proportion (retrieved set)", f"{approval_rate:.0f}%")

    s1, s2, s3, s4, s5 = st.columns(5)
    s1.metric("Recommended", recommended_count)
    s2.metric("Optimised", optimised_count)
    s3.metric("Not Recommended", rejected_count)
    s4.metric("Managed Access", managed_count)
    s5.metric("Terminated", terminated_count)

    patterns = []
    scoring_active = query_has_tags and has_tag_coverage(similar)

    st.markdown("**Similar appraisals found:**")
    if not query_has_tags:
        st.caption(
            "Ranked by indication keyword match only — fill in the Advanced profile "
            "above to enable weighted similarity scoring against tagged appraisals.")
    elif not has_tag_coverage(similar):
        st.caption(
            f"Advanced profile fields were entered, but none of the retrieved appraisals "
            f"in this indication carry structured tags. Weighted scoring covers "
            f"{tagged_total} tagged appraisals ({', '.join(tagged_areas)}). "
            f"Showing keyword-matched results instead.")
    else:
        st.caption(
            "Ranked by weighted similarity score where tags are available on both sides. "
            "Expand a row below to see which factors matched and what each was worth.")

    rename_map = {
        "drug_name": "Drug", "brand_name": "Brand", "decision_simple": "Decision",
        "indication": "Indication", "year_label": "Year", "appraisal_id": "Appraisal ID",
    }

    if scoring_active:
        disp = similar.head(10).copy()
        disp["Similarity"] = disp["_similarity_score"].apply(
            lambda x: f"{x:.0f}%" if pd.notna(x) else "—")
        # The percentage is computed over whatever COULD be scored, so a
        # sparsely-tagged appraisal can outrank a well-matched one on a much
        # smaller denominator. Showing the denominator keeps that visible
        # rather than letting a thin match masquerade as a strong one.
        disp["Scored on"] = disp["_similarity_max"].apply(
            lambda x: f"{x:.0f}/100 pts" if pd.notna(x) and x else "—")
        disp["Drug"] = disp.apply(
            lambda r: (r["drug_name"] + " 🔁") if r.get("_same_drug") else r["drug_name"], axis=1)
        _picked = st.dataframe(
            disp[["Drug", "brand_name", "decision_simple", "indication",
                  "year_label", "appraisal_id", "Similarity",
                  "Scored on"]].rename(columns=rename_map),
            width="stretch", hide_index=True, on_select="rerun",
            selection_mode="single-row", key="w_nice_similar_scored")
        st.caption(
            "**Scored on** is how many of the 100 possible points were actually "
            "assessable for that appraisal. A high percentage on a low denominator "
            "means few factors were comparable — not a strong match. Compare "
            "appraisals with similar denominators.")
        if disp["_same_drug"].any():
            st.caption("🔁 = same drug name as your query, appraised previously under a "
                       "different TA number.")

        st.markdown("**Similarity breakdown by appraisal:**")
        st.caption(
            "Points earned / points possible per factor. Factors your query didn't "
            "specify are omitted entirely — not counted as a miss.")
        for _, row in similar[similar["_similarity_score"].notna()].head(5).iterrows():
            tag = " 🔁 same drug, prior appraisal" if row.get("_same_drug") else ""
            with st.expander(
                f"{row['drug_name']} ({row['appraisal_id']}) — "
                f"{row['_similarity_score']:.0f}% overall similarity "
                f"(scored on {row['_similarity_max']:.0f}/100 possible points){tag}"
            ):
                for f in row["_similarity_breakdown"]:
                    if f["status"] == "not_available":
                        st.markdown(f"⬜ **{f['label']}** — not tagged for this appraisal (excluded)")
                    else:
                        mark = ("✅" if f["points"] >= f["weight"] * 0.99
                                else "🟡" if f["points"] > 0 else "❌")
                        st.markdown(f"{mark} **{f['label']}**: {f['points']:g}/{f['weight']}")
                if pd.notna(row.get("tag_basis")):
                    st.caption(f"Tagging basis: {row['tag_basis']}")
    else:
        disp = similar.head(10).copy()
        # _same_drug is computed for every row regardless of scoring mode —
        # only the scored branch was checking it. Without this, querying an
        # already-approved drug silently includes its own real NICE decision
        # in the "similar precedent" table with no indication that's what
        # happened, which can make the recommendation-proportion figure look
        # more reassuring than the actual comparator evidence supports.
        disp["Drug"] = disp.apply(
            lambda r: (r["drug_name"] + " 🔁") if r.get("_same_drug") else r["drug_name"], axis=1)
        _picked = st.dataframe(
            disp[["Drug", "brand_name", "decision_simple", "indication",
                  "year_label", "appraisal_id"]].rename(columns=rename_map).head(10),
            width="stretch", hide_index=True, on_select="rerun",
            selection_mode="single-row", key="w_nice_similar_plain")
        if disp["_same_drug"].any():
            st.caption("🔁 = same drug name as your query, appraised previously under a "
                       "different TA number — this is that drug's own precedent, not an "
                       "independent comparator.")

    _chosen = []
    try:
        _chosen = list(_picked.selection.rows)
    except Exception:
        _chosen = []
    if len(disp):
        _at = _chosen[0] if _chosen and _chosen[0] < len(disp) else 0
        st.divider()
        render_nice_record(disp.iloc[_at])
        if not _chosen:
            st.caption("Showing the top result — click any row above to "
                       "open another.")

    # ── Era trend ──────────────────────────────────────────
    if total_similar >= 3:
        era_df = similar.dropna(subset=["year_start"]).copy()
        if len(era_df) >= 3:
            # Bin edges and labels now agree; the previous build labelled the
            # (1998, 2010] bin as "2005-2010" while it held rows from 2001.
            era_df["_era"] = pd.cut(
                era_df["year_start"],
                bins=[1999, 2010, 2016, 2022, 2030],
                labels=["2000–2010", "2011–2016", "2017–2022", "2023–2026"],
            )
            era_stats = (
                era_df.groupby("_era", observed=True)
                .agg(n=("decision_simple", "size"),
                     rate=("decision_simple",
                           lambda s: s.isin(["Recommended", "Optimised"]).sum() / len(s) * 100))
                .dropna()
            )
            if len(era_stats) > 0:
                st.markdown("**Recommendation rate by era (retrieved set):**")
                fig_era = px.bar(
                    x=era_stats.index.astype(str), y=era_stats["rate"],
                    labels={"x": "Era", "y": "Recommendation rate (%)"},
                    text=[f"{r:.0f}% (n={int(n)})"
                          for r, n in zip(era_stats["rate"], era_stats["n"])],
                    color_discrete_sequence=["#3498db"])
                fig_era.update_traces(textposition="outside")
                fig_era.update_layout(height=300, margin=dict(t=20, b=10), yaxis_range=[0, 105])
                st.plotly_chart(fig_era, width="stretch")
                st.caption(
                    "Recommendation rate = Recommended + Optimised as a share of retrieved "
                    "appraisals in that era; 'n' is the count behind each bar. Treat small-n "
                    "eras as indicative only — earlier eras may not reflect current NICE "
                    "methods, managed access frameworks, or NHS treatment pathways.")

    # ── Economic evidence ──────────────────────────────────
    st.markdown("**Economic evidence in this retrieved set**")

    with_icer = similar[similar["icer_lower"].notna()]
    has_note = similar["icer_evidence_note"].notna() & (
        similar["icer_evidence_note"].astype(str).str.strip().str.lower() != "not specified")
    note_only = similar[has_note & similar["icer_lower"].isna()]

    e1, e2, e3 = st.columns(3)
    e1.metric("Public numeric ICER", len(with_icer))
    e2.metric("Qualitative / confidential only", len(note_only))
    e3.metric("No economic detail extracted",
              total_similar - len(with_icer) - len(note_only))

    if len(with_icer) > 0:
        with_icer = with_icer.copy()

        with_icer["_icer_type"] = with_icer.apply(classify_historical_icer,axis=1)
        # Aggregate statistics must only use genuine point estimates
        point_icers = with_icer[with_icer["_icer_type"] == "point_estimate"]
        approved_point_icers = point_icers[
            point_icers["decision_simple"].isin(["Recommended", "Optimised"])]

        if len(approved_point_icers) > 0:
            i1, i2, i3 = st.columns(3)

            i1.metric(
                "Lowest point-estimate ICER",
                f"£{approved_point_icers['icer_lower'].min():,.0f}")
            i2.metric(
                "Highest point-estimate ICER",
                f"£{approved_point_icers['icer_lower'].max():,.0f}")

            avg = point_icers["icer_lower"].mean()

            if icer_provided:
                i3.metric(
                    "Your ICER vs point-estimate mean",
                    f"{'Above' if estimated_cost > avg else 'Below'} (£{avg:,.0f})")
            else:
                i3.metric(
                    "Mean point-estimate ICER",
                    f"£{avg:,.0f}")
        else:
            st.caption(
                "No confirmed point-estimate ICERs are available for aggregate benchmarking "
                "in this retrieved set."
            )

        icer_display = with_icer.copy()

        icer_display["ICER"] = icer_display.apply(
            lambda r: format_historical_icer(r, include_type=False),
            axis=1)

        icer_display["ICER Type"] = icer_display.apply(
            lambda r: ICER_TYPE_LABELS[classify_historical_icer(r)],
            axis=1)

        icer_cols = [
            "appraisal_id",
            "drug_name",
            "indication",
            "ICER",
            "ICER Type",
            "decision_simple",
            "economic_source_document_type",]

        st.dataframe(
            icer_display[icer_cols].rename(columns={
                "appraisal_id": "TA ID",
                "drug_name": "Drug",
                "indication": "Indication",
                "decision_simple": "Decision",
                "economic_source_document_type": "Source Document",
            }),
            width="stretch",
            hide_index=True)
        st.caption(
            "Published figures are not consistently labelled as company base-case, "
            "EAG-corrected, or committee-preferred. Treat as indicative published values, "
            "not confirmed accepted ICERs.")

    if len(note_only) > 0:
        with st.expander(
            f"Appraisals with a qualitative economic position only ({len(note_only)})"
        ):
            st.caption(
                "Cost-effectiveness results withheld under confidential commercial "
                "arrangements. The qualitative position is recorded; no numeric ICER is "
                "imputed, and a stated NICE threshold is never treated as an observed ICER.")
            for _, row in note_only.head(10).iterrows():
                st.markdown(f"**{row['appraisal_id']} — {row['drug_name']}**")
                st.markdown(f"> {row['icer_evidence_note']}")

    # ── Rejection reasoning ────────────────────────────────
    patterns = []
    rejected_similar = similar[similar["decision_simple"] == "Not Recommended"]

    if len(rejected_similar) > 0:
        ranked_themes, theme_sample, theme_sources = synthesise_themes(rejected_similar, query_profile = query_profile, all_comparables=similar,indication=indication)
        patterns = [(label, count) for label, (emoji, count) in ranked_themes]
        if ranked_themes:
            st.markdown(f"**Common themes across {theme_sample} rejected comparable appraisals:**")
            st.dataframe(
                pd.DataFrame([{"Theme": f"{emoji} {label}",
                               "Frequency": (
                                   # Two labels are counted over every
                                   # comparable, the rest over the
                                   # rejected subset. Spell the basis out
                                   # or the column mixes denominators.
                                   f"{count} of {len(similar)} comparable"
                                   if label in (
                                       "Treatment effect waning / durability uncertainty",
                                       "Population mismatch with retrieved precedent",
                                   )
                                   else f"{count} of {theme_sample} rejected"
                               )}
                              for label, (emoji, count) in ranked_themes]),
                width="stretch", hide_index=True)

            for label, (emoji, count) in ranked_themes:
                with st.expander(f"Where '{label}' was raised"):
                    for aid in theme_sources.get(label, []):
                        qr = similar[similar["appraisal_id"] == aid]
                        fallback = None
                        if len(qr) > 0:
                            source_row = qr.iloc[0]
                            # Preference order still holds - the committee's own
                            # comment beats a generated summary - but only when
                            # it is COMPLETE. original_nice_comment is stored
                            # pre-truncated at 80 chars with the ellipsis baked
                            # into the value, so taking the first non-stub
                            # candidate showed 80 characters while 700 sat
                            # unused in the next column.
                            def _looks_truncated(text):
                                t = str(text).rstrip()
                                return t.endswith("...") or t.endswith("\u2026")

                            _cands = []
                            for col in ("original_nice_comment", "detailed_reasoning",
                                        "rejection_reasoning"):
                                value = source_row.get(col)
                                if pd.notna(value) and not committee_quotes.is_stub(value):
                                    _cands.append(str(value).strip())
                            _whole = [c for c in _cands if not _looks_truncated(c)]
                            if _whole:
                                fallback = _whole[0]
                            elif _cands:
                                # Everything available is cut off; show the most
                                # of it rather than the first of it.
                                fallback = max(_cands, key=len)
                        committee_quotes.render_theme_evidence(
                            aid, label, fallback_text=fallback, limit=1,
                            max_chars=900, fallback_chars=1600)

            st.caption(
                "Synthesised from committee reasoning across the rejected appraisals shown "
                "below. A theme count reflects how many of these specific appraisals raised "
                "that concern — not a general base rate for the indication.")

        has_detail_col = "primary_reason_category" in rejected_similar.columns
        with_reasoning = rejected_similar[rejected_similar["rejection_reasoning"].notna()]

        if len(with_reasoning) > 0:
            all_cards, concern_counter, comparison_size = build_concern_frequency(
                with_reasoning, has_detail_col)

            st.markdown("**Individual rejected appraisals:**")
            if comparison_size > 1:
                st.caption(
                    f"Each appraisal's concerns are compared against the other "
                    f"{comparison_size - 1} rejected appraisal(s) in this set, so you can "
                    f"see what's a shared pattern versus specific to that drug.")

            for row, card in all_cards[:5]:
                with st.expander(f"{row['drug_name']} - {row['indication']} ({row['year_label']})"):
                    st.markdown("**Committee conclusion**")
                    st.write(card["conclusion"])

                    if comparison_size > 1:
                        shared, unique = split_shared_unique(
                            card["concerns"], concern_counter, comparison_size)
                        if shared:
                            st.markdown("**Shared concerns** _(also raised in other rejected "
                                        "appraisals here)_")
                            for c, freq in shared:
                                st.markdown(f"- {c} — shared with {freq}/{comparison_size} appraisals")
                        if unique:
                            st.markdown("**Unique to this appraisal**")
                            for c in unique:
                                st.markdown(f"- {c}")
                        if not shared and not unique:
                            st.write("Specific concerns not itemised in source text — "
                                     "see full guidance below.")
                    else:
                        st.markdown("**Key evidence concerns**")
                        for c in card["concerns"]:
                            st.markdown(f"- {c}")

                    st.markdown("**Reported ICER**")
                    st.write(card["icer_line"])

                    with st.expander("Show full source text"):
                        st.write(card["raw"])

                    if pd.notna(row.get("url")):
                        st.markdown(f"[View NICE guidance — full committee discussion]({row['url']})")

    # ── Optimised set ──────────────────────────────────────
    optimised_similar = similar[similar["decision_simple"] == "Optimised"]
    if len(optimised_similar) > 0:
        has_restrictions = (
            "restriction_type" in optimised_similar.columns
            and optimised_similar["restriction_type"].notna().any()
        )
        st.markdown(f"**Optimised appraisals in this retrieved set ({len(optimised_similar)}):**")

        if has_restrictions:
            tagged_restr = optimised_similar[optimised_similar["restriction_type"].notna()]
            untagged_restr = len(optimised_similar) - len(tagged_restr)
            st.caption(
                "Recommended only within a restricted population or under specific "
                "conditions. Restriction type is extracted from committee guidance where "
                "available." + (
                    f" {untagged_restr} appraisal(s) below aren't yet tagged — review those "
                    f"directly in NICE guidance." if untagged_restr else ""
                )
            )
            for _, row in optimised_similar.head(10).iterrows():
                rtype = row.get("restriction_type")
                label = (
                    f"{row['drug_name']} — {rtype}"
                    if pd.notna(rtype) and rtype not in ("Not applicable", "Not specified")
                    else f"{row['drug_name']} — restriction not yet extracted"
                )
                with st.expander(f"{label} ({row['appraisal_id']})"):
                    st.markdown(f"**Indication:** {row['indication']}")
                    note = row.get("restriction_note")
                    if pd.notna(note) and str(note).strip().lower() not in (
                        "not applicable", "not specified"):
                        st.write(note)
                    else:
                        st.caption("No structured restriction detail extracted for this "
                                   "appraisal — see full guidance below.")
                    if pd.notna(row.get("url")):
                        st.markdown(f"[View NICE guidance]({row['url']})")
        else:
            # No tagged rows in this retrieved set at all — same fallback as before.
            st.caption(
                "Recommended only within a restricted population or under specific "
                "conditions. Structured restriction-type data is not yet extracted for "
                "this indication — review the specific restrictions directly in NICE "
                "guidance.")
            st.dataframe(
                optimised_similar[["drug_name", "indication", "year_label", "appraisal_id", "url"]]
                .head(10).rename(columns={
                    "drug_name": "Drug", "indication": "Indication", "year_label": "Year",
                    "appraisal_id": "Appraisal ID", "url": "NICE Link"}),
                width="stretch", hide_index=True)

    # ── Evidence gaps ──────────────────────────────────────
    nonroutine = similar[similar["decision_simple"].isin(
        ["Not Recommended", "Terminated", "Managed Access"])]
    if len(nonroutine) >= 3:
        gap_themes, gap_sample, _ = synthesise_themes(
            nonroutine, query_profile=query_profile, all_comparables=similar,
            indication=indication, max_examples=15)
        if gap_themes:
            st.markdown("**Evidence gaps suggested by historical precedent:**")
            st.caption(
                f"Based on {gap_sample} non-routine appraisals in this set. This does not "
                f"mean NICE will raise the same issues for this submission — it indicates "
                f"areas that have historically required careful justification.")
            for label, (emoji, count) in gap_themes:
                st.markdown(f"☑ {label}")

    # ── Evidence completeness ──────────────────────────────
    st.markdown("### Evidence Completeness")
    st.caption("How much of this assessment rests on solid data versus a thin or "
               "keyword-only match — read this before the sections below.")

    similarity_conf = 9 if scoring_active else (4 if query_has_tags else 2)
    icer_coverage = int(similar["icer_lower"].notna().sum())
    icer_conf = round(min(icer_coverage / max(total_similar, 1), 1.0) * 10)
    detail_coverage = int(similar["detailed_reasoning"].notna().sum())
    reasoning_conf = (round(min(detail_coverage / max(rejected_count, 1), 1.0) * 10)
                      if rejected_count > 0 else 5)
    sample_conf = round(min(total_similar / 10, 1.0) * 10)

    def _bar(n):
        return "█" * n + "░" * (10 - n)

    avg_conf = (similarity_conf + sample_conf + icer_conf + reasoning_conf) / 4
    confidence_label = "High" if avg_conf >= 7 else "Moderate" if avg_conf >= 4 else "Low"

    st.markdown(f"**Similarity match quality** `{_bar(similarity_conf)}` {similarity_conf}/10")
    st.markdown(f"**Clinical precedent (sample size)** `{_bar(sample_conf)}` {sample_conf}/10 "
                f"— {total_similar} appraisals retrieved")
    st.markdown(f"**Economic precedent (published ICER)** `{_bar(icer_conf)}` {icer_conf}/10 "
                f"— {icer_coverage}/{total_similar} with a reported ICER")
    if rejected_count > 0:
        st.markdown(f"**Committee reasoning detail** `{_bar(reasoning_conf)}` "
                    f"{reasoning_conf}/10 — {detail_coverage}/{rejected_count} rejections "
                    f"with structured detail")
    else:
        st.markdown("**Committee reasoning detail** — no rejected appraisals in this set")
    st.markdown(f"**Overall confidence: {confidence_label}**")

    # ── Evidence summary ───────────────────────────────────
    st.markdown("### Evidence Summary")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"""
**Retrieved appraisal set (by indication keyword match):**
- {total_similar} appraisals identified
- {recommended_count} recommended
- {optimised_count} optimised
- {rejected_count} not recommended
- {managed_count} managed access
- {terminated_count} terminated
- Recommendation proportion within this set: {approval_rate:.0f}%
        """)
        st.caption("Descriptive only — the proportion of retrieved appraisals that were "
                   "recommended, not a predicted probability for this drug.")
    with c2:
        icer_lines = (
            f"- Submitted ICER: {cost_display}/QALY\n"
            f"- WTP reference threshold: £{threshold:,}/QALY\n"
            f"- Position vs threshold: {((estimated_cost / threshold) - 1) * 100:+.0f}%\n"
            if icer_provided else
            f"- ICER: not provided — analogue/precedent search only\n"
            f"- WTP reference threshold (for reference): £{threshold:,}/QALY\n"
        )
        st.markdown(f"""
**Your submitted profile (hypothetical):**
{icer_lines}- Comparator: {comparator or 'Not specified'}
- Appraisal type: {appraisal_type}
        """)
        st.caption("These are the figures you entered, not historical or verified NICE values.")

    # ── Contextual considerations ──────────────────────────
    # Built completely BEFORE rendering. The previous build appended the
    # high-termination warning after the render loop, so it never appeared
    # in the app but was still passed into the PDF — the report carried a
    # risk flag the dashboard didn't show.
    st.markdown("**Contextual considerations:**")
    warnings_list = []
    context_facts = []

    yrs = similar["year_start"].dropna()
    if len(yrs) > 0:
        oldest, newest = int(yrs.min()), int(yrs.max())
        span = newest - oldest
        if span >= 10:
            warnings_list.append(
                f"Retrieved appraisals span {oldest} to {newest} ({span} years). NICE methods, "
                f"treatment pathways, comparator prices, and clinical practice have likely "
                f"changed materially over that period.")
        else:
            context_facts.append(f"Retrieved appraisals span {oldest} to {newest} ({span} years).")

    GENERIC_DRUGS = ["omeprazole", "lansoprazole", "metformin", "atorvastatin", "amlodipine",
                     "ramipril", "lisinopril", "simvastatin", "docetaxel", "paclitaxel",
                     "carboplatin", "cisplatin", "capecitabine", "oxaliplatin", "gemcitabine"]
    if comparator and any(g in comparator.lower() for g in GENERIC_DRUGS):
        warnings_list.append(
            f"{comparator} is now a low-cost generic. Historical ICERs using it as a "
            f"comparator may understate the true incremental cost burden versus current "
            f"NHS pricing.")

    if total_similar < 5:
        warnings_list.append(
            f"Small retrieval set — only {total_similar} similar appraisal(s) found. Treat "
            f"any pattern drawn from this set with caution.")
    else:
        context_facts.append(f"Retrieval set size: {total_similar} appraisals.")

    if not keyword_search:
        warnings_list.append(
            "No indication could be resolved from your search terms — benchmarking against "
            "the full database rather than a targeted indication match.")
    elif used_indication_fallback:
        context_facts.append(
            "No benchmarking keyword was entered — the Indication field was used for retrieval "
            "instead.")

    icer_pct = icer_coverage / total_similar * 100
    if icer_pct < 20:
        warnings_list.append(
            f"Only {icer_coverage} of {total_similar} retrieved appraisals ({icer_pct:.0f}%) "
            f"have a publicly reported ICER — most modern appraisals keep this commercially "
            f"confidential, so ICER-based benchmarking here is necessarily thin.")
    else:
        context_facts.append(
            f"Published ICER available for {icer_coverage} of {total_similar} retrieved "
            f"appraisals ({icer_pct:.0f}%).")

    if total_similar >= 3:
        area_counts = similar["therapeutic_area"].dropna().value_counts()
        if len(area_counts) > 0:
            top_pct = area_counts.iloc[0] / total_similar * 100
            if top_pct >= 60:
                context_facts.append(
                    f"{top_pct:.0f}% of retrieved appraisals are in {area_counts.index[0]} — "
                    f"precedent is concentrated in this area.")

    if termination_rate > 50:
        warnings_list.append(
            f"High termination rate: {terminated_count} of {total_similar} similar appraisals "
            f"({termination_rate:.0f}%) were terminated without a submitted evidence package. "
            f"This often signals manufacturers were unable to agree a commercially viable "
            f"price with NICE — a submitted ICER below threshold does not on its own overcome "
            f"that pattern.")

    for w in warnings_list:
        st.warning(w)
    if context_facts:
        st.markdown("_Additional context:_")
        for c in context_facts:
            st.markdown(f"- {c}")
    if not warnings_list and not context_facts:
        st.info("No major contextual concerns identified.")

    # ── Risk signal ────────────────────────────────────────
    if termination_rate == 100 and total_similar >= 2:
        signal = "high_commercial_risk"
    elif termination_rate > 75 and total_similar >= 3:
        signal = "high_commercial_risk"
    elif not icer_provided:
        signal = "no_icer"
    elif estimated_cost <= threshold:
        signal = "low"
    elif estimated_cost <= threshold * 1.5:
        signal = "moderate"
    else:
        signal = "high"

    verdict = {
        "high_commercial_risk": "High Commercial Risk",
        "no_icer": "Precedent Reference Only",
        "low": "Likely Recommended",
        "moderate": "Borderline",
        "high": "Unlikely to be Recommended",
    }[signal]

    st.markdown("**Historical precedent review**")
    st.caption(
        "A descriptive signal based on your submitted ICER versus the reference threshold and "
        "retrieved precedent — not a prediction of the committee's decision. A recommendation "
        "cannot be inferred without the full evidence package, model structure, "
        "committee-preferred assumptions, and any confidential commercial arrangement.")

    if signal == "high_commercial_risk":
        st.error(f"""
Position: High commercial/pricing risk pattern in historical precedent

{termination_rate:.0f}% of retrieved appraisals in this indication were terminated
without a submitted evidence package, regardless of where an ICER might land.
This pattern is more often associated with pricing/commercial disagreement than
with the cost-effectiveness case itself.

Possible next steps:
- Investigate Highly Specialised Technologies pathway eligibility, if applicable
- Seek early NICE scientific advice before a formal submission
- Model list price vs net price scenarios explicitly
- Consider a patient access scheme or managed access route
- Assess commercial viability of UK launch independent of the ICER position
        """)
    elif signal == "no_icer":
        st.info(f"""
Position: No ICER submitted — this is a precedent reference, not a risk signal.

{approval_rate:.0f}% of the {total_similar} retrieved appraisals were recommended or
optimised. Review the ICER range under "Economic evidence" above for a sense of what
comparable submissions achieved — enter an estimate above to get a threshold-based
risk signal instead.

Possible next steps:
- Use the reported ICER range from comparable precedent as a starting benchmark
- Identify which comparator(s) NICE accepted in this indication
- Review the restriction conditions on any Optimised appraisals in this set — these
  often shape what a viable submission actually looks like
        """)
    elif signal == "low":
        st.success(f"""
Position: Submitted ICER is at or below the {'end-of-life' if end_of_life == 'Yes' else 'standard'} reference threshold of £{threshold:,}/QALY.

Possible next steps:
- Stress-test the clinical evidence base versus {comparator or 'the stated comparator'}
- {'Confirm end-of-life criteria are met and evidenced explicitly' if end_of_life == 'Yes' else 'Consider whether CDF/managed access is a fallback if evidence is still maturing'}
- Anticipate that a confidential commercial arrangement is often expected even below threshold
- Note: {optimised_count} appraisal(s) here were approved only with conditions — review what those were
        """)
    elif signal == "moderate":
        st.warning(f"""
Position: Submitted ICER exceeds the reference threshold by {((estimated_cost / threshold) - 1) * 100:.0f}%.

Possible next steps:
- Review the principal drivers of incremental cost and QALY gain in the model
- Test alternative, evidence-supported assumptions (survival extrapolation, utilities, retreatment)
- Model price or commercial-arrangement scenarios that would bring the ICER within range
- Assess whether {comparator or 'the stated comparator'} reflects current NHS practice
- Explore Cancer Drugs Fund / managed access as a contingency route
        """)
    else:
        st.error(f"""
Position: Submitted ICER exceeds the reference threshold by {((estimated_cost / threshold) - 1) * 100:.0f}%.

Possible next steps:
- Review the principal drivers of incremental cost and QALY gain — is the model biased toward a favourable case?
- Re-examine whether the clinical evidence is mature enough to support the QALY estimate
- Test alternative retreatment, extrapolation, and utility assumptions for sensitivity
- Assess whether the comparator reflects current NHS practice and pricing
- Seek NICE scientific advice before a formal submission
        """)

    st.caption(
        "This assessment is a preliminary, evidence-retrieval-based signal only. It does not "
        "constitute a prediction of a NICE committee decision and should not replace full "
        "economic modelling, evidence review, or professional market access advice.")

    st.markdown("---")
    research_questions = research_questions_from_themes(patterns)
    pdf_buffer = generate_assessment_pdf(
        drug_name, indication, estimated_cost, end_of_life, comparator, threshold,
        appraisal_type, total_similar, recommended_count, optimised_count,
        rejected_count, managed_count, terminated_count, approval_rate,
        similar, patterns, warnings_list, verdict, icer_provided, cost_display, research_questions
    )
    pdf_filename_base = drug_name if drug_name else re.sub(r"\s+", "_", indication.strip())[:40]
    st.download_button(
        "📥 Download PDF Report",
        data=pdf_buffer,
        file_name=f"{pdf_filename_base.replace(' ', '_')}_market_access_report.pdf",
        mime="application/pdf",
        type="primary",
    )

    # ── Chat over this retrieved set ─────────────────────
    # NICE precedent, and it augments the context with committee
    # section text, so it is the most NICE-heavy model surface in the
    # app. Wrapped rather than guarded by an early return: this block
    # sits at module level inside an if, not in a function, so a
    # `return` here is a SyntaxError that only appears on import.
    if not AI_ON_NICE:
        st.markdown("---")
        st.caption(AI_OFF_NOTE)
    else:
        st.markdown("---")
        st.markdown("### 💬 Ask about this precedent set")

        try:
            api_key = st.secrets.get("ANTHROPIC_API_KEY")
        except Exception:
            # Raised when no secrets.toml exists at all, not just when the key
            # is absent from it — this is the expected state before secrets
            # are configured, so it must degrade gracefully, not crash.
            api_key = None

        if not api_key:
            st.info(
                "Chat isn't configured yet — needs an ANTHROPIC_API_KEY in this app's Streamlit "
                "secrets."
            )
        else:
            st.caption(
                "Ask questions about the appraisals retrieved above — e.g. \"what's driving the "
                "rejections here?\" Answers are grounded only in this specific retrieved set and "
                "will say so if something isn't covered by it, rather than guessing."
            )

            turns_used = len(st.session_state.chat_history) // 2
            st.caption(f"{turns_used}/{CHAT_MAX_TURNS} questions used for this query.")

            for msg in st.session_state.chat_history:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])

            if turns_used >= CHAT_MAX_TURNS:
                st.warning(
                    "Question limit reached for this query. Run a new search above to reset it."
                )
            else:
                user_question = st.chat_input("Ask a question about these results...")
                if user_question:
                    st.session_state.chat_history.append(
                        {"role": "user", "content": user_question})
                    with st.chat_message("user"):
                        st.markdown(user_question)

                    context = build_chat_context(
                        similar, drug_name, indication, icer_provided, cost_display,
                        threshold, comparator)
                    # Deepens the existing retrieved set with the committee's own
                    # words; returns the context untouched if nothing is indexed.
                    context = nice_sections.augment_context(
                        context, similar["appraisal_id"], user_question)
                    with st.chat_message("assistant"):
                        with st.spinner("Checking the retrieved precedent..."):
                            answer, error = ask_chat(
                                api_key, context, st.session_state.chat_history[:-1], user_question)
                        if error:
                            st.error(error)
                            st.session_state.chat_history.pop()  # don't count a failed turn
                        else:
                            st.markdown(answer)
                            st.session_state.chat_history.append(
                                {"role": "assistant", "content": answer})

st.divider()
st.caption(
    f"Built with Python & Streamlit | {TOTAL_ROWS:,} appraisals sourced from NICE Technology "
    f"Appraisals | Preliminary intelligence tool — not a substitute for full economic "
    f"modelling or professional market access advice"
)