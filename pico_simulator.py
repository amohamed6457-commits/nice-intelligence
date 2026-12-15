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
SCHEMA = 28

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


# Formulation and route words name a product, not a molecule. NICE wrote
# TA493 as "Cladribine tablets", and as a molecule that never equalled
# "cladribine", so a search for cladribine could not reach it.
FORM_WORDS = {
    "tablet", "tablets", "capsule", "capsules", "oral", "orally",
    "formulation", "formulations", "injection", "injections", "infusion",
    "intravenous", "subcutaneous", "intramuscular", "intravitreal",
    "topical", "transdermal", "inhaled", "inhalation", "nasal", "spray",
    "solution", "suspension", "powder", "implant", "patch", "gel", "cream",
    "ointment", "drops", "prolonged", "modified", "extended", "immediate",
    "release", "dose", "high", "low", "pegylated", "liposomal",
    "recombinant",
    "comprime", "comprimes", "gelule", "gelules", "injectable", "buvable",
    "poudre", "perfusion", "collyre", "creme", "pommade", "sirop",
    "tablette", "tabletten", "kapsel", "kapseln", "retard"}
# Salt and hydrate words: the same molecule whichever salt an agency names.
SALT_WORDS = {
    "hydrochloride", "dihydrochloride", "hydrobromide", "mesylate",
    "mesilate", "dimesylate", "dimesilate", "maleate", "sodium", "disodium",
    "potassium", "citrate", "tartrate", "bitartrate", "besylate", "besilate",
    "succinate", "acetate", "phosphate", "sulfate", "sulphate", "bromide",
    "tosylate", "tosilate", "malate", "monohydrate", "dihydrate",
    "trihydrate", "hemihydrate", "anhydrous", "propionate", "dipropionate",
    "valerate", "furoate", "xinafoate", "butyrate", "pivalate",
    "propionat", "dipropionat", "valerat", "furoat", "xinafoat",
    "hydrochlorid", "dihydrochlorid", "mesilat", "dimesilat", "maleat",
    "natrium", "dinatrium", "kalium", "citrat", "tartrat", "besilat",
    "succinat", "acetat", "phosphat", "sulfat", "bromid", "tosilat", "malat",
    "monohydrat", "dihydrat", "hemihydrat",
    "chlorhydrate", "dichlorhydrate", "bromhydrate", "sodique", "disodique",
    "potassique", "dipotassique", "bromure", "anhydre"}
# Words a product name carries that are never part of an INN: NICE's
# "Abiraterone (originator)", "Bevacizumab 1st line", "Adalimumab after
# DMARD failure" are each one molecule.
KEY_STOP = {"de", "du", "des", "d", "l", "la", "le", "of", "the", "sel",
            "pour", "et", "und", "and", "in", "for", "with", "after", "plus",
            "line", "lines", "first", "second", "third", "originator",
            "biosimilar", "biosimilars", "generic", "monotherapy",
            "maintenance", "adjuvant", "neoadjuvant", "treatment",
            "therapy", "regimen", "combination", "alone", "only"}
ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th|re|er|ere|eme|e)$")
# German joins the salt to the name: Abirateronacetat, Lisdexamfetamin-
# dimesilat, Natriumoxybat.
SALT_TAIL = re.compile(
    r"(?:di)?(?:hydrochlorid|hydrobromid|mesilat|mesylat|maleat|citrat|"
    r"tartrat|besilat|besylat|succinat|acetat|phosphat|sulfat|sulphat|"
    r"bromid|tosilat|tosylat|malat|natrium|kalium|monohydrat|dihydrat|"
    r"hemihydrat|propionat|valerat|furoat|xinafoat)e?$")
SALT_HEAD = re.compile(r"^(?:di)?(?:natrium|kalium)(?=[a-z]{5})")


def value_or(value):
    return "" if value is None else value


def _name(text):
    """A product name as lower-case words, accents folded first and
    formulation words dropped. Folding comes before anything is removed:
    removing first read lénalidomide as "lnalidomide" and cétirizine as
    "ctirizine", so 2,577 HAS product names never matched their INN."""
    text = PREFIX.sub("", _fold(text).strip())
    text = re.sub(r"[^a-z\- ]", "", text)
    kept = [w for w in text.split()
            if w.strip("-") and not all(
                part in FORM_WORDS or part in ("mr", "xl", "sr", "pr")
                for part in w.strip("-").split("-"))]
    return " ".join(kept).strip()


def molecule(value):
    text = BOILER.sub("", str(value_or(value))).strip()
    text = re.sub(r"\s*….*$", "", text)
    return _name(COMBO.split(text)[0])


def molecules(value):
    """Every molecule a product name contains, not just the first. A search
    for sofosbuvir has to reach Ledipasvir-sofosbuvir and Daclatasvir plus
    sofosbuvir: on the single-key match those were 1 of 8 NICE rows."""
    text = BOILER.sub("", str(value_or(value))).strip()
    text = re.sub(r"\s*….*$", "", text)
    out = set()
    for part in PARTS.split(text):
        part = _name(part or "")
        if len(part) > 3:
            out.add(part)
    return out


def inn_key(value):
    """One molecule as a matching key, the same in all three agencies.

    Accents folded, brackets and formulation, salt and hydrate words
    dropped, the words run together, and a final 'e' removed: German and
    French INNs differ from English by that letter - Cladribin, Pomalidomid,
    Enzalutamid - so on exact names G-BA returned nothing for most English
    searches. Digits that qualify a name (beta-1a, beta-1b) are kept."""
    text = _fold(BOILER.sub("", str(value_or(value))))
    text = re.sub(r"\([^)]*\)?", " ", text)
    words = [w for w in re.findall(r"[a-z0-9]+", text)
             if not w.isdigit() and not ORDINAL.match(w)
             and w not in FORM_WORDS and w not in SALT_WORDS
             and w not in KEY_STOP]
    key = "".join(words)
    tail = SALT_TAIL.search(key)
    if tail and tail.start() >= 5:
        key = key[:tail.start()]
    if SALT_HEAD.match(key):
        key = SALT_HEAD.sub("", key)
    if len(key) > 5 and key.endswith("e"):
        key = key[:-1]
    return key if len(key) >= 4 else ""


def molecule_keys(value):
    """inn_key of every molecule a product name contains."""
    text = BOILER.sub("", str(value_or(value))).strip()
    text = re.sub(r"\s*….*$", "", text)
    keys = {inn_key(part) for part in PARTS.split(text) if part}
    keys.discard("")
    return frozenset(keys)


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
        frame["molecule_keys"] = frame[col].map(molecule_keys)
    for frame in (gba, has):
        frame["atc_list"] = frame.get("ATC_codes", "").map(atc_codes)
    return {"nice": nice, "gba": gba, "gba_top": gba_top, "has": has,
            "gba_pages": merge_indexes(page_index(passages),
                                       page_file_index(GBA_PAGES)),
            "has_pages": has_page_index(),
            "nice_extracted": nice_comparators(),
            "documents": document_urls(gba_top, passages, has_docs)}


# NICE is kept out of PICO precedent and Screen a list until the NICE
# licence is in place: no NICE appraisal is matched, counted, cited or
# compared. NICE's mechanism-of-action tags still decide which molecules
# belong to a drug class, an internal lookup that shows no NICE content.
NICE_LOCKED = True
NICE_LOCK_NOTE = ("NICE is locked until the NICE licence is in place: "
                  "results draw on G-BA and HAS only.")

