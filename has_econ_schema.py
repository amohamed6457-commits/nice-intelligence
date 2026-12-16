"""
What the HAS economic-opinion extraction asks for: 14 record types, one per
sheet of the hand-coded workbook (CE_extraction_check, 16 Dec 2026), with
the same columns. The extractor, the scorer and the platform panel all read
this module, so a column added here appears in all three.

Every record also carries:
    appraisal_id   added by the pipeline
    page           PDF page the figure is printed on (1-based)
    table          "T27" when the figure sits in Tableau 27, else ""
    quote          the French text, copied verbatim from that page
"""

# kind: text | eur | number | enum. "eur" and "number" are parsed as
# numbers; masked or unreported amounts are null, with the status saying so.

STATUS_VALUES = ["Reported", "Masked", "Bundled", "Scenario", "Proxy",
                 "Combined", "Unpriced", "Not reported"]

RECORD_TYPES = [
    {
        "type": "opinion",
        "sheet": "HAS opinions",
        "title": "Opinion",
        "one_per_opinion": True,
        "help": "One line per opinion, from its summary and conclusion pages.",
        "fields": [
            ("opinion_type", "Opinion type", "enum",
             ["Avis d'efficience", "Avis économique", "Other"],
             "Title of the document."),
            ("base_case_icers", "Base-case ICERs in the conclusion (count)", "number", None,
             "How many base-case ICERs the CEESP conclusion states."),
            ("reservation_level", "Methodological reservation level", "enum",
             ["None", "Minor", "Important", "Major", "Not stated"],
             "Highest level of methodological reservation (réserve mineure / "
             "importante / majeure) the CEESP states on the base case."),
            ("icer_interpretable", "ICER judged interpretable by the CEESP?", "enum",
             ["Yes", "No", "Not stated"],
             "Whether the CEESP judges the ICER interpretable or usable."),
            ("price_used", "Price used", "enum",
             ["Claimed price", "Public price", "Confidential", "Not stated"],
             "Price the model used (prix revendiqué = claimed)."),
            ("model_type", "Model type (optional)", "enum",
             ["Partitioned survival", "Markov", "Decision tree", "Microsimulation",
              "Other", "Not stated"], "Model structure."),
            ("time_horizon", "Time horizon, years (optional)", "text", None,
             "Years as a number, or 'Lifetime'."),
            ("perspective", "Perspective (optional)", "enum",
             ["Collective", "Health insurance", "Other", "Not stated"],
             "Perspective of the analysis."),
            ("discount_rate", "Discount rate % (optional)", "number", None,
             "Base-case discount rate in percent."),
            ("notes", "Notes", "text", None, "One short sentence in English."),
        ],
    },
    {
        "type": "icer",
        "sheet": "HAS ICERs",
        "title": "Base-case ICERs",
        "help": "Each ICER the CEESP conclusion states for the base case.",
        "fields": [
            ("population", "Population (as written, short)", "text", None, "As written."),
            ("comparator", "Comparator (as written)", "text", None, "As written."),
            ("icer", "ICER, base case (EUR per outcome unit)", "eur", None, "RDCR value."),
            ("range_lower", "Range lower (if the conclusion gives one)", "eur", None, ""),
            ("range_upper", "Range upper", "eur", None, ""),
            ("outcome_unit", "Outcome unit", "enum", ["QALY", "Life-year", "Other"], ""),
            ("notes", "Notes", "text", None, "One short sentence in English."),
        ],
    },
    {
        "type": "pack_price",
        "sheet": "HAS pack prices",
        "title": "Pack, vial and dose prices",
        "help": "Prices per pack, vial or dose. HT excludes tax, TTC includes "
                "tax; 'with fees' includes dispensing fees as the document "
                "shows them.",
        "fields": [
            ("treatment", "Treatment", "text", None, "Drug as written."),
            ("presentation", "Presentation", "text", None, "e.g. '112 tablets', '1 vial 100 mg'."),
            ("ht_eur", "HT (€)", "eur", None, "Price excluding tax."),
            ("ttc_eur", "TTC (€)", "eur", None, "Price including tax."),
            ("with_fees_eur", "With fees (€)", "eur", None, "Including dispensing fees."),
            ("status", "Price status", "enum", STATUS_VALUES, ""),
            ("notes", "Price basis and QA notes", "text", None,
             "Price basis (PFHT, PPTTC, claimed, public list, early-access indemnity…)."),
        ],
    },
    {
        "type": "annual_cost",
        "sheet": "HAS annual costs",
        "title": "Annual acquisition and treatment costs",
        "help": "Only where the document states a yearly figure.",
        "fields": [
            ("treatment", "Treatment", "text", None, ""),
            ("cost_basis", "Year or cost basis", "text", None,
             "e.g. 'Per year', 'First year', 'Annual mean per patient'."),
            ("annual_eur", "Annual (€)", "eur", None, ""),
            ("status", "Cost status", "enum", STATUS_VALUES, ""),
            ("notes", "What the amount covers", "text", None, ""),
        ],
    },
    {
        "type": "dispensing_fee",
        "sheet": "HAS dispensing fees",
        "title": "Dispensing fees and supplements",
        "help": "Honoraires de dispensation and similar supplements, components "
                "in the order the document gives them.",
        "fields": [
            ("treatment", "Treatment", "text", None, ""),
            ("charge_basis", "Charge basis", "text", None, "e.g. 'Pack', 'Monthly'."),
            ("fee_1", "Fee 1 (€)", "eur", None, ""),
            ("fee_2", "Fee 2 (€)", "eur", None, ""),
            ("fee_3", "Fee 3 (€)", "eur", None, ""),
            ("fee_4", "Fee 4 (€)", "eur", None, ""),
            ("total_eur", "Total (€)", "eur", None, ""),
            ("total_basis", "Total basis", "enum", ["Reported", "Sum of fees", "Pack difference"],
             "'Reported' when the document prints the total."),
            ("notes", "Application and allocation", "text", None, ""),
        ],
    },
    {
        "type": "treatment_input",
        "sheet": "HAS treatment inputs",
        "title": "Acquisition costs by dose, cycle and regimen",
        "help": "Acquisition inputs per unit, dose, cycle, month or regimen "
                "(anything that is not an annual figure).",
        "fields": [
            ("drug_or_regimen", "Drug or regimen", "text", None, ""),
            ("unit_or_period", "Unit or treatment period", "text", None,
             "e.g. 'Unit', 'Daily', 'Per 28-day cycle'."),
            ("amount_eur", "Amount (€)", "eur", None, ""),
            ("status", "Cost status", "enum", STATUS_VALUES, ""),
            ("notes", "Regimen and costing assumptions", "text", None, ""),
        ],
    },
    {
        "type": "care_cost",
        "sheet": "HAS care costs",
        "title": "Administration, monitoring and other care",
        "help": "Administration, monitoring, transport, adverse events, disease "
                "management and other care costs used in the model.",
        "fields": [
            ("category", "Cost category", "text", None,
             "e.g. Administration, Monitoring, Adverse event, Transport."),
            ("service", "Service or treatment", "text", None, ""),
            ("cost_basis", "Cost basis", "text", None, "e.g. 'Per event', 'Per test', 'Annual'."),
            ("amount_eur", "Amount (€)", "eur", None, ""),
            ("notes", "Scope and notes", "text", None, ""),
        ],
    },
    {
        "type": "cost_by_arm",
        "sheet": "HAS cost breakdown",
        "title": "Modelled costs by treatment arm",
        "help": "Per-patient costs over the model horizon, by cost category "
                "and arm. Difference = A minus B as printed.",
        "fields": [
            ("category", "Cost category", "text", None, ""),
            ("treatment_a", "Treatment A", "text", None, ""),
            ("a_eur", "A (€)", "eur", None, ""),
            ("comparator_b", "Comparator B", "text", None, ""),
            ("b_eur", "B (€)", "eur", None, ""),
            ("delta_eur", "Reported Δ (€)", "eur", None, "Only if printed."),
            ("notes", "Scope and notes", "text", None, ""),
        ],
    },
    {
        "type": "model_result",
        "sheet": "HAS model results",
        "title": "Cost-effectiveness results and health outcomes",
        "help": "Total costs, QALYs, life-years and ICERs by analysis. Use = "
                "Conclusion (the analysis the CEESP retains), Supporting "
                "(subgroups, other comparators), Rejected, LY only (QALY "
                "result rejected), No conclusion, HAS scenario.",
        "fields": [
            ("use", "Use", "enum",
             ["Conclusion", "Supporting", "Rejected", "LY only", "No conclusion", "HAS scenario"], ""),
            ("analysis", "Analysis or group", "text", None, ""),
            ("treatment_a", "Treatment A", "text", None, ""),
            ("comparator_b", "Comparator B", "text", None, ""),
            ("cost_a", "Cost A (€)", "eur", None, ""),
            ("cost_b", "Cost B (€)", "eur", None, ""),
            ("delta_cost", "Reported Δ (€)", "eur", None, ""),
            ("qaly_a", "QALY A", "number", None, ""),
            ("qaly_b", "QALY B", "number", None, ""),
            ("delta_qaly", "Δ QALY", "number", None, ""),
            ("ly_a", "LY A", "number", None, ""),
            ("ly_b", "LY B", "number", None, ""),
            ("delta_ly", "Δ LY", "number", None, ""),
            ("icer_qaly", "€/QALY", "eur", None, ""),
            ("icer_ly", "€/LY", "eur", None, ""),
            ("notes", "Interpretation and caveats", "text", None, ""),
        ],
    },
    {
        "type": "scenario",
        "sheet": "HAS scenarios",
        "title": "Price changes and sensitivity analyses",
        "help": "Scenario and sensitivity results. Price change as a fraction "
                "(-0.5 = price halved) when the scenario changes the price.",
        "fields": [
            ("variable", "Treatment or variable", "text", None, ""),
            ("scenario", "Scenario", "text", None, ""),
            ("price_change", "Price change", "number", None, "Fraction, e.g. -0.1."),
            ("result", "Result", "number", None, ""),
            ("result_unit", "Result unit", "enum",
             ["€/QALY", "€/LY", "€ budget", "% budget change", "% ICER change", "Other"], ""),
            ("notes", "Comparison and qualifications", "text", None, ""),
        ],
    },
    {
        "type": "probability",
        "sheet": "HAS uncertainty",
        "title": "Willingness to pay and probability thresholds",
        "help": "Probabilistic results: probability of being cost-effective at "
                "a willingness-to-pay value.",
        "fields": [
            ("strategy", "Strategy or population", "text", None, ""),
            ("statement", "Probability statement", "enum",
             ["Probability cost-effective", "Ratio below value", "Simulations below value"], ""),
            ("probability", "Probability", "number", None, "Fraction, e.g. 0.8."),
            ("threshold_eur", "Threshold (€)", "eur", None, ""),
            ("per_outcome", "Per outcome", "enum", ["€/QALY", "€/LY", "Other"], ""),
            ("notes", "Analysis context", "text", None, ""),
        ],
    },
    {
        "type": "budget_impact",
        "sheet": "HAS budget impact",
        "title": "Budget impact and payer spending",
        "help": "Budget impact by population, item and period. Amounts in "
                "euros (convert 'M€' to euros).",
        "fields": [
            ("item", "Population or cost item", "text", None, ""),
            ("period", "Period", "text", None, "e.g. 'Year 1', '3 years'."),
            ("without_eur", "Without (€)", "eur", None, ""),
            ("with_eur", "With (€)", "eur", None, ""),
            ("impact_eur", "Reported impact (€)", "eur", None, ""),
            ("notes", "Budget context and limitations", "text", None, ""),
        ],
    },
    {
        "type": "cost_range",
        "sheet": "HAS cost ranges",
        "title": "Cost inputs and sensitivity bounds",
        "help": "Deterministic sensitivity analysis on cost inputs: base, low "
                "and high values, and the resulting ICERs.",
        "fields": [
            ("item", "Treatment or service", "text", None, ""),
            ("input_basis", "Input basis", "text", None, ""),
            ("base_eur", "Base (€)", "eur", None, ""),
            ("low_eur", "Low (€)", "eur", None, ""),
            ("high_eur", "High (€)", "eur", None, ""),
            ("icer_low", "ICER • low", "eur", None, ""),
            ("icer_high", "ICER • high", "eur", None, ""),
            ("notes", "Basis and interpretation", "text", None, ""),
        ],
    },
    {
        "type": "pricing_review",
        "sheet": "HAS pricing review",
        "title": "Pricing assumptions and methodological concerns",
        "help": "CEESP observations and technical points on price, costing and "
                "model assumptions. Finding and implication in English.",
        "fields": [
            ("issue", "Issue", "text", None, "A few words."),
            ("source_type", "Source or type", "enum",
             ["CEESP", "Technical query", "Model assumption", "Scenario",
              "Price context", "HAS analysis"], ""),
            ("finding", "Finding", "text", None, "One or two sentences in English."),
            ("implication", "Implication for review", "text", None, "One sentence in English."),
        ],
    },
]

