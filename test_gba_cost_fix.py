"""Tests for gba_cost_fix: every case is a line seen in GBA_Treatment_Costs.

    python test_gba_cost_fix.py
"""
import sys

import pandas as pd

import gba_cost_fix as G

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def amount(line, lo, hi):
    a, b, status = G.recheck_amount(lo, hi, line)
    return (round(a, 2), round(b, 2), status)


# 1. Ranges whose lower end the parser pushed into the label (German)
check("de range, lower lost", amount("Safinamid 2 409,44 - 2 562,01 €", 2562.01, 2562.01),
      (2409.44, 2562.01, G.RE_READ))
check("de 'bis' range", amount("zusätzlich notwendige GKV-Leistungen 92,03 bis 198,56 €", 198.56, 198.56),
      (92.03, 198.56, G.RE_READ))
check("de dotted thousands", amount("Adalimumab 21.432,89 – 21.509,78 €", 21509.78, 21509.78),
      (21432.89, 21509.78, G.RE_READ))
check("de one-decimal upper", amount("Cisplatin + Pemetrexed 72 587,96 bis 73 055,8 €", 73055.8, 73055.8),
      (72587.96, 73055.8, G.RE_READ))

# 2. English translations: upper end lost
check("en range, upper lost", amount("Total: € 18,095.74 – 36,191.48", 18095.74, 18095.74),
      (18095.74, 36191.48, G.RE_READ))
check("en range, no spaces", amount("metformin + glimepiride € 62.90–251.99", 62.90, 62.90),
      (62.90, 251.99, G.RE_READ))

# 3. Footnote markers stored as the amount
check("footnote before euro", amount("Chloroquine 2 € 104.80", 2, 2), (104.80, 104.80, G.RE_READ))
check("footnote glued to word", amount("Valproic acid1 € 73.66–220.97", 1, 1),
      (73.66, 220.97, G.RE_READ))
check("footnote as lower end", amount("Nivolumab 2 € 36,369.88 - € 60,028.23", 2, 60028.23),
      (36369.88, 60028.23, G.RE_READ))
check("footnote, million", amount("Onasemnogene abeparvovec 4 € 1,648,150.00", 4, 4),
      (1648150.0, 1648150.0, G.RE_READ))

# 4. Correct rows stay as printed
check("single amount", amount("Idelalisib 55 513,82 €", 55513.82, 55513.82),
      (55513.82, 55513.82, G.AS_PRINTED))
check("zero lower bound", amount("Folgejahre 0 € - 12 581,40 €", 0, 12581.40),
      (0.0, 12581.4, G.AS_PRINTED))
check("de integer with dot", amount("Darvadstrocel 71.400 € 1, 2", 71400, 71400),
      (71400.0, 71400.0, G.AS_PRINTED))
check("de footnote after euro", amount("Salmeterol 438,32 €4", 438.32, 438.32),
      (438.32, 438.32, G.AS_PRINTED))
check("de range + footnote", amount("261,82 € - 1 332,96 € 4", 261.82, 1332.96),
      (261.82, 1332.96, G.AS_PRINTED))
check("en space thousands", amount("Pembrolizumab € 99 597.03", 99597.03, 99597.03),
      (99597.03, 99597.03, G.AS_PRINTED))
check("en range kept", amount("Vinorelbine € 7,061.89 - € 8,513.14", 7061.89, 8513.14),
      (7061.89, 8513.14, G.AS_PRINTED))

# 5. Never guessed: flagged instead
check("number split by spacing", amount("Cisplatin + Docetaxel 24 555,82 bis 2 5023,66 €", 5023.66, 5023.66),
      (5023.66, 5023.66, G.VERIFY))
check("garbled surcharge line", amount("Epirubicin (in Surcharge for € 81 1 12–13 € 972 –", 13, 81),
      (13.0, 81.0, G.VERIFY))
check("footnote list", amount("Ciltacabtagene autoleucel 3,4,5 € 285,000", 4.5, 4.5),
      (4.5, 4.5, G.VERIFY))
check("ambiguous thousands", amount("Postoperative treatment 1st year: up to € 346.562", 346562, 346562),
      (346562.0, 346562.0, G.VERIFY))

