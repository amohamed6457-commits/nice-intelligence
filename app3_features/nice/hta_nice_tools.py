"""NICE helpers: guidance status, similarity scoring, ICER labels, the NICE chat, rejection themes and the PDF export."""
import io
import re
import requests
import pandas as pd
from collections import Counter
from datetime import date
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from hta_companions import nice_sections
from hta_data import NOT_AFFILIATED, PRODUCT_NAME


def _guidance_status_category(text):
    """
    Bucket the free-text current_guidance_status into something filterable.

    The field is unstructured (~90 distinct one-off strings like 'Replaced
    by TA375' or 'Guidance withdrawn because...'), so this only classifies
    on keyword presence — it doesn't attempt to extract the replacement ID.
    Rows never checked for this stay 'Not checked' rather than being
    assumed current, since that's a materially different claim.
    """
    if pd.isna(text):
        return "Not checked"
    t = str(text).lower()
    if "no separate supersession" in t:
        return "Current"
    if any(k in t for k in ("replaced", "superseded", "withdrawn", "incorporated", "moved to static")):
        return "Replaced / withdrawn"
    return "Current"


# Similarity scoring

SIMILARITY_WEIGHTS = {
    "therapeutic_area": ("Disease area", 30),
    "mechanism": ("Mechanism of action", 20),
    "line_of_therapy": ("Line of therapy", 15),
    "comparator_type": ("Comparator type", 15),
    "biomarker": ("Biomarker", 10),
    "appraisal_type": ("Appraisal type", 5),
    "orphan_status": ("Orphan status", 5),
    "patient_population_size": ("Population size", 5)
}
RECENCY_MAX_POINTS = 5

FIELD_MAP = {
    "therapeutic_area": "therapeutic_area",
    "mechanism": "mechanism_of_action",
    "line_of_therapy": "line_of_therapy",
    "comparator_type": "comparator_type",
    "biomarker": "biomarker",
    "appraisal_type": "appraisal_type",
    "orphan_status": "orphan_status",
    "patient_population_size": "patient_population_size"
}


def calculate_similarity_score(query, candidate_row, dataset_max_year=None):
    """
    Weighted similarity (0-100) between a hypothetical drug profile and a
    historical appraisal, using structured tags where both sides have them.

    Factors the query didn't specify are skipped entirely rather than
    counted as misses. A small recency component breaks ties inside a
    coarse categorical cluster without inventing precision.

    Returns (score, breakdown, max_possible, same_drug).
    """

    def _val(x):
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return None
        s = str(x).strip()
        return s if s and s.lower() != "not specified" else None

    score = 0
    max_possible = 0
    breakdown = []

    for key, (label, weight) in SIMILARITY_WEIGHTS.items():
        field = FIELD_MAP[key]
        q_val = _val(query.get(field))
        c_val = _val(candidate_row.get(field))

        if q_val is None:
            continue

        if c_val is None:
            breakdown.append(
                {"label": label, "weight": weight, "status": "not_available", "points": 0}
            )
            continue

        max_possible += weight
        if q_val.lower() == c_val.lower():
            score += weight
            breakdown.append(
                {"label": label, "weight": weight, "status": "match", "points": weight}
            )
        else:
            breakdown.append(
                {"label": label, "weight": weight, "status": "no_match", "points": 0}
            )

    if max_possible == 0:
        return None, breakdown, 0, False

    candidate_year = candidate_row.get("year_start")
    if dataset_max_year and pd.notna(candidate_year):
        year_gap = max(dataset_max_year - int(candidate_year), 0)
        recency_points = round(max(RECENCY_MAX_POINTS - (year_gap * 0.3), 0), 1)
        max_possible += RECENCY_MAX_POINTS
        score += recency_points
        breakdown.append(
            {
                "label": "Recency",
                "weight": RECENCY_MAX_POINTS,
                "status": "match" if recency_points >= RECENCY_MAX_POINTS * 0.7 else "no_match",
                "points": recency_points,
            }
        )

    same_drug = False
    query_drug = query.get("_drug_name")
    if query_drug:
        cand = str(candidate_row.get("drug_name", "")).strip().lower()
        q = query_drug.strip().lower()
        same_drug = bool(q) and (q in cand or cand in q)

    pct = round(score / max_possible * 100, 1) if max_possible > 0 else None
    return pct, breakdown, max_possible, same_drug


