"""Build the public Explorer for Cloudflare Pages in site/public.

Copies the Explorer's page, scripts and styles from emanica/web, marks the page
as the static public version, and writes the G-BA and HAS data snapshot from
the database into site/public/data. NICE is left out, and so is the database
manager: the public site is read-only. The database never leaves your computer.

    py -3 emanica/tools/publish_site.py

Then commit site/public and push; Cloudflare Pages deploys it.
"""
import argparse, contextlib, datetime, gzip, io, json, os, pathlib, re, shutil, sys, tempfile

HERE = pathlib.Path(__file__).resolve()
EMANICA = HERE.parents[1]
sys.path.insert(0, str(EMANICA))
sys.path.insert(0, str(HERE.parent))

WEB = EMANICA / "web"
# The Explorer only: database.html, database.js and database.css are the local manager.
PAGES = ["index.html", "style.css", "analysis.css", "summary.css", "appraisal.css", "gate.js", "icons.js",
         "records.js", "vocabulary.js", "pico.js", "quota.js", "exchange.js", "figures.js", "economics.js", "history.js", "reasons.js",
         "summary.js", "precedents.js", "appraisal.js", "app.js"]
ASSETS = ["brand.svg", "down.svg", "inter.woff2", "lattice.svg", "licences.txt"]
# Same policy as run.py's Content-Security-Policy, for every file the site serves.
HEADERS = """/*
  Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  X-Frame-Options: DENY
  Permissions-Policy: camera=(), microphone=(), geolocation=()
"""
# The only sites a published record may link to.
ALLOWED_LINKS = {"www.g-ba.de", "g-ba.de", "www.has-sante.fr", "has-sante.fr"}
BLOCKED_HOSTS = ("iqwig.de", "nice.org.uk")


def write_data(db, folder):
    import build_snapshot, explorer, clinical
    from store import compact
    # catalogue, economics, cost history, CEESP parts, record parts; its note about a
    # private deployment predates this public, G-BA and HAS only site.
    with contextlib.redirect_stdout(io.StringIO()):
        build_snapshot.build(db, folder)
    clinical.attach(db)

    def write(key, obj):
        (folder / f"{key}.bin").write_bytes(gzip.compress(compact(obj).encode("utf-8"), mtime=0))
    write("signals", explorer.dataset(db, "signals"))
    for (part,) in db.execute("SELECT DISTINCT part FROM clinical.endpoints ORDER BY part"):
        write(f"evidence{part}", explorer.dataset(db, f"evidence{part}"))

    # English beside each record part (en<n>.bin, loaded only when a reader switches
    # an agency to English) and the summaries for the Search explorer's cards.
    # Translations that fail explorer.reliable() are left out: those texts stay in
    # their original language.
    read = lambda f: json.loads(gzip.decompress(f.read_bytes()))
    translated, english_bytes = set(), 0
    for f in sorted(folder.glob("*.bin")):
        if not f.stem.isdigit():
            continue
        chunk = {ref: en for ref, d in read(f).items() if (en := explorer.english(db, ref, d))}
        translated |= set(chunk)
        write("en" + f.stem, chunk)
        english_bytes += (folder / f"en{f.stem}.bin").stat().st_size
    write("english", explorer.dataset(db, "english"))
    write("pico", explorer.dataset(db, "pico"))  # comparators and G-BA subgroups, for PICO screening
    catalog = read(folder / "catalog.bin")
    # Endpoint tables per record, for the Clinical evidence switch
    clinical = {}
    for f in folder.glob("evidence*.bin"):
        for ref, tables in read(f).items():
            clinical[ref] = len(tables)
    for row in catalog["rows"]:
        row.pop("en", None)
        if row["id"] in translated:
            row["en"] = True
        row.pop("clin", None)
        if clinical.get(row["id"]):
            row["clin"] = clinical[row["id"]]
    write("catalog", catalog)
    return len(translated), english_bytes


def audit(folder):
    """G-BA and HAS only, nothing from IQWiG or NICE, record links to the two agencies only."""
    catalog = json.loads(gzip.decompress((folder / "catalog.bin").read_bytes()))
    agencies = sorted({r["agency"] for r in catalog["rows"]})
    if not set(agencies) <= {"G-BA", "HAS"}:
        raise SystemExit(f"Refusing to publish: the catalogue holds {agencies}.")
    bad = [r["id"] for r in catalog["rows"] if r.get("url") and re.match(r"https://([^/]+)", r["url"]).group(1) not in ALLOWED_LINKS]
    if bad:
        raise SystemExit(f"Refusing to publish: {len(bad)} record links lead outside the G-BA and HAS sites, e.g. {bad[:3]}.")
    hosts = {}
    for f in folder.glob("*.bin"):
        text = gzip.decompress(f.read_bytes()).decode("utf-8")
        for host in re.findall(r"https?://(?:www\.)?([a-z0-9.-]+)", text, re.I):
            hosts[host.lower()] = hosts.get(host.lower(), 0) + 1
    blocked = {h: n for h, n in hosts.items() if h.endswith(BLOCKED_HOSTS)}
    if blocked:
        raise SystemExit(f"Refusing to publish: the data links to {blocked}.")
    return catalog, agencies


