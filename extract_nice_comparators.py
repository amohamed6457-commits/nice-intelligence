import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CANDIDATES = ["chapter_sections.json", "nice_chapters.json", "nice_chapters"]

TA = re.compile(r"\b(TA\d{1,4})\b", re.I)

SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")

DASH = dict.fromkeys(map(ord, "‐‑‒–—‧"), "-")

# What the committee is comparing the technology against. The captured group
# runs to a clause boundary, because "compared with ipilimumab alone in the
# intention-to-treat population" must not swallow the population.
PATTERNS = [
    re.compile(r"\bcompared\s+with\s+(.{3,90}?)(?=[,.;:]|\s+(?:in|for|at|"
               r"was|were|and the|which|although|because)\b)", re.I),
    re.compile(r"\bcomparison\s+with\s+(.{3,90}?)(?=[,.;:]|\s+(?:in|for|at|"
               r"was|were)\b)", re.I),
    re.compile(r"\bversus\s+(.{3,90}?)(?=[,.;:]|\s+(?:in|for|at)\b)", re.I),
    re.compile(r"\b(?:relevant|appropriate|main|only|key)\s+comparators?\s+"
               r"(?:was|were|is|are)\s+(.{3,90}?)(?=[,.;:]|\s+(?:in|for|"
               r"because|and the)\b)", re.I),
    re.compile(r"\bcomparators?\s+(?:in|within)\s+the\s+(?:final\s+)?scope\s+"
               r"(?:was|were|is|are)\s+(.{3,90}?)(?=[,.;:]|$)", re.I),
    # Subject-first wording, which the patterns above all miss because they
    # expect the therapy after the verb: "BRAF inhibitors were not relevant
    # comparators", "pembrolizumab was included in the final scope".
    re.compile(r"(.{3,90}?)\s+(?:was|were)\s+(?:not\s+)?(?:a\s+)?"
               r"(?:relevant|appropriate|the\s+only)?\s*comparators?\b", re.I),
    re.compile(r"(.{3,90}?)\s+(?:was|were)\s+(?:not\s+)?included\s+"
               r"(?:in\s+the\s+(?:final\s+)?scope|as\s+a\s+comparator)",
               re.I),
]

# A sentence can name a therapy only to rule it out. Polarity is decided per
# sentence, before any name is taken from it.
NEGATIVE = re.compile(
    r"\bnot\s+(?:be\s+)?(?:included|considered|relevant|appropriate|a\s+"
    r"(?:relevant|appropriate)\s+comparator|comparators?)\b|"
    r"\bwas\s+not\s+(?:included|a\s+comparator)\b|"
    r"\bwere\s+not\s+(?:included|relevant|appropriate|comparators?)\b|"
    r"\bno\s+longer\s+(?:a\s+)?(?:relevant\s+)?comparator|"
    r"\bexcluded\s+(?:as|from)\b|"
    r"\brejected\s+.{0,30}\bcomparator|"
    r"\blimited\s+relevance\b|"
    r"\bdid\s+not\s+include\b|"
    r"\bnot\s+a\s+relevant\b", re.I)

SCOPE = re.compile(r"\b(?:final\s+)?scope\b", re.I)

CONCEPTS = [
    ("Best supportive care", r"best supportive care|\bBSC\b"),
    ("Established clinical management", r"established clinical management"),
    ("Watchful waiting", r"watchful waiting|active monitoring"),
    ("Placebo", r"\bplacebo\b"),
    ("Chemotherapy", r"\bchemotherapy\b"),
    ("Physician's choice", r"physician'?s choice|investigator'?s choice"),
    ("No active treatment", r"no active treatment|vehicle\b"),
]

STOP_HEAD = re.compile(
    r"^(?:the|a|an|its|their|this|that|these|those|it|them|him|her|us|"
    r"both|each|either|other|others|all|any|some|such|same|above|"
    r"current|usual|standard|existing|baseline|placebo-?adjusted)\s+", re.I)

JUNK = re.compile(
    r"^(?:baseline|before|after|month|week|year|day|patients?|people|"
    r"adults?|children|treatment|therapy|care|results?|data|values?|"
    r"arms?|groups?|trials?|studies|evidence|analysis|model|company|"
    r"committee|appraisal|comparators?|scope|those|them|it)\b", re.I)


