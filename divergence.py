import re
import unicodedata
from collections import Counter, defaultdict

import pandas as pd

import pico_simulator as sim

DIVERGENCE_BUILD = "2026-12-14b"

AGENCIES = ["G-BA", "HAS", "NICE"]
FIELD_FOR = {"G-BA": "comparator_gba", "HAS": "comparator_has",
             "NICE": "comparator_nice"}

INN_SUFFIX = re.compile(
    r"(?:mab|nib|tinib|ciclib|lisib|parib|zomib|limus|platin|taxel|rubicin|"
    r"cycline|mycin|micin|cillin|statin|sartan|prazole|tidine|triptan|"
    r"gliptin|glitazone|fluracil|cytabine|tabine|mustine|fosfamide|"
    r"tecan|poside|binblastine|relbine|orelbine|ximab|zumab|cept|"
    # Endocrine therapy. Letrozole, anastrozole, exemestane and tamoxifen
    # are rarely the subject of an appraisal, so the corpus vocabulary never
    # learns them, and without these endings they were dropped from every
    # comparison - letrozole vanished from first-line breast cancer.
    r"trozol|trozole|mestan|mestane|xifen|xifene|mifen|mifene|strant|"
    r"relin|reline|lutamid|lutamide|teron|terone)$")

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
              "receptor", "recept", "association", "associations",
              "associe", "associee", "combination", "kombination"}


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


# Alternatives are separated by "or" and by list punctuation; drugs inside
# one alternative are a regimen when a combination word joins them.
ALTERNATIVES = re.compile(
    r"\s(?:oder|or|ou|and|und|et|bzw)\s|[;,/•\n]|"
    r"(?:^|\s)[−–-]\s", re.I)
COMBINED = re.compile(
    r"\+|\bplus\b|\bwith\b|\bin\s+combination\s+with\b|\bcombined\s+with\b|"
    r"\bin\s+kombination\s+mit\b|\bkombiniert\s+mit\b|\bzusammen\s+mit\b|"
    r"\b(?:en|in)\s+association\s+(?:avec|a|au)\b|"
    r"\bassocie(?:e|s|es)?\s+(?:a|au|avec)\b", re.I)


# Drug classes an agency may name instead of a molecule. NICE's TA496
# comparator is "aromatase inhibitor therapy"; the G-BA and HAS name
# letrozole and anastrozole. Without a class row the NICE side could not be
# compared at all, and agreement at class level read as divergence.
CLASSES = [
    ("Aromatase inhibitor (class)",
     re.compile(r"aromatase\s*-?\s*inhib|aromatasehemmer|aromataseinhibitor|"
                r"inhibiteurs?\s+de\s+l.?aromatase"),
     {"letrozol", "anastrozol", "exemestan"}),
]


def _flat(text):
    """Lower case, accents removed, punctuation kept for splitting."""
    body = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in body if not unicodedata.combining(c))


def _display(root):
    """The English INN for a stem: stems drop a final e so German and French
    spellings match, and these endings put it back for display."""
    tail = ("trozol", "mestan", "azol", "lutamid", "teron", "mifen")
    return (root + ("e" if root.endswith(tail) else "")).title()


def labels_for(text, known):
    """What a comparator *is*, in units that compare across agencies.

    Alternatives are split - "anastrozole or letrozole" is two comparators
    - but a combination stays one regimen, labelled by its drugs in
    alphabetical order so "exemestane + everolimus" and "everolimus plus
    exemestane" land on the same row in any language. Splitting regimens
    into drugs turned everolimus with exemestane into a standalone
    everolimus row, and merged palbociclib with letrozole into plain
    letrozole, so the regimen disappeared from the comparison."""
    labels = []
    for part in ALTERNATIVES.split(_flat(text)):
        drugs = sorted(drugs_in(part, known))
        if len(drugs) > 1 and COMBINED.search(part):
            label = " + ".join(_display(d) for d in drugs)
            if (label, "regimen") not in labels:
                labels.append((label, "regimen"))
            continue
        for d in drugs:
            if (_display(d), "drug") not in labels:
                labels.append((_display(d), "drug"))
    flat = _flat(text)
    named = set()
    for part in ALTERNATIVES.split(flat):
        named |= drugs_in(part, known)
    for label, pattern, members in CLASSES:
        if pattern.search(flat) or named & members:
            if (label, "class") not in labels:
                labels.append((label, "class"))
    if labels:
        return labels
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
    # Records whose population never states the line of therapy or setting
    # the question asked for are listed as precedents but not counted here:
    # a divergence drawn from a population that may not be eligible is the
    # error this table exists to avoid.
    eligibility = report.get("eligibility") or {}
    unsure = {(u.get("agency"), str(u.get("id")))
              for u in eligibility.get("unstated") or []}
    held = defaultdict(set)
    # Classes each agency named outright ("aromatase inhibitor therapy"),
    # so a member it did not name individually reads as covered by its
    # class rather than as a disagreement.
    class_named = defaultdict(set)
    for agency in AGENCIES:
        for entry in report.get(FIELD_FOR[agency]) or []:
            if entry.get("self"):
                continue
            ids = [str(s.get("id")) for s in entry.get("sources") or []
                   if s.get("id")]
            if ids and all((agency, i) in unsure for i in ids):
                held[agency].update(ids)
                continue
            text = entry.get("comparator", "")
            for label, pattern, _members in CLASSES:
                if pattern.search(_flat(text)):
                    class_named[agency].add(label)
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
        via = []
        if slot["kind"] == "drug":
            for cls, _pattern, members in CLASSES:
                if label in {_display(m) for m in members}:
                    via += [a for a in missing if cls in class_named[a]]
            missing = [a for a in missing if a not in via]
        note = f"; {', '.join(via)} via class" if via else ""
        if len(informative) < 2:
            row["Divergence"] = "only one agency recorded comparators"
        elif not missing:
            row["Divergence"] = ("demanded by all" if not via else
                                 f"demanded by all ({', '.join(via)} via "
                                 "class)")
        elif comparable:
            row["Divergence"] = (f"{', '.join(comparable)} only "
                                 f"(not {', '.join(missing)}){note}")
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
               "recorded": {a: int(usable[a]) for a in present if usable[a]},
               "held_back": {a: sorted(ids) for a, ids in held.items()}}
    return frame, summary
