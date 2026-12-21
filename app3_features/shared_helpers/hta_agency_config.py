"""Per-agency settings: methodology notes, chat prompts and AGENCY_CONFIG."""
from hta_outcomes import (
    asmr_level, gba_certainty, gba_favourable_with_status, gba_headlines,
    GBA_MD_COLORS, GBA_OUTCOME_ORDER, gba_outcome_with_status,
    GBA_PROCEDURE_ORDER, gba_subtitle, has_favourable, has_headlines,
    has_is_early_access, HAS_MD_COLORS, has_outcome_labelled,
    HAS_OUTCOME_ORDER, HAS_PROCEDURE_ORDER, has_ratings_text, has_subtitle,
    smr_level,
)


# ── Methodology text & chat prompts ──────────────────────────────────────────

GBA_METHODOLOGY = """
**What the G-BA decides.** Under AMNOG (§35a SGB V) the G-BA rates the *added clinical
benefit* of a new medicine against an **appropriate comparator therapy (zVT)** that the
G-BA itself specifies — normally after an IQWiG dossier assessment, written statements
and an oral hearing. The resolution feeds the price negotiation with the
GKV-Spitzenverband. It is not a cost-effectiveness judgement.

**How outcomes are shown.** The extent of added benefit is one of major, considerable,
minor, non-quantifiable, no added benefit proven, or lesser benefit. Each positive rating
carries a certainty of evidence (proof, indication or hint), and resolutions are often
split by patient subgroup. The *Outcome* column maps each resolution onto that scale,
using *Mixed by subgroup* where subgroups differ. The wording recorded in the workbook is
always shown alongside it. Procedures without an extent rating are named for why:
*In progress*, *Discontinued*, *Exempted from assessment*, *Added benefit deemed proven*
(reserve antibiotics under §35a(1c) SGB V, where no extent is rated) or *Concluded —
outcome not extracted* (a finished procedure whose resolution isn't in this extract).
Headline percentages count only assessments with a rating.

**Therapy areas and search.** Therapy areas use one English vocabulary for NICE, the G-BA
and HAS, mapped from the G-BA's own therapy-area tag. The resolutions describe conditions
in German, so English searches are translated (breast cancer → Mammakarzinom, myeloma →
Myelom); German terms work as typed.

**What doesn't carry over from the NICE view.** There is no ICER, willingness-to-pay
threshold or threshold-based risk signal here, because the G-BA doesn't assess
cost-effectiveness in this procedure. The closest headline to NICE's recommendation
proportion is **added benefit in at least one subgroup**, but the two aren't equivalent: a
medicine without added benefit stays reimbursable in Germany. The rating shapes its
negotiated price, which is anchored to the cost of the comparator therapy.
"""

HAS_METHODOLOGY = """
**What HAS decides.** The Transparency Committee (CT) rates **SMR**, the actual clinical
benefit, which informs whether a medicine is listed for reimbursement and at what rate. It
also rates **ASMR**, the improvement in clinical benefit from I (major) to V (none), which
informs the price negotiation with the CEPS. The CT's opinions are advisory: the ministry
decides listing and the health insurance union (UNCAM) sets the reimbursement rate. For
some products the CEESP adds an efficiency opinion with an ICER in €/QALY. HAS also decides
**early access** (accès précoce) for presumed-innovative medicines in serious, rare or
disabling diseases that have no appropriate treatment.

**How outcomes are shown.** Early-access decisions appear as granted, renewed or refused,
and reimbursement opinions by ASMR level (or *SMR insufficient*). Early-access decisions
carry no SMR/ASMR rating or ICER, so those fields read "Not assessed" rather than being
inferred. Opinions with no SMR or ASMR in the source metadata — mostly renewals, label
changes and delistings — show as *No SMR/ASMR recorded*.

**Therapy areas and search.** Therapy areas use one English vocabulary for NICE, the G-BA
and HAS, mapped from HAS's own categories. HAS files cancers under their body system (breast
cancer under *Sein*), so any category naming a cancer counts as Oncology; where HAS gives no
category (mostly opinions before 2011) the area comes from the ATC code. The opinions are
in French, so English searches are translated (myeloma → myélome, breast cancer → cancer du
sein); French terms work as typed.

**What doesn't carry over from the NICE view.** France has no explicit cost-effectiveness
threshold, so there's no threshold-based risk signal. Where a CEESP ICER exists it's
shown in €/QALY as published — never converted to £ or compared with NICE's threshold.
"""

