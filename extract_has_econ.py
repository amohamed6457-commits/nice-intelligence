"""
Extract the economic evidence in HAS economic opinions with the Claude API.

Each opinion's PDF is downloaded from has-sante.fr, read page by page, and
sent to Claude in chunks of pages. Claude returns one JSON line per piece of
evidence, in the 14 record types of has_econ_schema.py (the sheets of the
hand-coded workbook). Every line carries the page it came from and the
French sentence it was read from; the script then checks that sentence and
each figure against the text of that page, and labels the record:

    Verified                            wording and every figure on the page
    Verified (page corrected)           found on another page of the opinion
    Verified (across pages)             the wording runs over a page break
    Verified (OCR)                      found in the OCR text of a scanned page
    Figures verified, wording not found
    Wording found, check figures
    Scanned page — checked visually     the page has no text layer (or OCR
                                        did not confirm it)
    Not found on page

Only opinions that pass every check below ship to the platform; the rest
stay on your computer, listed with the reason, for a look by hand:

    the CEESP's own words behind the summary are found on their page
    every base-case ICER is found on its page
    at least 85% of all figures are found on their page, at most 5% are not
    no part of the PDF that prints euro amounts came back empty
    no more than half of the pages are scans that could not be read

Scanned pages can be read with Tesseract OCR (French), so that what Claude
read from their images is checked too: add --ocr. It needs Tesseract on this
computer; the OCR text is kept in has_econ/ocr/ and read once.

Only HAS documents are sent: the script refuses any URL that is not on
has-sante.fr.

    python extract_has_econ.py --sample CE_extraction_check.xlsx --dry-run
    python extract_has_econ.py --sample CE_extraction_check.xlsx      # pilot, 30 opinions
    python score_has_econ.py CE_extraction_check.xlsx has_econ_extraction.json
    python extract_has_econ.py --all --dry-run                         # all 229: cost first
    python extract_has_econ.py --all --batch submit                    # half price, ~1 hour
    python extract_has_econ.py --all --batch collect                   # run again until done
    python extract_has_econ.py --all                                   # or straight through
    python extract_has_econ.py --all --revalidate                      # re-check, no API calls
    python extract_has_econ.py --all --revalidate --ocr                # and read scanned pages

The API key is read from ANTHROPIC_API_KEY, or from a local .streamlit/secrets.toml.
Outputs:
    has_econ_platform.json.gz the opinions that passed: commit this one
    has_econ_quality.xlsx     every opinion, passed or not, and why
    has_econ_extraction.json  every opinion, for the scorer (not committed)
    has_econ_extraction.xlsx  the same, one sheet per record type, to review
    has_econ_pdfs/, has_econ/ PDFs, raw output and per-opinion files (a rerun
                              resumes from them; not committed)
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

PIPELINE_VERSION = "2026-12-18a"
DEFAULT_MODEL = "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
BATCH_URL = "https://api.anthropic.com/v1/messages/batches"
WORKBOOK = "NICE_HAS_GBA_updated_2026-11-07.xlsx"
OUT_DIR = "has_econ"
PDF_DIR = "has_econ_pdfs"
COMBINED = "has_econ_extraction.json"
REVIEW = "has_econ_extraction.xlsx"
PLATFORM = "has_econ_platform.json.gz"
QUALITY = "has_econ_quality.xlsx"

# What an opinion needs to ship (change on the command line)
MIN_VERIFIED = 0.85             # share of figures found on their page
MAX_UNCONFIRMED = 0.05          # share of figures not found on their page
MAX_SCANNED = 0.5               # share of pages that are scans
MONEY_PER_PAGE = 3              # euro amounts that make a page one with figures

BATCH_MAX_REQUESTS = 400        # per batch (the API allows far more)
BATCH_MAX_BYTES = 100_000_000   # per batch (the API allows 256 MB)

PAGES_PER_CHUNK = 30
MAX_CHUNK_TOKENS = 90_000       # estimated input tokens per request
MAX_TOKENS = 32_000             # output tokens per request
TEXT_MIN_CHARS = 60             # fewer characters than this: a scanned page
RENDER_SCALE = 1.6              # ~115 dpi for scanned pages
OCR_SCALE = 300 / 72            # 300 dpi for OCR
OCR_DIR = os.path.join(OUT_DIR, "ocr")
OCR_MIN_CHARS = 20              # OCR text shorter than this: the page stays unread
CHARS_PER_TOKEN = 3.0           # French text, rough
IMAGE_TOKENS = 1_700            # one rendered page, rough
RECORDS_PER_PAGE = 0.65         # hand-coded workbook: 1,704 rows / 2,630 pages
TOKENS_PER_RECORD = 130

_print_lock = threading.Lock()
_pdf_lock = threading.Lock()     # PDFium may not be called from two threads at once


def say(*args):
    with _print_lock:
        print(*args, flush=True)


# ── setup ────────────────────────────────────────────────────────────────────

def api_key():
    """The key from the environment, or from a local secrets.toml: the
    project's, the one beside this script, or the user-wide one Streamlit
    also reads. Never printed. Streamlit Cloud's secrets live on Streamlit's
    servers and cannot be read from here."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key.strip()
    import tomllib
    here = os.path.dirname(os.path.abspath(__file__))
    places = [os.path.join(".streamlit", "secrets.toml"),
              os.path.join(here, ".streamlit", "secrets.toml"),
              os.path.join(os.path.expanduser("~"), ".streamlit", "secrets.toml")]
    for path in dict.fromkeys(os.path.abspath(p) for p in places):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as f:
                data = tomllib.loads(f.read().decode("utf-8-sig"))
        except Exception as exc:
            say(f"  could not read {path} ({type(exc).__name__}); skipped")
            continue
        key = data.get("ANTHROPIC_API_KEY") or (data.get("anthropic") or {}).get("api_key")
        if key:
            return str(key).strip()
    return None


NO_KEY = """No API key found on this computer.
The key in your Streamlit Cloud settings lives on Streamlit's servers, so this
script cannot see it. In PowerShell, in the window you run the script from:
    $env:ANTHROPIC_API_KEY = "paste-your-key-here"
then run the same command again. Or put the line
    ANTHROPIC_API_KEY = "paste-your-key-here"
in .streamlit\\secrets.toml in the repo folder (it is gitignored)."""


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


def file_date(url):
    """'2016-05-10' from a HAS file name such as orkambi_10052016_avis_efficience.pdf."""
    for m in re.finditer(r"(?<!\d)(\d{2})(\d{2})(20\d{2})(?!\d)", str(url or "").rsplit("/", 1)[-1]):
        try:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            continue
    return ""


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
                    "url": url, "opinion_date": file_date(url)})
    return out


_BOOKS = {}


def _sheet(path, name):
    """A workbook sheet, from the data_parquet copy beside the workbook when
    there is one (seconds instead of minutes), else from the workbook."""
    import pandas as pd
    fast = os.path.join(os.path.dirname(os.path.abspath(path)), "data_parquet", f"{name}.parquet")
    if os.path.exists(fast):
        try:
            return pd.read_parquet(fast)
        except Exception:
            pass
    if path not in _BOOKS:
        _BOOKS[path] = _excel(path)
    book = _BOOKS[path]
    return book.parse(name) if name in book.sheet_names else None


