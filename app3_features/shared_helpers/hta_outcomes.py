"""Reading a G-BA or HAS decision: text helpers, outcome and rating labels, colours, therapy areas and procedure types."""
import re
import warnings
import pandas as pd
import streamlit as st
from datetime import datetime


# ── Text helpers ─────────────────────────────────────────────────────────────

_PLACEHOLDER_VALUES = {"", "nan", "none", "n/a", "na", "-", "—", "not specified", "not reported",
                       "sans objet", "non applicable", "non évalué", "non evalue"}
# Notes that are useful on one record but say nothing across a set — English and
# French forms, since HAS rows may be entered either way.
_NOTE_PREFIXES = ("not applicable", "not assessed", "not reported", "not recorded",
                  "non applicable", "non évalué", "non evalue", "non renseigné",
                  "non renseigne", "non disponible", "sans objet", "n/a")


def _text(value):
    """Stripped string, or None for blank / NaN / bare placeholder values."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    s = str(value).strip()
    return None if s.lower() in _PLACEHOLDER_VALUES else s


def _substantive(value):
    """Like _text, but also drops 'Not applicable — …' / 'Not assessed …' notes.
    Those are worth showing on a single record but are noise in a cross-set
    synthesis ('Comparator: not applicable' three times says nothing)."""
    s = _text(value)
    if s and s.lower().startswith(_NOTE_PREFIXES):
        return None
    return s


def _shorten(text, limit):
    s = str(text)
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + "…"


def _md_safe(text):
    """Stop '$' in source text being rendered as LaTeX by st.markdown."""
    return str(text).replace("$", "\\$")


def _md_link(label, url):
    """Markdown link that survives brackets in the label and parentheses in the URL."""
    label = str(label).replace("[", "(").replace("]", ")")
    url = str(url).strip().replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"[{label}]({url})"


def _parse_date(value):
    """
    One workbook date → Timestamp (NaT if unreadable).

    ISO text ('2026-09-03') is read as ISO; anything else day-first, because
    G-BA and HAS dates are European — '03.09.2026' and '03/09/2026' are 3
    September, not 9 March. Real Excel dates pass straight through, and bare
    Excel serial numbers (46268) are converted rather than read as 1970.

    Some cells hold a short history of dates rather than one (e.g. a G-BA
    procedure's original resolution and a later amendment, joined by blank
    lines: '2017-03-16\\n\\n2016-09-15'). Handing that whole blob to the
    parser lets it misread the leftover text as a time/timezone fragment
    (observed: '2017-03-16 20:16:00-15:00', a tz-aware artifact that then
    crashes the column cast against its naive neighbours) — so only the
    first date in the cell is parsed, on the assumption it's the current
    one. The tz strip below is a second safety net for any other cell that
    parses to something tz-aware despite that.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return pd.NaT
    if isinstance(value, (pd.Timestamp, datetime)):
        result = pd.Timestamp(value)
        return result.tz_localize(None) if result.tzinfo is not None else result
    if isinstance(value, (int, float)):
        if 20000 <= value <= 80000:
            return pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(value))
        return pd.NaT
    s = str(value).strip()
    if not s or s.lower() in _PLACEHOLDER_VALUES:
        return pd.NaT
    first = re.split(r"[\n;]+", s, maxsplit=1)[0].strip()
    if first:
        s = first
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if re.match(r"^\d{4}-\d{1,2}-\d{1,2}(?:[ T]|$)", s):
            result = pd.to_datetime(s[:10], format="%Y-%m-%d", errors="coerce")
        else:
            result = pd.to_datetime(s, dayfirst=True, errors="coerce")
    if isinstance(result, pd.Timestamp) and result.tzinfo is not None:
        result = result.tz_localize(None)
    return result


def _to_datetime(series):
    return pd.Series([_parse_date(v) for v in series], index=series.index,
                     dtype="datetime64[ns]")


def _date_span(dates):
    d = dates.dropna()
    if d.empty:
        return "decision dates not recorded"
    lo, hi = d.min(), d.max()
    if (lo.year, lo.month) == (hi.year, hi.month):
        return f"{lo:%B %Y}"
    if lo.year == hi.year:
        return f"{lo:%b}–{hi:%b %Y}"
    return f"{lo:%b %Y}–{hi:%b %Y}"


def _decision_text(row):
    return " ".join(
        _text(row.get(c)) or "" for c in ("decision_simple", "decision_raw")
    ).lower()


