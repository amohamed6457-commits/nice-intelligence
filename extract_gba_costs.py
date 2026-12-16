"""
Extract the full cost evidence of G-BA resolutions with the Claude API, in the
shape of the hand-coded G-BA sheets: patient groups and added benefit, annual
therapy costs with their components, pack prices and statutory rebates,
dosing and consumption, preparation charges, additional SHI services and the
resolution's own qualifications of its costs.

Each resolution's PDF (g-ba.de only) is read page by page and sent whole;
resolutions are short. Claude returns one JSON line per row, each with the
page it is printed on and the words it was read from. The script then checks:

    every figure against the text of its page (as for HAS), and
    the arithmetic the resolution itself must obey: regimen totals equal
    their components, prices after rebates equal the price less the §130 and
    §130a rebates, preparation fees equal unit price times count.

Only resolutions that pass ship to the platform; the rest stay here, listed
with the reason, in gba_costs_quality.xlsx. Cost differences between the
assessed medicine and each comparator are calculated by the platform from
the annual lines, never asked of the model.

    python extract_gba_costs.py --sample gba_costs_handcoded.json --dry-run
    python extract_gba_costs.py --sample gba_costs_handcoded.json          # pilot, your 29
    python score_gba_costs.py gba_costs_handcoded.json gba_costs_extraction.json
    python extract_gba_costs.py --all --dry-run
    python extract_gba_costs.py --all --batch submit
    python extract_gba_costs.py --all --batch collect                      # until done
    python extract_gba_costs.py --all --revalidate                         # re-check, no API

Outputs:
    gba_costs_platform.json.gz   the resolutions that passed: commit this one
    gba_costs_quality.xlsx       every resolution, passed or not, and why
    gba_costs_extraction.json    everything, for the scorer (not committed)
    gba_costs_pdfs/, gba_costs/  PDFs, raw output, per-resolution files
"""

import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter

import extract_has_econ as H          # shared: API calls, PDF reading, checks
import has_econ_schema as S

PIPELINE_VERSION = "2026-12-16c"
DEFAULT_MODEL = H.DEFAULT_MODEL
WORKBOOK = H.WORKBOOK
OUT_DIR = "gba_costs"
PDF_DIR = "gba_costs_pdfs"
COMBINED = "gba_costs_extraction.json"
REVIEW = "gba_costs_extraction.xlsx"
PLATFORM = "gba_costs_platform.json.gz"
QUALITY = "gba_costs_quality.xlsx"
BATCH_STATE = os.path.join(OUT_DIR, "batch", "state.json")

PAGES_PER_CHUNK = 40            # resolutions are short: almost all go whole
MAX_CHUNK_TOKENS = 110_000
MAX_TOKENS = 32_000
CHARS_PER_TOKEN = 3.0
RECORDS_PER_PAGE = 6.5          # hand coding: ~49 rows per ~7.5-page resolution
TOKENS_PER_RECORD = 95

MIN_VERIFIED = 0.85
MAX_UNCONFIRMED = 0.05
MIN_ARITHMETIC = 0.9
MAX_SCANNED = 0.5

ARM = "enum:Assessed|Comparator"
TYPES = {
    "population": [
        ("group", "text"), ("population", "text"), ("patients_low", "number"),
        ("patients_high", "number"),
        ("count_basis", "enum:Group estimate|Shared estimate|Nested|No separate estimate|Not reported"),
        ("comparator", "text"),
        ("benefit", "enum:Major|Considerable|Minor|Non-quantifiable|Not proven|Less|See subgroup"),
        ("certainty", "enum:Proof|Indication|Hint|Orphan assessment"), ("note", "text")],
    "annual": [
        ("group", "text"), ("arm", ARM), ("option", "text"), ("period", "text"),
        ("line_type", "enum:Treatment|Regimen total|Component|Subtotal|Additional SHI|Add-on|Alternative"),
        ("item", "text"), ("low", "eur"), ("high", "eur"),
        ("status", "enum:Published|Unpriced|Patient-specific"), ("note", "text")],
    "pack": [
        ("group", "text"), ("arm", ARM), ("product", "text"), ("presentation", "text"),
        ("basis", "text"), ("before", "eur"), ("rebate_130", "eur"), ("rebate_130a", "eur"),
        ("after", "eur"), ("note", "text")],
    "consumption": [
        ("group", "text"), ("arm", ARM), ("treatment", "text"), ("period", "text"),
        ("dose", "text"), ("frequency", "text"), ("days_low", "number"), ("days_high", "number"),
        ("qty_low", "number"), ("qty_high", "number"), ("unit", "text"), ("note", "text")],
    "preparation": [
        ("group", "text"), ("arm", ARM), ("phase", "text"), ("drug", "text"), ("service", "text"),
        ("unit_price", "eur"), ("per_cycle", "text"), ("count_low", "number"),
        ("count_high", "number"), ("low", "eur"), ("high", "eur"), ("note", "text")],
    "service": [
        ("group", "text"), ("arm", ARM), ("therapy", "text"), ("service", "text"), ("code", "text"),
        ("unit_price", "eur"), ("frequency", "text"), ("qty_low", "number"), ("qty_high", "number"),
        ("low", "eur"), ("high", "eur"), ("note", "text")],
    "qualification": [("area", "text"), ("finding", "text")],
}
# record type -> the panel's key, the same as the hand-coded file's
PANEL_KEY = {"population": "populations", "annual": "annual", "pack": "packs",
             "consumption": "consumption", "preparation": "preparation", "service": "services",
             "qualification": "review"}


def numeric_fields(rtype):
    return [n for n, k in TYPES[rtype] if k in ("eur", "number")]


