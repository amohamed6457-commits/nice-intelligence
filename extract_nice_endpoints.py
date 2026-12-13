import re

# What the committee measured, as NICE writes it. Each outcome is matched by
# every spelling the guidance has used, because a single canonical phrasing
# returns nothing for appraisals that chose another one - "overall survival"
# and "OS" are the same outcome and an extractor that knows only the first
# misses a decade of appraisals.
OUTCOMES = {
    "Overall survival": [
        r"overall\s+survival", r"\bOS\b", r"survival\s+benefit",
        r"mortality", r"median\s+survival",
    ],
    "Progression-free survival": [
        r"progression[-\s]free\s+survival", r"\bPFS\b",
        r"time\s+to\s+progression", r"\bTTP\b",
    ],
    "Response rate": [
        r"(?:overall|objective)\s+response\s+rate", r"\bORR\b",
        r"complete\s+response", r"partial\s+response",
        r"response\s+rate", r"\bPASI\s*\d*", r"\bACR\s*\d+",
    ],
    "Disease activity": [
        r"disease\s+activity", r"\bDAS28\b", r"remission\s+rate",
        r"relapse\s+rate", r"exacerbation\s+rate",
        r"annualised\s+relapse\s+rate", r"\bARR\b",
    ],
    "Health-related quality of life": [
        r"health[-\s]related\s+quality\s+of\s+life", r"\bHRQoL\b",
        r"quality\s+of\s+life", r"\bEQ[-\s]?5D(?:[-\s]?\w+)?",
        r"\bSF[-\s]?36\b", r"\bFACT[-\s]?\w+", r"\bEORTC\b",
        r"utility\s+values?",
    ],
    "Adverse events": [
        r"adverse\s+(?:events?|reactions?|effects?)", r"\bAEs?\b",
        r"serious\s+adverse\s+events?", r"\bSAEs?\b",
        r"treatment[-\s]related\s+(?:adverse\s+)?(?:events?|toxicity)",
        r"discontinuation\s+(?:due\s+to|because\s+of)",
        r"safety\s+profile", r"toxicity",
    ],
    "Symptom or function": [
        r"symptom\s+(?:score|control|burden|improvement)",
        r"functional\s+(?:status|improvement|outcome)",
        r"pain\s+score", r"\bFEV1\b", r"walking\s+distance",
        r"motor\s+function", r"\bHAQ(?:[-\s]?DI)?\b",
    ],
    "Hospitalisation": [
        r"hospitalisations?", r"hospital\s+admissions?",
        r"length\s+of\s+stay", r"time\s+to\s+(?:next\s+)?treatment",
    ],
}

OUTCOME_PATTERNS = {name: re.compile("|".join(parts), re.I)
                    for name, parts in OUTCOMES.items()}

# Study design, as the committee describes the evidence. Ordered most
# specific first, because a trial described as "randomised, double-blind"
# is both, and reporting only "randomised" loses the part that matters for
# bias. Every match is kept, not just the first.
DESIGNS = {
    "Randomised controlled trial": [
        r"randomised\s+controlled\s+trial", r"\bRCTs?\b",
        r"randomised\s+(?:\w+\s+){0,3}?trial", r"\brandomised\b",
    ],
    "Double-blind": [r"double[-\s]blind(?:ed)?"],
    "Single-blind": [r"single[-\s]blind(?:ed)?"],
    "Open-label": [r"open[-\s]label"],
    "Placebo-controlled": [r"placebo[-\s]controlled", r"versus\s+placebo"],
    "Active-controlled": [
        r"active[-\s]controlled", r"head[-\s]to[-\s]head",
        r"active\s+comparator",
    ],
    "Single-arm": [
        r"single[-\s]arm(?:ed)?", r"non[-\s]comparative\s+(?:study|trial)",
        r"uncontrolled\s+(?:study|trial)",
    ],
    # Only a crossover DESIGN. "Patients were permitted to cross over" is
    # treatment switching in a parallel-group trial, and "crossover
    # adjustment" is a statistical correction for it - neither is a
    # crossover design, and counting them as one put the design at 16% of
    # NICE appraisals when the true rate is a few percent.
    "Crossover": [
        r"cross[-\s]?over\s+(?:design|trial|study|phase)",
        r"(?:randomised|double[-\s]blind|open[-\s]label)[^.]{0,30}"
        r"cross[-\s]?over",
        r"cross[-\s]?over\s+with\s+a?\s*\d*[-\s]*(?:week|day|month)\s+"
        r"wash[-\s]?out",
    ],
    "Non-inferiority": [r"non[-\s]inferiority"],
    "Observational or registry": [
        r"observational\s+(?:study|data|evidence)", r"registry\s+(?:data|study)",
        r"real[-\s]world\s+(?:data|evidence)", r"\bRWE\b",
        r"retrospective\s+(?:cohort|study|analysis)",
        r"prospective\s+cohort",
    ],
    "Extension or follow-up": [
        r"(?:open[-\s]label\s+)?extension\s+(?:study|phase|trial)",
        r"long[-\s]term\s+follow[-\s]up",
    ],
}

