import argparse
import json
import os
import re
import sys
from collections import Counter

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Bump when load() changes shape, so app3's cached copy is invalidated
# instead of serving a dict built by an older version of this file.
SCHEMA = 21

WORKBOOK = "NICE_HAS_GBA_updated_2026-11-07.xlsx"
PARQUET_DIR = "data_parquet"
ENDPOINTS = "has_endpoints_full.json"

BOILER = re.compile(r"\s*\(NICE extract does not separate.*?\)\s*$", re.I)
COMBO = re.compile(r"\s+(?:in combination with|plus|with|and)\s+|[,;/]", re.I)
# The same separators, plus the dashes NICE writes combinations with. The
# en-dash in "Ledipasvir-sofosbuvir" was being stripped rather than split on,
# fusing two molecules into one key that matched nothing.
PARTS = re.compile(r"\s+(?:in combination with|plus|with|and)\s+"
                   r"|[,;/+]|[‐-―]|(?<=[a-z])-(?=[a-z])"
                   r"|[\r\n]+", re.I)
PREFIX = re.compile(r"^(pegylated liposomal|pegylated|liposomal|recombinant)\s+", re.I)
ATC7 = re.compile(r"\b([A-Z]\d{2}[A-Z]{2}\d{2})\b")

NO_DATA = re.compile(
    r"keine\s+(?:\w+\s+)*?daten|nicht\s+bewertbar|nicht\s+verwertbar|"
    r"keine\s+auswertbaren|keine\s+daten\s+vorgelegt", re.I)

DOSE = re.compile(r"\s*\d+[\.,]?\d*\s*(?:mg|g|ug|\u00b5g|mcg|ml|ui|iu)\b"
                  r"(?:\s*/\s*\w+)*", re.I)
SCHEDULE = re.compile(
    r"\s*(?:(?:/|par|every|q)\s*)?\d*\s*"
    r"\b(?:sem|semaines?|wk|weeks?|jours?|days?|mois|months?|cycles?)\b\.?",
    re.I)

TRAIL = re.compile(
    r"(?:\s+(?:toutes?|tous|les|le|la|du|des|de|par|every|each|all|the|q|"
    r"pendant|during|alle|jede[nrs]?)\b)+\s*$", re.I)

CATEGORIES = ["mortality", "morbidity", "quality_of_life", "adverse_events"]
CATEGORY_LABEL = {
    "mortality": "Mortality",
    "morbidity": "Morbidity",
    "quality_of_life": "Quality of life",
    "adverse_events": "Adverse events",
}


def molecule(value):
    text = BOILER.sub("", str(value or "")).strip()
    text = re.sub(r"\s*….*$", "", text)
    head = COMBO.split(text)[0].strip()
    head = PREFIX.sub("", head).lower()
    return re.sub(r"[^a-z\- ]", "", head).strip()


def molecules(value):
    """Every molecule a product name contains, not just the first. A search
    for sofosbuvir has to reach Ledipasvir-sofosbuvir and Daclatasvir plus
    sofosbuvir: on the single-key match those were 1 of 8 NICE rows."""
    text = BOILER.sub("", str(value or "")).strip()
    text = re.sub(r"\s*….*$", "", text)
    out = set()
    for part in PARTS.split(text):
        part = PREFIX.sub("", (part or "").strip()).lower()
        part = re.sub(r"[^a-z\- ]", "", part).strip()
        if len(part) > 3:
            out.add(part)
    return out


def atc_codes(value):
    return ATC7.findall(str(value or "").upper())


def atc_class(code, level=5):
    return str(code or "")[:level]


def _read(sheet):
    fast = os.path.join(PARQUET_DIR, sheet.replace("/", "_") + ".parquet")
    if os.path.exists(fast):
        try:
            return pd.read_parquet(fast)
        except Exception:
            pass
    return pd.read_excel(WORKBOOK, sheet)


def load():
    nice = _read("Sheet1")
    gba = _read("GBA_Subgroups")
    gba_top = _read("G-BA_Recent")
    has = _read("HAS_Recent")
    try:
        passages = _read("GBA_Decision_Passages")
    except Exception:
        passages = pd.DataFrame()
    try:
        has_docs = _read("Appraisal_Documents")
        has_docs = has_docs[has_docs["Institution"].astype(str).str.upper()
                            .str.contains("HAS", na=False)]
    except Exception:
        has_docs = pd.DataFrame()
    for frame, col in ((nice, "generic_name"), (gba, "generic_name"),
                       (has, "generic_name")):
        frame["molecule"] = frame[col].map(molecule)
        frame["molecule_set"] = frame[col].map(molecules)
    for frame in (gba, has):
        frame["atc_list"] = frame.get("ATC_codes", "").map(atc_codes)
    return {"nice": nice, "gba": gba, "gba_top": gba_top, "has": has,
            "gba_pages": merge_indexes(page_index(passages),
                                       page_file_index(GBA_PAGES)),
            "has_pages": has_page_index(),
            "nice_extracted": nice_comparators(),
            "documents": document_urls(gba_top, passages, has_docs)}


HAS_PAGES = "has_pages.json"
GBA_PAGES = "gba_pages.json"


def merge_indexes(first, second):
    """Both page indexes for an agency, as one.

    The G-BA already had an index built from a passages sheet covering 83%
    of appraisals at a median of four pages each. The PDF index is added
    to it rather than replacing it: more pages to match against is
    strictly better for locate_page, which takes the best overlap and
    ignores the rest. Pages already present are not duplicated."""
    if not second:
        return first
    out = {aid: list(rows) for aid, rows in (first or {}).items()}
    for aid, rows in second.items():
        seen = {(r[0], r[3][:60]) for r in out.get(aid, [])}
        for row in rows:
            if (row[0], row[3][:60]) not in seen:
                out.setdefault(aid, []).append(row)
    return out