BY_TYPE = {r["type"]: r for r in RECORD_TYPES}
TYPE_ORDER = [r["type"] for r in RECORD_TYPES]

# Fields the scorer lines records up on: the label words, then the figures.
MATCH_LABELS = {
    "opinion": [],
    "icer": ["population", "comparator"],
    "pack_price": ["treatment", "presentation"],
    "annual_cost": ["treatment", "cost_basis"],
    "dispensing_fee": ["treatment", "charge_basis"],
    "treatment_input": ["drug_or_regimen", "unit_or_period"],
    "care_cost": ["category", "service", "cost_basis"],
    "cost_by_arm": ["category", "treatment_a", "comparator_b"],
    "model_result": ["analysis", "treatment_a", "comparator_b"],
    "scenario": ["variable", "scenario"],
    "probability": ["strategy", "statement"],
    "budget_impact": ["item", "period"],
    "cost_range": ["item", "input_basis"],
    "pricing_review": ["issue", "finding"],
}


def numeric_fields(record_type):
    return [f[0] for f in BY_TYPE[record_type]["fields"] if f[2] in ("eur", "number")]


def field_names(record_type):
    return [f[0] for f in BY_TYPE[record_type]["fields"]]


def prompt_catalogue():
    """The record types as the model reads them."""
    lines = []
    for r in RECORD_TYPES:
        lines.append(f'type "{r["type"]}" — {r["title"]}. {r["help"]}')
        for name, _column, kind, values, note in r["fields"]:
            spec = {"text": "string", "eur": "number in euros or null",
                    "number": "number or null"}.get(kind, "")
            if kind == "enum":
                spec = "one of: " + " | ".join(values)
            lines.append(f"    {name}: {spec}" + (f" — {note}" if note else ""))
    return "\n".join(lines)


