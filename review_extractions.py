"""
Independent review of the data extracted with the Claude API, for the
accuracy benchmark (the validation report).

A second model, Claude Opus 5.5 by default, re-reads the source of what was
extracted and grades every item: ok, wrong (which fields, and why) or
unclear. It also lists what the source holds that nothing covers.

    has_econ        HAS CEESP economic opinions: every part of every opinion,
                    read as the extraction read it (the same 30-page parts)
    gba_costs       G-BA cost evidence: every resolution, read whole
    has_endpoints   HAS clinical endpoints: every section with endpoints, and
                    a random 300 of the sections that returned none
    translations    a random 600 translated passages, for fidelity; the
                    numbers in every translation are also checked here, free

Because every page is read, completeness is measured on every document. The
hand-coded documents (30 G-BA resolutions, 30 HAS opinions) calibrate the
reviewer: how often it agrees with the hand coding. A blind yes/no sheet
lets a person check a random sample of the reviewer's grades, which gives
an accuracy estimate corrected for the reviewer's own errors.

    python review_extractions.py --dry-run              # counts and cost; sends nothing
    python review_extractions.py --pilot 10 --batch submit    # optional trial: 10 per part
    python review_extractions.py --batch submit         # sends what is not reviewed yet
    python review_extractions.py --batch collect        # saves the results (run until done)
    python review_extractions.py --report               # benchmark_review.xlsx + summary
    python review_extractions.py --human-sheet          # the blind yes/no sheet

--only has_econ,gba_costs limits any step to some parts. Nothing is sent
twice: a part already reviewed is skipped. Everything is kept in review/.
"""

import argparse
import atexit
import datetime as dt
import glob
import gzip
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict

import extract_has_econ as E          # PDF reading, page images, API helpers
import has_econ_schema as S

MODEL = "claude-opus-5-5"
PARTS = ("has_econ", "gba_costs", "has_endpoints", "translations")
CODE = {"has_econ": "he", "gba_costs": "gc", "has_endpoints": "hp", "translations": "tr"}
LABEL = {"has_econ": "HAS CEESP economic evidence", "gba_costs": "G-BA cost evidence",
         "has_endpoints": "HAS clinical endpoints", "translations": "Translations"}

OUT_DIR = "review"
SENT_DIR = os.path.join(OUT_DIR, "sent")
RAW_DIR = os.path.join(OUT_DIR, "raw")
PAIRS_CACHE = os.path.join(OUT_DIR, "translation_pairs.json")
BATCH_STATE = os.path.join(OUT_DIR, "batch", "state.json")
REPORT = "benchmark_review.xlsx"
SUMMARY = "benchmark_review_summary.json"
HUMAN = "benchmark_human_check.xlsx"
ADJUDICATE = "benchmark_adjudication.xlsx"
ADJ_CHOICES = ("API right", "Hand coding right", "Both right (different rows)", "Both wrong", "Can't tell")

HAS_HAND = "has_econ_handcoded.json"
GBA_HAND = "gba_costs_handcoded.json"
SECTIONS = "has_clinical_sections.json"
ENDPOINTS = "has_endpoints_full.json"
TRANSLATIONS = "translations.json"

SEED = 2026
EMPTY_SECTIONS = 300            # sections that returned no endpoint, checked for misses
TRANSLATION_SAMPLE = 600
MIN_PASSAGE = 40                # as translate_passages.py
MAX_TOKENS = 16_000
RERUN_TOKENS = 32_000
MAX_RERUNS = 40
BATCH_MAX_REQUESTS = 1_000
BATCH_MAX_BYTES = 90_000_000
PRICES = {"claude-opus-5-5": (2.0, 10.0), "claude-sonnet-5-5": (1.0, 5.0)}   # batch, $ per M tokens
SKIP_FIELDS = {"appraisal_id", "check", "note", "notes", "resolution", "page", "type", "quote",
               "table"}

say = E.say
EXCEL_CELL = 32_000            # Excel holds at most 32,767 characters in a cell


def _xml_safe(value):
    """Text an Excel file can hold: no control characters, no PDFium hyphen
    markers (U+FFFE), at most EXCEL_CELL characters."""
    if isinstance(value, str):
        value = E._UNSAFE.sub(" ", value)
        return value if len(value) <= EXCEL_CELL else value[:EXCEL_CELL] + " …"
    return value


def _safe_frame(frame):
    return frame.apply(lambda col: col.map(_xml_safe)) if len(frame) else frame


def _quiet_openpyxl_exit():
    """openpyxl removes its temporary files when Python exits; on Windows one
    can still be held open (by an interrupted write, or by antivirus), and it
    then prints a PermissionError that hides the real message. Remove them
    here first, quietly."""
    try:
        from openpyxl.worksheet import _writer
    except Exception:                       # noqa: BLE001
        return
    for path in list(getattr(_writer, "ALL_TEMP_FILES", [])):
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
    try:
        _writer.ALL_TEMP_FILES.clear()
    except Exception:                       # noqa: BLE001
        pass


def _guard_openpyxl_exit():
    try:
        from openpyxl.worksheet import _writer     # importing it registers openpyxl's exit hook
    except Exception:                       # noqa: BLE001
        return
    if hasattr(_writer, "ALL_TEMP_FILES"):
        atexit.register(_quiet_openpyxl_exit)      # registered later, so it runs first


def _save_workbook(path, write):
    """write(tmp_path) builds the workbook; it replaces path only when it is
    complete. Returns True, or False with a plain reason printed."""
    tmp = os.path.splitext(path)[0] + ".tmp.xlsx"
    try:
        write(tmp)
        os.replace(tmp, path)
        return True
    except PermissionError:
        say(f"  {path} is open in Excel (or another program): close it and run the same "
            "command again.")
    except Exception as exc:                # noqa: BLE001
        say(f"  {path} could not be written ({type(exc).__name__}: {str(exc)[:200]})")
    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except OSError:
        pass
    return False


# ── the reviewer's instructions ─────────────────────────────────────────────

_GRADE = """Grade every record with one of:
- "ok": every value it gives is printed on its page (or on a page shown with it), and \
every label it gives (population, group, comparator, arm, regimen, scenario, outcome, unit, \
period, cost item, status) matches what the document says about that value.
- "wrong": at least one value or label contradicts the document: a misread figure, a figure \
from another row, column or table, a figure attached to the wrong population, group, \
comparator, arm, scenario, period or outcome, a figure that is calculated rather than \
printed, the wrong record type, or a record whose content is not in these pages.
- "unclear": the pages shown are not enough to tell. Use it sparingly.
For "wrong" and "unclear" give "fields" (the names of the record's fields at fault), "why" \
(one of: value, attribution, type, calculated, not_on_page, duplicate, other) and a "note" \
of at most 20 words.
Do not grade: the quote's exact wording (it only points to the source), the wording of a \
label whose meaning is right, a field the record leaves out, or the English of a translated \
label. Check every record against its page: most will be right, but each must be checked.

Then list what is missed: figures or statements of the record types below that are printed \
in these pages and that no record covers. Only what a careful analyst would record under \
these definitions: not headings, references, footnote numbers or page numbers, and nothing \
a record already covers, even if worded or split differently. For each give "type", "page", \
"what" (at most 15 words, in English), "value" (its main figure as a number, or null) and \
"quote" (at most 80 characters copied from the page).

Reply with one JSON object and nothing else:
{"grades": [{"id": "r1", "v": "ok"}, {"id": "r2", "v": "wrong", "fields": ["low"], \
"why": "value", "note": "the page prints 2.409,44 €"}], "missed": [{"type": "annual", \
"page": 7, "what": "docetaxel annual cost, group b", "value": 12345.67, "quote": "..."}]}
Every record id given must appear exactly once in "grades"."""

_HAS_RULES = """How the records were made (judge them by these rules, not by your own \
preferences):
- One record per figure or statement, of the types below. Figures are recorded as printed: \
never calculated, totalled, averaged or rounded. A difference or a total is recorded only \
where it is printed.
- Amounts are numbers in euros with a decimal point (19 521,80 € -> 19521.8); k€ and M€ are \
converted to euros. Probabilities and price changes are fractions (80 % -> 0.8; -10 % -> -0.1).
- A masked amount (XXX, ■, […], confidentiel) is null with status "Masked"; a drug paid \
within a hospital tariff (GHS, T2A) has status "Bundled".
- Labels, notes and findings are in English; drug, regimen, presentation and population \
names stay as written. "table" is "T" plus the number of the table ("Tableau 27" -> "T27").
- A table printed twice (summary and annex) is recorded once, at its fullest occurrence.
- The opinion summary ("opinion") and the base-case ICERs ("icer") come only from part 1 of \
an opinion; in later parts do not list them as missed."""

_GBA_RULES = """How the records were made (judge them by these rules, not by your own \
preferences):
- One record per row or statement, of the types below. Figures are recorded as printed: \
never calculated, totalled or converted.
- Euro amounts are plain numbers with a decimal point ("2.409,44 €" and "€ 2,409.44" are \
both 2409.44). A range goes in low and high; a single value in both.
- "group" is the patient group as the resolution labels it ("a", "b1", "1a"); "All" when \
there is one population. "arm" is Assessed for the medicine under assessment and every \
regimen it is part of, Comparator for the appropriate comparator therapy and every \
alternative priced against it.
- Text fields are in English; drug, regimen and product names as printed.
- Added benefit: erheblich = Major, beträchtlich = Considerable, gering = Minor, nicht \
quantifizierbar = Non-quantifiable, "Ein Zusatznutzen ist nicht belegt" = Not proven, \
geringerer Nutzen = Less; See subgroup where only subgroups have a verdict. Certainty: \
Beleg = Proof, Hinweis = Indication, Anhaltspunkt = Hint; Orphan assessment for an orphan \
medicine assessed without a comparator.
- A group's patient numbers may be printed in a different section from its verdict: a \
population record is ok if both are in the resolution."""


