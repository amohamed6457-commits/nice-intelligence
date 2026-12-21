"""Uploading your own list of molecules on a G-BA / HAS page."""
import hashlib
import io
import re
import pandas as pd
import streamlit as st
from hta_companions import batch_screen, NICE_LOCKED, NICE_LOCKED_MESSAGE
from hta_outcomes import _fold, _text
from hta_search_terms import _term_pattern
from hta_agency_config import AGENCY_CONFIG
from hta_molecules import molecule_set, prepare_agency_frame
from page_agency_explorer import run_agency_search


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