def page_file_index(stem):
    """A page index written by build_pages.py, compressed or not."""
    return has_page_index(None, stem)


def has_page_index(path=None, stem=None):
    """appraisal_id -> [(page, tokens, url, text)] for HAS avis PDFs.

    The same shape page_index builds for the G-BA, so locate_page works on
    HAS without a second code path. Absent file means an empty index and
    HAS behaves exactly as before, rather than failing to load."""
    base = stem or HAS_PAGES
    raw = None
    for candidate in ([path] if path else [base + ".gz", base]):
        try:
            if str(candidate).endswith(".gz"):
                import gzip
                with gzip.open(candidate, "rt", encoding="utf-8") as fh:
                    raw = json.load(fh)
            else:
                with open(candidate, encoding="utf-8") as fh:
                    raw = json.load(fh)
            break
        except Exception:
            continue
    if raw is None:
        return {}
    index = {}
    for aid, entries in (raw or {}).items():
        rows = []
        for entry in entries or []:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            page, url, text = entry[0], entry[1], entry[2]
            if not str(text or "").strip():
                continue
            rows.append((page, content_tokens(text), url, text))
        if rows:
            index[str(aid).strip()] = rows
    return index


def has_comparators(path=ENDPOINTS):
    """HAS_Recent.comparator is empty (5 of 12,370). The comparators the
    committee actually named were captured by the endpoint extraction, so
    they are recovered from there instead."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            done = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for key, items in done.items():
        if not isinstance(items, list):
            continue
        aid = re.sub(r"[^A-Za-z0-9]+", "", str(key).partition("#")[0]).upper()
        for e in items:
            comp = str(e.get("comparator") or "").strip()
            if comp and len(comp) < 120:
                out.setdefault(aid, Counter())[comp] += 1
    return out


def tidy_comparator(value):
    """Collapses the same comparator written different ways. HAS opinions
    repeat a comparator with and without its dose and with inconsistent
    capitalisation, which otherwise splits one comparator across rows."""
    text = re.sub(r"\s+", " ", str(value or "")).strip(" .;,-\u2013")
    text = SCHEDULE.sub("", DOSE.sub("", text)).strip(" .;,-\u2013")
    for _ in range(3):
        trimmed = TRAIL.sub("", text).strip(" .;,-\u2013")
        if trimmed == text:
            break
        text = trimmed
    return text


def comparator_key(value):
    return re.sub(r"[^a-z0-9]+", " ", tidy_comparator(value).lower()).strip()


def is_self(comparator, drug):
    """True when the 'comparator' is the drug under assessment - a dose or
    schedule arm from the trial, not a comparator in the PICO sense."""
    key = molecule(drug)
    if not key:
        return False
    return key in comparator_key(comparator).split()


def tally(pairs, drug=None, top=10, field="comparator"):
    """pairs is (text, appraisal_id, url). Provenance is kept per distinct
    value so every row the panel shows can be traced to the appraisals it
    came from - the tool's whole claim is that nothing is taken on trust."""
    best, counts, sources = {}, Counter(), {}
    for item in pairs:
        raw, aid, url = item[0], item[1], item[2]
        exact = item[3] if len(item) > 3 else False
        text = tidy_comparator(raw) if field == "comparator" else \
            re.sub(r"\s+", " ", str(raw or "")).strip()
        if not text:
            continue
        key = comparator_key(text) if field == "comparator" else text.lower()
        if not key:
            continue
        counts[key] += 1
        if key not in best or len(text) < len(best[key]):
            best[key] = text
        bucket = sources.setdefault(key, {})
        if aid and aid not in bucket:
            detail = exact if isinstance(exact, dict) else {}
            bucket[str(aid)] = {"url": str(url or ""),
                                "page": detail.get("page"),
                                "match": detail.get("match"),
                                "passage": detail.get("passage", ""),
                                # Which source it came from, so the panel
                                # can distinguish the agency's own
                                # comparison from the trial's.
                                "basis": detail.get("basis", ""),
                                # Where in the document it was said, so a
                                # quote can be checked against the source.
                                "section": detail.get("section", ""),
                                "reason": detail.get("reason", "")}
    rows = []
    for key, n in counts.most_common():
        label = best[key]
        seen = sources.get(key, {})
        cited = [{"id": a, "url": v["url"], "page": v.get("page"),
                  "match": v.get("match"), "passage": v.get("passage", ""),
                "basis": v.get("basis", ""),
                  "section": v.get("section", ""),
                  "reason": v.get("reason", "")}
                 for a, v in list(seen.items())[:12]]
        cited.sort(key=lambda c: (c.get("page") is None,
                                  -(c.get("match") or 0)))
        rows.append({field: label, "n": int(n),
                     "self": bool(field == "comparator" and drug
                                  and is_self(label, drug)),
                     "sources": cited,
                     "page_cited": any(c.get("page") for c in cited),
                     "appraisals": len(seen)})
    return rows[:top]


GERMAN_STOP = {"und", "oder", "mit", "der", "die", "das", "den", "des",
               "dem", "ein", "eine", "einer", "einem", "von", "im", "in",
               "bei", "zur", "zum", "nach", "unter", "als", "für",
               "therapie", "patienten", "patientinnen", "behandlung"}


DISCRETION = re.compile(
    r"individuell|individualisiert|ma\u00dfgabe|massgabe|\u00e4rztlich|"
    r"arztlich|nach\s+wahl|patientenindividu|physician|discretion", re.I)


def why_no_page(index, appraisal_id, value):
    """Says which of the three reasons left a row without a page, so a blank
    is explained rather than merely empty."""
    if DISCRETION.search(str(value or "")):
        return "discretion wording"
    if not index.get(str(appraisal_id)):
        return "no passages published"
    return "not in extracted passages"


