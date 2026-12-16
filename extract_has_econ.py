"""
Extract the economic evidence in HAS economic opinions with the Claude API.

Each opinion's PDF is downloaded from has-sante.fr, read page by page, and
sent to Claude in chunks of pages. Claude returns one JSON line per piece of
evidence, in the 14 record types of has_econ_schema.py (the sheets of the
hand-coded workbook). Every line carries the page it came from and the
French sentence it was read from; the script then checks that sentence and
each figure against the text of that page, and labels the record:

    Verified                            wording and every figure on the page
    Verified (page corrected)           found on the next or previous page
    Figures verified, wording not found
    Wording found, check figures
    Scanned page — checked visually     the page has no text layer
    Not found on page

Nothing unverified is presented as fact by the platform. Only HAS documents
are sent: the script refuses any URL that is not on has-sante.fr.

    python extract_has_econ.py --sample CE_extraction_check.xlsx --dry-run
    python extract_has_econ.py --sample CE_extraction_check.xlsx      # pilot, 30 opinions
    python score_has_econ.py CE_extraction_check.xlsx has_econ_extraction.json
    python extract_has_econ.py --all                                   # every opinion
    python extract_has_econ.py --all --batch submit   /  --batch collect
    python extract_has_econ.py --sample ... --revalidate               # re-check, no API calls

The API key is read from ANTHROPIC_API_KEY, or from .streamlit/secrets.toml.
Outputs (all gitignored except has_econ_extraction.json):
    has_econ_pdfs/            the downloaded PDFs
    has_econ/raw/             Claude's raw output per chunk (a rerun resumes)
    has_econ/opinions/        one checked JSON per opinion
    has_econ_extraction.json  every opinion: what the platform reads
    has_econ_extraction.xlsx  the same, one sheet per record type, to review
"""

import argparse
import base64
import concurrent.futures as cf
import datetime as dt
import io
import json
import os
import re
import sys
import threading
import time

import has_econ_schema as S

PIPELINE_VERSION = "2026-12-16b"
DEFAULT_MODEL = "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
BATCH_URL = "https://api.anthropic.com/v1/messages/batches"
WORKBOOK = "NICE_HAS_GBA_updated_2026-11-07.xlsx"
OUT_DIR = "has_econ"
PDF_DIR = "has_econ_pdfs"
COMBINED = "has_econ_extraction.json"
REVIEW = "has_econ_extraction.xlsx"

PAGES_PER_CHUNK = 30
MAX_CHUNK_TOKENS = 90_000       # estimated input tokens per request
MAX_TOKENS = 32_000             # output tokens per request
TEXT_MIN_CHARS = 60             # fewer characters than this: a scanned page
RENDER_SCALE = 1.6              # ~115 dpi for scanned pages
CHARS_PER_TOKEN = 3.0           # French text, rough
IMAGE_TOKENS = 1_700            # one rendered page, rough
RECORDS_PER_PAGE = 0.65         # hand-coded workbook: 1,704 rows / 2,630 pages
TOKENS_PER_RECORD = 130

_print_lock = threading.Lock()


def say(*args):
    with _print_lock:
        print(*args, flush=True)


# ── setup ────────────────────────────────────────────────────────────────────

def api_key():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    path = os.path.join(".streamlit", "secrets.toml")
    if os.path.exists(path):
        try:
            import tomllib
            with open(path, "rb") as f:
                data = tomllib.load(f)
            key = data.get("ANTHROPIC_API_KEY") or (data.get("anthropic") or {}).get("api_key")
        except Exception:
            key = None
    return key


def safe_id(appraisal_id):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(appraisal_id))


def _excel(path):
    import pandas as pd
    import importlib.util
    engine = "calamine" if importlib.util.find_spec("python_calamine") else None
    try:
        return pd.ExcelFile(path, engine=engine)
    except PermissionError:
        raise SystemExit(f"Windows would not open {path}: close it in Excel and run again.") from None


def opinions_from_gold(path):
    """The opinions of the hand-coded workbook (the pilot)."""
    book = _excel(path)
    frame = book.parse("HAS opinions")
    cols = {str(c).strip().lower(): c for c in frame.columns}
    out = []
    for _, row in frame.iterrows():
        aid = str(row.get(cols.get("appraisal id")) or "").strip()
        url = str(row.get(cols.get("economic opinion pdf")) or "").strip()
        if not aid or aid.upper() == "EXAMPLE" or not url.startswith("http"):
            continue
        out.append({"appraisal_id": aid, "medicine": str(row.get(cols.get("medicine")) or ""),
                    "url": url})
    return out