def system_prompt(part):
    """The reviewer's instructions for a part (the same for every request of
    the part, so the API can cache it)."""
    if part == "has_econ":
        return ("You are an independent reviewer checking data extracted from a French "
                "health-economic opinion of the Haute Autorité de Santé (avis d'efficience or "
                "avis économique of the CEESP). Another system read the opinion and wrote "
                "structured records; you check them against the pages, and you list what the "
                "pages hold that no record covers. Your grades measure the extraction's "
                "accuracy, so be exact and impartial: do not give the benefit of the doubt, "
                "and do not invent faults.\n\n" + _HAS_RULES + "\n\n" + _GRADE
                + "\n\nRecord types\n" + S.prompt_catalogue())
    if part == "gba_costs":
        import extract_gba_costs as G
        return ("You are an independent reviewer checking data extracted from a resolution of "
                "Germany's Federal Joint Committee (G-BA) on the benefit assessment of a "
                "medicine under §35a SGB V, in German or in the G-BA's English translation. "
                "Another system read the resolution and wrote structured records; you check "
                "them against the pages, and you list what the pages hold that no record "
                "covers. Your grades measure the extraction's accuracy, so be exact and "
                "impartial: do not give the benefit of the doubt, and do not invent faults.\n\n"
                + _GBA_RULES + "\n\n" + _GRADE + "\n\nRecord types\n"
                + G.SYSTEM.split("Record types\n", 1)[1])
    if part == "has_endpoints":
        import extract_has_endpoints as P
        return ("You are an independent reviewer checking clinical endpoints extracted from one "
                "section of a French HTA assessment (an avis of the Commission de la "
                "Transparence of the Haute Autorité de Santé). Another system read the section "
                "and listed its endpoints; you check each against the section, and you list "
                "the endpoints the section reports that the list misses. Your grades measure "
                "the extraction's accuracy, so be exact and impartial.\n\n"
                "The instructions the other system followed, which define a correct list:\n"
                "<<<\n" + P.SYSTEM + "\n>>>\n\n"
                "Grade every endpoint with one of:\n"
                "- \"ok\": the section reports it, and its study, comparator, result (copied as "
                "written), category, direction and primary flag match the section and the "
                "instructions.\n"
                "- \"wrong\": a field contradicts the section or the instructions: an endpoint "
                "the section does not report, a result not as written or from another endpoint "
                "or study, the wrong category, direction, comparator or study, or a primary "
                "flag the section does not support.\n"
                "- \"unclear\": the section is not enough to tell. Use it sparingly.\n"
                "For \"wrong\" and \"unclear\" give \"fields\" (the names of the fields at "
                "fault), \"why\" (one of: not_reported, result, category, direction, study, "
                "comparator, primary, duplicate, other) and a \"note\" of at most 20 words. Do "
                "not grade the English wording of endpoint_en when its meaning is right.\n\n"
                "Then list what is missed: endpoints the section reports, under the "
                "instructions above, that no item covers. For each give \"type\" (\"endpoint\"), "
                "\"what\" (the endpoint in English and its study, at most 15 words), \"value\" "
                "(null) and \"quote\" (at most 80 characters copied from the section).\n\n"
                "Reply with one JSON object and nothing else:\n"
                "{\"grades\": [{\"id\": \"e1\", \"v\": \"ok\"}, {\"id\": \"e2\", \"v\": \"wrong\", "
                "\"fields\": [\"direction\"], \"why\": \"direction\", \"note\": \"no significant "
                "difference reported\"}], \"missed\": []}\n"
                "Every endpoint id given must appear exactly once in \"grades\".")
    return ("You are an independent reviewer checking machine translations into English of "
            "passages from French (HAS) and German (G-BA) health technology assessment "
            "documents. The translations are shown to analysts beside the original, and the "
            "original always stays the record. Grade the translation's fidelity:\n"
            "- \"ok\": it says what the original says; style and word choice do not matter.\n"
            "- \"minor\": a small slip that does not change what a reader would conclude "
            "(an awkward term, a lost nuance).\n"
            "- \"major\": a reader would be misled: a number, unit, dose, date or name changed, "
            "a negation lost or added, a verdict or recommendation changed, content left out "
            "or added, or a passage left untranslated.\n"
            "For \"minor\" and \"major\" give \"why\" (one of: number, negation, omission, "
            "addition, meaning, terminology, untranslated, other) and a \"note\" of at most 20 "
            "words.\n\n"
            "Reply with one JSON object and nothing else:\n"
            "{\"grades\": [{\"id\": \"t1\", \"v\": \"ok\"}], \"missed\": []}")


# ── what there is to review ─────────────────────────────────────────────────

def _load_json(path, default=None):
    if not os.path.exists(path):
        return default
    if path.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def task_key(part, doc_id, where):
    """A batch custom_id: letters, digits, _ and -, at most 64 characters."""
    safe = re.sub(r"[^A-Za-z0-9-]+", "_", str(doc_id)).strip("_")
    where = re.sub(r"[^A-Za-z0-9-]+", "_", str(where)).strip("_")
    key = f"{CODE[part]}-{safe}-{where}"
    if len(key) > 64:
        import hashlib
        key = f"{CODE[part]}-{safe[:30]}-{hashlib.sha1(key.encode()).hexdigest()[:12]}-{where[:14]}"
    return key[:64]


def _doc_results(part):
    """Every extracted document of an economic part, from the saved results."""
    if part == "has_econ":
        data = _load_json(E.COMBINED)
        if data:
            return data.get("opinions") or []
        files = sorted(glob.glob(os.path.join(E.OUT_DIR, "opinions", "*.json")))
    else:
        import extract_gba_costs as G
        data = _load_json(G.COMBINED)
        if data:
            return data.get("resolutions") or []
        files = sorted(glob.glob(os.path.join(G.OUT_DIR, "resolutions", "*.json")))
    return [_load_json(f) for f in files]


def _shipped_and_hand(part):
    if part == "has_econ":
        platform = _load_json(E.PLATFORM, {}) or {}
        shipped = {o["appraisal_id"] for o in platform.get("opinions", [])}
        hand = {o["appraisal_id"] for o in (_load_json(HAS_HAND, {}) or {}).get("opinions", [])}
    else:
        import extract_gba_costs as G
        platform = _load_json(G.PLATFORM, {}) or {}
        shipped = set((platform.get("appraisals") or {}).keys())
        hand = set(((_load_json(GBA_HAND, {}) or {}).get("appraisals") or {}).keys())
    return shipped, hand


def _fields(part, rtype):
    if part == "has_econ":
        return S.field_names(rtype) if rtype in S.BY_TYPE else []
    import extract_gba_costs as G
    return [n for n, _k in G.TYPES.get(rtype, [])]


def _item(rid, rec, fields, part):
    out = {"id": rid, "page": rec.get("page"), "type": rec.get("type")}
    if part == "has_econ" and rec.get("table"):
        out["table"] = rec["table"]
    for name in fields:
        if name in SKIP_FIELDS:
            continue
        value = rec.get(name)
        if value is None or value == "":
            continue
        out[name] = value
    if rec.get("quote"):
        out["quote"] = rec["quote"]
    return out


def _pdf_of(part, aid):
    if part == "has_econ":
        return os.path.join(E.PDF_DIR, E.safe_id(aid) + ".pdf")
    import extract_gba_costs as G
    return G.pdf_path({"appraisal_id": aid})


def econ_tasks(part, missing=None):
    """One task per part of a document, as the extraction read it, with the
    records cited in it. missing: a list that collects documents without a PDF."""
    import extract_gba_costs as G
    shipped, hand = _shipped_and_hand(part)
    chunker = E.chunks if part == "has_econ" else G.chunks
    for doc in sorted(_doc_results(part), key=lambda d: d["appraisal_id"]):
        aid = doc["appraisal_id"]
        pdf = _pdf_of(part, aid)
        if not os.path.exists(pdf):
            if missing is not None:
                missing.append(aid)
            continue
        pages = E.read_pages(pdf)
        spans = chunker(pages)
        first = {k: pages[a]["page"] for k, (a, b) in enumerate(spans)}
        last = {k: pages[b - 1]["page"] for k, (a, b) in enumerate(spans)}

        def chunk_of(page):
            for k in first:
                if isinstance(page, int) and first[k] <= page <= last[k]:
                    return k
            return 0

        by_chunk = defaultdict(list)
        for rec in doc.get("records") or []:
            by_chunk[chunk_of(rec.get("page"))].append(rec)
        for k, (a, b) in enumerate(spans):
            recs = by_chunk[k]
            items = [_item(f"r{i + 1}", r, _fields(part, r.get("type")), part)
                     for i, r in enumerate(recs)]
            yield {"part": part, "key": task_key(part, aid, f"c{k + 1}"), "doc": aid,
                   "medicine": doc.get("medicine") or "", "url": doc.get("url") or "",
                   "date": doc.get("opinion_date") or doc.get("decision_date") or "",
                   "pdf": pdf, "chunk": k, "chunks": len(spans), "first": first[k], "last": last[k],
                   "shipped": aid in shipped, "hand": aid in hand,
                   "items": items, "records": recs,
                   "_pages": pages[a:b]}


def _section_index():
    """{"CT-1001#3.2": section} for the sections the endpoint run read."""
    import extract_has_endpoints as P
    data = _load_json(SECTIONS)
    if data is None:
        return None, {}
    index, docs = {}, {}
    for aid, doc in data.items():
        docs[aid] = doc
        for s in P.sections_of(doc):
            index[f"{aid}#{s['number']}"] = s
    return index, docs


_ENDPOINT_FIELDS = ("endpoint", "endpoint_en", "category", "study", "comparator", "result",
                    "direction", "primary")


