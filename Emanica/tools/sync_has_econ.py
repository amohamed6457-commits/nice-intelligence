"""Bring the database's HAS CEESP economics up to date with the repo.

Reads has_econ_handcoded.json and has_econ_platform.json.gz from the repo (the
same files the Streamlit app shows) and writes a NEW database file: a copy of
the working database whose HAS detailed-economics tables are rebuilt from those
files with the rules of the Streamlit panel (has_econ_panel.py):

  - a hand-coded opinion takes precedence over the API-extracted one;
  - records confirmed on their page (green or yellow) go to the section tables,
    unconfirmed ones (orange) to has_detail_review, listed apart;
  - a record repeating an earlier one is kept once: the better-checked copy;
  - 'ICER interpretable' and perspective are kept for hand-coded opinions only,
    because the API reads them less reliably (16 Dec pilot: 27% and 83%).

Everything else is copied unchanged: appraisals, documents, prices, G-BA
economics and any edits made in the database manager. The working database is
never modified; replace it with the new file yourself (see README).

    py -3 emanica/tools/sync_has_econ.py --out emanica-synced.db
"""
import argparse, collections, contextlib, datetime, gzip, json, math, pathlib, re, sqlite3, sys

HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))   # emanica/
sys.path.insert(0, str(HERE.parent))       # emanica/tools/
from store import DB, qi, compact           # noqa: E402

# The Streamlit panel's grades (has_econ_panel.CHECKS): 0 confirmed, 1 located, 2 unconfirmed.
GRADES = {
    "Hand-coded": 0, "Verified": 0, "Verified (page corrected)": 0,
    "Verified (across pages)": 0, "Verified (OCR)": 0,
    "Figures verified, wording not found": 1, "Scanned page — checked visually": 1,
    "Wording found, check figures": 2, "Not found on page": 2,
}
UNKNOWN_GRADE = 1                          # the panel shows an unknown check as 'located'
USE_ORDER = ["Conclusion", "Supporting", "LY only", "HAS scenario", "No conclusion", "Rejected"]
API_HIDDEN_FIELDS = {"icer_interpretable", "perspective"}
SOURCES = (("has_econ_handcoded.json", "hand"), ("has_econ_platform.json.gz", "api"),
           ("has_econ_platform.json", "api"))
VIEWS = """
  CREATE VIEW search_catalog AS
  SELECT a.row_id,a.agency,a.appraisal_id,coalesce(nullif(a.brand_name,''),a.drug_name,a.generic_name) AS medicine,
    a.drug_name,a.brand_name,a.generic_name,a.indication,a.therapeutic_area,a.decision_simple,
    a.decision_date,coalesce(substr(a.decision_date,1,4),cast(a.year_start as text)) AS decision_year,
    coalesce(a.comparator_therapy,a.comparator) AS comparator,a.smr_rating,a.asmr_rating,
    coalesce(a.official_source_url,a.url) AS source_url,
    (SELECT count(*) FROM documents d WHERE d.appraisal_id=a.appraisal_id) AS documents,
    (EXISTS(SELECT 1 FROM has_detail_header hh WHERE hh.appraisal_id=a.appraisal_id)
     OR EXISTS(SELECT 1 FROM gba_detail_header gh WHERE gh.appraisal_id=a.appraisal_id)) AS detailed
  FROM appraisals a;
  CREATE VIEW ceesp_results AS SELECT h.name,h.date,h.url,h.hand,m.*
    FROM has_detail_model_result m JOIN has_detail_header h ON h.appraisal_id=m.appraisal_id;
  CREATE VIEW coverage_by_agency AS SELECT agency,count(*) AS rows,count(distinct appraisal_id) AS guidance_ids,
    sum(detailed) AS detailed_rows FROM search_catalog GROUP BY agency;
"""
DEPENDENT_VIEWS = ("coverage_by_agency", "ceesp_results", "search_catalog")