# ── G-BA outcome scale ───────────────────────────────────────────────────────

GBA_DEEMED = "Added benefit deemed proven"
GBA_NOT_EXTRACTED = "Concluded — outcome not extracted"
GBA_OUTCOME_ORDER = [
    "Major added benefit",
    "Considerable added benefit",
    "Minor added benefit",
    "Non-quantifiable added benefit",
    GBA_DEEMED,
    "Mixed by subgroup",
    "No added benefit proven",
    "Lesser benefit",
    "In progress",
    "Discontinued",
    "Exempted from assessment",
    GBA_NOT_EXTRACTED,
    "Unclassified",
]
GBA_POSITIVE = {
    "Major added benefit", "Considerable added benefit",
    "Minor added benefit", "Non-quantifiable added benefit",
}
# Procedures that haven't produced an extent rating, named for what they are
# instead of all landing in 'Unclassified'. Keys are the G-BA's own
# procedure_status wording (Verfahrensstand), lower-cased.
GBA_STATUS_OUTCOMES = {
    "verfahren begonnen": "In progress",
    "beschlussfassung wird vorbereitet": "In progress",
    "stellungnahmeverfahren eröffnet": "In progress",
    "verfahrensstart verschoben": "In progress",
    "verfahren ausgesetzt": "In progress",
    "verfahren eingestellt": "Discontinued",
    "wurde freigestellt": "Exempted from assessment",
}
GBA_NO_RATING = set(GBA_STATUS_OUTCOMES.values()) | {GBA_NOT_EXTRACTED, "Unclassified"}
# Reserve antibiotics (§35a(1c) SGB V): the added benefit is deemed proven by law
# and no extent is rated.
_GBA_DEEMED_PATTERN = r"gilt als belegt|deemed (?:established|proven)"
GBA_MD_COLORS = {
    "Major added benefit": "green", "Considerable added benefit": "green",
    "Minor added benefit": "green", "Non-quantifiable added benefit": "blue",
    GBA_DEEMED: "green", "Mixed by subgroup": "orange", "No added benefit proven": "red",
    "Lesser benefit": "red",
}


_GBA_EXTENT_PATTERNS = [
    # Whole-word patterns, so 'majority' never reads as 'major'. English as the
    # workbook records it, plus the German forms used in the resolutions.
    ("Lesser benefit", r"\bless(?:er)? benefit\b|\bgeringere[nr]? nutzen\b"),
    ("No added benefit proven",
     r"\bno (?:added|additional) benefit\b|\bnot proven\b|\bnicht belegt\b"
     r"|\bkein zusatznutzen\b"),
    ("Major added benefit", r"\bmajor\b|\berheblich(?:e[nrs]?)?\b"),
    ("Considerable added benefit", r"\bconsiderable\b|\bbeträchtlich(?:e[nrs]?)?\b"),
    ("Non-quantifiable added benefit",
     r"\bnon-quantifiable\b|\bnot quantifiable\b|\bnicht quantifizierbar(?:e[nrs]?)?\b"),
    ("Minor added benefit", r"\bminor\b|\bgering(?:e[nrs]?)?\b"),
]
_GBA_CERTAINTY_PATTERNS = [
    ("Proof", r"\bproof\b|\bbeleg für\b"),
    ("Indication", r"\bindication (?:of|for)\b|\bindication\s*[,)]|:\s*indication\b|\bhinweis\b"),
    ("Hint", r"\bhint\b|\banhaltspunkt\b"),
]


def _clauses(value):
    """Split free text into clauses — one per subgroup finding, usually."""
    s = _text(value)
    if not s:
        return []
    return [c.strip().lower() for c in re.split(r"[;\n|]|(?<=[A-Za-z0-9)])\.\s+", s)
            if c.strip()]


def _extents_in(value):
    found = []
    for clause in _clauses(value):
        for extent, pattern in _GBA_EXTENT_PATTERNS:
            if re.search(pattern, clause) and extent not in found:
                found.append(extent)
    return found


def _gba_extents(row):
    """(extents named in the curated decision fields, extents in the added-benefit text)."""
    decision = []
    for col in ("decision_simple", "decision_raw"):
        for extent in _extents_in(row.get(col)):
            if extent not in decision:
                decision.append(extent)
    return decision, _extents_in(row.get("added_benefit_assessment"))