def endpoint_tasks(seed=SEED, missing=None):
    found = _load_json(ENDPOINTS)
    index, docs = _section_index()
    if found is None or index is None:
        if missing is not None:
            missing.append(ENDPOINTS if found is None else SECTIONS)
        return
    full = sorted(k for k, v in found.items() if isinstance(v, list) and v)
    empty = sorted(k for k, v in found.items() if isinstance(v, list) and not v)
    picked_empty = set(random.Random(seed).sample(empty, min(EMPTY_SECTIONS, len(empty))))
    for slot in full + sorted(picked_empty):
        section = index.get(slot)
        if section is None:
            if missing is not None:
                missing.append(slot)
            continue
        aid, number = slot.split("#", 1)
        items = []
        for i, e in enumerate(found[slot]):
            item = {"id": f"e{i + 1}"}
            for f in _ENDPOINT_FIELDS:
                v = e.get(f)
                if v not in (None, ""):
                    item[f] = v
            items.append(item)
        doc = docs.get(aid) or {}
        yield {"part": "has_endpoints", "key": task_key("has_endpoints", aid, f"s{number}"),
               "doc": aid, "medicine": doc.get("medicine") or doc.get("drug") or "",
               "url": doc.get("url") or doc.get("pdf_url") or "", "section": number,
               "role": section.get("role"), "first": section.get("page"),
               "last": section.get("page_end"), "empty": slot in picked_empty,
               "items": items, "records": found[slot], "text": section.get("text") or ""}


def translation_pairs():
    """[(key, source, language, english)] for every translated passage, from
    the workbook the translations were made from (cached in review/)."""
    cached = _load_json(PAIRS_CACHE)
    if cached is not None:
        return [tuple(p) for p in cached]
    done = _load_json(TRANSLATIONS)
    if not done:
        return []
    import translate_passages as T
    workbook = next((w for w in T.WORKBOOKS if os.path.exists(w)), None)
    if workbook is None:
        return []
    say("Reading the workbook's passages (once; kept in review/)…")
    jobs = T.collect(workbook, MIN_PASSAGE)
    pairs = sorted((k, text, lang, done[k]) for k, (text, lang) in jobs.items()
                   if isinstance(done.get(k), str) and done[k].strip())
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(PAIRS_CACHE, "w", encoding="utf-8") as f:
        json.dump(pairs, f, ensure_ascii=False)
    return pairs


def translation_tasks(seed=SEED, missing=None):
    pairs = translation_pairs()
    if not pairs:
        if missing is not None:
            missing.append(TRANSLATIONS)
        return
    for k, src, lang, en in random.Random(seed).sample(pairs, min(TRANSLATION_SAMPLE, len(pairs))):
        yield {"part": "translations", "key": task_key("translations", k, "t"), "doc": k,
               "language": {"fr": "French", "de": "German"}.get(lang, lang),
               "items": [{"id": "t1"}], "records": [{"source": src, "english": en}],
               "source": src, "english": en}


def tasks(parts, missing=None, seed=SEED):
    """Every review task of the parts asked for. missing: {part: [what]}."""
    missing = missing if missing is not None else {}
    for part in parts:
        gone = missing.setdefault(part, [])
        if part in ("has_econ", "gba_costs"):
            yield from econ_tasks(part, gone)
        elif part == "has_endpoints":
            yield from endpoint_tasks(seed, gone)
        else:
            yield from translation_tasks(seed, gone)


# ── the request ─────────────────────────────────────────────────────────────

def _records_text(items, noun="Records", where="these pages"):
    if not items:
        return (f"No {noun.lower()} were extracted from {where}: grade nothing, and list what "
                "is missed. Reply with the JSON object.")
    lines = "\n".join(json.dumps(i, ensure_ascii=False) for i in items)
    return (f"{noun} extracted from {where} ({len(items)}), one per line:\n{lines}\n\n"
            f"Grade every one of them and list what is missed. Reply with the JSON object.")


def user_blocks(task, render=True):
    part = task["part"]
    if part in ("has_econ", "gba_costs"):
        kind = "HAS economic opinion" if part == "has_econ" else "G-BA resolution"
        head = (f"Document: {kind} {task['doc']} — {task.get('medicine') or 'medicine not given'}. "
                f"Pages {task['first']}–{task['last']} (part {task['chunk'] + 1} of "
                f"{task['chunks']}).\n")
        if part == "has_econ":
            head += ("The opinion summary and base-case ICERs are expected from this part.\n"
                     if task["chunk"] == 0 else
                     "Opinion and icer records come only from part 1: do not list them as missed.\n")
        pages = task.get("_pages")
        if pages is None:          # rebuilt from the manifest
            all_pages = E.read_pages(task["pdf"])
            pages = [p for p in all_pages if task["first"] <= p["page"] <= task["last"]]
        blocks, run = [{"type": "text", "text": head}], []
        for p in pages:
            if p["scanned"]:
                if run:
                    blocks.append({"type": "text", "text": "\n".join(run)})
                    run = []
                blocks.append({"type": "text", "text": f"<<<PAGE {p['page']}>>> (scanned image)"})
                data = E.page_image(task["pdf"], p["page"]) if render else ""
                blocks.append({"type": "image", "source": {"type": "base64",
                                                             "media_type": "image/jpeg", "data": data}})
            else:
                run.append(f"<<<PAGE {p['page']}>>>\n{p['text'].strip()}")
        if run:
            blocks.append({"type": "text", "text": "\n".join(run)})
        blocks.append({"type": "text", "text": _records_text(task["items"])})
        return blocks
    if part == "has_endpoints":
        head = (f"HAS opinion {task['doc']}, section {task.get('section')} ({task.get('role')}), "
                f"pages {task.get('first')}–{task.get('last')}:\n<<<SECTION\n{task['text']}\nSECTION>>>")
        return [{"type": "text", "text": head},
                {"type": "text", "text": _records_text(task["items"], "Endpoints", "this section")}]
    return [{"type": "text", "text": f"Original ({task['language']}):\n<<<\n{task['source']}\n>>>\n\n"
                                     f"English translation:\n<<<\n{task['english']}\n>>>\n\n"
                                     "Grade the translation (id t1). Reply with the JSON object."}]


def request_body(task, model, max_tokens=MAX_TOKENS, render=True):
    return {"model": model, "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system_prompt(task["part"]),
                        "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user_blocks(task, render)}]}


# ── saved state ─────────────────────────────────────────────────────────────

def sent_path(key):
    return os.path.join(SENT_DIR, key + ".json")


def raw_path(key):
    return os.path.join(RAW_DIR, key + ".json")


def reviewed(key):
    return os.path.exists(raw_path(key))


def manifest(task):
    """What was sent, kept so the results can be read without rebuilding."""
    return {k: v for k, v in task.items() if not k.startswith("_")}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def save_result(key, text, message, source):
    _write(raw_path(key), {"key": key, "text": text, "model": message.get("model"),
                           "usage": message.get("usage") or {}, "stop": message.get("stop_reason"),
                           "source": source, "saved": dt.datetime.now().isoformat(timespec="seconds")})


def _load_state():
    return _load_json(BATCH_STATE, {"batches": []}) or {"batches": []}


def _save_state(state):
    _write(BATCH_STATE, state)


# ── reading the reviewer's answer ───────────────────────────────────────────

def parse_review(text):
    """The reviewer's JSON object as {"grades": [...], "missed": [...]}, or None."""
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", str(text or "").strip())
    start = t.find("{")
    if start < 0:
        return None
    depth, end, in_str, esc = 0, None, False, False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        return None
    try:
        obj = json.loads(t[start:end])
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("grades", []), list):
        return None
    grades = [g for g in obj.get("grades") or [] if isinstance(g, dict)]
    missed = [m for m in obj.get("missed") or [] if isinstance(m, dict)]
    return {"grades": grades, "missed": missed}


_VERDICT = {"ok": "ok", "correct": "ok", "right": "ok", "wrong": "wrong", "error": "wrong",
            "incorrect": "wrong", "unclear": "unclear", "cannot_tell": "unclear",
            "minor": "minor", "major": "major"}


def verdict_of(grade):
    return _VERDICT.get(str((grade or {}).get("v") or (grade or {}).get("verdict") or "").strip().lower())


# ── sending ─────────────────────────────────────────────────────────────────

def _pending(parts, pilot=None, seed=SEED):
    missing = {}
    per_part = Counter()
    for task in tasks(parts, missing, seed):
        if reviewed(task["key"]):
            continue
        if pilot is not None:
            if per_part[task["part"]] >= pilot:
                continue
            per_part[task["part"]] += 1
        yield task
    for part, gone in missing.items():
        if gone:
            say(f"  {LABEL[part]}: {len(gone)} skipped, source not on this computer "
                f"(e.g. {gone[0]})")


def _http():
    import requests
    return requests


def preflight(key, model, task):
    """The first request, sent directly: are the key, the model and the credit
    accepted, and does the answer read? Its result is kept, so nothing is lost."""
    body = request_body(task, model)
    try:
        message = E.post(key, body)
    except RuntimeError as exc:
        raise SystemExit(f"The API turned down the test request, so nothing was sent:\n  {exc}\n"
                         "Send me this message if it is not clear.")
    text = E._text_of(message)
    parsed = parse_review(text)
    if parsed is None:
        raise SystemExit("The reviewer's first answer could not be read as JSON. Nothing else was "
                         f"sent. Its start:\n  {text[:300]!r}\nSend me this message.")
    _write(sent_path(task["key"]), manifest(task))
    save_result(task["key"], text, message, "direct")
    n = len(task["items"])
    graded = sum(1 for g in parsed["grades"] if verdict_of(g))
    say(f"  test request: {task['doc']} — {graded} of {n} items graded, "
        f"{len(parsed['missed'])} listed as missed")


