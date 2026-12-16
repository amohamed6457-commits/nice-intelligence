"""Offline tests for the HAS economic extraction: a made-up French opinion
as a real PDF, and a stand-in for the Claude API. No network, no API key.

    python test_has_econ.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import extract_has_econ as E
import has_econ_schema as S
import score_has_econ as SC

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def make_pdf(path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from PIL import Image
    c = canvas.Canvas(path, pagesize=A4)
    lines = {
        1: ["Avis d'efficience - MEDZ (medzumab)",
            "Conclusion de la CEESP",
            "Le RDCR de MEDZ versus docétaxel est estimé à 124 000 €/QALY dans l'analyse de",
            "référence. La CEESP émet une réserve importante sur la modélisation de la survie."],
        2: ["Tableau 3 - Prix des traitements",
            "MEDZ 100 mg, boîte de 30 comprimés    2 960,50 €    2 964,07 €",
            "Honoraire de dispensation par boîte    1,02 €    0,51 €"],
        4: ["Le coût annuel de traitement par MEDZ est estimé à 38 664,39 € par patient.",
            "Analyse de sensibilité : le RDCR varie de 98 000 € à 151 000 €/QALY."],
    }
    for page in (1, 2, 3, 4):
        if page == 3:
            img = os.path.join(os.path.dirname(path), "scan.png")
            Image.new("RGB", (400, 200), (240, 240, 240)).save(img)
            c.drawImage(img, 100, 500, 400, 200)
        else:
            y = 780
            for line in lines[page]:
                c.drawString(60, y, line)
                y -= 22
        c.showPage()
    c.save()


LINES = [
    {"type": "opinion", "page": 1, "table": "", "quote": "réserve importante",
     "opinion_type": "Avis d'efficience", "base_case_icers": 1, "reservation_level": "important",
     "icer_interpretable": "Yes", "price_used": "Claimed price", "model_type": "Partitioned survival",
     "time_horizon": "15", "perspective": "Collective", "discount_rate": 2.5, "notes": ""},
    {"type": "icer", "page": 1, "table": "", "quote": "Le RDCR de MEDZ versus docétaxel est estimé à 124 000 €/QALY",
     "population": "Adults", "comparator": "docétaxel", "icer": 124000, "range_lower": None,
     "range_upper": None, "outcome_unit": "QALY", "notes": ""},
    {"type": "pack_price", "page": 2, "table": "T3", "quote": "MEDZ 100 mg, boîte de 30 comprimés 2 960,50 € 2 964,07 €",
     "treatment": "MEDZ", "presentation": "30 tablets × 100 mg", "ht_eur": 2960.5, "ttc_eur": 2964.07,
     "with_fees_eur": None, "status": "Reported", "notes": ""},
    # cites page 1, printed on page 2: corrected
    {"type": "dispensing_fee", "page": 1, "table": "T3", "quote": "Honoraire de dispensation par boîte 1,02 € 0,51 €",
     "treatment": "MEDZ", "charge_basis": "Pack", "fee_1": 1.02, "fee_2": 0.51, "fee_3": None,
     "fee_4": None, "total_eur": None, "total_basis": "Sum of fees", "notes": ""},
    # a figure the page does not print
    {"type": "pack_price", "page": 2, "table": "", "quote": "MEDZ 200 mg, boîte de 60",
     "treatment": "MEDZ", "presentation": "60 tablets", "ht_eur": 9999, "ttc_eur": None,
     "with_fees_eur": None, "status": "Reported", "notes": ""},
    # the scanned page
    {"type": "care_cost", "page": 3, "table": "", "quote": "Hospitalisation 4 512 €",
     "category": "Adverse event", "service": "Hospitalisation", "cost_basis": "Per event",
     "amount_eur": 4512, "notes": ""},
]
TAIL = [
    {"type": "annual_cost", "page": 4, "table": "", "quote": "Le coût annuel de traitement par MEDZ est estimé à 38 664,39 €",
     "treatment": "MEDZ", "cost_basis": "Per year", "annual_eur": "38 664,39 €", "status": "Reported", "notes": ""},
    {"type": "cost_range", "page": 4, "table": "", "quote": "le RDCR varie de 98 000 € à 151 000 €/QALY",
     "item": "MEDZ", "input_basis": "Acquisition", "base_eur": None, "low_eur": None, "high_eur": None,
     "icer_low": 98000, "icer_high": 151000, "notes": ""},
]


def fake_post_factory(calls):
    def fake_post(key, body, tries=6):
        calls.append(body)
        user = body["messages"][0]["content"]
        images = [b for b in user if b.get("type") == "image"]
        check("scanned page sent as an image", len(images), 1)
        if len(body["messages"]) == 1:
            text = "\n".join(json.dumps(x, ensure_ascii=False) for x in LINES)
            text += '\n{"type": "pack_price", "page": 2, "quote": "cut off'
            return {"content": [{"type": "text", "text": text}], "stop_reason": "max_tokens",
                    "usage": {"input_tokens": 1000, "output_tokens": 900}}
        text = "not json at all\n" + "\n".join(json.dumps(x, ensure_ascii=False) for x in TAIL)
        return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1100, "output_tokens": 200}}
    return fake_post


def main():
    old = os.getcwd()
    tmp = tempfile.mkdtemp(prefix="has_econ_test_")
    os.chdir(tmp)
    try:
        opinion = {"appraisal_id": "CT-99999", "medicine": "MEDZ",
                   "url": "https://www.has-sante.fr/upload/docs/application/pdf/medz_avis_efficience.pdf"}
        os.makedirs(E.PDF_DIR, exist_ok=True)
        make_pdf(os.path.join(E.PDF_DIR, "CT-99999.pdf"))

        pages = E.read_pages(os.path.join(E.PDF_DIR, "CT-99999.pdf"))
        check("pages read", len(pages), 4)
        check("scanned detection", [p["scanned"] for p in pages], [False, False, True, False])
        check("french numbers on page", {2960.5, 2964.07} <= E.page_values(pages[1]["text"]), True)
        check("thousands with spaces", 124000.0 in E.page_values(pages[0]["text"]), True)
        check("non-HAS url refused", _raises(lambda: E.fetch_pdf("https://www.nice.org.uk/x.pdf", "x.pdf")), True)

        calls = []
        real_post = E.post
        E.post = fake_post_factory(calls)
        try:
            result = E.process(opinion, "test-key", "claude-test")
        finally:
            E.post = real_post
        check("continued after max_tokens", len(calls), 2)
        check("continuation keeps the first call's input", calls[1]["messages"][0], calls[0]["messages"][0])
        check("continuation asks to go on", calls[1]["messages"][-1]["role"], "user")
        by = {(r["type"], r.get("ht_eur") or r.get("fee_1") or r.get("amount_eur") or r.get("annual_eur")
               or r.get("icer") or r.get("icer_low") or 0): r for r in result["records"]}
        check("icer verified", by[("icer", 124000.0)]["check"], "Verified")
        check("pack price verified", by[("pack_price", 2960.5)]["check"], "Verified")
        check("fee page corrected", by[("dispensing_fee", 1.02)]["check"], "Verified (page corrected)")
        check("fee page now 2", by[("dispensing_fee", 1.02)]["page"], 2)
        check("made-up figure caught", by[("pack_price", 9999.0)]["check"], "Not found on page")
        check("scanned page labelled", by[("care_cost", 4512.0)]["check"], "Scanned page — checked visually")
        check("string amount parsed", by[("annual_cost", 38664.39)]["check"], "Verified")
        check("range figures verified", by[("cost_range", 98000.0)]["check"], "Verified")
        op = [r for r in result["records"] if r["type"] == "opinion"][0]
        check("enum case fixed", op["reservation_level"], "Important")
        check("opinion wording checked", op["check"], "Verified")
        check("unreadable lines counted", result["unreadable_lines"], 1)
        check("usage summed", result["usage"], {"input_tokens": 2100, "output_tokens": 1100})
        check("raw output kept", os.path.exists(E.raw_path(opinion, 0)), True)

        # A rerun resumes from the saved output: no API call
        calls.clear()
        E.post = fake_post_factory(calls)
        try:
            again = E.process(opinion, "test-key", "claude-test", revalidate=True)
        finally:
            E.post = real_post
        check("revalidate makes no call", len(calls), 0)
        check("revalidate same records", len(again["records"]), len(result["records"]))

        data = E.assemble([opinion])
        check("combined file", os.path.exists(E.COMBINED) and len(data["opinions"]), 1)
        check("review workbook", os.path.exists(E.REVIEW), True)
        records = SC.load_extraction(E.COMBINED)
        check("scorer reads the output", len(records), len(result["records"]))

        # The platform panel reads the combined file
        import has_econ_panel as P
        P._load.clear()
        check("panel finds the opinion", P.opinion("CT-99999") is not None, True)
        check("panel headline", P.headline("CT-99999"), "€124,000/QALY vs docétaxel")
        _head, icers, by_type, unconfirmed = P._split(P.opinion("CT-99999"))
        check("unconfirmed kept apart", sorted(r["type"] for r in unconfirmed), ["pack_price"])
        check("confirmed prices in the tables", len(by_type.get("pack_price", [])), 1)
        html = P.summary_html(P.opinion("CT-99999"))
        check("reservation chip", "Important methodological reservation" in html, True)
        check("summary page link", "medz_avis_efficience.pdf#page=1" in html, True)
        table = P.selection_table(["CT-99999", "CT-00000"], {"CT-99999": "medzumab"})
        check("selection table rows", (len(table), table.iloc[0]["Base-case ICER"],
                                       table.iloc[0]["Drug"]), (1, "€124,000/QALY", "medzumab"))
        check("euro format", [P.eur(2960.5), P.eur(574390), P.eur(-1234.5), P.eur(None)],
              ["€2,960.50", "€574,390", "−€1,234.50", ""])
        check("percent format", [P.pct(-0.1, True), P.pct(0.8), P.pct(12.5), P.plain(1.70)],
              ["−10%", "80%", "12.5%", "1.7"])
        frame = P._frame(by_type["pack_price"], "https://www.has-sante.fr/x.pdf", "pack_price")
        check("empty columns dropped", "With fees (€)" in frame.columns, False)
        check("page link column", frame.iloc[0]["Page"], "https://www.has-sante.fr/x.pdf#page=2")

        # A chunked document: no chunk over the page cap
        many = [{"page": i, "text": "x" * 2400, "scanned": False} for i in range(1, 101)]
        parts = E.chunks(many)
        check("chunks cover every page", sum(b - a for a, b in parts), 100)
        check("chunk page cap", max(b - a for a, b in parts) <= E.PAGES_PER_CHUNK, True)

        # The scorer on the hand-coded workbook against itself
        gold_path = os.environ.get("HAS_GOLD")
        if gold_path and os.path.exists(gold_path):
            n, k = SC.export_gold(gold_path, "hand.json")
            check("hand-coded export", (n, k > 1500), (30, True))
            gold = SC.load_gold(gold_path)
            rows, fields, _, _ = SC.score(gold, [dict(r) for r in gold])
            check("gold vs gold recall", all(r["Recall"][0] == 1 for r in rows), True)
            check("gold vs gold opinion fields", all(f["Accuracy"][0] in (1, 1.0) or f["Compared"] == 0
                                                     for f in fields), True)
    finally:
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)

    if FAILS:
        print("\n".join(FAILS))
        print(f"\n{len(FAILS)} failed")
        sys.exit(1)
    print("has_econ: all checks passed")


def _raises(fn):
    try:
        fn()
    except Exception:
        return True
    return False


if __name__ == "__main__":
    main()