def gba_outcome(row):
    """
    Bucket a G-BA resolution onto the AMNOG extent-of-added-benefit scale.

    decision_simple is curated free text ('Added benefit: hint,
    non-quantifiable', 'Mixed: no added benefit for most groups; one subgroup
    has a hint'). That reads well but would give every new phrasing its own
    metric card, so each clause is matched against the six statutory extents.
    A resolution naming different extents for different subgroups — or saying
    'mixed' outright — is 'Mixed by subgroup', whether or not the word appears.
    The curated decision fields are preferred; the longer added-benefit text is
    only used when they name no extent. The recorded wording is always shown
    alongside, so the bucketing never hides anything.
    """
    decision, detail = _gba_extents(row)
    extents = decision or detail
    mixed = re.search(r"\bmixed\b|\bby subgroup\b|\bdiffers? by\b", _decision_text(row))
    if mixed or len(extents) > 1:
        return "Mixed by subgroup"
    return extents[0] if extents else "Unclassified"


def gba_certainty(row):
    """
    Certainty of evidence behind a rating: proof / indication / hint.

    Read from the clauses that actually carry a rating (decision fields first),
    so 'indication' in its therapeutic sense elsewhere in the text is never
    taken for the AMNOG certainty level. None where no benefit was found.
    """
    if row.get("outcome") in {"No added benefit proven", GBA_DEEMED} | GBA_NO_RATING:
        return None
    rated = GBA_POSITIVE | {"Lesser benefit"}
    decision_clauses = (_clauses(row.get("decision_simple"))
                        + _clauses(row.get("decision_raw")))
    detail_clauses = _clauses(row.get("added_benefit_assessment"))

    def first_certainty(clauses, rated_only):
        for clause in clauses:
            if rated_only and not any(
                    re.search(p, clause) for e, p in _GBA_EXTENT_PATTERNS if e in rated):
                continue
            for level, pattern in _GBA_CERTAINTY_PATTERNS:
                if re.search(pattern, clause):
                    return level
        return None

    return (first_certainty(decision_clauses, True)
            or first_certainty(detail_clauses, True)
            or first_certainty(decision_clauses, False))


def gba_favourable(row):
    """
    True where at least one patient subgroup received an added benefit; False
    where every named rating is 'no added benefit' or 'lesser benefit'; None
    where nothing is named.

    For single-outcome rows only the curated decision fields count, so a
    manufacturer's claim quoted in the longer text can't flip the result. Mixed
    rows also read the added-benefit text, which is where the subgroup ratings
    are usually spelled out.
    """
    decision, detail = _gba_extents(row)
    mixed = row.get("outcome") == "Mixed by subgroup"
    named = set(decision)
    if mixed or not named:
        named |= set(detail)
    if named & GBA_POSITIVE:
        return True
    # 'One subgroup has a hint' names a certainty level but not its extent — it
    # could be a hint of benefit or of lesser benefit, so leave it undetermined.
    if mixed and "Lesser benefit" not in named and any(
            re.search(pattern, clause)
            for clause in _clauses(row.get("decision_simple")) + _clauses(row.get("decision_raw"))
            for _, pattern in _GBA_CERTAINTY_PATTERNS):
        return None
    return False if named else None


def gba_outcome_with_status(row):
    """
    gba_outcome, plus a name for every procedure that has no extent rating.

    On the full catalogue about one assessment in five had no rating, and
    reading them all as 'Unclassified' made them look like a data problem.
    Most are simply not rated (yet): the procedure is still running, was
    discontinued or exempted, or it's a reserve antibiotic whose added
    benefit is deemed proven by law. What's left is a concluded procedure
    whose resolution isn't in the extract, and it's labelled as that.
    """
    outcome = gba_outcome(row)
    if outcome != "Unclassified":
        return outcome
    text = f"{_decision_text(row)} {_text(row.get('added_benefit_assessment')) or ''}"
    if re.search(_GBA_DEEMED_PATTERN, text, re.IGNORECASE):
        return GBA_DEEMED
    status = (_text(row.get("procedure_status")) or "").lower()
    if status in GBA_STATUS_OUTCOMES:
        return GBA_STATUS_OUTCOMES[status]
    if status == "verfahren abgeschlossen":
        return GBA_NOT_EXTRACTED
    return "Unclassified"


def gba_favourable_with_status(row):
    if row.get("outcome") == GBA_DEEMED:
        return True
    if row.get("outcome") in GBA_NO_RATING:
        return None
    return gba_favourable(row)


def gba_subtitle(frame):
    return f"{len(frame):,} AMNOG early benefit assessments (§35a SGB V)"


