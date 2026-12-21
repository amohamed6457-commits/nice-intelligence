"""Reading the workbook and its sheets, the cached loaders, and the product name and agency labels."""
import json
import os
import pandas as pd
import streamlit as st
from hta_companions import _pico_sim, gba_cost_fix, hep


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
def _anthropic_api_key():
    try:
        return st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:
        # No secrets.toml at all is the normal state before chat is configured.
        return None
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
