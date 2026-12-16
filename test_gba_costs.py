"""Offline tests for the G-BA cost extraction: a made-up German resolution as
a real PDF, a stand-in for the Claude API, the checks, the shipping file, the
panel reading it, a batch round trip and the scorer. No network, no key.

    python test_gba_costs.py
"""
import gzip
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import extract_gba_costs as E
import extract_has_econ as H
import score_gba_costs as SC

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


URL = "https://www.g-ba.de/downloads/39-261-9999/2015-11-05_AM-RL-XII_Testinib_D-999_BAnz.pdf"
DOC = {"appraisal_id": "D-999", "medicine": "Testinib", "url": URL, "decision_date": "2015-11-05"}

PAGES = {
    1: ["1. Zusatznutzen des Arzneimittels im Verhaeltnis zur zweckmaessigen Vergleichstherapie",
        "a) Erwachsene mit nicht vorbehandeltem Testkrebs",
        "Zweckmaessige Vergleichstherapie: Cisplatin in Kombination mit Pemetrexed",
        "Anhaltspunkt fuer einen geringen Zusatznutzen.",
        "2. Anzahl der Patienten: a) ca. 1.530 bis 3.590 Patienten"],
    2: ["4. Therapiekosten - Jahrestherapiekosten pro Patient",
        "Testinib 34.402,68 €",
        "Testinib + Partner (gesamt) 95.519,49 € - 98.941,69 €",
        "Testinib 52.849,64 €   Partner 42.669,85 € - 46.092,05 €",
        "Cisplatin + Pemetrexed 72.587,96 € - 73.055,80 €"],
    3: ["Kosten der Arzneimittel: Testinib 28 x 40 mg Tabletten 2.797,37 € [1,77 €; 156,49 €] 2.639,11 €",
        "Zuschlag fuer die Herstellung einer zytostatikahaltigen parenteralen Zubereitung 81 €",
        "Pemetrexed 81 € x 17,4 Zyklen = 1.409,40 €"],
}


def make_pdf(path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path, pagesize=A4)
    for n in (1, 2, 3):
        y = 780
        for line in PAGES[n]:
            c.drawString(50, y, line)
            y -= 22
        c.showPage()
    c.save()


LINES = [
    {"type": "population", "page": 1, "quote": "Anhaltspunkt fuer einen geringen Zusatznutzen",
     "group": "a", "population": "Adults, untreated", "patients_low": 1530, "patients_high": 3590,
     "comparator": "Cisplatin + Pemetrexed", "benefit": "minor", "certainty": "Hint"},
    {"type": "annual", "page": 2, "quote": "Testinib 34.402,68 €", "group": "a", "arm": "Assessed",
     "option": "Testinib", "period": "Annual", "line_type": "Treatment", "item": "Testinib",
     "low": 34402.68, "high": 34402.68},
    {"type": "annual", "page": 2, "quote": "Cisplatin + Pemetrexed 72.587,96 € - 73.055,80 €",
     "group": "a", "arm": "Comparator", "option": "Cisplatin + Pemetrexed", "period": "Annual",
     "line_type": "Treatment", "item": "Cisplatin + Pemetrexed", "low": 72587.96, "high": 73055.80},
    # a regimen total and its components: they add up
    {"type": "annual", "page": 2, "quote": "Testinib + Partner (gesamt) 95.519,49 € - 98.941,69 €",
     "group": "b", "arm": "Assessed", "option": "Testinib + Partner", "period": "Annual",
     "line_type": "Regimen total", "item": "Total", "low": 95519.49, "high": 98941.69},
    {"type": "annual", "page": 2, "quote": "Testinib 52.849,64 €", "group": "b", "arm": "Assessed",
     "option": "Testinib + Partner", "period": "Annual", "line_type": "Component", "item": "Testinib",
     "low": 52849.64, "high": 52849.64},
    {"type": "annual", "page": 2, "quote": "Partner 42.669,85 € - 46.092,05 €", "group": "b",
     "arm": "Assessed", "option": "Testinib + Partner", "period": "Annual", "line_type": "Component",
     "item": "Partner", "low": 42669.85, "high": 46092.05},
    # cites page 2, printed on page 3: corrected
    {"type": "pack", "page": 2, "quote": "Testinib 28 x 40 mg Tabletten 2.797,37 €", "group": "All",
     "arm": "Assessed", "product": "Testinib", "presentation": "28 x 40 mg", "basis": "Pharmacy retail",
     "before": 2797.37, "rebate_130": 1.77, "rebate_130a": 156.49, "after": 2639.11},
    {"type": "preparation", "page": 3, "quote": "Pemetrexed 81 € x 17,4 Zyklen = 1.409,40 €",
     "group": "a", "arm": "Comparator", "drug": "Pemetrexed", "service": "Cytotoxic preparation",
     "unit_price": 81, "count_low": 17.4, "count_high": 17.4, "low": 1409.40, "high": 1409.40},
    {"type": "qualification", "page": 3, "quote": "Zuschlag fuer die Herstellung",
     "area": "Preparation", "finding": "Preparation charges follow the Hilfstaxe."},
]
WRONG = {"type": "pack", "page": 3, "quote": "Testinib 56 x 40 mg", "group": "All", "arm": "Assessed",
         "product": "Testinib", "presentation": "56 x 40 mg", "before": 5000.0, "rebate_130": 1.77,
         "rebate_130a": 100.0, "after": 4800.0}


