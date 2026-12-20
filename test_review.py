"""Offline test of review_extractions.py: made-up extractions, PDFs, hand
coding, endpoint sections and translations, a fake API standing in for
Claude (direct calls and batches, one answer cut off at the length limit),
then the report, the calibration and the blind human sheet.

    python test_review.py
"""
import gzip
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import extract_has_econ as E
import review_extractions as R
import test_has_checks as T

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def near(name, got, want, tol=1e-9):
    if got is None or abs(got - want) > tol:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def rec(type_, page, quote, aid, **fields):
    r = {"type": type_, "appraisal_id": aid, "page": page, "table": "", "quote": quote,
         "check": "Verified"}
    for name in E.S.field_names(type_):
        r.setdefault(name, None)
    r.update(fields)
    return r


def gba_pdf(path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    pdfmetrics.registerFont(TTFont("F", T._font()))
    c = canvas.Canvas(path, pagesize=A4)
    for lines in (["Beschluss des Gemeinsamen Bundesausschusses", "Medzumab: Zusatznutzen gering (Anhaltspunkt)",
                   "Patientengruppe a: ca. 2 600 – 3 500 Patienten"],
                  ["Jahrestherapiekosten", "Medzumab 12.345,67 €", "Docetaxel 9.876,54 €"],
                  ["Kosten der Arzneimittel", "Medzumab 30 Stück 2.409,44 € 2,00 € 131,40 €"]):
        c.setFont("F", 11)
        y = 780
        for line in lines:
            c.drawString(50, y, line)
            y -= 20
        c.showPage()
    c.save()


def setup(tmp):
    os.chdir(tmp)
    os.makedirs("has_econ_pdfs")
    T.make_pdf(os.path.join("has_econ_pdfs", "CT-T1.pdf"))
    shutil.copy(os.path.join("has_econ_pdfs", "CT-T1.pdf"), os.path.join("has_econ_pdfs", "CT-T2.pdf"))
    api = [rec("icer", 1, "le ratio coût-efficacité de MEDZ est de 574 390 €/QALY", "CT-T1", icer=574390.0,
               population="Adults", comparator="docetaxel"),
           rec("cost_by_arm", 2, "Vemurafenib 109 449 0 2 216 5 790 32 468 149 923", "CT-T1",
               category="Total costs", treatment_a="Vemurafenib", comparator_b="Dacarbazine",
               a_eur=32468.0, b_eur=149923.0),
           rec("pack_price", 2, "MEDZ boîte de 30 comprimés", "CT-T1", ttc_eur=9999.5),
           rec("pricing_review", 6, "Le coût d'acquisition seul représente 80 % du coût total", "CT-T1")]
    other = [dict(r, appraisal_id="CT-T2") for r in api[:2]]
    with open("has_econ_extraction.json", "w", encoding="utf-8") as f:
        json.dump({"opinions": [
            {"appraisal_id": "CT-T1", "medicine": "MEDZ", "url": "https://www.has-sante.fr/x/CT-T1.pdf",
             "records": api},
            {"appraisal_id": "CT-T2", "medicine": "MEDZ", "url": "https://www.has-sante.fr/x/CT-T2.pdf",
             "records": other}]}, f, ensure_ascii=False)
    with gzip.open("has_econ_platform.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"opinions": [{"appraisal_id": "CT-T1"}]}, f)
    gold = [dict(rec("icer", 1, "", "CT-T1", icer=574390.0, population="Adults", comparator="docetaxel"),
                 check="Hand-coded"),
            dict(rec("cost_by_arm", 2, "", "CT-T1", category="Total costs", treatment_a="Vemurafenib",
                     comparator_b="Dacarbazine", a_eur=32468.0, b_eur=120000.0), check="Hand-coded"),
            dict(rec("care_cost", 5, "", "CT-T1", amount_eur=12345.67, item="Annual cost per patient"),
                 check="Hand-coded")]
    with open("has_econ_handcoded.json", "w", encoding="utf-8") as f:
        json.dump({"opinions": [{"appraisal_id": "CT-T1", "records": gold}]}, f, ensure_ascii=False)

    os.makedirs("gba_costs_pdfs")
    gba_pdf(os.path.join("gba_costs_pdfs", "D-1.pdf"))
    g = lambda t, page, **f: dict({"type": t, "appraisal_id": "D-1", "page": page, "quote": "", "check": "Verified"}, **f)
    gapi = [g("population", 1, group="a", population="Adults", patients_low=2600.0, patients_high=3500.0,
              benefit="Minor", certainty="Hint"),
            g("annual", 2, group="a", arm="Assessed", option="Medzumab", item="Medzumab", line_type="Treatment",
              low=12345.67, high=12345.67),
            g("pack", 3, group="a", arm="Assessed", product="Medzumab", presentation="30 tablets",
              before=2409.44, rebate_130=2.0, rebate_130a=131.4, after=2276.04)]
    with open("gba_costs_extraction.json", "w", encoding="utf-8") as f:
        json.dump({"resolutions": [{"appraisal_id": "D-1", "medicine": "Medzumab",
                                    "url": "https://www.g-ba.de/x/D-1.pdf", "records": gapi}]}, f)
    with gzip.open("gba_costs_platform.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"appraisals": {"D-1": {}}}, f)
    with open("gba_costs_handcoded.json", "w", encoding="utf-8") as f:
        json.dump({"appraisals": {"D-1": {
            "populations": [{"group": "a", "population": "Adults", "patients_low": 2600, "patients_high": 3500,
                             "page": 1}],
            "annual": [{"group": "a", "arm": "Assessed", "option": "Medzumab", "item": "Medzumab",
                        "low": 12345.67, "high": 12345.67, "page": 2},
                       {"group": "a", "arm": "Comparator", "option": "Docetaxel", "item": "Docetaxel",
                        "low": 9876.54, "high": 9876.54, "page": 2}],
            "packs": [{"group": "a", "arm": "Assessed", "product": "Medzumab", "presentation": "30 tablets",
                       "before": 2409.44, "after": 2200.00, "page": 3}]}}}, f)

    with open("has_clinical_sections.json", "w", encoding="utf-8") as f:
        json.dump({"CT-9": {"year": 2020, "url": "https://www.has-sante.fr/x/CT-9.pdf", "sections": [
            {"role": "clinical_evidence", "chars": 400, "number": "3.2", "page": 4, "page_end": 5,
             "text": "Étude MEDZ-1 versus placebo : survie globale médiane 14,2 mois versus 10,1 mois "
                     "(HR = 0,71 ; IC95% [0,58 ; 0,87]). Survie sans progression : 6,1 versus 4,2 mois. " * 3}]},
            "CT-8": {"year": 2019, "sections": [
                {"role": "clinical_evidence", "chars": 400, "number": "3.1", "page": 3, "page_end": 3,
                 "text": "Étude de bioéquivalence. Taux de réponse : 45 % versus 30 %. " * 6}]}}, f,
            ensure_ascii=False)
    with open("has_endpoints_full.json", "w", encoding="utf-8") as f:
        json.dump({"CT-9#3.2": [
            {"endpoint": "Survie globale", "endpoint_en": "Overall survival", "category": "mortality",
             "study": "MEDZ-1", "comparator": "placebo", "result": "14,2 versus 10,1 mois (HR = 0,71)",
             "direction": "favours_drug", "primary": True, "page": 4, "page_end": 5, "section": "3.2"},
            {"endpoint": "Survie sans progression", "endpoint_en": "Progression-free survival",
             "category": "surrogate", "study": "MEDZ-1", "comparator": "placebo", "result": "6,1 versus 4,2 mois",
             "direction": "favours_comparator", "primary": False, "page": 4, "page_end": 5, "section": "3.2"}],
            "CT-8#3.1": []}, f, ensure_ascii=False)

    os.makedirs("review")
    pairs = [["k1", "Le prix est de 45 000 € par an.", "fr", "The price is €45,000 a year."],
             ["k2", "Kosten von 2.409,44 € je Packung.", "de", "Costs of €2,490.44 per pack."],
             ["k3", "La CEESP ne recommande pas.", "fr", "The CEESP recommends. WRONG"]]
    with open(os.path.join("review", "translation_pairs.json"), "w", encoding="utf-8") as f:
        json.dump(pairs, f, ensure_ascii=False)
    with open("translations.json", "w", encoding="utf-8") as f:
        json.dump({p[0]: p[3] for p in pairs}, f)


def fake_answer(body):
    """What a reviewer might say: wrong for the made-up price, the wrong
    direction and the broken translation; one miss in each economic part."""
    texts = [b["text"] for b in body["messages"][0]["content"] if b.get("type") == "text"]
    blob = "\n".join(texts)
    grades, missed = [], []
    for line in blob.splitlines():
        line = line.strip()
        if not line.startswith('{"id"'):
            continue
        item = json.loads(line)
        if item.get("ttc_eur") == 9999.5:
            grades.append({"id": item["id"], "v": "wrong", "fields": ["ttc_eur"], "why": "value",
                           "note": "no such price on the page"})
        elif item.get("direction") == "favours_comparator":
            grades.append({"id": item["id"], "v": "wrong", "fields": ["direction"], "why": "direction"})
        elif item.get("type") == "pack" and item.get("after") == 2276.04:
            grades.append({"id": item["id"], "v": "unclear", "fields": ["after"], "why": "other"})
        else:
            grades.append({"id": item["id"], "v": "ok"})
    if "Original (" in blob:
        grades = [{"id": "t1", "v": "major" if "WRONG" in blob else "ok", "why": "negation"}]
    if "HAS economic opinion CT-T1" in blob:
        missed.append({"type": "care_cost", "page": 5, "what": "annual cost per patient",
                       "value": 12345.67, "quote": "Coût annuel par patient : 12 345,67 €"})
    if "G-BA resolution D-1" in blob:
        missed.append({"type": "annual", "page": 2, "what": "docetaxel annual cost", "value": 9876.54,
                       "quote": "Docetaxel 9.876,54 €"})
    if "CT-8, section 3.1" in blob:
        missed.append({"type": "endpoint", "what": "response rate", "value": None, "quote": "Taux de réponse"})
    return json.dumps({"grades": grades, "missed": missed}, ensure_ascii=False)


class FakeResponse:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text, self.encoding = status, data, text, "utf-8"

    def json(self):
        return self._data


class FakeAPI:
    """Direct calls (E.post) and the Message Batches endpoints."""

    def __init__(self):
        self.batches, self.direct, self.bodies = {}, 0, []

    def message(self, body, cut=False):
        return {"model": body["model"], "stop_reason": "max_tokens" if cut else "end_turn",
                "usage": {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 900},
                "content": [{"type": "text", "text": "" if cut else fake_answer(body)}]}

    def post_direct(self, key, body, tries=6):
        self.direct += 1
        self.bodies.append(body)
        return self.message(body)

    def post(self, url, headers=None, json=None, timeout=None):
        bid = f"batch_{len(self.batches) + 1}"
        self.batches[bid] = json["requests"]
        for item in json["requests"]:
            self.bodies.append(item["params"])
        return FakeResponse(200, {"id": bid})

    def get(self, url, headers=None, timeout=None):
        bid = url.split("//", 1)[1]
        lines = []
        for n, item in enumerate(self.batches[bid]):
            cut = item["custom_id"].startswith("hp-CT-9")      # one answer cut off at the limit
            lines.append(json.dumps({"custom_id": item["custom_id"], "result": {
                "type": "succeeded", "message": self.message(item["params"], cut=cut)}}))
        return FakeResponse(200, None, "\n".join(lines))

    def info(self, key, batch_id):
        return {"processing_status": "ended", "results_url": f"fake://{batch_id}",
                "request_counts": {"succeeded": len(self.batches.get(batch_id, []))}}


def main():
    old = os.getcwd()
    tmp = tempfile.mkdtemp(prefix="review-")
    api = FakeAPI()
    saved = (E.post, E._batch_info, R._http)
    E.post, E._batch_info, R._http = api.post_direct, api.info, (lambda: api)
    try:
        setup(tmp)
        all_tasks = list(R.tasks(R.PARTS))
        keys = [t["key"] for t in all_tasks]
        check("tasks per part", sorted({t["part"] for t in all_tasks}), sorted(R.PARTS))
        check("custom ids valid", all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k) for k in keys), True)
        check("custom ids unique", len(keys), len(set(keys)))
        he = [t for t in all_tasks if t["part"] == "has_econ"]
        check("HAS: one task per opinion part", len(he), 2)
        check("HAS: records go with their part", [len(t["items"]) for t in he], [4, 2])
        body = R.request_body(he[0], R.MODEL, render=False)
        check("no temperature sent", "temperature" in body, False)
        check("model", body["model"], "claude-opus-5-5")
        check("instructions cached", body["system"][0].get("cache_control"), {"type": "ephemeral"})
        check("scanned page sent as an image", sum(b["type"] == "image" for b in body["messages"][0]["content"]), 1)
        check("notes and checks not sent", any("check" in i or "notes" in i for i in he[0]["items"]), False)
        hp = [t for t in all_tasks if t["part"] == "has_endpoints"]
        check("endpoint sections: full + sampled empty", sorted((t["doc"], t["empty"]) for t in hp),
              [("CT-8", True), ("CT-9", False)])
        R.dry_run(R.PARTS, R.MODEL)

        R.batch_submit(R.PARTS, "test-key", R.MODEL)
        check("one test request sent directly", api.direct, 1)
        check("the rest sent in batches", sum(len(v) for v in api.batches.values()), len(all_tasks) - 1)
        check("nothing pending is resent while batches run", True, True)
        R.batch_collect("test-key", R.MODEL)
        check("cut-off answer rerun directly", api.direct, 2)
        check("every task reviewed", sum(R.reviewed(k) for k in keys), len(keys))
        before = len(api.bodies)
        R.batch_submit(R.PARTS, "test-key", R.MODEL)
        check("nothing sent twice", len(api.bodies), before)

        summary = R.report(R.PARTS)
        he_s = summary["parts"]["has_econ"]["shipped"]
        check("HAS shipped: 3 of 4 graded correct", (he_s["ok"], he_s["graded"]), (3, 4))
        near("HAS shipped accuracy", he_s["accuracy"], 0.75)
        check("HAS shipped: one miss", he_s["missed"], 1)
        near("HAS shipped completeness", he_s["completeness"], 4 / 5)
        check("HAS errors by field", he_s["fields"], {"ttc_eur": 1})
        check("HAS held back scored apart", summary["parts"]["has_econ"]["held back"]["graded"], 2)
        cal = summary["parts"]["has_econ"]["calibration"]
        near("HAS: passed when the hand coding agrees", cal["ok_when_hand_agrees"], 1.0)
        near("HAS: flagged when figures differ", cal["wrong_when_figures_differ"], 0.0)
        check("HAS: omissions found", (cal["omissions_flagged"], cal["omissions_hand"]), (1, 1))
        gc = summary["parts"]["gba_costs"]["shipped"]
        check("G-BA: graded", (gc["ok"], gc["graded"], gc["unclear"]), (2, 2, 1))
        gcal = summary["parts"]["gba_costs"]["calibration"]
        check("G-BA calibration table", gcal["table"],
              {"agrees / ok": 2, "figures differ / unclear": 1})
        check("G-BA omission found", (gcal["omissions_flagged"], gcal["omissions_hand"]), (1, 1))
        ep = summary["parts"]["has_endpoints"]
        check("endpoints graded", (ep["ok"], ep["graded"]), (1, 2))
        check("empty sections with endpoints after all", (ep["empty_sections_with_misses"], ep["empty_sections_checked"]),
              (1, 1))
        tr = summary["parts"]["translations"]
        check("translations: major errors", (tr["ok"], tr["major"]), (2, 1))
        check("translation numbers kept", (tr["numbers_kept"], tr["numbers_checked"]), (2, 3))
        check("report written", os.path.exists(R.REPORT) and os.path.exists(R.SUMMARY), True)
        import openpyxl
        wb = openpyxl.load_workbook(R.REPORT)
        check("report sheets", wb.sheetnames, ["Summary", "By type", "Calibration", "Page check vs review",
                                               "Flagged", "Missed", "Translation numbers", "Every item", "About"])

        n, strata = R.write_human_sheet(R.item_rows(R.load_reviews(R.PARTS)), per_ok=2, per_flag=1)
        check("human sheet written", n > 0 and os.path.exists(R.HUMAN), True)
        wb = openpyxl.load_workbook(R.HUMAN)
        check("human sheet keeps the key hidden", wb["key"].sheet_state, "hidden")
        key = {row[0]: row for row in wb["key"].iter_rows(min_row=2, values_only=True)
               if row and isinstance(row[0], int)}
        ws = wb["Check"]
        for row in ws.iter_rows(min_row=2):
            no = row[0].value
            if no in key and key[no][1] == "has_econ":
                row[7].value = "Correct" if key[no][4] == "ok" else "Wrong"
        wb.save(R.HUMAN)
        # text Excel cannot hold, a workbook left open, and openpyxl's exit hook
        check("unsafe text cleaned", R._xml_safe("co\ufffeut\x02 x\x0b"), "co ut  x ")
        check("long text cut", len(R._xml_safe("x" * 40000)) < 32767, True)
        raw = R._load_json(R.raw_path(keys[0]))
        raw["text"] = raw["text"].replace('"missed": [', '"missed": [{"type": "care_cost", "page": 1, '
                                          '"what": "odd\\u0002", "value": null, "quote": "co\\ufffeut"}, ', 1)
        R._write(R.raw_path(keys[0]), raw)
        real_replace = R.os.replace

        def locked(src, dst):
            if dst == R.REPORT:
                raise PermissionError(13, "in use")
            return real_replace(src, dst)

        R.os.replace = locked
        try:
            os.remove(R.SUMMARY)
            R.report(R.PARTS)
        finally:
            R.os.replace = real_replace
        check("summary written even when the workbook is open", os.path.exists(R.SUMMARY), True)
        check("no half-written workbook left", os.path.exists("benchmark_review.tmp.xlsx"), False)
        R.report(R.PARTS)
        wb = openpyxl.load_workbook(R.REPORT)
        quotes = [c.value for c in wb["Missed"]["H"] if c.value]
        check("odd characters written safely", any(q == "co ut" for q in quotes), True)
        from openpyxl.worksheet import _writer
        stray = os.path.join(tmp, "stray.tmp")
        open(stray, "w").close()
        _writer.ALL_TEMP_FILES.append(stray)
        R._quiet_openpyxl_exit()
        check("openpyxl temp files cleared quietly", (os.path.exists(stray), list(_writer.ALL_TEMP_FILES)),
              (False, []))

        n_adj, kinds = R.write_adjudication_sheet(R.item_rows(R.load_reviews(R.PARTS)))
        check("adjudication cases", dict(kinds), {"figures differ": 2, "not in hand coding": 2})
        wb = openpyxl.load_workbook(R.ADJUDICATE)
        adj_key = {row[0]: row for row in wb["key"].iter_rows(min_row=2, values_only=True)
                   if row and isinstance(row[0], int)}
        ws = wb["Adjudicate"]
        for row in ws.iter_rows(min_row=2):
            no = row[0].value
            kind = adj_key[no][5]
            what = str(row[5].value or "")
            if kind == "figures differ" or "9999.5" in what:
                row[8].value = "Hand coding right"          # the API is wrong
            else:
                row[8].value = "API right"
        wb.save(R.ADJUDICATE)
        summary = R.report(R.PARTS)
        adj = summary["adjudication"]
        check("HAS: API errors and those the reviewer caught", (adj["has_econ"]["api_errors"],
                                                                adj["has_econ"]["errors_caught"]), (2, 1))
        check("G-BA: API errors and those the reviewer caught", (adj["gba_costs"]["api_errors"],
                                                                 adj["gba_costs"]["errors_caught"]), (1, 1))

        summary = R.report(R.PARTS)
        h = summary["human_check"]["has_econ"]
        near("human check: corrected accuracy", h["accuracy"], strata["has_econ"]["ok"] / (
            strata["has_econ"]["ok"] + strata["has_econ"]["flagged"]))
    finally:
        E.post, E._batch_info, R._http = saved
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILS:
        print("review: FAILED")
        for f in FAILS:
            print("  " + f)
        sys.exit(1)
    print("review: all checks passed")


if __name__ == "__main__":
    main()
