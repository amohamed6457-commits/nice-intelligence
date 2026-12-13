"""
Batch-extract the tables from G-BA resolutions into gba_tables.json.

The app shows each resolution's passage text. Where that passage is a table
in the original, the text is close to unreadable — the line order survives
but the columns do not, so an endpoints table arrives as a run of numbers.
This rebuilds those tables from the PDFs, where the column geometry still
exists, and stores them for the app to render beside the passage.

All of the table repair and the safety gates live in pilot_gba_tables.py and
are imported rather than copied, so there is one definition of what counts as
a trustworthy table. A table that fails any gate is not stored, and the app
falls back to the passage and the page link — which are never wrong.

Every rejection is now recorded in gba_tables_rejected.json with the gate
that rejected it, the reason that gate gave, and a preview of the table.
Rejections that look like endpoint results are counted separately, because
those are the ones worth loosening a gate for. Without this the gates were
silent: a dropped endpoints table was indistinguishable from a resolution
that never had one.

Resumable. Interrupt it and run it again; appraisals already in the output
are skipped unless --refresh is passed. PDFs are cached in gba_pdfs/ and
reused, so a second pass costs no downloads.

    python extract_gba_tables.py --limit 5        # try a handful first
    python extract_gba_tables.py                  # everything, resumable
    python extract_gba_tables.py --appraisal D-1058 --refresh

Expect roughly 1 GB of PDFs and a few hours for the full set. Run it
overnight; it writes after every appraisal, so stopping it loses nothing.
"""

import argparse
import json
import os
import re
import sys
import time
import traceback

OUT = "gba_tables.json"
ERRORS = "gba_tables_errors.json"
REJECTED = "gba_tables_rejected.json"

# What an endpoint results table says and a cost or patient-count table does
# not. Matched against the whole table, headers and body, because a
# continuation page carries the endpoint names without the header.
ENDPOINT_WORDS = re.compile(
    r"endpunkt|mortalit\u00e4t|morbidit\u00e4t|lebensqualit\u00e4t|"
    r"nebenwirkung|unerw\u00fcnschte|effektsch\u00e4tzer|hazard\s*ratio|"
    r"\bhr\b|\brr\b|\bor\b|95\s*%[-\s]*ki|konfidenzintervall|"
    r"p[-\s]*wert|median|gesamt\u00fcberleben|progressionsfrei|"
    r"responder|sae\b|\bitt\b", re.I)

try:
    from pilot_gba_tables import (CACHE, SETTINGS, alignment_ok, clean, fetch,
                                  find_workbook, looks_like_data,
                                  merge_split_columns, tidy)
except ImportError as exc:
    sys.exit(f"pilot_gba_tables.py must sit beside this script ({exc}).")


def load(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (ValueError, OSError) as exc:
        sys.exit(f"{path} exists but could not be read ({exc}). Move it aside "
                 "and re-run to start fresh.")


def save(path, payload):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)          # atomic: a crash mid-write cannot corrupt


def _reason(value):
    """A gate's reason as a short string, whatever shape it returns it in."""
    if value is None:
        return "no reason given"
    if isinstance(value, (list, tuple, set)):
        return "; ".join(str(v) for v in value if v) or "no reason given"
    if isinstance(value, dict):
        return "; ".join(f"{k}={v}" for k, v in value.items()) or "unknown"
    return str(value).strip() or "no reason given"


def _rejection(page_no, gate, why, body):
    """One dropped table, with enough of it to judge the gate by.

    Three rows is enough to see whether a header and its columns line up,
    and keeps the audit file a readable size across 1,000 resolutions."""
    flat = " ".join(" ".join(str(c or "") for c in row) for row in body)
    return {
        "page": page_no,
        "gate": gate,
        "reason": _reason(why),
        "rows": len(body),
        "columns": max((len(r) for r in body), default=0),
        "endpoint_like": bool(ENDPOINT_WORDS.search(flat)),
        "preview": [[str(c or "")[:60] for c in row] for row in body[:3]],
    }