def fake_post(lines):
    calls = []

    def post(key, body, tries=6):
        calls.append(body)
        check("no temperature sent", "temperature" in body, False)
        text = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines)
        return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 3000, "output_tokens": 900}}
    return post, calls


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload


def main():
    old = os.getcwd()
    tmp = tempfile.mkdtemp(prefix="gba_costs_test_")
    os.chdir(tmp)
    try:
        os.makedirs(E.PDF_DIR, exist_ok=True)
        make_pdf(os.path.join(E.PDF_DIR, "D-999.pdf"))
        check("non-G-BA url refused", _raises(lambda: E.fetch_pdf("https://www.has-sante.fr/x.pdf", "x.pdf")), True)
        _pdf, pages = E.load_document(DOC)
        values = E.values_on_page(pages[1]["text"])
        check("German amounts read", {34402.68, 95519.49, 72587.96} <= values, True)

        post, calls = fake_post(LINES + [WRONG])
        real = H.post
        H.post = post
        try:
            result = E.process(DOC, "k", "claude-test")
        finally:
            H.post = real
        check("one request for a short resolution", len(calls), 1)
        check("price dates read", [E.price_date([{"text": x, "scanned": False}]) for x in (
            "Kosten nach Abzug gesetzlich vorgeschriebener Rabatte (Stand Lauer-Taxe: 15. Oktober 2015)",
            "Costs after deduction of statutory rebates, LAUER-TAXE® last revised: 1 October 2015",
            "Stand Lauer-Taxe: 01.06.2021 ... beschlossen am 17. Juni 2021",
            "Stand: 15. März 2014 (Lauer-Taxe)",
            "The decision of 17 June 2021 enters into force")],
              ["2015-10-15", "2015-10-01", "2021-06-01", "2014-03-15", None])
        check("price date carried to the panel", E.to_panel({**result, "price_date": "2015-10-01"})
              ["price_date"], "2015-10-01")
        recs = {(r["type"], r.get("item") or r.get("product") or r.get("drug") or r.get("group"),
                 r.get("low") or r.get("before") or r.get("patients_low")): r for r in result["records"]}
        check("population verified", recs[("population", "a", 1530.0)]["check"], "Verified")
        check("benefit word fixed", recs[("population", "a", 1530.0)]["benefit"], "Minor")
        # the verdict on one page, the patient numbers on another
        split = E.coerce({"type": "population", "page": 2, "quote": "Testinib 34.402,68",
                          "group": "a", "patients_low": 1530, "patients_high": 3590}, "D-999")
        check("population confirmed across pages", E.check(split, E.prepare(pages)),
              "Verified (across pages)")
        made_up = E.coerce({"type": "population", "page": 1, "quote": "Anhaltspunkt fuer einen",
                            "group": "a", "patients_low": 4444, "patients_high": 9999}, "D-999")
        check("made-up patient numbers still caught", E.check(made_up, E.prepare(pages)) in E.ORANGE, True)
        check("annual verified", recs[("annual", "Testinib", 34402.68)]["check"], "Verified")
        check("pack page corrected", (recs[("pack", "Testinib", 2797.37)]["check"],
                                      recs[("pack", "Testinib", 2797.37)]["page"]),
              ("Verified (page corrected)", 3))
        check("made-up pack caught", recs[("pack", "Testinib", 5000.0)]["check"] in E.ORANGE, True)
        q = result["quality"]
        check("sums checked", (q["arithmetic_checked"], q["arithmetic_failed"]), (5, 1))
        check("the failing sum is the made-up pack", "price after rebates" in q["arithmetic_failures"][0], True)

        strict = {"min_verified": E.MIN_VERIFIED, "max_unconfirmed": E.MAX_UNCONFIRMED,
                  "min_arithmetic": E.MIN_ARITHMETIC, "max_scanned": E.MAX_SCANNED}
        ok, why = E.ready(q, strict)
        check("held back with a made-up row", ok, False)
        check("reasons name the sums", any("sums do not add up" in w for w in why), True)

        # without the made-up row it ships
        post, _ = fake_post(LINES)
        H.post = post
        try:
            good = E.process(DOC, "k", "claude-test", force=True)
        finally:
            H.post = real
        check("ships when clean", E.ready(good["quality"], strict), (True, []))
        E.assemble([DOC], strict)
        with gzip.open(E.PLATFORM, "rt", encoding="utf-8") as f:
            shipped = json.load(f)["appraisals"]
        check("platform file holds it", list(shipped), ["D-999"])
        a = shipped["D-999"]
        check("panel shape", (len(a["annual"]), len(a["packs"]), len(a["populations"]), len(a["review"])),
              (5, 1, 1, 1))
        check("quality workbook", os.path.exists(E.QUALITY), True)

        import gba_cost_panel as P
        P._read.clear() if hasattr(P._read, "clear") else None
        got = P.appraisal("D-999")
        check("panel reads the API file", (got is not None, got and got.get("_source")), (True, "api"))
        diffs = P.calculated_differences(got)
        check("difference calculated", [(d["comparator"], round(d["d_low"], 2), round(d["d_high"], 2))
                                        for d in diffs], [("Cisplatin + Pemetrexed", -38185.28, -38653.12)])
        check("headline", P.headline("D-999"), "€38,185–€38,653 a year less than Cisplatin + Pemetrexed")
        html = P.annual_html(got)
        check("check marks shown", "\U0001F7E2" in html, True)
        check("benefit chip", "Minor added benefit · hint" in P.groups_html(got), True)

        check_estimate()
        check_batches()
        check_cut_batch()
        check_downloads()

        # the scorer, on the hand-coded shape
        gold = [{**r, "appraisal_id": "D-999"} for r in [
            {"type": "annual", "arm": "Assessed", "option": "Testinib", "item": "Testinib",
             "low": 34402.68, "high": 34402.68, "group": "a"},
            {"type": "annual", "arm": "Comparator", "option": "Carboplatin", "item": "Carboplatin",
             "low": 1.0, "high": 2.0, "group": "a"},
            {"type": "population", "group": "a", "benefit": "Minor", "patients_low": 1530.0}]]
        ext = [r for r in good["records"] if r["type"] in SC.TYPES]
        rows, _pairs, _un = SC.score(gold, ext)
        by = {r["Record type"]: r for r in rows}
        check("scorer recall", (by["annual"]["Found"], by["annual"]["Hand-coded"]), (1, 2))
        check("scorer benefit", by["population"]["Added benefit agrees"][0], 1.0)
    finally:
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)

    if FAILS:
        print("\n".join(FAILS))
        print(f"\n{len(FAILS)} failed")
        sys.exit(1)
    print("gba_costs: all checks passed")