HAS_PAGES = "has_pages.json"
GBA_PAGES = "gba_pages.json"
# document link -> number of pages, from "__pages__" in a page file built
# with page counts. Empty for files built before counts were recorded.
PAGE_COUNTS = {}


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
    counts = (raw or {}).get("__pages__") if isinstance(raw, dict) else None
    if isinstance(counts, dict):
        PAGE_COUNTS.update({_doc_key(u): int(n) for u, n in counts.items()
                            if str(n).isdigit()})
    for aid, entries in (raw or {}).items():
        if aid == "__pages__":
            continue
        rows = []
        for entry in entries or []:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            page, url, text = entry[0], entry[1], entry[2]
            if not str(text or "").strip():
                continue
            # An index written before pages carried their own document
            # gave every page the appraisal's main link, whichever PDF it
            # came from. Those pages are kept for matching but marked
            # unverified, and an unverified page is never cited.
            verified = len(entry) > 3 and bool(str(url or "").strip())
            rows.append((page, content_tokens(text), url, text, verified))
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


# A comparator named alone and the same comparator marked as given alone
# are one comparator: "Fulvestrant" and "Fulvestrant (monotherapy)" were
# listed as two rows. Removed only from the grouping key, so the row still
# shows the agency's wording.
ALONE = re.compile(
    r"\b(?:as\s+)?(?:monotherapy|monotherapie|monoth\w*rapie|alone|"
    r"allein|seule?s?|en\s+monoth\w*rapie)\b")


def comparator_key(value):
    import unicodedata
    text = unicodedata.normalize("NFKD", tidy_comparator(value).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    flat = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", ALONE.sub(" ", flat)).strip() or flat.strip()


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
            # The located page's own link wins over the appraisal's main
            # document: HAS rows passed the first PDF here while the page
            # came from another file of the same appraisal, so a page
            # number could point into the wrong document.
            bucket[str(aid)] = {"url": str(detail.get("url") or url or ""),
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


_STOP_FOLDED = {w.replace("\u00fc", "u").replace("\u00e4", "a")
                .replace("\u00f6", "o") for w in GERMAN_STOP}


DISCRETION = re.compile(
    r"individuell|individualisiert|ma\u00dfgabe|massgabe|\u00e4rztlich|"
    r"arztlich|nach\s+wahl|patientenindividu|physician|discretion", re.I)


def why_no_page(index, appraisal_id, value):
    """Says which of the three reasons left a row without a page, so a blank
    is explained rather than merely empty."""
    if DISCRETION.search(str(value or "")):
        return "discretion wording"
    # "No passages published" read as a claim about the agency, and it was
    # false: the passage exists in the resolution and the platform simply
    # had not extracted it. The wording now says what is actually missing.
    entries = index.get(str(appraisal_id)) or []
    if not entries:
        return "supporting passage not extracted"
    if all(len(e) > 4 and not e[4] for e in entries):
        return "page not verified against its document"
    return "not in extracted passages"


def content_tokens(text):
    """Words of four letters or more, accents folded, stop words removed.

    The character class used to be a-z plus German umlauts, so French
    accented words split apart: "létrozole" became "trozole" and could
    never match "letrozole". The French avis page that names the
    comparator lost to an English document that spelled it plainly."""
    import unicodedata
    flat = unicodedata.normalize("NFKD", str(text or "").lower())
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z\u00df]{4,}", flat)
            if w not in _STOP_FOLDED}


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
        section = str(getattr(row, "section", "") or "").strip()
        index.setdefault(aid, []).append(
            (page, content_tokens(text), url, text, True, section))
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


def _doc_key(url):
    return str(url or "").split("#")[0].split("?")[0].strip().lower()


def locate_page(index, appraisal_id, value, floor=0.6, prefer=None,
                exclude=None):
    """The page whose text best carries this value. Returns a dict with the
    link, the page, how much of the value's wording was found there and the
    passage itself - None when nothing matches well enough, so a weak guess
    never becomes a citation.

    On equal overlap the page from `prefer`, the document the row links
    to, wins: when the clinical avis and the efficiency opinion both name
    letrozole, the citation should be the avis the reader is sent to."""
    want = content_tokens(value)
    if not want:
        return None
    best, score, best_pref = None, floor, False
    preferred = _doc_key(prefer)
    for entry in index.get(str(appraisal_id), []):
        page, have, url = entry[0], entry[1], entry[2]
        text = entry[3] if len(entry) > 3 else ""
        if not have:
            continue
        if len(entry) > 4 and not entry[4]:
            continue
        if exclude and doc_kind(url) in exclude:
            continue
        overlap = len(want & have) / len(want)
        pref = bool(preferred) and _doc_key(url) == preferred
        if overlap < score:
            continue
        if best is None or overlap > score or (pref and not best_pref):
            best, score, best_pref = (url, page, text), overlap, pref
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


# ---------------------------------------------------------------------------
# Traceability. Every citation the panel shows is graded on what could be
# checked, not on what was extracted:
#   Verified passage - the quotation was found, after normalising, in the
#       text of the cited page (or NICE section) of the linked document, and
#       states the comparator's role rather than merely naming the drug.
#   Source located   - the document is known and linked, but the exact
#       passage could not be confirmed in it.
#   Requires review  - the evidence could not be matched to the finding:
#       no document, a page the document does not have, a passage that
#       does not state the role, or a document of the wrong kind.
VERIFIED, LOCATED, REVIEW = ("Verified passage", "Source located",
                             "Requires review")
TRACE_ICON = {VERIFIED: "\U0001F7E2", LOCATED: "\U0001F7E1",
              REVIEW: "\U0001F7E0"}
TRACE_RANK = {VERIFIED: 0, LOCATED: 1, REVIEW: 2}

# Words that make a passage about a drug a statement about a comparator,
# in the three languages, on folded text.
ROLE_CUE = re.compile(
    r"\bcomparators?\b|\bcompar(?:ed|ing|ison)\b|\bversus\b|"
    r"\bdisplaced?\b|\b(?:usual|routine|current)\s+(?:care|practice|"
    r"treatment)\b|\bbest\s+supportive\s+care\b|\bvergleich|"
    r"\bcontre\s+(?:placebo|le|la|l'|les)\b|"
    r"\bvs\.?\s|\brelative\s+to\b|\bcomparison\s+(?:with|to)\b|"
    r"\bcontrol\s+arm\b|\bestablished\s+(?:clinical\s+)?practice\b|"
    r"\bstandard\s+(?:of\s+)?care\b|"
    r"vergleichstherapie|\bgegenuber\b|\bim\s+vergleich\s+(?:zu|mit)\b|"
    r"\bverglichen\s+mit\b|\bkontrollarm\b|\bvergleichsarm\b|"
    r"\bcomparateurs?\b|\bpar\s+rapport\s+(?:a|au|aux)\b|"
    r"\bcompare(?:e|s|es)?\s+(?:a|au|aux|avec)\b|"
    r"\ben\s+comparaison\b|\bcomparativement\b|\bbras\s+(?:controle|"
    r"comparateur)\b")

# Numbered headings as they survive PDF text extraction, where the line
# breaks are gone: "06 COMPARATEURS CLINIQUEMENT PERTINENTS 06.1
# Médicaments Les comparateurs ...", "2.1.2 Zweckmäßige Vergleichstherapie
# Die ...". A title runs until a word that starts the next sentence.
HEAD_NUM = re.compile(r"(?<![\w,.])(\d{1,2}(?:\.\d{1,2}){1,3}|\d{2})\.?\s+"
                      r"(?=[A-ZÀ-Ý])")
