"""Offline tests for the page checks of extract_has_econ.py, on a made-up
French opinion built as a real PDF (so PDFium's own quirks are in it: the
U+FFFE it leaves for a line-end hyphen, a table row read as one run of
numbers, thin spaces in thousands), plus a scanned page read by Tesseract.

    python test_has_checks.py

The OCR part runs only where Tesseract with French is installed.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import extract_has_econ as E

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def _font():
    import glob
    for pattern in ("/usr/share/fonts/**/DejaVuSans.ttf", "/usr/share/fonts/**/LiberationSans-Regular.ttf",
                    "C:/Windows/Fonts/arial.ttf"):
        found = glob.glob(pattern, recursive=True)
        if found:
            return found[0]
    return None


PAGES = {
    1: ["Avis d'efficience - MEDZ (medzumab)",
        "La CEESP considère que les événements indési-",       # a word cut at the line end
        "rables sont mal documentés dans le modèle ; le ratio coût-",   # a compound cut there
        "efficacité de MEDZ est de 574 390 €/QALY dans l'analyse de référence.",
        "Le scénario retenu donne 44\u2009170 € par QALY1 gagné.",       # thin space, footnote call
        "Le prix du traitement est de 45 000 € par an."],
    2: ["Tableau 12 - Coûts par poste (€)",
        "Vemurafenib 109 449 0 2 216 5 790 32 468 149 923",       # a table row: one run of numbers
        "KRd 3,17 280 499 0,46 132 186 287 035",
        "MEDZ boîte de 30 comprimés 2 960,50 €"],
    3: ["Discussion",
        "Les résultats sont sensibles à la survie. La CEESP considère que l'hypothèse de"],
    4: ["durée de traitement retenue par l'industriel est optimiste et favorable au produit.",
        "Fin de la discussion."],
    6: ["Annexe - Questions techniques",
        "Le coût d'acquisition seul représente 80 % du coût total de la prise en charge.",
        "Stratégie Coût total Coût incrémental",
        "MEDZ 382 816 264 543",
        "Docétaxel 118 273 -"],
}
SCAN_LINES = ["Coût annuel par patient : 12 345,67 €", "Source : avis de la CEESP"]


def make_pdf(path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    from PIL import Image, ImageDraw, ImageFont
    font = _font()
    pdfmetrics.registerFont(TTFont("F", font))
    c = canvas.Canvas(path, pagesize=A4)
    for page in range(1, 7):
        if page == 5:          # a scanned page: an image of text, no text layer
            img = Image.new("L", (1700, 500), 255)
            draw = ImageDraw.Draw(img)
            big = ImageFont.truetype(font, 46)
            for i, line in enumerate(SCAN_LINES):
                draw.text((60, 60 + i * 90), line, fill=0, font=big)
            img_path = os.path.join(os.path.dirname(path), "scan.png")
            img.save(img_path)
            c.drawImage(img_path, 40, 520, 510, 150)
        else:
            c.setFont("F", 10)
            y = 780
            for line in PAGES[page]:
                c.drawString(50, y, line)
                y -= 18
            if page == 3:          # push the sentence to the foot of the page
                c.drawString(50, 60, "Page 3")
        c.showPage()
    c.save()


def rec(type_, page, quote, **fields):
    r = {"type": type_, "appraisal_id": "CT-T1", "page": page, "table": "", "quote": quote}
    for name in E.S.field_names(type_):
        r.setdefault(name, None)
    r.update(fields)
    return r


def unit_tests():
    # numbers in a table row
    nums = E.page_numbers("Vemurafenib 109 449 0 2 216 5 790 32 468 149 923")
    for v in (109449, 0, 2216, 5790, 32468, 149923):
        check(f"row number {v}", v in nums, True)
    nums = E.page_numbers("KRd 3,17 280 499 0,46 132 186 287 035")
    for v in (3.17, 280499, 0.46, 132186, 287035):
        check(f"row number {v}", v in nums, True)
    check("thin space", 44170 in E.page_numbers("de 44\u2009170 €"), True)
    check("dot thousands", 1666589 in E.page_numbers("1.666.589 €"), True)
    check("decimal after groups", 19245.77 in E.page_numbers("19 245,77 €"), True)
    # a printed 0 does not stand for every small figure any more
    zero_page = E._page_info("Le prix est de 45 000 € par an.", False)
    check("QALY not matched by a 0", E.figure_on_page(2.57, zero_page["values"], zero_page["exact"]), False)
    check("cost not matched by a 0", E.figure_on_page(2960.5, zero_page["values"], zero_page["exact"]), False)
    check("printed figure still found", E.figure_on_page(45000, zero_page["values"], zero_page["exact"]), True)
    check("thousands still found", E.figure_on_page(45000, E.page_values("45 k€"), E.page_numbers("45 k€")), True)
    check("percent still found", E.figure_on_page(0.8, E.page_values("80 %"), ()), True)
    check("zero still found", E.figure_on_page(0, E.page_values("0 €"), ()), True)
    # quotes
    page = E._page_info("les événements indési\ufffe" "rables sont mal documentés ; coût\ufffe" "résultat de "
                        "574\u202f390 €/QALY1 et vemurafenib\ufffecobimetinib", False)
    for q in ("les événements indésirables sont mal documentés",
              "les événements indési rables sont mal documentés",
              "le coût-résultat de 574 390 €/QALY", "coût résultat de 574390 € / QALY",
              "vemurafenib- cobimetinib", "vemurafenib-cobimetinib"):
        check(f"quote found: {q}", E.quote_on_page(q, page), True)
    check("other wording not found", E.quote_on_page("la survie globale est surestimée", page), False)
    check("short quote unchecked", E.quote_on_page("RDCR de", page), None)
    check("short number quote checked", E.quote_on_page("57 558€", E._page_info("de 57 558 €", False)), True)
    # what an earlier run confirmed stays confirmed
    old_style = {"norm": E._norm("Analyse de référence : RDCR"), "words": {"analyse", "reference", "rdcr"}}
    check("first version still used", E.quote_on_page("Analyse de référence : RDCR", old_style), True)
    # a copied U+FFFE in a quote is a printed hyphen
    got = E.coerce({"type": "pricing_review", "page": 1, "quote": "coût\ufffeefficacité pour\u00adrait"}, "X")
    check("quote marks", got["quote"], "coût-efficacité pourrait")


def pdf_tests(tmp):
    pdf = os.path.join(tmp, "has_econ_pdfs", "CT-T1.pdf")
    os.makedirs(os.path.dirname(pdf))
    make_pdf(pdf)
    pages = E.read_pages(pdf)
    check("PDFium leaves U+FFFE for a line-end hyphen", "\ufffe" in pages[0]["text"], True)
    check("page 5 is a scan", [p["page"] for p in pages if p["scanned"]], [5])
    book = E.prepare(pages)
    cases = [
        ("word cut at a line end", rec("pricing_review", 1, "les événements indésirables sont mal documentés dans le modèle"),
         "Verified"),
        ("compound cut at a line end", rec("icer", 1, "le ratio coût-efficacité de MEDZ est de 574 390 €/QALY",
                                           icer=574390.0), "Verified"),
        ("thin space and footnote call", rec("scenario", 1, "Le scénario retenu donne 44 170 € par QALY gagné",
                                             result=44170.0), "Verified"),
        ("table row", rec("cost_by_arm", 2, "Vemurafenib 109 449 0 2 216 5 790 32 468 149 923",
                          a_eur=32468.0, b_eur=149923.0), "Verified"),
        ("table row with decimals", rec("model_result", 2, "KRd 3,17 280 499 0,46 132 186 287 035",
                                        cost_a=280499.0, qaly_a=3.17, delta_cost=132186.0, icer_qaly=287035.0),
         "Verified"),
        ("across a page break", rec("pricing_review", 3, "La CEESP considère que l'hypothèse de durée de "
                                    "traitement retenue par l'industriel est optimiste"), "Verified (across pages)"),
        ("cited on the wrong page", rec("pricing_review", 2, "Le coût d'acquisition seul représente 80 % du coût "
                                        "total de la prise en charge"), "Verified (page corrected)"),
        ("no page, no quote, specific figures", rec("model_result", None, "", cost_a=382816.0, cost_b=118273.0,
                                                    delta_cost=264543.0), "Verified (page corrected)"),
        ("made-up price", rec("pack_price", 2, "MEDZ boîte de 30 comprimés", ttc_eur=9999.5),
         "Wording found, check figures"),
        ("made-up QALY on a page with zeros", rec("model_result", 1, "Le prix du traitement est de 45 000 € par an",
                                                  qaly_a=2.57), "Wording found, check figures"),
        ("one plain figure, nowhere cited", rec("probability", None, "", probability=0.8), "Not found on page"),
        ("scanned page, no OCR", rec("care_cost", 5, "Coût annuel par patient : 12 345,67 €", amount_eur=12345.67),
         "Scanned page — checked visually"),
    ]
    by_name = {}
    for name, r, want in cases:
        missing = [f for f in E.S.numeric_fields(r["type"]) if f not in r]
        if missing:
            FAILS.append(f"{name}: test record lacks {missing}")
            continue
        got = E.check(r, book)
        by_name[name] = r
        check(name, got, want)
    check("wrong page corrected to 6", by_name["cited on the wrong page"]["page"], 6)
    check("missing page found", by_name["no page, no quote, specific figures"]["page"], 6)
    summary = rec("opinion", 3, "Les résultats sont sensibles à la survie. La CEESP considère que l'hypothèse "
                                "de durée de traitement retenue par l'industriel est optimiste")
    check("summary across a page break", E.check_opinion(summary, book), "Verified (across pages)")
    far = rec("opinion", 1, "Le coût d'acquisition seul représente 80 % du coût total")
    check("summary found further on", E.check_opinion(far, book), "Verified (page corrected)")
    check("summary page", far["page"], 6)
    q = E.quality([rec("care_cost", 5, "x", amount_eur=1.0, check="Scanned page — checked visually")],
                  pages, [None])
    check("scan counted without OCR", (q["scanned"], q["ocr_pages"]), (1, 0))
    return pdf, pages


def ocr_tests(tmp, pdf, pages):
    cmd, why = E.tesseract()
    if not cmd:
        print(f"  OCR tests skipped: {why}")
        return
    old = os.getcwd()
    os.chdir(tmp)
    try:
        op = {"appraisal_id": "CT-T1", "url": "https://www.has-sante.fr/x/CT-T1.pdf", "medicine": "MEDZ"}
        os.makedirs(os.path.dirname(E.raw_path(op, 0)), exist_ok=True)
        lines = [dict(rec("opinion", 1, "les événements indésirables sont mal documentés"),
                      opinion_type="Avis d'efficience", reservation_level="Important"),
                 rec("icer", 1, "le ratio coût-efficacité de MEDZ est de 574 390 €/QALY", icer=574390.0,
                     population="Adults", comparator="docetaxel"),
                 rec("care_cost", 5, "Coût annuel par patient : 12 345,67 €", amount_eur=12345.67),
                 rec("cost_by_arm", 2, "Vemurafenib 109 449 0 2 216 5 790 32 468 149 923",
                     a_eur=32468.0, b_eur=149923.0)]
        with open(E.raw_path(op, 0), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x, ensure_ascii=False) for x in lines))
        read = E.run_ocr([op], workers=2)
        check("OCR read the scanned page", read, 1)
        check("OCR saved", sorted(E._load_ocr(op)), [5])
        check("OCR not read twice", E.run_ocr([op], workers=2), 0)
        result = E.process(op, None, "claude-sonnet-5-5", revalidate=True, quiet=True)
        got = {r["type"]: r["check"] for r in result["records"]}
        check("record on the scanned page checked by OCR", got.get("care_cost"), "Verified (OCR)")
        check("text pages unchanged", (got.get("icer"), got.get("cost_by_arm"), got.get("opinion")),
              ("Verified", "Verified", "Verified"))
        check("OCR pages listed", result["ocr_pages"], [5])
        check("scanned rule counts unread scans only", (result["quality"]["scanned"],
                                                        result["quality"]["ocr_pages"]), (0, 1))
        ok, why = E.ready(result["quality"], {"min_verified": 0.85, "max_unconfirmed": 0.05, "max_scanned": 0.5})
        check("ships", (ok, why), (True, []))
    finally:
        os.chdir(old)


def main():
    tmp = tempfile.mkdtemp(prefix="hascheck-")
    try:
        unit_tests()
        pdf, pages = pdf_tests(tmp)
        ocr_tests(tmp, pdf, pages)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("has checks: FAILED")
        for f in FAILS:
            print("  " + f)
        sys.exit(1)
    print("has checks: all checks passed")


if __name__ == "__main__":
    main()