def check_batches():
    import requests
    os.remove(E.raw_path(DOC, 0))
    os.remove(E.doc_path(DOC))
    sent = []

    def fake_post(url, headers=None, json=None, timeout=None):
        if url == H.API_URL:
            return _Resp(200, {"content": [{"type": "text", "text": ""}]})
        sent.append(json)
        return _Resp(200, {"id": "msgbatch_g1"})

    text = "\n".join(__import__("json").dumps(x, ensure_ascii=False) for x in LINES)
    results = __import__("json").dumps({"custom_id": "D-999__1", "result": {"type": "succeeded",
                                        "message": {"content": [{"type": "text", "text": text}],
                                                    "stop_reason": "end_turn"}}})

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/results"):
            return _Resp(200, None, results)
        return _Resp(200, {"processing_status": "ended", "results_url": url + "/results",
                           "request_counts": {"succeeded": 1}})

    real_post, real_get = requests.post, requests.get
    requests.post, requests.get = fake_post, fake_get
    try:
        E.batch_submit([DOC], "k", "claude-test")
        check("batch sent", [r["custom_id"] for r in sent[0]["requests"]], ["D-999__1"])
        check("batch without temperature", "temperature" in sent[0]["requests"][0]["params"], False)
        E.batch_collect([DOC], "k", "claude-test")
        check("batch result checked", E.complete(DOC), True)
    finally:
        requests.post, requests.get = real_post, real_get


def _said(fn):
    """What a function prints through H.say."""
    lines, real = [], H.say
    H.say = lambda *a: lines.append(" ".join(str(x) for x in a))
    try:
        fn()
    finally:
        H.say = real
    return "\n".join(lines)


def check_estimate():
    check("measured on what ran", E.measured()[0], 1)
    out = _said(lambda: E.dry_run([DOC], 2.0, 10.0))
    check("dry run skips what is done", "1 already done and not sent again" in out and
          "0 resolutions to send" in out, True)
    os.rename(E.doc_path(DOC), E.doc_path(DOC) + ".away")
    try:
        out = _said(lambda: E.dry_run([DOC], 2.0, 10.0))
        check("dry run counts what is left", "1 resolutions to send, 3 pages" in out, True)
        check("few measured: says it guessed", "guessed from the hand coding" in out, True)
        real = E.measured
        E.measured = lambda: (30, 300, 300 * 700)
        try:
            out = _said(lambda: E.dry_run([DOC], 2.0, 10.0))
        finally:
            E.measured = real
        check("pilot measured: uses it", "measured on the 30 resolutions already run: 700 tokens a page"
              in out, True)
    finally:
        os.rename(E.doc_path(DOC) + ".away", E.doc_path(DOC))