HEAD_STOP = {"Les", "Le", "La", "L", "Un", "Une", "Des", "Du", "De", "Dans",
             "Pour", "Par", "Sur", "Sans", "Avec", "Au", "Aux", "Ce", "Cette",
             "Ces", "Il", "Elle", "Ils", "Elles", "Selon", "Conclusion",
             "Die", "Der", "Das", "Den", "Dem", "Ein", "Eine", "Es", "Im",
             "Mit", "Für", "Bei", "Nach", "Zur", "Zum", "Als", "Auf", "Aus",
             "Von", "Vom", "Wie", "Sie", "Er", "Gemäß", "Fazit",
             "The", "A", "An", "For", "With", "Of", "This", "These", "It",
             "Table", "Tableau", "Tabelle", "Figure", "Source"}
CONCLUSION = re.compile(r"\b(?:Conclusions?|Fazit)\b")


def _headings(text):
    """(start, label) for each numbered heading in a page's text."""
    text = str(text or "")
    for match in HEAD_NUM.finditer(text):
        number = match.group(1)
        words = []
        for token in text[match.end():match.end() + 160].split():
            if not words:
                words.append(token.rstrip(",.;:"))
                if token[-1:] in ",.;:":
                    break
                continue
            if token[:1].isdigit() or token in HEAD_STOP or len(words) >= 7:
                break
            if "." not in number and not token.isupper():
                break
            words.append(token.rstrip(",.;:"))
            if token[-1:] in ",.;:":
                break
        if "." not in number and not (words and words[0].isupper()
                                      and len(words[0]) > 2):
            continue
        yield match.start(), f"{number} {' '.join(words)}".strip()


def section_before(text, at):
    """The last numbered heading before position `at` of a page's text,
    with "Conclusion" added when the passage sits in that heading's
    concluding paragraph."""
    text = str(text or "")
    at = max(0, min(at, len(text)))
    found, where = "", 0
    for start, label in _headings(text):
        if start >= at:
            break
        found, where = label, start
    if found and CONCLUSION.search(text[where + len(found):at]):
        found += " — Conclusion"
    return found


def doc_kind(url):
    """What kind of document a link is, from its address.

    Comparators are read from clinical opinions and resolutions; an
    economic opinion or a committee transcript naming the same drug is a
    different document making a different claim, and is labelled as such
    rather than merged in."""
    u = str(url or "").lower().split("#")[0]
    if not u:
        return ""
    if "has-sante.fr" in u:
        if re.search(r"ceesp|efficien|economi|_ae_|avis_eco", u):
            return "HAS economic opinion"
        if "transcri" in u:
            return "HAS committee transcript"
        if "synthese" in u:
            return "HAS opinion summary"
        if re.search(r"avis|evamed|/ct-?\d", u):
            return "HAS clinical opinion (avis)"
        return "HAS document"
    if "g-ba.de" in u:
        if "_trg" in u or "tragende" in u:
            return "G-BA reasons (Tragende Gründe)"
        if "zd_" in u or "zusammenfassende" in u:
            return "G-BA summary documentation"
        if "am-rl" in u or "beschluss" in u:
            return ("G-BA resolution (English)" if u.endswith("_en.pdf")
                    else "G-BA resolution")
        if "bewertungsverfahren" in u:
            return "G-BA procedure page"
        return "G-BA document"
    if "nice.org.uk" in u:
        if "committee-papers" in u or "/documents/" in u:
            return "NICE committee papers"
        if "/chapter/" in u:
            return "NICE guidance"
        if "/resources/" in u:
            return "NICE guidance PDF"
        return "NICE guidance page"
    return "document"


WRONG_KIND = {"HAS economic opinion", "HAS committee transcript",
              "NICE committee papers"}


def _norm(text):
    """Text as compared for quote verification: accents folded, quotes,
    dashes and soft hyphens unified, line-break hyphenation rejoined and
    whitespace collapsed."""
    t = _fold(text).replace("­", "")
    t = re.sub(r"[‘’‚‛′`´]", "'", t)
    t = re.sub(r"[“”„«»]", '"', t)
    t = re.sub(r"[‐-―−]", "-", t)
    t = re.sub(r"(\w)-\s+(\w)", r"\1\2", t)
    return re.sub(r"\s+", " ", t).strip()


def _bare(passage):
    """The quotation without any note the platform put in front of it."""
    return re.sub(r"^\s*\[[^\]]*\]\s*", "", str(passage or "")).strip()


def quote_on_page(quote, page_text):
    """Share of the quotation found word for word in the page text: 1.0
    when it is there whole, or every part of it between ellipses is."""
    q, p = _norm(_bare(quote)), _norm(page_text)
    if not q or not p:
        return 0.0
    if q in p:
        return 1.0
    parts = [x.strip(" .,;:") for x in re.split(r"\s*(?:\.\.\.|…)\s*", q)]
    parts = [x for x in parts if len(x) >= 20]
    if parts and all(x in p for x in parts):
        return 1.0
    words = q.split()
    best, start = 0, 0
    for end in range(1, len(words) + 1):
        while start < end and " ".join(words[start:end]) not in p:
            start += 1
        best = max(best, end - start)
    return best / len(words)


def _names_comparator(text, comparator):
    """True when the text names at least one drug of the comparator, by
    word stem, so Letrozol and létrozole both name Letrozole."""
    folded = _fold(text)
    stems = {w[:6] for w in re.findall(r"[a-zß]{5,}", _fold(comparator))
             if w not in {"alone", "monotherapy", "inhibitor", "inhibitors",
                          "therapy", "chemotherapy", "treatment"}}
    if not stems:
        return True
    return any(stem in folded for stem in stems)


