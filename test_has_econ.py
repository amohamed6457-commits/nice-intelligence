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

        # The shipping check: 5 of 7 figures found on their page, 1 made up
        q = again["quality"]
        check("quality counts", (q["records"], q["icers"], q["icers_verified"], q["summary"]),
              (7, 1, 1, "Verified"))
        strict = {"min_verified": E.MIN_VERIFIED, "max_unconfirmed": E.MAX_UNCONFIRMED,
                  "max_scanned": E.MAX_SCANNED}
        lenient = {"min_verified": 0.5, "max_unconfirmed": 0.2, "max_scanned": 0.5}
        ok, why = E.ready(q, strict)
        check("held back at the default bar", (ok, len(why)), (False, 2))
        check("reason names the share", any("71% of figures found" in w for w in why), True)
        check("ships at a lower bar", E.ready(q, lenient)[0], True)

        import gzip
        data = E.assemble([opinion], strict)
        check("combined file keeps everything", len(data["opinions"]), 1)
        with gzip.open(E.PLATFORM, "rt", encoding="utf-8") as f:
            check("platform file holds back the opinion", len(json.load(f)["opinions"]), 0)
        check("review workbook", os.path.exists(E.REVIEW), True)
        check("quality workbook", os.path.exists(E.QUALITY), True)
        import pandas as pd
        quality_rows = pd.read_excel(E.QUALITY, sheet_name="Opinions")
        check("quality says why", (quality_rows.iloc[0]["Ships"],
                                   "found on their page" in quality_rows.iloc[0]["Why not"]),
              ("No", True))
        records = SC.load_extraction(E.COMBINED)
        check("scorer reads the output", len(records), len(result["records"]))
        E.assemble([opinion], lenient)
        with gzip.open(E.PLATFORM, "rt", encoding="utf-8") as f:
            check("platform file ships it at the lower bar", len(json.load(f)["opinions"]), 1)

        # 16 Dec: a control character from a PDF's text layer in a quote broke
        # the review workbook, and with it everything written after it
        with open(E.opinion_path(opinion), encoding="utf-8") as f:
            stored = json.load(f)
        stored["records"][1]["quote"] += "\x0c\x02"
        stored["records"][1]["notes"] = "form\x0cfeed"
        with open(E.opinion_path(opinion), "w", encoding="utf-8") as f:
            json.dump(stored, f)
        for path in (E.PLATFORM, E.REVIEW, E.QUALITY):
            os.remove(path)
        E.assemble([opinion], lenient)
        check("control characters do not stop the outputs",
              [os.path.exists(x) for x in (E.PLATFORM, E.QUALITY, E.REVIEW)], [True, True, True])
        real_review = E.write_review
        E.write_review = lambda done: (_ for _ in ()).throw(ValueError("Excel said no"))
        try:
            os.remove(E.PLATFORM)
            E.assemble([opinion], lenient)
        finally:
            E.write_review = real_review
        check("a failing workbook never stops the platform file", os.path.exists(E.PLATFORM), True)
        with gzip.open(E.PLATFORM, "rt", encoding="utf-8") as f:
            shipped_text = f.read()
        check("platform file is clean", "\\f" in shipped_text or "\\u000c" in shipped_text, False)

        # The platform panel reads the shipped file only
        import has_econ_panel as P
        P._load.clear()
        check("panel finds the opinion", P.opinion("CT-99999") is not None, True)
        check("panel headline", P.headline("CT-99999"), "€124,000/QALY vs docétaxel")
        _head, icers, by_type, unconfirmed = P._split(P.opinion("CT-99999"))
        check("unconfirmed kept apart", sorted(r["type"] for r in unconfirmed), ["pack_price"])
        check("confirmed prices in the tables", len(by_type.get("pack_price", [])), 1)
        html = P.summary_html(P.opinion("CT-99999"))
        check("reservation chip", "Important methodological reservation" in html, True)
        check("weak summary fields hidden for the API",
              ("ICER interpretable" in html, "Collective perspective" in html), (False, False))
        doubled = dict(P.opinion("CT-99999"))
        price = next(r for r in doubled["records"] if r["type"] == "pack_price" and r.get("ht_eur") == 2960.5)
        doubled["records"] = doubled["records"] + [dict(price, page=40, check="Figures verified, wording not found")]
        check("a repeated record is shown once, the better-checked copy",
              [(r["page"], r["check"]) for r in P._split(doubled)[2]["pack_price"]], [(2, "Verified")])
        check("summary page link", "medz_avis_efficience.pdf#page=1" in html, True)
        table = P.selection_table(["CT-99999", "CT-00000"], {"CT-99999": "medzumab"})
        check("selection table rows", (len(table), table.iloc[0]["ICER (€)"], table.iloc[0]["Per"],
                                       table.iloc[0]["Drug"]), (1, 124000.0, "QALY", "medzumab"))
        check("cost-effectiveness filter", "CT-99999" in P.ids_with_icer(), True)
        check("euro format", [P.eur(2960.5), P.eur(574390), P.eur(-1234.5), P.eur(None)],
              ["€2,960.50", "€574,390", "−€1,234.50", ""])
        check("percent format", [P.pct(-0.1, True), P.pct(0.8), P.pct(12.5), P.plain(1.70)],
              ["−10%", "80%", "12.5%", "1.7"])
        frame = P._frame(by_type["pack_price"], "https://www.has-sante.fr/x.pdf", "pack_price")
        check("empty columns dropped", "With fees (€)" in frame.columns, False)
        check("page link column", frame.iloc[0]["Page"], "https://www.has-sante.fr/x.pdf#page=2")

        # A part of the PDF with euro amounts that came back empty is caught
        long_doc = [{"page": i, "text": ("Prix 1 200,00 € ; 3 400,50 € ; 980 €" if 31 <= i <= 34
                                         else "texte"), "scanned": False} for i in range(1, 41)]
        texts = ['{"type": "pack_price", "page": 3, "quote": "x"}', ""]
        q2 = E.quality([{"type": "pack_price", "page": 3, "check": "Verified"}], long_doc, texts)
        check("empty part flagged", q2["empty_parts"], ["31–40"])
        check("empty part holds back", any("31–40" in w for w in E.ready(q2, lenient)[1]), True)
        q3 = E.quality([{"type": "pack_price", "page": 3, "check": "Verified"}], long_doc, texts[:1] + [None])
        check("missing part holds back", E.ready(q3, lenient)[1][0], "part of the output is missing: run again")

        # An opinion finished by an older version is re-checked, no API call
        with open(E.opinion_path(opinion), encoding="utf-8") as f:
            stored = json.load(f)
        stored.pop("quality"); stored["pipeline_version"] = "2026-12-16a"
        with open(E.opinion_path(opinion), "w", encoding="utf-8") as f:
            json.dump(stored, f)
        E.refresh_stale([opinion], "claude-test")
        with open(E.opinion_path(opinion), encoding="utf-8") as f:
            refreshed = json.load(f)
        check("stale opinion re-checked", ("quality" in refreshed, refreshed["usage"]["input_tokens"]),
              (True, 2100))

        # Re-checking an opinion never extracted writes nothing, so it cannot
        # block the batch that would extract it
        fresh = dict(opinion, appraisal_id="CT-88888")
        shutil.copy(os.path.join(E.PDF_DIR, "CT-99999.pdf"), os.path.join(E.PDF_DIR, "CT-88888.pdf"))
        check("re-check of an unextracted opinion is a no-op",
              (E.process(fresh, None, "m", revalidate=True), os.path.exists(E.opinion_path(fresh)),
               E.complete(fresh)), (None, False, False))

        # Message Batches, against a stand-in for the API
        check_batches(opinion)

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


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload


def check_batches(opinion):
    """Submit and collect with requests.post / requests.get replaced: the
    opinion's saved output is removed, sent as a batch, comes back as a batch
    result; then the user's case on 16 Dec: a batch marked collected by an
    earlier run whose parts were never saved; then a batch whose parts failed."""
    import io
    import contextlib
    import requests
    for k in range(3):
        if os.path.exists(E.raw_path(opinion, k)):
            os.remove(E.raw_path(opinion, k))
    os.remove(E.opinion_path(opinion))
    sent, preflights = [], []

    def fake_post(url, headers=None, json=None, timeout=None):
        if url == E.API_URL:
            preflights.append(dict(json))
            if "temperature" in json:   # what the API said on 16 Dec
                return _Resp(400, None, '{"type":"error","error":{"type":"invalid_request_error",'
                                        '"message":"`temperature` is deprecated for this model."}}')
            return _Resp(200, {"content": [{"type": "text", "text": "OK"}]})
        sent.append(json)
        return _Resp(200, {"id": f"msgbatch_{len(sent)}"})

    text = "\n".join(json.dumps(x, ensure_ascii=False) for x in LINES + TAIL)
    good = json.dumps({"custom_id": "CT-99999__1", "result": {"type": "succeeded", "message": {
        "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
        "usage": {"input_tokens": 5000, "output_tokens": 1200}}}})
    errored = json.dumps({"custom_id": "CT-99999__1", "result": {"type": "errored", "error": {
        "type": "error", "error": {"type": "invalid_request_error",
                                   "message": "Your credit balance is too low"}}}})
    world = {"status": ["in_progress", "ended"], "results": good}
    polls = []

    def fake_get(url, headers=None, timeout=None):
        polls.append(url)
        if url.endswith("/results"):
            return _Resp(200, None, world["results"])
        status = world["status"].pop(0) if len(world["status"]) > 1 else world["status"][0]
        if status != "ended":
            return _Resp(200, {"processing_status": status, "request_counts": {"processing": 1}})
        return _Resp(200, {"processing_status": "ended", "results_url": url + "/results",
                           "request_counts": {"succeeded": 1}})

    real_post, real_get, real_api = requests.post, requests.get, E.post
    requests.post, requests.get = fake_post, fake_get
    E.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no direct call expected"))
    try:
        E.batch_submit([opinion], "test-key", "claude-test")
        check("test request retried without temperature",
              ["temperature" in b for b in preflights], [True, False])
        check("test request shaped like the real ones",
              (preflights[-1]["max_tokens"], preflights[-1]["system"][0]["text"] == E.SYSTEM,
               any(b.get("type") == "image" for b in preflights[-1]["messages"][0]["content"])),
              (E.MAX_TOKENS, True, True))
        check("one batch sent", len(sent), 1)
        item = sent[0]["requests"][0]
        check("batch sent without temperature", "temperature" in item["params"], False)
        check("custom id", item["custom_id"], "CT-99999__1")
        check("batch output cap", item["params"]["max_tokens"], E.MAX_TOKENS)
        check("batch state saved", E._load_state()["batches"], ["msgbatch_1"])
        check("no second submit while running",
              _raises(lambda: E.batch_submit([opinion], "test-key", "claude-test")), True)

        waiting = E.batch_collect([opinion], "test-key", "claude-test")
        check("collected and checked", (waiting, E.complete(opinion)), (0, True))

        # 16 Dec: an earlier run marked the batch collected, nothing was saved
        for k in range(3):
            if os.path.exists(E.raw_path(opinion, k)):
                os.remove(E.raw_path(opinion, k))
        os.remove(E.opinion_path(opinion))
        state = E._load_state()
        state["collected"] = ["msgbatch_1"]
        E._save_state(state)
        E.batch_collect([opinion], "test-key", "claude-test")
        check("results read again and saved", E.complete(opinion), True)

        # parts that fail in the batch are reported with the API's reason
        os.remove(E.raw_path(opinion, 0))
        os.remove(E.opinion_path(opinion))
        world["results"] = errored
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            E.batch_collect([opinion], "test-key", "claude-test")
        said = out.getvalue()
        check("failure reason shown", "credit balance is too low" in said, True)
        check("tells you to resend", "run --batch submit" in said, True)
        check("not complete after failures", E.complete(opinion), False)

        # resending sends only what is missing
        sent.clear()
        E.batch_submit([opinion], "test-key", "claude-test")
        check("resend only the missing part", [r["custom_id"] for r in sent[0]["requests"]],
              ["CT-99999__1"])
        world["status"], world["results"] = ["ended"], good
        E.batch_collect([opinion], "test-key", "claude-test")
        check("complete after the resend", E.complete(opinion), True)
    finally:
        requests.post, requests.get, E.post = real_post, real_get, real_api
    with open(E.opinion_path(opinion), encoding="utf-8") as f:
        done = json.load(f)
    check("batch result checked like a direct one",
          sorted(r["check"] for r in done["records"] if r["type"] == "pack_price"),
          ["Not found on page", "Verified"])


def _raises(fn):
    try:
        fn()
    except (Exception, SystemExit):
        return True
    return False


if __name__ == "__main__":
    main()
