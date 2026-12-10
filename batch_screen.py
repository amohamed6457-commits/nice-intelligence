import io
import re

import pandas as pd

import pico_simulator as sim

try:
    import pico_panel
except ImportError:
    pico_panel = None

BATCH_BUILD = "2026-12-10a"

# Matches the Platform_search sheet in the screening workbooks, so a result
# pastes straight in without re-ordering columns.
SHEET_COLUMNS = ["#", "Agency", "Appraisal ID", "Product",
                 "Indication as the agency words it",
                 "Comparator(s) recorded",
                 "Basis (scope / clinical / economic)",
                 "Source document", "Page or section",
                 "Screening decision", "Notes"]

TRACE_COLUMNS = ["From your row", "Asked as"]

MOLECULE_HINTS = ("molecule", "drug", "product", "intervention", "inn",
                  "generic", "substance", "compound", "active")
INDICATION_HINTS = ("indication", "population", "disease", "condition",
                    "tumour", "tumor", "setting")
ID_HINTS = ("appraisal", "ta number", "ta_id", "reference", "guidance",
            "id", "code", "beschluss", "avis")

AGENCY_OF_FIELD = {"comparator_gba": "G-BA", "comparator_has": "HAS",
                   "comparator_nice": "NICE"}

FRAME_OF_AGENCY = {"G-BA": "gba", "HAS": "has", "NICE": "nice"}

INDICATION_COLUMN = {"G-BA": "appraised_indication", "HAS": "indication",
                     "NICE": "indication"}

NICE_PLACEHOLDER = re.compile(
    r"^\s*(?:see\s+(?:the\s+)?(?:scope|guidance)|not\s+(?:stated|reported|"
    r"specified)|n/?a|none|unknown|tbc)\s*$", re.I)


def read_table(buffer, name=""):
    """A CSV or Excel upload as a DataFrame, with every value a string.

    Appraisal identifiers are the reason for the dtype: read as numbers,
    "1206" loses its leading context and TA1206 never matches."""
    lowered = str(name).lower()
    if lowered.endswith((".xlsx", ".xlsm", ".xls")):
        frame = pd.read_excel(buffer, dtype=str)
    else:
        try:
            frame = pd.read_csv(buffer, dtype=str)
        except UnicodeDecodeError:
            buffer.seek(0)
            frame = pd.read_csv(buffer, dtype=str, encoding="latin-1")
    frame = frame.fillna("")
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame


def _score(column, hints):
    text = str(column).strip().lower()
    for position, hint in enumerate(hints):
        if text == hint:
            return 100 - position
        if hint in text:
            return 50 - position
    return 0


def guess_columns(frame):
    """Best guess at which uploaded column holds what.

    A guess, not a decision - the caller shows it and lets the person
    correct it, because a wrong molecule column silently screens the
    wrong list."""
    out = {}
    for field, hints in (("molecule", MOLECULE_HINTS),
                         ("indication", INDICATION_HINTS),
                         ("appraisal_id", ID_HINTS)):
        best, best_score = "", 0
        for column in frame.columns:
            value = _score(column, hints)
            if value > best_score:
                best, best_score = column, value
        out[field] = best
    # One column cannot be two things. The molecule column wins ties
    # because a list with no molecule is not a screening list at all.
    if out["indication"] and out["indication"] == out["molecule"]:
        out["indication"] = ""
    if out["appraisal_id"] in (out["molecule"], out["indication"]):
        out["appraisal_id"] = ""
    return out


def _record_index(data):
    """appraisal id (normalised) -> (agency, row) for all three agencies."""
    out = {}
    for agency, key in FRAME_OF_AGENCY.items():
        frame = (data or {}).get(key)
        if frame is None or "appraisal_id" not in getattr(frame, "columns",
                                                          []):
            continue
        for _, row in frame.iterrows():
            aid = re.sub(r"[^A-Za-z0-9]+", "",
                         str(row.get("appraisal_id", ""))).upper()
            if aid and aid not in out:
                out[aid] = (agency, row)
    return out


def _clean(value, limit=0):
    text = " ".join(str(value or "").split())
    return text[:limit] if limit and len(text) > limit else text