def content_tokens(text):
    return {w for w in re.findall(r"[a-zA-Zäöüß]{4,}", str(text).lower())
            if w not in GERMAN_STOP}


def page_index(passages, id_col="appraisal_id", text_col="source_text",
               page_col="document_page", url_col="source_url"):
    """appraisal_id -> [(page, tokens, url, text)] for locating a passage."""
    index = {}
    if passages is None or passages.empty:
        return index
    for row in passages.itertuples(index=False):
        aid = str(getattr(row, id_col, "") or "").strip()
        text = str(getattr(row, text_col, "") or "")
        url = str(getattr(row, url_col, "") or "")
        page = getattr(row, page_col, None)
        if not aid or not url or not text.strip():
            continue
        index.setdefault(aid, []).append(
            (page, content_tokens(text), url, text))
    return index


def snippet_for(text, value, width=180):
    """The part of the passage that carries most of the value's words, so a
    reader can see what was matched rather than taking the page on trust."""
    want = content_tokens(value)
    if not want or not text:
        return str(text or "")[:width]
    best, score = 0, -1
    step = 60
    for start in range(0, max(1, len(text) - width + step), step):
        window = text[start:start + width]
        hit = len(want & content_tokens(window))
        if hit > score:
            best, score = start, hit
    return re.sub(r"\s+", " ", text[best:best + width]).strip()


def locate_page(index, appraisal_id, value, floor=0.6):
    """The page whose text best carries this value. Returns a dict with the
    link, the page, how much of the value's wording was found there and the
    passage itself - None when nothing matches well enough, so a weak guess
    never becomes a citation."""
    want = content_tokens(value)
    if not want:
        return None
    best, score = None, floor
    for entry in index.get(str(appraisal_id), []):
        page, have, url = entry[0], entry[1], entry[2]
        text = entry[3] if len(entry) > 3 else ""
        if not have:
            continue
        overlap = len(want & have) / len(want)
        if overlap >= score:
            best, score = (url, page, text), overlap
    if not best:
        return None
    url, page, text = best
    try:
        page = int(page)
        link = f"{url}#page={page}"
    except (TypeError, ValueError):
        page, link = None, url
    return {"url": link, "page": page, "match": round(score, 2),
            "passage": snippet_for(text, value)}


def document_urls(gba_top, passages, has_docs=None):
    """appraisal_id -> the actual PDF. official_source_url is the procedure
    web page, which is not what 'cited' should mean, so the resolution PDF
    is preferred and the passage PDF is the fallback."""
    out = {}
    if passages is not None and not passages.empty:
        for aid, url in zip(passages.get("appraisal_id", []),
                            passages.get("source_url", [])):
            key = str(aid).strip()
            if key and str(url).lower().endswith(".pdf"):
                out.setdefault(key, str(url))
    if gba_top is not None and not gba_top.empty:
        for aid, url in zip(gba_top.get("appraisal_id", []),
                            gba_top.get("resolution_source_url", [])):
            key, link = str(aid).strip(), str(url or "")
            if key and link.lower().endswith(".pdf"):
                out[key] = link
    if has_docs is not None and not has_docs.empty:
        for aid, url in zip(has_docs.get("Appraisal_ID", []),
                            has_docs.get("Source_URL", [])):
            key, link = str(aid).strip(), str(url or "")
            if key and link.lower().startswith("http"):
                out.setdefault(key, link)
    return out


def with_source(frame, column, url_column="official_source_url",
                id_column="appraisal_id", index=None, documents=None,
                basis=""):
    """Yields (value, appraisal_id, url) for every non-blank row.

    basis says where the value came from, for callers whose source is
    known by construction. A G-BA comparator is the zVT the committee
    designated - that is not an unknown provenance to be worked out from
    the text, it is what the field is."""
    if frame is None or column not in frame.columns:
        return []
    ids = (frame[id_column] if id_column in frame.columns
           else pd.Series([""] * len(frame), index=frame.index))
    urls = (frame[url_column] if url_column in frame.columns
            else pd.Series([""] * len(frame), index=frame.index))
    out = []
    for value, aid, url in zip(frame[column], ids, urls):
        if pd.isna(value) or str(value).strip() == "":
            continue
        cited = locate_page(index, aid, value) if index else None
        fallback = (documents or {}).get(str(aid)) or url
        detail = dict(cited) if cited else {}
        if not cited and index is not None:
            detail = {"reason": why_no_page(index, aid, value)}
        if basis:
            detail.setdefault("basis", basis)
        out.append((value, aid, (cited or {}).get("url") or fallback,
                    detail))
    return out


def gap_profile(rows):
    out = {}
    for cat in CATEGORIES:
        if cat not in rows.columns:
            continue
        values = rows[cat].astype(str)
        blank = (rows[cat].isna() | (values.str.strip() == "")
                 | (values.str.strip().str.lower() == "nan")
                 | values.str.contains(NO_DATA, na=False))
        out[cat] = {"rows": int(len(rows)), "no_usable": int(blank.sum()),
                    "share": float(blank.mean()) if len(rows) else 0.0}
    return out


RELATIVE_FLOOR = 0.25
ABSOLUTE_FLOOR = 0.01

_FITTED = {}


def _fitted(corpus, column, vectorizer_cls):
    """The vectoriser fitted once per corpus instead of once per query. The
    corpus does not change between queries, so refitting it was most of the
    cost of an analogue search. Keyed on the text itself, so a reloaded or
    rebuilt frame is refitted rather than silently matched against the old
    one."""
    texts = corpus.tolist()
    # The whole corpus, not a sample of its ends: two frames that differ only
    # in the middle - which is exactly what holding one appraisal out does -
    # would otherwise share a key and be scored against each other's matrix.
    key = (column, len(texts), hash(tuple(texts)))
    hit = _FITTED.get(key)
    if hit is not None:
        return hit
    vec = vectorizer_cls(ngram_range=(1, 2), min_df=1, stop_words="english")
    matrix = vec.fit_transform(texts)
    if len(_FITTED) > 12:
        _FITTED.clear()
    _FITTED[key] = (vec, matrix)
    return vec, matrix