def gba_headlines(frame):
    rated = frame[~frame["outcome"].isin(GBA_NO_RATING)]
    n = len(rated)
    positive = int(rated["favourable"].eq(True).sum())
    none_proven = int(rated["favourable"].eq(False).sum())
    pct = (lambda k: f" ({k / n * 100:.0f}%)" if n else "")
    return [
        ("Added benefit in ≥1 subgroup", f"{positive:,}/{n:,}{pct(positive)}",
         "Of the assessments with a rating: major, considerable, minor or non-quantifiable "
         "added benefit, benefit deemed proven, plus mixed resolutions where at least one "
         "subgroup received a positive rating. Procedures still in progress, discontinued, "
         "exempted or without an extracted outcome are left out of the count. Not equivalent "
         "to NICE's recommendation proportion: a medicine without added benefit is still "
         "reimbursed in Germany; the rating shapes its negotiated price."),
        ("No added benefit proven", f"{none_proven:,}/{n:,}{pct(none_proven)}",
         "Of the assessments with a rating: no added benefit proven for any subgroup, or a "
         "lesser benefit — including mixed resolutions where every subgroup's rating was "
         "negative. Mixed resolutions naming only a certainty level, not an extent, are in "
         "neither count."),
    ]


# ── HAS outcome scale ────────────────────────────────────────────────────────

HAS_NO_RATING = "No SMR/ASMR recorded"
HAS_OUTCOME_ORDER = [
    "Early access granted",
    "Early access renewed",
    "Early access refused",
    "Early access — other",
    "ASMR I", "ASMR II", "ASMR III", "ASMR IV", "ASMR V",
    "SMR sufficient, no ASMR recorded",
    "SMR mixed by population",
    "SMR insufficient",
    HAS_NO_RATING,
]
HAS_MD_COLORS = {
    "Early access granted": "green", "Early access renewed": "blue",
    "Early access refused": "red", "ASMR I": "green", "ASMR II": "green",
    "ASMR III": "green", "ASMR IV": "green", "ASMR V": "gray",
    "SMR sufficient, no ASMR recorded": "violet", "SMR mixed by population": "orange",
    "SMR insufficient": "red",
}
SMR_ORDER = ["Important", "Moderate", "Low", "Mixed", "Insufficient"]
_SMR_PATTERNS = [
    ("Insufficient", r"insuffis|insuffic"),
    ("Important", r"\bimportant\b"),
    ("Moderate", r"\bmodér|\bmoder"),
    ("Low", r"\bfaible\b|\blow\b"),
]
_ASMR_ORDER = ["I", "II", "III", "IV", "V"]
_HAS_EA_NEGATIVE = (r"\brefus|\bnot renewed\b|\bnon[- ]?renouvel|\bnot granted\b"
                    r"|\bdéfavorable\b|\bdefavorable\b|\bunfavou?rable\b|\brejected\b")


def has_is_early_access(row):
    """Decided by assessment_type where it's filled in — a Transparency Committee
    opinion that merely mentions a past early-access period is still an opinion.
    Falls back to the decision wording only when the type is blank."""
    source = _text(row.get("assessment_type")) or _decision_text(row)
    t = source.lower()
    return any(k in t for k in ("early access", "early-access", "accès précoce", "acces precoce"))


def asmr_level(value):
    """'ASMR IV (mineure)' → 'IV'. Where different populations got different
    levels, the best one (the headline counts 'improvement for ≥1 population').
    None where not assessed, not applicable or unparseable."""
    s = _substantive(value)
    if not s:
        return None
    levels = re.findall(r"\b(IV|V|I{1,3})\b", s.upper())
    return min(levels, key=_ASMR_ORDER.index) if levels else None


def smr_level(value):
    """'SMR important' / 'modéré' / 'insuffisant' → a fixed English label;
    'Mixed' where populations differ; None for anything unreadable, so a note
    like 'Non évalué — accès précoce' is never counted as a rating."""
    s = _substantive(value)
    if not s:
        return None
    t = s.lower()
    levels = [label for label, pattern in _SMR_PATTERNS if re.search(pattern, t)]
    if not levels:
        return None
    return levels[0] if len(levels) == 1 else "Mixed"