def _by_appraisal(report, keep_ids=None):
    """Comparator rows from a report, regrouped one entry per appraisal.

    The panel lists comparators and their sources; a screening sheet lists
    appraisals and their comparators. Same facts, transposed."""
    found = {}
    for field, agency in AGENCY_OF_FIELD.items():
        for entry in report.get(field) or []:
            name = _clean(entry.get("comparator"))
            if not name:
                continue
            if agency == "NICE" and NICE_PLACEHOLDER.match(name):
                continue
            for source in entry.get("sources") or []:
                aid = str(source.get("id") or "").strip()
                if not aid:
                    continue
                norm = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
                if keep_ids is not None and norm not in keep_ids:
                    continue
                basis = _clean(source.get("basis"))
                where = ""
                if pico_panel is not None:
                    where = pico_panel._where_text(source, {}, basis, agency)
                bucket = found.setdefault((agency, norm), {
                    "agency": agency, "id": aid, "url": "",
                    "comparators": [], "basis": [], "where": [],
                    "quotes": []})
                bucket["url"] = bucket["url"] or _clean(source.get("url"))
                if name not in bucket["comparators"]:
                    bucket["comparators"].append(name)
                for store, value in (("basis", basis), ("where", where)):
                    if value and value not in bucket[store]:
                        bucket[store].append(value)
                quote = _clean(source.get("passage"), 300)
                if quote and quote not in bucket["quotes"]:
                    bucket["quotes"].append(quote)
    return list(found.values())


def _ask(data, comparators, molecule, indication, population, top, memo):
    """One simulate call per distinct question, cached across input rows.

    The indication is also fed to the population narrowing. simulate only
    reads `indication` when it has to fall back to analogue matching, so a
    row asking for pembrolizumab in NSCLC would otherwise come back with
    every pembrolizumab appraisal across every tumour type - which is the
    wrong answer to a screening question, and a confident-looking one."""
    narrowing = " ".join(x for x in (population, indication) if x).strip()
    key = (molecule.lower(), indication.lower(), narrowing.lower())
    if key not in memo:
        memo[key] = sim.simulate(data, comparators,
                                 drug=molecule or None,
                                 indication=indication or None,
                                 top=top,
                                 population=narrowing or None)
    return memo[key]