def similar_by_text(frame, column, phrase, top=40):
    phrase = str(phrase or "").strip()
    if not phrase or column not in frame.columns:
        return frame.iloc[0:0], None
    corpus = frame[column].fillna("").astype(str)
    keep = corpus.str.strip() != ""
    if not keep.any():
        return frame.iloc[0:0], None
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import linear_kernel
    except ImportError:
        tokens = set(re.findall(r"[a-z]{4,}", phrase.lower()))
        score = corpus.str.lower().map(
            lambda t: len(tokens & set(re.findall(r"[a-z]{4,}", t))))
        picked = frame[keep].assign(_score=score[keep])
        picked = picked[picked._score > 0].sort_values("_score",
                                                       ascending=False)
        return picked.head(top), "token overlap"
    vec, matrix = _fitted(corpus[keep], column, TfidfVectorizer)
    scores = linear_kernel(vec.transform([phrase]), matrix).ravel()
    picked = frame[keep].assign(_score=scores)
    # Relative to the best match rather than an absolute 0.05. Cosine scores
    # are deflated by however much of the query is missing from the corpus,
    # so an absolute floor silently returned nothing when an English query
    # met the French corpus - 5 of 8 test indications found no HAS analogue
    # for that reason alone, not because none existed.
    best = float(scores.max()) if len(scores) else 0.0
    floor = max(best * RELATIVE_FLOOR, ABSOLUTE_FLOOR)
    picked = picked[picked._score >= floor].sort_values("_score",
                                                        ascending=False)
    return picked.head(top), "tf-idf"


POP_STOP = {"the", "and", "or", "with", "for", "who", "have", "has", "had",
            "been", "are", "was", "were", "patients", "patient", "adults",
            "adult", "people", "treatment", "treated", "therapy", "therapies",
            "treating", "use", "used", "after", "prior", "least", "one",
            "two", "three", "line", "lines", "stage", "disease", "von",
            "und", "oder", "mit", "bei", "der", "die", "das", "des", "dem",
            "den", "ein", "eine", "einer", "behandlung", "erwachsene",
            "erwachsenen", "patienten", "des", "les", "des", "dans", "chez",
            "adulte", "adultes", "traitement", "patients"}


# English clinical terms with their French and German equivalents. HAS never
# writes "NSCLC" - it writes CBNPC, bronchique, pulmonaire - and G-BA writes
# Lungenkarzinom, so an English population phrase matches neither and both
# agencies get left whole. Curated, not exhaustive: a term that is not here
# simply falls back to literal matching.
TERMS = [
    {"lung", "poumon", "pulmonaire", "bronchique", "cbnpc", "cpnpc",
     "lungenkarzinom", "lungenkrebs", "nsclc", "bronchialkarzinom"},
    {"breast", "sein", "mammaire", "mammakarzinom", "brustkrebs"},
    {"colorectal", "colorectal", "colorectaux", "kolorektal",
     "darmkrebs"},
    {"prostate", "prostatique", "prostatakarzinom"},
    {"kidney", "renal", "renale", "rein", "nierenzell", "nierenkrebs"},
    {"liver", "hepatique", "hepatocellulaire", "leberzell", "hepatozellul"},
    {"melanoma", "melanome", "melanom"},
    {"myeloma", "myelome", "myelom"},
    {"lymphoma", "lymphome", "lymphom"},
    {"leukaemia", "leukemia", "leucemie", "leukamie"},
    {"ovarian", "ovaire", "ovarien", "ovarialkarzinom"},
    {"bladder", "vessie", "urotheliale", "harnblasen", "urothelkarzinom"},
    {"gastric", "stomach", "gastrique", "estomac", "magenkarzinom"},
    {"pancreatic", "pancreas", "pancreatique", "pankreas"},
    {"psoriasis", "psoriasique", "plaque"},
    {"colitis", "colite", "ulcerosa", "ulcereuse", "ulcerative"},
    {"crohn", "crohn"},
    {"arthritis", "arthrite", "polyarthrite", "arthritis", "rhumatoide",
     "rheumatoid", "rheumatoide"},
    {"dermatitis", "dermatite", "dermatitis", "eczema", "ekzem",
     "atopique", "atopisch", "atopic"},
    {"asthma", "asthme", "asthma"},
    {"diabetes", "diabete", "diabetes", "diabetique"},
    {"metastatic", "metastatique", "metastasiert", "metastasiertem"},
    {"advanced", "avance", "avancee", "fortgeschritten",
     "fortgeschrittenem"},
    {"untreated", "naif", "naive", "unbehandelt", "erstlinie",
     "erstlinientherapie"},
    {"relapsed", "rechute", "rezidiv", "rezidiviert"},
    {"refractory", "refractaire", "refraktar", "refraktaren"},
    {"adults", "adulte", "adultes", "erwachsene", "erwachsenen"},
    {"severe", "severe", "schwerer", "schwere"},
    {"moderate", "modere", "moderee", "mittelschwerer", "mittelschwere"},
]


def _concepts(tokens):
    """Tokens grouped so a term and its French or German equivalents count
    as one concept rather than as unrelated words."""
    groups, loose = [], set(tokens)
    for family in TERMS:
        shared = loose & family
        if shared:
            groups.append(set(family))
            loose -= shared
    groups.extend({t} for t in loose)
    return groups


def population_tokens(text):
    body = str(text or "").lower()
    return {w for w in re.findall(r"[a-z\u00c0-\u024f]{4,}", body)
            if w not in POP_STOP}