def tables_in(pdf_path):
    """Every trustworthy table in one PDF, plus what was dropped.

    Returns (kept, rejected): kept as {page, header, rows, notes} for the
    app, rejected as audit records that never reach it."""
    import pdfplumber

    found, rejects = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            try:
                candidates = page.extract_tables(SETTINGS)
            except Exception:                            # noqa: BLE001
                continue
            for raw in candidates:
                body = [[clean(c) for c in row] for row in raw]
                body = [r for r in body if any(r)]
                if not body:
                    continue
                body, notes = tidy(body)
                if not body:
                    continue
                body = merge_split_columns(body)
                ok, why = looks_like_data(body)
                if not ok:
                    rejects.append(_rejection(page_no, "looks_like_data",
                                              why, body))
                    continue
                aligned, why = alignment_ok(body)
                if not aligned:
                    rejects.append(_rejection(page_no, "alignment_ok",
                                              why, body))
                    continue
                # A header row is one that is not itself data.
                from pilot_gba_tables import _numeric_count
                has_header = (_numeric_count(body[0]) < 2
                              and not (body[0][0] and not any(body[0][1:])))
                found.append({
                    "page": page_no,
                    "header": body[0] if has_header else [],
                    "rows": body[1:] if has_header else body,
                    "notes": notes,
                })
    return found, rejects


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workbook")
    ap.add_argument("--limit", type=int, help="process at most this many")
    ap.add_argument("--appraisal", action="append",
                    help="only these ids; repeatable")
    ap.add_argument("--refresh", action="store_true",
                    help="redo appraisals already in the output")
    ap.add_argument("--pause", type=float, default=0.5,
                    help="seconds between downloads (default 0.5)")
    args = ap.parse_args()

    try:
        import pdfplumber                                # noqa: F401
    except ImportError:
        sys.exit("pdfplumber is not installed: pip install pdfplumber")
    import pandas as pd

    workbook = find_workbook(args.workbook)
    passages = pd.read_excel(workbook, sheet_name="GBA_Decision_Passages")
    passages["appraisal_id"] = passages["appraisal_id"].astype(str).str.strip()

    # One URL per appraisal; the resolution PDF is the same for every passage.
    pairs = (passages.dropna(subset=["source_url"])
             .groupby("appraisal_id")["source_url"].first().to_dict())
    if args.appraisal:
        wanted = {a.strip() for a in args.appraisal}
        pairs = {k: v for k, v in pairs.items() if k in wanted}
        missing = wanted - set(pairs)
        if missing:
            print(f"not in the sheet: {', '.join(sorted(missing))}")

    out = load(OUT)
    errors = load(ERRORS)
    rejected = load(REJECTED)
    todo = [k for k in pairs if args.refresh or k not in out]
    if args.limit:
        todo = todo[:args.limit]

    print(f"workbook : {workbook}")
    print(f"resolutions with a PDF : {len(pairs):,}")
    print(f"already done           : {len(out):,}")
    print(f"to process now         : {len(todo):,}\n")
    if not todo:
        print("Nothing to do. Pass --refresh to redo.")
        return

    os.makedirs(CACHE, exist_ok=True)
    started = time.time()
    kept_total = 0
    for i, appraisal in enumerate(todo, 1):
        url = str(pairs[appraisal])
        try:
            path = fetch(url, appraisal)
            tables, rejects = tables_in(path)
            out[appraisal] = tables
            if rejects:
                rejected[appraisal] = rejects
            else:
                rejected.pop(appraisal, None)
            errors.pop(appraisal, None)
            kept_total += len(tables)
            missed = sum(1 for r in rejects if r["endpoint_like"])
            status = f"{len(tables)} kept, {len(rejects)} dropped"
            if missed:
                status += f" ({missed} endpoint-like)"
        except KeyboardInterrupt:
            print("\ninterrupted — progress is saved, re-run to continue.")
            break
        except Exception as exc:                          # noqa: BLE001
            errors[appraisal] = {"url": url, "error": f"{type(exc).__name__}: {exc}",
                                 "trace": traceback.format_exc()[-800:]}
            status = f"FAILED {type(exc).__name__}"
        save(OUT, out)
        save(ERRORS, errors)
        save(REJECTED, rejected)
        rate = (time.time() - started) / i
        left = (len(todo) - i) * rate
        print(f"[{i:>4}/{len(todo)}] {appraisal:<9} {status:<34} "
              f"~{left/60:.0f} min left")
        if args.pause:
            time.sleep(args.pause)

    print(f"\n{len(out):,} resolution(s) in {OUT}; {kept_total:,} table(s) this run.")
    if errors:
        print(f"{len(errors)} failure(s) recorded in {ERRORS} — re-run to retry them.")
    with_tables = sum(1 for v in out.values() if v)
    print(f"{with_tables:,} of {len(out):,} resolutions have at least one table.")
    report(rejected)


def report(rejected):
    """What the gates dropped, worst offender first.

    The endpoint-like count is the number that matters: a dropped cost
    table costs nothing, a dropped results table is the thing the user
    came for."""
    from collections import Counter
    records = [r for rows in rejected.values() for r in rows]
    if not records:
        print("\nNo tables were dropped by the gates.")
        return
    endpoint = [r for r in records if r["endpoint_like"]]
    print(f"\n{len(records):,} table(s) dropped across "
          f"{len(rejected):,} resolution(s) \u2014 "
          f"{len(endpoint):,} of them look like endpoint results.")
    print(f"Written to {REJECTED} with page, gate, reason and a preview.\n")
    for gate in ("looks_like_data", "alignment_ok"):
        rows = [r for r in records if r["gate"] == gate]
        if not rows:
            continue
        hits = sum(1 for r in rows if r["endpoint_like"])
        print(f"  {gate}: {len(rows):,} dropped, {hits:,} endpoint-like")
        for reason, count in Counter(
                r["reason"] for r in rows if r["endpoint_like"]).most_common(6):
            print(f"      {count:>5}  {reason[:72]}")
    if endpoint:
        print("\n  Worst resolutions by endpoint-like tables dropped:")
        worst = Counter({a: sum(1 for r in rows if r["endpoint_like"])
                         for a, rows in rejected.items()})
        for appraisal, count in worst.most_common(8):
            if count:
                print(f"      {count:>3}  {appraisal}")


if __name__ == "__main__":
    main()