def screen(data, comparators, frame, mapping, population="", top=8,
           allow_analogue=False, max_per_row=40):
    """Screen an uploaded list against the three agencies.

    Returns matched rows in the screening-sheet shape and, separately,
    every input row that produced nothing with the reason why. The
    unmatched list is not a diagnostic - it is half the output. A firm
    uploading 40 molecules needs to see which 12 the corpus does not
    cover, or it will read 28 results as complete."""
    index = _record_index(data)
    rows, unmatched, memo = [], [], {}
    counter = 0

    for position, record in frame.iterrows():
        line = int(position) + 2
        molecule = _clean(record.get(mapping.get("molecule"), ""))
        indication = _clean(record.get(mapping.get("indication"), ""))
        given_id = _clean(record.get(mapping.get("appraisal_id"), ""))
        asked = molecule or given_id or indication
        if not asked:
            continue

        keep_ids, mode_note = None, ""
        if given_id:
            norm = re.sub(r"[^A-Za-z0-9]+", "", given_id).upper()
            hit = index.get(norm)
            if not hit:
                unmatched.append({"Row": line, "Asked as": given_id,
                                  "Why": "no appraisal with that identifier "
                                         "in the corpus"})
                continue
            keep_ids = {norm}
            if not molecule:
                molecule = _clean(hit[1].get("generic_name", ""))
            mode_note = f"looked up {given_id}"

        if not molecule:
            unmatched.append({"Row": line, "Asked as": asked,
                              "Why": "no molecule or drug class given, and "
                                     "indication alone is not screened in "
                                     "batch"})
            continue

        try:
            report = _ask(data, comparators, molecule, indication,
                          population, top, memo)
        except Exception as exc:
            unmatched.append({"Row": line, "Asked as": asked,
                              "Why": f"search failed: {type(exc).__name__}"})
            continue

        mode = report.get("mode")
        if mode == "analogue" and not allow_analogue:
            # Deliberately not a silent substitution. An analogue result
            # answers a different question from the one the row asked, and
            # pasting it into a screening sheet as though it were a hit is
            # the failure this feature exists to avoid.
            unmatched.append({
                "Row": line, "Asked as": asked,
                "Why": "no appraisal names this molecule; only similar "
                       "products were found"})
            continue

        found = _by_appraisal(report, keep_ids)
        if not found:
            counts = report.get("counts") or {}
            reached = sum(int(v or 0) for v in counts.values())
            if keep_ids:
                # The row named one appraisal, so the answer is about that
                # appraisal - not about how many its molecule has. Saying
                # "7 matched but none carries a comparator" would describe
                # a set the person never asked for.
                others = len(_by_appraisal(report))
                why = f"{given_id} carries no extracted comparator"
                if others:
                    why += (f"; {others} other appraisal(s) of {molecule} "
                            "do — search the molecule instead")
            elif reached:
                why = (f"{reached} appraisal(s) matched but none carries an "
                       "extracted comparator")
            else:
                why = "no appraisal matched"
            unmatched.append({"Row": line, "Asked as": asked, "Why": why})
            continue

        if len(found) > max_per_row:
            found = found[:max_per_row]
            mode_note = (mode_note + "; " if mode_note else "") + \
                f"first {max_per_row} appraisals only"

        # An agency whose indications are not in English cannot be narrowed
        # by an English one, so simulate leaves it whole and names it. In a
        # screening sheet that silently puts a colorectal appraisal under a
        # lung query, so the rows carry the warning with them.
        narrowing = report.get("population_filter") or {}
        left_whole = set(narrowing.get("unnarrowed") or []) \
            if narrowing.get("phrase") else set()

        for item in found:
            agency = item["agency"]
            key = FRAME_OF_AGENCY.get(agency)
            record_row = index.get(
                re.sub(r"[^A-Za-z0-9]+", "", item["id"]).upper())
            agency_row = record_row[1] if record_row else None
            counter += 1
            note = "; ".join(item["quotes"][:2])
            if mode == "class":
                note = (note + " | " if note else "") + "matched as a drug "\
                    "class, not this exact molecule"
            if agency in left_whole:
                note = (note + " | " if note else "") + (
                    f"indication not applied — {agency} indications "
                    "could not be separated by those terms, so this row may "
                    "be a different setting")
            if mode_note:
                note = (note + " | " if note else "") + mode_note
            rows.append({
                "#": counter,
                "Agency": agency,
                "Appraisal ID": item["id"],
                "Product": _clean(agency_row.get("generic_name", ""))
                if agency_row is not None else molecule,
                "Indication as the agency words it":
                    _clean(agency_row.get(INDICATION_COLUMN[agency], ""), 300)
                    if agency_row is not None else "",
                "Comparator(s) recorded": "; ".join(item["comparators"]),
                "Basis (scope / clinical / economic)":
                    "; ".join(item["basis"]),
                "Source document": item["url"],
                "Page or section": "; ".join(item["where"][:3]),
                "Screening decision": "",
                "Notes": note[:500],
                "From your row": line,
                "Asked as": asked,
            })

    matched = pd.DataFrame(rows, columns=SHEET_COLUMNS + TRACE_COLUMNS) \
        if rows else pd.DataFrame(columns=SHEET_COLUMNS + TRACE_COLUMNS)
    missing = pd.DataFrame(unmatched, columns=["Row", "Asked as", "Why"]) \
        if unmatched else pd.DataFrame(columns=["Row", "Asked as", "Why"])
    asked_rows = len(matched["From your row"].unique()) + len(missing)
    return {
        "matched": matched,
        "unmatched": missing,
        "stats": {
            "input_rows": int(asked_rows),
            "rows_with_results": int(len(matched["From your row"].unique())),
            "rows_without": int(len(missing)),
            "appraisals": int(len(matched)),
            "agencies": sorted(matched["Agency"].unique().tolist())
            if len(matched) else [],
        },
    }