def opinions_from_workbook(path):
    """Every HAS economic opinion the platform indexes, one per appraisal.

    Where an appraisal has several CEESP documents (two indications, a
    re-assessment, a meeting transcript), the opinion dated nearest the
    record's decision is taken; transcripts, and budget-impact-only opinions
    (AIB) shared between indications, are passed over when there is another."""
    import pandas as pd
    recent = _sheet(path, "HAS_Recent")
    names, decided = {}, {}
    if recent is not None:
        for r in recent.itertuples():
            key = str(r.appraisal_id).strip()
            names[key] = str(getattr(r, "brand_name", "") or getattr(r, "drug_name", "") or "")
            decided[key] = pd.to_datetime(getattr(r, "decision_date", None), errors="coerce")
    docs = _sheet(path, "Appraisal_Documents")
    pages = _sheet(path, "HAS_Economic_Pages")
    counts = (pages.groupby(["appraisal_id", "source_url"]).size().to_dict()
              if pages is not None else {})
    candidates = {}
    if docs is not None and "Document_Type" in docs.columns:
        econ = docs[(docs["Institution"].astype(str) == "HAS")
                    & (docs["Document_Type"].astype(str) == "CEESP economic opinion")]
        for r in econ.itertuples():
            candidates.setdefault(str(r.Appraisal_ID).strip(), set()).add(str(r.Source_URL).strip())
    for (aid, url) in counts:
        candidates.setdefault(str(aid).strip(), set()).add(str(url).strip())

    out = []
    for aid, urls in candidates.items():
        when = decided.get(aid)

        def rank(url):
            dated = pd.to_datetime(file_date(url) or None, errors="coerce")
            gap = (abs((dated - when).days) if not pd.isna(dated) and when is not None
                   and not pd.isna(when) else 10_000)
            name = url.lower().rsplit("/", 1)[-1]
            return ("transcription" in name, bool(re.search(r"(^|_)aib(_|\.)", name)), gap,
                    -counts.get((aid, url), 0), url)

        url = sorted((u for u in urls if u.startswith("http")), key=rank)
        if url:
            out.append({"appraisal_id": aid, "medicine": names.get(aid, ""), "url": url[0],
                        "opinion_date": file_date(url[0])})
    return sorted(out, key=lambda o: o["appraisal_id"])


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
    with _pdf_lock:
        return _read_pages(pdfium, path)


def _read_pages(pdfium, path):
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
    with _pdf_lock:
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


def request_body(model, blocks, messages_after=None, max_tokens=MAX_TOKENS, temperature=True):
    messages = [{"role": "user", "content": blocks}] + (messages_after or [])
    body = {"model": model, "max_tokens": max_tokens,
            "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            "messages": messages}
    if temperature:
        body["temperature"] = 0
    return body


def _headers(key):
    return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}


_NO_TEMPERATURE = threading.Event()   # set once the model refuses `temperature`


def post(key, body, tries=6):
    import requests
    wait = 5
    if _NO_TEMPERATURE.is_set():
        body = {k: v for k, v in body.items() if k != "temperature"}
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
            _NO_TEMPERATURE.set()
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


# Characters an XML file, and so an Excel workbook, cannot hold: control
# characters that PDF text layers carry (form feeds, \x02 ...) and lone halves
# of surrogate pairs. They are replaced by a space.
_UNSAFE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def clean_text(value):
    return _UNSAFE.sub(" ", value) if isinstance(value, str) else value


_QUOTE_MARKS = str.maketrans({"\ufffe": "-", "\x02": "-", "\u00ad": None})


def clean(obj):
    """clean_text through a JSON-like structure."""
    if isinstance(obj, str):
        return clean_text(obj)
    if isinstance(obj, list):
        return [clean(x) for x in obj]
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    return obj


def coerce(raw, appraisal_id):
    spec = S.BY_TYPE[raw["type"]]
    rec = {"type": raw["type"], "appraisal_id": appraisal_id}
    try:
        rec["page"] = int(raw.get("page")) if raw.get("page") not in (None, "") else None
    except (TypeError, ValueError):
        rec["page"] = S.page_ref(raw.get("page"))[0]
    table = str(raw.get("table") or "").strip()
    rec["table"] = table if re.fullmatch(r"T\d+", table) else ""
    # PDFium marks a line-end hyphen with U+FFFE (older builds: \x02); when
    # Claude copies one, it is a printed hyphen. Soft hyphens are dropped.
    quote = str(raw.get("quote") or "").translate(_QUOTE_MARKS)
    rec["quote"] = clean_text(quote).strip()[:400]
    for name, _column, kind, values, _note in spec["fields"]:
        value = raw.get(name)
        if kind in ("eur", "number"):
            rec[name] = S.to_number(value)
        elif kind == "enum":
            text = clean_text(str(value or "")).strip()
            canon = {S.fold(v): v for v in values}
            rec[name] = canon.get(S.fold(text), text or None)
        else:
            text = clean_text(str(value or "")).strip()
            rec[name] = text or None
    return rec


# ── checking against the page ────────────────────────────────────────────────
#
# PDFium's text needs care before a quote can be found in it:
#   - a hyphen at the end of a line comes back as U+FFFE, with the two lines
#     joined: "indési\ufffferables", "coût\uffferésultat"; some PDFs carry
#     soft hyphens (U+00AD) instead, and OCR keeps "-" and a line break
#   - thousands are separated by any of several spaces (U+00A0, U+202F, U+2009…)
#   - the cells of a table row are separated by single spaces, so a row is one
#     run of numbers: "KRd 3,17 280 499 0,46 132 186 287 035"
#   - footnote calls stick to words: "QALY1"
# Quotes and pages are compared in a normalised form: accents and case folded,
# hyphenated words joined (and, as a second form, split), every other mark a
# gap, and digit groups run together. The first version of these checks is
# kept, and anything it confirmed stays confirmed.

GREEN = {"Verified", "Verified (page corrected)", "Verified (across pages)", "Verified (OCR)"}
YELLOW = {"Figures verified, wording not found", "Scanned page — checked visually"}
ORANGE = {"Wording found, check figures", "Not found on page"}

_LINE_HYPHEN = re.compile("[\ufffe\u00ad\x02]\\s*")
_IN_WORD_HYPHEN = re.compile("(?<=[a-z])(?:[-\u2010\u2011]\\s*\\n\\s*|[-\u2010\u2011]+)(?=[a-z])")
_PUA_LIGATURES = str.maketrans({"\uf001": "fi", "\uf002": "fl"})
_LETTERS = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})
_RUN = re.compile(r"\d+(?: \d+)*|[a-z][a-z0-9]*")
_ELLIPSIS = re.compile(r"…|\.\.\.+|\[\s*(?:…|\.\.\.)?\s*\]|\(\s*(?:…|\.\.\.)\s*\)")
MAX_GROUPS = 12          # digit groups looked at together in one run of numbers


def _norm(text):
    """The first version's normalisation (kept for its checks)."""
    text = S.fold(text)
    text = re.sub(r"-\s*\n\s*", "", text)
    text = text.replace("’", "'").replace("«", '"').replace("»", '"')
    return re.sub(r"\s+", " ", text).strip()


def _folded(text):
    return S.fold(str(text or "").translate(_PUA_LIGATURES)).translate(_LETTERS)


def _gaps(text, merge):
    """Letters and digits only, one space between, digit groups joined if merge."""
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return re.sub(r"(?<=\d) (?=\d)", "", text) if merge else text


def _page_forms(text):
    """(forms for substring search, tokens) of a page. Form A joins hyphenated
    words (indésirables, coûtefficacité); form C splits them."""
    folded = _folded(text)
    a = _IN_WORD_HYPHEN.sub("", _LINE_HYPHEN.sub("", folded))
    c = _LINE_HYPHEN.sub(" ", folded)
    forms, tokens = [], set()
    for variant in (a, c):
        forms.append(_gaps(variant, True))
        tokens |= _tokens(_gaps(variant, False))
    return forms, tokens