SYSTEM = """You extract the cost evidence of resolutions of Germany's Federal Joint Committee \
(G-BA) on the benefit assessment of medicines under §35a SGB V (Beschluss über eine Änderung \
der Arzneimittel-Richtlinie, Anlage XII), in German or in the G-BA's English translation. \
Your output is checked line by line against the document: a figure that is not printed on the \
page you cite is rejected, and totals must equal their parts.

Output JSON Lines only: one JSON object per line, no prose, no code fences. Every object has \
"type", "page" (the integer of the <<<PAGE n>>> marker the row is printed on) and "quote" (at \
most 100 characters copied exactly from that page that contain the row's figure or statement), \
plus the fields of its type below. Leave out a field that has no value. Do not repeat a row.

Rules
1. Record only what the resolution prints. Never calculate, total, convert or estimate.
2. Euro amounts are plain numbers with a decimal point: "2.409,44 €" and "€ 2,409.44" are \
both 2409.44. A range ("von ... bis ...", "... – ...") goes in low and high; a single value in \
both.
3. "group" is the patient group as the resolution labels it ("a", "b1", "1a"); "All" when \
there is one population.
4. "arm" is Assessed for the medicine under assessment and every regimen it is part of, and \
Comparator for the appropriate comparator therapy and every alternative priced against it.
5. Text fields are in English; drug, regimen and product names as printed.
6. Added benefit: erheblich = Major, beträchtlich = Considerable, gering = Minor, nicht \
quantifizierbar = Non-quantifiable, "Ein Zusatznutzen ist nicht belegt" = Not proven, geringerer \
Nutzen = Less; where only subgroups have a verdict, See subgroup. Certainty: Beleg = Proof, \
Hinweis = Indication, Anhaltspunkt = Hint; an orphan medicine assessed without comparator = \
Orphan assessment.

Record types
population: one per patient group, from sections 1 and 2 (benefit, comparator, patient \
numbers). Fields: group, population (short description), patients_low, patients_high, \
count_basis (Group estimate | Shared estimate | Nested | No separate estimate | Not reported), \
comparator (the appropriate comparator therapy as named in the verdict), benefit, certainty, note.
annual: each line of the annual therapy cost table (Jahrestherapiekosten), per group and \
period. Fields: group, arm, option (the regimen or option as printed), period (Annual, Year 1, \
Later years, or the course as printed, e.g. "Induction • 4 cycles"), line_type, item, low, \
high, status (Published | Unpriced | Patient-specific), note. line_type: Treatment for a single \
medicine's line; Regimen total for a combination's printed total and Component for each part \
of it; Subtotal for a printed phase or partial sum; Additional SHI for additional statutory \
health insurance service costs printed as their own line; Add-on for a conditional add-on; \
Alternative for an alternative option within the same line.
pack: each pack in the cost of medicines (Kosten der Arzneimittel). Fields: group, arm, \
product, presentation (pack size and strength), basis (e.g. Pharmacy retail, Fixed amount), \
before (price before rebates), rebate_130 (§130 SGB V), rebate_130a (§130a SGB V), after \
(price after rebates), note.
consumption: treatment mode and consumption (Behandlungsmodus, Behandlungstage, Verbrauch). \
Fields: group, arm, treatment, period, dose, frequency, days_low, days_high, qty_low, qty_high, \
unit (e.g. tablets, vials, packs), note.
preparation: charges for preparing parenteral solutions (Hilfstaxe, e.g. €81 per cytostatic \
preparation, €71 per antibody preparation). Fields: group, arm, phase, drug, service, \
unit_price, per_cycle, count_low, count_high (preparations or cycles per year as printed), low, \
high (the yearly charge), note.
service: additional statutory health insurance services (zusätzlich notwendige GKV-Leistungen) \
with tariffs or costs, and printed statements that none apply. Fields: group, arm, therapy, \
service, code (EBM code or pack), unit_price, frequency, qty_low, qty_high, low, high (per \
year), note.
qualification: a statement that qualifies the costs: patient-individual dosing, costs not \
quantifiable, rebates not deducted, a combination designation (§35a(3) sentence 4), a price \
basis. Fields: area (a few words), finding (one sentence in English).
"""


# ── which resolutions ────────────────────────────────────────────────────────

def documents_from_workbook(path):
    """Every G-BA resolution with a cost table on the platform: the PDF its
    cost rows came from."""
    import pandas as pd
    costs = H._sheet(path, "GBA_Treatment_Costs")
    recent = H._sheet(path, "G-BA_Recent")
    names, decided = {}, {}

    def plain(value):                  # an empty cell reads as NaN: never send "nan"
        text = "" if value is None else str(value).strip()
        return "" if text.lower() in ("nan", "nat", "none") else text

    if recent is not None:
        for r in recent.itertuples():
            key = str(r.appraisal_id).strip()
            names[key] = plain(getattr(r, "inn", "")) or plain(getattr(r, "drug_name", ""))
            decided[key] = plain(getattr(r, "decision_date", ""))[:10]
    out = []
    if costs is None:
        return out
    urls = costs.groupby("appraisal_id")["source_url"].agg(
        lambda s: s.dropna().astype(str).value_counts().index[0] if s.notna().any() else "")
    for aid, url in urls.items():
        if str(url).startswith("http"):
            out.append({"appraisal_id": str(aid).strip(), "medicine": names.get(str(aid).strip(), ""),
                        "url": str(url), "decision_date": decided.get(str(aid).strip(), "")})
    return sorted(out, key=lambda d: d["appraisal_id"])