def batch_submit(parts, key, model, pilot=None, seed=SEED):
    requests = _http()
    state = _load_state()
    running = []
    for b in state["batches"]:
        try:
            if E._batch_info(key, b["id"]).get("processing_status") != "ended":
                running.append(b["id"])
        except RuntimeError as exc:
            say(f"  could not look up {b['id']} ({exc}); assumed finished")
    if running:
        raise SystemExit(f"{len(running)} review batch(es) still running: run --batch collect once "
                         "they end. Sending again now would pay twice.")
    group, size, sent, tested = [], 0, 0, False

    def send():
        nonlocal group, size, sent
        if not group:
            return
        resp = requests.post(E.BATCH_URL, headers=E._headers(key), json={"requests": group},
                             timeout=1800)
        if resp.status_code >= 400:
            raise RuntimeError(f"batch API {resp.status_code}: {resp.text[:500]}")
        state["batches"].append({"id": resp.json()["id"], "n": len(group),
                                 "sent": dt.datetime.now().isoformat(timespec="seconds"),
                                 "model": model})
        _save_state(state)
        sent += len(group)
        say(f"  sent batch {state['batches'][-1]['id']} ({len(group)} requests)")
        group, size = [], 0

    for task in _pending(parts, pilot, seed):
        if not tested:
            preflight(key, model, task)
            tested = True
            continue
        _write(sent_path(task["key"]), manifest(task))
        item = {"custom_id": task["key"], "params": request_body(task, model)}
        weight = len(json.dumps(item))
        if group and (len(group) >= BATCH_MAX_REQUESTS or size + weight > BATCH_MAX_BYTES):
            send()
        group.append(item)
        size += weight
    send()
    if sent:
        say(f"\n{sent} review requests sent. Batches usually end within an hour or two: then run "
            "--batch collect.")
    elif tested:
        say("\nOnly the test request was needed: run --report.")
    else:
        say("Nothing left to send: run --batch collect, then --report.")


def batch_collect(key, model):
    requests = _http()
    state = _load_state()
    if not state["batches"]:
        raise SystemExit("No review batch has been sent yet: run --batch submit first.")
    waiting = saved = 0
    failed, cut, unreadable = Counter(), [], []
    used = Counter()
    for b in state["batches"]:
        info = E._batch_info(key, b["id"])
        counts = info.get("request_counts") or {}
        if info.get("processing_status") != "ended" or not info.get("results_url"):
            waiting += 1
            say(f"  {b['id']}: still running — {counts.get('succeeded', 0)} done, "
                f"{counts.get('processing', 0)} to go")
            continue
        resp = requests.get(info["results_url"], headers=E._headers(key), timeout=1800)
        if resp.status_code >= 400:
            say(f"  {b['id']}: results not available ({resp.status_code})")
            continue
        resp.encoding = "utf-8"
        new = 0
        for line in resp.text.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            cid = str(item.get("custom_id") or "")
            result = item.get("result") or {}
            if reviewed(cid):
                continue
            if result.get("type") != "succeeded":
                failed[f"{result.get('type')}: {E._error_text(result)}"[:200]] += 1
                continue
            message = result.get("message") or {}
            for k, v in (message.get("usage") or {}).items():
                if isinstance(v, (int, float)):
                    used[k] += v
            if message.get("stop_reason") == "max_tokens":
                cut.append(cid)
                continue
            text = E._text_of(message)
            if parse_review(text) is None:
                unreadable.append(cid)
                continue
            save_result(cid, text, message, b["id"])
            new += 1
        saved += new
        say(f"  {b['id']}: ended — {new} saved now")
    for n, cid in enumerate(cut[:MAX_RERUNS], 1):
        m = _load_json(sent_path(cid))
        if not m:
            continue
        say(f"  rerunning {cid} directly with more room ({n} of {min(len(cut), MAX_RERUNS)})")
        try:
            message = E.post(key, request_body(m, model, max_tokens=RERUN_TOKENS))
            text = E._text_of(message)
            if parse_review(text) is not None:
                save_result(cid, text, message, "rerun")
                saved += 1
            else:
                unreadable.append(cid)
        except Exception as exc:              # noqa: BLE001
            say(f"    failed ({type(exc).__name__}: {str(exc)[:150]})")
    if used:
        say(f"  tokens used by the batches: {used.get('input_tokens', 0) / 1e6:.2f}M in, "
            f"{used.get('cache_read_input_tokens', 0) / 1e6:.2f}M read from cache, "
            f"{used.get('output_tokens', 0) / 1e6:.2f}M out")
    total = len(glob.glob(os.path.join(RAW_DIR, "*.json")))
    say(f"\n{saved} reviews saved in this run; {total} in all.")
    if failed:
        say("Failed inside the batches (they will be sent again by --batch submit):")
        for reason, k in failed.most_common(3):
            say(f"    {k} × {reason}")
    if unreadable:
        say(f"{len(unreadable)} answer(s) could not be read; --batch submit sends them again.")
    if waiting:
        say(f"{waiting} batch(es) still running: run --batch collect again later.")
    else:
        say("All batches have ended: run --batch submit once more to send anything that failed "
            "(it says if nothing is left), then --report.")
    return waiting


# ── cost ────────────────────────────────────────────────────────────────────

def _task_tokens(task):
    """(input, output) tokens a review is likely to use."""
    system = len(system_prompt(task["part"])) / 3.6
    if task["part"] in ("has_econ", "gba_costs"):
        body = sum(E.IMAGE_TOKENS if p["scanned"] else len(p["text"]) / 3.0 for p in task["_pages"])
        items = sum(len(json.dumps(i, ensure_ascii=False)) for i in task["items"]) / 3.0
        out = 60 + 18 * len(task["items"]) + 40 * max(1, task["last"] - task["first"] + 1) / 10
    elif task["part"] == "has_endpoints":
        body = len(task["text"]) / 3.0
        items = sum(len(json.dumps(i, ensure_ascii=False)) for i in task["items"]) / 3.2
        out = 60 + 22 * len(task["items"])
    else:
        body = (len(task["source"]) + len(task["english"])) / 3.2
        items, out = 0, 60
    return system, body + items + 80, out


def dry_run(parts, model, pilot=None, seed=SEED):
    price_in, price_out = PRICES.get(model, PRICES[MODEL])
    rows = {p: Counter() for p in parts}
    missing = {}
    per_part = Counter()
    for task in tasks(parts, missing, seed):
        r = rows[task["part"]]
        if reviewed(task["key"]):
            r["done"] += 1
            continue
        if pilot is not None:
            if per_part[task["part"]] >= pilot:
                continue
            per_part[task["part"]] += 1
        system, user, out = _task_tokens(task)
        r["tasks"] += 1
        r["items"] += len(task["items"])
        r["system"] += system
        r["user"] += user
        r["out"] += out
        if task["part"] in ("has_econ", "gba_costs"):
            r["docs"] += task["chunk"] == 0
    say(f"\nReview with {model} at batch prices (${price_in:g} in, ${price_out:g} out per million "
        "tokens; check current prices before sending):\n")
    total_low = total_high = 0.0
    for part in parts:
        r = rows[part]
        if not r["tasks"] and not r["done"]:
            say(f"  {LABEL[part]}: nothing to review here ({', '.join(missing.get(part, [])[:1]) or 'no data'})")
            continue
        low = ((r["user"] + 0.1 * r["system"]) * price_in + r["out"] * price_out) / 1e6
        high = ((r["user"] + r["system"]) * price_in + r["out"] * price_out) / 1e6
        total_low += low
        total_high += high
        what = (f"{r['docs']:,} documents, " if r["docs"] else "") + f"{r['tasks']:,} requests, {r['items']:,} items"
        say(f"  {LABEL[part]}: {what}; about {(r['user'] + r['system']) / 1e6:.1f}M input and "
            f"{r['out'] / 1e6:.2f}M output tokens; about ${low:,.0f}–${high:,.0f}"
            + (f" ({r['done']:,} already reviewed)" if r["done"] else ""))
        if missing.get(part):
            say(f"      {len(missing[part])} skipped: source not on this computer (e.g. {missing[part][0]})")
    say(f"\n  In all: about ${total_low:,.0f}–${total_high:,.0f} (the lower figure if the API "
        "caches the instructions, as it usually does).")


# ── the report ──────────────────────────────────────────────────────────────

def wilson(k, n, z=1.96):
    if not n:
        return None, None, None
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return p, (c - h) / d, (c + h) / d


def _boot(groups, stat, reps=1000, seed=SEED):
    """95% interval of stat over documents resampled with replacement.
    groups: {doc: payload}; stat(list of payloads) -> float or None."""
    keys = list(groups)
    if len(keys) < 2:
        return None, None
    rnd = random.Random(seed)
    vals = []
    for _ in range(reps):
        v = stat([groups[keys[rnd.randrange(len(keys))]] for _ in keys])
        if v is not None:
            vals.append(v)
    if len(vals) < 20:
        return None, None
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def load_reviews(parts):
    """[(manifest, parsed answer)] for every saved review of the parts."""
    out = []
    for path in sorted(glob.glob(os.path.join(RAW_DIR, "*.json"))):
        raw = _load_json(path)
        m = _load_json(sent_path(raw["key"]))
        if not m or m.get("part") not in parts:
            continue
        out.append((m, parse_review(raw.get("text")), raw))
    return out


def item_rows(reviews):
    """One row per item reviewed."""
    rows = []
    for m, parsed, _raw in reviews:
        grades = {}
        for g in (parsed or {}).get("grades", []):
            gid = str(g.get("id") or "")
            if gid and gid not in grades:
                grades[gid] = g
        for item, rec in zip(m["items"], m["records"]):
            g = grades.get(item["id"])
            v = verdict_of(g) if g else None
            fields = g.get("fields") if g and isinstance(g.get("fields"), list) else []
            rows.append({"part": m["part"], "doc": m["doc"], "key": m["key"], "id": item["id"],
                         "shipped": m.get("shipped"), "hand": m.get("hand"), "empty": m.get("empty"),
                         "url": m.get("url") or "", "type": rec.get("type") if isinstance(rec, dict) else None,
                         "page": rec.get("page") if isinstance(rec, dict) else None,
                         "check": rec.get("check") if isinstance(rec, dict) else None,
                         "verdict": v or "not graded",
                         "fields": [str(f) for f in fields][:8],
                         "why": str((g or {}).get("why") or "")[:40],
                         "note": str((g or {}).get("note") or "")[:300],
                         "item": item, "rec": rec})
    return rows