def copy_site(target):
    for name in PAGES:
        source = WEB / name
        if name == "index.html":
            html = source.read_text(encoding="utf-8")
            if html.count('<html lang="en-GB">') != 1:
                raise SystemExit("index.html no longer has the expected <html> tag.")
            html = html.replace('<html lang="en-GB">', '<html lang="en-GB" data-mode="static">')
            (target / name).write_text(html, encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(source, target / name)
    (target / "assets").mkdir()
    for name in ASSETS:
        shutil.copyfile(WEB / "assets" / name, target / "assets" / name)
    (target / "_headers").write_text(HEADERS, encoding="utf-8", newline="\n")
    (target / "robots.txt").write_text("User-agent: *\nDisallow: /data/\nDisallow: /api/\n", encoding="utf-8", newline="\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=pathlib.Path, default=None, help="the database to publish (default: EMANICA_DB or emanica/emanica.db)")
    p.add_argument("--out", type=pathlib.Path, default=EMANICA.parent / "site" / "public", help="the folder Cloudflare Pages serves")
    a = p.parse_args()
    if a.db:
        # Set before Emanica's modules load, so clinical.sqlite is found beside this database.
        os.environ["EMANICA_DB"] = str(a.db.resolve())
    from store import DB, opened
    db_path = DB
    if not db_path.is_file():
        raise SystemExit(f"No database at {db_path}. Set EMANICA_DB or pass --db.")
    out = a.out.resolve()
    if out.exists() and not (out / "index.html").is_file() and any(out.iterdir()):
        raise SystemExit(f"{out} holds other files. Choose an empty folder or the site/public folder.")
    out.parent.mkdir(parents=True, exist_ok=True)

    draft = pathlib.Path(tempfile.mkdtemp(prefix="public-", dir=out.parent))
    draft.chmod(0o755)                      # mkdtemp makes it private; the site is meant to be read
    try:
        (draft / "data").mkdir()
        with opened(db_path) as db:
            db.execute("BEGIN")
            english_records, english_bytes = write_data(db, draft / "data")
            sync = db.execute("SELECT value FROM metadata WHERE key='has_econ_sync'").fetchone()
            coverage = [dict(r) for r in db.execute("SELECT * FROM coverage_by_agency WHERE agency IN ('G-BA','HAS')")]
        catalog, agencies = audit(draft / "data")
        copy_site(draft)
        # Meaning search: records whose text has not changed keep their vectors from the
        # last publish; tools/build_vectors.py embeds the rest.
        import meaning
        texts = meaning.published(draft / "data")
        before = meaning.read(out / "data" / meaning.FILE) if out.exists() else None
        vectors = meaning.write(draft / "data" / meaning.FILE, before["cuts"], before["levels"], before["records"], texts) if before else 0
        files = sorted((draft / "data").glob("*.bin"))
        build = {"published": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                 "snapshot": catalog["asof"], "agencies": agencies, "records": len(catalog["rows"]),
                 "coverage": coverage, "has_econ_sync": json.loads(sync[0]) if sync else None,
                 "english": {"records": english_records, "bytes": english_bytes},
                 "meaning": {"records": vectors, "missing": len(texts) - vectors, "model": meaning.MODEL} if before else None,
                 "files": len(files), "bytes": sum(f.stat().st_size for f in files)}
        (draft / "data" / "build.json").write_text(json.dumps(build, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        if out.exists():
            old = out.with_name(out.name + ".old")
            if old.exists():
                shutil.rmtree(old)
            out.rename(old)
            draft.rename(out)
            shutil.rmtree(old)
        else:
            draft.rename(out)
    except BaseException:
        shutil.rmtree(draft, ignore_errors=True)
        raise
    print(f"Published {build['records']:,} G-BA and HAS records to {out}")
    print(f"{build['files']} data files, {build['bytes'] / 1e6:.1f} MB; snapshot dated {build['snapshot']}.")
    for c in coverage:
        print(f"  {c['agency']}: {c['rows']:,} records, {c['detailed_rows']} with detailed economics")
    print(f"English (machine translation) for {english_records:,} records, {english_bytes / 1e6:.1f} MB loaded only on request.")
    if build["meaning"] and build["meaning"]["missing"]:
        print(f"Meaning search: {build['meaning']['records']:,} records kept their vectors; {build['meaning']['missing']:,} new or changed "
              "records have none until you run tools/build_vectors.py.")
    elif build["meaning"]:
        print(f"Meaning search: all {build['meaning']['records']:,} records have vectors.")
    else:
        print("Meaning search: no vectors yet (site/README.md says how to switch it on).")
    print("Next: commit site/public and push. Cloudflare Pages deploys it.")


if __name__ == "__main__":
    main()