def opinions_from_workbook(path):
    """Every HAS economic opinion the platform indexes: per appraisal, the
    document it holds the most pages of."""
    book = _excel(path)
    pages = book.parse("HAS_Economic_Pages")
    names = {}
    if "HAS_Recent" in book.sheet_names:
        recent = book.parse("HAS_Recent")
        for _, r in recent.iterrows():
            names[str(r.get("appraisal_id"))] = str(r.get("brand_name") or r.get("drug_name") or "")
    counts = pages.groupby(["appraisal_id", "source_url"]).size().reset_index(name="n")
    best = counts.sort_values("n", ascending=False).drop_duplicates("appraisal_id")
    return [{"appraisal_id": str(r.appraisal_id), "medicine": names.get(str(r.appraisal_id), ""),
             "url": str(r.source_url)} for r in best.itertuples()]


# ── PDFs ─────────────────────────────────────────────────────────────────────

def fetch_pdf(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    if not re.match(r"https?://(www\.)?has-sante\.fr/", url):
        raise ValueError(f"not a HAS document: {url}")
    import requests
    resp = requests.get(url, timeout=120,
                        headers={"User-Agent": "Mozilla/5.0 (HTA research; economic-opinion index)"})
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise ValueError(f"{url} did not return a PDF")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(resp.content)
    return path


def read_pages(path):
    """[{page, text, scanned}] for every page of the PDF."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    out = []
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            textpage = page.get_textpage()
            text = textpage.get_text_range() or ""
            textpage.close()
            page.close()
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            out.append({"page": i + 1, "text": text,
                        "scanned": len(re.sub(r"\s+", "", text)) < TEXT_MIN_CHARS})
    finally:
        pdf.close()
    return out


def page_image(path, page_number):
    """A scanned page as base64 JPEG."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        page = pdf[page_number - 1]
        image = page.render(scale=RENDER_SCALE).to_pil().convert("RGB")
        page.close()
    finally:
        pdf.close()
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=72)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def chunks(pages):
    """Page ranges for the requests: at most PAGES_PER_CHUNK pages and about
    MAX_CHUNK_TOKENS of input each."""
    out, start, tokens = [], 0, 0
    for i, p in enumerate(pages):
        cost = IMAGE_TOKENS if p["scanned"] else len(p["text"]) / CHARS_PER_TOKEN
        if i > start and (i - start >= PAGES_PER_CHUNK or tokens + cost > MAX_CHUNK_TOKENS):
            out.append((start, i))
            start, tokens = i, 0
        tokens += cost
    out.append((start, len(pages)))
    return out


# ── the request ──────────────────────────────────────────────────────────────

SYSTEM = f"""You extract the economic evidence in French health-economic opinions of the \
Haute Autorité de Santé (avis d'efficience or avis économique of the CEESP) for a health \
technology assessment database. Your output is checked line by line against the document: \
any figure that is not printed on the page you cite is rejected.

Output JSON Lines only: one JSON object per line, no prose, no code fences, no blank \
lines. Every object has:
  "type": one of the record types below
  "page": the integer from the <<<PAGE n>>> marker of the page the evidence is printed on
  "table": "T" plus the number when it is printed in a numbered table ("Tableau 27" -> "T27"), else ""
  "quote": up to 200 characters copied exactly from that page (French, as printed) that \
contain the figure or the statement; on a scanned page, transcribe it
plus the fields of its type. Every field must be present; use null for a missing number \
and "" for missing text.

Rules
1. Record only what the document prints. Never calculate, total, average, round, or \
estimate. A difference or a total is recorded only where it is printed.
2. Amounts are numbers in euros with a decimal point and no thousands separators \
(19521.8). Convert "k€" and "M€" / "millions d'euros" to euros. Probabilities and price \
changes are fractions (80 % -> 0.8; -10 % -> -0.1).
3. A masked, redacted or confidential amount (blacked out, "XXX", "[…]", "■", \
"confidentiel") is null with status "Masked". A drug paid within a hospital tariff \
(GHS, T2A) is status "Bundled".
4. Labels, notes, findings and implications are in English. Drug, regimen, presentation \
and population names stay as written.
5. When a table is repeated (summary and annex), record it once, at its fullest occurrence.
6. Cover, in this order of priority: prices and acquisition costs; the CEESP's conclusion \
(costs, QALYs, life-years, ICERs); administration, monitoring, transport and adverse-event \
costs; costs by arm; supporting, rejected and scenario results; probabilistic results; \
budget impact; sensitivity ranges of cost inputs; the CEESP's pricing and costing concerns.
7. If you cannot tell which page a figure is on, leave it out.

Record types
{S.prompt_catalogue()}
"""


