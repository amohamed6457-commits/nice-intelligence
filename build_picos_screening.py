import argparse

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

FONT = "Arial"
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
BAND = PatternFill("solid", fgColor="EEF2F8")
INPUT = PatternFill("solid", fgColor="FFFF99")
QUIET = PatternFill("solid", fgColor="F2F2F2")
HEAD = Font(name=FONT, size=10, bold=True, color="FFFFFF")
BODY = Font(name=FONT, size=10)
BOLD = Font(name=FONT, size=10, bold=True)
SMALL = Font(name=FONT, size=9, italic=True, color="595959")
TITLE = Font(name=FONT, size=13, bold=True, color="1F3864")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
TOP = Alignment(vertical="top", wrap_text=True)

FIRST = 5

DECISIONS = [
    "Include",
    "Exclude: population",
    "Exclude: intervention",
    "Exclude: no comparator recorded",
    "Exclude: record type",
    "Exclude: withdrawn, superseded or terminated",
    "Exclude: duplicate of another record",
    "Unclear: cannot tell from the record",
]

AGENCIES = ["NICE", "G-BA", "HAS"]

TOPICS = {
    "psoriasis": {
        "question": "Across NICE, G-BA and HAS, what comparators have been "
                    "required for systemic therapy in moderate-to-severe "
                    "plaque psoriasis in adults?",
        "population": "Adults (18+) with moderate-to-severe plaque "
                      "psoriasis, eligible for systemic therapy.",
        "population_out": "Paediatric populations; mild disease; psoriatic "
                          "arthritis without skin involvement; other "
                          "dermatoses.",
        "intervention": "Any systemic biologic or targeted synthetic "
                        "therapy: TNF inhibitors, IL-17, IL-23 and IL-12/23 "
                        "inhibitors, PDE4 inhibitors, TYK2 inhibitors, JAK "
                        "inhibitors.",
        "intervention_out": "Topical therapy alone; phototherapy as the "
                            "only intervention; non-pharmacological care.",
    },
    "breast": {
        "question": "Across NICE, G-BA and HAS, what comparators have been "
                    "required for first-line endocrine-based therapy in "
                    "HR-positive, HER2-negative advanced breast cancer?",
        "population": "Adults with hormone receptor-positive, HER2-negative "
                      "locally advanced or metastatic breast cancer, not "
                      "previously treated with endocrine therapy for "
                      "advanced disease. Pre-, peri- and postmenopausal "
                      "populations are all in scope and should be recorded "
                      "separately - the agencies set different comparators "
                      "for each.",
        "population_out": "HER2-positive or triple-negative disease; early "
                          "or adjuvant settings; populations already "
                          "treated with endocrine therapy for advanced "
                          "disease.",
        "intervention": "CDK4/6 inhibitors and hormonal therapy: "
                        "palbociclib, ribociclib, abemaciclib, and "
                        "endocrine agents used with or against them.",
        "intervention_out": "Chemotherapy as the technology under "
                            "appraisal; PARP inhibitors; antibody-drug "
                            "conjugates; HER2-targeted therapy.",
    },
    "rcc": {
        "question": "Across NICE, G-BA and HAS, what comparators have been "
                    "required for systemic therapy in advanced or "
                    "metastatic renal cell carcinoma in patients who have "
                    "already had at least one prior systemic therapy?",
        "population": "Adults with advanced or metastatic renal cell "
                      "carcinoma, predominantly clear cell, who have "
                      "received at least one prior systemic therapy. "
                      "Record which prior therapy the appraisal assumes - "
                      "the agencies set different comparators after a "
                      "VEGF-targeted therapy than after immunotherapy, and "
                      "that distinction is the point of this question.",
        "population_out": "Untreated or first-line populations; adjuvant "
                          "or neoadjuvant settings; non-clear-cell "
                          "histology appraised separately; localised "
                          "disease.",
        "intervention": "Any systemic therapy appraised in the "
                        "previously-treated setting: VEGF and multikinase "
                        "inhibitors, mTOR inhibitors, PD-1 and PD-L1 "
                        "inhibitors, and combinations of these.",
        "intervention_out": "Surgery, ablation or radiotherapy as the "
                            "technology; first-line-only appraisals; "
                            "supportive care as the technology under "
                            "appraisal.",
    },
}