def missed_rows(reviews):
    rows = []
    for m, parsed, _raw in reviews:
        for x in (parsed or {}).get("missed", []):
            page = x.get("page")
            rows.append({"part": m["part"], "doc": m["doc"], "key": m["key"],
                         "shipped": m.get("shipped"), "hand": m.get("hand"), "empty": m.get("empty"),
                         "url": m.get("url") or "",
                         "type": str(x.get("type") or "").strip().lower()[:40],
                         "page": page if isinstance(page, int) else m.get("first"),
                         "what": str(x.get("what") or "")[:200], "value": x.get("value"),
                         "quote": str(x.get("quote") or "")[:200]})
    return rows


def _rate(rows, good=("ok",), bad=("wrong",)):
    k = sum(r["verdict"] in good for r in rows)
    n = k + sum(r["verdict"] in bad for r in rows)
    p, lo, hi = wilson(k, n)
    return {"n": len(rows), "graded": n, "ok": k, "accuracy": p, "low": lo, "high": hi,
            "unclear": sum(r["verdict"] == "unclear" for r in rows),
            "not_graded": sum(r["verdict"] == "not graded" for r in rows)}


def _doc_accuracy(payloads):
    ok = sum(p[0] for p in payloads)
    n = sum(p[1] for p in payloads)
    return ok / n if n else None


def econ_summary(part, rows, missed):
    """Accuracy and completeness of an economic part, by scope and type."""
    mine = [r for r in rows if r["part"] == part]
    gone = [x for x in missed if x["part"] == part]
    out = {"documents": len({r["doc"] for r in mine} | {x["doc"] for x in gone}),
           "items": len(mine)}
    for scope, keep in (("shipped", True), ("held back", False)):
        rs = [r for r in mine if bool(r["shipped"]) == keep]
        ms = [x for x in gone if bool(x["shipped"]) == keep]
        if not rs and not ms:
            continue
        head = _rate(rs)
        per_doc = defaultdict(lambda: [0, 0, 0, 0])      # ok, graded, captured, missed
        for r in rs:
            d = per_doc[r["doc"]]
            d[0] += r["verdict"] == "ok"
            d[1] += r["verdict"] in ("ok", "wrong")
            d[2] += r["verdict"] in ("ok", "wrong", "unclear")
        for x in ms:
            per_doc[x["doc"]][3] += 1
        head["ci_documents"] = _boot(per_doc, lambda ps: _doc_accuracy(ps))
        captured = sum(d[2] for d in per_doc.values())
        n_missed = sum(d[3] for d in per_doc.values())
        head["missed"] = n_missed
        head["completeness"] = captured / (captured + n_missed) if captured + n_missed else None
        head["completeness_ci"] = _boot(per_doc, lambda ps: (sum(p[2] for p in ps) / (
            sum(p[2] for p in ps) + sum(p[3] for p in ps))) if sum(p[2] + p[3] for p in ps) else None)
        head["documents"] = len(per_doc)
        head["documents_all_ok"] = sum(1 for d in per_doc.values() if d[1] and d[0] == d[1])
        by_type = {}
        for t in sorted({r["type"] for r in rs if r["type"]} | {x["type"] for x in ms if x["type"]}):
            rt = [r for r in rs if r["type"] == t]
            row = _rate(rt)
            got = sum(r["verdict"] in ("ok", "wrong", "unclear") for r in rt)
            miss = sum(1 for x in ms if x["type"] == t)
            row["missed"] = miss
            row["completeness"] = got / (got + miss) if got + miss else None
            by_type[t] = row
        head["by_type"] = by_type
        head["why"] = dict(Counter(r["why"] or "?" for r in rs if r["verdict"] == "wrong").most_common())
        head["fields"] = dict(Counter(f for r in rs if r["verdict"] == "wrong" for f in r["fields"]).most_common(15))
        head["by_check"] = {}
        for label in sorted({r["check"] for r in rs if r["check"]}):
            rc = [r for r in rs if r["check"] == label]
            head["by_check"][label] = _rate(rc)
        out[scope] = head
    return out


def endpoint_summary(rows, missed):
    mine = [r for r in rows if r["part"] == "has_endpoints" and not r["empty"]]
    gone = [x for x in missed if x["part"] == "has_endpoints"]
    head = _rate(mine)
    per_doc = defaultdict(lambda: [0, 0, 0, 0])
    for r in mine:
        d = per_doc[r["key"]]
        d[0] += r["verdict"] == "ok"
        d[1] += r["verdict"] in ("ok", "wrong")
        d[2] += r["verdict"] in ("ok", "wrong", "unclear")
    for x in gone:
        if not x["empty"]:
            per_doc[x["key"]][3] += 1
    head["ci_sections"] = _boot(per_doc, lambda ps: _doc_accuracy(ps))
    captured = sum(d[2] for d in per_doc.values())
    n_missed = sum(d[3] for d in per_doc.values())
    head["missed"] = n_missed
    head["completeness"] = captured / (captured + n_missed) if captured + n_missed else None
    head["sections"] = len(per_doc)
    head["by_category"] = {}
    for cat in sorted({(r["item"] or {}).get("category") for r in mine if (r["item"] or {}).get("category")}):
        head["by_category"][cat] = _rate([r for r in mine if (r["item"] or {}).get("category") == cat])
    head["why"] = dict(Counter(r["why"] or "?" for r in mine if r["verdict"] == "wrong").most_common())
    head["fields"] = dict(Counter(f for r in mine if r["verdict"] == "wrong" for f in r["fields"]).most_common(10))
    # a section that returned no endpoint has no items: report() counts the
    # ones reviewed; here, those the reviewer found endpoints in after all
    head["empty_sections_checked"] = None
    head["empty_sections_with_misses"] = len({x["key"] for x in gone if x["empty"]})
    return head


def translation_summary(rows, pairs):
    mine = [r for r in rows if r["part"] == "translations"]
    head = {"n": len(mine)}
    for v in ("ok", "minor", "major", "not graded"):
        head[v] = sum(r["verdict"] == v for r in mine)
    graded = head["ok"] + head["minor"] + head["major"]
    head["no_major"], head["low"], head["high"] = wilson(head["ok"] + head["minor"], graded)
    head["exact"] = wilson(head["ok"], graded)[0]
    head["why"] = dict(Counter(r["why"] or "?" for r in mine if r["verdict"] in ("minor", "major")).most_common())
    keep, bad = number_check(pairs)
    head["numbers_checked"] = len(pairs)
    head["numbers_kept"] = keep
    head["numbers_share"] = keep / len(pairs) if pairs else None
    return head, bad


_NUMBER = re.compile(r"\d+(?:(?:[.,]|[ \u00a0\u202f\u2009](?=\d{3}(?!\d)))\d+)*")


def _numbers(text):
    return Counter(re.sub(r"\D", "", m.group(0)).lstrip("0") or "0" for m in _NUMBER.finditer(text or ""))


def number_check(pairs):
    """How many translations keep every number of their original, and the rest."""
    keep, bad = 0, []
    for k, src, lang, en in pairs:
        a, b = _numbers(src), _numbers(en)
        lost = a - b
        if not lost:
            keep += 1
        else:
            bad.append({"key": k, "language": lang, "lost": ", ".join(sorted(lost.elements()))[:200],
                        "source": src[:500], "english": en[:500]})
    return keep, bad


# calibration: the reviewer against the hand coding

def _truth_has(rows):
    import score_has_econ as SH
    hand = _load_json(HAS_HAND, {}) or {}
    gold = [dict(r, appraisal_id=r.get("appraisal_id") or op["appraisal_id"])
            for op in hand.get("opinions", []) for r in op.get("records", []) if r.get("type") != "opinion"]
    ids = {op["appraisal_id"] for op in hand.get("opinions", [])}
    mine = [r for r in rows if r["part"] == "has_econ" and r["doc"] in ids and r["type"] != "opinion"]
    extracted = []
    for r in mine:
        rec = dict(r["rec"], appraisal_id=r["doc"])
        r["_rec"] = rec
        extracted.append(rec)
    pairs, unmatched = SH.match(gold, extracted)
    truth = {}
    for g, e, both, agree in pairs:
        if e is not None:
            truth[id(e)] = "agrees" if (both == 0 or agree == both) else "figures differ"
    for e in unmatched:
        truth[id(e)] = "not in hand coding"
    gold_missed = Counter((g["appraisal_id"], g["type"]) for g, e, *_x in pairs if e is None)
    gold_of = {id(e): g for g, e, *_x in pairs if e is not None}
    for r in mine:
        r["_gold"] = gold_of.get(id(r["_rec"]))
    return {id(r): truth.get(id(r["_rec"]), "not in hand coding") for r in mine}, mine, gold_missed


def _truth_gba(rows):
    import score_gba_costs as SG
    gold = SG.load_gold(GBA_HAND) if os.path.exists(GBA_HAND) else []
    ids = {g["appraisal_id"] for g in gold}
    mine = [r for r in rows if r["part"] == "gba_costs" and r["doc"] in ids and r["type"] in SG.TYPES]
    extracted = []
    for r in mine:
        rec = dict(r["rec"], appraisal_id=r["doc"])
        r["_rec"] = rec
        extracted.append(rec)
    pairs, unmatched = SG.match(gold, extracted)
    truth = {}
    for g, e in pairs:
        if e is None:
            continue
        nums = SG.TYPES[g["type"]][2]
        same = all(SG._close(g.get(n), e.get(n), n) is not False for n in nums)
        if g.get("arm") and e.get("arm") and g["arm"] != e["arm"]:
            same = False
        truth[id(e)] = "agrees" if same else "figures differ"
    for e in unmatched:
        truth[id(e)] = "not in hand coding"
    gold_missed = Counter((g["appraisal_id"], g["type"]) for g, e in pairs if e is None)
    gold_of = {id(e): g for g, e in pairs if e is not None}
    for r in mine:
        r["_gold"] = gold_of.get(id(r["_rec"]))
    return {id(r): truth.get(id(r["_rec"]), "not in hand coding") for r in mine}, mine, gold_missed