def load_schema(repo):
    sys.path.insert(0, str(repo))
    import has_econ_schema as S             # the repo's record definitions, shared with Streamlit
    return S


def load_opinions(repo, S):
    """{appraisal_id: opinion} as the panel loads them: hand-coded first, then the API file."""
    out, generated = {}, {}
    for name, source in SOURCES:
        path = repo / name
        if not path.is_file():
            continue
        opener = gzip.open if name.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        generated[source] = str(data.get("generated") or "")[:10]
        for op in data.get("opinions") or []:
            key = str(op.get("appraisal_id") or "").strip() if isinstance(op, dict) else ""
            if not key or key in out:
                continue
            records = [r for r in op.get("records") or [] if isinstance(r, dict) and r.get("type") in S.BY_TYPE]
            out[key] = {**op, "records": records, "_source": source}
    if not out:
        sys.exit(f"No HAS economic opinions found in {repo}. Point --repo at the nice-intelligence folder.")
    return out, generated


def grade(rec):
    return GRADES.get(str(rec.get("check") or ""), UNKNOWN_GRADE)


def order(rec):
    use = rec.get("use")
    rank = USE_ORDER.index(use) if use in USE_ORDER else len(USE_ORDER)
    page = rec.get("page")
    return (rank, page if isinstance(page, int) else 10_000, str(rec.get("table") or ""))