def has_outcome(row):
    """
    Early-access decisions → granted / renewed / refused; reimbursement opinions
    → ASMR level, 'SMR insufficient', or an SMR-only bucket. Negative wording is
    tested first: 'not renewed' contains 'renewed' and 'défavorable' contains
    'favorable'. Anything unreadable is 'Unclassified' (the recorded wording is
    still shown), rather than every new phrasing becoming its own category.
    """
    t = _decision_text(row)
    if has_is_early_access(row):
        if re.search(_HAS_EA_NEGATIVE, t):
            return "Early access refused"
        if re.search(r"\brenew|\brenouvel", t):
            return "Early access renewed"
        if re.search(r"\bgrant|\bauthori[sz]|\boctro[iy]|\baccord[ée]e?\b|\bfavou?rable\b", t):
            return "Early access granted"
        return "Early access — other"
    smr = smr_level(row.get("SMR_rating"))
    if smr == "Insufficient":
        return "SMR insufficient"
    level = asmr_level(row.get("ASMR_rating"))
    if level:
        return f"ASMR {level}"
    if smr == "Mixed":
        return "SMR mixed by population"
    if smr:
        return "SMR sufficient, no ASMR recorded"
    return "Unclassified"


def has_outcome_labelled(row):
    """has_outcome, with 'Unclassified' named for what it is on the real
    catalogue: mostly renewals, label changes and delistings that carry no
    SMR/ASMR rating in the source metadata."""
    outcome = has_outcome(row)
    return HAS_NO_RATING if outcome == "Unclassified" else outcome


def has_favourable(row):
    """ASMR V (no improvement) is neutral, not a refusal: the medicine can still
    be reimbursed, it just gains no price premium."""
    outcome = row.get("outcome")
    if outcome in ("Early access granted", "Early access renewed",
                   "ASMR I", "ASMR II", "ASMR III", "ASMR IV"):
        return True
    if outcome in ("Early access refused", "SMR insufficient"):
        return False
    # No SMR/ASMR in the metadata, but the opinion itself was against listing.
    if outcome == HAS_NO_RATING and re.search(
            r"\bunfavou?rable\b|\bd[ée]favorable\b", _decision_text(row)):
        return False
    return None


def has_ratings_text(row):
    smr, asmr = _substantive(row.get("SMR_rating")), _substantive(row.get("ASMR_rating"))
    parts = ([f"SMR: {smr}"] if smr else []) + ([f"ASMR: {asmr}"] if asmr else [])
    return " · ".join(parts) or None


def has_subtitle(frame):
    early = int(frame["_early_access"].sum())
    other = len(frame) - early
    parts = ([f"{early} early access"] if early else []) + (
        [f"{other} Transparency Committee / CEESP"] if other else [])
    return f"{len(frame):,} HAS decisions ({', '.join(parts)})"


def has_headlines(frame):
    out = []
    early = frame[frame["_early_access"]]
    if len(early):
        ok = int(early["outcome"].isin(["Early access granted", "Early access renewed"]).sum())
        out.append(("Early access granted", f"{ok:,}/{len(early):,}",
                    "Early-access decisions in this selection that granted access, including "
                    "renewals of an earlier authorisation."))
    asmr = frame[frame["_asmr"].notna()]
    if len(asmr):
        ok = int(asmr["_asmr"].isin(["I", "II", "III", "IV"]).sum())
        out.append(("ASMR I–IV", f"{ok:,}/{len(asmr):,}",
                    "Reimbursement opinions recognising some improvement in clinical benefit "
                    "(ASMR V = none)."))
    smr = frame[frame["_smr"].notna()]
    if len(smr):
        ok = int((smr["_smr"] != "Insufficient").sum())
        out.append(("Sufficient SMR", f"{ok:,}/{len(smr):,}",
                    "Opinions rating the actual clinical benefit sufficient for reimbursement "
                    "in at least one population."))
    return out


# ── Outcome families (charts) ────────────────────────────────────────────────
# Each agency's full outcome scale has 12–13 classes — past the ~7 at which
# colour can carry meaning, so the full scale is shown as a table and the
# charts group it into a few families. Colours are validated for colour-vision
# separation against Streamlit's own light (#ffffff) and dark (#0e1117)
# backgrounds, with a separate dark-mode step for each hue; 'no rating' is a
# recessive grey rather than a hue.

