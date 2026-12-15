"""
Repairs to the G-BA annual-cost rows, applied to data the platform already
holds: no PDFs are fetched and nothing is sent anywhere.

Why this exists. Scoring 30 randomly drawn G-BA resolutions against hand
coding (15 Dec 2026) found the stored amounts right for 98% of single figures
but only 57% of ranges. When a resolution prints a range ("2 409,44 -
2 562,01 €", "€ 18,095.74 – 36,191.48"), the parser often kept one end and
pushed the other into the therapy label. Every row still carries the line it
was read from (source_line), so the range can be read again from that line.
The same scoring found 40% of matched rows with no role ("Unassigned").

What it does, per row:
  1. Amount. If the printed line holds a plain range ("X - Y", "X bis Y",
     "€ X – Y") and the stored figures are not that range, but one stored
     figure is an end of it, both ends are re-read from the line. If the
     parser stored a footnote marker as the amount ("Chloroquine 2 € 104.80"
     stored as €2), the line's own amount is taken instead. Any other row
     whose stored figure is not on its printed line, or whose range reads
     backwards (a number split by stray spacing, "24 555,82 bis 2 5023,66 €"),
     keeps its figure and is flagged "Verify in source". Nothing is guessed.
  2. Label. Amount text that the parser left at the end of a label is removed.
  3. Role. A row the parser left "Unassigned" gets a role by rule: a service
     row by keyword; a continuation row ("+ Tremelimumab", "Total", "Gesamt",
     "Folgejahre") takes the role of the nearest drug row above it in the same
     table (never a service row's); a row
     naming every part of the appraised medicine is the assessed medicine;
     anything else is a comparator. Roles the parser did assign are kept.

The parser's own values are kept beside the repaired ones (parsed_lower_EUR,
parsed_upper_EUR, parsed_label, parsed_role), and two columns say what
happened to each row (cost_check, role_source). Running the repair twice
gives the same result, because it always starts from the parsed values.

    python gba_cost_fix.py                 # report + fixed parquet copy
    python gba_cost_fix.py --report-only   # just the report

Measured on the 30-resolution sample (amounts on correctly linked
resolutions): 81.6% -> 98.4%; role 57.9% -> 96.4%. On all 15,731 rows it
re-reads 1,037 amounts and flags 51 for checking; 30 re-reads drawn from
outside the sample all matched their printed line. The rules were designed
on that sample, so check a fresh set of resolutions before relying on them.

The app must call ensure_fixed() wherever it loads the cost sheet. It reads
the workbook instead of data_parquet/ whenever the workbook's file date is
newer than the parquet build, and a fresh clone (Streamlit Cloud) makes it so.
"""

import argparse
import os
import re
import sys
import unicodedata

import pandas as pd

FIX_VERSION = "2026-12-15b"

WORKBOOK = "NICE_HAS_GBA_updated_2026-11-07.xlsx"
PARQUET_DIR = "data_parquet"
SHEET = "GBA_Treatment_Costs"
RECENT = "G-BA_Recent"

LOWER, UPPER = "annual_cost_lower_EUR", "annual_cost_upper_EUR"
LABEL, ROLE = "therapy_label", "therapy_role"

ASSESSED = "Assessed medicine"
COMPARATOR = "Comparator"
SERVICES = "Additional statutory-insurance services"
UNASSIGNED = "Unassigned"

AS_PRINTED = "As printed"
RE_READ = "Re-read from printed line"
VERIFY = "Verify in source"

# ---------------------------------------------------------------- amounts
# German lines put the euro sign after the figure (2 409,44 €), English
# translations put it before (€ 2,409.44). Reading a line in its own style
# stops a footnote digit next to a euro sign ("2 € 165,573.55") being taken
# for an amount.
_DE_DEC = re.compile(r"(?<![\d,.])(\d{1,3}(?:[\s.]\d{3})+|\d+),(\d{1,2})(?!\d)")
_DE_INT = re.compile(r"(?<![\d,.])(\d{1,3}(?:[\s.]\d{3})+|\d+)\s*€")
_EN_DEC = re.compile(r"(?<![\d,.])(\d{1,3}(?:[,\s]\d{3})+|\d+)\.(\d{1,3})(?!\d)")
_EN_INT = re.compile(r"€\s*(\d{1,3}(?:[,\s]\d{3})+|\d+)(?![\d.,])")
# German resolutions put the euro sign after the figure (2 409,44 €), the
# English translations before it (€ 2,409.44). The style decides how a line
# is read: a clear English figure after a euro sign wins, then a clear German
# figure before one, then the side the euro sign is on. A footnote digit next
# to a euro sign ("438,32 €4", "4 € 1,648,150.00") never decides it.
_EN_STRONG = re.compile(r"€\s*\d{1,3}(?:,\d{3})+|€\s*\d+\.\d{2}")
_DE_STRONG = re.compile(r"\d,\d{1,2}\s*€|\d{1,3}(?:[\s.]\d{3})+\s*€")
_EURO_FIRST = re.compile(r"€\s*\d")