def trace_source(source, index=None, value="", field="comparator"):
    """Grade one citation and repair what can be repaired in place: the
    link loses its #page anchor unless the page was confirmed, the section
    is filled from the page when the extraction did not carry one, and a
    page the document does not have is removed rather than shown.

    Returns (status, why). Sets source["trace"], source["trace_why"] and
    source["document"]."""
    url = str(source.get("url") or "")
    base = url.split("#")[0]
    page = source.get("page")
    passage = str(source.get("passage") or "")
    quote = _bare(passage)
    kind = doc_kind(base)
    source["document"] = kind

    def done(status, why):
        source["trace"], source["trace_why"] = status, why
        if status != VERIFIED:
            # An unconfirmed page is neither linked to nor shown as a
            # citation: the link opens the document, and the page the
            # extraction claimed is kept only to explain the grade.
            if "#page=" in str(source.get("url") or ""):
                source["url"] = base
            if source.get("page") not in (None, ""):
                source["page_claimed"] = source.get("page")
                source["page"] = None
        return status, why

    if not base:
        return done(REVIEW, "no source document identified")
    try:
        page = int(page) if page not in (None, "") else None
    except (TypeError, ValueError):
        page = None
    if page is not None and page < 1:
        source["page"] = None
        return done(REVIEW, "invalid page number")
    count = PAGE_COUNTS.get(_doc_key(base))
    if page is not None and count and page > count:
        source["page"] = None
        return done(REVIEW, f"page {page} exceeds the document's "
                            f"{count} pages")
    if field == "comparator" and kind in WRONG_KIND:
        return done(REVIEW, f"from the {kind}, not the clinical opinion "
                            "or resolution")
    if not quote:
        reason = str(source.get("reason") or "").strip()
        return done(LOCATED, "document linked; supporting passage not "
                             "extracted" + (f" ({reason})" if reason
                                            and "not extracted" not in reason
                                            else ""))

    context = quote
    if "nice.org.uk" in base:
        # NICE quotations are sentences the extraction read from this
        # chapter, stored with their section; the chapter text is not
        # deployed, so the section is the unit of verification.
        if not source.get("section"):
            return done(LOCATED, "quotation from the linked guidance, "
                                 "section not recorded")
        where = f"section {source.get('section')}"
    else:
        entry = None
        for candidate in (index or {}).get(str(source.get("id")), []):
            if len(candidate) > 4 and not candidate[4]:
                continue
            if _doc_key(candidate[2]) != _doc_key(base):
                continue
            if page is not None and str(candidate[0]) != str(page):
                continue
            if quote_on_page(quote, candidate[3]) >= 0.9:
                entry = candidate
                break
        if entry is None:
            if passage.startswith("[Not located"):
                return done(LOCATED, "document linked; quotation not found "
                                     "in it, so it is not cited to a page")
            if page is not None:
                return done(LOCATED, f"page {page} not confirmed in the "
                                     "indexed text of this document")
            return done(LOCATED, "document linked; quotation not confirmed "
                                 "in its indexed pages")
        text = str(entry[3] or "")
        at = _norm(text).find(_norm(quote)[:60])
        # A designated zVT is a list under its heading - "Zweckmäßige
        # Vergleichstherapie: A oder B oder ..." - that can run several
        # hundred characters past the heading; prose states a role in the
        # same or the next sentence.
        before = 900 if source.get("basis") == "designated (zVT)" else 250
        context = text[max(0, at - before): at + len(quote) + 120] \
            if at >= 0 else text
        if page is None:
            try:
                page = int(entry[0])
                source["page"] = page
            except (TypeError, ValueError):
                page = None
        if not source.get("section"):
            label = entry[5] if len(entry) > 5 and entry[5] else ""
            source["section"] = label or section_before(
                text, at if at >= 0 else len(text))
        if page is not None:
            source["url"] = f"{base}#page={page}"
            url = source["url"]
        where = f"page {page}" if page is not None else "the document"
    if field == "comparator":
        if value and not _names_comparator(quote, value):
            return done(REVIEW, "the passage does not name this comparator")
        if not ROLE_CUE.search(_fold(context)):
            return done(REVIEW, "the passage names the drug but does not "
                                "state it as the comparator")
    return done(VERIFIED, f"quotation confirmed on {where}")


def trace_rows(rows, index=None, field="comparator"):
    """trace_source for every citation of every row, best first, and the
    row's own status taken from its best citation."""
    for row in rows or []:
        value = row.get(field, "")
        for source in row.get("sources") or []:
            trace_source(source, index, value, field)
        row["sources"] = sorted(
            row.get("sources") or [],
            key=lambda c: (TRACE_RANK.get(c.get("trace"), 3),
                           c.get("page") is None, -(c.get("match") or 0)))
        best = (row["sources"] or [{}])[0]
        row["trace"] = best.get("trace", REVIEW)
        row["page_cited"] = any(c.get("trace") == VERIFIED and c.get("page")
                                for c in row["sources"])
    return rows


def trace_label(status):
    return f"{TRACE_ICON.get(status, '')} {status}".strip() if status else ""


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


def _fold(text):
    """Lower case with accents removed, for matching only.

    French and German records lose or keep accents unpredictably once they
    have been through PDF extraction, so every pattern below is written in
    folded form and applied to folded text."""
    import unicodedata
    flat = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in flat if not unicodedata.combining(c))


def _fold_with_map(text):
    """_fold, plus for each folded character the position it came from in
    the original, so a match on folded text can be quoted as written."""
    import unicodedata
    out, origin = [], []
    for i, ch in enumerate(str(text or "")):
        for c in unicodedata.normalize("NFKD", ch.lower()):
            if not unicodedata.combining(c):
                out.append(c)
                origin.append(i)
    return "".join(out), origin


def _rx(*parts):
    return [re.compile(p) for p in parts]