OUTCOME_FAMILIES = {
    "G-BA": [
        ("Added benefit", GBA_POSITIVE | {GBA_DEEMED}),
        ("Mixed by subgroup", {"Mixed by subgroup"}),
        ("No added benefit", {"No added benefit proven", "Lesser benefit"}),
    ],
    "HAS": [
        ("Improvement (ASMR I–IV)", {"ASMR I", "ASMR II", "ASMR III", "ASMR IV"}),
        ("No improvement (ASMR V)", {"ASMR V"}),
        ("SMR only, no ASMR", {"SMR sufficient, no ASMR recorded", "SMR mixed by population"}),
        ("SMR insufficient", {"SMR insufficient"}),
        ("Early access", {"Early access granted", "Early access renewed", "Early access refused",
                          "Early access — other"}),
    ],
}
FAMILY_NO_RATING = {"G-BA": "No rating (yet)", "HAS": "No rating recorded"}
FAMILY_COLORS = {
    "light": {
        "Added benefit": "#008300", "Mixed by subgroup": "#2a78d6", "No added benefit": "#e34948",
        "Improvement (ASMR I–IV)": "#008300", "No improvement (ASMR V)": "#e87ba4",
        "SMR only, no ASMR": "#4a3aa7", "SMR insufficient": "#e34948", "Early access": "#2a78d6",
        "No rating (yet)": "#a8a7a1", "No rating recorded": "#a8a7a1",
    },
    "dark": {
        "Added benefit": "#008300", "Mixed by subgroup": "#3987e5", "No added benefit": "#e66767",
        "Improvement (ASMR I–IV)": "#008300", "No improvement (ASMR V)": "#d55181",
        "SMR only, no ASMR": "#9085e9", "SMR insufficient": "#e66767", "Early access": "#3987e5",
        "No rating (yet)": "#62615c", "No rating recorded": "#62615c",
    },
}
# ASMR I–IV is an ordered scale: one green ramp, strongest step = ASMR I.
ASMR_RAMP = {"light": ["#0f5a1f", "#1d7a2e", "#2f9a42", "#5cbf6a"],
             "dark": ["#a3e0ab", "#74cc80", "#4cb45c", "#2f9a42"]}
SINGLE_SERIES = {"light": "#2a78d6", "dark": "#3987e5"}
NEUTRAL_GREY = {"light": "#a8a7a1", "dark": "#62615c"}


def family_order(agency):
    return [name for name, _ in OUTCOME_FAMILIES[agency]] + [FAMILY_NO_RATING[agency]]


def outcome_family(agency, outcome):
    for name, members in OUTCOME_FAMILIES[agency]:
        if outcome in members:
            return name
    return FAMILY_NO_RATING[agency]


def _theme_mode():
    """'dark' or 'light' — the viewer's current Streamlit theme."""
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


# ── Harmonised therapy areas ─────────────────────────────────────────────────
# One English vocabulary for all three bodies, close to NICE's own, so a
# checklist tick means the same thing on every page. G-BA files each
# assessment under a German Therapiegebiet; HAS under one or more French
# 'System/Specific' pairs, with cancers filed inside their body system (breast
# cancer under 'Sein') — so any HAS pair naming a cancer is read as Oncology
# first. HAS rows with no category (mostly pre-2011) fall back to the ATC code.

AREA_ORDER = [
    "Oncology", "Haematology", "Immunology / Inflammatory", "Infectious disease",
    "Endocrine / Metabolic", "Neurology", "Mental health", "Cardiovascular", "Respiratory",
    "Gastroenterology / Hepatology", "Renal / Urology", "Musculoskeletal", "Dermatology",
    "Ophthalmology", "Reproductive & sexual health", "Pain & inflammation",
    "Rare / Genetic diseases", "Other", "Not classified",
]
_FOLD_TABLE = str.maketrans({
    "à": "a", "á": "a", "â": "a", "ä": "a", "ã": "a", "å": "a", "ç": "c", "è": "e", "é": "e",
    "ê": "e", "ë": "e", "ì": "i", "í": "i", "î": "i", "ï": "i", "ñ": "n", "ò": "o", "ó": "o",
    "ô": "o", "ö": "o", "õ": "o", "ù": "u", "ú": "u", "û": "u", "ü": "u", "ý": "y", "ÿ": "y",
    "œ": "oe", "æ": "ae", "ß": "ss", "’": "'", "‘": "'", "´": "'", "β": "beta", "–": "-",
    "—": "-", " ": " ",
})


def _fold(value):
    """Lower-case, accent-free text, so 'Myélome', 'myelome' and 'MYÉLOME' match."""
    s = _text(value)
    return s.lower().translate(_FOLD_TABLE) if s else ""