def _user_blocks(opinion, pages, part, parts, pdf_path):
    first = part == 0
    head = (f"Document: HAS economic opinion {opinion['appraisal_id']} — "
            f"{opinion.get('medicine') or 'medicine not given'}. "
            f"Pages {pages[0]['page']}–{pages[-1]['page']} (part {part + 1} of {parts}).\n")
    if first:
        head += ("Also output exactly one \"opinion\" record, and one \"icer\" record for each "
                 "base-case ICER stated in the CEESP conclusion.\n")
    else:
        head += "Do not output \"opinion\" or \"icer\" records: the conclusion is in part 1.\n"
    blocks = [{"type": "text", "text": head}]
    text_run = []
    for p in pages:
        if p["scanned"]:
            if text_run:
                blocks.append({"type": "text", "text": "\n".join(text_run)})
                text_run = []
            blocks.append({"type": "text", "text": f"<<<PAGE {p['page']}>>> (scanned image)"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                         "data": page_image(pdf_path, p["page"])}})
        else:
            text_run.append(f"<<<PAGE {p['page']}>>>\n{p['text'].strip()}")
    if text_run:
        blocks.append({"type": "text", "text": "\n".join(text_run)})
    blocks.append({"type": "text", "text": "Now output the JSON Lines."})
    return blocks


def request_body(model, blocks, messages_after=None, max_tokens=MAX_TOKENS):
    messages = [{"role": "user", "content": blocks}] + (messages_after or [])
    return {"model": model, "max_tokens": max_tokens, "temperature": 0,
            "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            "messages": messages}


def _headers(key):
    return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}


def post(key, body, tries=6):
    import requests
    wait = 5
    for attempt in range(tries):
        try:
            resp = requests.post(API_URL, headers=_headers(key), json=body, timeout=600)
        except requests.RequestException as exc:
            if attempt == tries - 1:
                raise
            say(f"    network error ({type(exc).__name__}); retrying in {wait}s")
            time.sleep(wait)
            wait = min(wait * 2, 120)
            continue
        if resp.status_code == 400 and "temperature" in resp.text and "temperature" in body:
            body = {k: v for k, v in body.items() if k != "temperature"}
            continue
        if resp.status_code in (429, 500, 502, 503, 529):
            pause = float(resp.headers.get("retry-after") or wait)
            say(f"    API busy ({resp.status_code}); retrying in {pause:.0f}s")
            time.sleep(pause)
            wait = min(wait * 2, 120)
            continue
        if resp.status_code >= 400:
            raise RuntimeError(f"API {resp.status_code}: {resp.text[:500]}")
        return resp.json()
    raise RuntimeError("API still busy after retries")


def _text_of(message):
    return "".join(b.get("text", "") for b in message.get("content", []) if b.get("type") == "text")


def run_chunk(key, model, blocks, max_rounds=4):
    """Raw JSON Lines for one chunk, continuing when the output is cut off."""
    text, usage, after = "", {"input_tokens": 0, "output_tokens": 0}, []
    for _ in range(max_rounds):
        message = post(key, request_body(model, blocks, after))
        for k in usage:
            usage[k] += int((message.get("usage") or {}).get(k) or 0)
        piece = _text_of(message)
        text += piece
        if message.get("stop_reason") != "max_tokens":
            break
        kept = text[: text.rfind("\n")] if "\n" in text else ""
        text = kept + "\n"
        after = [{"role": "assistant", "content": kept.strip() or "{}"},
                 {"role": "user", "content": "You were cut off. Continue the JSON Lines from the "
                                             "next record. Do not repeat earlier lines."}]
    return text, usage


