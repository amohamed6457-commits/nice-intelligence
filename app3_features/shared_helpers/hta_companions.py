"""The optional companion modules app3 loads, each with the stand-in it falls back to when the file is missing.

Moved out of app3.py unchanged; see app3.py for how the pages are
put together."""
import re
import pandas as pd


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