_AGENCY_CHAT_RULES = """
Rules, no exceptions:
1. Answer ONLY using the {records} provided below. Do not use outside knowledge of {bodies}, \
drugs or clinical practice beyond what's in this context, even if you know it.
2. If the provided records don't contain enough information to answer, say so plainly — \
never fill the gap with a plausible-sounding guess.
3. {economics}
4. When you draw a conclusion, name which record(s) it comes from (by ID, e.g. {example_id}) \
so it can be checked against the source.
5. Keep answers short and direct — a consultant is scanning this, not reading an essay.
6. This is a descriptive summary of past decisions, not a prediction of {prediction}. If \
asked to predict an outcome, say that's outside what this data can support.
7. Where the data lists the same molecule's decision at another HTA body, you may compare \
them, but say that NICE, the G-BA and HAS answer different questions (cost-effectiveness, \
added clinical benefit, clinical benefit / early access), so a different outcome is not a \
contradiction."""

GBA_CHAT_PROMPT = (
    "You are answering questions about a specific, already-selected set of G-BA early "
    "benefit assessments (AMNOG, §35a SGB V) for a market access consultant. You are NOT "
    "a general G-BA, IQWiG or market-access assistant.\n"
    + _AGENCY_CHAT_RULES.format(
        records="assessment data",
        bodies="the G-BA, IQWiG, AMNOG price negotiations",
        economics=("The G-BA rates added clinical benefit against an appropriate comparator "
                   "therapy; it does not assess cost-effectiveness. Never state an ICER, "
                   "price, reimbursement amount or percentage that isn't explicitly present "
                   "in the data below."),
        example_id="D-1305",
        prediction="a G-BA resolution or a negotiated price",
    )
)

HAS_CHAT_PROMPT = (
    "You are answering questions about a specific, already-selected set of HAS decisions "
    "(early access decisions, Transparency Committee opinions with SMR/ASMR ratings and/or "
    "CEESP efficiency opinions) for a market access consultant. You are NOT a general HAS "
    "or market-access assistant.\n"
    + _AGENCY_CHAT_RULES.format(
        records="decision data",
        bodies="HAS, the Transparency Committee, the CEESP, CEPS pricing",
        economics=("Never state an SMR or ASMR level, ICER, price or percentage that isn't "
                   "explicitly present in the data below. Early access decisions carry no "
                   "SMR/ASMR rating; don't infer one."),
        example_id="AP607",
        prediction="a HAS decision or a negotiated price",
    )
)

CROSS_AGENCY_CAVEAT = (
    "Matched on active substance (including combination regimens), not on indication — "
    "check the indication before comparing outcomes. The bodies answer different questions: "
    "NICE weighs cost-effectiveness for the NHS, the G-BA rates added clinical benefit "
    "against a comparator it sets, and HAS rates clinical benefit (SMR/ASMR) and decides "
    "early access. A different outcome is expected, not a contradiction."
)


# ── Agency configuration ─────────────────────────────────────────────────────