def _english(text):
    if _EN_STRONG.search(text):
        return True
    if _DE_STRONG.search(text):
        return False
    return bool(_EURO_FIRST.search(text))


_RANGE = re.compile(r"\bbis\b|\bto\b|\d\s*[-–]\s*(?:€\s*)?\d|[-–]\s*€", re.I)
_TOL = 0.01


def _amount_spans(line):
    """(start, end, value) for each euro amount on a captured table line, in
    the order they appear."""
    text = "" if line is None else str(line)
    if _english(text):
        found = [(m.start(1), m.end(), m.group(1), m.group(2)) for m in _EN_DEC.finditer(text)]
        found += [(m.start(1), m.end(1), m.group(1), None) for m in _EN_INT.finditer(text)]
        thousands = r"[,\s]"
    else:
        found = [(m.start(1), m.end(), m.group(1), m.group(2)) for m in _DE_DEC.finditer(text)]
        found += [(m.start(1), m.end(1), m.group(1), None) for m in _DE_INT.finditer(text)]
        thousands = r"[\s.]"
    out, seen = [], set()
    # Longest reading first where two patterns start at the same digit, so
    # "€ 99 597.03" is one amount, not 99 and 597.03.
    for start, end, whole, cents in sorted(found, key=lambda f: (f[0], -f[1])):
        if start in seen:
            continue
        seen.add(start)
        number = re.sub(thousands, "", whole) + ("." + cents if cents else "")
        out.append((start, end, float(number)))
    return out


def printed_amounts(line):
    """Euro amounts on a captured table line, in the order they appear."""
    return [value for _, _, value in _amount_spans(line)]


# Only a dash, "bis" or "to" (and euro signs) may stand between the two ends
# of a range. Anything else - a cycle count, a footnote, a stray digit from a
# number split by spacing - means the line is not a plain range.
_CONNECTOR = re.compile(r"\s*€?\s*(?:-|–|—|bis|to)\s*€?\s*", re.I)


def _on_line(value, amounts):
    return any(abs(value - a) <= _TOL for a in amounts)


def _footnote_stored(lower, upper, amounts, text):
    """The stored figure is a small whole number that is not an amount on the
    line but sits where footnote markers do: before a euro sign or glued to
    the end of a word."""
    if abs(lower - upper) > _TOL or not float(lower).is_integer():
        return False
    n = int(lower)
    if not 0 < n <= 20 or _on_line(lower, amounts):
        return False
    return bool(re.search(rf"(?<![\d.,]){n}\s*€|[^\W\d_]{n}(?!\d)", text))


def recheck_amount(lower, upper, line):
    """(lower, upper, cost_check) for one row, judged against its printed line."""
    if pd.isna(lower) and pd.isna(upper):
        return lower, upper, AS_PRINTED
    lower = upper if pd.isna(lower) else float(lower)
    upper = lower if pd.isna(upper) else float(upper)
    text = "" if line is None else str(line)
    spans = _amount_spans(text)
    amounts = [v for _, _, v in spans]
    is_range = len({round(a, 2) for a in amounts}) >= 2 and bool(_RANGE.search(text))
    both_printed = _on_line(lower, amounts) and _on_line(upper, amounts)
    if both_printed and (lower < upper - _TOL or not is_range):
        return lower, upper, AS_PRINTED
    if spans and _footnote_stored(lower, upper, amounts, text):
        # The parser stored a footnote marker ("Chloroquine 2 € 104.80") as
        # the amount. Take the line's own amount, or its plain range.
        if len(spans) == 1:
            return round(amounts[0], 2), round(amounts[0], 2), RE_READ
        (_, a_end, a), (b_start, _, b) = spans[-2], spans[-1]
        if is_range and a <= b and _CONNECTOR.fullmatch(text[a_end:b_start]):
            return round(a, 2), round(b, 2), RE_READ
        return lower, upper, VERIFY
    if is_range:
        (_, a_end, a), (b_start, _, b) = spans[-2], spans[-1]
        plain = bool(_CONNECTOR.fullmatch(text[a_end:b_start]))
        anchored = any(abs(x - y) <= _TOL for x in (lower, upper) for y in (a, b))
        if plain and a <= b and anchored:
            return round(a, 2), round(b, 2), RE_READ
        return lower, upper, VERIFY
    return lower, upper, VERIFY