def calibration(part, rows, missed):
    try:
        truth, mine, gold_missed = (_truth_has if part == "has_econ" else _truth_gba)(rows)
    except Exception as exc:                 # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}
    if not mine:
        return {}
    table = Counter((truth[id(r)], r["verdict"]) for r in mine)
    agrees = [r for r in mine if truth[id(r)] == "agrees" and r["verdict"] in ("ok", "wrong")]
    differs = [r for r in mine if truth[id(r)] == "figures differ" and r["verdict"] in ("ok", "wrong")]
    extra = [r for r in mine if truth[id(r)] == "not in hand coding" and r["verdict"] in ("ok", "wrong")]
    spec = wilson(sum(r["verdict"] == "ok" for r in agrees), len(agrees))
    sens = wilson(sum(r["verdict"] == "wrong" for r in differs), len(differs))
    # omissions: the hand coder's rows the extraction missed, against the
    # reviewer's missed items of the same type in the same document
    rev_missed = Counter((x["doc"], x["type"]) for x in missed if x["part"] == part and x["hand"])
    found = sum(min(n, rev_missed.get(k, 0)) for k, n in gold_missed.items())
    total = sum(gold_missed.values())
    return {"documents": len({r["doc"] for r in mine}), "records": len(mine),
            "table": {f"{t} / {v}": n for (t, v), n in sorted(table.items())},
            "ok_when_hand_agrees": spec[0], "ok_when_hand_agrees_ci": spec[1:],
            "n_agrees": len(agrees),
            "wrong_when_figures_differ": sens[0], "wrong_when_figures_differ_ci": sens[1:],
            "n_differs": len(differs),
            "not_in_hand_coding_ok": (sum(r["verdict"] == "ok" for r in extra) / len(extra)) if extra else None,
            "n_not_in_hand_coding": len(extra),
            "omissions_hand": total, "omissions_flagged": found,
            "omissions_share": found / total if total else None}


# the blind human check