def _fold_series(series, limit=None):
    s = series.map(_text).fillna("")
    if limit:
        s = s.str.slice(0, limit)
    return s.str.lower().str.translate(_FOLD_TABLE)


_GBA_AREA_EN = {
    "onkologische erkrankungen": "Oncology",
    "stoffwechselkrankheiten": "Endocrine / Metabolic",
    "infektionskrankheiten": "Infectious disease",
    "krankheiten des nervensystems": "Neurology",
    "krankheiten des blutes und der blutbildenden organe": "Haematology",
    "hauterkrankungen": "Dermatology",
    "krankheiten des muskel-skelett-systems": "Musculoskeletal",
    "krankheiten des atmungssystems": "Respiratory",
    "krankheiten des verdauungssystems": "Gastroenterology / Hepatology",
    "herz-kreislauf-erkrankungen": "Cardiovascular",
    "augenerkrankungen": "Ophthalmology",
    "krankheiten des urogenitalsystems": "Renal / Urology",
    "psychische erkrankungen": "Mental health",
    "koloniestimulierende faktoren": "Haematology",
    "sonstiges": "Other",
}
_HAS_SYSTEM_EN = {
    "douleur - inflammation": "Pain & inflammation",
    "peau et tissu conjonctif": "Dermatology",
    "appareil digestif": "Gastroenterology / Hepatology",
    "maladies genetiques, rares, congenitales": "Rare / Genetic diseases",
    "infections": "Infectious disease",
    "appareil respiratoire": "Respiratory",
    "sang et lymphe": "Haematology",
    "metabolisme et systeme endocrinien": "Endocrine / Metabolic",
    "appareil genital": "Reproductive & sexual health",
    "grossesse et reproduction": "Reproductive & sexual health",
    "sein": "Reproductive & sexual health",
    "appareil locomoteur": "Musculoskeletal",
    "systeme immunitaire": "Immunology / Inflammatory",
    "coeur": "Cardiovascular",
    "vaisseaux sanguins": "Cardiovascular",
    "oeil": "Ophthalmology",
    "troubles mentaux et comportementaux": "Mental health",
    "systeme nerveux": "Neurology",
    "systeme urinaire": "Renal / Urology",
    "cancers - divers": "Oncology",
    "bouche et dents": "Other",
    "iatrogenie - intoxications": "Other",
    "orl": "Other",
    "handicap": "Other",
}
# English labels already in the workbook (early tester rows), by first word.
_ENGLISH_AREA_EN = {
    "oncology": "Oncology", "cancer": "Oncology", "haematology": "Haematology",
    "hematology": "Haematology", "immunology": "Immunology / Inflammatory",
    "infectious": "Infectious disease", "endocrine": "Endocrine / Metabolic",
    "metabolic": "Endocrine / Metabolic", "neurology": "Neurology", "mental": "Mental health",
    "cardiovascular": "Cardiovascular", "respiratory": "Respiratory",
    "gastroenterology": "Gastroenterology / Hepatology", "renal": "Renal / Urology",
    "musculoskeletal": "Musculoskeletal", "dermatology": "Dermatology",
    "ophthalmology": "Ophthalmology", "rare": "Rare / Genetic diseases",
}
# First matching ATC prefix wins, so the specific groups come before their letter.
_ATC_AREA_RULES = [
    ("L01", "Oncology"), ("L02", "Oncology"), ("L03", "Immunology / Inflammatory"),
    ("L04", "Immunology / Inflammatory"), ("A10", "Endocrine / Metabolic"),
    ("A11", "Endocrine / Metabolic"), ("A12", "Endocrine / Metabolic"),
    ("A16", "Rare / Genetic diseases"), ("A", "Gastroenterology / Hepatology"),
    ("B05", "Other"), ("B", "Haematology"), ("C", "Cardiovascular"), ("D", "Dermatology"),
    ("G04", "Renal / Urology"), ("G", "Reproductive & sexual health"),
    ("H", "Endocrine / Metabolic"), ("J", "Infectious disease"), ("P", "Infectious disease"),
    ("M", "Musculoskeletal"), ("N01", "Pain & inflammation"), ("N02", "Pain & inflammation"),
    ("N05", "Mental health"), ("N06", "Mental health"), ("N07B", "Mental health"),
    ("N", "Neurology"), ("R", "Respiratory"), ("S01", "Ophthalmology"), ("S", "Other"),
    ("V", "Other"),
]
_ATC_CODE = re.compile(r"\b([A-Z]\d{2}[A-Z]{0,2}\d{0,2})\b")