# ---------------------------------------------------------------- labels
_AMOUNT_TAIL = re.compile(
    r"\s*(?:\d{1,3}(?:[ \xa0.]\d{3})*,\d{1,2}|€\s*[\d, \xa0]+\.\d{1,3})\s*€?"
    r"\s*(?:bis|[-–])?\s*\d?\s*$")


def clean_label(label):
    text = "" if label is None or (isinstance(label, float) and pd.isna(label)) else str(label)
    return _AMOUNT_TAIL.sub("", text).strip()


# ---------------------------------------------------------------- roles
_SERVICE = re.compile(r"gkv|\bshi\b|statutory|leistung|services|blutzucker|"
                      r"lanzett|einmalnadel|teststreifen", re.I)
_CONTINUATION = re.compile(r"^\s*(\+|total\b|gesamt\b|insgesamt\b|folgejahre\b|"
                           r"erstes jahr\b|maintenance treatment\b|\()", re.I)
_GENERIC = set("""
erstes jahr jahre folgejahre folgejahr first year years subsequent weeks week
for in combination with and und mit plus ggf zusatzlich notwendige notwendig
gkv leistungen leistung additionally additional required total costs cost
services service the of als oder or alone monotherapy monotherapie inhalative
corticosteroide corticosteroid intravitreales implantat retard
retardformulierung formulation agonist best supportive care arzneimittel
therapy therapie induction maintenance cycles cycle dose doses patient
patients acid medicinal product assessed comparator appropriate gesamt
treatment single erhaltungstherapie induktion
""".split())


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def drug_tokens(text):
    out = set()
    for tok in re.split(r"[^a-z0-9]+", _fold(text)):
        tok = re.sub(r"\d+$", "", tok)
        if len(tok) < 4 or tok in _GENERIC:
            continue
        out.add(tok[:-1] if tok.endswith("e") else tok)
    return out


def _names_all(label_tokens, medicine_tokens):
    """Every part of the appraised medicine appears in the label. Compared on
    the first six letters so German and English spellings agree
    (Aclidiniumbromid / aclidinium bromide)."""
    if not medicine_tokens:
        return False
    stems = {t[:6] for t in label_tokens}
    return all(t[:6] in stems for t in medicine_tokens)


def fix_costs(costs, recent=None):
    """Return a repaired copy of GBA_Treatment_Costs. Idempotent."""
    out = costs.copy()
    for raw, kept in ((LOWER, "parsed_lower_EUR"), (UPPER, "parsed_upper_EUR"),
                      (LABEL, "parsed_label"), (ROLE, "parsed_role")):
        if kept not in out.columns:
            out[kept] = out[raw]
    medicine = {}
    if recent is not None and len(recent):
        medicine = {str(a): drug_tokens(d) for a, d in
                    zip(recent["appraisal_id"], recent["drug_name"])}

    lows, highs, checks, labels = [], [], [], []
    for lo, hi, line, label in zip(out["parsed_lower_EUR"], out["parsed_upper_EUR"],
                                   out.get("source_line", pd.Series([None] * len(out))),
                                   out["parsed_label"]):
        nlo, nhi, check = recheck_amount(lo, hi, line)
        lows.append(nlo)
        highs.append(nhi)
        checks.append(check)
        labels.append(clean_label(label))
    out[LOWER] = lows
    out[UPPER] = highs
    out["cost_check"] = checks
    out[LABEL] = labels

    roles, sources = [], []
    prev_key, prev_role = None, None
    for aid, block, label, role in zip(out["appraisal_id"], out.get("table_block", [None] * len(out)),
                                       out[LABEL], out["parsed_role"]):
        key = (aid, block)
        if prev_key != key:
            prev_role = None
        text = "" if pd.isna(label) else str(label)
        if isinstance(role, str) and role and role != UNASSIGNED:
            final, source = role, "Parser"
        elif _SERVICE.search(text):
            final, source = SERVICES, "Rule: service keyword"
        elif (_CONTINUATION.match(text) or not drug_tokens(text)) and prev_role:
            final, source = prev_role, "Rule: same as the row above"
        elif _names_all(drug_tokens(text), medicine.get(str(aid), set())):
            final, source = ASSESSED, "Rule: names the appraised medicine"
        else:
            final, source = COMPARATOR, "Rule: default comparator"
        roles.append(final)
        sources.append(source)
        # A service row never passes its role on: the "Total" under
        # "Adalimumab / Additionally required SHI services" is the
        # comparator's total, not a service.
        prev_key = key
        if final != SERVICES:
            prev_role = final
    out[ROLE] = roles
    out["role_source"] = sources
    out["fix_version"] = FIX_VERSION
    return out


