import re
import unicodedata
from collections import Counter, defaultdict

import pandas as pd

import pico_simulator as sim

AGENCIES = ["G-BA", "HAS", "NICE"]
FIELD_FOR = {"G-BA": "comparator_gba", "HAS": "comparator_has",
             "NICE": "comparator_nice"}

INN_SUFFIX = re.compile(
    r"(?:mab|nib|tinib|ciclib|lisib|parib|zomib|limus|platin|taxel|rubicin|"
    r"cycline|mycin|micin|cillin|statin|sartan|prazole|tidine|triptan|"
    r"gliptin|glitazone|fluracil|cytabine|tabine|mustine|fosfamide|"
    r"tecan|poside|binblastine|relbine|orelbine|ximab|zumab|cept)$")

CONCEPTS = [
    ("Best supportive care",
     r"best supportive care|bestm[oö]gliche unterst|supportive therapie|"
     r"soins de support|meilleurs soins|bsc\b"),
    ("Watchful waiting",
     r"beobachtendes abwarten|watchful waiting|abwartendes|surveillance"),
    ("Physician's choice",
     r"[äa]rztlicher ma[sß]gabe|patientenindividu|individualisiert|"
     r"individuell|choix de l.investigateur|investigator.s choice|"
     r"physician.s choice|treatment of physician"),
    ("Placebo", r"\bplacebo\b"),
    ("No comparator named",
     r"^see nice guidance|committee discussion|nicht benannt|non renseign"),
]

NOISE = {"therapie", "behandlung", "patienten", "kombination", "monotherapie",
         "chemotherapie", "chemotherapy", "chimiotherapie", "systemische",
         "treatment", "traitement", "arzneimittel"}

# Ordinary words the INN endings above would otherwise read as drug names.
# "platin" is here because a comparator saying platinum-based chemotherapy
# names a class, not a molecule, and must not become a drug row.
NOT_A_DRUG = {"accept", "except", "concept", "intercept", "accepted",
              "excepted", "accepting", "excepting", "conception",
              "perception", "interception", "platin", "platinum",
              "describe", "prescribe", "prescribed", "subscribe",
              "receptor", "recept"}


def fold(text):
    body = unicodedata.normalize("NFKD", str(text or "").lower())
    body = "".join(c for c in body if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", " ", body)


def stem(word):
    for suffix in ("e", "um", "a"):
        if word.endswith(suffix) and len(word) - len(suffix) > 5:
            return word[:-len(suffix)]
    return word


def vocabulary(data):
    """Drug names the corpus already knows, widened by INN word endings so
    a comparator naming a drug no appraisal is *about* is still recognised."""
    known = set()
    for key in ("gba", "nice", "has"):
        frame = data.get(key)
        if frame is None or "generic_name" not in frame:
            continue
        for value in frame["generic_name"].dropna().astype(str):
            for part in re.split(r"[,;/+]| and | with | plus ", value):
                word = fold(sim.molecule(part)).strip()
                if len(word) > 5 and " " not in word:
                    known.add(stem(word))
    return known


def drugs_in(text, known):
    found = set()
    for word in fold(text).split():
        if len(word) < 6 or word in NOISE or word in NOT_A_DRUG:
            continue
        root = stem(word)
        if root in NOT_A_DRUG:
            continue
        if root in known or INN_SUFFIX.search(word):
            found.add(root)
    return found


def concept_of(text):
    body = fold(text)
    for name, pattern in CONCEPTS:
        if re.search(pattern, body):
            return name
    return None


def labels_for(text, known):
    """What a comparator *is*, in units that compare across agencies: one
    entry per drug named, or the concept it describes. A regimen is split
    rather than kept whole, because two agencies rarely write the same
    combination the same way and a whole-regimen row can never align."""
    drugs = drugs_in(text, known)
    if drugs:
        return [(d.title(), "drug") for d in sorted(drugs)]
    concept = concept_of(text)
    if concept and concept != "No comparator named":
        return [(concept, "concept")]
    return []


def build(report, data, min_rows=1):
    """A row per comparator, a column per agency, counting the appraisals
    in the current result set that demanded it."""
    known = vocabulary(data)
    rows = defaultdict(lambda: {"kind": "", "counts": Counter(),
                                "examples": {}, "sources": {}})
    # An agency that recorded no real comparator for this result set cannot
    # be said to disagree with one that did. Counted separately so a gap in
    # the record is never displayed as divergence.
    usable = Counter()
    seen_any = Counter()
    unrecorded = Counter()
    for agency in AGENCIES:
        for entry in report.get(FIELD_FOR[agency]) or []:
            if entry.get("self"):
                continue
            text = entry.get("comparator", "")
            seen_any[agency] += entry.get("n", 1)
            if concept_of(text) == "No comparator named":
                unrecorded[agency] += entry.get("n", 1)
            else:
                usable[agency] += entry.get("n", 1)
            for label, kind in labels_for(text, known):
                slot = rows[label]
                slot["kind"] = kind
                slot["counts"][agency] += entry.get("n", 1)
                slot["examples"].setdefault(agency, text)
                first = next((s for s in entry.get("sources") or []
                              if s.get("url")), None)
                if first and agency not in slot["sources"]:
                    slot["sources"][agency] = first
    if not rows:
        return pd.DataFrame(), {}

    present = [a for a in AGENCIES if seen_any.get(a)]
    informative = [a for a in present if usable.get(a)]
    silent = [a for a in present if not usable.get(a)]
    table = []
    for label, slot in rows.items():
        total = sum(slot["counts"].values())
        if total < min_rows:
            continue
        demanded = [a for a in present if slot["counts"].get(a)]
        row = {"Comparator": label, "Type": slot["kind"]}
        for agency in present:
            row[agency] = int(slot["counts"].get(agency, 0))
        row["Agencies"] = len(demanded)
        comparable = [a for a in informative if a in demanded]
        missing = [a for a in informative if a not in demanded]
        if len(informative) < 2:
            row["Divergence"] = "only one agency recorded comparators"
        elif not missing:
            row["Divergence"] = "demanded by all"
        elif comparable:
            row["Divergence"] = (f"{', '.join(comparable)} only "
                                 f"(not {', '.join(missing)})")
        else:
            row["Divergence"] = "—"
        source = next((slot["sources"][a] for a in demanded
                       if a in slot["sources"]), None)
        row["Source"] = (source or {}).get("url", "")
        row["As written"] = next((slot["examples"][a] for a in demanded
                                  if a in slot["examples"]), "")
        row["_total"] = total
        table.append(row)
    if not table:
        return pd.DataFrame(), {}

    frame = pd.DataFrame(table).sort_values(
        ["Agencies", "_total"], ascending=[False, False]).drop(
        columns=["_total"]).reset_index(drop=True)
    shared = int((frame["Divergence"] == "demanded by all").sum())
    alone = int(frame["Divergence"].str.contains(" only \\(not ").sum())
    summary = {"agencies": present, "informative": informative,
               "silent": silent, "rows": len(frame), "shared": shared,
               "only_one": alone, "comparable": len(informative) >= 2,
               "unrecorded": {a: int(unrecorded[a]) for a in present
                              if unrecorded[a]},
               "recorded": {a: int(usable[a]) for a in present if usable[a]}}
    return frame, summary