# Eligibility facets. Each is two opposed values; a record is excluded only
# when the question states one value and the record plainly states the
# other. A record stating neither is kept and reported as unstated, because
# dropping it would hide a precedent on the strength of missing wording.
#
# The first list of each pair is matched first and its spans blanked
# before the second is tried, so a negated form - "not previously
# treated", "nicht vorbehandelt", "non préalablement traité" - is read as
# what it means rather than as the phrase it contains.
FACETS = {
    "line": {
        "values": ("first line", "after prior therapy"),
        "first": _rx(
            r"\b(?:previously\s+)?untreated\b", r"\btreatment[-\s]?naive",
            r"\bnewly\s+diagnosed", r"\bneu\s+diagnostiziert",
            r"\bnouvellement\s+diagnostique", r"\berstdiagnose",
            r"\btherapy[-\s]?naive", r"\b(?:first|1st)[-\s]?line\b",
            r"\binitial\s+(?:endocrine[-\s]?(?:based\s+)?|hormonal\s+|"
            r"systemic\s+)?(?:therapy|treatment)",
            r"\b(?:no|without)\s+(?:prior|previous)\b",
            r"\bnot\s+(?:been\s+)?previously\s+treated",
            r"\bnot\s+(?:had|received)\s+(?:any\s+)?(?:prior|previous)",
            r"\bnoch\s+keine\s+(?:initiale\s+)?(?:endokrine\s+)?"
            r"(?:therapie|behandlung)",
            r"\b(?:keine|ohne)\s+(?:vorherige|vorangegangene)",
            r"\bnicht\s+vorbehandelt", r"\bunbehandelt", r"\btherapienaiv",
            r"\berstlinie", r"\berste[nr]?\s+linie", r"\binitiale[nr]?\s+endokrine",
            r"\bnon\s+(?:prealablement|anterieurement)\s+trait",
            r"\bn['’]ayant\s+(?:pas|jamais)\s+recu",
            r"\bsans\s+traitement\s+(?:anterieur|prealable)",
            r"\b(?:1(?:re|ere|e)|premiere)\s+ligne\b",
            r"\bnaifs?\s+de\s+traitement", r"\btraitement\s+initial",
            # G-BA's non-oncology wording: "die bislang noch keine
            # krankheitsmodifizierende Therapie erhalten haben" (D-327).
            r"\b(?:bislang|bisher)\s+(?:noch\s+)?keine\b",
            r"\bnoch\s+keine\s+(?:[\w-]+\s+){0,3}(?:therapie|behandlung)"),
        "second": _rx(
            r"\bafter\s+(?:prior\s+|previous\s+)?(?:endocri|hormon|chemo|"
            r"systemic)",
            r"\bafter\s+(?:at\s+least\s+)?(?:one|two|three|\d+)\s+(?:or\s+more\s+)?"
            r"(?:prior\s+|previous\s+)?(?:lines?|therap|treatment|regimen)",
            r"\bafter\s+(?:prior|previous)\s+(?:therap|treatment)",
            r"\bpreviously\s+treated", r"\bpre[-\s]?treated",
            r"\b(?:second|third|2nd|3rd|later|subsequent)[-\s]?lines?\b",
            r"\b(?:relapsed|refractory)\b",
            r"\bprogress(?:ed|ion)\s+(?:on|after|following|during)\b",
            r"\bfollowing\s+(?:prior\s+|previous\s+)?(?:endocri|therap|"
            r"treatment|chemo)",
            r"\bwho\s+have\s+(?:had|received)\s+(?:prior|previous|at\s+least)",
            r"\b(?:mit|nach)\s+(?:vorangegangener|vorheriger)",
            r"\bnach\s+(?:mindestens|endokriner|vorbehandlung)",
            r"\bvorbehandelt", r"\bvortherapie", r"\bweitere\s+endokrine",
            r"\bzweitlinie", r"\b(?:zweite|dritte)[nr]?\s+linie",
            r"\bprogression\s+nach", r"\brezidiviert", r"\brefraktar",
            r"\bbereits\s+(?:eine?\s+)?\w*\s*(?:therapie|behandlung)",
            r"\b(?:deja|prealablement|anterieurement)\s+trait",
            r"\bapres\s+(?:un|une|au\s+moins|progression|echec|"
            r"(?:un\s+)?traitement|hormonotherapie)",
            r"\b(?:2(?:e|eme)|deuxieme|troisieme|3(?:e|eme))\s+ligne",
            r"\bligne\s+ulterieure", r"\ben\s+rechute", r"\brefractaire",
            r"\bayant\s+(?:deja\s+)?recu\s+(?:un|une|au\s+moins)",
            # "trotz Behandlung mit einer krankheitsmodifizierenden
            # Therapie", "unzureichend angesprochen", and their English
            # and French forms: disease that prior treatment did not
            # control, which is how immunology and neurology state a line.
            r"\btrotz\s+(?:[\w-]+\s+){0,6}?(?:behandlung|therapie|"
            r"kombinationstherapie|corticosteroid|kortikosteroid)",
            r"\bunzureichend\w*\s+(?:[\w-]+\s+){0,8}?(?:angesprochen|"
            r"ansprech|kontrolliert)",
            r"\bnicht\s+mehr\s+(?:darauf\s+)?ansprech",
            r"\bdespite\s+(?:[\w-]+\s+){0,5}?(?:therapy|treatment|"
            r"corticosteroids?)",
            r"\b(?:responded\s+inadequately|inadequate(?:ly)?\s+respon|"
            r"inadequately\s+controlled|lost\s+response)",
            r"\bmalgre\s+(?:[\w-]+\s+){0,4}?traitement",
            r"\breponse\s+insuffisante", r"\binsuffisamment\s+control"),
    },
    "setting": {
        "values": ("advanced or metastatic", "early or adjuvant"),
        "first": _rx(
            r"\badvanced\b", r"\bmetasta", r"\bunresectable", r"\binoperab",
            r"\bnon[-\s]resect", r"\bstage\s+iv\b", r"\bfortgeschritten",
            r"\bnicht\s+resezierbar", r"\bavance", r"\bnon\s+resecable"),
        "second": _rx(
            r"\bearly[-\s](?:stage\b|breast\s+cancer|disease\b|\w+\s+cancer)",
            r"\b(?:neo)?adjuvant", r"\bperi[-\s]?operati",
            r"\bafter\s+(?:complete\s+)?(?:surgical\s+)?resection",
            r"\bfruhstadium", r"\bfruhen\s+stadium",
            r"\bnach\s+(?:vollstandiger\s+)?resektion",
            r"\bstade\s+precoce", r"\bprecoce"),
    },
    "menopause": {
        "values": ("pre- or perimenopausal", "postmenopausal"),
        "first": _rx(
            r"\b(?:pra|pre|peri)[-/\s]*(?:(?:/|or|oder|ou)\s*)?"
            r"(?:peri[-\s]?)?menopaus",
            r"\bnon\s+menopausee"),
        "second": _rx(r"\bpost[-\s]?menopaus", r"\bmenopausee"),
        "both": _rx(r"\b(?:pre|pra|peri)[-/\s]*,?\s*(?:peri[-/\s]*,?\s*)?"
                    r"(?:or|oder|ou|and|und|et)\s+post[-\s]?menopaus",
                    r"\bregardless\s+of\s+menopaus",
                    r"\bunabhangig\s+vom\s+menopausenstatus",
                    r"\bquel\s+que\s+soit\s+(?:le\s+)?statut\s+menopaus"),
    },
}


def facet_value(text, facet):
    """The value a text states for one facet: one of its two values,
    'both', or None when it says nothing about it."""
    spec = FACETS[facet]
    folded = _fold(text)
    if any(p.search(folded) for p in spec.get("both", ())):
        return "both"
    spans = [m.span() for p in spec["first"] for m in p.finditer(folded)]
    rest = list(folded)
    for start, end in spans:
        rest[start:end] = " " * (end - start)
    second = any(p.search("".join(rest)) for p in spec["second"])
    first_value, second_value = spec["values"]
    if spans and second:
        return "both"
    if spans:
        return first_value
    if second:
        return second_value
    return None


def facets_of(text):
    """Every facet a text states, as {facet: value}."""
    out = {}
    for facet in FACETS:
        value = facet_value(text, facet)
        if value:
            out[facet] = value
    return out


def eligible(frame, texts, wanted, agency, id_col="appraisal_id"):
    """Rows whose population does not contradict the question.

    Judged row by row, so a G-BA decision with one first-line subgroup and
    one previously treated subgroup keeps the first and loses the second
    rather than being kept or dropped whole - which is what let D-518's
    second population and its comparators into a first-line answer.

    Returns (kept frame, removed records, unstated records)."""
    if frame is None or frame.empty or not wanted:
        return frame, [], []
    asked = {f: v for f, v in wanted.items() if v and v != "both"}
    if not asked:
        return frame, [], []
    keep, removed, unstated = [], [], []
    for index, text in zip(frame.index, texts):
        if isinstance(text, (tuple, list)):
            # The first text is the row's own population; the rest are
            # read only for a facet it leaves unstated. Reading them all
            # together would let an appraisal-level indication covering
            # both lines outvote a subgroup that states one.
            primary, *rest = text
            stated = facets_of(primary)
            for fallback in rest:
                for f, v in facets_of(fallback).items():
                    stated.setdefault(f, v)
            text = primary
        else:
            stated = facets_of(text)
        clash = [(f, stated[f]) for f in asked
                 if stated.get(f) not in (None, "both", asked[f])]
        aid = str(frame.at[index, id_col]) if id_col in frame.columns else ""
        if clash:
            removed.append({"agency": agency, "id": aid,
                            "why": "; ".join(f"{f}: {v}" for f, v in clash),
                            "text": " ".join(str(text).split())[:240]})
            continue
        # Only an unstated line of therapy leaves eligibility in doubt.
        # An indication that does not repeat "advanced" is almost always
        # still the advanced setting, and treating every such record as
        # doubtful emptied the oncology divergence tables.
        missing = [f for f in asked if f not in stated and f == "line"]
        if missing:
            unstated.append({"agency": agency, "id": aid,
                             "facets": missing})
        keep.append(index)
    return frame.loc[keep], removed, unstated


# The role a comparator played, from what the extraction recorded about
# where it was read. Roles the data cannot support - manufacturer-submitted,
# indirect-comparison - are not guessed: anything unrecorded is
# Unclassified rather than a confident label.
ROLE_FOR_BASIS = {
    "designated (zVT)": "Agency-designated",
    "agency (CCP)": "Agency-designated",
    "agency conclusion (ASMR)": "Agency-designated",
    "scope": "Agency-designated (scope)",
    "committee": "Agency-designated (committee)",
    "clinical": "Clinical trial comparator",
    "clinical (trial section)": "Clinical trial comparator",
    "trial": "Clinical trial comparator",
    "economic": "Economic model comparator",
}
CONDITIONAL = re.compile(
    r"\bggf\b|\bgegebenenfalls\b|\bwenn\b|\bfalls\b|\bsofern\b|"
    r"\bif\b[^.]{0,60}\b(?:unsuitable|not\s+suitable|contraindicated|"
    r"cannot|not\s+tolerated)|\ble\s+cas\s+echeant\b|\bsi\s+\w+\s+"
    r"(?:contre[-\s]indique|non\s+adapte)")