# Words that describe a disease without identifying one. They carry real
# weight alongside a specific term, but on their own they cannot say which
# indication a record is about, and rarity weighting makes them dangerous:
# among German records, the English gloss "cancer" is rare, so it scores
# high, and "non-small cell lung cancer" then matches a colorectal
# appraisal whose text happens to carry an English translation.
GENERIC_DISEASE = {
    "cancer", "cancers", "cancerous", "carcinoma", "carcinomas", "karzinom",
    "karzinoms", "karzinome", "krebs", "tumour", "tumours", "tumor",
    "tumors", "tumeur", "tumeurs", "neoplasm", "neoplasms", "malignant",
    "malignancy", "malignancies", "advanced", "metastatic", "metastatique",
    "metastasiert", "metastasierenden", "locally", "unresectable", "solid",
    "cell", "cells", "cellule", "cellules", "small", "large",
}
# Severity and line-of-therapy words are deliberately NOT here. They say
# nothing about which disease, but they are exactly what separates one
# appraisal of a molecule from another, which is what narrowing is for.


def _identifying(group):
    """True when a concept can say which indication a record is about.

    A concept family (lung and its French and German equivalents) always
    can. A lone word can, unless it is one of the generic disease words
    above."""
    if len(group) > 1:
        return True
    return next(iter(group)) not in GENERIC_DISEASE


def narrow(frame, column, phrase, floor=0.5, common=0.6):
    """Keeps the rows whose indication matches the stated population.

    Terms are grouped with their French and German equivalents first, so an
    English question can narrow a French or German corpus at all, and then
    weighted by rarity, so severity words shared by every indication do not
    outvote the disease itself."""
    wanted = population_tokens(phrase)
    if not wanted or column not in frame.columns or len(frame) < 2:
        return frame, False
    have = frame[column].map(population_tokens)
    n = len(frame)
    groups = _concepts(wanted)
    scored = []
    for group in groups:
        df = sum(bool(group & row) for row in have)
        if 0 < df <= common * n:
            scored.append((group, 1.0 / df))
    if not scored:
        return frame, False
    # Scored on the concepts that identify an indication, and on those
    # alone. Rarity weighting runs backwards across languages otherwise:
    # among 61 German pembrolizumab records the disease term appears in the
    # 7 that are about it, while an incidental English gloss appears in 3,
    # so the gloss outweighs the disease and the lung rows score 0.10
    # against a floor of 0.50. Generic words cannot rescue a record and no
    # longer sit in the denominator dragging the real match under it.
    specific = [(g, w) for g, w in scored if _identifying(g)]
    scored = specific or scored
    total = sum(w for _, w in scored)
    scores = have.map(lambda row: sum(
        w for group, w in scored if group & row) / total)
    kept = frame[scores >= floor]
    if kept.empty or len(kept) == n:
        return frame, False
    return kept.assign(_population_score=scores[scores >= floor]), True



CLASS_SPLIT = re.compile(r"[,;/]| and | or |\n")
CLASS_NOISE = re.compile(
    r"\b(?:any|all|systemic|targeted|synthetic|therapy|therapies|agent|"
    r"agents|drug|drugs|treatment|inhibitors?|pathway|class|biologics?|"
    r"biological)\b", re.I)


def class_labels(data):
    """The mechanism vocabulary NICE records, which is populated on every
    row and written in the words people actually use for a drug class."""
    frame = data.get("nice")
    if frame is None or "mechanism_of_action" not in frame:
        return []
    out = set()
    for value in frame["mechanism_of_action"]:
        text = str(value or "").strip()
        if text and text.lower() != "nan":
            out.add(text)
    return sorted(out)


def _class_key(text):
    body = CLASS_NOISE.sub(" ", str(text or "").lower())
    body = re.sub(r"[^a-z0-9]+", " ", body)
    return {w for w in body.split() if len(w) > 1}


def classes_in(data, phrase):
    """Mechanism labels a free-text intervention description refers to.

    "TNF inhibitors, IL-17, IL-23 and IL-12/23 inhibitors, PDE4 inhibitors,
    TYK2 inhibitors, JAK inhibitors" is how a protocol states an
    intervention, and it names six classes at once. Each fragment is matched
    against the vocabulary separately, so one unrecognised fragment does not
    sink the rest."""
    vocabulary = class_labels(data)
    if not vocabulary:
        return []
    keyed = [(label, _class_key(label)) for label in vocabulary]
    matched = []
    for fragment in CLASS_SPLIT.split(str(phrase or "")):
        wanted = _class_key(fragment)
        if not wanted:
            continue
        for label, key in keyed:
            if key and key <= wanted and label not in matched:
                matched.append(label)
    return matched


def molecules_in_classes(data, labels):
    """Every molecule NICE has assessed under these mechanisms.

    Matching is by molecule only. Widening it by the ATC codes those
    molecules carry looked attractive and added 573 wrong rows to HAS - PET
    imaging agents, CAR-T, factor VIII - because the codes were harvested
    from combination appraisals that merely shared one molecule with the
    class."""
    frame = data.get("nice")
    if frame is None or not labels:
        return set()
    wanted = set(labels)
    hit = frame[frame["mechanism_of_action"].astype(str).str.strip()
                .isin(wanted)]
    found = set()
    for value in hit.get("molecule_set", []):
        found |= (value or set())
    return found


def _by_class(frame, molecules):
    if frame is None or frame.empty or not molecules:
        return frame.iloc[0:0] if frame is not None else None
    return frame[frame.molecule_set.map(
        lambda s: bool((s or set()) & molecules))]