AGENCY_CONFIG = {
    "G-BA": {
        "sheet": "G-BA_Recent",
        "slug": "gba",
        "title": "🇩🇪 G-BA Benefit Assessment Intelligence",
        "noun": "assessments",
        "noun_title": "Assessments",
        "detail_title": "📋 Assessment Detail",
        "search_examples": "'breast cancer', 'NSCLC', 'Mammakarzinom'",
        "language": "German",
        "condition_placeholder": "e.g. breast cancer, NSCLC, myeloma, Mammakarzinom",
        "procedure_order": GBA_PROCEDURE_ORDER,
        "source_label": "official G-BA resolutions and IQWiG assessments",
        "log_keyword": "G-BA",
        "extra_columns": ["comparator_therapy", "added_benefit_assessment", "ICER_EUR_per_QALY",
                          "procedure_status", "orphan_status"],
        "comparator_col": "comparator_therapy",
        "icer_lower_col": "ICER_EUR_per_QALY",
        "icer_upper_col": None,
        "outcome_fn": gba_outcome_with_status,
        "favourable_fn": gba_favourable_with_status,
        "derived": {"certainty": gba_certainty},
        "outcome_order": GBA_OUTCOME_ORDER,
        "outcome_md_colors": GBA_MD_COLORS,
        "subtitle_fn": gba_subtitle,
        "headlines_fn": gba_headlines,
        "show_recorded_decision": True,
        "table_extra": [("certainty", "Evidence certainty")],
        "detail_fields": [
            ("Added benefit (as recorded)", "added_benefit_assessment"),
            ("Evidence certainty", "certainty"),
            ("Appropriate comparator therapy (zVT)", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Economic evaluation", "ICER_status"),
        ],
        "synthesis_blocks": [
            {"title": "Appropriate comparator therapy (zVT) set by the G-BA",
             "cols": ["comparator"], "subset": "all",
             "caption": "The comparator the G-BA required for each assessment — the input that "
                        "most shapes a German dossier. Where it differs by subgroup, the "
                        "resolution lists each subgroup's comparator."},
            {"title": "Where an added benefit was found",
             "cols": ["added_benefit_assessment", "decision_reasoning"], "subset": "favourable",
             "caption": "Positive ratings, including mixed resolutions where at least one "
                        "subgroup received one.",
             "empty": "No positive rating in the current selection."},
            {"title": "Where no added benefit was proven",
             "cols": ["added_benefit_assessment", "decision_reasoning"], "subset": "unfavourable",
             "caption": "As recorded in the workbook. For the full rationale, open the G-BA "
                        "'Reasons for decision' (Tragende Gründe) linked in each assessment's "
                        "detail.",
             "empty": "No negative outcome in the current selection."},
            {"title": "Target population size",
             "cols": ["patient_population"], "subset": "all",
             "caption": "Patient numbers as stated in the G-BA resolution."},
        ],
        "chat_fields": [
            ("Assessment type", "assessment_type"),
            ("Appropriate comparator therapy", "comparator"),
            ("Added benefit", "added_benefit_assessment"),
            ("Evidence certainty", "certainty"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Economic evaluation", "ICER_status"),
        ],
        "chat_prompt": GBA_CHAT_PROMPT,
        "methodology_md": GBA_METHODOLOGY,
    },
    "HAS": {
        "sheet": "HAS_Recent",
        "slug": "has",
        "title": "🇫🇷 HAS Appraisal Intelligence",
        "noun": "decisions",
        "noun_title": "Decisions",
        "detail_title": "📋 Decision Detail",
        "search_examples": "'myeloma', 'lymphoma', 'cancer du sein'",
        "language": "French",
        "condition_placeholder": "e.g. myeloma, lung cancer, psoriasis, cancer du sein",
        "procedure_order": HAS_PROCEDURE_ORDER,
        "source_label": "official HAS decisions and Transparency Committee documents",
        "log_keyword": "HAS",
        "extra_columns": ["comparator", "SMR_rating", "ASMR_rating", "ICER_lower_EUR_per_QALY",
                          "ICER_upper_EUR_per_QALY", "current_status", "source_title",
                          "ATC_codes"],
        "comparator_col": "comparator",
        "icer_lower_col": "ICER_lower_EUR_per_QALY",
        "icer_upper_col": "ICER_upper_EUR_per_QALY",
        "outcome_fn": has_outcome_labelled,
        "favourable_fn": has_favourable,
        "derived": {
            "_early_access": has_is_early_access,
            "_smr": lambda r: smr_level(r.get("SMR_rating")),
            "_asmr": lambda r: asmr_level(r.get("ASMR_rating")),
            "_ratings": has_ratings_text,
        },
        "outcome_order": HAS_OUTCOME_ORDER,
        "outcome_md_colors": HAS_MD_COLORS,
        "subtitle_fn": has_subtitle,
        "headlines_fn": has_headlines,
        "show_recorded_decision": False,
        "table_extra": [("SMR_rating", "SMR"), ("ASMR_rating", "ASMR")],
        "detail_fields": [
            ("SMR", "SMR_rating"),
            ("ASMR", "ASMR_rating"),
            ("Comparator", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Current status", "current_status"),
            ("Economic evaluation", "ICER_status"),
        ],
        "synthesis_blocks": [
            {"title": "Refusals and insufficient SMR",
             "cols": ["decision_reasoning"], "subset": "unfavourable",
             "caption": "Reasons as recorded from the public decision — see the linked HAS "
                        "documents for the full opinion.",
             "empty": "No refusal or insufficient SMR in the current selection."},
            {"title": "Where HAS granted, renewed or rated an improvement",
             "cols": ["decision_reasoning"], "subset": "favourable",
             "empty": "No favourable decision in the current selection."},
            {"title": "Status notes",
             "cols": ["current_status"], "subset": "all",
             "caption": "Later changes recorded against each decision — e.g. a product leaving "
                        "the early-access scheme."},
            {"title": "Clinical benefit ratings (SMR / ASMR)",
             "cols": ["_ratings"], "subset": "all",
             "empty": "None of the selected records carry SMR/ASMR ratings — early-access "
                      "decisions don't assign them."},
            {"title": "Comparator", "cols": ["comparator"], "subset": "all"},
        ],
        "chat_fields": [
            ("Assessment type", "assessment_type"),
            ("SMR", "SMR_rating"),
            ("ASMR", "ASMR_rating"),
            ("Comparator", "comparator"),
            ("Patient population", "patient_population"),
            ("Reasoning", "decision_reasoning"),
            ("Current status", "current_status"),
            ("Economic evaluation", "ICER_status"),
        ],
        "chat_prompt": HAS_CHAT_PROMPT,
        "methodology_md": HAS_METHODOLOGY,
    },
}