# ── reading the output ───────────────────────────────────────────────────────

def parse_lines(text):
    records, bad = [], 0
    for line in str(text or "").splitlines():
        line = line.strip().rstrip(",")
        if not line or line.startswith("```"):
            continue
        if not line.startswith("{"):
            bad += 1
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(obj, dict) and obj.get("type") in S.BY_TYPE:
            records.append(obj)
        else:
            bad += 1
    return records, bad


def coerce(raw, appraisal_id):
    spec = S.BY_TYPE[raw["type"]]
    rec = {"type": raw["type"], "appraisal_id": appraisal_id}
    try:
        rec["page"] = int(raw.get("page")) if raw.get("page") not in (None, "") else None
    except (TypeError, ValueError):
        rec["page"] = S.page_ref(raw.get("page"))[0]
    table = str(raw.get("table") or "").strip()
    rec["table"] = table if re.fullmatch(r"T\d+", table) else ""
    rec["quote"] = str(raw.get("quote") or "").strip()[:400]
    for name, _column, kind, values, _note in spec["fields"]:
        value = raw.get(name)
        if kind in ("eur", "number"):
            rec[name] = S.to_number(value)
        elif kind == "enum":
            text = str(value or "").strip()
            canon = {S.fold(v): v for v in values}
            rec[name] = canon.get(S.fold(text), text or None)
        else:
            text = str(value or "").strip()
            rec[name] = text or None
    return rec


# ── checking against the page ────────────────────────────────────────────────

def _norm(text):
    text = S.fold(text)
    text = re.sub(r"-\s*\n\s*", "", text)
    text = text.replace("’", "'").replace("«", '"').replace("»", '"')
    return re.sub(r"\s+", " ", text).strip()


_NUM = re.compile(r"-?\d{1,3}(?:[ .]\d{3})+(?:,\d+)?|-?\d+(?:[.,]\d+)?")


def page_values(text):
    """Every number printed on a page, read the French way (and, for a
    point, both ways), plus each digit group on its own."""
    out = set()
    clean = str(text or "").replace(" ", " ").replace(" ", " ")
    for m in _NUM.finditer(clean):
        s = m.group(0)
        compact = s.replace(" ", "")
        try:
            if "," in compact:
                out.add(float(compact.replace(".", "").replace(",", ".")))
            elif "." in compact:
                parts = compact.lstrip("-").split(".")
                if all(len(p) == 3 for p in parts[1:]):
                    out.add(float(compact.replace(".", "")))
                if compact.count(".") == 1:
                    out.add(float(compact))
            else:
                out.add(float(compact))
        except ValueError:
            pass
        if " " in s:
            for group in s.split():
                try:
                    out.add(float(group.replace(",", ".")))
                except ValueError:
                    pass
    return out


def value_on_page(value, values):
    v = abs(float(value))
    for candidate in (v, v / 1e3, v / 1e6, v * 100):
        tol = max(0.006, 0.0006 * candidate)
        if any(abs(candidate - abs(p)) <= tol for p in values):
            return True
    return False


def quote_on_page(quote, page):
    q = _norm(quote).strip(" .…\"'")
    frags = [f.strip(" .\"'") for f in re.split(r"…|\.\.\.|\[\s*\]", q)]
    frags = [f for f in frags if len(f) >= 8]
    if not frags:
        return None
    for f in frags:
        if f in page["norm"]:
            continue
        words = [w for w in re.findall(r"[a-z0-9]+", f) if len(w) >= 3]
        if not words or sum(w in page["words"] for w in words) / len(words) < 0.85:
            return False
    return True


def prepare(pages):
    return {p["page"]: {"scanned": p["scanned"], "norm": _norm(p["text"]),
                        "words": set(re.findall(r"[a-z0-9]+", _norm(p["text"]))),
                        "values": page_values(p["text"])} for p in pages}


def check(rec, book):
    """Label one record by what its page supports. May correct the page."""
    page = rec.get("page")
    if page not in book:
        return "Not found on page"
    if book[page]["scanned"]:
        return "Scanned page — checked visually"
    figures = [rec[f] for f in S.numeric_fields(rec["type"]) if rec.get(f) is not None]

    def verdict(p):
        quote = quote_on_page(rec.get("quote"), book[p])
        found = sum(value_on_page(v, book[p]["values"]) for v in figures)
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
    if figures and found == len(figures):
        return "Figures verified, wording not found"
    if quote and found < len(figures):
        return "Wording found, check figures"
    return "Not found on page"


