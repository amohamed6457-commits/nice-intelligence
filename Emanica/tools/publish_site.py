"""Build the public Explorer for Cloudflare Pages in site/public.

Copies the Explorer's page, scripts and styles from emanica/web, marks the page
as the static public version, and writes the G-BA and HAS data snapshot from
the database into site/public/data. NICE is left out, and so is the database
manager: the public site is read-only. The database never leaves your computer.

The sources added in database versions 2 and 3 (Spain, Italy, the Netherlands,
Belgium; Poland, Portugal, Denmark) are for pilot access: the site shows them
locked, with their record counts, and publishes the records themselves only
encrypted, once at least one access password exists (tools/site_access.py).
Without one, they are left out. The evidence read from their PDFs
(tools/import_evidence.py) travels inside the same encrypted files.

    py -3 emanica/tools/publish_site.py

Then commit site/public and push; Cloudflare Pages deploys it.
"""
import argparse, contextlib, datetime, gzip, io, json, os, pathlib, re, shutil, sqlite3, stat, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve()
EMANICA = HERE.parents[1]
sys.path.insert(0, str(EMANICA))
sys.path.insert(0, str(HERE.parent))

WEB = EMANICA / "web"
# The Explorer only: database.html, database.js and database.css are the local manager.
PAGES = ["index.html", "style.css", "analysis.css", "summary.css", "appraisal.css", "gate.js", "icons.js",
         "records.js", "vocabulary.js", "screening.js", "pico.js", "vault.js", "quota.js", "exchange.js", "figures.js", "economics.js", "history.js", "reasons.js",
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
    catalog["locked"], catalog["marketsDate"] = pilot_counts(db)   # for the locked buttons; no records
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


def patiently(step, tries=10):
    """Run a folder rename again for a while if Windows refuses it: OneDrive, an antivirus or
    an Explorer window can hold a folder for a moment."""
    for attempt in range(tries):
        try:
            return step()
        except FileExistsError:
            raise
        except OSError:
            if attempt == tries - 1:
                raise
            if attempt == 0:
                print("Waiting for another program (usually OneDrive) to let go of the folder...", flush=True)
            time.sleep(1.5)


def remove_tree(path, tries=10):
    """Delete a folder; True once it is gone. Clears read-only flags, and tries again for a
    while, since OneDrive, an antivirus or an Explorer window can hold a folder for a moment."""
    def clear(func, p, exc):
        if func in (os.rmdir, os.unlink, os.remove):
            try:
                os.chmod(p, stat.S_IWRITE)
                func(p)
            except OSError:
                pass                               # left for the next pass
    option = {"onexc": clear} if sys.version_info >= (3, 12) else {"onerror": lambda f, p, e: clear(f, p, e[1])}
    for attempt in range(tries):
        try:
            shutil.rmtree(path, **option)
        except OSError:
            pass
        if not path.exists():
            return True
        if attempt == 0:
            print(f"Waiting for another program (usually OneDrive) to let go of {path.name}...", flush=True)
        if attempt < tries - 1:
            time.sleep(1.5)
    return False


def clear_leftovers(out):
    """Delete the previous copies (public.old, public.old-2, ...) that earlier runs could not;
    returns the ones another program still holds."""
    ours = re.compile(re.escape(out.name) + r"\.old(-\d+)?")
    return [p for p in sorted(out.parent.glob(out.name + ".old*"))
            if ours.fullmatch(p.name) and p.is_dir() and not remove_tree(p, tries=3)]


def spare_name(out):
    old, n = out.with_name(out.name + ".old"), 2
    while old.exists():
        old, n = out.with_name(f"{out.name}.old-{n}"), n + 1
    return old


def pilot_counts(db):
    """{agency: records} of the pilot sources, and their compilation date; empty for a version 1 database."""
    if db.execute("PRAGMA user_version").fetchone()[0] not in (2, 3):
        return {}, ""
    import explorer
    from store import MARKETS
    counts = {a: n for a, n in db.execute("SELECT agency, count(*) FROM search_catalog GROUP BY agency") if a in MARKETS}
    return counts, explorer.markets_date(db)


def write_pilot(db, folder, keys):
    """The pilot sources' records, encrypted for vault.js: vault-catalog.bin and vault-<n>.bin
    hold a 12-byte IV and the AES-256-GCM ciphertext of the gzip'd JSON, with the file's
    name as associated data; vault.json holds one wrapped copy of the data key per access
    password. Returns (records, evidence items, records with evidence) written; (0, 0, 0)
    without a version 2 or 3 database or a password.

    Each file's IV is derived from the data key, its name and its content, so a file whose
    content has not changed comes out byte for byte the same, and git stores nothing new
    for it; different content always gets a different IV."""
    import base64, hashlib, hmac, explorer, site_access
    from collections import Counter
    from store import compact
    ring = site_access.load(keys)
    if db.execute("PRAGMA user_version").fetchone()[0] not in (2, 3) or not ring or not ring["slots"]:
        return 0, 0, 0
    data_key = base64.b64decode(ring["data_key"])
    seal = site_access.aesgcm()(data_key)
    def write(name, obj):
        body = gzip.compress(compact(obj).encode("utf-8"), mtime=0)
        iv = hmac.new(data_key, b"emanica-vault-iv\0" + name.encode("ascii") + b"\0" + hashlib.sha256(body).digest(),
                      hashlib.sha256).digest()[:12]
        (folder / f"{name}.bin").write_bytes(iv + seal.encrypt(iv, body, name.encode("ascii")))
    rows = explorer.market_rows(db, Counter(), Counter(), 0)
    parts, items, with_evidence = {}, 0, 0
    for r in rows:
        d = explorer.detail(db, r["ref"])
        parts.setdefault(r["part"], {})[r["id"]] = d
        if d.get("evidence"):
            items += len(d["evidence"]["items"])
            with_evidence += 1
    write("vault-catalog", {"rows": rows})
    for n, chunk in parts.items():
        write(f"vault-{n}", chunk)
    meta = {"v": 1, "iterations": ring["iterations"], "records": len(rows), "parts": len(parts),
            "slots": [{k: s[k] for k in ("salt", "iv", "key")} for s in ring["slots"]]}
    (folder / "vault.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    return len(rows), items, with_evidence


def check_pilot(folder):
    """Every pilot file is ciphertext, and vault.json holds only the wrapped keys."""
    for f in folder.glob("vault-*.bin"):
        data = f.read_bytes()
        try:
            gzip.decompress(data)
            readable = True
        except (OSError, EOFError, ValueError):
            readable = False
        if readable or len(data) < 29 or any(m in data for m in (b'"agency"', b'"rows"', b'"quote"', b"AEMPS-", b"INAMI", b"AOTMiT")):
            raise SystemExit(f"Refusing to publish: {f.name} is not encrypted.")
    v = folder / "vault.json"
    if v.exists() and set(json.loads(v.read_text(encoding="utf-8"))) - {"v", "iterations", "records", "parts", "slots"}:
        raise SystemExit("Refusing to publish: vault.json holds more than the wrapped keys.")


def audit(folder):
    """G-BA and HAS only, nothing from IQWiG or NICE, record links to the two agencies only.
    The pilot files (vault-*) are ciphertext and checked by check_pilot()."""
    catalog = json.loads(gzip.decompress((folder / "catalog.bin").read_bytes()))
    agencies = sorted({r["agency"] for r in catalog["rows"]})
    if not set(agencies) <= {"G-BA", "HAS"}:
        raise SystemExit(f"Refusing to publish: the catalogue holds {agencies}.")
    bad = [r["id"] for r in catalog["rows"] if r.get("url") and re.match(r"https://([^/]+)", r["url"]).group(1) not in ALLOWED_LINKS]
    if bad:
        raise SystemExit(f"Refusing to publish: {len(bad)} record links lead outside the G-BA and HAS sites, e.g. {bad[:3]}.")
    hosts = {}
    for f in folder.glob("*.bin"):
        if f.name.startswith("vault-"):
            continue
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
    p.add_argument("--keys", type=pathlib.Path, default=None, help="the access key file (default: site-access.json beside the database)")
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
    held = clear_leftovers(out)             # what earlier runs could not delete

    draft = pathlib.Path(tempfile.mkdtemp(prefix="public-", dir=out.parent))
    draft.chmod(0o755)                      # mkdtemp makes it private; the site is meant to be read
    try:
        (draft / "data").mkdir()
        with opened(db_path) as db:
            db.execute("BEGIN")
            english_records, english_bytes = write_data(db, draft / "data")
            pilot, evidence_items, evidence_records = write_pilot(db, draft / "data", a.keys)
            locked, markets_asof = pilot_counts(db)
            sync = db.execute("SELECT value FROM metadata WHERE key='has_econ_sync'").fetchone()
            coverage = [dict(r) for r in db.execute("SELECT * FROM coverage_by_agency WHERE agency IN ('G-BA','HAS')")]
            try:    # tools/locate_committee_quotes.py: the pages quotes cite
                quoted = db.execute("SELECT count(*),sum(page IS NOT NULL),count(DISTINCT CASE WHEN page IS NOT NULL THEN appraisal_id END) FROM quote_pages").fetchone()
            except sqlite3.OperationalError:
                quoted = None
        catalog, agencies = audit(draft / "data")
        check_pilot(draft / "data")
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
                 "quote_pages": {"sentences": quoted[0], "located": quoted[1] or 0, "records": quoted[2]} if quoted else None,
                 "meaning": {"records": vectors, "missing": len(texts) - vectors, "model": meaning.MODEL} if before else None,
                 "pilot": {"sources": locked, "compiled": markets_asof, "encrypted": pilot,
                           "evidence": {"items": evidence_items, "records": evidence_records}} if locked else None,
                 "files": len(files), "bytes": sum(f.stat().st_size for f in files)}
        (draft / "data" / "build.json").write_text(json.dumps(build, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        if out.exists():
            old = spare_name(out)
            try:
                patiently(lambda: out.rename(old))
            except OSError as e:
                raise SystemExit(f"Windows would not let me move {out} aside ({e.strerror or e}). Nothing was changed. "
                                 "Another program is using it, usually OneDrive or an open Explorer window: "
                                 "close the window or pause OneDrive, then run this again.") from None
            try:
                patiently(lambda: draft.rename(out))
            except BaseException as e:
                try:
                    patiently(lambda: old.rename(out))      # put the last publish back
                except OSError:
                    raise SystemExit(f"Windows would not let me move the new build into place, nor put the last one back. "
                                     f"Rename {old} to {out.name} yourself, then run this again.") from None
                if isinstance(e, OSError):
                    raise SystemExit(f"Windows would not let me move the new build into place ({e.strerror or e}). The site "
                                     "folder is back as it was. Another program is using it, usually OneDrive or an open "
                                     "Explorer window: close the window or pause OneDrive, then run this again.") from None
                raise
            if not remove_tree(old):
                held.append(old)
        else:
            patiently(lambda: draft.rename(out))
    except BaseException:
        shutil.rmtree(draft, ignore_errors=True)
        raise
    print(f"Published {build['records']:,} G-BA and HAS records to {out}")
    print(f"{build['files']} data files, {build['bytes'] / 1e6:.1f} MB; snapshot dated {build['snapshot']}.")
    for c in coverage:
        print(f"  {c['agency']}: {c['rows']:,} records, {c['detailed_rows']} with detailed economics")
    print(f"English (machine translation) for {english_records:,} records, {english_bytes / 1e6:.1f} MB loaded only on request.")
    if quoted and quoted[0]:
        print(f"Committee quotes: {quoted[1] or 0:,} of {quoted[0]:,} sentences cite the page of the opinion or Tragende Gründe "
              f"they were found on ({quoted[2]:,} records); the rest link the document with 'page not located'.")
    else:
        print("Committee quotes: no pages located yet, so quotes link the opinion or Tragende Gründe PDF without a page. "
              "Run tools/locate_committee_quotes.py, then publish again.")
    if build["meaning"] and build["meaning"]["missing"]:
        print(f"Meaning search: {build['meaning']['records']:,} records kept their vectors; {build['meaning']['missing']:,} new or changed "
              "records have none until you run tools/build_vectors.py.")
    elif build["meaning"]:
        print(f"Meaning search: all {build['meaning']['records']:,} records have vectors.")
    else:
        print("Meaning search: no vectors yet (site/README.md says how to switch it on).")
    if locked and pilot:
        print(f"Pilot access: {pilot:,} records from {len(locked)} agencies, encrypted; your access password unlocks them on the site.")
        if evidence_items:
            print(f"  with {evidence_items:,} evidence items read from their PDFs, for {evidence_records:,} records, inside the same encrypted files.")
    elif locked:
        print(f"Pilot access: {sum(locked.values()):,} records from {len(locked)} agencies shown as locked, and not published. "
              "To unlock them for yourself: py -3 emanica\\tools\\site_access.py add owner, then publish again.")
    if held:
        print(f"Note: {', '.join(p.name for p in held)} in {out.parent} could not be deleted yet; another program, "
              "usually OneDrive, is holding it. It is not part of the site and git ignores it. The next publish "
              "tries again, or delete it yourself later.")
    print("Next: commit site/public and push. Cloudflare Pages deploys it.")


if __name__ == "__main__":
    main()