DESIGN_PATTERNS = {name: re.compile("|".join(parts), re.I)
                   for name, parts in DESIGNS.items()}

PHASE = re.compile(r"\bphase\s+(I{1,3}V?|IV|[1-4])(?:\s*/\s*(I{1,3}V?|[1-4]))?\b",
                   re.I)

# A trial name as the guidance writes it: an all-caps acronym, sometimes
# with a hyphenated number. Common words that happen to be capitalised are
# excluded, or every sentence-initial abbreviation becomes a trial.
# Two shapes, because NICE guidance writes trial names both ways and the
# all-caps pattern alone missed CheckMate-227 and IMpower150 - among the
# commonest oncology trials in the corpus.
# Three shapes. All-caps (KEYNOTE, ASCEND), CamelCase (CheckMate-227),
# and caps-then-lowercase-then-number (IMpower150), which neither of the
# first two catches. The third requires four letters before the digits so
# that PD1, PDL1 and EQ5D are not read as trials.
TRIAL = re.compile(
    r"\b([A-Z][A-Z0-9]{2,}(?:[-‑][A-Z0-9]+)*)\b"
    r"|\b([A-Z][a-z]+[A-Z][A-Za-z]*(?:[-‑\s]?\d{1,4})?)\b"
    r"|\b([A-Z][A-Za-z]{3,}[-‑\s]?\d{1,4})\b")

# A bare acronym is only a trial when something says so. Without this
# every capitalised abbreviation in a committee chapter became a trial
# name, which is how the column reached 100% of appraisals.
TRIAL_CONTEXT = re.compile(
    r"\b(?:trial|study|studies|cohort|arm|RCT)\b", re.I)

# NICE's own document numbers. Every page cites its own guidance ID, so
# admitting these put a "trial name" on 100% of appraisals - the appraisal
# was being reported as its own evidence. Matched as patterns rather than
# listed, because the numbers are unbounded.
NICE_DOC_ID = re.compile(
    r"^(?:GID[-‑]?)?(?:TA|HST|MTA|STA|ID|NG|CG|QS|DG|MTG|IPG|IPA|"
    r"ES|KTT|TAG|PH|SC|SG|HTE|MIB|EVA|GE|PMG|ECD|CHTE)\d+[A-Z]?$",
    re.I)
NOT_TRIALS = {
    "NICE", "NHS", "EMA", "MHRA", "FDA", "ERG", "EAG", "AIC", "CIC",
    "ICER", "QALY", "QALYS", "PAS", "CMU", "CDF", "HST", "STA", "MTA",
    "TA", "UK", "EU", "US", "USA", "WHO", "ITT", "PPS", "SMC", "AWMSG",
    "BNF", "SPC", "SMPC", "PSS", "NIHR", "HTA", "PSSRU", "ONS", "CI",
    "KM", "HR", "RR", "OR", "SD", "SE", "CEAC", "INMB", "NMB", "PSA",
    "DSA", "OWSA", "BSC", "SOC", "LYG", "AE", "AES", "SAE", "SAES",
    "OS", "PFS", "ORR", "TTP", "HRQOL", "EQ", "SF", "FACT", "EORTC",
    "DAS", "ACR", "PASI", "HAQ", "ARR", "FEV", "MAIC", "STC", "NMA",
    "RCT", "RCTS", "RWE", "TTD", "PD", "PDL", "CT", "MRI", "PET",
    "COVID", "AND", "OR", "THE", "FOR", "NOT", "ALL", "ANY", "III",
    "II", "IV", "TRIAL", "STUDY", "ARM", "ARMS", "DATA",
    # Regulators, bodies and reporting standards. Each of these turned up
    # as a trial name in the full run.
    "CHMP", "DHSC", "EPAR", "EUNETHTA", "CPRD", "HES", "SACT", "NCRAS",
    "ICH", "GCP", "CONSORT", "PRISMA", "GRADE", "STROBE", "NICEDSU",
    "DSU", "TSD", "CRD", "YHEC", "LRiG", "PenTAG", "SHTAC", "BRESMED",
    "RECIST", "IRECIST", "WHO", "ASCO", "ESMO", "NCCN", "EMEA",
    "PICO", "PICOS", "SLR", "TLR", "GVD", "MA", "MAA", "EAMS",
}