def check_opinion(rec, book):
    """The opinion summary has judgments, not figures: its quote (the
    CEESP's own words on the reservation, the price, the model) is looked
    for on the cited page and the pages either side."""
    page = rec.get("page")
    if page not in book:
        return "Not found on page"
    if book[page]["scanned"]:
        return "Scanned page — checked visually"
    if quote_on_page(rec.get("quote"), book[page]):
        return "Verified"
    for alt in (page - 1, page + 1):
        if alt in book and not book[alt]["scanned"] and quote_on_page(rec.get("quote"), book[alt]):
            rec["page"] = alt
            return "Verified (page corrected)"
    return "Not found on page"


def dedupe(records):
    seen, out = set(), []
    for r in records:
        key = (r["type"], r.get("page"), S.fold(" ".join(str(r.get(f) or "")
                                                        for f in S.MATCH_LABELS[r["type"]])),
               tuple(round(r[f], 2) for f in S.numeric_fields(r["type"]) if r.get(f) is not None))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    opinions = [r for r in out if r["type"] == "opinion"]
    return [r for r in out if r["type"] != "opinion"] + opinions[:1]


# ── one opinion ──────────────────────────────────────────────────────────────

def raw_path(opinion, part):
    return os.path.join(OUT_DIR, "raw", f"{safe_id(opinion['appraisal_id'])}__{part + 1}.jsonl")


def opinion_path(opinion):
    return os.path.join(OUT_DIR, "opinions", f"{safe_id(opinion['appraisal_id'])}.json")


def load_document(opinion):
    pdf = fetch_pdf(opinion["url"], os.path.join(PDF_DIR, safe_id(opinion["appraisal_id"]) + ".pdf"))
    pages = read_pages(pdf)
    return pdf, pages