def comparator_role(basis, text=""):
    """A reader-facing role for one comparator row."""
    role = ROLE_FOR_BASIS.get(str(basis or "").strip(), "Unclassified")
    if CONDITIONAL.search(_fold(text)):
        role += " (includes a conditional option)"
    return role


def evidence_notice():
    """The verification notice shown under results and in exports. The
    organisation name is read from the running app's ORG_NAME, so one line
    there changes it everywhere."""
    import sys
    org = getattr(sys.modules.get("__main__"), "ORG_NAME", "") \
        or "This platform"
    return (f"Evidence verification notice: {org} supports preliminary HTA "
            "precedent research and evidence identification. Extracted "
            "information may contain omissions, classification errors or "
            "incomplete contextual information. Users should verify "
            "findings against the linked original agency documents before "
            "incorporating them into formal analyses or client "
            "deliverables.")


# Replacements stated on NICE's own guidance pages where the workbook's
# status column is blank, which it is for most appraisals. Each entry
# carries the page's sentence. nice_status.json, when present, adds more
# in the same shape: {"TA493": {"by": "TA616", "text": "...", "url": ...}}.
NICE_STATUS_FILE = "nice_status.json"
NICE_PAGE_STATUS = {
    "TA493": ("TA616", "This guidance has been updated and replaced by NICE "
                       "technology appraisal guidance 616.",
              "https://www.nice.org.uk/guidance/ta493"),
}


def _page_status():
    found = dict(NICE_PAGE_STATUS)
    try:
        with open(NICE_STATUS_FILE, encoding="utf-8") as handle:
            for aid, entry in (json.load(handle) or {}).items():
                by = str((entry or {}).get("by") or "").strip().upper()
                if re.fullmatch(r"TA\d+", by):
                    found[str(aid).strip().upper()] = (
                        by, str(entry.get("text") or ""),
                        str(entry.get("url") or ""))
    except (OSError, ValueError, AttributeError):
        pass
    return found


def superseded(nice):
    """{appraisal id: (replacing id, NICE's own status wording)} for
    appraisals the workbook records as replaced.

    Only the stated status is used. Inferring replacement from a later
    appraisal of the same drug paired squamous with non-squamous lung
    cancer and HER2-positive with HER2-low breast cancer, so the inference
    was dropped: a superseded flag is only shown where NICE says so."""
    out = {}
    if nice is None or nice.empty or \
            "current_guidance_status" not in nice.columns:
        return out
    ids = nice["appraisal_id"].astype(str).str.strip().str.upper()
    status = nice["current_guidance_status"].fillna("").astype(str)
    for aid, text in zip(ids, status):
        found = re.search(r"replaced\s+by\s+(TA\s?\d+)", text, re.I)
        if not found:
            continue
        by = re.sub(r"\s+", "", found.group(1)).upper()
        by = "TA" + str(int(by[2:])) if by[2:].isdigit() else by
        if by.replace("TA", "").lstrip("0") != aid.replace("TA", "").lstrip("0"):
            out[aid] = (by, " ".join(text.split()))
    present = set(ids)
    for aid, (by, said, _url) in _page_status().items():
        if aid in present and aid not in out and by != aid:
            out[aid] = (by, said or f"Replaced by {by}.")
    return out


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
    wanted = {inn_key(m) for m in molecules} - {""}
    keys = _keys_of(frame)
    if keys is not None and wanted:
        return frame[keys.map(lambda s: bool(set(s or ()) & wanted))]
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


# A committee sentence that names a drug only to rule it out. TA496's
# store held "palbociclib is not a comparator for this appraisal because it
# is not established clinical practice in the NHS" as a palbociclib
# comparator, the opposite of what the committee decided.
RULED_OUT = (r"[^.;]{0,90}?\b(?:(?:is|was|were|are)\s+not\s+(?:a|an|the)?\s*"
             r"(?:relevant\s+|appropriate\s+|suitable\s+)?comparators?|"
             r"not\s+(?:considered|included|accepted)\s+(?:as\s+)?(?:a\s+)?"
             r"(?:relevant\s+)?comparators?|(?:was|were)\s+excluded|"
             r"not\s+established\s+(?:clinical\s+)?practice|"
             r"not\s+(?:routinely\s+)?used\s+in\s+(?:the\s+)?nhs)")

# The committee stating its own comparator.
COMMITTEE_CHOICE = re.compile(
    r"\bcommittee\s+(?:concluded|agreed|accepted|considered|was\s+"
    r"satisfied)[^.]{0,160}\bcomparators?\b|\b(?:is|are|was|were)\s+the\s+"
    r"(?:most\s+)?(?:appropriate\s+|relevant\s+|main\s+)?comparators?\b",
    re.I)

# The trial's control arm, not the committee's chosen comparator.
TRIAL_ARM = re.compile(
    r"\b(?:it|the\s+trial|the\s+study|[A-Z][A-Za-z]*-?\d+)\s+compared\b|"
    r"\bcontrol\s+arm\b|\bplacebo\b", re.I)

# A partner drug in a regimen: an INN ending, or placebo.
_PARTNER = re.compile(
    r"(?:mab|nib|ciclib|lisib|parib|zomib|limus|platin|taxel|rubicin|"
    r"trexed|trexate|trozole|mestane|xifen|xifene|strant|relin|lutamide|"
    r"terone|tecan|"
    r"cycline|mycin|tabine|fosfamide|cept)$")
_JOIN = (r"(?:plus|with|\+|in\s+combination\s+with|combined\s+with|"
         r"together\s+with)")


def _regimen(comparator, quote, drug_key=None):
    """The whole regimen when the quote shows the comparator was given with
    another drug: "placebo plus letrozole" rather than "placebo", which
    discarded the letrozole the control arm actually received."""
    name = str(comparator or "").strip()
    text = str(quote or "").lower()
    if not name or not text or "+" in name:
        return name
    c = re.escape(name.lower())
    for pattern in (rf"\b{c}\s+{_JOIN}\s+(?:an?\s+|the\s+)?([a-z][a-z-]+)",
                    rf"\b([a-z][a-z-]+)\s+{_JOIN}\s+{c}\b"):
        for found in re.finditer(pattern, text):
            partner = found.group(1)
            if partner == name.lower() or (drug_key and partner == drug_key):
                continue
            if partner == "placebo" or _PARTNER.search(partner):
                return f"{name} + {partner}"
    return name


# HAS states its own comparators in the avis section "comparateurs
# cliniquement pertinents" (CCP), the French equivalent of the G-BA's zVT,
# and ends it with a conclusion sentence listing them. The endpoint
# extraction reads the trial sections instead, so the CCP list - where
# palbociclib with letrozole is named - was never read at all.
CCP_LIST = re.compile(
    r"comparateurs?\s+cliniquement\s+pertinents?\s+(?:de\s+[^()]{0,40}?"
    r"(?:\([^)]{0,40}\)\s*)?)?(?:sont|est)\s*:?\s*(.{0,600}?)"
    r"(?:\.\s|\.$|$)")
CCP_NONE = re.compile(r"(?:pas|aucun)\s+(?:de\s+)?comparateurs?\s+"
                      r"cliniquement\s+pertinents?")
CCP_RULED = re.compile(
    r"([^.;]{0,160}?)\s+(?:n.?est|ne\s+sont)\s+pas\s+(?:un|une|des|de)?\s*"
    r"comparateurs?\s+cliniquement\s+pertinents?")
