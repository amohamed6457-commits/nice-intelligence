import re
import unicodedata

# French HTA wording for study design, as the Commission de la Transparence
# writes it. Accents are folded before matching, so "randomisée" and
# "randomisee" are one pattern and a PDF that lost its accents still
# matches - that loss is common enough in extracted avis text that
# requiring the accent silently halves the yield.
DESIGNS = {
    "Randomised controlled trial": [
        r"essais?\s+(?:cliniques?\s+)?randomises?",
        r"etudes?\s+randomisees?", r"randomise[es]?\b",
        r"tirage\s+au\s+sort",
    ],
    "Double-blind": [
        r"double[-\s]aveugle", r"double[-\s]insu", r"en\s+double\s+aveugle",
    ],
    "Single-blind": [
        r"simple[-\s]aveugle", r"simple[-\s]insu",
    ],
    "Open-label": [
        r"\bouverte?s?\b(?=[^.]{0,40}(?:etude|essai|phase|extension))",
        r"etudes?\s+ouvertes?", r"essais?\s+ouverts?", r"en\s+ouvert",
        r"label\s+ouvert",
    ],
    "Placebo-controlled": [
        r"(?:contre|versus|vs\.?)\s+placebo",
        r"controlee?s?\s+(?:contre|versus)\s+placebo",
        r"placebo[-\s]?controlee?s?",
    ],
    "Active-controlled": [
        r"comparateur\s+actif", r"(?:contre|versus|vs\.?)\s+traitement\s+actif",
        r"essais?\s+comparatifs?", r"etudes?\s+comparatives?",
        r"comparaison\s+directe",
    ],
    "Single-arm": [
        r"bras\s+unique", r"un\s+seul\s+bras", r"monobras",
        r"non[-\s]comparatives?", r"non[-\s]comparatifs?",
        r"sans\s+groupe\s+(?:de\s+)?(?:controle|comparateur)",
    ],
    "Crossover": [
        r"cross[-\s]?over", r"croisee?s?\b(?=[^.]{0,30}(?:etude|essai|plan))",
        r"plan\s+croise",
    ],
    "Non-inferiority": [
        r"non[-\s]inferiorite", r"de\s+non[-\s]inferiorite",
    ],
    "Superiority": [
        r"de\s+superiorite", r"superiorite\s+(?:statistique|demontree)",
    ],
    "Observational or registry": [
        r"etudes?\s+observationnelles?", r"\bregistres?\b",
        r"donnees?\s+(?:de\s+)?vie\s+reelle", r"vie\s+reelle",
        r"retrospectives?", r"cohortes?\s+(?:retrospective|prospective)",
        r"etudes?\s+de\s+cohorte",
    ],
    "Extension or follow-up": [
        r"etudes?\s+d.extension", r"phase\s+d.extension",
        r"suivi\s+a\s+long\s+terme", r"extension\s+en\s+ouvert",
    ],
    "Multicentre": [
        r"multicentriques?", r"multi[-\s]centriques?",
    ],
}

PHASE = re.compile(r"\bphase\s+(I{1,3}V?|IV|[1-4])(?:\s*/\s*(I{1,3}V?|[1-4]))?"
                   r"[ab]?\b", re.I)

# Patients enrolled. The avis writes this several ways and the figure is
# worth having beside the design: a randomised trial in 42 patients and one
# in 1,200 support very different conclusions.
ENROLLED = [
    re.compile(r"\bN\s*=\s*([\d\s.,]{1,9}\d)", re.I),
    re.compile(r"([\d\s.,]{1,9}\d)\s+patients?\s+(?:ont\s+ete\s+)?"
               r"(?:inclus|randomises|traites|analyses)", re.I),
    re.compile(r"inclusion\s+de\s+([\d\s.,]{1,9}\d)\s+patients?", re.I),
    re.compile(r"effectif\s+(?:de\s+)?([\d\s.,]{1,9}\d)", re.I),
]


def fold(text):
    """Accents removed and whitespace collapsed, for matching only.

    The stored text keeps its accents; only the haystack is folded, so a
    quote shown to the user is never the folded form."""
    flat = unicodedata.normalize("NFKD", str(text or ""))
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    return " ".join(flat.split())