def _tokens(unmerged):
    """Words, words without a footnote call, and every run of up to MAX_GROUPS
    neighbouring digit groups written together."""
    out = set()
    for m in _RUN.finditer(unmerged):
        s = m.group(0)
        if s[0].isdigit():
            groups = s.split(" ")
            for i in range(len(groups)):
                acc = ""
                for j in range(i, min(len(groups), i + MAX_GROUPS)):
                    acc += groups[j]
                    out.add(acc)
        else:
            out.add(s)
            call = re.fullmatch(r"([a-z]{2,})\d{1,2}", s)
            if call:
                out.add(call.group(1))
    return out


def _quote_form(text):
    """(merged, unmerged) form of a quote or a piece of one."""
    folded = _IN_WORD_HYPHEN.sub("", _LINE_HYPHEN.sub("", _folded(text)))
    return _gaps(folded, True), _gaps(folded, False)


def _fragments(quote):
    """The checkable pieces of a quote, split at its ellipses: at least eight
    characters, or a number of four digits or more."""
    out = []
    for part in _ELLIPSIS.split(_folded(quote)):
        merged, unmerged = _quote_form(part)
        if len(merged) >= 8 or re.search(r"\d{4}", merged):
            out.append((merged, unmerged))
    return out


def _terms(unmerged):
    """What the word-overlap test counts in a quote: words of three letters or
    more, and numbers of two digits or more (a run of groups written together)."""
    out = []
    for m in _RUN.finditer(unmerged):
        s = m.group(0)
        if s[0].isdigit():
            s = s.replace(" ", "")
            if len(s) >= 2:
                out.append(s)
        elif len(s) >= 3:
            out.append(s)
    return out


def _quote_v1(quote, page):
    """The first version's quote check."""
    if "norm" not in page:
        return None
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


def quote_on_page(quote, page, strict=False):
    """True if the quote is on the page, False if not, None if it is too short
    to tell. strict: only an exact (normalised) match counts."""
    if "forms" not in page:
        return _quote_v1(quote, page)
    frags = _fragments(quote)
    new = None
    if frags:
        new = True
        for merged, unmerged in frags:
            if any(merged in f for f in page["forms"]):
                continue
            terms = [] if strict else _terms(unmerged)
            if not terms or sum(t in page["tokens"] for t in terms) / len(terms) < 0.85:
                # a piece kept only for its number ("57 558€") is too short to
                # count against the quote
                new = None if len(merged) < 8 and len(frags) == 1 else False
                break
    if strict:
        return new
    old = _quote_v1(quote, page)
    if True in (new, old):
        return True
    return False if False in (new, old) else None


def _quote_across(quote, a, b):
    """True if the quote runs from page a into page b: each piece is on one of
    them, or starts on a and ends on b."""
    frags = _fragments(quote)
    if not frags:
        return None
    for merged, _unmerged in frags:
        if any(merged in f for f in a["forms"] + b["forms"]):
            continue
        words = merged.split(" ")
        if not any(len(" ".join(words[:k])) >= 6 and len(" ".join(words[k:])) >= 6
                   and any(" ".join(words[:k]) in f for f in a["forms"])
                   and any(" ".join(words[k:]) in f for f in b["forms"])
                   for k in range(1, len(words))):
            return False
    return True


_NUM = re.compile(r"-?\d{1,3}(?:[ .]\d{3})+(?:,\d+)?|-?\d+(?:[.,]\d+)?")


def _page_values_v1(text):
    out = set()
    clean = str(text or "").replace("\u00a0", " ").replace("\u202f", " ")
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


def page_values(text):
    """Every number printed on a page, read the French way (and, for a
    point, both ways), plus each digit group on its own. (As before: the
    G-BA pipeline uses it.)"""
    return _page_values_v1(text)


def _page_values_all(text):
    """page_values, and again with every kind of space read as a space."""
    text = str(text or "")
    return _page_values_v1(text) | _page_values_v1(re.sub(r"\s+", " ", text))


def _one_number(token):
    """The values one printed token can stand for: '3,17', '1.666.589', '12.5'."""
    out = set()
    try:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):
            out.add(float(token.replace(".", "").replace(",", ".")))
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", token):
            out.add(float(token.replace(",", "")))
        if re.fullmatch(r"\d+(?:[.,]\d+)?", token):
            out.add(float(token.replace(",", ".")))
    except ValueError:
        pass
    return out


def page_numbers(text):
    """Every number a run of digit groups can print. A table row is one run
    ("109 449 0 2 216 5 790 32 468 149 923"), so each stretch of groups that
    reads as a number with spaces between thousands is a candidate: 32 468 and
    149 923 as well as 109 449."""
    out = set()
    flat = re.sub(r"\s+", " ", str(text or ""))
    for run in re.finditer(r"\d+(?:[.,]\d+)*(?: \d+(?:[.,]\d+)*)*", flat):
        toks = run.group(0).split(" ")
        for i, tok in enumerate(toks):
            out |= _one_number(tok)
            if not re.fullmatch(r"\d{1,3}", tok):
                continue
            acc = tok
            for nxt in toks[i + 1: i + MAX_GROUPS]:
                m = re.fullmatch(r"(\d{3})(?:,(\d+))?", nxt)
                if not m:
                    break
                acc += m.group(1)
                out.add(float(acc + ("." + m.group(2) if m.group(2) else "")))
                if m.group(2):
                    break
    return out


def _sorted(values):
    return values if isinstance(values, list) else sorted(abs(float(v)) for v in values)


def _near(sorted_values, x, tol, nonzero):
    import bisect
    low = max(x - tol, 1e-9) if nonzero else x - tol     # a figure never matches a printed 0
    i = bisect.bisect_left(sorted_values, low)
    return i < len(sorted_values) and sorted_values[i] <= x + tol


def value_on_page(value, values):
    """The first version's figure check, kept unchanged for the G-BA pipeline
    (which imports it). It lets any figure under 6,000 match a printed 0;
    the HAS checks use figure_on_page instead."""
    v = abs(float(value))
    for candidate in (v, v / 1e3, v / 1e6, v * 100):
        tol = max(0.006, 0.0006 * candidate)
        if any(abs(candidate - abs(p)) <= tol for p in values):
            return True
    return False


def figure_on_page(value, values, exact=(), tight=False):
    """Is the figure printed on the page, as it is, in thousands or millions
    (k€, M€, Md€), or as a percentage? values: the page's numbers
    (page_values), matched with a small tolerance; exact: page_numbers,
    matched closely. tight: match everything closely (to look for a record
    across a whole opinion). A figure that is not zero never matches a printed
    0, and a figure read in thousands or millions gets no absolute leeway:
    with it, any figure under 6,000 matched the 0 of "45 000"."""
    v = abs(float(value))
    loose, close = _sorted(values), _sorted(exact)
    for candidate, scaled in ((v, False), (v / 1e3, True), (v / 1e6, True), (v / 1e9, True),
                              (v * 100, False)):
        floor = 0.0 if scaled else 0.006
        near = max(floor, 0.00001 * candidate)
        if _near(loose, candidate, near if tight else max(floor, 0.0006 * candidate), v != 0):
            return True
        if close and _near(close, candidate, near, v != 0):
            return True
    return False


def _page_info(text, scanned, ocr=False):
    forms, tokens = _page_forms(text)
    norm = _norm(text)
    return {"scanned": scanned, "ocr": ocr, "norm": norm,
            "words": set(re.findall(r"[a-z0-9]+", norm)),
            "forms": forms, "tokens": tokens,
            "values": sorted(abs(v) for v in _page_values_all(text)),
            "exact": sorted(abs(v) for v in page_numbers(text))}