def documents_from_handcoded(path):
    """The hand-coded resolutions (the pilot), each from the PDF its cost
    lines were coded from: the source with cost pages, else the sample link."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f).get("appraisals") or {}
    out = []
    for aid, a in sorted(data.items()):
        sources = a.get("sources") or []
        with_costs = [s for s in sources if s.get("url") and str(s.get("cost_pages") or "")
                      and "no cost" not in str(s.get("cost_pages")).lower()]
        pick = (with_costs or [s for s in sources if s.get("url")] or [None])[0]
        if pick:
            out.append({"appraisal_id": aid, "medicine": a.get("medicine") or "",
                        "url": pick["url"], "decision_date": a.get("decision_date") or ""})
    return out


# ── documents ────────────────────────────────────────────────────────────────

def pdf_path(doc):
    return os.path.join(PDF_DIR, H.safe_id(doc["appraisal_id"]) + ".pdf")


def _have_pdf(path):
    return os.path.exists(path) and os.path.getsize(path) > 1000


def fetch_pdf(url, path):
    if _have_pdf(path):
        return path
    if not re.match(r"https?://(www\.)?g-ba\.de/", url):
        raise ValueError(f"not a G-BA document: {url}")
    import requests
    resp = requests.get(url, timeout=120,
                        headers={"User-Agent": "Mozilla/5.0 (HTA research; resolution index)"})
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise ValueError(f"{url} did not return a PDF")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    part = path + ".part"
    with open(part, "wb") as f:
        f.write(resp.content)
    for attempt in range(4):           # a stopped download never leaves half a PDF
        try:
            os.replace(part, path)
            break
        except PermissionError:        # OneDrive or a virus scanner holding the file
            if attempt == 3:
                raise
            time.sleep(1)
    return path


def prefetch(docs, workers=4):
    """Download the PDFs not yet on disk, a few at a time. Downloads only:
    the PDFs are read one at a time afterwards (pdfium is not thread-safe)."""
    todo = [d for d in docs if not _have_pdf(pdf_path(d))]
    failed = Counter()
    if not todo:
        return failed
    H.say(f"  downloading {len(todo)} PDF(s) from g-ba.de, {workers} at a time")
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(fetch_pdf, d["url"], pdf_path(d)): d for d in todo}
        for n, job in enumerate(cf.as_completed(jobs), 1):
            try:
                job.result()
            except Exception as exc:
                failed[f"{type(exc).__name__}: {str(exc)[:120]}"] += 1
            if n % 100 == 0:
                H.say(f"  {n} of {len(todo)} downloads tried")
    if failed:
        H.say(f"  {sum(failed.values())} PDF(s) could not be downloaded, most often: "
              f"{failed.most_common(1)[0][0]}")
    return failed


def chunks(pages):
    out, start, tokens = [], 0, 0
    for i, p in enumerate(pages):
        cost = H.IMAGE_TOKENS if p["scanned"] else len(p["text"]) / CHARS_PER_TOKEN
        if i > start and (i - start >= PAGES_PER_CHUNK or tokens + cost > MAX_CHUNK_TOKENS):
            out.append((start, i))
            start, tokens = i, 0
        tokens += cost
    out.append((start, len(pages)))
    return out


def raw_path(doc, part):
    return os.path.join(OUT_DIR, "raw", f"{H.safe_id(doc['appraisal_id'])}__{part + 1}.jsonl")


def cut_path(doc, part):
    """A batch answer cut off at max_tokens: finished directly by --batch collect."""
    return raw_path(doc, part)[: -len(".jsonl")] + ".cut.txt"


def doc_path(doc):
    return os.path.join(OUT_DIR, "resolutions", f"{H.safe_id(doc['appraisal_id'])}.json")


def load_document(doc):
    pdf = fetch_pdf(doc["url"], pdf_path(doc))
    return pdf, H.read_pages(pdf)


def _user_blocks(doc, pages, part, parts, pdf_path):
    head = (f"Resolution: G-BA {doc['appraisal_id']} — {doc.get('medicine') or 'medicine not given'}"
            f", decided {doc.get('decision_date') or 'date not given'}. Pages "
            f"{pages[0]['page']}–{pages[-1]['page']} (part {part + 1} of {parts}).\n")
    blocks = [{"type": "text", "text": head}]
    run = []
    for p in pages:
        if p["scanned"]:
            if run:
                blocks.append({"type": "text", "text": "\n".join(run)})
                run = []
            blocks.append({"type": "text", "text": f"<<<PAGE {p['page']}>>> (scanned image)"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                         "data": H.page_image(pdf_path, p["page"])}})
        else:
            run.append(f"<<<PAGE {p['page']}>>>\n{p['text'].strip()}")
    if run:
        blocks.append({"type": "text", "text": "\n".join(run)})
    blocks.append({"type": "text", "text": "Now output the JSON Lines."})
    return blocks


def request_body(model, blocks, messages_after=None, max_tokens=MAX_TOKENS, temperature=False):
    body = {"model": model, "max_tokens": max_tokens,
            "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": blocks}] + (messages_after or [])}
    if temperature:
        body["temperature"] = 0
    return body


def _carry_on(text):
    """Keep the complete lines of an answer that was cut off, and ask for the rest."""
    kept = text[: text.rfind("\n")] if "\n" in text else ""
    return kept + "\n", [{"role": "assistant", "content": kept.strip() or "{}"},
                         {"role": "user", "content": "You were cut off. Continue the JSON Lines from the "
                                                     "next row. Do not repeat earlier lines."}]


def run_chunk(key, model, blocks, max_rounds=4, start=""):
    """start: an answer already cut off (in a batch), to continue rather than redo."""
    text, usage, after = "", {"input_tokens": 0, "output_tokens": 0}, []
    if start:
        text, after = _carry_on(start)
    for _ in range(max_rounds):
        message = H.post(key, request_body(model, blocks, after))
        for k in usage:
            usage[k] += int((message.get("usage") or {}).get(k) or 0)
        text += H._text_of(message)
        if message.get("stop_reason") != "max_tokens":
            break
        text, after = _carry_on(text)
    return text, usage


# ── reading and checking the output ──────────────────────────────────────────

def parse_lines(text):
    records, bad = [], 0
    for line in str(text or "").splitlines():
        line = line.strip().rstrip(",")
        if not line or line.startswith("```"):
            continue
        try:
            obj = json.loads(line) if line.startswith("{") else None
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict) and obj.get("type") in TYPES:
            records.append(obj)
        else:
            bad += 1
    return records, bad


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if value != value else float(value)
    return S.to_number(value)


def coerce(raw, appraisal_id):
    rec = {"type": raw["type"], "appraisal_id": appraisal_id}
    try:
        rec["page"] = int(raw.get("page")) if raw.get("page") not in (None, "") else None
    except (TypeError, ValueError):
        rec["page"] = None
    rec["quote"] = H.clean_text(str(raw.get("quote") or "")).strip()[:300]
    for name, kind in TYPES[raw["type"]]:
        value = raw.get(name)
        if kind in ("eur", "number"):
            rec[name] = _number(value)
        elif kind.startswith("enum:"):
            text = H.clean_text(str(value or "")).strip()
            canon = {S.fold(v): v for v in kind[5:].split("|")}
            rec[name] = canon.get(S.fold(text), text or None)
        else:
            text = H.clean_text(str(value or "")).strip()
            rec[name] = text or None
    if rec["type"] != "qualification" and not rec.get("group"):
        rec["group"] = "All"
    return rec


_EN_NUM = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+\.\d+")


def values_on_page(text):
    """Every number on a page, read the German way (2.409,44) and the
    English way (2,409.44): G-BA resolutions come in both."""
    out = set(H.page_values(text))
    clean = str(text or "").replace(" ", " ").replace(" ", " ")
    for m in _EN_NUM.finditer(clean):
        try:
            out.add(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def prepare(pages):
    book = H.prepare(pages)
    for p in pages:
        book[p["page"]]["values"] = values_on_page(p["text"])
    return book


def check(rec, book):
    """The same labels as for HAS: is every figure, and the wording, on the
    cited page (or the one next to it)?"""
    page = rec.get("page")
    if page not in book:
        return "Not found on page"
    if book[page]["scanned"]:
        return "Scanned page — checked visually"
    figures = [rec[f] for f in numeric_fields(rec["type"]) if rec.get(f) is not None]

    def verdict(p):
        quote = H.quote_on_page(rec.get("quote"), book[p])
        found = sum(H.value_on_page(v, book[p]["values"]) for v in figures)
        return quote, found

    quote, found = verdict(page)
    if quote is not False and found == len(figures) and (quote or figures):
        return "Verified"
    for alt in (page - 1, page + 1):
        if alt in book and not book[alt]["scanned"]:
            q2, f2 = verdict(alt)
            if q2 and f2 == len(figures):
                rec["page"] = alt
                return "Verified (page corrected)"
    if rec["type"] == "population":
        # A group's verdict (section 1) and its patient numbers (section 2)
        # are often on different pages: both must be found in the resolution.
        text_pages = [b for b in book.values() if not b["scanned"]]
        worded = quote or any(H.quote_on_page(rec.get("quote"), b) for b in text_pages)
        counted = all(any(H.value_on_page(v, b["values"]) for b in text_pages) for v in figures)
        if worded and counted:
            return "Verified (across pages)"
    if figures and found == len(figures):
        return "Figures verified, wording not found"
    if quote and found < len(figures):
        return "Wording found, check figures"
    return "Not found on page"


def arithmetic(records):
    """The sums the resolution itself must satisfy. Returns (checked, failures)."""
    checked, failures = 0, []
    near = lambda a, b, tol: a is not None and b is not None and abs(a - b) <= tol
    annual = [r for r in records if r["type"] == "annual"]
    groups = {}
    for r in annual:
        key = (r.get("group"), r.get("arm"), r.get("option"), r.get("period"))
        groups.setdefault(key, []).append(r)
    for key, rows in groups.items():
        totals = [r for r in rows if r.get("line_type") == "Regimen total"]
        parts = [r for r in rows if r.get("line_type") in ("Component", "Additional SHI")]
        comps = [r for r in rows if r.get("line_type") == "Component"]
        if not totals or not comps:
            continue
        for t in totals:
            checked += 1
            ok = False
            for use in (comps, parts):
                lo = sum(r.get("low") or 0 for r in use)
                hi = sum(r.get("high") or r.get("low") or 0 for r in use)
                if near(t.get("low"), lo, 1.0) and near(t.get("high") or t.get("low"), hi, 1.0):
                    ok = True
            if not ok:
                failures.append(f"total of {key[2]} ({key[3]}, group {key[0]}) is not the sum of its parts")
    for r in records:
        if r["type"] == "pack" and r.get("before") is not None and r.get("after") is not None \
                and (r.get("rebate_130") is not None or r.get("rebate_130a") is not None):
            checked += 1
            expect = r["before"] - (r.get("rebate_130") or 0) - (r.get("rebate_130a") or 0)
            if not near(r["after"], expect, 0.05):
                failures.append(f"{r.get('product')} {r.get('presentation') or ''}: price after "
                                f"rebates does not follow")
        if r["type"] == "preparation" and r.get("unit_price") and r.get("count_low") is not None \
                and r.get("low") is not None:
            checked += 1
            per = _number(r.get("per_cycle"))
            fits = lambda m: near(r["low"], r["unit_price"] * m * r["count_low"], 0.5) and (
                r.get("high") is None or r.get("count_high") is None
                or near(r["high"], r["unit_price"] * m * r["count_high"], 0.5))
            if not (fits(1) or (per and fits(per))):
                failures.append(f"preparation fee for {r.get('drug')} is not unit price × count")
        if r["type"] == "population" and r.get("patients_low") is not None \
                and r.get("patients_high") is not None:
            checked += 1
            if r["patients_low"] > r["patients_high"] and r.get("count_basis") != "Reversed in PDF":
                failures.append(f"group {r.get('group')}: patient numbers reversed")
    return checked, failures


GREEN = {"Verified", "Verified (page corrected)", "Verified (across pages)"}
YELLOW = {"Figures verified, wording not found", "Scanned page — checked visually"}
ORANGE = {"Wording found, check figures", "Not found on page"}


def quality(records, pages, texts):
    rows = [r for r in records if r["type"] != "qualification"]
    n = len(rows)
    pops = [r for r in records if r["type"] == "population"]
    annual = [r for r in records if r["type"] == "annual"]
    checked, failures = arithmetic(records)
    return {"records": n,
            "verified": round(sum(r["check"] in GREEN for r in rows) / n, 3) if n else 0.0,
            "located": round(sum(r["check"] in YELLOW for r in rows) / n, 3) if n else 0.0,
            "unconfirmed": round(sum(r["check"] in ORANGE for r in rows) / n, 3) if n else 0.0,
            "groups": len(pops), "groups_unconfirmed": sum(r["check"] in ORANGE for r in pops),
            "assessed_lines": sum(r.get("arm") == "Assessed" for r in annual),
            "comparator_lines": sum(r.get("arm") == "Comparator" for r in annual),
            "arithmetic_checked": checked, "arithmetic_failed": len(failures),
            "arithmetic_failures": failures[:8],
            "pages": len(pages), "scanned": sum(p["scanned"] for p in pages),
            "parts": len(texts), "parts_missing": sum(t is None for t in texts)}


def ready(q, limits):
    why = []
    if q.get("parts_missing"):
        why.append("part of the output is missing: run again")
    if not q.get("assessed_lines"):
        why.append("no annual cost for the assessed medicine")
    if not q.get("groups"):
        why.append("no patient groups extracted")
    elif q.get("groups_unconfirmed"):
        why.append(f"{q['groups_unconfirmed']} patient group(s) not confirmed in the resolution")
    if q.get("records") and q.get("verified", 0) < limits["min_verified"]:
        why.append(f"{q['verified']:.0%} of figures found on their page "
                   f"(needs {limits['min_verified']:.0%})")
    if q.get("unconfirmed", 0) > limits["max_unconfirmed"]:
        why.append(f"{q['unconfirmed']:.0%} of figures not found on their page "
                   f"(allowed {limits['max_unconfirmed']:.0%})")
    if q.get("arithmetic_checked"):
        share = 1 - q["arithmetic_failed"] / q["arithmetic_checked"]
        if share < limits["min_arithmetic"]:
            why.append(f"{q['arithmetic_failed']} of {q['arithmetic_checked']} sums do not add up")
    if q.get("pages") and q.get("scanned", 0) / q["pages"] > limits["max_scanned"]:
        why.append(f"{q['scanned']} of {q['pages']} pages are scans")
    return not why, why


REASONS = (("of figures found on their page", "too few figures found on their page"),
           ("of figures not found", "too many figures not found on their page"),
           ("sums do not add up", "totals that do not add up"),
           ("no annual cost", "no annual cost for the assessed medicine"),
           ("no patient groups", "no patient groups"), ("patient group(s) not", "a patient group not confirmed"),
           ("are scans", "mostly scanned pages"), ("missing", "output missing: run again"))


def reason_label(text):
    return next((label for key, label in REASONS if key in text), text)


def dedupe(records):
    seen, out = set(), []
    for r in records:
        key = (r["type"], r.get("page"), r.get("group"), r.get("arm"),
               S.fold(" ".join(str(r.get(f) or "") for f, k in TYPES[r["type"]] if k == "text"
                               and f not in ("note",)))[:200],
               tuple(round(r[f], 2) for f in numeric_fields(r["type"]) if r.get(f) is not None))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


MONTHS = {"jan": 1, "januar": 1, "january": 1, "feb": 2, "februar": 2, "february": 2, "mar": 3,
          "marz": 3, "maerz": 3, "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6,
          "juni": 6, "june": 6, "jul": 7, "juli": 7, "july": 7, "aug": 8, "august": 8, "sep": 9,
          "sept": 9, "september": 9, "okt": 10, "oct": 10, "oktober": 10, "october": 10, "nov": 11,
          "november": 11, "dez": 12, "dec": 12, "dezember": 12, "december": 12}
_DATES = (
    re.compile(r"(?<!\d)(\d{1,2})\.?\s*([a-z]{3,9})\.?\s+((?:19|20)\d{2})"),             # 15. Oktober 2015
    re.compile(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})"),   # October 1, 2015
    re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.((?:19|20)\d{2})"),                         # 15.10.2015
)


def _dates_in(text):
    """Every date written in a stretch of text, as ISO strings, in order."""
    found = []
    for n, pattern in enumerate(_DATES):
        for m in pattern.finditer(text):
            if n == 0:
                day, month, year = m.group(1), MONTHS.get(m.group(2)), m.group(3)
            elif n == 1:
                month, day, year = MONTHS.get(m.group(1)), m.group(2), m.group(3)
            else:
                day, month, year = m.group(1), int(m.group(2)), m.group(3)
            try:
                when = dt.date(int(year), int(month), int(day)) if month else None
            except ValueError:
                when = None
            if when:
                found.append((m.start(), when.isoformat()))
    return [d for _pos, d in sorted(found)]


def price_date(pages):
    """The date of the prices a resolution uses: the date beside its
    LAUER-TAXE reference ("Stand Lauer-Taxe: 15. Oktober 2015", "LAUER-TAXE®
    last revised: 1 October 2015"), the most often cited when it is cited
    more than once. None when the resolution states none."""
    votes = Counter()
    for p in pages:
        if p.get("scanned"):
            continue
        text = unicodedata.normalize("NFKD", p.get("text") or "").encode("ascii", "ignore").decode()
        text = re.sub(r"\s+", " ", text.lower())
        for m in re.finditer(r"lauer", text):
            after = _dates_in(text[m.end(): m.end() + 90])
            near = after[:1] or _dates_in(text[max(0, m.start() - 45): m.start()])[-1:]
            for d in near:
                votes[d] += 1
    # the most cited; on a tie, the first cited (Counter keeps insertion order)
    return votes.most_common(1)[0][0] if votes else None


def finish(doc, pages, raw_texts, usage, model, extracted=None):
    records, bad = [], 0
    for text in raw_texts:
        if text is None:
            continue
        got, nbad = parse_lines(text)
        bad += nbad
        records.extend(coerce(r, doc["appraisal_id"]) for r in got)
    book = prepare(pages)
    for rec in records:
        rec["check"] = check(rec, book)
    records = dedupe(records)
    result = {"appraisal_id": doc["appraisal_id"], "medicine": doc.get("medicine", ""),
              "url": doc["url"], "decision_date": doc.get("decision_date", ""),
              "pages": len(pages), "scanned_pages": [p["page"] for p in pages if p["scanned"]],
              "model": model, "pipeline_version": PIPELINE_VERSION,
              "extracted": extracted or dt.datetime.now().isoformat(timespec="seconds"),
              "usage": usage, "unreadable_lines": bad, "price_date": price_date(pages),
              "quality": quality(records, pages, raw_texts), "records": records}
    os.makedirs(os.path.dirname(doc_path(doc)), exist_ok=True)
    with open(doc_path(doc), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return result


def complete(doc):
    path = doc_path(doc)
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            return not (json.load(f).get("quality") or {}).get("parts_missing")
    except (OSError, ValueError):
        return False


def process(doc, key, model, force=False, revalidate=False, quiet=False):
    aid = doc["appraisal_id"]
    if complete(doc) and not (force or revalidate):
        H.say(f"  {aid}: already done")
        return None
    if revalidate and not os.path.exists(raw_path(doc, 0)):
        return None
    usage, extracted = {"input_tokens": 0, "output_tokens": 0}, None
    if revalidate and os.path.exists(doc_path(doc)):
        try:
            with open(doc_path(doc), encoding="utf-8") as f:
                old = json.load(f)
            model, extracted = old.get("model") or model, old.get("extracted")
            usage = old.get("usage") or usage
        except (OSError, ValueError):
            pass
    pdf, pages = load_document(doc)
    parts = chunks(pages)
    texts = []
    for k, (a, b) in enumerate(parts):
        path = raw_path(doc, k)
        if os.path.exists(path) and not force:
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
            continue
        if revalidate:
            texts.append(None)
            continue
        text, use = run_chunk(key, model, _user_blocks(doc, pages[a:b], k, len(parts), pdf))
        for u in ("input_tokens", "output_tokens"):
            usage[u] = usage.get(u, 0) + use[u]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        texts.append(text)
    result = finish(doc, pages, texts, usage, model, extracted)
    if not quiet:
        q = result["quality"]
        H.say(f"  {aid}: {q['records']} rows, {q['verified']:.0%} found on their page, "
              f"{q['arithmetic_checked'] - q['arithmetic_failed']}/{q['arithmetic_checked']} sums add up")
    return result


def refresh_stale(docs, model):
    stale = []
    for d in docs:
        if not os.path.exists(doc_path(d)):
            continue
        try:
            with open(doc_path(d), encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            continue
        if "quality" not in old or str(old.get("pipeline_version", "")) < PIPELINE_VERSION:
            stale.append(d)
    for d in stale:
        try:
            process(d, None, model, revalidate=True, quiet=True)
        except Exception as exc:
            H.say(f"  {d['appraisal_id']}: could not re-check ({type(exc).__name__}: {exc})")


# ── outputs ──────────────────────────────────────────────────────────────────

def _hand_coded(field=None):
    """The hand-coded appraisal IDs; with a field, {id: that field}."""
    try:
        with open("gba_costs_handcoded.json", encoding="utf-8") as f:
            data = json.load(f).get("appraisals") or {}
    except (OSError, ValueError):
        data = {}
    return {k: (v or {}).get(field) for k, v in data.items()} if field else set(data)


def to_panel(result):
    """One extracted resolution in the hand-coded file's shape, for the panel."""
    out = {"appraisal_id": result["appraisal_id"], "medicine": result.get("medicine"),
           "decision_date": result.get("decision_date"), "price_date": result.get("price_date"),
           "source": "api",
           "model": result.get("model"), "extracted": result.get("extracted"),
           "quality": result.get("quality"),
           **{key: [] for key in PANEL_KEY.values()}}
    for r in result["records"]:
        row = {k: v for k, v in r.items() if k not in ("type", "appraisal_id")}
        row["resolution"] = result.get("decision_date")
        if r["type"] == "qualification":
            row = {"page": r.get("page"), "area": r.get("area"), "finding": r.get("finding"),
                   "use": None, "check": r.get("check"), "quote": r.get("quote"),
                   "resolution": result.get("decision_date")}
        out[PANEL_KEY[r["type"]]].append(row)
    out["sources"] = [{"page": 1, "link_type": "Sample link", "role": "Final decision",
                       "resolution": result.get("decision_date"),
                       "language": "EN translation" if re.search(r"_EN\.pdf$", result["url"], re.I)
                       else "German", "pages": result.get("pages"),
                       "price_date": result.get("price_date"), "url": result["url"]}]
    return out


def assemble(docs, limits):
    done = []
    for d in docs:
        if os.path.exists(doc_path(d)):
            with open(doc_path(d), encoding="utf-8") as f:
                done.append(H.clean(json.load(f)))
    with open(COMBINED, "w", encoding="utf-8") as f:
        json.dump({"pipeline_version": PIPELINE_VERSION, "resolutions": done}, f, ensure_ascii=False)
    shipped, rows, reasons = {}, [], Counter()
    hand = _hand_coded()
    for res in done:
        q = res.get("quality")
        ok, why = ready(q, limits) if q else (False, ["checked by an older version: run --revalidate"])
        if ok:
            shipped[res["appraisal_id"]] = to_panel(res)
        for w in why:
            reasons[reason_label(w)] += 1
        q = q or {}
        rows.append({"Appraisal ID": res["appraisal_id"], "Medicine": res.get("medicine", ""),
                     "Decided": res.get("decision_date", ""), "Ships": "Yes" if ok else "No",
                     "Why not": "; ".join(why), "Rows": q.get("records"),
                     "Found on page": q.get("verified"), "Not found": q.get("unconfirmed"),
                     "Patient groups": q.get("groups"),
                     "Sums that add up": f"{q.get('arithmetic_checked', 0) - q.get('arithmetic_failed', 0)}"
                                         f" / {q.get('arithmetic_checked', 0)}",
                     "Sum problems": "; ".join(q.get("arithmetic_failures") or []),
                     "Pages": q.get("pages"), "Coded by hand": "Yes" if res["appraisal_id"] in hand else "",
                     "PDF": res.get("url")})
    with gzip.open(PLATFORM, "wt", encoding="utf-8") as f:
        json.dump({"source": "api", "pipeline_version": PIPELINE_VERSION,
                   "generated": dt.datetime.now().isoformat(timespec="seconds"),
                   "limits": limits, "appraisals": shipped}, f, ensure_ascii=False)
    for name, write in ((QUALITY, lambda: _write_quality(rows, limits)),
                        (REVIEW, lambda: _write_review(done))):
        try:
            write()
        except PermissionError:
            H.say(f"  {name} is open in Excel: close it and run again to refresh it")
        except Exception as exc:
            H.say(f"  {name} could not be written ({type(exc).__name__}: {str(exc)[:150]})")
    n_hand = len(set(shipped) & hand)
    H.say(f"\n{len(shipped)} of {len(done)} resolutions pass every check -> {PLATFORM} "
          f"(commit this file)" + (f"; {n_hand} of them are also coded by hand, and the platform "
                                   "shows your coding for those" if n_hand else ""))
    dated = sum(1 for res in done if res.get("price_date"))
    coded = _hand_coded("price_date")
    pairs = [(res.get("price_date"), coded[res["appraisal_id"]]) for res in done
             if coded.get(res["appraisal_id"])]
    H.say(f"Price date read for {dated} of {len(done)} resolutions"
          + (f"; it agrees with your coding for {sum(g == w for g, w in pairs)} of {len(pairs)}"
             if pairs else "") + ".")
    if len(done) > len(shipped):
        H.say(f"{len(done) - len(shipped)} held back. Most common reasons: "
              + "; ".join(f"{w} ({k})" for w, k in reasons.most_common(4))
              + f". Each resolution's reasons are in {QUALITY}.")
    return done


def _write_quality(rows, limits):
    import pandas as pd
    frame = pd.DataFrame(rows)
    if len(frame):
        frame = frame.sort_values(["Ships", "Appraisal ID"], ascending=[False, True])
    with pd.ExcelWriter(QUALITY, engine="openpyxl") as xw:
        frame.to_excel(xw, sheet_name="Resolutions", index=False)
        sheet = xw.sheets["Resolutions"]
        sheet.freeze_panes = "C2"
        for col in ("G", "H"):
            for cell in sheet[col][1:]:
                cell.number_format = "0%"
        for col, width in {"A": 12, "B": 28, "E": 60, "K": 60, "N": 60}.items():
            sheet.column_dimensions[col].width = width
        pd.DataFrame({"Check": [
            "At least one annual cost line for the assessed medicine",
            "Patient groups extracted, each confirmed in the resolution (verdict and patient numbers)",
            f"At least {limits['min_verified']:.0%} of figures found on their page",
            f"At most {limits['max_unconfirmed']:.0%} of figures not found on their page",
            f"At least {limits['min_arithmetic']:.0%} of the sums add up (totals = components, "
            "price after rebates, preparation fees)",
            f"No more than {limits['max_scanned']:.0%} of pages are scans"]}
        ).to_excel(xw, sheet_name="What ships", index=False)
        xw.sheets["What ships"].column_dimensions["A"].width = 95


def _write_review(done):
    import pandas as pd
    with pd.ExcelWriter(REVIEW) as xw:
        for rtype, fields in TYPES.items():
            rows = []
            for res in done:
                for r in res["records"]:
                    if r["type"] == rtype:
                        rows.append({"Appraisal ID": res["appraisal_id"], "Medicine": res.get("medicine"),
                                     "PDF page": r.get("page"),
                                     **{name: r.get(name) for name, _k in fields},
                                     "Check": r.get("check"), "Quote": r.get("quote")})
            pd.DataFrame(rows).to_excel(xw, sheet_name=rtype[:31], index=False)


def measured():
    """What the model actually wrote on the resolutions already extracted
    directly (the pilot): resolutions, pages, output tokens."""
    n = pages = out = 0
    folder = os.path.join(OUT_DIR, "resolutions")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                res = json.load(f)
        except (OSError, ValueError):
            continue
        used = int((res.get("usage") or {}).get("output_tokens") or 0)
        if used > 0 and int(res.get("pages") or 0) > 0:
            n, pages, out = n + 1, pages + int(res["pages"]), out + used
    return n, pages, out


def dry_run(docs, price_in, price_out):
    todo = [d for d in docs if not complete(d)]
    if len(todo) < len(docs):
        H.say(f"{len(docs) - len(todo)} already done and not sent again")
    prefetch(todo)
    pages_n = tokens_in = 0
    unreadable = Counter()
    for d in todo:
        try:
            _pdf, pages = load_document(d)
        except Exception as exc:
            unreadable[f"{type(exc).__name__}: {str(exc)[:120]}"] += 1
            continue
        tokens_in += sum(H.IMAGE_TOKENS if p["scanned"] else len(p["text"]) / CHARS_PER_TOKEN
                         for p in pages) + len(chunks(pages)) * len(SYSTEM) / CHARS_PER_TOKEN
        pages_n += len(pages)
    n, m_pages, m_out = measured()
    if n >= 5:
        per_page = m_out / m_pages
        basis = f"output measured on the {n} resolutions already run: {per_page:,.0f} tokens a page"
    else:
        per_page = RECORDS_PER_PAGE * TOKENS_PER_RECORD
        basis = "output guessed from the hand coding: the uncertain part"
    tokens_out = pages_n * per_page
    cost = tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out
    H.say(f"\n{len(todo) - sum(unreadable.values())} resolutions to send, {pages_n:,} pages")
    if unreadable:
        H.say(f"{sum(unreadable.values())} could not be read and will be skipped, most often: "
              f"{unreadable.most_common(1)[0][0]}")
    H.say(f"about {tokens_in / 1e6:,.1f}M input and {tokens_out / 1e6:,.1f}M output tokens ({basis})")
    H.say(f"about ${cost / 2:,.0f} with --batch (${cost:,.0f} without), at ${price_in}/${price_out} "
          "per million tokens")


# ── Message Batches ──────────────────────────────────────────────────────────

def _load_state():
    if os.path.exists(BATCH_STATE):
        with open(BATCH_STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"batches": []}


def _save_state(state):
    os.makedirs(os.path.dirname(BATCH_STATE), exist_ok=True)
    with open(BATCH_STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)


def batch_submit(docs, key, model):
    import requests
    state = _load_state()
    running = [b for b in state["batches"]
               if H._batch_info(key, b).get("processing_status") != "ended"]
    if running:
        raise SystemExit(f"{len(running)} batch(es) still running: run --batch collect once they end.")
    H.preflight(key, model)        # key, model and credit; temperature is never sent
    pending = [d for d in docs if not complete(d)]
    prefetch(pending)
    group, size, sent, no_pdf = [], 0, 0, Counter()

    def send():
        nonlocal group, size, sent
        if not group:
            return
        resp = requests.post(H.BATCH_URL, headers=H._headers(key), json={"requests": group},
                             timeout=1800)
        if resp.status_code >= 400:
            raise RuntimeError(f"batch API {resp.status_code}: {resp.text[:500]}")
        state["batches"].append(resp.json()["id"])
        _save_state(state)
        sent += len(group)
        H.say(f"  sent batch {state['batches'][-1]} ({len(group)} requests)")
        group, size = [], 0

    for n, d in enumerate(pending, 1):
        try:
            pdf, pages = load_document(d)
        except Exception as exc:
            no_pdf[f"{type(exc).__name__}: {str(exc)[:120]}"] += 1
            continue
        parts = chunks(pages)
        for k, (a, b) in enumerate(parts):
            if os.path.exists(raw_path(d, k)) or os.path.exists(cut_path(d, k)):
                continue            # done, or cut off and finished by --batch collect
            body = request_body(model, _user_blocks(d, pages[a:b], k, len(parts), pdf))
            item = {"custom_id": f"{H.safe_id(d['appraisal_id'])}__{k + 1}", "params": body}
            weight = len(json.dumps(item))
            if group and (len(group) >= H.BATCH_MAX_REQUESTS or size + weight > H.BATCH_MAX_BYTES):
                send()
            group.append(item)
            size += weight
        if n % 100 == 0:
            H.say(f"  prepared {n} of {len(pending)} resolutions")
    send()
    if no_pdf:
        H.say(f"\n{sum(no_pdf.values())} PDF(s) could not be downloaded, most often: "
              f"{no_pdf.most_common(1)[0][0]}")
    H.say(f"\n{sent} requests sent. Most batches end within an hour: then run --batch collect."
          if sent else "Nothing left to send. Run --batch collect.")


def batch_collect(docs, key, model):
    import requests
    state = _load_state()
    if not state.get("batches"):
        raise SystemExit("No batch has been sent yet: run with --batch submit first.")
    by_id = {H.safe_id(d["appraisal_id"]): d for d in docs}
    waiting, saved, failures, cut = 0, 0, [], {}
    for batch_id in state["batches"]:
        info = H._batch_info(key, batch_id)
        counts = info.get("request_counts") or {}
        if info.get("processing_status") != "ended" or not info.get("results_url"):
            waiting += 1
            H.say(f"  {batch_id}: still running — {counts.get('succeeded', 0)} done, "
                  f"{counts.get('processing', 0)} to go")
            continue
        results = requests.get(info["results_url"], headers=H._headers(key), timeout=1800)
        if results.status_code >= 400:
            H.say(f"  {batch_id}: results not available ({results.status_code})")
            continue
        results.encoding = "utf-8"
        new = 0
        for line in results.text.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            sid, _sep, part = str(item.get("custom_id", "")).rpartition("__")
            d = by_id.get(sid)
            if d is None or not part.isdigit():
                continue
            k = int(part) - 1
            result = item.get("result") or {}
            if result.get("type") != "succeeded":
                failures.append((d, k, f"{result.get('type')}: {H._error_text(result)}"[:240]))
                continue
            message = result.get("message") or {}
            if message.get("stop_reason") == "max_tokens":
                if not os.path.exists(raw_path(d, k)) and not os.path.exists(cut_path(d, k)):
                    os.makedirs(os.path.dirname(cut_path(d, k)), exist_ok=True)
                    with open(cut_path(d, k), "w", encoding="utf-8") as f:
                        f.write(H._text_of(message))
                cut[(d["appraisal_id"], k)] = d
                continue
            if not os.path.exists(raw_path(d, k)):
                os.makedirs(os.path.dirname(raw_path(d, k)), exist_ok=True)
                with open(raw_path(d, k), "w", encoding="utf-8") as f:
                    f.write(H._text_of(message))
                new += 1
        saved += new
        H.say(f"  {batch_id}: ended — {new} parts saved now")
    long_parts = [(k, d) for (_aid, k), d in cut.items() if not os.path.exists(raw_path(d, k))]
    for k, d in long_parts[:40]:
        H.say(f"  finishing {d['appraisal_id']} directly: its answer was too long for one reply")
        try:
            pdf, pages = load_document(d)
            parts = chunks(pages)
            a, b = parts[k]
            start = ""
            if os.path.exists(cut_path(d, k)):
                with open(cut_path(d, k), encoding="utf-8") as f:
                    start = f.read()
            text, _use = run_chunk(key, model, _user_blocks(d, pages[a:b], k, len(parts), pdf),
                                   start=start)
            with open(raw_path(d, k), "w", encoding="utf-8") as f:
                f.write(text)
            if os.path.exists(cut_path(d, k)):
                os.remove(cut_path(d, k))
        except Exception as exc:
            H.say(f"    failed ({type(exc).__name__}: {str(exc)[:200]})")
    long_left = sum(not os.path.exists(raw_path(d, k)) for k, d in long_parts)
    finished, missing = 0, 0
    for d in docs:
        if complete(d):
            continue
        try:
            _pdf, pages = load_document(d)
        except Exception:
            continue
        n_parts = len(chunks(pages))
        if all(os.path.exists(raw_path(d, k)) for k in range(n_parts)):
            try:
                process(d, key, model, revalidate=True, quiet=True)
                finished += 1
            except Exception as exc:
                H.say(f"  {d['appraisal_id']}: could not check ({type(exc).__name__}: {exc})")
        else:
            missing += n_parts - sum(os.path.exists(raw_path(d, k)) for k in range(n_parts))
    failed = Counter(r for d, k, r in failures if not os.path.exists(raw_path(d, k)))
    H.say(f"\n{sum(complete(d) for d in docs)} of {len(docs)} resolutions complete "
          f"({finished} finished in this run, {saved} parts saved in this run).")
    if failed:
        H.say(f"{sum(failed.values())} part(s) failed inside the batches. The API's reason:")
        for reason, k in failed.most_common(3):
            H.say(f"    {k} × {reason}")
    if waiting:
        H.say(f"{waiting} batch(es) still running: run --batch collect again later.")
    else:
        if long_left:
            H.say(f"{long_left} long part(s) still to finish: run --batch collect again.")
        if missing > long_left:
            H.say(f"{missing - long_left} part(s) still missing: run --batch submit to send just "
                  "those again.")
    return waiting


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Extract G-BA cost evidence with the Claude API.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--sample", metavar="JSON", help="the hand-coded resolutions (gba_costs_handcoded.json)")
    src.add_argument("--all", action="store_true", help="every G-BA resolution with a cost table")
    ap.add_argument("--workbook", default=WORKBOOK)
    ap.add_argument("--ids")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--revalidate", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--batch", choices=["submit", "collect"])
    ap.add_argument("--price-in", type=float, default=2.0)
    ap.add_argument("--price-out", type=float, default=10.0)
    ap.add_argument("--min-verified", type=float, default=MIN_VERIFIED)
    ap.add_argument("--max-unconfirmed", type=float, default=MAX_UNCONFIRMED)
    ap.add_argument("--min-arithmetic", type=float, default=MIN_ARITHMETIC)
    ap.add_argument("--max-scanned", type=float, default=MAX_SCANNED)
    args = ap.parse_args()
    limits = {"min_verified": args.min_verified, "max_unconfirmed": args.max_unconfirmed,
              "min_arithmetic": args.min_arithmetic, "max_scanned": args.max_scanned}
    docs = documents_from_handcoded(args.sample) if args.sample else documents_from_workbook(args.workbook)
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",")}
        docs = [d for d in docs if d["appraisal_id"] in wanted]
    if args.limit:
        docs = docs[: args.limit]
    H.say(f"{len(docs)} resolutions")
    if args.dry_run:
        dry_run(docs, args.price_in, args.price_out)
        return
    key = None if args.revalidate else H.api_key()
    if not key and not args.revalidate:
        raise SystemExit(H.NO_KEY)
    if args.batch == "submit":
        batch_submit(docs, key, args.model)
        return
    if not args.revalidate:
        refresh_stale(docs, args.model)
    if args.batch == "collect":
        batch_collect(docs, key, args.model)
    else:
        failures = []
        with cf.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            jobs = {pool.submit(process, d, key, args.model, args.force, args.revalidate): d
                    for d in docs}
            for job in cf.as_completed(jobs):
                try:
                    job.result()
                except Exception as exc:
                    failures.append(jobs[job]["appraisal_id"])
                    H.say(f"  {jobs[job]['appraisal_id']}: FAILED {type(exc).__name__}: {exc}")
        if failures:
            H.say(f"\n{len(failures)} failed: {', '.join(failures)} — run the same command again.")
    done = assemble(docs, limits)
    H.say(f"All {len(done)} extracted resolutions -> {COMBINED} and {REVIEW}")


if __name__ == "__main__":
    main()