# 6. Labels
check("label tail removed", G.clean_label("Safinamid                    2 409,44 -"), "Safinamid")
check("label 'bis' tail", G.clean_label("Cisplatin + Vinorelbin       6 849,64 bis"), "Cisplatin + Vinorelbin")
check("label kept", G.clean_label("Durvalumab + tremelimumab + carboplatin"), "Durvalumab + tremelimumab + carboplatin")
check("dose text kept", G.clean_label("(840 mg or 1,200 mg or 1,680 mg)"), "(840 mg or 1,200 mg or 1,680 mg)")

# 7. Roles, idempotence, parser values kept
costs = pd.DataFrame({
    "appraisal_id": ["D-1", "D-1", "D-1", "D-1", "D-1", "D-1"],
    "table_block": [2, 2, 2, 2, 2, 3],
    "therapy_label": ["Durvalumab", "+ Tremelimumab", "Total", "Additionally required SHI costs",
                      "Pembrolizumab        93 515,26 -", "Gesamt"],
    "therapy_role": ["Unassigned", "Unassigned", "Unassigned", "Unassigned", "Comparator", "Unassigned"],
    "annual_cost_lower_EUR": [23505.96, 25261.80, 48767.76, 27.34, 95000.00, 10.0],
    "annual_cost_upper_EUR": [23505.96, 25261.80, 48767.76, 36.02, 95000.00, 10.0],
    "source_line": ["Durvalumab € 23,505.96", "+ Tremelimumab € 25,261.80", "Total € 48,767.76",
                    "Additionally required SHI costs € 27.34 - € 36.02",
                    "Pembrolizumab 93 515,26 - 95 000,00 €", "Gesamt 10,00 €"],
})
recent = pd.DataFrame({"appraisal_id": ["D-1"], "drug_name": ["Durvalumab"]})
fixed = G.fix_costs(costs, recent)
check("roles", list(fixed["therapy_role"]),
      [G.ASSESSED, G.ASSESSED, G.ASSESSED, G.SERVICES, G.COMPARATOR, G.COMPARATOR])
check("role sources", list(fixed["role_source"]),
      ["Rule: names the appraised medicine", "Rule: same as the row above",
       "Rule: same as the row above", "Rule: service keyword", "Parser",
       "Rule: default comparator"])
check("re-read range", (fixed.loc[4, "annual_cost_lower_EUR"], fixed.loc[4, "annual_cost_upper_EUR"]),
      (93515.26, 95000.0))
check("parser value kept", fixed.loc[4, "parsed_lower_EUR"], 95000.0)
check("parser label kept", fixed.loc[4, "parsed_label"], "Pembrolizumab        93 515,26 -")
check("label cleaned", fixed.loc[4, "therapy_label"], "Pembrolizumab")
again = G.fix_costs(fixed, recent)
cols = ["annual_cost_lower_EUR", "annual_cost_upper_EUR", "therapy_label", "therapy_role",
        "cost_check", "role_source"]
check("idempotent", again[cols].equals(fixed[cols]), True)
check("ensure_fixed skips", G.ensure_fixed(fixed, recent) is fixed, True)
check("block resets inheritance", fixed.loc[5, "role_source"], "Rule: default comparator")

# 8. A total under a service row belongs to the drug above, not the service
older = pd.DataFrame({
    "appraisal_id": ["D-2"] * 4, "table_block": [3] * 4,
    "therapy_label": ["Adalimumab", "Additionally required SHI services", "Total", "Etanercept"],
    "therapy_role": ["Unassigned"] * 4,
    "annual_cost_lower_EUR": [11510.06, 180.64, 11690.70, 16885.18],
    "annual_cost_upper_EUR": [11510.06, 180.64, 11690.70, 16885.18],
    "source_line": ["Adalimumab € 11,510.06", "Additionally required SHI services € 180.64",
                    "Total € 11,690.70", "Etanercept € 16,885.18"],
})
older_fixed = G.fix_costs(older, pd.DataFrame({"appraisal_id": ["D-2"], "drug_name": ["Ixekizumab"]}))
check("total after service row", list(older_fixed["therapy_role"]),
      [G.COMPARATOR, G.SERVICES, G.COMPARATOR, G.COMPARATOR])

if FAILS:
    print("\n".join(FAILS))
    print(f"\n{len(FAILS)} failed")
    sys.exit(1)
print("gba_cost_fix: all checks passed")