def ocr_usable(p):
    """A scanned page whose OCR text can be checked against."""
    return bool(p.get("scanned")) and len(re.sub(r"\s+", "", p.get("ocr_text") or "")) >= OCR_MIN_CHARS


def page_text(p):
    """What a page can be checked against: its text layer, or its OCR text."""
    return (p.get("ocr_text") or "") if p.get("scanned") else p.get("text", "")


def prepare(pages):
    return {p["page"]: _page_info(page_text(p), p["scanned"], ocr_usable(p)) for p in pages}


def _usable(info):
    return info is not None and (not info["scanned"] or info.get("ocr"))


def _joined(a, b):
    import heapq
    return {"scanned": False, "ocr": a.get("ocr") or b.get("ocr"),
            "norm": a["norm"] + " " + b["norm"], "words": a["words"] | b["words"],
            "forms": [x + " " + y for x, y in zip(a["forms"], b["forms"])],
            "tokens": a["tokens"] | b["tokens"],
            "values": list(heapq.merge(a["values"], b["values"])),
            "exact": list(heapq.merge(a["exact"], b["exact"]))}


def _significant(value):
    digits = f"{abs(float(value)):.6f}".replace(".", "").strip("0")
    return len(digits)


def _distinctive(figures):
    """Figures specific enough to find a record by them alone: two or more of
    four significant digits or more, or a single figure of five or more."""
    sig = sorted((_significant(v) for v in figures), reverse=True)
    if len(sig) == 1:
        return sig[0] >= 5
    return len(sig) >= 2 and sig[1] >= 4


def _figures_on(info, figures, tight=False):
    return sum(figure_on_page(v, info["values"], info.get("exact", ()), tight) for v in figures)


def _verified(infos, label):
    return "Verified (OCR)" if any(i.get("ocr") for i in infos) else label


def _locate(rec, book, figures):
    """Another page of the opinion that holds the record: every figure, closely
    matched, and the wording word for word (or, where the wording is not
    word for word or there is none, figures specific enough on their own;
    without figures, at least 25 characters of wording word for word). The
    nearest such page to the one cited."""
    page = rec.get("page")
    quote = rec.get("quote")
    if not figures and len(_quote_form(quote)[0]) < 25:
        return None
    strong = _distinctive(figures)
    best = None
    for p, info in book.items():
        if p == page or not _usable(info):
            continue
        if figures:
            if _figures_on(info, figures, tight=True) < len(figures):
                continue
            if quote_on_page(quote, info, strict=True) is not True:
                if not strong or quote_on_page(quote, info) is False:
                    continue
        elif quote_on_page(quote, info, strict=True) is not True:
            continue
        distance = abs(p - page) if isinstance(page, int) else p
        if best is None or distance < best[0]:
            best = (distance, p)
    return best[1] if best else None


def check(rec, book):
    """Label one record by what its page supports. May correct the page."""
    page = rec.get("page")
    info = book.get(page) if isinstance(page, int) else None
    figures = [rec[f] for f in S.numeric_fields(rec["type"]) if rec.get(f) is not None]
    quote, found = None, 0
    if _usable(info):
        quote = quote_on_page(rec.get("quote"), info)
        found = _figures_on(info, figures)
        if quote is not False and found == len(figures) and (quote or figures):
            return _verified([info], "Verified")
    if isinstance(page, int):
        for alt in (page - 1, page + 1):
            other = book.get(alt)
            if _usable(other) and quote_on_page(rec.get("quote"), other) \
                    and _figures_on(other, figures) == len(figures):
                rec["page"] = alt
                return _verified([other], "Verified (page corrected)")
        if _usable(info):
            for first, second in ((page, page + 1), (page - 1, page)):
                a, b = book.get(first), book.get(second)
                if _usable(a) and _usable(b) and _quote_across(rec.get("quote"), a, b) \
                        and _figures_on(_joined(a, b), figures) == len(figures):
                    return _verified([a, b], "Verified (across pages)")
    where = _locate(rec, book, figures)
    if where is not None:
        rec["page"] = where
        return _verified([book[where]], "Verified (page corrected)")
    if info is None:
        return "Not found on page"
    if info["scanned"] and not info.get("ocr"):
        return "Scanned page — checked visually"
    if figures and found == len(figures):
        return "Figures verified, wording not found"
    if info.get("ocr"):
        return "Scanned page — checked visually"      # OCR could not confirm it
    if quote and found < len(figures):
        return "Wording found, check figures"
    return "Not found on page"


def check_opinion(rec, book):
    """The opinion summary has judgments, not figures: its quote (the
    CEESP's own words on the reservation, the price, the model) is looked
    for on the cited page, the pages either side, across a page break, and
    then word for word anywhere in the opinion."""
    page = rec.get("page")
    info = book.get(page) if isinstance(page, int) else None
    quote = rec.get("quote")
    if _usable(info) and quote_on_page(quote, info):
        return _verified([info], "Verified")
    if isinstance(page, int):
        for alt in (page - 1, page + 1):
            other = book.get(alt)
            if _usable(other) and quote_on_page(quote, other):
                rec["page"] = alt
                return _verified([other], "Verified (page corrected)")
        if _usable(info):
            for first, second in ((page, page + 1), (page - 1, page)):
                a, b = book.get(first), book.get(second)
                if _usable(a) and _usable(b) and _quote_across(quote, a, b):
                    return _verified([a, b], "Verified (across pages)")
    where = _locate(rec, book, [])
    if where is not None:
        rec["page"] = where
        return _verified([book[where]], "Verified (page corrected)")
    if info is None:
        return "Not found on page"
    if info["scanned"]:
        return "Scanned page — checked visually"
    return "Not found on page"


# ── OCR of scanned pages (optional) ──────────────────────────────────────────

def ocr_path(opinion):
    return os.path.join(OCR_DIR, f"{safe_id(opinion['appraisal_id'])}.json")