def tidy(value):
    text = str(value or "").translate(DASH)
    text = re.sub(r"\s+", " ", text).strip(" .,;:()[]")
    text = STOP_HEAD.sub("", text)
    text = re.sub(r"\s+(?:arm|group|monotherapy|alone)$", r" \g<0>", text)
    return text.strip()


def concept_in(text):
    for name, pattern in CONCEPTS:
        if re.search(pattern, text, re.I):
            return name
    return None


def plausible(phrase, intervention_tokens):
    if not phrase or len(phrase) < 4 or len(phrase) > 90:
        return False
    if JUNK.match(phrase):
        return False
    if not re.search(r"[A-Za-z]{4}", phrase):
        return False
    words = set(re.findall(r"[a-z]{4,}", phrase.lower()))
    if words and words <= intervention_tokens:
        return False
    return True


def walk(value, path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, f"{path}/{key}" if path else str(key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")
    elif isinstance(value, str) and len(value) > 120:
        yield path, value


def find_id(container, path, text):
    """The appraisal this prose belongs to. An explicit field beats a TA
    number scraped from the path, which beats one in the opening of the
    text."""
    if isinstance(container, dict):
        for field in ("appraisal_id", "guidance_id", "id", "ta", "ta_number",
                      "guidance", "reference", "slug", "url", "source"):
            found = TA.search(str(container.get(field, "")))
            if found:
                return found.group(1).upper()
    found = TA.search(path) or TA.search(text[:300])
    return found.group(1).upper() if found else ""


def owners(blob):
    """Maps each prose path to the nearest enclosing object, so find_id can
    look at that object's own fields rather than only at the path."""
    index = {}

    def descend(value, path=""):
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = f"{path}/{key}" if path else str(key)
                if isinstance(child, str) and len(child) > 120:
                    index[child_path] = value
                else:
                    descend(child, child_path)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                descend(child, f"{path}[{i}]")

    descend(blob)
    return index


SECTION = re.compile(r"(?:^|\n|\s)(\d{1,2}\.\d{1,3})(?=\s)")
HEADING_LINE = re.compile(r"^[A-Z][^.\n]{6,80}$")


def blocks(text):
    """(section number, heading, body) for a chapter.

    NICE numbers every paragraph - 3.2, 3.11 - under a named heading such as
    "Cost effectiveness". Carrying both means a quote can be cited the way a
    reader would cite it rather than as an anonymous sentence."""
    body = str(text or "")
    marks = list(SECTION.finditer(body))
    if not marks:
        yield "", "", body
        return
    heading = ""
    for i, mark in enumerate(marks):
        start = mark.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        before = body[:mark.start()]
        for line in reversed(before.split("\n")[-6:]):
            line = line.strip()
            if line and HEADING_LINE.match(line) and not SECTION.search(line):
                heading = line
                break
        yield mark.group(1), heading, body[start:end]


def cite(number, heading):
    """How a reader would refer to it: "Cost effectiveness 3.2"."""
    parts = [p for p in (heading.strip(), number.strip()) if p]
    return " ".join(parts)


def sentences(text):
    return [s.strip() for s in SENTENCE.split(text.translate(DASH))
            if len(s.strip()) > 30]


QUALIFIER = re.compile(r"\b(alone|monotherapy|combination|plus\s+[a-z]+)\b",
                       re.I)

# Antibody-drug conjugates are two words naming one molecule, and the payload
# is the half that identifies it: trastuzumab emtansine and trastuzumab
# deruxtecan share an antibody and are different drugs. Read as single words
# the comparator collapses onto the intervention.
PAYLOAD = ("emtansine|deruxtecan|govitecan|vedotin|ozogamicin|tesirine|"
           "mafodotin|ravtansine|soravtansine|duocarmazine|pasudotox|"
           "tirumotecan|aurista(?:tin)?|maytansine")
CONJUGATE = re.compile(
    r"\b(?:fam-|ado-|enfortumab\s+)?([a-z]{4,}(?:mab|tin))\s+(" +
    PAYLOAD + r")\b", re.I)


CONNECTIVE = {"with", "plus", "and", "combination", "therapy", "treatment",
              "oral", "intravenous", "subcutaneous", "hydrochloride",
              "sodium", "acetate", "succinate", "tablets", "injection"}


def conjugates(text):
    """(full name, both component words) for every ADC named in the text."""
    out = []
    for match in CONJUGATE.finditer(text or ""):
        antibody, payload = match.group(1).lower(), match.group(2).lower()
        out.append((f"{antibody} {payload}", {antibody, payload}))
    return out


def intervention_set(name):
    """The intervention as matchable units, keeping an ADC whole."""
    import divergence as dv
    text = str(name or "").lower()
    units, used = set(), set()
    for full, parts in conjugates(text):
        units.add(full)
        used |= parts
    for word in re.findall(r"[a-z]{4,}", text):
        if word not in used and word not in CONNECTIVE:
            units.add(dv.stem(word))
    return units

# Comparators NICE names by class rather than by molecule, which carry no
# INN and so resolve to no drug name: "BRAF inhibitors", "endocrine therapy".
CLASS = re.compile(
    r"(?:\b(?:plus|and|with|or)\s+)?"
    r"\b((?:[A-Za-z][A-Za-z0-9-]{2,}\s+){0,2}"
    r"(?:inhibitors?|antagonists?|agonists?|blockers?|analogues?|"
    r"immunotherapy|chemotherapy|radiotherapy|endocrine\s+therapy|"
    r"biologics?|corticosteroids?|regimens?))\b")


# What the comparator was being used FOR. An agency routinely designates one
# comparator in scope, sees trial evidence against another, and accepts an
# economic model against a third; reporting them in one undivided list is a
# standard way to misread a precedent.
ECONOMIC = re.compile(
    r"\b(?:ICER|cost[- ]effectiv\w*|incremental cost|QALY|economic model|"
    r"base case|cost per|list price|budget impact|cost comparison)\b", re.I)
CLINICAL = re.compile(
    r"\b(?:hazard ratio|confidence interval|trial|randomis\w+|"
    r"progression[- ]free|overall survival|response rate|head[- ]to[- ]head|"
    r"indirect treatment comparison|network meta|efficacy)\b", re.I)
IN_SCOPE = re.compile(
    r"\b(?:scope|relevant comparators?|appropriate comparators?|"
    r"comparators? for this (?:evaluation|appraisal))\b", re.I)


def basis_of(quote):
    """scope, clinical, economic, or unclear - from the sentence it came
    from. Scope wins: a sentence that designates the comparator says what
    the agency required, which is the question a precedent search asks."""
    text = str(quote or "")
    if IN_SCOPE.search(text):
        return "scope"
    if ECONOMIC.search(text):
        return "economic"
    if CLINICAL.search(text):
        return "clinical"
    return "unclear"


def surface_forms(span, stems):
    """The words as the committee wrote them, for each stem found.

    dv.drugs_in returns stems, and stemming drops a trailing 'e', so a label
    built from them reads "Lenalidomid" and "Capecitabin". The original token
    is recovered from the sentence so the row carries the real INN."""
    import divergence as dv
    best = {}
    for word in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", span):
        root = dv.stem(word.lower())
        if root in stems and root not in best:
            best[root] = word.lower()
    return [best.get(r, r) for r in sorted(stems)]


def canonical(span, known, intervention_tokens, explicit=True):
    """A captured span resolved to the therapy it names."""
    import divergence as dv
    pairs = conjugates(span)
    whole = {full for full, _ in pairs}
    # Only the occurrences the conjugate actually consumed are spoken for.
    # "trastuzumab deruxtecan has not been compared with tucatinib plus
    # trastuzumab and capecitabine" names trastuzumab twice: once inside the
    # intervention's ADC, once in the comparator regimen. Excluding the word
    # outright loses the second.
    spent = Counter()
    for full, _ in pairs:
        for part in full.split():
            spent[part] += 1
    used = set()
    for word in spent:
        appears = len(re.findall(rf"\b{re.escape(word)}\b", span, re.I))
        if appears <= spent[word]:
            used.add(word)
            used.add(dv.stem(word))
    loose = {d for d in dv.drugs_in(span, known) if d not in used}
    found = whole | loose
    mono = bool(re.search(r"\b(alone|monotherapy)\b", span, re.I))
    if found:
        if found <= intervention_tokens:
            component = explicit and found < intervention_tokens
            if not mono and not component:
                return None
        elif intervention_tokens and intervention_tokens <= found:
            found = found - intervention_tokens
        if not found:
            return None
        names = []
        for item in sorted(found):
            if item in whole:
                names.append(item)
            else:
                names.extend(surface_forms(span, {item}))
        label = " plus ".join(n.title() for n in sorted(names))
        if mono and len(names) == 1:
            label += " (monotherapy)"
        return label
    concept = concept_in(span)
    if concept:
        return concept
    klass = CLASS.search(span)
    if klass:
        return tidy(klass.group(1)).title()
    return None


def comparators_in(sentence, intervention_tokens, known):
    """Returns (positive, negative) name lists for one sentence. Polarity is
    read first: a sentence that rules a therapy out yields it as negative
    evidence and never as a comparator."""
    spans = []
    for pattern in PATTERNS:
        for match in pattern.finditer(sentence):
            # Polarity per match, not per sentence: one sentence can both
            # admit and rule out a therapy, as "pembrolizumab was included
            # in the final scope but nivolumab monotherapy was not included
            # as a comparator" does.
            spans.append((match.group(1),
                          bool(NEGATIVE.search(match.group(0))), True))
    if not spans and re.search(r"\bcomparator|compared\b", sentence, re.I):
        spans.append((sentence, bool(NEGATIVE.search(sentence)), False))
    good, bad = [], []
    for span, is_negative, explicit in spans:
        name = canonical(span, known, intervention_tokens, explicit)
        if not name:
            continue
        target = bad if is_negative else good
        if name not in target:
            target.append(name)
    return [n for n in good if n not in bad], bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="")
    ap.add_argument("--out", default="nice_comparators.json")
    ap.add_argument("--csv", default="nice_comparators.csv")
    ap.add_argument("--min-mentions", type=int, default=1)
    args = ap.parse_args()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or ".")

    target = args.file or next((c for c in CANDIDATES if os.path.exists(c)),
                               "")
    if not target:
        print("None of these are here: " + ", ".join(CANDIDATES))
        return

    if os.path.isdir(target):
        blob = {}
        for name in sorted(os.listdir(target)):
            full = os.path.join(target, name)
            if os.path.isfile(full) and name.lower().endswith(".json"):
                with open(full, encoding="utf-8") as fh:
                    blob[name] = json.load(fh)
    else:
        with open(target, encoding="utf-8") as fh:
            blob = json.load(fh)

    import divergence as dv
    try:
        import pico_simulator as sim
        data = sim.load()
        frame = data["nice"]
        drug_for = dict(zip(frame["appraisal_id"].astype(str).str.upper(),
                            frame["generic_name"].astype(str)))
        known = dv.vocabulary(data)
    except Exception as exc:
        print(f"  (no NICE frame for intervention names: {exc})")
        drug_for, known = {}, set()

    index = owners(blob)
    positive = defaultdict(Counter)
    negative = defaultdict(Counter)
    quotes = defaultdict(dict)
    chapters = {}
    no_id = 0

    for path, text in walk(blob):
        aid = find_id(index.get(path), path, text)
        if not aid:
            no_id += 1
            continue
        own = {dv.stem(w) for w in
               re.findall(r"[a-z]{4,}", drug_for.get(aid, "").lower())}
        chapters.setdefault(aid, path)
        for sentence in sentences(text):
            good, bad = comparators_in(sentence, own, known)
            for name in good:
                positive[aid][name] += 1
                quotes[aid].setdefault(name, sentence)
            for name in bad:
                negative[aid][name] += 1

    rows = []
    for aid, counter in positive.items():
        for name, n in counter.most_common():
            if n < args.min_mentions:
                continue
            rows.append({
                "appraisal_id": aid,
                "comparator": name,
                "mentions": n,
                "share_of_appraisal": round(n / sum(counter.values()), 3),
                "ruled_out_elsewhere": int(negative[aid].get(name, 0)),
                "quote": quotes[aid].get(name, ""),
                "path": chapters.get(aid, ""),
            })
    rows.sort(key=lambda r: (r["appraisal_id"], -r["mentions"]))

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)
    import pandas as pd
    pd.DataFrame(rows).to_csv(args.csv, index=False, encoding="utf-8-sig")

    ruled = sum(sum(c.values()) for c in negative.values())
    print(f"{len(rows):,} comparator rows across {len(positive):,} appraisals")
    print(f"{ruled:,} mentions were ruled out by the committee and excluded")
    if no_id:
        print(f"{no_id:,} prose blocks carried no TA number and were skipped "
              f"- if this is most of them, the id is in a field find_id does "
              f"not know about; send one entry's field names")
    print(f"-> {args.out}, {args.csv}")
    print("\nSpot-check twenty rows against the chapter before trusting it.")


if __name__ == "__main__":
    main()