def number(S, value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if value != value else float(value)
    return S.to_number(value)


def repeat_key(S, rec):
    """has_econ_panel._repeat_key: same type, labels and figures say the same thing."""
    figures = tuple(sorted(round(f, 2) for f in (
        number(S, rec.get(name)) for name in S.numeric_fields(rec["type"])) if f is not None))
    words = " ".join(str(rec.get(f) or "") for f in S.MATCH_LABELS.get(rec["type"], []))
    if not figures and rec["type"] == "pricing_review":
        words += " " + str(rec.get("finding") or "")[:120]
    return rec["type"], figures, S.fold(re.sub(r"\s+", " ", words)).strip()


def split(S, op):
    """has_econ_panel._split: (opinion record, ICERs, records by type, unconfirmed)."""
    head, icers, by_type, unconfirmed = None, [], {}, []
    seen = set()
    for rec in sorted(op["records"], key=lambda r: (grade(r), order(r))):
        if rec["type"] == "opinion":
            head = head or rec
            continue
        key = repeat_key(S, rec)
        if key in seen:
            continue
        seen.add(key)
        if grade(rec) == 2:
            unconfirmed.append(rec)
        elif rec["type"] == "icer":
            icers.append(rec)
        else:
            by_type.setdefault(rec["type"], []).append(rec)
    icers.sort(key=order)
    return head, icers, by_type, unconfirmed


def clean(rec, drop=()):
    """The record as a database row: no type or ID, no empty values."""
    out = {}
    for k, v in rec.items():
        if k in ("type", "appraisal_id") or k in drop or v is None:
            continue
        if isinstance(v, str) and not v.strip():
            continue
        if isinstance(v, float) and not math.isfinite(v):
            continue
        out[k] = v
    return out


def sections(S, opinions, known):
    """{section: [(appraisal_id, row)]} in the panel's order, plus the IDs left out."""
    grouped, skipped = collections.defaultdict(list), []
    for ref, op in opinions.items():
        if ref not in known:
            skipped.append(ref)
            continue
        hand = op["_source"] == "hand"
        grouped["header"].append((ref, {"name": op.get("medicine"), "date": op.get("opinion_date"),
                                        "url": op.get("url"), "hand": int(hand)}))
        head, icers, by_type, unconfirmed = split(S, op)
        if head:
            grouped["opinion"].append((ref, clean(head, () if hand else API_HIDDEN_FIELDS)))
        for rec in icers:
            grouped["icer"].append((ref, clean(rec)))
        for rtype, recs in by_type.items():
            grouped[rtype].extend((ref, clean(r)) for r in recs)
        for rec in unconfirmed:
            grouped["review"].append((ref, {"kind": rec["type"], **clean(rec)}))
    return grouped, skipped


def rebuild(db, grouped, M):
    """Drop the HAS detail tables and load them again, as tools/migrate.py does."""
    old = [r[0] for r in db.execute("SELECT table_name FROM section_map WHERE agency='HAS' ORDER BY rowid")]
    order_hint = [r[0] for r in db.execute("SELECT section FROM section_map WHERE agency='HAS' ORDER BY rowid")]
    # The views are put back as they were: version 2 databases (the five new sources) have
    # their own search_catalog and coverage_by_agency.
    kept = dict(db.execute("SELECT name, sql FROM sqlite_master WHERE type='view' AND name IN (%s)"
                           % ",".join("?" * len(DEPENDENT_VIEWS)), DEPENDENT_VIEWS))
    for view in DEPENDENT_VIEWS:
        db.execute("DROP VIEW IF EXISTS " + qi(view))
    db.execute("DROP INDEX IF EXISTS model_results")
    for table in old:
        db.execute("DROP TABLE IF EXISTS " + qi(table))
    db.execute("DELETE FROM section_map WHERE agency='HAS'")
    names = ["header"] + [s for s in order_hint if s != "header" and s in grouped] \
        + sorted(s for s in grouped if s not in order_hint)
    created = []
    for section in names:
        rows = grouped.get(section) or []
        if not rows:
            continue
        name = "has_detail_" + section
        seen = collections.defaultdict(set)
        for _, r in rows:
            for key, v in r.items():
                seen[key].add(type(v).__name__)
        keys = list(seen)
        typ = M.columns_types(seen)
        fields = {"appraisal_id": "TEXT"}
        for k in keys:
            if k in ("page", "decision_page", "patient_page", "pages", "count_low", "count_high") and typ[k] == "INTEGER":
                pass
            elif typ[k] == "INTEGER" and k != "hand":
                typ[k] = "REAL"
            fields[k] = typ[k]
        M.create_table(db, name, fields, ["UNIQUE(appraisal_id)"] if section == "header" else [])
        M.put_rows(db, name, list(fields), ((ref, *[r.get(a) for a in keys]) for ref, r in rows))
        db.execute("INSERT INTO section_map VALUES(?,?,?,?,?)", (name, "HAS", section, compact(keys), len(rows)))
        for (ref, r), out in zip(rows, db.execute("SELECT " + ",".join(map(qi, fields)) + " FROM " + qi(name) + " ORDER BY row_id")):
            if tuple(out) != (ref, *[r.get(a) for a in keys]):
                raise ValueError(f"Readback differs in {name} for {ref}")
        created.append(name)
    for name in created:
        M.audit(db, name)
    if len(kept) == len(DEPENDENT_VIEWS):
        for view in DEPENDENT_VIEWS:
            db.execute(kept[view])
    else:
        db.executescript(VIEWS)
    if db.execute("SELECT 1 FROM pragma_table_info('has_detail_model_result') WHERE name='use'").fetchone():
        db.execute('CREATE INDEX model_results ON has_detail_model_result("use",icer_qaly)')
    return created


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=pathlib.Path, default=DB, help="the working database (default: EMANICA_DB or emanica/emanica.db)")
    p.add_argument("--repo", type=pathlib.Path, default=HERE.parents[2], help="the nice-intelligence folder holding the CEESP files")
    p.add_argument("--out", type=pathlib.Path, required=True, help="a NEW database file to write")
    p.add_argument("--force", action="store_true", help="replace HAS economics even where you edited them in the manager")
    a = p.parse_args()
    out = a.out.resolve()
    if out.exists():
        p.error("Choose a new filename. Existing databases are never overwritten.")
    if out == a.db.resolve():
        p.error("--out must be a new file, not the working database.")
    import migrate as M                     # table, trigger and type rules of the original import
    S = load_schema(a.repo.resolve())
    opinions, generated = load_opinions(a.repo.resolve(), S)

    building = out.with_name(out.name + ".building")
    if building.exists():
        p.error(f"Remove the unfinished {building.name} first.")
    with contextlib.closing(sqlite3.connect(a.db.resolve().as_uri() + "?mode=ro", uri=True)) as src, \
            contextlib.closing(sqlite3.connect(building)) as db:
        src.backup(db)
    try:
        with contextlib.closing(sqlite3.connect(building)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (1, 2, 3):
                raise SystemExit("Expected Emanica database version 1 or 2.")
            edited = db.execute("SELECT count(*), count(distinct appraisal_id) FROM changes "
                                "WHERE table_name LIKE 'has_detail_%' AND action!='sync'").fetchone()
            if edited[0] and not a.force:
                raise SystemExit(f"{edited[0]} manual change(s) to {edited[1]} HAS economic record(s) would be replaced. "
                                 "Check Change history, then rerun with --force if the repo files should win.")
            before = {r[0] for r in db.execute("SELECT appraisal_id FROM has_detail_header")}
            known = {r[0] for r in db.execute("SELECT appraisal_id FROM appraisal_refs WHERE agency='HAS'")}
            grouped, skipped = sections(S, opinions, known)
            # Foreign keys stay off while tables are dropped and reloaded, as in
            # migrate.py; they are checked in full below before the file is kept.
            with db:
                created = rebuild(db, grouped, M)
                cfg = json.loads(db.execute("SELECT value FROM metadata WHERE key='econ_config'").fetchone()[0])
                dates = cfg.setdefault("dates", {})
                if generated.get("hand"):
                    dates["HAS hand"] = generated["hand"]
                if generated.get("api"):
                    dates["HAS platform"] = generated["api"]
                db.execute("UPDATE metadata SET value=? WHERE key='econ_config'", (compact(cfg),))
                after = [ref for ref, _ in grouped["header"]]
                counts = {s: len(rows) for s, rows in grouped.items() if s != "header"}
                note = {"synced": datetime.datetime.now().isoformat(timespec="seconds"), "files": generated,
                        "opinions": len(after), "hand": sum(r["hand"] for _, r in grouped["header"]),
                        "added": sorted(set(after) - before), "withdrawn": sorted(before - set(after)),
                        "records": counts, "skipped": skipped}
                db.execute("INSERT OR REPLACE INTO metadata VALUES('has_econ_sync',?)", (compact(note),))
                db.execute("INSERT INTO changes(action,table_name,appraisal_id,field_name,reason) VALUES('sync','has_detail_header',NULL,NULL,?)",
                           ("Rebuilt HAS CEESP economics from the repo files ({}): {} opinions, {} added, {} withdrawn.".format(
                               ", ".join(f"{k} {v}" for k, v in generated.items()), len(after),
                               len(note["added"]), len(note["withdrawn"])),))
            db.execute("ANALYZE")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Relationship failure")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Integrity failure")
            coverage = db.execute("SELECT * FROM coverage_by_agency").fetchall()
        building.replace(out)
    except BaseException:
        building.unlink(missing_ok=True)
        raise
    print(f"Wrote {out}")
    print(f"HAS opinions with detailed economics: {len(before)} before, {note['opinions']} now "
          f"({note['hand']} hand-coded); added {len(note['added'])}, withdrawn {len(note['withdrawn'])}.")
    if note["withdrawn"]:
        print("Withdrawn (no longer in the repo files):", ", ".join(note["withdrawn"]))
    if skipped:
        print("Left out, not a HAS record in this database:", ", ".join(skipped))
    print("Records:", ", ".join(f"{s} {n}" for s, n in sorted(counts.items())))
    print("Coverage:", coverage)
    print("Tables rebuilt:", len(created))


if __name__ == "__main__":
    main()