def protocol_rows(topic):
    spec = TOPICS[topic]
    return [
        ("Review question", spec["question"], ""),
        ("", "", ""),
        ("Population", spec["population"], "Exclude: population"),
        ("", spec["population_out"], ""),
        ("Intervention", spec["intervention"], "Exclude: intervention"),
        ("", spec["intervention_out"], ""),
        ("Comparator",
         "No restriction - the comparator is what is being collected. A "
         "record is eligible whatever comparator it names.",
         "Exclude: no comparator recorded"),
        ("Outcomes",
         "The record must state at least one comparator the agency "
         "required, or state explicitly that none was required.",
         "Exclude: no comparator recorded"),
        ("Comparator basis",
         "Record which role the comparator played. SCOPE - the agency "
         "designated it (G-BA zVT, the NICE final scope, a HAS comparateur "
         "cliniquement pertinent). CLINICAL - the technology was compared "
         "against it in trial evidence. ECONOMIC - it was the comparator "
         "in the cost-effectiveness model. One appraisal often has all "
         "three and they are often different; a precedent read from the "
         "wrong one is wrong.",
         ""),
        ("Record type (the S)",
         "NICE technology appraisal (STA or MTA), G-BA Beschluss with "
         "Tragende Grunde, HAS Commission de la Transparence avis. Current "
         "guidance only.",
         "Exclude: record type"),
        ("Status", "In force at the search date.",
         "Exclude: withdrawn, superseded or terminated"),
        ("Language",
         "No restriction - German and French records are in scope.", ""),
        ("", "", ""),
        ("ORDER OF EXCLUSION", "", ""),
        ("", "Where a record fails more than one criterion, record the one "
             "highest in this table. Without that rule two screeners "
             "exclude the same record for different reasons and the counts "
             "stop meaning anything.", ""),
        ("", "", ""),
        ("HOW TO RUN IT", "", ""),
        ("1. Manual first",
         "Fill Manual_search completely before opening the platform or the "
         "Platform_search sheet. Seeing the platform's answer first makes "
         "it impossible to measure what you would have found without it.",
         ""),
        ("2. Log the effort as you go",
         "Effort_log has the counters. Record tabs, documents and "
         "translation steps while you work, not from memory afterwards.",
         ""),
        ("3. Stop when you would hand it over",
         "Stop when you have what you would actually deliver. Note the "
         "clock when you reach three comparators for an agency, and keep "
         "going.", ""),
        ("4. Then the platform",
         "Run the same question in the platform and fill Platform_search.",
         ""),
        ("5. Reconcile last",
         "One row per distinct appraisal found by either method.", ""),
    ]


SEARCH_COLS = [
    ("#", 5),
    ("Agency", 10),
    ("Appraisal ID", 14),
    ("Product", 30),
    ("Indication as the agency wrote it", 46),
    ("Agency decision", 30),
    ("Comparison method", 26),
    ("How many comparators", 8),
    ("Comparator(s) recorded", 42),
    ("Basis (scope / clinical / economic)", 24),
    ("Source document", 40),
    ("Page or section", 15),
    ("Quote supporting the comparator", 60),
    ("Screening decision", 34),
    ("Notes", 38),
]

EFFORT_ROWS = [
    ("Minutes, start to finish", "How long the whole search took."),
    ("Minutes to three comparators per agency",
     "The clock when you first had three sourced comparators for each of "
     "the three agencies. Keep working after this."),
    ("Browser tabs opened", "Count them as you open them."),
    ("Documents opened (PDF or web)",
     "Every appraisal document, Beschluss, avis or committee paper."),
    ("Translation steps",
     "Every time you pasted text into a translator, or used one."),
    ("Records screened", "How many records you looked at in total."),
    ("Records included", "How many passed the criteria."),
]


def style_head(ws, row, count):
    for i in range(1, count + 1):
        cell = ws.cell(row=row, column=i)
        cell.font = HEAD
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BOX
    ws.row_dimensions[row].height = 32