def _load_ocr(opinion):
    try:
        with open(ocr_path(opinion), encoding="utf-8") as f:
            return {int(k): str(v) for k, v in (json.load(f).get("pages") or {}).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def attach_ocr(opinion, pages):
    """Put the saved OCR text on the scanned pages that have it."""
    done = _load_ocr(opinion)
    for p in pages:
        if p["scanned"] and p["page"] in done:
            p["ocr_text"] = done[p["page"]]
    return pages


OCR_HELP = """To read scanned pages, install Tesseract with French, then run again:
    winget install --id UB-Mannheim.TesseractOCR -e
    mkdir tessdata
    Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/fra.traineddata -OutFile tessdata\\fra.traineddata
(the French data can also go in Tesseract's own tessdata folder, or set TESSERACT to tesseract.exe's path)"""


def tesseract():
    """(command, None) for Tesseract with French data, or (None, why not)."""
    import shutil
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    found = [os.environ.get("TESSERACT"), shutil.which("tesseract"),
             r"C:\Program Files\Tesseract-OCR\tesseract.exe",
             r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe")]
    exe = next((c for c in found if c and os.path.isfile(c)), None)
    if not exe:
        return None, "Tesseract is not installed on this computer"
    cmd = [exe]
    for folder in (os.path.join(here, "tessdata"), os.path.join(os.getcwd(), "tessdata")):
        if os.path.isfile(os.path.join(folder, "fra.traineddata")):
            cmd += ["--tessdata-dir", folder]
            break
    try:
        out = subprocess.run(cmd + ["--list-langs"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"Tesseract would not start ({type(exc).__name__}: {exc})"
    langs = (out.stdout + out.stderr).decode("utf-8", "replace").split()
    if "fra" not in langs:
        return None, "Tesseract has no French data (fra.traineddata)"
    return cmd, None


def _page_png(pdf_path, page_number, scale=OCR_SCALE):
    import pypdfium2 as pdfium
    with _pdf_lock:
        pdf = pdfium.PdfDocument(pdf_path)
        try:
            page = pdf[page_number - 1]
            image = page.render(scale=scale).to_pil().convert("L")
            page.close()
        finally:
            pdf.close()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _ocr_page(cmd, pdf_path, page_number):
    import subprocess
    import tempfile
    png = _page_png(pdf_path, page_number)
    env = dict(os.environ, OMP_THREAD_LIMIT="1")     # one core per page; pages run side by side
    fd, image = tempfile.mkstemp(suffix=".png", prefix="has_ocr_")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(png)
        out = subprocess.run(cmd + [image, "stdout", "-l", "fra", "--psm", "3"],
                             capture_output=True, timeout=600, env=env)
    finally:
        try:
            os.remove(image)
        except OSError:
            pass
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip()[-300:])
    return out.stdout.decode("utf-8", "replace")


def run_ocr(opinions, workers=None):
    """Read every scanned page of the opinions extracted so far, once; the
    text is kept in has_econ/ocr/. Returns how many pages were read."""
    cmd, why = tesseract()
    if not cmd:
        say(f"\nScanned pages not read: {why}.\n{OCR_HELP}\n")
        return 0
    jobs, saved = [], {}
    for op in opinions:
        if not os.path.exists(raw_path(op, 0)):
            continue
        try:
            pdf, pages = load_document(op)
        except Exception as exc:
            say(f"  {op['appraisal_id']}: no PDF for OCR ({type(exc).__name__})")
            continue
        done = _load_ocr(op)
        saved[op["appraisal_id"]] = (op, done)
        jobs += [(op, pdf, p["page"]) for p in pages if p["scanned"] and p["page"] not in done]
    if not jobs:
        say("OCR: every scanned page has been read already")
        return 0
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    say(f"OCR: reading {len(jobs)} scanned pages in {len({j[0]['appraisal_id'] for j in jobs})} "
        f"opinions ({workers} at a time; a few seconds a page)…")
    os.makedirs(OCR_DIR, exist_ok=True)
    read = failed = 0
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_ocr_page, cmd, pdf, page): (op, page) for op, pdf, page in jobs}
        for n, fut in enumerate(cf.as_completed(futures), 1):
            op, page = futures[fut]
            try:
                text = fut.result()
            except Exception as exc:
                failed += 1
                if failed <= 3:
                    say(f"  {op['appraisal_id']} p. {page}: OCR failed ({str(exc)[:150]})")
                continue
            read += 1
            _op, done = saved[op["appraisal_id"]]
            done[page] = text
            with open(ocr_path(op), "w", encoding="utf-8") as f:
                json.dump({"pages": {str(k): v for k, v in sorted(done.items())}}, f, ensure_ascii=False)
            if n % 50 == 0:
                say(f"  {n} of {len(jobs)} pages read")
    say(f"OCR: {read} pages read" + (f", {failed} failed" if failed else ""))
    return read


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
    """The PDF's path and its pages, with the OCR text of any scanned page
    read before (run_ocr)."""
    pdf = fetch_pdf(opinion["url"], os.path.join(PDF_DIR, safe_id(opinion["appraisal_id"]) + ".pdf"))
    pages = attach_ocr(opinion, read_pages(pdf))
    return pdf, pages


_MONEY = re.compile(r"\d[\d   .,]*\s?(?:€|euros?\b|[kKmM]\s?€)|€\s?\d")


def quality(records, pages, texts):
    """What the shipping check reads, for one opinion."""
    recs = [r for r in records if r["type"] != "opinion"]
    head = next((r for r in records if r["type"] == "opinion"), None)
    n = len(recs)
    icers = [r for r in recs if r["type"] == "icer"]
    cited = {r["page"] for r in recs if isinstance(r.get("page"), int)}
    readable = [p for p in pages if not p["scanned"] or ocr_usable(p)]
    money = [p["page"] for p in readable if len(_MONEY.findall(page_text(p))) >= MONEY_PER_PAGE]
    covered = [p for p in money if {p - 1, p, p + 1} & cited]
    empty = []
    for k, (a, b) in enumerate(chunks(pages)):
        text = texts[k] if k < len(texts) else None
        if text is None:
            continue
        got = [r for r in parse_lines(text)[0] if r.get("type") != "opinion"]
        first, last = pages[a]["page"], pages[b - 1]["page"]
        if not got and sum(first <= p <= last for p in money) >= 2:
            empty.append(f"{first}–{last}")
    return {"records": n,
            "verified": round(sum(r["check"] in GREEN for r in recs) / n, 3) if n else 0.0,
            "located": round(sum(r["check"] in YELLOW for r in recs) / n, 3) if n else 0.0,
            "unconfirmed": round(sum(r["check"] in ORANGE for r in recs) / n, 3) if n else 0.0,
            "summary": head["check"] if head else "Missing",
            "icer_interpretable": str((head or {}).get("icer_interpretable") or ""),
            "icers": len(icers), "icers_verified": sum(r["check"] in GREEN for r in icers),
            "pages": len(pages), "scanned": sum(p["scanned"] and not ocr_usable(p) for p in pages),
            "ocr_pages": sum(ocr_usable(p) for p in pages),
            "money_pages": len(money), "money_pages_covered": len(covered),
            "parts": len(texts), "parts_missing": sum(t is None for t in texts),
            "empty_parts": empty}


def ready(q, limits):
    """(ships?, reasons it does not), from quality()."""
    why = []
    if q.get("parts_missing"):
        why.append("part of the output is missing: run again")
    if not q.get("records"):
        why.append("no figures extracted")
    if q.get("summary") == "Missing":
        why.append("no opinion summary")
    elif q.get("summary") not in GREEN:
        why.append("the CEESP's words behind the summary were not found on their page")
    if not q.get("icers") and q.get("icer_interpretable") != "No":
        why.append("no base-case ICER found")
    elif q.get("icers_verified", 0) < q.get("icers", 0):
        why.append(f"{q['icers'] - q['icers_verified']} base-case ICER(s) not found on their page")
    if q.get("records") and q.get("verified", 0) < limits["min_verified"]:
        why.append(f"{q['verified']:.0%} of figures found on their page "
                   f"(needs {limits['min_verified']:.0%})")
    if q.get("unconfirmed", 0) > limits["max_unconfirmed"]:
        why.append(f"{q['unconfirmed']:.0%} of figures not found on their page "
                   f"(allowed {limits['max_unconfirmed']:.0%})")
    if q.get("empty_parts"):
        why.append("pages " + ", ".join(q["empty_parts"]) + " print euro amounts but gave no figures")
    if q.get("pages") and q.get("scanned", 0) / q["pages"] > limits["max_scanned"]:
        why.append(f"{q['scanned']} of {q['pages']} pages are scans"
                   + (" that OCR could not read" if q.get("ocr_pages") else ""))
    return not why, why


REASONS = (("of figures found on their page", "too few figures found on their page"),
           ("of figures not found", "too many figures not found on their page"),
           ("ICER(s) not found", "a base-case ICER not found on its page"),
           ("no base-case ICER", "no base-case ICER extracted"),
           ("summary", "the summary's wording not found"),
           ("print euro amounts", "part of the PDF gave no figures"),
           ("are scans", "mostly scanned pages"),
           ("missing", "output missing: run again"),
           ("no figures extracted", "no figures extracted"))


def reason_label(text):
    return next((label for key, label in REASONS if key in text), text)


def finish(opinion, pages, raw_texts, usage, model, extracted=None):
    """raw_texts: Claude's output for each part of the PDF, None where missing."""
    records, bad = [], 0
    for text in raw_texts:
        if text is None:
            continue
        got, nbad = parse_lines(text)
        bad += nbad
        records.extend(coerce(r, opinion["appraisal_id"]) for r in got)
    book = prepare(pages)
    for rec in records:
        rec["check"] = check(rec, book) if rec["type"] != "opinion" else check_opinion(rec, book)
    records = dedupe(records)
    result = {"appraisal_id": opinion["appraisal_id"], "medicine": opinion.get("medicine", ""),
              "url": opinion["url"], "opinion_date": opinion.get("opinion_date") or file_date(opinion["url"]),
              "pages": len(pages), "scanned_pages": [p["page"] for p in pages if p["scanned"]],
              "ocr_pages": [p["page"] for p in pages if ocr_usable(p)],
              "model": model, "pipeline_version": PIPELINE_VERSION,
              "extracted": extracted or dt.datetime.now().isoformat(timespec="seconds"),
              "usage": usage, "unreadable_lines": bad,
              "quality": quality(records, pages, raw_texts), "records": records}
    os.makedirs(os.path.dirname(opinion_path(opinion)), exist_ok=True)
    with open(opinion_path(opinion), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return result


def complete(opinion):
    """Extracted, with every part of the PDF in."""
    path = opinion_path(opinion)
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            return not (json.load(f).get("quality") or {}).get("parts_missing")
    except (OSError, ValueError):
        return False


def process(opinion, key, model, force=False, revalidate=False, quiet=False):
    aid = opinion["appraisal_id"]
    if complete(opinion) and not (force or revalidate):
        say(f"  {aid}: already done")
        return None
    if revalidate and not os.path.exists(raw_path(opinion, 0)):
        return None          # never extracted: nothing to re-check
    usage, extracted = {"input_tokens": 0, "output_tokens": 0}, None
    if revalidate and os.path.exists(opinion_path(opinion)):
        try:   # a re-check keeps the original run's model, date and token count
            with open(opinion_path(opinion), encoding="utf-8") as f:
                old = json.load(f)
            model, extracted = old.get("model") or model, old.get("extracted")
            usage = old.get("usage") or usage
        except (OSError, ValueError):
            pass
    pdf, pages = load_document(opinion)
    parts = chunks(pages)
    texts = []
    for k, (a, b) in enumerate(parts):
        path = raw_path(opinion, k)
        if os.path.exists(path) and not force:
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
            continue
        if revalidate:
            say(f"  {aid}: part {k + 1} has no saved output; skipped")
            texts.append(None)
            continue
        blocks = _user_blocks(opinion, pages[a:b], k, len(parts), pdf)
        text, use = run_chunk(key, model, blocks)
        for u in ("input_tokens", "output_tokens"):
            usage[u] = usage.get(u, 0) + use[u]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        texts.append(text)
    result = finish(opinion, pages, texts, usage, model, extracted)
    if not quiet:
        q = result["quality"]
        say(f"  {aid}: {q['records']} figures, {q['verified']:.0%} found on their page"
            + ("" if revalidate else
               f", {usage['input_tokens']:,} in / {usage['output_tokens']:,} out tokens"))
    return result


def refresh_stale(opinions, model):
    """Re-check opinions finished by an older version of this script (the
    pilot), so the shipping check can read them. No API calls."""
    stale = []
    for op in opinions:
        path = opinion_path(op)
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            continue
        if "quality" not in old or str(old.get("pipeline_version", "")) < PIPELINE_VERSION:
            stale.append(op)
    if stale:
        say(f"  re-checking {len(stale)} opinion(s) from an earlier run against their pages…")
    for op in stale:
        try:
            process(op, None, model, revalidate=True, quiet=True)
        except Exception as exc:
            say(f"  {op['appraisal_id']}: could not re-check ({type(exc).__name__}: {exc})")


# ── all opinions ─────────────────────────────────────────────────────────────

def _shipped_before():
    """The opinions in the platform file as it stands, or None."""
    import gzip
    try:
        with gzip.open(PLATFORM, "rt", encoding="utf-8") as f:
            return {o["appraisal_id"] for o in json.load(f).get("opinions", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _hand_coded():
    try:
        with open("has_econ_handcoded.json", encoding="utf-8") as f:
            return {str(o.get("appraisal_id")) for o in json.load(f).get("opinions", [])}
    except (OSError, ValueError):
        return set()


def assemble(opinions, limits):
    import gzip
    from collections import Counter
    done = []
    for op in opinions:
        path = opinion_path(op)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                done.append(clean(json.load(f)))
    data = {"pipeline_version": PIPELINE_VERSION,
            "generated": dt.datetime.now().isoformat(timespec="seconds"),
            "opinions": done}
    with open(COMBINED, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    before = _shipped_before()
    shipped, rows, reasons, held = [], [], Counter(), []
    hand = _hand_coded()
    for res in done:
        q = res.get("quality")
        ok, why = ready(q, limits) if q else (False, ["checked by an older version: run with --revalidate"])
        if ok:
            shipped.append(res)
        else:
            held.append(res)
        for w in why:
            reasons[reason_label(w)] += 1
        q = q or {}
        rows.append({"Appraisal ID": res["appraisal_id"], "Medicine": res.get("medicine", ""),
                     "Opinion date": res.get("opinion_date", ""),
                     "Ships": "Yes" if ok else "No",
                     "Why not": "; ".join(why),
                     "Figures": q.get("records"), "Found on page": q.get("verified"),
                     "Figures on page, wording not": q.get("located"),
                     "Not found": q.get("unconfirmed"),
                     "Summary check": q.get("summary"),
                     "Base-case ICERs found / total": f"{q.get('icers_verified', 0)} / {q.get('icers', 0)}",
                     "Pages": q.get("pages"), "Scanned pages": q.get("scanned"),
                     "Scanned pages read by OCR": q.get("ocr_pages", 0),
                     "Pages with euro amounts": q.get("money_pages"),
                     "of which with figures": q.get("money_pages_covered"),
                     "Coded by hand": "Yes" if res["appraisal_id"] in hand else "",
                     "PDF": res.get("url")})
    with gzip.open(PLATFORM, "wt", encoding="utf-8") as f:
        json.dump({"pipeline_version": PIPELINE_VERSION,
                   "generated": dt.datetime.now().isoformat(timespec="seconds"),
                   "limits": limits, "opinions": shipped}, f, ensure_ascii=False)
    # The workbooks are for reading; the platform file above is what ships,
    # so nothing that goes wrong with Excel may stop it.
    for name, write in ((QUALITY, lambda: write_quality(rows, limits, held)),
                        (REVIEW, lambda: write_review(done))):
        try:
            write()
        except PermissionError:
            say(f"  {name} is open in Excel: close it and run again to refresh it")
        except Exception as exc:
            say(f"  {name} could not be written ({type(exc).__name__}: {str(exc)[:150]})")
    n_hand = len({r["appraisal_id"] for r in shipped} & hand)
    labels = Counter(r.get("check") for res in done for r in res.get("records", []))
    say("\nChecks: " + "; ".join(f"{k} {n:,}" for k, n in labels.most_common()))
    if before is not None:
        now = {r["appraisal_id"] for r in shipped}
        say(f"Before this run: {len(before)} passed. Now: {len(now)} "
            f"({len(now - before)} added, {len(before - now)} dropped"
            + (": " + ", ".join(sorted(before - now)[:10]) if before - now else "") + ")")
    say(f"\n{len(shipped)} of {len(done)} opinions pass every check -> {PLATFORM} (commit this file)"
        + (f"; {n_hand} of them are also coded by hand, and the platform shows your coding "
           "for those" if n_hand else ""))
    if len(done) > len(shipped):
        say(f"{len(done) - len(shipped)} held back. Most common reasons: "
            + "; ".join(f"{w} ({k})" for w, k in reasons.most_common(4))
            + f". Each opinion's reasons are in {QUALITY}.")
    return data


def write_quality(rows, limits, held=()):
    import pandas as pd
    frame = pd.DataFrame(rows)
    if len(frame):
        frame = frame.sort_values(["Ships", "Appraisal ID"], ascending=[False, True])
    with pd.ExcelWriter(QUALITY, engine="openpyxl") as xw:
        frame.to_excel(xw, sheet_name="Opinions", index=False)
        sheet = xw.sheets["Opinions"]
        sheet.freeze_panes = "C2"
        from openpyxl.utils import get_column_letter
        letter = {name: get_column_letter(i + 1) for i, name in enumerate(frame.columns)}
        for name in ("Found on page", "Figures on page, wording not", "Not found"):
            if name in letter:
                for cell in sheet[letter[name]][1:]:
                    cell.number_format = "0%"
        widths = {"Appraisal ID": 16, "Medicine": 30, "Opinion date": 12, "Ships": 7, "Why not": 60,
                  "Summary check": 26, "Base-case ICERs found / total": 14, "PDF": 60}
        for name, width in widths.items():
            if name in letter:
                sheet.column_dimensions[letter[name]].width = width
        notes = pd.DataFrame({"Check": [
            "The CEESP's words behind the opinion summary are found on their page",
            "Every base-case ICER is found on its page (unless the CEESP judged it not interpretable)",
            f"At least {limits['min_verified']:.0%} of figures are found on their page",
            f"At most {limits['max_unconfirmed']:.0%} of figures are not found on their page",
            "No part of the PDF that prints euro amounts came back without figures",
            f"No more than {limits['max_scanned']:.0%} of pages are scans that could not be read "
            "(with --ocr, a scanned page read by OCR is checked like any other)"]})
        notes.to_excel(xw, sheet_name="What ships", index=False)
        xw.sheets["What ships"].column_dimensions["A"].width = 95
        # The records that hold an opinion back, to look at (or to send back
        # to Claude): every one not confirmed on its page.
        unconfirmed = []
        for res in held:
            for r in res.get("records", []):
                if r.get("check") in GREEN:
                    continue
                figures = {f: r.get(f) for f in S.numeric_fields(r["type"]) if r.get(f) is not None}
                unconfirmed.append({"Appraisal ID": res["appraisal_id"], "Type": r["type"],
                                    "Page": r.get("page"), "Check": r.get("check"),
                                    "Figures": "; ".join(f"{k} {v:g}" for k, v in figures.items()),
                                    "Quote": r.get("quote"), "PDF": res.get("url")})
        if unconfirmed:
            sheet_name = "Held back - unconfirmed"
            pd.DataFrame(unconfirmed).to_excel(xw, sheet_name=sheet_name, index=False)
            ws = xw.sheets[sheet_name]
            ws.freeze_panes = "A2"
            for col, width in {"A": 16, "B": 15, "C": 6, "D": 32, "E": 40, "F": 90}.items():
                ws.column_dimensions[col].width = width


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
        f"about ${cost / 2:,.0f} with --batch. Opinions already extracted are not sent again.")


# ── Message Batches ──────────────────────────────────────────────────────────

BATCH_STATE = os.path.join(OUT_DIR, "batch", "state.json")


def _load_state():
    if os.path.exists(BATCH_STATE):
        with open(BATCH_STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"batches": [], "collected": []}


def _save_state(state):
    os.makedirs(os.path.dirname(BATCH_STATE), exist_ok=True)
    with open(BATCH_STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)


def _batch_info(key, batch_id):
    import requests
    resp = requests.get(f"{BATCH_URL}/{batch_id}", headers=_headers(key), timeout=60)
    if resp.status_code >= 400:
        raise RuntimeError(f"batch API {resp.status_code}: {resp.text[:300]}")
    return resp.json()


def _tiny_jpeg():
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (255, 255, 255)).save(buffer, format="JPEG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def preflight(key, model):
    """One small request shaped like the real ones (the same system prompt
    and output cap, a page image) before anything is batched: are the key,
    the model, the account's credit and every setting accepted, and does the
    model take a temperature? About a cent, and it saves sending hundreds of
    requests that would all fail the same way."""
    import requests
    blocks = [{"type": "text", "text": "<<<PAGE 1>>> (scanned image)"},
              {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                           "data": _tiny_jpeg()}},
              {"type": "text", "text": "This is a connection test: reply with an empty line."}]
    body = request_body(model, blocks)
    for _attempt in range(4):
        resp = requests.post(API_URL, headers=_headers(key), json=body, timeout=120)
        if resp.status_code == 200:
            return {"temperature": "temperature" in body}
        if resp.status_code == 400 and "temperature" in resp.text and "temperature" in body:
            say("  this model does not take a temperature setting: sending without it")
            body.pop("temperature")
            continue
        if resp.status_code in (429, 500, 502, 503, 529):
            time.sleep(10)
            continue
        raise SystemExit(f"The API turned down a test request ({resp.status_code}):\n"
                         f"  {resp.text[:400]}\nNothing was sent. Fix this first (send me the "
                         "message if it is not clear).")
    raise SystemExit("The API is busy: nothing was sent. Try again in a few minutes.")


def batch_submit(opinions, key, model):
    """Every part not yet saved, as Message Batches at half price. Each batch
    is sent as soon as it is full, so the page images are never all in
    memory at once. Running it again sends only what is still missing."""
    import requests
    from collections import Counter
    state = _load_state()
    state.setdefault("batches", [])
    running = []
    for batch_id in state["batches"]:
        try:
            if _batch_info(key, batch_id).get("processing_status") != "ended":
                running.append(batch_id)
        except RuntimeError as exc:
            say(f"  could not look up {batch_id} ({exc}); assumed finished")
    if running:
        raise SystemExit(f"{len(running)} batch(es) still running: run --batch collect once they "
                         "end. Sending again now would pay twice for the same pages.")
    settings = preflight(key, model)
    pending = [op for op in opinions if not complete(op)]
    group, size, sent, no_pdf = [], 0, 0, Counter()

    def send():
        nonlocal group, size, sent
        if not group:
            return
        resp = requests.post(BATCH_URL, headers=_headers(key), json={"requests": group},
                             timeout=1800)
        if resp.status_code >= 400:
            raise RuntimeError(f"batch API {resp.status_code}: {resp.text[:500]}")
        state["batches"].append(resp.json()["id"])
        state["model"] = model
        state["submitted"] = dt.datetime.now().isoformat(timespec="seconds")
        _save_state(state)          # saved after each batch: a crash loses nothing sent
        sent += len(group)
        say(f"  sent batch {state['batches'][-1]} ({len(group)} requests)")
        group, size = [], 0

    for n, op in enumerate(pending, 1):
        try:
            pdf, pages = load_document(op)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {str(exc)[:150]}"
            no_pdf[reason] += 1
            say(f"  {op['appraisal_id']}: could not get the PDF ({reason}); skipped")
            continue
        parts = chunks(pages)
        for k, (a, b) in enumerate(parts):
            if os.path.exists(raw_path(op, k)):
                continue
            body = request_body(model, _user_blocks(op, pages[a:b], k, len(parts), pdf),
                                temperature=settings["temperature"])
            item = {"custom_id": f"{safe_id(op['appraisal_id'])}__{k + 1}", "params": body}
            weight = len(json.dumps(item))
            if group and (len(group) >= BATCH_MAX_REQUESTS or size + weight > BATCH_MAX_BYTES):
                send()
            group.append(item)
            size += weight
        if n % 25 == 0:
            say(f"  prepared {n} of {len(pending)} opinions")
    send()
    if no_pdf:
        say(f"\n{sum(no_pdf.values())} PDF(s) could not be downloaded, most often: "
            f"{no_pdf.most_common(1)[0][0]}")
    if sent:
        say(f"\n{sent} requests sent for {len(pending) - sum(no_pdf.values())} opinions. Most "
            "batches end within an hour: then run the same command with --batch collect.")
    else:
        say("Nothing left to send. Run --batch collect.")


def _error_text(result):
    err = result.get("error") or {}
    if isinstance(err, dict) and isinstance(err.get("error"), dict):
        err = err["error"]
    if isinstance(err, dict):
        return " ".join(x for x in (err.get("type"), err.get("message")) if x) or "no message"
    return str(err) or "no message"


def batch_collect(opinions, key, model, max_reruns=40):
    """Read every finished batch's results (again if need be: the API keeps
    them for 29 days), save each part not yet saved, say what failed and why,
    rerun directly the few parts cut off at the length limit, then check every
    opinion whose parts are all in. Safe to run as often as you like."""
    import requests
    from collections import Counter
    state = _load_state()
    if not state.get("batches"):
        raise SystemExit("No batch has been sent yet: run with --batch submit first.")
    by_id = {safe_id(op["appraisal_id"]): op for op in opinions}
    waiting, saved, unknown = 0, 0, 0
    failures, cut = [], []
    used = {"input_tokens": 0, "output_tokens": 0}
    for batch_id in state["batches"]:
        info = _batch_info(key, batch_id)
        counts = info.get("request_counts") or {}
        if info.get("processing_status") != "ended" or not info.get("results_url"):
            waiting += 1
            say(f"  {batch_id}: still running — {counts.get('succeeded', 0)} done, "
                f"{counts.get('processing', 0)} to go")
            continue
        results = requests.get(info["results_url"], headers=_headers(key), timeout=1800)
        if results.status_code >= 400:
            say(f"  {batch_id}: results not available ({results.status_code}: {results.text[:200]})")
            continue
        results.encoding = "utf-8"
        ok = bad = trimmed = new = 0
        for line in results.text.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            sid, _sep, part = str(item.get("custom_id", "")).rpartition("__")
            op = by_id.get(sid)
            if op is None or not part.isdigit():
                unknown += 1
                continue
            k = int(part) - 1
            result = item.get("result") or {}
            if result.get("type") != "succeeded":
                bad += 1
                failures.append((op, k, f"{result.get('type')}: {_error_text(result)}"[:240]))
                continue
            message = result.get("message") or {}
            for u in used:
                used[u] += int((message.get("usage") or {}).get(u) or 0)
            if message.get("stop_reason") == "max_tokens":
                trimmed += 1
                cut.append((op, k))
                continue
            ok += 1
            path = raw_path(op, k)
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(_text_of(message))
                new += 1
        saved += new
        say(f"  {batch_id}: ended — {ok} parts in ({new} saved now), {bad} failed"
            + (f", {trimmed} cut off at the length limit" if trimmed else ""))
    if used["input_tokens"]:
        say(f"  the batches used {used['input_tokens'] / 1e6:.2f}M input and "
            f"{used['output_tokens'] / 1e6:.2f}M output tokens")
    if unknown:
        say(f"  {unknown} result(s) belong to opinions outside this run (--sample vs --all?)")

    reruns = [(op, k) for op, k in cut if not os.path.exists(raw_path(op, k))]
    for n, (op, k) in enumerate(reruns[:max_reruns], 1):
        say(f"  rerunning {op['appraisal_id']} part {k + 1} directly, with room to finish "
            f"({n} of {min(len(reruns), max_reruns)})")
        try:
            pdf, pages = load_document(op)
            parts = chunks(pages)
            a, b = parts[k]
            text, _use = run_chunk(key, model, _user_blocks(op, pages[a:b], k, len(parts), pdf))
            os.makedirs(os.path.dirname(raw_path(op, k)), exist_ok=True)
            with open(raw_path(op, k), "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as exc:
            say(f"    failed ({type(exc).__name__}: {str(exc)[:200]})")

    finished, problems = 0, Counter()
    incomplete = missing_parts = 0
    for op in opinions:
        if complete(op):
            continue
        try:
            _pdf, pages = load_document(op)
        except Exception as exc:
            problems[f"PDF: {type(exc).__name__}: {str(exc)[:120]}"] += 1
            continue
        n_parts = len(chunks(pages))
        have = sum(os.path.exists(raw_path(op, k)) for k in range(n_parts))
        if have < n_parts:
            if have:
                incomplete += 1
            missing_parts += n_parts - have
            continue
        try:
            process(op, key, model, revalidate=True, quiet=True)
            finished += 1
        except Exception as exc:
            problems[f"check: {type(exc).__name__}: {str(exc)[:120]}"] += 1

    # a part that failed in one batch may have come back in a later one
    failed = Counter(reason for op, k, reason in failures if not os.path.exists(raw_path(op, k)))
    done = sum(complete(op) for op in opinions)
    say(f"\n{done} of {len(opinions)} opinions complete ({finished} finished in this run, "
        f"{saved} parts saved in this run).")
    if failed:
        say(f"{sum(failed.values())} part(s) failed inside the batches and are still missing. "
            "The API's reason:")
        for reason, k in failed.most_common(3):
            say(f"    {k} × {reason}")
    if problems:
        say("Problems on this computer:")
        for reason, k in problems.most_common(3):
            say(f"    {k} × {reason}")
    if waiting:
        say(f"{waiting} batch(es) still running: run --batch collect again later.")
    elif missing_parts:
        say(f"{missing_parts} part(s) still missing"
            + (f" ({incomplete} opinions partly in)" if incomplete else "")
            + ": run --batch submit to send just those again"
            + (", once the reason above is fixed." if failed else "."))
    return waiting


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
    ap.add_argument("--ocr", action="store_true",
                    help="read scanned pages with Tesseract (French) so they can be checked")
    ap.add_argument("--ocr-workers", type=int, help="pages read at once (default: cores - 1)")
    ap.add_argument("--batch", choices=["submit", "collect"])
    ap.add_argument("--price-in", type=float, default=2.0, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, default=10.0, help="USD per million output tokens")
    ap.add_argument("--min-verified", type=float, default=MIN_VERIFIED,
                    help="share of figures that must be found on their page to ship")
    ap.add_argument("--max-unconfirmed", type=float, default=MAX_UNCONFIRMED,
                    help="largest share of figures not found on their page that still ships")
    ap.add_argument("--max-scanned", type=float, default=MAX_SCANNED,
                    help="largest share of scanned pages that still ships")
    args = ap.parse_args()
    limits = {"min_verified": args.min_verified, "max_unconfirmed": args.max_unconfirmed,
              "max_scanned": args.max_scanned}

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
        raise SystemExit(NO_KEY)
    if args.batch == "submit":
        batch_submit(opinions, key, args.model)
        return
    if args.ocr:
        read = run_ocr(opinions, args.ocr_workers)
        if read and not args.revalidate:
            say("Run with --revalidate to check the opinions against the pages just read.")
    if not args.revalidate:      # --revalidate re-checks every opinion anyway
        refresh_stale(opinions, args.model)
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
    data = assemble(opinions, limits)
    n = sum(len(o["records"]) for o in data["opinions"])
    say(f"All {len(data['opinions'])} extracted opinions ({n:,} records) -> {COMBINED} and {REVIEW}")


if __name__ == "__main__":
    main()