def render(st, data, comparators, key="batch"):
    st.title("\U0001F4C4 Screen a list")
    st.markdown(
        "*Upload a list of molecules or appraisal identifiers and get back "
        "what the three agencies required for each, with the document "
        "behind every row.*")
    st.caption("Uploaded files are read into memory for this session only. "
               "Nothing is written to disk, logged, or sent to the chat "
               f"model. (batch build {BATCH_BUILD})")

    upload = st.file_uploader("CSV or Excel", type=["csv", "xlsx", "xlsm"],
                              key=f"{key}_file")
    if upload is None:
        st.info("The list needs a column of molecule names, or a column of "
                "appraisal identifiers such as TA1206 or D-624. An "
                "indication column is used to narrow where it can.")
        return

    try:
        frame = read_table(upload, upload.name)
    except Exception as exc:
        st.warning(f"Could not read that file: {type(exc).__name__}: {exc}")
        return
    if frame.empty:
        st.warning("That file has no rows.")
        return

    st.caption(f"{len(frame):,} rows, {len(frame.columns)} columns.")
    st.dataframe(frame.head(5), width="stretch", hide_index=True)

    guessed = guess_columns(frame)
    options = [""] + list(frame.columns)
    left, middle, right = st.columns(3)
    mapping = {
        "molecule": left.selectbox(
            "Molecule or drug class", options,
            index=options.index(guessed["molecule"])
            if guessed["molecule"] in options else 0,
            key=f"w_{key}_col_molecule"),
        "indication": middle.selectbox(
            "Indication (optional)", options,
            index=options.index(guessed["indication"])
            if guessed["indication"] in options else 0,
            key=f"w_{key}_col_indication"),
        "appraisal_id": right.selectbox(
            "Appraisal ID (optional)", options,
            index=options.index(guessed["appraisal_id"])
            if guessed["appraisal_id"] in options else 0,
            key=f"w_{key}_col_id"),
    }
    population = st.text_input(
        "Population or line of therapy, applied to every row (optional)",
        key=f"w_{key}_population",
        placeholder="e.g. relapsed or refractory, at least one prior therapy")
    analogue = st.checkbox(
        "Also return similar products where a molecule has no appraisal of "
        "its own", value=False, key=f"w_{key}_analogue",
        help="Off by default. An analogue answers a different question "
             "from the one the row asked, so it is reported as unmatched "
             "rather than filled in silently.")

    if not (mapping["molecule"] or mapping["appraisal_id"]):
        st.info("Choose the molecule column, or the appraisal ID column, "
                "to screen this list.")
        return

    if not st.button("Screen this list", type="primary",
                     key=f"{key}_run"):
        return

    with st.spinner(f"Screening {len(frame):,} rows..."):
        result = screen(data, comparators, frame, mapping,
                        population=population, allow_analogue=analogue)

    stats = result["stats"]
    a, b, c = st.columns(3)
    a.metric("Rows with results", stats["rows_with_results"])
    b.metric("Appraisals returned", stats["appraisals"])
    c.metric("Rows with nothing", stats["rows_without"])

    if stats["appraisals"]:
        st.markdown("**Matched**")
        st.dataframe(result["matched"], width="stretch", hide_index=True,
                     column_config={"Source document": st.column_config
                                    .LinkColumn("Source document")})

    # Shown whether or not anything matched, and never collapsed: a list
    # that returns 28 of 40 rows and says nothing about the other 12 reads
    # as complete coverage.
    if stats["rows_without"]:
        st.markdown(f"**Not matched — {stats['rows_without']} row(s)**")
        st.caption("These are outside the corpus or carry no extracted "
                   "comparator. They are part of the result, not an error.")
        st.dataframe(result["unmatched"], width="stretch", hide_index=True)
    elif stats["appraisals"]:
        st.caption("Every row in the list returned at least one appraisal.")

    if stats["appraisals"] or stats["rows_without"]:
        st.download_button(
            "\U0001F4E5 Download as Excel",
            data=to_workbook(result),
            file_name="platform_screening.xlsx",
            mime="application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet",
            key=f"{key}_download")
        st.caption("Two sheets: Platform_search in the screening-workbook "
                   "column order, and Not matched.")


def to_workbook(result):
    """An .xlsx of the result, built in memory and never written to disk."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        result["matched"].to_excel(writer, sheet_name="Platform_search",
                                   index=False)
        result["unmatched"].to_excel(writer, sheet_name="Not matched",
                                     index=False)
    buffer.seek(0)
    return buffer.getvalue()