def ensure_fixed(costs, recent=None):
    """Apply fix_costs unless this exact version has already been applied.
    Safe to call on the workbook sheet or on an already repaired parquet."""
    if costs is None or not len(costs):
        return costs
    if "fix_version" in costs.columns and (costs["fix_version"] == FIX_VERSION).all():
        return costs
    return fix_costs(costs, recent)


# ---------------------------------------------------------------- CLI
LOCKED = ("Windows would not let Python open {path}.\n"
          "It is almost always open in Excel, or OneDrive is syncing it.\n"
          "Close it in Excel (and any EXCEL.EXE left in Task Manager), let "
          "OneDrive finish, then run this again.")


def _open_book(workbook):
    """Open the workbook once, with python-calamine when it is installed and
    pandas' default (openpyxl) otherwise."""
    import importlib.util
    fast = importlib.util.find_spec("python_calamine") is not None
    if not fast:
        print("Reading with openpyxl (python-calamine is faster but not needed)...")
    try:
        return pd.ExcelFile(workbook, engine="calamine" if fast else None)
    except PermissionError:
        raise SystemExit(LOCKED.format(path=workbook)) from None


def report(fixed, path):
    summary = [
        ("Rows", len(fixed)),
        ("Resolutions", fixed["appraisal_id"].nunique()),
        ("Amount as printed", int((fixed["cost_check"] == AS_PRINTED).sum())),
        ("Re-read from printed line", int((fixed["cost_check"] == RE_READ).sum())),
        ("Verify in source", int((fixed["cost_check"] == VERIFY).sum())),
        ("Labels with amount text removed",
         int((fixed["parsed_label"].fillna("").astype(str).str.strip() != fixed[LABEL]).sum())),
        ("Role from the parser", int((fixed["role_source"] == "Parser").sum())),
        ("Role set by rule", int((fixed["role_source"] != "Parser").sum())),
        ("Fix version", FIX_VERSION),
    ]
    cols = ["appraisal_id", "table_block", "document_page", "parsed_label", LABEL,
            "parsed_lower_EUR", "parsed_upper_EUR", LOWER, UPPER, "cost_check",
            "parsed_role", ROLE, "role_source", "source_line", "source_url"]
    cols = [c for c in cols if c in fixed.columns]
    with pd.ExcelWriter(path) as xw:
        pd.DataFrame(summary, columns=["Item", "Count"]).to_excel(xw, "Summary", index=False)
        fixed.loc[fixed["cost_check"] == VERIFY, cols].to_excel(xw, "Verify in source", index=False)
        fixed.loc[fixed["cost_check"] == RE_READ, cols].to_excel(xw, "Re-read from line", index=False)
        fixed.loc[fixed["role_source"] != "Parser", cols].to_excel(xw, "Roles set by rule", index=False)
    return summary


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workbook", default=WORKBOOK)
    ap.add_argument("--report", default="gba_cost_fix_report.xlsx")
    ap.add_argument("--report-only", action="store_true",
                    help="write the report but leave the parquet copy alone")
    args = ap.parse_args()
    if not os.path.exists(args.workbook):
        raise SystemExit(f"{args.workbook} not found")
    book = _open_book(args.workbook)
    try:
        costs = book.parse(SHEET)
        recent = book.parse(RECENT)
    except PermissionError:
        raise SystemExit(LOCKED.format(path=args.workbook)) from None
    finally:
        book.close()
    fixed = fix_costs(costs, recent)
    try:
        summary = report(fixed, args.report)
    except PermissionError:
        raise SystemExit(LOCKED.format(path=args.report)) from None
    for item, count in summary:
        print(f"  {item:<34}{count:>10,}" if isinstance(count, int) else f"  {item:<34}{count:>10}")
    print(f"\nreport -> {args.report}")
    target = os.path.join(PARQUET_DIR, SHEET + ".parquet")
    if not args.report_only and os.path.isdir(PARQUET_DIR):
        frame = fixed.copy()
        for col in frame.columns:
            if frame[col].dtype == object:
                mask = frame[col].notna()
                frame[col] = frame[col].astype(str).where(mask, None)
        try:
            frame.to_parquet(target, compression="zstd", index=False)
        except PermissionError:
            raise SystemExit(LOCKED.format(path=target)) from None
        print(f"parquet -> {target}")


if __name__ == "__main__":
    main()