# ── shared helpers (extractor, scorer, panel) ────────────────────────────────
import re as _re
import unicodedata as _ud


def fold(text):
    text = _ud.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in text if not _ud.combining(ch)).lower()


_STOP = set("""
de du des la le les et en a au aux un une pour par sur avec sans dans the of and
for to in with per by or ou vs versus total cost costs cout couts eur euro euros
""".split())


def tokens(text):
    out = set()
    for tok in _re.split(r"[^a-z0-9]+", fold(text)):
        if len(tok) < 3 or tok in _STOP:
            continue
        out.add(tok[:7])
    return out


def to_number(value):
    """A number from a cell or a model field: 19521.8, '19 521,80', '€ 1,234.5',
    '22 M€' (→ 22000000), '80 %' (→ 80). None for blanks, 'Masked' and the like."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if value != value else float(value)
    s = str(value).strip().replace(" ", " ").replace(" ", " ")
    if not s or not _re.search(r"\d", s):
        return None
    scale = 1.0
    low = fold(s)
    if _re.search(r"\b(m€|meur|millions?)\b|\bm\s*€", low):
        scale = 1e6
    elif _re.search(r"\b(k€|keur|milliers?)\b|\bk\s*€", low):
        scale = 1e3
    m = _re.search(r"-?\d[\d\s.,']*", s)
    if not m:
        return None
    num = m.group(0).strip().replace("'", "").replace(" ", "")
    if "," in num and "." in num:
        if num.rfind(",") > num.rfind("."):
            num = num.replace(".", "").replace(",", ".")
        else:
            num = num.replace(",", "")
    elif num.count(",") == 1 and len(num.split(",")[1]) != 3:
        num = num.replace(",", ".")
    elif "," in num:
        num = num.replace(",", "")
    elif num.count(".") > 1:
        num = num.replace(".", "")
    try:
        return float(num.rstrip(".")) * scale
    except ValueError:
        return None


def page_ref(value):
    """(page, table) from 'p. 65 · T27', 'pp. 85–86', 'p. 4', 9, '9'."""
    s = str(value or "")
    m = _re.search(r"(\d+)", s)
    page = int(m.group(1)) if m else None
    t = _re.search(r"\bT\s?(\d+)", s)
    return page, (f"T{t.group(1)}" if t else "")


def close(a, b, kind="eur"):
    if a is None or b is None:
        return False
    a, b = float(a), float(b)
    floor = 1.0 if kind == "eur" else 0.011
    return abs(a - b) <= max(floor, 0.01 * max(abs(a), abs(b)))