# How a HAS opinion states what it was compared against. The ASMR sentence
# ends "... progrès thérapeutique modéré par rapport à la chimiothérapie par
# pemetrexed et sel de platine", and that trailing clause is the comparator.
FR_COMPARATOR = re.compile(
    r"\b(?:par\s+rapport\s+(?:aux|au|à|a)|versus|compar[ée]e?\s+(?:à|au|aux)"
    r"|en\s+comparaison\s+(?:avec|à))\s+(.{4,120}?)"
    r"(?=[.;,]|\s+dans\s+le\s+traitement|\s+chez\s+|\s+en\s+raison|$)",
    re.I)

FR_LEAD = re.compile(
    r"^(?:la|le|les|l['’]|du|de\s+la|des|aux|au|un|une|autres?|"
    r"son|sa|ses|ce|cette|ces)\s+", re.I)

FR_JUNK = re.compile(
    r"^(?:prise|absence|situation|strat[ée]gie|population|donn[ée]es|"
    r"r[ée]sultats?|comparateur|placebo\s*$)", re.I)


# Sentence a comparator was read from, and which source it came from,
# keyed by appraisal then comparator.
QUOTES = {}
BASIS = {}


def french_comparator(text):
    """Comparators named in a HAS opinion's own SMR/ASMR sentence."""
    out = []
    for match in FR_COMPARATOR.finditer(str(text or "")):
        phrase = " ".join(match.group(1).split()).strip(" .,;:()")
        phrase = FR_LEAD.sub("", phrase).strip()
        if len(phrase) < 4 or len(phrase) > 110:
            continue
        if FR_JUNK.match(phrase) or not re.search(r"[A-Za-zÀ-ÿ]{4}", phrase):
            continue
        if phrase not in out:
            out.append(phrase)
    return out


def french_quotes(text, names):
    """The sentence each comparator was read from, so a HAS row can be
    checked rather than taken on trust."""
    body = " ".join(str(text or "").split())
    out = {}
    for name in names:
        spot = body.lower().find(name.lower()[:28])
        if spot < 0:
            continue
        out[name] = body[max(0, spot - 170):spot + len(name) + 60].strip()
    return out


def french_comparators(frame):
    """{appraisal id: Counter} from the HAS frame, independent of the
    endpoint extraction - which covers 3,766 appraisals and no early-access
    decisions, while this reads the opinion text already loaded."""
    if frame is None or "appraisal_id" not in frame.columns:
        return {}
    parts = [frame[c].fillna("").astype(str) for c in
             ("indication", "source_title") if c in frame.columns]
    if not parts:
        return {}
    text = parts[0]
    for extra in parts[1:]:
        text = text + " " + extra
    out = {}
    for aid, body in zip(frame["appraisal_id"].astype(str), text):
        found = french_comparator(body)
        if not found:
            continue
        key = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
        bucket = out.setdefault(key, Counter())
        for name in found:
            bucket[name] += 1
        QUOTES.setdefault(key, {}).update(french_quotes(body, found))
    return out


def merged_has_comparators(extracted, frame):
    """Endpoint-derived comparators first, opinion-text ones filling the
    gaps. Neither source alone reaches most of the corpus.

    BASIS records which source each came from: the endpoint extraction
    reads trial sections, so its comparators are what the study compared
    against; the ASMR sentence is the committee's own comparison. Measured
    at 33% and 95% agency-required respectively, so the distinction is not
    cosmetic."""
    merged = {k: Counter(v) for k, v in (extracted or {}).items()}
    for key, counts in (extracted or {}).items():
        for name in counts:
            BASIS.setdefault(key, {})[name] = "clinical (trial section)"
    for key, counts in french_comparators(frame).items():
        merged.setdefault(key, Counter()).update(counts)
        for name in counts:
            BASIS.setdefault(key, {})[name] = "agency conclusion (ASMR)"
    return merged


def nice_comparators(path="nice_comparators.json"):
    """Comparators extracted from NICE committee discussions, keyed by
    appraisal. Absent file means the placeholder column is used instead, so
    the app runs whether or not the extraction has been built."""
    try:
        with open(path, encoding="utf-8") as fh:
            loaded = json.load(fh)
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _nice_pairs(rows, extracted):
    """(text, id, url, detail) per mention, so the panel counts how often an
    appraisal's committee actually named a comparator rather than counting
    the one placeholder string it files under."""
    pairs, covered = [], 0
    for aid, url in zip(rows["appraisal_id"].astype(str),
                        rows.get("url", pd.Series("", index=rows.index))):
        key = str(aid).strip().upper()
        found = extracted.get(key) or []
        if not found:
            continue
        covered += 1
        for item in found:
            pairs.append((item.get("comparator", ""), key,
                          item.get("url") or url,
                          # match is a numeric confidence everywhere else in
                          # tally, and is sorted on; mentions is the closest
                          # honest equivalent for an extracted row.
                          # section and basis come straight from the
                          # extraction and were being dropped here, so the
                          # panel and the export could show a committee's
                          # exact words with no way to find them again -
                          # "committee discussion" where the JSON held
                          # "Cost effectiveness 3.2".
                          {"passage": item.get("quote", ""),
                           "section": item.get("section", ""),
                           "basis": item.get("basis", ""),
                           "match": float(item.get("mentions") or 0)}))
    return pairs, covered


def _by_molecule(frame, key):
    """Rows naming this molecule anywhere in the product, falling back to
    the old single-key column when a frame predates molecule_set."""
    if "molecule_set" in frame.columns:
        return frame[frame.molecule_set.map(lambda s: key in (s or set()))]
    return frame[frame.molecule == key]