def _english_area(text):
    first = re.split(r"[\s/,(]+", _fold(text), maxsplit=1)[0]
    return _ENGLISH_AREA_EN.get(first)


def therapy_areas(agency, raw_area, atc=None):
    """
    (primary area, every area) in the shared English vocabulary.

    G-BA: the trailing parenthetical Therapiegebiet — 'Melanom (onkologische
    Erkrankungen)' → Oncology. HAS: each 'System/Specific' pair, with any pair
    that names a cancer read as Oncology; Oncology is the primary area whenever
    it's among them. No category at all → the ATC code, if any.
    """
    text = _text(raw_area)
    areas = []
    if text and agency == "G-BA":
        m = re.search(r"\(([^()]+)\)\s*$", text)
        group = _fold(m.group(1)) if m else _fold(text)
        area = _GBA_AREA_EN.get(group) or _english_area(text)
        areas.append(area or "Other")
    elif text and agency == "HAS":
        for pair in text.split(";"):
            folded = _fold(pair).strip()
            if not folded:
                continue
            system = folded.split("/")[0].strip()
            if "cancer" in folded:
                area = "Oncology"
            else:
                area = _HAS_SYSTEM_EN.get(system) or _english_area(pair) or "Other"
            if area not in areas:
                areas.append(area)
    elif text:
        areas.append(_english_area(text) or "Other")
    if not areas and atc:
        m = _ATC_CODE.search(str(atc).upper())
        if m:
            code = m.group(1)
            areas.append(next((a for p, a in _ATC_AREA_RULES if code.startswith(p)), "Other"))
    if not areas:
        return "Not classified", ("Not classified",)
    primary = "Oncology" if "Oncology" in areas else areas[0]
    return primary, tuple(areas)


# ── Procedure types, condition labels, orphan status ─────────────────────────

def has_procedure_group(value):
    """HAS records ~720 different free-text procedure names; these are the eight
    kinds of procedure behind them."""
    t = _fold(value)
    if not t:
        return "Not recorded"
    if "acces precoce" in t or "early access" in t:
        return "Early access"
    if re.search(r"extensions? d.?indications?", t):
        return "Extension of indication"
    if "renouvellement" in t[:60]:
        return "Renewal"
    if "reevaluation" in t or "nouvel examen" in t or "reexamen" in t:
        return "Re-evaluation"
    if "radiation" in t:
        return "Delisting"
    if "modification" in t:
        return "Label or listing change"
    if "inscription" in t:
        return "First listing"
    return "Other"


HAS_PROCEDURE_ORDER = ["First listing", "Extension of indication", "Early access",
                       "Re-evaluation", "Renewal", "Label or listing change", "Delisting",
                       "Other", "Not recorded"]
GBA_PROCEDURE_ORDER = ["Benefit assessment", "New indication", "Re-assessment"]


def gba_procedure_group(row):
    t = _fold(row.get("indication"))
    if re.search(r"neubewertung|erneute (?:nutzen)?bewertung|fristablauf"
                 r"|neuer wissenschaftlicher erkenntnisse|uberschreitung", t):
        return "Re-assessment"
    if "neues anwendungsgebiet" in t:
        return "New indication"
    return "Benefit assessment"


def condition_label(agency, row):
    """A short name for the condition, for tables. G-BA: the disease in its
    therapy-area tag ('Mammakarzinom'); HAS: the condition in the opinion title
    ('COLUMVI (glofitamab) - Lymphome diffus à grande cellule B'), else the
    specific part of its category."""
    if agency == "G-BA":
        area = _text(row.get("therapeutic_area")) or ""
        if re.search(r"\([^()]+\)\s*$", area):
            return re.sub(r"\s*\([^()]*\)\s*$", "", area).strip() or area
        # No German tag (early English rows): the indication, trimmed.
        return _shorten(_text(row.get("indication")) or area, 80)
    title = _text(row.get("source_title")) or ""
    m = re.search(r"\)\s+-\s+(.+)$", title)
    if m:
        return m.group(1).strip()
    area = _text(row.get("therapeutic_area"))
    if area:
        first = area.split(";")[0]
        return first.split("/")[-1].strip()
    return ""


def orphan_flag(value):
    tokens = set(re.findall(r"[a-z0-9]+", _fold(value)))
    if tokens & {"ja", "yes", "1", "true"}:
        return "Yes"
    if tokens & {"nein", "no", "0", "false"}:
        return "No"
    return None