CCP_JOIN = re.compile(
    r"\bassocian\w*|\ben\s+association\b|\bassocie\w*\b|\+|\bplus\b|"
    r"\bbitherapie\b|\btritherapie\b")
AI_CLASS = re.compile(r"inhibiteurs?\s+de\s+l.?aromatase|aromatase\s+inhib")


def _split_outside(text, separators):
    """Split on separators that are not inside parentheses, so "(letrozole
    ou anastrozole)" stays one alternative."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            hit = separators.match(text, i)
            if hit:
                parts.append(text[start:i])
                start = i = hit.end()
                continue
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _fr_drugs(text):
    """INN-like drug names in folded French text, in order of appearance,
    plus the aromatase-inhibitor class when it is named as a class."""
    folded = _fold(text)
    found = []
    for word in re.findall(r"[a-z]{6,}", folded):
        if _PARTNER.search(word) and word not in found:
            found.append(word)
    if AI_CLASS.search(folded):
        found.append("aromatase inhibitor")
    return found


def _fr_display(word):
    """The English INN for a folded French name: tamoxifene -> Tamoxifen."""
    if word.endswith("xifene"):
        word = word[:-1]
    return word.capitalize()


def _ccp_names(fragment):
    """Comparators in one CCP clause: alternatives split on "ou", commas,
    semicolons and a list's "et"; drugs joined by an association word kept
    as one regimen.

    HAS often writes the whole list in brackets after "ceux cités dans le
    tableau (...)". The brackets are unwrapped when nothing outside them
    names a drug, or the three options fuse into one regimen."""
    text = _fold(fragment).strip()
    wrapped = re.match(r"^([^()]*)\((.*)\)[\s.]*$", text)
    if wrapped and not _fr_drugs(wrapped.group(1)):
        text = wrapped.group(2)
    out = []
    separators = re.compile(r"\s+ou\s+|\s*[,;]\s*|\s+et/ou\s+")
    for part in _split_outside(text, separators):
        # "et" lists alternatives unless an association word makes the
        # part a regimen: "bithérapie associant palbociclib et letrozole".
        pieces = [part] if CCP_JOIN.search(part) else \
            _split_outside(part, re.compile(r"\s+et\s+"))
        for piece in pieces:
            drugs = _fr_drugs(piece)
            if len(drugs) > 1 and CCP_JOIN.search(piece):
                name = " + ".join(sorted(_fr_display(d) for d in drugs))
                if name not in out:
                    out.append(name)
                continue
            for d in drugs:
                if _fr_display(d) not in out:
                    out.append(_fr_display(d))
    return out


def has_ccp(index, appraisal_id):
    """HAS's own comparators for one appraisal, read from the verified pages
    of its avis: (comparators, ruled_out), each a list of dicts with the
    name, page, link and the sentence it was read from.

    Only pages that carry their own document's link are read, so every
    comparator found here can be cited to the page it was stated on."""
    named, ruled = [], []
    for entry in index.get(str(appraisal_id), []):
        if len(entry) > 4 and not entry[4]:
            continue
        page, url, text = entry[0], entry[2], entry[3] if len(entry) > 3 else ""
        if doc_kind(url) in WRONG_KIND:
            continue
        folded, origin = _fold_with_map(text)

        def said(match):
            # The page's own words, accents and capitals kept, for the
            # quotation shown to a reader; matching ran on folded text.
            start, end = origin[match.start()], origin[match.end() - 1] + 1
            return " ".join(text[start:end].split())

        for match in CCP_RULED.finditer(folded):
            for name in _ccp_names(match.group(1)):
                ruled.append({"comparator": name, "page": page, "url": url,
                              "passage": said(match)})
        if CCP_NONE.search(folded):
            continue
        for match in CCP_LIST.finditer(folded):
            for name in _ccp_names(match.group(1)):
                if any(name == r["comparator"] for r in ruled):
                    continue
                named.append({"comparator": name, "page": page, "url": url,
                              "passage": said(match)})
    seen, unique = set(), []
    for item in named:
        if item["comparator"] not in seen:
            seen.add(item["comparator"])
            unique.append(item)
    return unique, ruled


def _nice_pairs(rows, extracted, drug_key=None, ruled=None):
    """(text, id, url, detail) per mention, so the panel counts how often an
    appraisal's committee actually named a comparator rather than counting
    the one placeholder string it files under.

    A comparator the committee ruled out is not a comparator: it is left
    out and reported in `ruled` instead. The store's ruled_out count was
    never read here, so every rejected option was shown as a precedent."""
    pairs, covered = [], 0
    for aid, url in zip(rows["appraisal_id"].astype(str),
                        rows.get("url", pd.Series("", index=rows.index))):
        key = str(aid).strip().upper()
        found = extracted.get(key) or []
        if not found:
            continue
        covered += 1
        for item in found:
            name = str(item.get("comparator", "") or "").strip()
            quote = str(item.get("quote", "") or "")
            mentions = int(item.get("mentions") or 0)
            denied = int(item.get("ruled_out") or 0)
            said_no = bool(name) and re.search(
                rf"\b{re.escape(name.lower())}\b{RULED_OUT}", quote.lower())
            if (mentions and denied >= mentions) or said_no:
                if ruled is not None:
                    ruled.append({"id": key, "comparator": name,
                                  "section": item.get("section", ""),
                                  "quote": quote})
                continue
            item = dict(item)
            item["comparator"] = _regimen(name, quote, drug_key)
            if str(item.get("basis", "")).lower() in ("", "unclear"):
                if COMMITTEE_CHOICE.search(quote):
                    item["basis"] = "committee"
                elif TRIAL_ARM.search(quote):
                    item["basis"] = "trial"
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


def _keys_of(frame):
    """Each row's molecule keys, built here when a frame predates them."""
    if "molecule_keys" in frame.columns:
        return frame["molecule_keys"]
    if "generic_name" in frame.columns:
        return frame["generic_name"].map(molecule_keys)
    return None


def drug_key(drug):
    """inn_key of the first molecule a search names, read from the text as
    typed: brackets are dropped inside inn_key, so "Abiraterone
    (originator)" is abiraterone, not "abiraterone originator"."""
    text = BOILER.sub("", str(value_or(drug))).strip()
    text = re.sub(r"\s*….*$", "", text)
    return inn_key(COMBO.split(text)[0]) if text else ""


def _by_molecule(frame, key):
    """Rows naming this molecule anywhere in the product, compared on
    inn_key so Cladribine tablets (NICE), Cladribin (G-BA) and cladribine
    (HAS) are one molecule. `key` is the search as typed or its molecule()."""
    want = drug_key(key)
    keys = _keys_of(frame)
    if want and keys is not None:
        return frame[keys.map(lambda s: want in (s or ()))]
    key = molecule(key)
    if "molecule_set" in frame.columns:
        return frame[frame.molecule_set.map(lambda s: key in (s or set()))]
    return frame[frame.molecule == key]