def simulate(data, comparators, drug=None, indication=None, atc=None,
             top=10, population=None):
    nice, gba, has = data["nice"], data["gba"], data["has"]
    has_pages = data.get("has_pages") or {}
    comparators = merged_has_comparators(comparators, has)
    key = molecule(drug) if drug else None
    report = {"query": {"drug": drug, "indication": indication, "atc": atc,
                        "population": population},
              "mode": "precedent" if key else "analogue"}

    g_rows = _by_molecule(gba, key) if key else gba.iloc[0:0]
    n_rows = _by_molecule(nice, key) if key else nice.iloc[0:0]
    h_rows = _by_molecule(has, key) if key else has.iloc[0:0]

    if drug and g_rows.empty and n_rows.empty and h_rows.empty:
        # A protocol states its intervention as a list of drug classes, not
        # as one molecule. Resolved through NICE's mechanism vocabulary,
        # which is populated on every row, then matched across all three.
        labels = classes_in(data, drug)
        in_class = molecules_in_classes(data, labels)
        if in_class:
            g_rows = _by_class(gba, in_class)
            n_rows = _by_class(nice, in_class)
            h_rows = _by_class(has, in_class)
            report["mode"] = "class"
            report["classes"] = {"matched": labels,
                                 "molecules": len(in_class)}

    if population and str(population).strip():
        if "_population_text" not in has.columns:
            has = has.assign(_population_text=(
                has.get("indication", "").fillna("").astype(str) + " "
                + has.get("source_title", "").fillna("").astype(str)))
            h_rows = h_rows.assign(_population_text=(
                h_rows.get("indication", "").fillna("").astype(str) + " "
                + h_rows.get("source_title", "").fillna("").astype(str)))
        # Narrowing happens before anything is counted, so a molecule
        # appraised across several lines of therapy - daratumumab spans
        # untreated, previously treated and relapsed or refractory myeloma -
        # answers the question asked rather than returning all of them.
        before = len(g_rows) + len(n_rows) + len(h_rows)
        g_rows, g_hit = narrow(g_rows, "appraised_indication", population)
        n_rows, n_hit = narrow(n_rows, "indication", population)
        # HAS fills `indication` on about half its records, and often with
        # the decision summary rather than the indication. source_title is
        # filled on all of them and carries the disease, so both are read.
        h_rows, h_hit = narrow(h_rows, "_population_text", population)
        report["population_filter"] = {
            "phrase": str(population).strip(),
            "before": before,
            "after": len(g_rows) + len(n_rows) + len(h_rows),
            "narrowed": [a for a, hit in (("G-BA", g_hit), ("NICE", n_hit),
                                          ("HAS", h_hit)) if hit],
            "unnarrowed": [a for a, hit in (("G-BA", g_hit), ("NICE", n_hit),
                                            ("HAS", h_hit)) if not hit]}

    if key and g_rows.empty and n_rows.empty and h_rows.empty:
        report["mode"] = "analogue"

    if report["mode"] == "analogue":
        cls = {atc_class(c) for c in atc_codes(atc)} if atc else set()
        if not cls and key:
            seed = pd.concat([_by_molecule(gba, key),
                              _by_molecule(has, key)])
            for lst in seed.get("atc_list", pd.Series(dtype=object)).dropna():
                cls |= {atc_class(c) for c in lst}
        if cls:
            g_rows = gba[gba.atc_list.map(
                lambda l: bool(cls & {atc_class(c) for c in (l or [])}))]
            h_rows = has[has.atc_list.map(
                lambda l: bool(cls & {atc_class(c) for c in (l or [])}))]
            report["matched_on"] = f"ATC class {sorted(cls)}"
        if indication:
            if g_rows.empty:
                g_rows, how = similar_by_text(gba, "appraised_indication",
                                              indication, top * 4)
                report["matched_on"] = f"indication text ({how})"
            if n_rows.empty:
                n_rows, _ = similar_by_text(nice, "indication", indication,
                                            top * 2)
            if h_rows.empty:
                h_rows, _ = similar_by_text(has, "indication", indication,
                                            top * 2)
            if h_rows.empty and len(g_rows):
                # HAS indications are in French, so an English query never
                # matches them by text. The G-BA rows that did match carry
                # ATC codes, so they bridge to the French appraisals with
                # no translation and no API call.
                bridge = set()
                for lst in g_rows.get("atc_list",
                                      pd.Series(dtype=object)).dropna():
                    bridge |= {atc_class(c) for c in (lst or [])}
                if bridge:
                    h_rows = has[has.atc_list.map(
                        lambda l: bool(bridge
                                       & {atc_class(c) for c in (l or [])}))]
                    report["has_matched_on"] = (
                        f"ATC class via G-BA ({', '.join(sorted(bridge))})")

    # The appraisals each agency matched, whether or not a comparator could
    # be extracted from them. A count tile saying 7 with nothing listed is a
    # dead end; the identifiers turn it into a starting point.
    report["matched_ids"] = {
        "G-BA": [str(x) for x in g_rows.get(
            "appraisal_id", pd.Series(dtype=str)).dropna().astype(str)][:60],
        "NICE": [str(x) for x in n_rows.get(
            "appraisal_id", pd.Series(dtype=str)).dropna().astype(str)][:60],
        "HAS": [str(x) for x in h_rows.get(
            "appraisal_id", pd.Series(dtype=str)).dropna().astype(str)][:60],
    }

    report["counts"] = {"gba_subgroups": int(len(g_rows)),
                        "nice_appraisals": int(len(n_rows)),
                        "has_appraisals": int(len(h_rows))}

    if len(g_rows):
        pages = data.get("gba_pages") or {}
        docs = data.get("documents") or {}
        report["population"] = tally(
            with_source(g_rows, "patient_subgroup", index=pages,
                        documents=docs), None, top, field="subgroup")
        report["comparator_gba"] = tally(
            with_source(g_rows, "comparator_therapy", index=pages,
                        documents=docs, basis="designated (zVT)"),
            drug, top)
        report["outcomes_gba"] = gap_profile(g_rows)
        report["verdicts_gba"] = dict(
            Counter(g_rows.benefit_extent.dropna().astype(str)).most_common())

    if len(n_rows):
        extracted = data.get("nice_extracted") or {}
        pairs, covered = _nice_pairs(n_rows, extracted)
        if pairs:
            report["comparator_nice"] = tally(pairs, drug, top)
            report["nice_source"] = {
                "from": "committee discussion",
                "covered": covered, "of": int(len(n_rows))}
        else:
            report["comparator_nice"] = tally(
                with_source(n_rows, "comparator", "url"), drug, top)
            report["nice_source"] = {"from": "placeholder field",
                                     "covered": 0, "of": int(len(n_rows))}
        report["verdicts_nice"] = dict(
            Counter(n_rows.decision_simple.dropna().astype(str)
                    ).most_common())

    if len(h_rows):
        pairs = []
        urls = dict(zip(h_rows.appraisal_id.astype(str),
                        h_rows.get("official_source_url",
                                   pd.Series("", index=h_rows.index))))
        docs = data.get("documents") or {}
        for aid in h_rows.appraisal_id.dropna().astype(str):
            norm = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
            link = docs.get(aid) or urls.get(aid, "")
            for comp, n in comparators.get(norm, {}).items():
                detail = {"passage": (QUOTES.get(norm) or {}).get(comp, ""),
                          "basis": (BASIS.get(norm) or {}).get(comp, ""),
                          "match": float(n)}
                # Cite the page of the avis where the comparator is stated,
                # the way a G-BA row cites the resolution. Without the
                # index this is a no-op and HAS behaves as before; with it,
                # the most accurate arm stops being the one that cannot
                # show a reader where to look.
                located = locate_page(has_pages, aid, comp) if has_pages \
                    else None
                if located:
                    detail["page"] = located.get("page")
                    detail["url"] = located.get("url")
                    detail["passage"] = (detail["passage"]
                                         or located.get("passage", ""))
                for _ in range(n):
                    pairs.append((comp, aid, link, detail))
        # Three different reasons produce an empty HAS table and they need
        # different answers: the endpoint file absent, the file present but
        # not covering these appraisals, or no comparator named in them.
        ids = {re.sub(r"[^A-Za-z0-9]+", "", str(x)).upper()
               for x in h_rows["appraisal_id"].dropna().astype(str)}
        report["has_source"] = {
            "file": bool(comparators),
            "records": int(len(h_rows)),
            "covered": int(len(ids & set(comparators or {})))}
        if pairs:
            report["comparator_has"] = tally(pairs, drug, top)
        if "ASMR_rating" in h_rows.columns:
            report["verdicts_has"] = dict(
                Counter(h_rows.ASMR_rating.dropna().astype(str)
                        ).most_common(6))
    return report