# How the committee treated an outcome. These are the clauses that change
# what an outcome means in the decision: an outcome the committee accepted
# and one it called immature are not the same evidence, and a screening
# sheet that reports both as "overall survival" is misleading.
TREATMENT = {
    "immature": [
        r"\bimmature\b", r"not\s+(?:yet\s+)?(?:fully\s+)?mature",
        r"data\s+(?:were|was|are|is)\s+immature",
        r"few\s+events", r"small\s+number\s+of\s+events",
    ],
    "uncertain": [
        r"\buncertain(?:ty|ties)?\b", r"highly\s+uncertain",
        r"not\s+(?:statistically\s+)?significant",
        r"wide\s+confidence\s+intervals?", r"could\s+not\s+be\s+concluded",
    ],
    # "Concluded" and "noted" are deliberately absent. The committee
    # concludes immaturity as readily as it concludes robustness, so a
    # neutral reporting verb says nothing about acceptance - counting it
    # as acceptance marked "the committee concluded the data were
    # immature" as accepted, which inverts the finding.
    "accepted": [
        r"committee\s+(?:accepted|agreed|was\s+satisfied)",
        r"considered\s+(?:this|it|the\s+\w+)\s+(?:to\s+be\s+)?"
        r"(?:robust|appropriate|reasonable|plausible)",
        r"clinically\s+(?:meaningful|important|relevant)",
    ],
    "surrogate": [
        r"\bsurrogate\b", r"surrogate\s+(?:outcome|endpoint|relationship)",
        r"not\s+(?:a\s+)?validated\s+surrogate",
    ],
    "crossover-adjusted": [
        r"cross[-\s]?over\s+adjust", r"adjust(?:ed|ment)\s+for\s+cross",
        r"\bRPSFTM\b", r"\bIPCW\b", r"two[-\s]stage\s+(?:adjustment|method)",
    ],
}

TREATMENT_PATTERNS = {name: re.compile("|".join(parts), re.I)
                      for name, parts in TREATMENT.items()}

# Where in the guidance the evidence is described. The clinical chapters
# carry the trial and its outcomes; the cost-effectiveness chapters repeat
# outcome names inside modelling discussion, where "overall survival" means
# an extrapolated curve rather than a measured result.
# A sentence about the economic model carries its own uncertainty, which
# is not the clinical outcome's. Letting "the ERG noted the ICER was
# uncertain" attach to the outcome named two sentences earlier marks
# measured trial results as uncertain on the strength of a modelling
# critique, so these sentences never carry a note forward.
ECONOMIC = re.compile(
    r"\bICER\b|\bQALY|cost[-\s]effectiveness|incremental\s+cost|"
    r"economic\s+model|\bper\s+QALY|discount\s+rate|time\s+horizon|"
    r"\bPAS\b|patient\s+access\s+scheme|commercial\s+arrangement", re.I)

CLINICAL_HEAD = re.compile(
    r"clinical\s+(?:effectiveness|evidence|trial)|the\s+(?:condition|"
    r"technology)|treatment\s+pathway|clinical\s+management|"
    r"evidence\s+(?:base|from)", re.I)

# A sentence ends at a full stop, and a numbered paragraph mark starts a
# new one whether or not a full stop preceded it. Without the second rule
# "the data were immature. 3.8 Quality of life was measured" is one
# sentence, and every outcome in it inherits every other one's committee
# treatment - the worst failure this extractor can have, because it
# attributes a finding to an outcome the committee never said it about.
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\d])|\s+(?=\d+\.\d+\s+[A-Z])")
PARA_MARK = re.compile(r"^\d+(?:\.\d+)*\s+")