def check_cut_batch():
    """A batch answer cut off at max_tokens is kept and finished directly,
    from where it stopped, and never sent to a batch again."""
    import requests
    os.remove(E.raw_path(DOC, 0))
    os.remove(E.doc_path(DOC))
    lines = [__import__("json").dumps(x, ensure_ascii=False) for x in LINES]
    first, rest = lines[:3], lines[3:]
    partial = "\n".join(first) + "\n" + rest[0][:25]          # cut mid-line
    results = __import__("json").dumps({"custom_id": "D-999__1", "result": {"type": "succeeded",
                                        "message": {"content": [{"type": "text", "text": partial}],
                                                    "stop_reason": "max_tokens"}}})

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/results"):
            return _Resp(200, None, results)
        return _Resp(200, {"processing_status": "ended", "results_url": url + "/results",
                           "request_counts": {"succeeded": 1}})

    calls = []

    def post(key, body, tries=6):
        calls.append(body)
        return {"content": [{"type": "text", "text": "\n".join(rest)}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 3000, "output_tokens": 400}}

    real_get, real_post = requests.get, H.post
    requests.get, H.post = fake_get, post
    try:
        out = _said(lambda: E.batch_collect([DOC], "k", "claude-test"))
    finally:
        requests.get, H.post = real_get, real_post
    check("cut answer finished in one call", len(calls), 1)
    msgs = calls[0]["messages"] if calls else []
    check("continued from where it stopped", (len(msgs), msgs[1]["role"] if len(msgs) > 1 else None,
                                              (msgs[1]["content"] if len(msgs) > 1 else "") == "\n".join(first)),
          (3, "assistant", True))
    check("cut resolution complete", E.complete(DOC), True)
    with open(E.raw_path(DOC, 0), encoding="utf-8") as f:
        got, bad = E.parse_lines(f.read())
    check("every row kept once", (len(got), bad), (len(LINES), 0))
    check("cut file cleared", os.path.exists(E.cut_path(DOC, 0)), False)
    check("no resend asked", "submit" in out, False)
    # a part still waiting to be finished is never sent to a batch again
    os.remove(E.raw_path(DOC, 0))
    os.remove(E.doc_path(DOC))
    with open(E.cut_path(DOC, 0), "w", encoding="utf-8") as f:
        f.write(partial)
    sent = []

    def fake_post(url, headers=None, json=None, timeout=None):
        if url == H.API_URL:
            return _Resp(200, {"content": [{"type": "text", "text": ""}]})
        sent.append(json)
        return _Resp(200, {"id": "msgbatch_g2"})

    real_post2 = requests.post
    requests.post, requests.get = fake_post, fake_get
    state = E._load_state()
    E._save_state({"batches": []})
    try:
        out = _said(lambda: E.batch_submit([DOC], "k", "claude-test"))
    finally:
        requests.post, requests.get = real_post2, real_get
        E._save_state(state)
    check("cut part not resent", (sent, "Nothing left to send" in out), ([], True))
    with open(E.raw_path(DOC, 0), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.remove(E.cut_path(DOC, 0))
    E.process(DOC, None, "claude-test", revalidate=True, quiet=True)


def check_downloads():
    import requests
    pdf_bytes = open(os.path.join(E.PDF_DIR, "D-999.pdf"), "rb").read()
    docs = [{"appraisal_id": f"D-90{i}", "url": f"https://www.g-ba.de/downloads/39-261-{i}/x.pdf"}
            for i in range(6)] + [{"appraisal_id": "D-980", "url": "https://www.g-ba.de/downloads/39-261-9/y.pdf"}]

    class _Get:
        def __init__(self, url):
            self.content = b"<html>moved</html>" if url.endswith("y.pdf") else pdf_bytes

        def raise_for_status(self):
            pass

    real_get = requests.get
    requests.get = lambda url, timeout=None, headers=None: _Get(url)
    try:
        failed = E.prefetch(docs, workers=3)
    finally:
        requests.get = real_get
    check("downloads saved", all(os.path.exists(E.pdf_path(d)) for d in docs[:6]), True)
    check("not a PDF: counted, not saved", (sum(failed.values()), os.path.exists(E.pdf_path(docs[6]))),
          (1, False))
    check("no half-written files", [n for n in os.listdir(E.PDF_DIR) if n.endswith(".part")], [])


def _raises(fn):
    try:
        fn()
    except (Exception, SystemExit):
        return True
    return False


if __name__ == "__main__":
    main()