def simulate(data, comparators, drug=None, indication=None, atc=None,
             top=10, population=None, include_historical=False):
    nice, gba, has = data["nice"], data["gba"], data["has"]
    has_pages = data.get("has_pages") or {}
    comparators = merged_has_comparators(comparators, has)
    key = molecule(drug) if drug else None
    report = {"query": {"drug": drug, "indication": indication, "atc": atc,
                        "population": population},
              "mode": "precedent" if key else "analogue"}

    g_rows = _by_molecule(gba, drug) if key else gba.iloc[0:0]
    # Rows are only ever taken from this view of NICE, so the lock holds in
    # every mode: molecule, drug class and analogue.
    nice_view = nice.iloc[0:0] if NICE_LOCKED else nice
    n_rows = _by_molecule(nice_view, drug) if key else nice_view.iloc[0:0]
    h_rows = _by_molecule(has, drug) if key else has.iloc[0:0]

    if drug and g_rows.empty and n_rows.empty and h_rows.empty:
        # A protocol states its intervention as a list of drug classes, not
        # as one molecule. Resolved through NICE's mechanism vocabulary,
        # which is populated on every row, then matched across all three.
        labels = classes_in(data, drug)
        in_class = molecules_in_classes(data, labels)
        if in_class:
            g_rows = _by_class(gba, in_class)
            n_rows = _by_class(nice_view, in_class)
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

    # Eligibility: line of therapy, disease setting and menopausal status,
    # read from the question and from each record's own population. The
    # disease narrowing above cannot do this - line words appear in every
    # indication of a molecule, so they never separate one from another -
    # and without it a first-line question returned previously treated
    # populations, whose comparators then went into the divergence count.
    asked_text = " ".join(str(x) for x in (population, indication)
                          if x and str(x).strip())
    wanted = facets_of(asked_text) if asked_text else {}
    if wanted and (len(g_rows) or len(n_rows) or len(h_rows)):
        def col(frame, name):
            if name in frame.columns:
                return frame[name].fillna("").astype(str)
            return pd.Series([""] * len(frame), index=frame.index)
        g_texts = list(zip(col(g_rows, "patient_subgroup"),
                           col(g_rows, "appraised_indication")))
        n_texts = list(col(n_rows, "indication"))
        h_texts = list(col(h_rows, "indication") + " "
                       + col(h_rows, "source_title"))
        g_rows, g_out, g_un = eligible(g_rows, g_texts, wanted, "G-BA")
        n_rows, n_out, n_un = eligible(n_rows, n_texts, wanted, "NICE")
        h_rows, h_out, h_un = eligible(h_rows, h_texts, wanted, "HAS")
        report["eligibility"] = {
            "asked": wanted,
            "removed": g_out + n_out + h_out,
            "unstated": g_un + n_un + h_un}

    # Superseded NICE guidance is left out unless historical decisions are
    # asked for: TA593 was the Cancer Drugs Fund recommendation that TA687
    # replaced, and a precedent set that keeps both counts one decision
    # twice, once in a form NICE no longer applies.
    if not include_historical and len(n_rows):
        replaced = superseded(data["nice"])
        gone = [i for i, aid in zip(n_rows.index,
                                    n_rows["appraisal_id"].astype(str))
                if aid.strip().upper() in replaced]
        if gone:
            elig = report.setdefault("eligibility",
                                     {"asked": {}, "removed": [],
                                      "unstated": []})
            for i in gone:
                aid = str(n_rows.at[i, "appraisal_id"]).strip().upper()
                by, said = replaced[aid]
                elig["removed"].append({
                    "agency": "NICE", "id": aid,
                    "why": f"superseded by {by}", "text": said})
            n_rows = n_rows.drop(index=gone)
            kept = {e["id"] for e in elig["removed"]}
            elig["unstated"] = [u for u in elig.get("unstated", [])
                                if not (u["agency"] == "NICE"
                                        and u["id"] in kept)]

    if key and g_rows.empty and n_rows.empty and h_rows.empty:
        report["mode"] = "analogue"

    if report["mode"] == "analogue":
        cls = {atc_class(c) for c in atc_codes(atc)} if atc else set()
        if not cls and key:
            seed = pd.concat([_by_molecule(gba, drug),
                              _by_molecule(has, drug)])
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
            if n_rows.empty and not NICE_LOCKED:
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
    report["nice_locked"] = NICE_LOCKED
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
        trace_rows(report["population"], pages, field="subgroup")
        trace_rows(report["comparator_gba"], pages)
        report["outcomes_gba"] = gap_profile(g_rows)
        report["verdicts_gba"] = dict(
            Counter(g_rows.benefit_extent.dropna().astype(str)).most_common())

    if len(n_rows):
        extracted = data.get("nice_extracted") or {}
        ruled = []
        pairs, covered = _nice_pairs(n_rows, extracted, key, ruled)
        if ruled:
            report["nice_ruled_out"] = ruled
        if pairs:
            report["comparator_nice"] = tally(pairs, drug, top)
            trace_rows(report["comparator_nice"])
            report["nice_source"] = {
                "from": "committee discussion",
                "covered": covered, "of": int(len(n_rows))}
        else:
            report["comparator_nice"] = tally(
                with_source(n_rows, "comparator", "url"), drug, top)
            trace_rows(report["comparator_nice"])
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
        has_ruled = []
        for aid in h_rows.appraisal_id.dropna().astype(str):
            norm = re.sub(r"[^A-Za-z0-9]+", "", aid).upper()
            link = docs.get(aid) or urls.get(aid, "")
            # HAS's own list first, from the CCP section of the avis, so
            # where it and the trial section name the same drug the row
            # carries the committee's basis and its page, not the trial's.
            ccp, ruled_here = has_ccp(has_pages, aid) if has_pages \
                else ([], [])
            for item in ruled_here:
                has_ruled.append(dict(item, id=aid))
            ruled_keys = {comparator_key(r["comparator"]) for r in ruled_here}
            for item in ccp:
                pairs.append((item["comparator"], aid, link,
                              {"passage": item["passage"],
                               "basis": "agency (CCP)",
                               "page": item["page"], "url":
                               f"{item['url']}#page={item['page']}",
                               "match": 1.0}))
            for comp, n in comparators.get(norm, {}).items():
                if comparator_key(comp) in ruled_keys:
                    continue
                detail = {"passage": (QUOTES.get(norm) or {}).get(comp, ""),
                          "basis": (BASIS.get(norm) or {}).get(comp, ""),
                          "match": float(n)}
                # Cite the page of the avis where the comparator is stated,
                # the way a G-BA row cites the resolution. Without the
                # index this is a no-op and HAS behaves as before; with it,
                # the most accurate arm stops being the one that cannot
                # show a reader where to look.
                located = locate_page(has_pages, aid, comp, prefer=link,
                                      exclude=WRONG_KIND) \
                    if has_pages else None
                if located:
                    # The page and the quote come from the same document,
                    # always. The extraction's own quote was shown first
                    # before, and it could come from a different file of
                    # the same appraisal than the page being cited.
                    detail["page"] = located.get("page")
                    detail["url"] = located.get("url")
                    detail["passage"] = (located.get("passage", "")
                                         or detail["passage"])
                elif detail["passage"]:
                    detail["passage"] = ("[Not located in the linked "
                                         "document] " + detail["passage"])
                for _ in range(n):
                    pairs.append((comp, aid, link, detail))
        # Three different reasons produce an empty HAS table and they need
        # different answers: the endpoint file absent, the file present but
        # not covering these appraisals, or no comparator named in them.
        ids = {re.sub(r"[^A-Za-z0-9]+", "", str(x)).upper()
               for x in h_rows["appraisal_id"].dropna().astype(str)}
        if has_ruled:
            report["has_ruled_out"] = has_ruled
        report["has_source"] = {
            "file": bool(comparators),
            "records": int(len(h_rows)),
            "covered": int(len(ids & set(comparators or {})))}
        if pairs:
            report["comparator_has"] = tally(pairs, drug, top)
            trace_rows(report["comparator_has"], has_pages)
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