def _pages(pages):
    """Page texts out of whatever the caller passes.

    build_nice_comparators.chapters_for yields (url, text) pairs, not bare
    strings. Stringifying a pair gives a Python repr - URL, quotes and
    literal backslash-n escapes - which matched enough words to look like
    it worked while making every page a single unsplittable sentence. The
    longest string in a pair is the page; a URL is never the longer one."""
    if pages is None:
        return []
    if isinstance(pages, str):
        return [pages]
    out = []
    for item in pages:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, (list, tuple)):
            strings = [p for p in item if isinstance(p, str)]
            if strings:
                out.append(max(strings, key=len))
    return out


def marked_sentences(text):
    """Sentences paired with whether each opened a numbered paragraph.

    A NICE numbered paragraph is a new topic. Without that boundary a
    verdict carries forward indefinitely, and "all matching analyses were
    associated with high levels of uncertainty" in 3.23 was marking an
    outcome named back in 3.21 as uncertain - a verdict about the indirect
    comparison attributed to a clinical outcome."""
    body = " ".join(str(text or "").split())
    out = []
    for part in SENTENCE.split(body):
        part = (part or "").strip()
        if not part:
            continue
        stripped = PARA_MARK.sub("", part).strip()
        if stripped:
            out.append((stripped, stripped != part))
    return out


def sentences(text):
    """The text as sentences, with whitespace collapsed."""
    return [part for part, _new in marked_sentences(text)]


# Measurement instruments are written exactly like trial acronyms -
# QLQ-C30, FACT-G, KCCQ-12 - and reporting one as the trial that produced
# the evidence is a factual error in a screening sheet, so the instrument
# families are excluded by prefix rather than listed name by name.
INSTRUMENT = re.compile(
    r"^(?:QLQ|FACT|FACIT|KCCQ|EORTC|EQ|SF|HAQ|DAS|PASI|ACR|ASAS|BASDAI|"
    r"DLQI|PHQ|GAD|MMSE|MOCA|NPI|ADAS|EDSS|MDS|UPDRS|HAMD|YMRS|PANSS|"
    r"CDAI|SCCAI|IBDQ|AQLQ|SGRQ|CAT|MRC|ECOG|KPS|NYHA|CTCAE|WOMAC)"
    r"(?:[-‑]|$)", re.I)


def trial_names(text):
    """Trial names in the text, in the order they appear.

    A name qualifies if it carries a digit (KEYNOTE-189, IMpower150) or
    sits in a sentence that says trial, study, cohort or arm. An acronym
    with neither is an abbreviation, not a trial, and admitting those put
    a trial name on every appraisal in the corpus."""
    body = str(text or "")
    out = []
    for sentence in sentences(body) or [body]:
        has_context = bool(TRIAL_CONTEXT.search(sentence))
        for match in TRIAL.finditer(sentence):
            name = (match.group(1) or match.group(2)
                    or match.group(3))
            if not name or name in NOT_TRIALS or name.isdigit():
                continue
            if INSTRUMENT.match(name) or NICE_DOC_ID.match(name):
                continue
            upper = re.sub(r"[^A-Z]", "", name)
            if len(upper) < 2 or (len(upper) < 3 and not re.search(r"\d",
                                                                   name)):
                continue
            if not re.search(r"\d", name) and not has_context:
                continue
            if name not in out:
                out.append(name)
    return out


# "A non-randomised, single-arm study" and "the study was not randomised"
# both contain the word. Reporting either as a randomised controlled trial
# inverts the single most important fact about the evidence, so
# randomisation is checked for a preceding negator. An explicit denial
# becomes Non-randomised rather than nothing: knowing a study was not
# randomised is worth more than knowing nothing about its design.
NEGATOR = re.compile(r"(?:\bnot\b|\bnon[-\s]?|\bno\b|\bwithout\b|"
                     r"\bneither\b)[^.]{0,20}$", re.I)
RANDOM_WORD = re.compile(r"randomis(?:ed|ation)\b|\bRCTs?\b", re.I)


def _randomisation(body):
    """Whether the text asserts randomisation, denies it, or says neither."""
    asserted = denied = False
    for match in RANDOM_WORD.finditer(body):
        before = body[max(0, match.start() - 34):match.start()]
        if NEGATOR.search(before):
            denied = True
        else:
            asserted = True
    if asserted:
        return "asserted"
    return "denied" if denied else "silent"