def has_tag_coverage(similar_df):
    if "mechanism_of_action" not in similar_df.columns:
        return False
    return similar_df["mechanism_of_action"].notna().sum() > 0


# Keyword resolution

SEARCH_SYNONYMS = {
    "non-small cell lung cancer": "lung",
    "non small cell lung cancer": "lung",
    "small cell lung cancer": "lung",
    "multiple myeloma": "myeloma",
    "colorectal cancer": "colorectal",
    "bowel cancer": "colorectal",
    "breast cancer": "breast",
    "ulcerative colitis": "colitis",
    "rheumatoid arthritis": "rheumatoid",
    "crohn's": "crohn",
    "crohns": "crohn",
    "nsclc": "lung",
    "sclc": "lung",
    "crc": "colorectal",
    "tnbc": "breast",
    "mbc": "breast",
    "ibd": "colitis",
    "uc": "colitis",
    "cll": "lymphocytic",
    "cml": "leukaemia",
    "ra": "rheumatoid",
}


def resolve_keyword(keyword):
    """
    Map an indication keyword onto a term that actually appears in the
    data. The previous build used a plain dict lookup, so anything but a
    bare token fell straight through: 'NSCLC' resolved to 'lung' and
    returned 96 rows, but 'Advanced NSCLC' — the app's own placeholder
    text — resolved to nothing and returned zero.

    Longest phrases are tested first so 'small cell lung cancer' isn't
    shadowed by a shorter key.
    """
    if not keyword:
        return "", None
    cleaned = re.sub(r"\s+", " ", keyword.strip().lower())
    if not cleaned:
        return "", None

    if cleaned in SEARCH_SYNONYMS:
        return SEARCH_SYNONYMS[cleaned], cleaned

    for term in sorted(SEARCH_SYNONYMS, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", cleaned):
            return SEARCH_SYNONYMS[term], term

    return cleaned, None


# Grounded chat over the retrieved comparator set

CHAT_MODEL = "claude-sonnet-5"
CHAT_MAX_TURNS = 8
CHAT_MAX_CONTEXT_ROWS = 60   # safety ceiling only — normally the full retrieved set
CHAT_FIELD_CHARS_FULL = 400  # per-field budget for small sets
CHAT_FIELD_CHARS_TIGHT = 250 # per-field budget once the set gets large

CHAT_SYSTEM_PROMPT = """You are answering questions about a specific, already-retrieved set \
of NICE Technology Appraisal precedents for a market access consultant. You are NOT a general \
NICE or market-access assistant.

Rules, no exceptions:
1. Answer ONLY using the appraisal data provided below. Do not use outside knowledge of NICE, \
drugs, or clinical practice beyond what's in this context, even if you know it.
2. If the retrieved appraisals don't contain enough information to answer, say so plainly — \
never fill the gap with a plausible-sounding guess.
3. Never state a numeric ICER, cost, or percentage that isn't explicitly present in the data below.
4. When you draw a conclusion, name which appraisal(s) it comes from (by TA ID) so it can be \
checked against the source.
5. Keep answers short and direct — a consultant is scanning this, not reading an essay.
6. This is a descriptive summary of retrieved precedent, not a prediction of a NICE decision. \
If asked to predict an outcome, say that's outside what this data can support."""

# Extends rule 4 (cite by TA ID) down to section level when committee
# discussion sections are present in the context.
CHAT_SYSTEM_PROMPT += nice_sections.CITATION_RULES

def classify_historical_icer(row):
    lower = row.get("icer_lower")
    upper = row.get("icer_upper")

    if pd.isna(lower):
        return "not_reported"

    note = str(row.get("icer_evidence_note") or "").lower()
    same_value = pd.isna(upper) or float(upper) == float(lower)

    # Strong evidence that the values are scenarios/sensitivity analyses
    if any(term in note for term in (
        "scenario",
        "sensitivity",
        "alternative survival",
        "exploration",
    )):
        return "scenario_point" if same_value else "scenario_range"

    if same_value:
        return "point_estimate"

    # Multiple published estimates, but not necessarily a scenario range
    if any(term in note for term in (
        "ranged from",
        "probabilistic",
        "deterministic",
        "most plausible",
        " versus ",
    )):
        return "reported_range"

    # We have lower + upper, but cannot safely claim what they represent
    return "range_basis_unconfirmed"


ICER_TYPE_LABELS = {
    "point_estimate": "Point estimate",
    "scenario_point": "Scenario / indicative estimate",
    "scenario_range": "Scenario / sensitivity range",
    "reported_range": "Reported range / multiple estimates",
    "range_basis_unconfirmed": "Reported range — basis not confirmed",
    "not_reported": "Not reported",
}


def format_historical_icer(row, include_type=True):
    kind = classify_historical_icer(row)

    if kind == "not_reported":
        return "Not reported"

    lower = float(row.get("icer_lower"))
    upper = row.get("icer_upper")

    if pd.isna(upper) or float(upper) == lower:
        value = f"£{lower:,.0f}/QALY"
    else:
        value = f"£{lower:,.0f}–£{float(upper):,.0f}/QALY"

    if include_type:
        return f"{ICER_TYPE_LABELS[kind]}: {value}"

    return value

def build_chat_context(similar_df, drug_name, indication, icer_provided, cost_display,
                       threshold, comparator):
    """
    Structured context for the chat model, covering the WHOLE retrieved set
    rather than a fixed top-10 slice.

    The previous 10-row cap was invisible from the UI: a query showing 28
    similar appraisals was answered from the first 10, so any question about
    the wider pattern ("what drives rejections here?") was silently answered
    from a third of the evidence. CHAT_MAX_CONTEXT_ROWS is now a cost ceiling,
    not an editorial choice, and per-field text is tightened as the set grows
    so a large retrieval doesn't blow up the prompt.
    """
    rows = similar_df.head(CHAT_MAX_CONTEXT_ROWS)
    field_chars = CHAT_FIELD_CHARS_FULL if len(rows) <= 20 else CHAT_FIELD_CHARS_TIGHT

    query_label = drug_name if drug_name else "an unnamed hypothetical product"
    icer_line = (f"Submitted ICER {cost_display}/QALY vs a £{threshold:,}/QALY reference "
                 f"threshold." if icer_provided else
                 "No ICER submitted — this is a precedent/analogue search only.")

    # Decision mix up front so pattern questions can be answered from the
    # whole set without the model having to tally rows itself.
    counts = similar_df["decision_simple"].value_counts()
    mix = ", ".join(f"{k}: {v}" for k, v in counts.items())

    truncated = len(similar_df) - len(rows)
    coverage = (f"Retrieved precedent — all {len(rows)} appraisals in this set:"
                if truncated <= 0 else
                f"Retrieved precedent ({len(rows)} of {len(similar_df)}; "
                f"{truncated} omitted for length — say so if a question needs them):")

    blocks = [
        f"Hypothetical query: {query_label} for {indication}. {icer_line} "
        f"Comparator: {comparator or 'not specified'}.",
        f"Decision mix across the full retrieved set ({len(similar_df)}): {mix}.",
        "",
        coverage,
    ]
    for _, row in rows.iterrows():
        parts = [f"[{row['appraisal_id']}] {row['drug_name']} — {row['indication']} "
                 f"— Decision: {row['decision_simple']} ({row.get('year_label', '')})"]
        for label, col in [
            ("Rejection reasoning", "rejection_reasoning"),
            ("Detail", "detailed_reasoning"),
            ("Restriction", "restriction_note"),
            ("ICER position", "icer_evidence_note"),
            ("Committee comment", "original_nice_comment"),
        ]:
            val = row.get(col)
            if pd.notna(val) and str(val).strip().lower() not in ("", "not specified", "not applicable"):
                parts.append(f"  {label}: {str(val)[:field_chars]}")
        if pd.notna(row.get("icer_lower")):
            parts.append(f"  Reported ICER: {format_historical_icer(row)}")
        blocks.append("\n".join(parts))
    return "\n\n".join(blocks)


def ask_chat(api_key, context, history, question, system_prompt=None):
    """
    One grounded turn. Returns (answer_text, error_message) — exactly one
    is None. Uses the raw HTTP API rather than a client library, since it's
    the only Anthropic call this app makes and keeps the dependency list
    unchanged. system_prompt defaults to the NICE prompt; the G-BA and HAS
    views pass their own.
    """
    messages = list(history) + [{"role": "user", "content": question}]
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": CHAT_MODEL,
                "max_tokens": 2000,
                "system": ((system_prompt or CHAT_SYSTEM_PROMPT)
                           + "\n\n--- Retrieved precedent data ---\n" + context),
                "messages": messages,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return text.strip() or "No response text returned.", None
    except requests.exceptions.HTTPError as e:
        if resp.status_code == 401:
            return None, "API key was rejected — check it's correctly set in Streamlit secrets."
        if resp.status_code == 429:
            return None, "Rate limited — wait a moment and try again."
        return None, f"API error ({resp.status_code})."
    except requests.exceptions.RequestException:
        return None, "Couldn't reach the API — check your connection and try again."


# Reasoning synthesis

RESEARCH_QUESTIONS_BY_THEME = {
    "Comparator did not reflect NHS practice": [
        "Does the comparator reflect current NHS practice?",
        "Would the cost-effectiveness result change against the most relevant NHS comparator?",
    ],

    "Treatment effect waning / durability uncertainty": [
        "How durable is the treatment effect over longer follow-up?",
        "How sensitive are cost-effectiveness results to assumptions about treatment-effect waning?",
    ],

    "Population mismatch with retrieved precedent": [
        "Is the available evidence representative of the target patient population?",
        "Do outcomes differ materially across population size or disease-severity groups?",
    ],

    "Immature survival / follow-up evidence": [
        "How do clinical outcomes change with longer follow-up?",
        "Does additional follow-up reduce uncertainty in survival estimates?",
    ],

    "Insufficient clinical-effectiveness evidence": [
        "What additional clinical evidence is needed to establish comparative effectiveness?",
    ],

    "Indirect treatment comparison uncertainty": [
        "How robust are the results to alternative indirect-comparison methods or assumptions?",
    ],

    "Evidential or modelling uncertainty": [
        "Which model assumptions contribute most to decision uncertainty?",
    ],

    "Utility value uncertainty": [
        "How sensitive are results to alternative health-state utility estimates?",
    ],

    "Long-term extrapolation uncertainty": [
        "How sensitive are results to alternative long-term extrapolation assumptions?",
    ],

    "Survival benefit not established": [
        "Is there sufficient evidence to establish a long-term survival benefit?",
    ],

    "Treatment duration assumptions unsupported": [
        "What treatment duration is supported by the available evidence?",
    ],

    "Stopping rule assumptions unsupported": [
        "How do alternative stopping-rule assumptions affect cost effectiveness?",
    ],

    "Cost-effectiveness exceeded acceptable NHS value": [
        "Which assumptions or cost drivers contribute most to the unfavourable cost-effectiveness result?",
    ],

    "Restricted to a narrower subgroup": [
        "Which patient subgroup is most likely to benefit and be cost effective?",
    ],
}

THEME_TAGS = [
    ("cost effectiveness / value for money", "💰", "Cost-effectiveness exceeded acceptable NHS value"),
    ("appropriate use of nhs resources", "💰", "Cost-effectiveness exceeded acceptable NHS value"),
    ("immature", "⚠️", "Immature survival / follow-up evidence"),
    ("insufficient evidence", "⚠️", "Insufficient clinical-effectiveness evidence"),
    ("no direct evidence", "⚠️", "Insufficient clinical-effectiveness evidence"),
    ("indirect comparison", "⚠️", "Indirect treatment comparison uncertainty"),
    ("indirect treatment comparison", "⚠️", "Indirect treatment comparison uncertainty"),
    ("uncertain", "⚠️", "Evidential or modelling uncertainty"),
    ("utility", "⚠️", "Utility value uncertainty"),
    ("comparator", "⚠️", "Comparator did not reflect NHS practice"),
    ("subgroup", "⚠️", "Restricted to a narrower subgroup"),
    ("extrapolation", "⚠️", "Long-term extrapolation uncertainty"),
    ("survival", "⚠️", "Survival benefit not established"),
    ("treatment duration", "⚠️", "Treatment duration assumptions unsupported"),
    ("stopping rule", "⚠️", "Stopping rule assumptions unsupported"),
    # Waning treatment
    ("duration of treatment effect", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("long-term relative treatment effect", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("duration of gene-therapy benefit", "⚠️", "Treatment effect waning / durability uncertainty"),
    ("durability", "⚠️", "Treatment effect waning / durability uncertainty"),
]

FALLBACK_CONCERN = "Specific concerns not itemised in source text — see full guidance"

def research_questions_from_themes(patterns):
    questions = []

    for theme, _count in patterns:
        questions.extend(RESEARCH_QUESTIONS_BY_THEME.get(theme, []))

    return list(dict.fromkeys(questions))

WANING_KEYWORDS = [
    "duration of treatment effect",
    "long-term relative treatment effect",
    "duration of gene-therapy benefit",
    "durability",
]


def extract_severity(text):
    if not text:
        return None

    text = str(text).lower()

    for severity in [
        "moderately severe",
        "severe",
        "moderate",
        "mild",
    ]:
        if severity in text:
            return severity

    return None

def synthesise_themes(rejected_df, query_profile=None, all_comparables=None, indication=None, max_examples=8):
    """Theme -> (count, supporting appraisal_ids) across a set of appraisals."""
    has_detail = "detailed_reasoning" in rejected_df.columns
    texts_with_ids = []
    for _, row in rejected_df.head(max_examples).iterrows():
        text = (
            row.get("detailed_reasoning")
            if has_detail and pd.notna(row.get("detailed_reasoning"))
            else row.get("rejection_reasoning")
        )
        texts_with_ids.append(
            (str(text).lower() if pd.notna(text) else "", row.get("appraisal_id", "?"))
        )

    total = len(texts_with_ids)
    if total == 0:
        return [], 0, {}

    seen_labels = {}
    theme_sources = {}
    for key, emoji, label in THEME_TAGS:
        matching = [aid for t, aid in texts_with_ids if key in t]
        if not matching:
            continue
        if label not in seen_labels or len(matching) > seen_labels[label][1]:
            seen_labels[label] = (emoji, len(matching))
            theme_sources[label] = matching
        elif label in theme_sources:
            theme_sources[label] = list(dict.fromkeys(theme_sources[label] + matching))
    
        # NEW — structured population mismatch
    if query_profile:
        user_population = query_profile.get("patient_population_size")
        if (user_population and user_population != "Not specified" and "patient_population_size" in rejected_df.columns):
            mismatched_ids = []
            for _, row in rejected_df.head(max_examples).iterrows():
                appraisal_population = row.get("patient_population_size")
                if (pd.notna(appraisal_population) 
                    and str(appraisal_population).strip()
                    and str(appraisal_population).lower() != "not specified"
                    and str(appraisal_population).strip().lower()
                    != str(user_population).strip().lower()):
                    mismatched_ids.append(row.get("appraisal_id", "?"))
            if mismatched_ids:
                label = "Population mismatch with retrieved precedent"
                seen_labels[label] = ("⚠️",len(mismatched_ids))
                theme_sources[label] = mismatched_ids
 # NEW — disease severity mismatch
    if indication and all_comparables is not None:
        user_severity = extract_severity(indication)

        if user_severity:
            severity_mismatches = []

            for _, row in all_comparables.head(max_examples).iterrows():
                appraisal_severity = extract_severity(row.get("indication"))

                if (
                    appraisal_severity
                    and appraisal_severity != user_severity
                ):
                    severity_mismatches.append(
                        row.get("appraisal_id", "?")
                    )

            if severity_mismatches:
                label = "Population mismatch with retrieved precedent"

                existing_sources = theme_sources.get(label, [])

                combined_sources = list(dict.fromkeys(
                    existing_sources + severity_mismatches
                ))

                seen_labels[label] = (
                    "⚠️",
                    len(combined_sources)
                )

                theme_sources[label] = combined_sources


    # NEW — treatment-effect waning across ALL retrieved comparables
    if all_comparables is not None:
        waning_matches = []

        for _, row in all_comparables.iterrows():
            detailed = row.get("detailed_reasoning")
            rejection = row.get("rejection_reasoning")

            text = " ".join([
                str(detailed) if pd.notna(detailed) else "",
                str(rejection) if pd.notna(rejection) else "",
            ]).lower()

            if any(keyword in text for keyword in WANING_KEYWORDS):
                waning_matches.append(
                    row.get("appraisal_id", "?")
                )

        if waning_matches:
            label = "Treatment effect waning / durability uncertainty"

            seen_labels[label] = (
                "⚠️",
                len(waning_matches)
            )

            theme_sources[label] = list(
                dict.fromkeys(waning_matches)
            )
    ranked = sorted(seen_labels.items(), key=lambda x: x[1][1], reverse=True)
    return ranked, total, theme_sources


def structure_reasoning_card(row, has_detail_col):
    """Split one rejection into conclusion / concerns / ICER line."""
    conclusion = None
    if has_detail_col and pd.notna(row.get("primary_reason_category")):
        conclusion = row["primary_reason_category"]

    raw = (
        row.get("detailed_reasoning")
        if has_detail_col and pd.notna(row.get("detailed_reasoning"))
        else row.get("rejection_reasoning")
    )
    raw = str(raw) if pd.notna(raw) else ""
    lower = raw.lower()

    if not conclusion:
        if "appropriate use of nhs resources" in lower or "value for money" in lower:
            conclusion = (
                "Not recommended because the incremental health benefit did not "
                "justify the additional NHS cost"
            )
        elif "insufficient" in lower or "no direct evidence" in lower:
            conclusion = "Not recommended due to insufficient clinical-effectiveness evidence"
        else:
            conclusion = "Not recommended (see full committee guidance for stated reason)"

    concerns = []
    if has_detail_col and pd.notna(row.get("secondary_factors")):
        concerns = [f.strip() for f in str(row["secondary_factors"]).split(";") if f.strip()]
    if not concerns:
        for token, label in [
            ("immature", "Immature clinical/survival evidence"),
            ("uncertain", "Evidential or modelling uncertainty"),
            ("utility", "Utility value uncertainty"),
            ("comparator", "Comparator concerns"),
        ]:
            if token in lower:
                concerns.append(label)
        if not concerns:
            concerns.append(FALLBACK_CONCERN)

    # Prefer the curated evidence note over regex-scraping the prose.
    icer_line = None
    note = row.get("icer_evidence_note")

    if pd.notna(row.get("icer_lower")):
        icer_line = format_historical_icer(row)

        if pd.notna(note) and str(note).strip().lower() not in ("", "not specified"):
            icer_line += f" — {str(note).strip()}"

    elif pd.notna(note) and str(note).strip().lower() not in ("", "not specified"):
        icer_line = str(note).strip()

    elif "no publishable numeric icer" in lower or "no publishable icer" in lower:
        icer_line = "No publishable ICER available"

    elif "£" in raw:
        matches = re.findall(r"£[\d,]+(?:\s*per\s*QALY|/QALY)?", raw)
        icer_line = "; ".join(dict.fromkeys(matches[:3])) if matches else None

    return {
        "conclusion": conclusion,
        "concerns": concerns,
        "icer_line": icer_line or "Not reported in source text",
        "raw": raw,
    }


def build_concern_frequency(rejected_df, has_detail_col, max_rows=15):
    cards = [
        (row, structure_reasoning_card(row, has_detail_col))
        for _, row in rejected_df.head(max_rows).iterrows()
    ]
    counter = Counter()
    for _, card in cards:
        for c in set(card["concerns"]):
            counter[c] += 1
    return cards, counter, len(cards)


def split_shared_unique(card_concerns, counter, sample_size):
    """Split one appraisal's concerns into shared vs unique across the set."""
    shared, unique = [], []
    for c in card_concerns:
        if c == FALLBACK_CONCERN:
            continue
        if counter.get(c, 1) > 1:
            shared.append((c, counter[c]))
        else:
            unique.append(c)
    return shared, unique


# PDF report

def generate_assessment_pdf(
    drug_name, indication, estimated_cost, end_of_life, comparator, threshold,
    appraisal_type, total_similar, recommended_count, optimised_count,
    rejected_count, managed_count, terminated_count, approval_rate,
    similar, patterns, warnings_list, verdict, icer_provided, cost_display, research_questions
):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=1.5 * cm, leftMargin=1.5 * cm,
        topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )

    heading = ParagraphStyle("heading", fontSize=12, spaceAfter=4, spaceBefore=8,
                             fontName="Helvetica-Bold", textColor=colors.HexColor("#2c3e50"))
    body = ParagraphStyle("body", fontSize=9, spaceAfter=3, fontName="Helvetica", leading=12)
    small = ParagraphStyle("small", fontSize=8, spaceAfter=3, fontName="Helvetica",
                           textColor=colors.grey)

    verdict_color = (
        colors.HexColor("#27ae60") if "Likely" in verdict
        else colors.HexColor("#e67e22") if "Borderline" in verdict
        else colors.HexColor("#7f8c8d") if "Precedent" in verdict
        else colors.HexColor("#e74c3c")
    )

    content = []
    pdf_drug_label = drug_name if drug_name else f"Analogue search — {indication}"

    header = Table(
        [[
            Paragraph(f"<b>{pdf_drug_label}</b>", ParagraphStyle(
                "h", fontSize=16, fontName="Helvetica-Bold", textColor=colors.white)),
            Paragraph(
                f"Market Access Intelligence Report<br/><font size=9>{indication}</font>",
                ParagraphStyle("hr", fontSize=11, fontName="Helvetica",
                               textColor=colors.white, alignment=TA_RIGHT)),
        ]],
        colWidths=[9 * cm, 9 * cm],
    )
    header.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#2c3e50")),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    content.append(header)
    content.append(Spacer(1, 0.2 * cm))

    content.append(Paragraph(
        f"Generated: {date.today().strftime('%d %B %Y')}   |   "
        f"Comparator: {comparator or 'Not specified'}   |   "
        f"End of Life: {end_of_life}   |   CONFIDENTIAL", small))
    content.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.2 * cm))

    verdict_text = (
        "RISK SIGNAL: LOW - submitted ICER within reference threshold" if "Likely" in verdict
        else "RISK SIGNAL: MODERATE - submitted ICER exceeds threshold" if "Borderline" in verdict
        else "RISK SIGNAL: HIGH COMMERCIAL/PRICING RISK PATTERN" if "Commercial" in verdict
        else "PRECEDENT REFERENCE ONLY - no ICER submitted" if "Precedent" in verdict
        else "RISK SIGNAL: HIGH - submitted ICER substantially exceeds threshold"
    )
    vt = Table([[Paragraph(verdict_text, ParagraphStyle(
        "vb", fontSize=10, fontName="Helvetica-Bold", textColor=colors.white))]],
        colWidths=[18 * cm])
    vt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), verdict_color),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
    ]))
    content.append(vt)
    content.append(Spacer(1, 0.3 * cm))

    verdict_plain = {
        "High Commercial Risk": "high commercial/pricing risk",
        "Precedent Reference Only": "no ICER submitted — precedent reference only",
        "Likely Recommended": "low risk",
        "Borderline": "moderate risk",
        "Unlikely to be Recommended": "high risk",
    }.get(verdict, verdict.lower())

    content.append(Paragraph("Executive Summary", heading))
    if icer_provided:
        icer_summary = (
            f"The submitted ICER of {cost_display}/QALY sits "
            f"{((estimated_cost / threshold) - 1) * 100:+.0f}% relative to the "
            f"£{threshold:,}/QALY reference threshold, producing an initial risk "
            f"signal of <b>{verdict_plain}</b>."
        )
    else:
        icer_summary = (
            f"No ICER was submitted for this query, so this is a precedent reference "
            f"only (<b>{verdict_plain}</b>) rather than a threshold-based risk signal."
        )
    content.append(Paragraph(
        f"{pdf_drug_label} for {indication} has been benchmarked against {total_similar} NICE "
        f"technology appraisals retrieved by indication keyword match. {icer_summary} "
        f"Within the retrieved set, {approval_rate:.0f}% of appraisals were recommended or "
        f"optimised ({recommended_count} recommended, {optimised_count} optimised, "
        f"{rejected_count} not recommended) — this is descriptive of the retrieved precedent "
        f"only and is not a predicted probability of a NICE decision for this submission.",
        body))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.2 * cm))

    content.append(Paragraph("Economic Profile & Appraisal Landscape", heading))

    econ_data = [
        ["Parameter", "Value"],
        ["Estimated ICER", f"{cost_display}/QALY" if icer_provided else "Not provided"],
        ["WTP Threshold", f"£{threshold:,}/QALY"],
        ["Position vs Threshold",
         f"{((estimated_cost / threshold) - 1) * 100:+.0f}%" if icer_provided else "N/A"],
        ["Comparator", comparator or "Not specified"],
        ["End of Life", end_of_life],
        # Previously hardcoded to "STA" regardless of the user's selection.
        ["Appraisal Type", appraisal_type],
    ]

    def _pct(n):
        return f"{n / total_similar * 100:.0f}%" if total_similar > 0 else "N/A"

    # Terminated is included so the rows reconcile against Total Similar.
    landscape_data = [
        ["Decision", "Count", "%"],
        ["Recommended", str(recommended_count), _pct(recommended_count)],
        ["Optimised", str(optimised_count), _pct(optimised_count)],
        ["Not Recommended", str(rejected_count), _pct(rejected_count)],
        ["Managed Access", str(managed_count), _pct(managed_count)],
        ["Terminated", str(terminated_count), _pct(terminated_count)],
        ["Total Similar", str(total_similar), "100%"],
        ["Recommendation proportion", f"{approval_rate:.0f}%", ""],
    ]

    ts = TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ])

    econ_table = Table(econ_data, colWidths=[4.5 * cm, 4 * cm])
    econ_table.setStyle(ts)
    land_table = Table(landscape_data, colWidths=[4 * cm, 2 * cm, 2 * cm])
    land_table.setStyle(ts)

    two_col = Table([[econ_table, land_table]], colWidths=[9 * cm, 9 * cm])
    two_col.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(two_col)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))

    content.append(Paragraph("Similar NICE Appraisals (Top 10)", heading))
    sim_data = [["Drug", "Decision", "Indication", "Year", "TA ID", "Historical ICER"]]
    for _, row in similar.head(10).iterrows():
        sim_data.append([
            str(row["drug_name"])[:16],
            str(row["decision_simple"]),
            str(row["indication"])[:30],
            str(row.get("year_label", row.get("year", ""))),
            str(row["appraisal_id"]),
            format_historical_icer(row)
            if pd.notna(row.get("icer_lower"))
            else "Not reported",
        ])
    sim_table = Table(
    sim_data,
    colWidths=[
        2.8 * cm,
        2.6 * cm,
        5.2 * cm,
        1.5 * cm,
        1.5 * cm,
        4.4 * cm,
    ])
    sim_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
    ]))
    content.append(sim_table)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))

    content.append(Paragraph("Rejection Risk Analysis & Contextual Considerations", heading))

    if patterns:
        pat_data = [["Rejection Theme", "Freq"]] + [[p, str(c)] for p, c in patterns]
        pat_table = Table(pat_data, colWidths=[6.5 * cm, 1.5 * cm])
        pat_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#c0392b")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.HexColor("#fdf2f2"), colors.white]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ]))
    else:
        pat_table = Paragraph("No common rejection patterns identified.", body)

    warn_rows = [[Paragraph(f"- {w}", small)] for w in warnings_list] or [
        [Paragraph("No major contextual concerns identified.", small)]
    ]
    warn_table = Table(warn_rows, colWidths=[9 * cm])
    warn_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef9e7")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#f39c12")),
    ]))

    two_col2 = Table([[pat_table, warn_table]], colWidths=[9 * cm, 9 * cm])
    two_col2.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(two_col2)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#bdc3c7")))
    content.append(Paragraph("Research Questions", heading))
    if research_questions:
        question_rows = [
            [Paragraph(f"{i + 1}. {question}", body)]
            for i, question in enumerate(research_questions)
        ]
    else:
        question_rows = [[
            Paragraph(
                "No specific research questions were generated because no matching "
                "risk themes were identified in the retrieved appraisal set.",
                body
            )
        ]]
    question_table = Table(
        question_rows,
        colWidths=[18 * cm]
    )
    question_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eaf4fb")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#2980b9")),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#d6eaf8")),
    ]))
    content.append(question_table)
    content.append(Spacer(1, 0.3 * cm))
    content.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#bdc3c7")))
    content.append(Spacer(1, 0.1 * cm))
    content.append(Paragraph(
        "Disclaimer: This report was generated automatically based on historical NICE appraisal "
        "data. It is intended as a preliminary intelligence tool only. Further economic "
        "modelling and expert review is strongly recommended before drawing conclusions or "
        f"making submission decisions. {NOT_AFFILIATED} "
        f"Generated by {PRODUCT_NAME} | "
        f"{date.today().strftime('%d %B %Y')}", small))

    doc.build(content)
    buffer.seek(0)
    return buffer