def finish(opinion, pages, raw_texts, usage, model):
    records, bad = [], 0
    for text in raw_texts:
        got, nbad = parse_lines(text)
        bad += nbad
        records.extend(coerce(r, opinion["appraisal_id"]) for r in got)
    book = prepare(pages)
    for rec in records:
        rec["check"] = check(rec, book) if rec["type"] != "opinion" else check_opinion(rec, book)
    records = dedupe(records)
    result = {"appraisal_id": opinion["appraisal_id"], "medicine": opinion.get("medicine", ""),
              "url": opinion["url"], "pages": len(pages),
              "scanned_pages": [p["page"] for p in pages if p["scanned"]],
              "model": model, "pipeline_version": PIPELINE_VERSION,
              "extracted": dt.datetime.now().isoformat(timespec="seconds"),
              "usage": usage, "unreadable_lines": bad, "records": records}
    os.makedirs(os.path.dirname(opinion_path(opinion)), exist_ok=True)
    with open(opinion_path(opinion), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return result


def process(opinion, key, model, force=False, revalidate=False):
    aid = opinion["appraisal_id"]
    if os.path.exists(opinion_path(opinion)) and not (force or revalidate):
        say(f"  {aid}: already done")
        return None
    pdf, pages = load_document(opinion)
    parts = chunks(pages)
    texts, usage = [], {"input_tokens": 0, "output_tokens": 0}
    for k, (a, b) in enumerate(parts):
        path = raw_path(opinion, k)
        if os.path.exists(path) and not force:
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
            continue
        if revalidate:
            say(f"  {aid}: part {k + 1} has no saved output; skipped")
            continue
        blocks = _user_blocks(opinion, pages[a:b], k, len(parts), pdf)
        text, use = run_chunk(key, model, blocks)
        for u in usage:
            usage[u] += use[u]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        texts.append(text)
    result = finish(opinion, pages, texts, usage, model)
    counts = {}
    for r in result["records"]:
        counts[r["check"]] = counts.get(r["check"], 0) + 1
    ok = sum(v for c, v in counts.items() if c.startswith("Verified"))
    say(f"  {aid}: {len(result['records'])} records, {ok} verified, "
        f"{usage['input_tokens']:,} in / {usage['output_tokens']:,} out tokens")
    return result


# ── all opinions ─────────────────────────────────────────────────────────────

def assemble(opinions):
    done = []
    for op in opinions:
        path = opinion_path(op)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                done.append(json.load(f))
    data = {"pipeline_version": PIPELINE_VERSION,
            "generated": dt.datetime.now().isoformat(timespec="seconds"),
            "opinions": done}
    with open(COMBINED, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    try:
        write_review(done)
    except PermissionError:
        say(f"  {REVIEW} is open in Excel: close it to refresh the review workbook")
    return data


def write_review(done):
    import pandas as pd
    with pd.ExcelWriter(REVIEW) as xw:
        for spec in S.RECORD_TYPES:
            rows = []
            for op in done:
                for r in op["records"]:
                    if r["type"] != spec["type"]:
                        continue
                    row = {"Appraisal ID": op["appraisal_id"], "HAS opinion": op.get("medicine", ""),
                           "PDF page": r.get("page"), "Table": r.get("table", "")}
                    for name, column, *_ in spec["fields"]:
                        row[column] = r.get(name)
                    row["Check"] = r.get("check")
                    row["Quote (French, as printed)"] = r.get("quote")
                    rows.append(row)
            pd.DataFrame(rows).to_excel(xw, sheet_name=spec["sheet"][:31], index=False)


def dry_run(opinions, price_in, price_out):
    total_pages = scanned = 0
    tokens_in = tokens_out = 0
    for op in opinions:
        try:
            _pdf, pages = load_document(op)
        except Exception as exc:
            say(f"  {op['appraisal_id']}: {type(exc).__name__}: {exc}")
            continue
        parts = chunks(pages)
        n_scan = sum(p["scanned"] for p in pages)
        t_in = sum(IMAGE_TOKENS if p["scanned"] else len(p["text"]) / CHARS_PER_TOKEN
                   for p in pages) + len(parts) * len(SYSTEM) / CHARS_PER_TOKEN
        t_out = len(pages) * RECORDS_PER_PAGE * TOKENS_PER_RECORD
        total_pages += len(pages)
        scanned += n_scan
        tokens_in += t_in
        tokens_out += t_out
        say(f"  {op['appraisal_id']:<16} {len(pages):>4} pages  {n_scan:>3} scanned  "
            f"{len(parts)} requests  ~{t_in / 1000:,.0f}k in")
    cost = tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out
    say(f"\n{len(opinions)} opinions, {total_pages:,} pages ({scanned:,} scanned)")
    say(f"about {tokens_in / 1e6:,.1f}M input and {tokens_out / 1e6:,.1f}M output tokens")
    say(f"about ${cost:,.0f} at ${price_in}/${price_out} per million tokens; "
        f"about ${cost / 2:,.0f} with --batch. Check current prices before running.")


# ── Message Batches ──────────────────────────────────────────────────────────

BATCH_STATE = os.path.join(OUT_DIR, "batch", "state.json")


def batch_submit(opinions, key, model):
    import requests
    pending = [op for op in opinions if not os.path.exists(opinion_path(op))]
    requests_out, groups, size = [], [], 0
    for op in pending:
        pdf, pages = load_document(op)
        parts = chunks(pages)
        for k, (a, b) in enumerate(parts):
            if os.path.exists(raw_path(op, k)):
                continue
            body = request_body(model, _user_blocks(op, pages[a:b], k, len(parts), pdf),
                                max_tokens=64_000)
            item = {"custom_id": f"{safe_id(op['appraisal_id'])}__{k + 1}", "params": body}
            weight = len(json.dumps(item))
            if requests_out and (len(requests_out) >= 100 or size + weight > 150e6):
                groups.append(requests_out)
                requests_out, size = [], 0
            requests_out.append(item)
            size += weight
    if requests_out:
        groups.append(requests_out)
    ids = []
    for group in groups:
        resp = requests.post(BATCH_URL, headers=_headers(key), json={"requests": group}, timeout=600)
        if resp.status_code >= 400:
            raise RuntimeError(f"batch API {resp.status_code}: {resp.text[:500]}")
        ids.append(resp.json()["id"])
        say(f"  submitted batch {ids[-1]} ({len(group)} requests)")
    os.makedirs(os.path.dirname(BATCH_STATE), exist_ok=True)
    state = {"batches": ids, "model": model, "submitted": dt.datetime.now().isoformat(timespec="seconds")}
    with open(BATCH_STATE, "w") as f:
        json.dump(state, f)
    say("Run again with --batch collect once the batches end (most finish within an hour).")


def batch_collect(opinions, key, model):
    import requests
    with open(BATCH_STATE) as f:
        state = json.load(f)
    by_id = {safe_id(op["appraisal_id"]): op for op in opinions}
    rerun = []
    for batch_id in state["batches"]:
        info = requests.get(f"{BATCH_URL}/{batch_id}", headers=_headers(key), timeout=60).json()
        if info.get("processing_status") != "ended":
            say(f"  {batch_id}: {info.get('processing_status')} — not finished yet")
            continue
        results = requests.get(info["results_url"], headers=_headers(key), timeout=600)
        for line in results.text.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            sid, part = item["custom_id"].rsplit("__", 1)
            op = by_id.get(sid)
            if op is None:
                continue
            result = item.get("result") or {}
            message = result.get("message") or {}
            if result.get("type") != "succeeded" or message.get("stop_reason") == "max_tokens":
                rerun.append((op, int(part) - 1))
                continue
            path = raw_path(op, int(part) - 1)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(_text_of(message))
    for op, part in rerun:
        say(f"  {op['appraisal_id']} part {part + 1}: rerunning directly")
        pdf, pages = load_document(op)
        parts = chunks(pages)
        a, b = parts[part]
        text, _use = run_chunk(key, model, _user_blocks(op, pages[a:b], part, len(parts), pdf))
        with open(raw_path(op, part), "w", encoding="utf-8") as f:
            f.write(text)
    for op in opinions:
        if not os.path.exists(opinion_path(op)):
            _pdf, pages = load_document(op)
            parts = chunks(pages)
            if all(os.path.exists(raw_path(op, k)) for k in range(len(parts))):
                process(op, key, model, revalidate=True)


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Extract HAS economic evidence with the Claude API.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--sample", metavar="XLSX", help="the opinions of the hand-coded workbook")
    src.add_argument("--all", action="store_true", help="every HAS economic opinion in the workbook")
    ap.add_argument("--workbook", default=WORKBOOK)
    ap.add_argument("--ids", help="comma-separated appraisal IDs to restrict to")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true", help="download and count tokens; no API calls")
    ap.add_argument("--revalidate", action="store_true",
                    help="re-check saved output against the pages; no API calls")
    ap.add_argument("--force", action="store_true", help="redo opinions already extracted")
    ap.add_argument("--batch", choices=["submit", "collect"])
    ap.add_argument("--price-in", type=float, default=3.0, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, default=15.0, help="USD per million output tokens")
    args = ap.parse_args()

    opinions = opinions_from_gold(args.sample) if args.sample else opinions_from_workbook(args.workbook)
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",")}
        opinions = [o for o in opinions if o["appraisal_id"] in wanted]
    if args.limit:
        opinions = opinions[: args.limit]
    say(f"{len(opinions)} opinions")
    if args.dry_run:
        dry_run(opinions, args.price_in, args.price_out)
        return
    key = None if args.revalidate else api_key()
    if not key and not args.revalidate:
        raise SystemExit("No API key: set ANTHROPIC_API_KEY or put it in .streamlit/secrets.toml")
    if args.batch == "submit":
        batch_submit(opinions, key, args.model)
        return
    if args.batch == "collect":
        batch_collect(opinions, key, args.model)
    else:
        failures = []
        with cf.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            jobs = {pool.submit(process, op, key, args.model, args.force, args.revalidate): op
                    for op in opinions}
            for job in cf.as_completed(jobs):
                op = jobs[job]
                try:
                    job.result()
                except Exception as exc:
                    failures.append(op["appraisal_id"])
                    say(f"  {op['appraisal_id']}: FAILED {type(exc).__name__}: {exc}")
        if failures:
            say(f"\n{len(failures)} failed: {', '.join(failures)} — run the same command again "
                f"to retry them; finished opinions are kept.")
    data = assemble(opinions)
    n = sum(len(o["records"]) for o in data["opinions"])
    say(f"\n{len(data['opinions'])} opinions, {n:,} records -> {COMBINED} and {REVIEW}")


if __name__ == "__main__":
    main()