def designs_in(text):
    """Every study design the text describes, most specific first."""
    body = str(text or "")
    out = [name for name, pattern in DESIGN_PATTERNS.items()
           if pattern.search(body)]
    state = _randomisation(body)
    if state != "asserted" and "Randomised controlled trial" in out:
        out.remove("Randomised controlled trial")
        if state == "denied":
            out.append("Non-randomised")
    # "Randomised controlled trial" and "Randomised" both matching is one
    # fact, not two: the blinding and control entries carry the detail.
    if "Randomised controlled trial" in out and "Single-arm" in out:
        # A guidance page can describe both its own RCT and a single-arm
        # supporting study. Keep both - collapsing them would hide that
        # part of the evidence was uncontrolled.
        pass
    return out


def phases_in(text):
    """Trial phases named in the text, normalised to arabic numerals."""
    roman = {"I": "1", "II": "2", "III": "3", "IV": "4"}
    out = []
    for match in PHASE.finditer(str(text or "")):
        for group in match.groups():
            if not group:
                continue
            value = roman.get(group.upper(), group)
            label = f"Phase {value}"
            if label not in out:
                out.append(label)
    return out


def _treatments(sentence):
    return [name for name, pattern in TREATMENT_PATTERNS.items()
            if pattern.search(sentence)]


def outcomes_in(pages, max_quotes=2):
    """Each outcome the committee discussed, with how it treated it.

    Keyed by outcome so one appraisal yields one row per outcome rather
    than one per mention: a NICE chapter names overall survival twenty
    times and a screening sheet needs the outcome once, with the
    committee's treatment of it and a sentence to check that against."""
    found = {}
    for page in _pages(pages):
        carried, para_trials = [], []
        for sentence, new_para in marked_sentences(page):
            if new_para:
                # A new numbered paragraph is a new topic, so nothing
                # carries into it from the one before.
                carried, para_trials = [], []
            for name in trial_names(sentence):
                if name not in para_trials:
                    para_trials.append(name)
            hits = [name for name, pattern in OUTCOME_PATTERNS.items()
                    if pattern.search(sentence)]
            notes = _treatments(sentence)
            if not hits:
                # "The committee agreed that the reduction was clinically
                # meaningful" names no outcome: it is commenting on the one
                # the sentence before it named. Tying a treatment note only
                # to its own sentence loses most of them, because NICE
                # states the finding and the committee's view of it as two
                # sentences far more often than one.
                if notes and carried and not ECONOMIC.search(sentence):
                    for name in carried:
                        record = found[name]
                        for note in notes:
                            if note not in record["committee_treatment"]:
                                record["committee_treatment"].append(note)
                        if len(record["quotes"]) < max_quotes \
                                and sentence not in record["quotes"]:
                            record["quotes"].append(sentence)
                continue
            for name in hits:
                record = found.setdefault(
                    name, {"outcome": name, "mentions": 0,
                           "committee_treatment": [], "trials": [],
                           "quotes": []})
                record["mentions"] += 1
                # The trial named in the same paragraph is the one this
                # outcome was measured in. Scoped to the paragraph, not
                # the page: a chapter naming four trials would otherwise
                # attribute every outcome to all of them.
                for trial in para_trials:
                    if trial not in record["trials"]:
                        record["trials"].append(trial)
                for note in notes:
                    if note not in record["committee_treatment"]:
                        record["committee_treatment"].append(note)
                # A sentence carrying a treatment note is worth more as a
                # quote than a bare mention, so those are kept first.
                if notes and len(record["quotes"]) < max_quotes:
                    if sentence not in record["quotes"]:
                        record["quotes"].append(sentence)
            carried = hits
    for record in found.values():
        if not record["quotes"]:
            record["quotes"] = []
    return sorted(found.values(), key=lambda r: -r["mentions"])


def extract(pages):
    """Outcomes, study design and trials for one appraisal.

    Returns {} when the pages carry no recognisable evidence description,
    so a caller can tell 'nothing extracted' from 'extracted nothing'."""
    body = "\n".join(_pages(pages))
    if not body.strip():
        return {}
    outcomes = outcomes_in(pages)
    designs = designs_in(body)
    trials = trial_names(body)
    phases = phases_in(body)
    # Phases count too. Without them in this test an appraisal whose only
    # extractable fact is "phase 3" returned {} and the phase was thrown
    # away along with it.
    if not outcomes and not designs and not trials and not phases:
        return {}
    return {
        "outcomes": outcomes,
        "study_design": designs,
        "phases": phases,
        "trials": trials[:12],
    }