def widths(ws, values):
    for i, width in enumerate(values, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width


def protocol_sheet(wb, topic):
    ws = wb.create_sheet("Protocol (PICOS)")
    ws["A1"] = "PICOS eligibility — HTA appraisal records"
    ws["A1"].font = TITLE
    ws["A2"] = ("The records being screened are appraisals from NICE, G-BA "
                "and HAS, not journal articles. Edit the yellow cells to "
                "change the question. Every exclusion must trace to a row "
                "here, and column C is the exact dropdown value to use.")
    ws["A2"].font = SMALL
    ws["A2"].alignment = TOP
    ws.merge_cells("A2:C2")
    ws.row_dimensions[2].height = 44

    head = 4
    for i, name in enumerate(["Criterion", "Definition",
                              "Exclusion code"], start=1):
        ws.cell(row=head, column=i, value=name)
    style_head(ws, head, 3)

    row = head
    for label, body, code in protocol_rows(topic):
        row += 1
        ws.cell(row=row, column=1, value=label).font = (
            BOLD if label and not body else BOLD)
        cell = ws.cell(row=row, column=2, value=body)
        cell.font = BODY
        if code:
            cell.fill = INPUT
        ws.cell(row=row, column=3, value=code).font = BODY
        ws.cell(row=row, column=3).fill = QUIET if code else PatternFill()
        for col in range(1, 4):
            ws.cell(row=row, column=col).alignment = TOP
            if label or body:
                ws.cell(row=row, column=col).border = BOX
        if body:
            ws.row_dimensions[row].height = max(30, min(72, len(body) // 1.6))
    widths(ws, [30, 78, 34])
    ws.freeze_panes = "A5"


def search_sheet(wb, title, intro):
    ws = wb.create_sheet(title)
    ws["A1"] = title.replace("_", " ")
    ws["A1"].font = TITLE
    ws["A2"] = intro
    ws["A2"].font = SMALL
    ws["A2"].alignment = TOP
    ws.merge_cells("A2:J2")
    ws.row_dimensions[2].height = 36

    head = 4
    for i, (name, _) in enumerate(SEARCH_COLS, start=1):
        ws.cell(row=head, column=i, value=name)
    style_head(ws, head, len(SEARCH_COLS))

    for row in range(FIRST, LAST + 1):
        ws.cell(row=row, column=1, value=row - FIRST + 1).font = BODY
        for col in range(1, len(SEARCH_COLS) + 1):
            cell = ws.cell(row=row, column=col)
            cell.font = BODY
            cell.alignment = TOP
            cell.border = BOX
            if (row - FIRST) % 2:
                cell.fill = BAND
        ws.row_dimensions[row].height = 30

    agency = DataValidation(
        type="list", formula1="='Dropdown options'!$C$3:$C$5",
        allow_blank=True, showDropDown=False)
    ws.add_data_validation(agency)
    agency.add(f"B{FIRST}:B{LAST}")

    decision = DataValidation(
        type="list",
        formula1=f"='Dropdown options'!$A$3:$A${2 + len(DECISIONS)}",
        allow_blank=True, showDropDown=False,
        errorTitle="Not on the list",
        error="Pick a decision from the dropdown, or add it to the "
              "Dropdown options sheet first.")
    ws.add_data_validation(decision)
    decision.add(f"J{FIRST}:J{LAST}")

    basis = DataValidation(
        type="list", formula1="='Dropdown options'!$I$3:$I$6",
        allow_blank=True, showDropDown=False)
    ws.add_data_validation(basis)
    basis.add(f"G{FIRST}:G{LAST}")

    widths(ws, [w for _, w in SEARCH_COLS])
    ws.freeze_panes = "B5"
    return ws


def effort_sheet(wb):
    ws = wb.create_sheet("Effort_log")
    ws["A1"] = "Effort"
    ws["A1"].font = TITLE
    ws["A2"] = ("Record these while you work, not from memory afterwards. "
                "Tabs, documents and translation steps are the measure that "
                "shows where the time goes — the two methods can take the "
                "same minutes and not be the same work.")
    ws["A2"].font = SMALL
    ws["A2"].alignment = TOP
    ws.merge_cells("A2:D2")
    ws.row_dimensions[2].height = 40

    head = 4
    for i, name in enumerate(["Measure", "Manual", "Platform",
                              "What it means"], start=1):
        ws.cell(row=head, column=i, value=name)
    style_head(ws, head, 4)

    row = head
    for label, meaning in EFFORT_ROWS:
        row += 1
        ws.cell(row=row, column=1, value=label).font = BOLD
        for col in (2, 3):
            cell = ws.cell(row=row, column=col)
            cell.fill = INPUT
            cell.border = BOX
            cell.number_format = "#,##0"
        ws.cell(row=row, column=4, value=meaning).font = BODY
        for col in range(1, 5):
            ws.cell(row=row, column=col).alignment = TOP
            ws.cell(row=row, column=col).border = BOX
        ws.row_dimensions[row].height = 34
    widths(ws, [42, 13, 13, 62])
    ws.freeze_panes = "A5"


def reconcile_sheet(wb):
    ws = wb.create_sheet("Reconcile")
    ws["A1"] = "Reconcile"
    ws["A1"].font = TITLE
    ws["A2"] = ("One row per distinct appraisal found by either method. Fill "
                "this only after both searches are done.")
    ws["A2"].font = SMALL
    ws["A2"].alignment = TOP
    ws.merge_cells("A2:G2")
    ws.row_dimensions[2].height = 30

    cols = [("Appraisal ID", 16), ("Agency", 10), ("Product", 28),
            ("Found by (MANUAL / PLATFORM / BOTH)", 32),
            ("Eligible (YES / NO / UNCLEAR)", 26),
            ("Comparator correct (YES / NO / UNVERIFIABLE)", 34),
            ("Notes", 44)]
    head = 4
    for i, (name, _) in enumerate(cols, start=1):
        ws.cell(row=head, column=i, value=name)
    style_head(ws, head, len(cols))
    for row in range(FIRST, FIRST + max(80, ROWS * 2)):
        for col in range(1, len(cols) + 1):
            cell = ws.cell(row=row, column=col)
            cell.font = BODY
            cell.alignment = TOP
            cell.border = BOX

    found = DataValidation(type="list",
                           formula1="='Dropdown options'!$E$3:$E$5",
                           allow_blank=True, showDropDown=False)
    ws.add_data_validation(found)
    span = max(80, ROWS * 2) - 1
    found.add(f"D{FIRST}:D{FIRST + span}")
    yes_no = DataValidation(type="list",
                            formula1="='Dropdown options'!$G$3:$G$5",
                            allow_blank=True, showDropDown=False)
    ws.add_data_validation(yes_no)
    yes_no.add(f"E{FIRST}:F{FIRST + span}")

    widths(ws, [w for _, w in cols])
    ws.freeze_panes = "A5"


def options_sheet(wb):
    ws = wb.create_sheet("Dropdown options")
    for col, title, values in ((1, "Screening decision", DECISIONS),
                               (3, "Agency", AGENCIES),
                               (5, "Found by",
                                ["MANUAL", "PLATFORM", "BOTH"]),
                               (7, "Yes / No", ["YES", "NO", "UNCLEAR"]),
                               (9, "Comparator basis",
                                ["scope", "clinical", "economic",
                                 "unclear"])):
        ws.cell(row=1, column=col, value=title).font = BOLD
        for i, value in enumerate(values, start=3):
            ws.cell(row=i, column=col, value=value).font = BODY
    widths(ws, [44, 3, 14, 3, 16, 3, 14, 3, 18])


def summary_sheet(wb):
    ws = wb.create_sheet("Summary", 0)
    ws["A1"] = "Result"
    ws["A1"].font = TITLE
    ws["A2"] = ("Counted from the two search sheets and the reconcile sheet. "
                "Nothing here is typed by hand.")
    ws["A2"].font = SMALL
    ws["A2"].alignment = TOP
    ws.merge_cells("A2:D2")
    ws.row_dimensions[2].height = 28

    head = 4
    for i, name in enumerate(["", "Manual", "Platform", ""], start=1):
        ws.cell(row=head, column=i, value=name)
    style_head(ws, head, 4)

    rows = [
        ("Records screened",
         f'=COUNTA(Manual_search!$C${FIRST}:$C${LAST})',
         f'=COUNTA(Platform_search!$C${FIRST}:$C${LAST})'),
        ("Included",
         f'=COUNTIF(Manual_search!$J${FIRST}:$J${LAST},"Include")',
         f'=COUNTIF(Platform_search!$J${FIRST}:$J${LAST},"Include")'),
        ("Excluded",
         f'=COUNTIF(Manual_search!$J${FIRST}:$J${LAST},"Exclude*")',
         f'=COUNTIF(Platform_search!$J${FIRST}:$J${LAST},"Exclude*")'),
        ("Unclear",
         f'=COUNTIF(Manual_search!$J${FIRST}:$J${LAST},"Unclear*")',
         f'=COUNTIF(Platform_search!$J${FIRST}:$J${LAST},"Unclear*")'),
        ("Records designating a scope comparator",
         f'=COUNTIF(Manual_search!$G${FIRST}:$G${LAST},"scope")',
         f'=COUNTIF(Platform_search!$G${FIRST}:$G${LAST},"scope")'),
        ("Records with a comparator recorded",
         f'=COUNTIF(Manual_search!$F${FIRST}:$F${LAST},"?*")',
         f'=COUNTIF(Platform_search!$F${FIRST}:$F${LAST},"?*")'),
        ("Records with a source document",
         f'=COUNTIF(Manual_search!$H${FIRST}:$H${LAST},"?*")',
         f'=COUNTIF(Platform_search!$H${FIRST}:$H${LAST},"?*")'),
        ("Records with a page or section",
         f'=COUNTIF(Manual_search!$I${FIRST}:$I${LAST},"?*")',
         f'=COUNTIF(Platform_search!$I${FIRST}:$I${LAST},"?*")'),
    ]
    row = head
    for label, left, right in rows:
        row += 1
        ws.cell(row=row, column=1, value=label).font = BODY
        for col, formula in ((2, left), (3, right)):
            cell = ws.cell(row=row, column=col, value=formula)
            cell.border = BOX
            cell.number_format = "#,##0"
        for col in range(1, 4):
            ws.cell(row=row, column=col).alignment = TOP

    row += 2
    ws.cell(row=row, column=1, value="Effort").font = BOLD
    for i, (label, _) in enumerate(EFFORT_ROWS):
        row += 1
        source = 4 + 1 + i
        ws.cell(row=row, column=1, value=label).font = BODY
        for col, letter in ((2, "B"), (3, "C")):
            cell = ws.cell(row=row, column=col,
                           value=f"=Effort_log!${letter}${source}")
            cell.border = BOX
            cell.number_format = "#,##0"

    row += 2
    ws.cell(row=row, column=1, value="Agreement").font = BOLD
    last = FIRST + max(80, ROWS * 2) - 1
    for label, formula in (
            ("Found by both",
             f'=COUNTIF(Reconcile!$D${FIRST}:$D${last},"BOTH")'),
            ("Manual only",
             f'=COUNTIF(Reconcile!$D${FIRST}:$D${last},"MANUAL")'),
            ("Platform only",
             f'=COUNTIF(Reconcile!$D${FIRST}:$D${last},"PLATFORM")'),
            ("Eligible records the platform found and you did not",
             f'=COUNTIFS(Reconcile!$D${FIRST}:$D${last},"PLATFORM",'
             f'Reconcile!$E${FIRST}:$E${last},"YES")'),
            ("Eligible records you found and the platform did not",
             f'=COUNTIFS(Reconcile!$D${FIRST}:$D${last},"MANUAL",'
             f'Reconcile!$E${FIRST}:$E${last},"YES")'),
            ("Platform comparators confirmed correct",
             f'=COUNTIFS(Reconcile!$D${FIRST}:$D${last},"PLATFORM",'
             f'Reconcile!$F${FIRST}:$F${last},"YES")'
             f'+COUNTIFS(Reconcile!$D${FIRST}:$D${last},"BOTH",'
             f'Reconcile!$F${FIRST}:$F${last},"YES")'),
            ("Platform comparators found wrong",
             f'=COUNTIFS(Reconcile!$D${FIRST}:$D${last},"PLATFORM",'
             f'Reconcile!$F${FIRST}:$F${last},"NO")'
             f'+COUNTIFS(Reconcile!$D${FIRST}:$D${last},"BOTH",'
             f'Reconcile!$F${FIRST}:$F${last},"NO")')):
        row += 1
        ws.cell(row=row, column=1, value=label).font = BODY
        ws.cell(row=row, column=1).alignment = TOP
        cell = ws.cell(row=row, column=2, value=formula)
        cell.border = BOX
        cell.number_format = "#,##0"

    row += 2
    ws.cell(row=row, column=1, value=(
        "Twenty records screened by one person is a pilot, not a "
        "measurement. It is enough to show whether the platform finds what "
        "a person finds, and not enough to put a precise accuracy figure in "
        "front of a client."))
    ws.cell(row=row, column=1).font = SMALL
    ws.cell(row=row, column=1).alignment = TOP
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    ws.row_dimensions[row].height = 46

    widths(ws, [52, 14, 14, 30])
    ws.freeze_panes = "A5"


ROWS = 50
LAST = FIRST + ROWS - 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--topic", default="breast", choices=sorted(TOPICS))
    ap.add_argument("--rows", type=int, default=25,
                    help="record rows per search sheet")
    args = ap.parse_args()

    global ROWS, LAST
    ROWS = args.rows
    LAST = FIRST + ROWS - 1

    wb = Workbook()
    wb.remove(wb.active)
    summary_sheet(wb)
    protocol_sheet(wb, args.topic)
    search_sheet(
        wb, "Manual_search",
        "Fill this in completely BEFORE opening the platform. Agency "
        "websites only, worked the way you normally would.")
    search_sheet(
        wb, "Platform_search",
        "The same question run in the platform. Do not open this sheet "
        "until Manual_search is finished.")
    effort_sheet(wb)
    reconcile_sheet(wb)
    options_sheet(wb)
    out = args.out or f"picos_screening_{args.topic}.xlsx"
    wb.save(out)
    print(f"-> {out}")
    print(f"   sheets: {', '.join(wb.sheetnames)}")
    print(f"   {ROWS} record rows per search sheet")


if __name__ == "__main__":
    main()