def show(report):
    q = report["query"]
    print(f"\nPICO precedent  —  {q.get('drug') or q.get('indication') or q.get('atc')}")
    print(f"mode: {report['mode']}" +
          (f"   matched on {report['matched_on']}"
           if report.get("matched_on") else ""))
    c = report["counts"]
    print(f"evidence base: {c['gba_subgroups']} G-BA subgroups, "
          f"{c['nice_appraisals']} NICE appraisals, "
          f"{c['has_appraisals']} HAS appraisals")
    if report.get("has_matched_on"):
        print(f"   HAS reached by {report['has_matched_on']}")
    print()

    if report.get("population"):
        print("P — populations G-BA has defined")
        for row in report["population"][:6]:
            src = ", ".join(s["id"] for s in row.get("sources", [])[:3])
            print(f"   {row['n']:>3}x  {row['subgroup'][:66]}   [{src}]")
        print()
    for label, field in (("C — comparators G-BA demanded (zVT)",
                          "comparator_gba"),
                         ("C — comparators NICE used", "comparator_nice"),
                         ("C — comparators named in HAS opinions",
                          "comparator_has")):
        if report.get(field):
            print(label)
            shown = [r for r in report[field] if not r.get("self")][:6]
            for row in shown:
                src = ", ".join(s["id"] for s in row.get("sources", [])[:3])
                print(f"   {row['n']:>3}x  {row['comparator'][:66]}"
                      f"   [{src}]")
            dropped = [r for r in report[field] if r.get("self")]
            if dropped:
                print(f"   (ignored {sum(r['n'] for r in dropped)} dose or "
                      f"schedule arms of the drug itself)")
            print()
    if report.get("outcomes_gba"):
        print("O — endpoint categories, and how often G-BA found nothing usable")
        for cat, s in report["outcomes_gba"].items():
            print(f"   {CATEGORY_LABEL[cat]:<18}"
                  f"{s['no_usable']:>4}/{s['rows']:<4} "
                  f"{s['share']:>4.0%} no usable evidence")
        print()
    for label, field in (("verdicts — G-BA added benefit", "verdicts_gba"),
                         ("verdicts — NICE", "verdicts_nice"),
                         ("verdicts — HAS ASMR", "verdicts_has")):
        if report.get(field):
            print(label)
            for k, v in list(report[field].items())[:6]:
                print(f"   {v:>4}x  {str(k)[:80]}")
            print()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drug")
    ap.add_argument("--indication")
    ap.add_argument("--atc")
    ap.add_argument("--endpoints", default=ENDPOINTS)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", dest="as_json", action="store_true")
    args = ap.parse_args()
    if not (args.drug or args.indication or args.atc):
        raise SystemExit("give --drug, --indication or --atc")

    data = load()
    comps = has_comparators(args.endpoints)
    if not comps:
        print(f"note: {args.endpoints} not found - HAS comparators omitted\n")
    report = simulate(data, comps, args.drug, args.indication, args.atc,
                      args.top)
    if args.as_json:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        show(report)


if __name__ == "__main__":
    main()