DESIGN_PATTERNS = {name: re.compile("|".join(parts), re.I)
                   for name, parts in DESIGNS.items()}

# "etude comparative non randomisee" and "il ne s'agit pas d'une etude
# randomisee" both contain the word, and reporting either as a randomised
# controlled trial inverts the single most important fact about the
# evidence. Randomisation is checked for a preceding negator; the design
# becomes Non-randomised instead of vanishing, because knowing a study was
# explicitly not randomised is worth more than knowing nothing.
NEGATOR = re.compile(r"(?:\bnon\b|\bpas\b|\bsans\b|\baucune?\b|\bni\b)"
                     r"[^.]{0,24}$", re.I)
RANDOM_WORD = re.compile(r"randomise[es]?\b|tirage\s+au\s+sort", re.I)


def _randomisation(body):
    """Whether the text asserts randomisation, denies it, or says neither."""
    asserted = denied = False
    for match in RANDOM_WORD.finditer(body):
        before = body[max(0, match.start() - 40):match.start()]
        if NEGATOR.search(before):
            denied = True
        else:
            asserted = True
    if asserted:
        return "asserted"
    return "denied" if denied else "silent"


def designs_in(text):
    """Every study design the French text describes."""
    body = fold(text)
    if not body:
        return []
    out = [name for name, pattern in DESIGN_PATTERNS.items()
           if pattern.search(body)]
    state = _randomisation(body)
    if state != "asserted" and "Randomised controlled trial" in out:
        out.remove("Randomised controlled trial")
        if state == "denied":
            out.append("Non-randomised")
    return out


def phases_in(text):
    """Trial phases named in the text, normalised to arabic numerals."""
    roman = {"I": "1", "II": "2", "III": "3", "IV": "4"}
    out = []
    for match in PHASE.finditer(fold(text)):
        for group in match.groups():
            if not group:
                continue
            value = roman.get(group.upper(), group)
            label = f"Phase {value}"
            if label not in out:
                out.append(label)
    return out


def _as_number(raw):
    digits = re.sub(r"[^\d]", "", str(raw or ""))
    if not digits or len(digits) > 7:
        return None
    value = int(digits)
    # Below 3 is a typo or a dose, above 200,000 is not a trial population.
    return value if 3 <= value <= 200000 else None


def enrolled_in(text):
    """The largest patient count the text states, or None.

    Largest rather than first: the avis states subgroup counts alongside
    the total, and the total is the one that describes the trial. A count
    that is actually a dose or a year is excluded by the bounds above, not
    by guessing from context."""
    body = fold(text)
    best = None
    for pattern in ENROLLED:
        for match in pattern.finditer(body):
            value = _as_number(match.group(1))
            if value is not None and (best is None or value > best):
                best = value
    return best


def quote_for(text, limit=320):
    """The sentence that names a design, for the user to check against.

    Returned with its accents intact - this is shown to a reader, and the
    folded form is for matching only."""
    body = " ".join(str(text or "").split())
    if not body:
        return ""
    for part in re.split(r"(?<=[.!?])\s+", body):
        if designs_in(part):
            return part[:limit].strip()
    return ""


def _texts(value):
    """Section text out of whatever shape the store holds it in.

    The clinical-section store has changed shape across builds, so every
    plausible one is accepted rather than assuming the current one and
    returning nothing for the rest."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out = []
        for key in ("text", "body", "content", "section_text", "clinical"):
            if isinstance(value.get(key), str):
                out.append(value[key])
        if not out:
            for nested in value.values():
                out.extend(_texts(nested))
        return out
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_texts(item))
        return out
    return []


def extract(value):
    """Study design for one HAS appraisal's clinical section text.

    Returns {} when nothing was recognised, so a caller can tell an
    appraisal with no design stated from one never processed."""
    chunks = _texts(value)
    body = "\n".join(chunks)
    if not body.strip():
        return {}
    designs = designs_in(body)
    phases = phases_in(body)
    enrolled = enrolled_in(body)
    if not designs and not phases and enrolled is None:
        return {}
    return {
        "study_design": designs,
        "phases": phases,
        "patients_enrolled": enrolled,
        "quote": quote_for(body),
    }