def write_human_sheet(rows, per_ok=25, per_flag=15, seed=SEED, path=HUMAN):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    rnd = random.Random(seed)
    picked, strata = [], {}
    for part in PARTS:
        mine = [r for r in rows if r["part"] == part and r["verdict"] != "not graded"]
        if not mine:
            continue
        good = [r for r in mine if r["verdict"] == "ok"]
        flag = [r for r in mine if r["verdict"] != "ok"]
        strata[part] = {"ok": len(good), "flagged": len(flag)}
        picked += [(r, "ok") for r in rnd.sample(good, min(per_ok, len(good)))]
        picked += [(r, "flagged") for r in rnd.sample(flag, min(per_flag, len(flag)))]
    rnd.shuffle(picked)
    wb = Workbook()
    ws = wb.active
    ws.title = "Check"
    head = ["No.", "Data", "Document", "Where", "Open the source", "What was extracted",
            "Source words", "Your verdict", "Your note"]
    ws.append(head)
    for cell in ws[1]:
        cell.font = Font(name="Arial", bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EEF7")
    key_rows = []
    for n, (r, stratum) in enumerate(picked, 1):
        what, words, where, link = describe(r)
        ws.append([_xml_safe(v) for v in (n, LABEL[r["part"]], r["doc"], where, "open" if link else "",
                                          what, words, "", "")])
        if link:
            ws.cell(row=n + 1, column=5).hyperlink = link
            ws.cell(row=n + 1, column=5).font = Font(name="Arial", color="1F5FBF", underline="single")
        key_rows.append([n, r["part"], r["key"], r["id"], r["verdict"], stratum])
    dv = DataValidation(type="list", formula1='"Correct,Wrong,Can\'t tell"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"H2:H{len(picked) + 1}")
    for col, width in zip("ABCDEFGHI", (6, 24, 14, 12, 9, 60, 60, 13, 30)):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if cell.font is None or not cell.hyperlink:
                cell.font = Font(name="Arial", size=10)
    for cell in ws["H"][1:]:
        cell.fill = PatternFill("solid", fgColor="FFF2CC")
    ws.freeze_panes = "A2"
    how = wb.create_sheet("How to check")
    for line in ("Open each source with the link (the PDF opens at the page) and decide whether "
                 "what was extracted is correct.",
                 "Your verdict: Correct, Wrong, or Can't tell. A note is optional.",
                 "The rows are a random mix of items the reviewer passed and items it flagged; "
                 "which is which is hidden so the check stays blind.",
                 "Any number of rows can be left blank. Save the file under the same name and run "
                 "python review_extractions.py --report."):
        how.append([line])
    how.column_dimensions["A"].width = 120
    key = wb.create_sheet("key")
    key.append(["No.", "part", "key", "id", "reviewer", "stratum"])
    for row in key_rows:
        key.append(row)
    key.append([])
    key.append(["population", json.dumps(strata)])
    key.sheet_state = "hidden"
    if not _save_workbook(path, wb.save):
        raise SystemExit("The sheet was not written.")
    return len(picked), strata


def describe(r):
    """(what was extracted, source words, where, link) for a person to check."""
    item, rec = r["item"] or {}, r["rec"] or {}
    if r["part"] in ("has_econ", "gba_costs"):
        bits = [f"{k}: {v}" for k, v in item.items() if k not in ("id", "page", "quote")]
        page = item.get("page")
        link = f"{r['url']}#page={page}" if r["url"] and page else r["url"]
        return " · ".join(bits), item.get("quote") or "", f"p. {page}" if page else "", link
    if r["part"] == "has_endpoints":
        bits = [f"{k}: {v}" for k, v in item.items() if k != "id"]
        page = rec.get("page") if isinstance(rec, dict) else None
        link = f"{r['url']}#page={page}" if r["url"] and page else r["url"]
        return " · ".join(bits), rec.get("result", "") if isinstance(rec, dict) else "", \
            f"section {rec.get('section')}" if isinstance(rec, dict) else "", link
    return rec.get("english", ""), rec.get("source", ""), "", ""


def _record_text(rec):
    skip = {"appraisal_id", "check", "notes", "note", "quote", "table", "page", "type", "resolution",
            "source", "_rec", "_gold"}
    return " · ".join(f"{k}: {v}" for k, v in (rec or {}).items() if k not in skip and v not in (None, ""))


def write_adjudication_sheet(rows, extra=10, seed=SEED, path=ADJUDICATE):
    """The records the reviewer could be tested on against the hand coding:
    every one whose figures differ from the hand-coded row it lines up with,
    and a random few the hand coding has no row for. A person decides who is
    right, which measures how often the reviewer catches a real error."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    rnd = random.Random(seed)
    cases = []
    for part in ("has_econ", "gba_costs"):
        if not any(r["part"] == part for r in rows):
            continue
        try:
            truth, mine, _missed = (_truth_has if part == "has_econ" else _truth_gba)(rows)
        except Exception as exc:              # noqa: BLE001
            say(f"  {LABEL[part]}: hand coding not read ({type(exc).__name__}: {exc})")
            continue
        differ = [r for r in mine if truth[id(r)] == "figures differ"]
        alone = [r for r in mine if truth[id(r)] == "not in hand coding"]
        cases += [(r, "figures differ") for r in differ]
        cases += [(r, "not in hand coding") for r in rnd.sample(alone, min(extra, len(alone)))]
    if not cases:
        raise SystemExit("No record to adjudicate: the hand-coded documents have not been reviewed.")
    wb = Workbook()
    ws = wb.active
    ws.title = "Adjudicate"
    ws.append(["No.", "Data", "Document", "Page", "Type", "What the API extracted", "The API's words",
               "What your hand coding has", "Who is right?", "Your note"])
    for cell in ws[1]:
        cell.font = Font(name="Arial", bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EEF7")
    key = []
    for n, (r, kind) in enumerate(cases, 1):
        rec, gold = r["rec"] or {}, r.get("_gold")
        page = rec.get("page")
        hand = _record_text(gold) + (f" (p. {gold.get('page')})" if gold and gold.get("page") else "") \
            if gold else "(no hand-coded row lines up with it)"
        ws.append([_xml_safe(v) for v in (n, LABEL[r["part"]], r["doc"], f"p. {page}" if page else "",
                                          rec.get("type"), _record_text(rec), rec.get("quote") or "",
                                          hand, "", "")])
        if r["url"] and page:
            ws.cell(row=n + 1, column=4).hyperlink = f"{r['url']}#page={page}"
            ws.cell(row=n + 1, column=4).font = Font(name="Arial", color="1F5FBF", underline="single")
        key.append([n, r["part"], r["key"], r["id"], r["verdict"], kind])
    dv = DataValidation(type="list", formula1='"' + ",".join(ADJ_CHOICES).replace("'", "''") + '"',
                        allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"I2:I{len(cases) + 1}")
    for col, width in zip("ABCDEFGHIJ", (6, 24, 12, 8, 14, 60, 50, 60, 22, 30)):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in ws["I"][1:]:
        cell.fill = PatternFill("solid", fgColor="FFF2CC")
    ws.freeze_panes = "A2"
    how = wb.create_sheet("How to decide")
    for line in ("Each row is a record the API extracted from one of your hand-coded documents, beside the "
                 "hand-coded row it was lined up with (or none). Open the page with the link.",
                 "API right: the API's figures and labels are what the page says. Hand coding right: the API "
                 "is wrong. Both right (different rows): they describe different rows or comparisons, both "
                 "printed. Both wrong. Can't tell.",
                 "Save under the same name, then run python review_extractions.py --report."):
        how.append([line])
    how.column_dimensions["A"].width = 120
    ks = wb.create_sheet("key")
    ks.append(["No.", "part", "key", "id", "reviewer", "kind"])
    for row in key:
        ks.append(row)
    ks.sheet_state = "hidden"
    if not _save_workbook(path, wb.save):
        raise SystemExit("The sheet was not written.")
    return len(cases), Counter(kind for _r, kind in cases)


def read_adjudication(path=ADJUDICATE):
    """{part: {"api_wrong": [reviewer flagged?...], "api_right": [reviewer passed?...],
    "hand_wrong": n, "answered": n}} from the filled sheet, or None."""
    if not os.path.exists(path):
        return None
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    if "key" not in wb.sheetnames:
        return None
    key = {row[0]: row for row in wb["key"].iter_rows(min_row=2, values_only=True)
           if row and isinstance(row[0], int)}
    out = {}
    for row in wb["Adjudicate"].iter_rows(min_row=2, values_only=True):
        if not row or not isinstance(row[0], int) or row[0] not in key:
            continue
        answer = str(row[8] or "").strip()
        if answer not in ADJ_CHOICES or answer == "Can't tell":
            continue
        _n, part, _k, _id, reviewer, kind = key[row[0]]
        slot = out.setdefault(part, {"api_wrong": [], "api_right": [], "hand_wrong": 0, "answered": 0,
                                     "answers": Counter()})
        slot["answered"] += 1
        slot["answers"][answer] += 1
        flagged = reviewer in ("wrong", "unclear")
        if answer in ("Hand coding right", "Both wrong"):
            slot["api_wrong"].append(flagged)
        else:
            slot["api_right"].append(not flagged)
            if answer == "API right" and kind == "figures differ":
                slot["hand_wrong"] += 1
    for slot in out.values():
        caught, wrong = sum(slot["api_wrong"]), len(slot["api_wrong"])
        passed, right = sum(slot["api_right"]), len(slot["api_right"])
        slot["reviewer_caught"] = wilson(caught, wrong) if wrong else (None, None, None)
        slot["reviewer_passed"] = wilson(passed, right) if right else (None, None, None)
        slot["api_errors"], slot["errors_caught"] = wrong, caught
        slot["answers"] = dict(slot["answers"])
        del slot["api_wrong"], slot["api_right"]
    return out


def read_human_sheet(path=HUMAN):
    """{part: {"ok": [correct?...], "flagged": [wrong?...], "population": {...}}} or None."""
    if not os.path.exists(path):
        return None
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    if "key" not in wb.sheetnames:
        return None
    key, strata = {}, {}
    for row in wb["key"].iter_rows(min_row=2, values_only=True):
        if row and row[0] == "population":
            strata = json.loads(row[1])
        elif row and isinstance(row[0], int):
            key[row[0]] = {"part": row[1], "stratum": row[5]}
    out = {}
    for row in wb["Check"].iter_rows(min_row=2, values_only=True):
        if not row or not isinstance(row[0], int) or row[0] not in key:
            continue
        answer = str(row[7] or "").strip().lower()
        if answer not in ("correct", "wrong"):
            continue
        k = key[row[0]]
        slot = out.setdefault(k["part"], {"ok": [], "flagged": [], "population": strata.get(k["part"], {})})
        slot[k["stratum"]].append(answer == "correct")
    return out


def human_estimate(slot, reps=2000, seed=SEED):
    """Accuracy corrected for the reviewer's errors: the share the reviewer
    passed times the share of those a person confirmed, plus the share it
    flagged times the share of those a person found correct after all."""
    pop = slot.get("population") or {}
    n_ok, n_flag = pop.get("ok", 0), pop.get("flagged", 0)
    a, b = slot["ok"], slot["flagged"]
    if not (n_ok + n_flag) or not a:
        return None
    share_ok = n_ok / (n_ok + n_flag)

    def est(x, y):
        npv = sum(x) / len(x)
        rescue = (sum(y) / len(y)) if y else 0.0
        return share_ok * npv + (1 - share_ok) * rescue

    point = est(a, b)
    rnd = random.Random(seed)
    vals = sorted(est([rnd.choice(a) for _ in a], [rnd.choice(b) for _ in b] if b else [])
                  for _ in range(reps))
    return {"accuracy": point, "low": vals[int(0.025 * reps)], "high": vals[int(0.975 * reps) - 1],
            "checked_ok": len(a), "confirmed_ok": sum(a), "checked_flagged": len(b),
            "flagged_correct_after_all": sum(b), "share_passed": share_ok}


def report(parts):
    reviews = load_reviews(parts)
    if not reviews:
        raise SystemExit("No review has been saved yet: run --batch submit, then --batch collect.")
    rows = item_rows(reviews)
    missed = missed_rows(reviews)
    unreadable = [m["key"] for m, parsed, _raw in reviews if parsed is None]
    usage = Counter()
    for _m, _p, raw in reviews:
        for k, v in (raw.get("usage") or {}).items():
            if isinstance(v, (int, float)):
                usage[k] += v
    summary = {"generated": dt.datetime.now().isoformat(timespec="seconds"),
               "model": Counter(raw.get("model") for _m, _p, raw in reviews).most_common(1)[0][0],
               "reviews": len(reviews), "unreadable": len(unreadable), "usage": dict(usage), "parts": {}}
    pairs = translation_pairs() if "translations" in parts else []
    bad_numbers = []
    for part in parts:
        if not any(m["part"] == part for m, _p, _r in reviews):
            continue
        if part in ("has_econ", "gba_costs"):
            s = econ_summary(part, rows, missed)
            s["calibration"] = calibration(part, rows, missed)
        elif part == "has_endpoints":
            s = endpoint_summary(rows, missed)
            checked = [m for m, _p, _r in reviews if m["part"] == part and m.get("empty")]
            s["empty_sections_checked"] = len(checked)
        else:
            s, bad_numbers = translation_summary(rows, pairs)
        summary["parts"][part] = s
    summary["examples"] = examples(rows, missed, parts)
    human = read_human_sheet()
    if human:
        summary["human_check"] = {p: human_estimate(v) for p, v in human.items()}
    adjudicated = read_adjudication()
    if adjudicated:
        summary["adjudication"] = adjudicated
    with open(SUMMARY, "w", encoding="utf-8") as f:       # first: it is what the report needs
        json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
    print_summary(summary)
    say(f"\n-> {SUMMARY} (the numbers for the report; commit it)")
    if _save_workbook(REPORT, lambda path: write_report(rows, missed, summary, bad_numbers, path)):
        say(f"-> {REPORT} (every item graded)")
    return summary


def examples(rows, missed, parts, n_flag=25, n_missed=10, seed=SEED):
    """A random few flagged and missed items per part, for the written report."""
    rnd = random.Random(seed)
    out = {}
    for part in parts:
        flag = [r for r in rows if r["part"] == part and r["verdict"] in ("wrong", "unclear", "major", "minor")]
        gone = [x for x in missed if x["part"] == part]
        picked = rnd.sample(flag, min(n_flag, len(flag)))
        out[part] = {
            "flagged": [{"doc": r["doc"], "type": r["type"] or (r["item"] or {}).get("category"),
                         "page": r["page"], "verdict": r["verdict"], "why": r["why"],
                         "fields": r["fields"], "note": r["note"], "extracted": describe(r)[0][:300],
                         "check": r["check"], "shipped": r["shipped"]} for r in picked],
            "missed": [{k: x[k] for k in ("doc", "type", "page", "what", "value", "quote")}
                       for x in rnd.sample(gone, min(n_missed, len(gone)))]}
    return out


def _pct(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def print_summary(summary):
    for part, s in summary["parts"].items():
        say(f"\n{LABEL[part]}")
        if part in ("has_econ", "gba_costs"):
            for scope in ("shipped", "held back"):
                h = s.get(scope)
                if not h:
                    continue
                lo, hi = h.get("ci_documents") or (None, None)
                say(f"  {scope}: {h['ok']:,} of {h['graded']:,} graded items correct = {_pct(h['accuracy'])}"
                    f" (95% CI by document {_pct(lo)}–{_pct(hi)}); {h['unclear']} unclear; "
                    f"completeness {_pct(h['completeness'])} ({h['missed']:,} items missed in "
                    f"{h['documents']} documents)")
            c = s.get("calibration") or {}
            if c.get("records"):
                say(f"  against the hand coding ({c['documents']} documents): the reviewer passed "
                    f"{_pct(c['ok_when_hand_agrees'])} of records the hand coding agrees with, and "
                    f"flagged {_pct(c['wrong_when_figures_differ'])} of those whose figures differ "
                    f"(n={c['n_differs']}); it found {c['omissions_flagged']} of the "
                    f"{c['omissions_hand']} omissions the hand coder found")
                if c.get("omissions_share") is not None and c["omissions_share"] < 0.5:
                    say("  so completeness above is an upper bound: the reviewer lists fewer than half "
                        "of the omissions a hand coder finds")
                if c.get("n_differs"):
                    say("  who is right where the figures differ: run --adjudication-sheet")
        elif part == "has_endpoints":
            say(f"  {s['ok']:,} of {s['graded']:,} graded endpoints correct = {_pct(s['accuracy'])}; "
                f"completeness {_pct(s['completeness'])}; {s['empty_sections_with_misses']} of "
                f"{s['empty_sections_checked']} empty sections had endpoints after all")
        else:
            say(f"  {s['ok'] + s['minor']:,} of {s['ok'] + s['minor'] + s['major']:,} translations "
                f"without a major error = {_pct(s['no_major'])}; numbers kept in "
                f"{_pct(s['numbers_share'])} of {s['numbers_checked']:,}")
    for part, a in (summary.get("adjudication") or {}).items():
        say(f"\nYour adjudication, {LABEL[part]}: {a['answered']} decided; the API was wrong in "
            f"{a['api_errors']} and the reviewer caught {a['errors_caught']} of them; your hand coding "
            f"was wrong in {a['hand_wrong']}")
    for part, h in (summary.get("human_check") or {}).items():
        if h:
            say(f"\nYour check, {LABEL[part]}: corrected accuracy {_pct(h['accuracy'])} "
                f"({_pct(h['low'])}–{_pct(h['high'])}); you confirmed {h['confirmed_ok']} of "
                f"{h['checked_ok']} passed items and found {h['flagged_correct_after_all']} of "
                f"{h['checked_flagged']} flagged items correct after all")


def write_report(rows, missed, summary, bad_numbers, path=REPORT):
    import pandas as pd
    from openpyxl.styles import Font, PatternFill

    def link(r):
        page = r.get("page")
        return f"{r['url']}#page={page}" if r.get("url") and isinstance(page, int) else r.get("url") or ""

    every = []
    for r in rows:
        what, words, where, _l = describe(r)
        yes = lambda v: "Yes" if v else ("No" if v is not None else "")
        every.append({"Data": LABEL[r["part"]], "Document": r["doc"], "Shipped": yes(r["shipped"]),
                      "Hand-coded": yes(r["hand"]), "Type": r["type"] or (r["item"] or {}).get("category"),
                      "Page": r["page"], "Page check": r["check"], "Reviewer": r["verdict"],
                      "Why": r["why"], "Fields at fault": ", ".join(r["fields"]), "Reviewer's note": r["note"],
                      "What was extracted": what, "Source words": words, "Link": link(r)})
    frame = pd.DataFrame(every)
    errors = frame[frame["Reviewer"].isin(["wrong", "unclear", "minor", "major", "not graded"])] if len(frame) else frame
    miss = pd.DataFrame([{"Data": LABEL[x["part"]], "Document": x["doc"],
                          "Shipped": "Yes" if x["shipped"] else ("No" if x["shipped"] is not None else ""),
                          "Type": x["type"], "Page": x["page"], "What": x["what"], "Value": x["value"],
                          "Quote": x["quote"], "Link": link(x)} for x in missed])
    tables = []
    for part, s in summary["parts"].items():
        if part in ("has_econ", "gba_costs"):
            for scope in ("shipped", "held back"):
                h = s.get(scope)
                if not h:
                    continue
                for t, row in sorted(h["by_type"].items()):
                    tables.append({"Data": LABEL[part], "Scope": scope, "Type": t, "Items": row["n"],
                                   "Graded": row["graded"], "Correct": row["ok"], "Accuracy": row["accuracy"],
                                   "95% CI low": row["low"], "95% CI high": row["high"],
                                   "Unclear": row["unclear"], "Missed": row["missed"],
                                   "Completeness": row["completeness"]})
        elif part == "has_endpoints":
            for t, row in sorted(s["by_category"].items()):
                tables.append({"Data": LABEL[part], "Scope": "all", "Type": t, "Items": row["n"],
                               "Graded": row["graded"], "Correct": row["ok"], "Accuracy": row["accuracy"],
                               "95% CI low": row["low"], "95% CI high": row["high"],
                               "Unclear": row["unclear"]})
    cal = []
    for part, s in summary["parts"].items():
        c = s.get("calibration") if isinstance(s, dict) else None
        if c and c.get("records"):
            for name, n in c["table"].items():
                truth, verdict = name.split(" / ")
                cal.append({"Data": LABEL[part], "Hand coding says": truth, "Reviewer says": verdict, "Records": n})
    checks = []
    for part, s in summary["parts"].items():
        for scope in ("shipped", "held back"):
            h = s.get(scope) if isinstance(s, dict) else None
            for label, row in ((h or {}).get("by_check") or {}).items():
                checks.append({"Data": LABEL[part], "Scope": scope, "Page check": label, "Items": row["n"],
                               "Reviewer: correct": row["ok"], "Accuracy": row["accuracy"]})
    head = []
    for part, s in summary["parts"].items():
        if part in ("has_econ", "gba_costs"):
            for scope in ("shipped", "held back"):
                h = s.get(scope)
                if h:
                    lo, hi = h.get("ci_documents") or (None, None)
                    head.append({"Data": LABEL[part], "Scope": scope, "Documents": h["documents"],
                                 "Items": h["n"], "Correct": h["ok"], "Graded": h["graded"],
                                 "Accuracy": h["accuracy"], "95% CI (documents) low": lo,
                                 "95% CI (documents) high": hi, "Unclear": h["unclear"],
                                 "Missed": h["missed"], "Completeness": h["completeness"]})
        elif part == "has_endpoints":
            lo, hi = s.get("ci_sections") or (None, None)
            head.append({"Data": LABEL[part], "Scope": "all", "Documents": s["sections"], "Items": s["n"],
                         "Correct": s["ok"], "Graded": s["graded"], "Accuracy": s["accuracy"],
                         "95% CI (documents) low": lo, "95% CI (documents) high": hi,
                         "Unclear": s["unclear"], "Missed": s["missed"], "Completeness": s["completeness"]})
        else:
            head.append({"Data": LABEL[part], "Scope": "random sample", "Documents": None, "Items": s["n"],
                         "Correct": s["ok"] + s["minor"], "Graded": s["ok"] + s["minor"] + s["major"],
                         "Accuracy": s["no_major"], "95% CI (documents) low": s["low"],
                         "95% CI (documents) high": s["high"], "Unclear": None, "Missed": None,
                         "Completeness": None})
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, table in (("Summary", pd.DataFrame(head)), ("By type", pd.DataFrame(tables)),
                            ("Calibration", pd.DataFrame(cal)),
                            ("Page check vs review", pd.DataFrame(checks)), ("Flagged", errors),
                            ("Missed", miss), ("Translation numbers", pd.DataFrame(bad_numbers)),
                            ("Every item", frame)):
            _safe_frame(table).to_excel(xw, sheet_name=name, index=False)
        pd.DataFrame({"About": [
            f"Each item extracted with the Claude API was re-read against its source by {summary['model']}, "
            "which graded it ok, wrong or unclear and listed what the source held that nothing covered.",
            "Accuracy = correct / (correct + wrong); unclear items are counted apart. Completeness = items "
            "captured / (captured + items the reviewer listed as missed). Intervals: 95%, over documents "
            "resampled (economic data, endpoints) or Wilson (translations).",
            "Calibration: on the hand-coded documents, the reviewer's grades are compared with the hand "
            "coding (records whose figures agree with a hand-coded row, differ from it, or have none).",
            "Shipped = on the platform; held back = stopped by the quality gate.",
        ]}).to_excel(xw, sheet_name="About", index=False)
        for ws in xw.sheets.values():
            for cell in ws[1]:
                cell.font = Font(name="Arial", bold=True)
                cell.fill = PatternFill("solid", fgColor="E8EEF7")
            ws.freeze_panes = "A2"
            for col in ws.columns:
                letter = col[0].column_letter
                name = str(col[0].value or "")
                if name in ("Accuracy", "Completeness", "95% CI low", "95% CI high",
                            "95% CI (documents) low", "95% CI (documents) high"):
                    for cell in col[1:]:
                        cell.number_format = "0.0%"
                width = 60 if name in ("What was extracted", "Source words", "What", "Quote", "Reviewer's note",
                                       "source", "english", "About") else 16
                ws.column_dimensions[letter].width = width


# ── CLI ─────────────────────────────────────────────────────────────────────

def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _guard_openpyxl_exit()
    ap = argparse.ArgumentParser(description="Independent review of the extracted data.")
    ap.add_argument("--only", help="comma-separated parts: " + ", ".join(PARTS))
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--batch", choices=["submit", "collect"])
    ap.add_argument("--pilot", type=int, help="send only this many requests per part (a trial)")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--human-sheet", action="store_true")
    ap.add_argument("--adjudication-sheet", action="store_true",
                    help="the records where the review can be tested against your hand coding")
    ap.add_argument("--per-ok", type=int, default=25, help="human sheet: items the reviewer passed, per part")
    ap.add_argument("--per-flag", type=int, default=15, help="human sheet: items it flagged, per part")
    args = ap.parse_args()
    parts = PARTS if not args.only else tuple(p.strip() for p in args.only.split(",") if p.strip())
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        raise SystemExit(f"Unknown part(s): {', '.join(unknown)}. Choose from {', '.join(PARTS)}.")
    if args.dry_run:
        dry_run(parts, args.model, args.pilot)
        return
    if args.adjudication_sheet:
        reviews = load_reviews(parts)
        if not reviews:
            raise SystemExit("No review has been saved yet.")
        if os.path.exists(ADJUDICATE):
            raise SystemExit(f"{ADJUDICATE} exists already: it may hold your answers. Rename it to make "
                             "a new one.")
        n, kinds = write_adjudication_sheet(item_rows(reviews))
        say(f"{n} records to decide ({kinds.get('figures differ', 0)} whose figures differ from your hand "
            f"coding, {kinds.get('not in hand coding', 0)} with no hand-coded row) -> {ADJUDICATE}. Fill in "
            "'Who is right?', save, then run --report.")
        return
    if args.human_sheet:
        reviews = load_reviews(parts)
        if not reviews:
            raise SystemExit("No review has been saved yet.")
        if os.path.exists(HUMAN):
            raise SystemExit(f"{HUMAN} exists already: it may hold your answers. Rename it to make a new one.")
        n, strata = write_human_sheet(item_rows(reviews), args.per_ok, args.per_flag)
        say(f"{n} items to check -> {HUMAN}. Fill in 'Your verdict', save, then run --report.")
        return
    if args.report:
        report(parts)
        return
    if not args.batch:
        ap.error("say what to do: --dry-run, --batch submit, --batch collect, --report or --human-sheet")
    key = E.api_key()
    if not key:
        raise SystemExit(E.NO_KEY)
    if args.batch == "submit":
        batch_submit(parts, key, args.model, args.pilot)
    else:
        batch_collect(key, args.model)


if __name__ == "__main__":
    main()
