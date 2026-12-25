"""Upgrade your Emanica database to version 2 (the five new sources), in one go.

    py -3 Emanica\\tools\\upgrade_database.py --europe "$HOME\\Downloads\\Emanica-Europe.zip"

1. reads your database and writes an upgraded copy, with the 4,489 new records
   added by the Emanica-Europe package's own tool (tools/expand.py), keeping every
   edit you have made;
2. brings the HAS economics up to date in that copy (sync_has_econ.py), so the
   public site keeps all of them;
3. puts the copy at Emanica-data\\emanica.db in your home folder, outside OneDrive,
   where Start-Windows.bat looks first. An older file there is kept beside it as
   emanica-v1-backup-<date>.db; a database elsewhere (such as the repo folder) is
   left untouched.

Your current database is only read. If Windows will not let go of the old file at
the last step, the upgraded copy waits as emanica-v2-ready.db: restart the computer,
then run this again with --finish.
"""
import argparse, datetime, os, pathlib, shutil, sqlite3, subprocess, sys, tempfile, time, zipfile

HERE = pathlib.Path(__file__).resolve()
NEEDED = ["Emanica/store.py", "Emanica/tools/expand.py", "Emanica/tools/migrate.py", "Emanica/tools/markets.json.gz"]
DATA = pathlib.Path.home() / "Emanica-data"
TARGET, READY = DATA / "emanica.db", DATA / "emanica-v2-ready.db"
TRIES = int(os.environ.get("EMANICA_SWAP_TRIES", 15))


class Locked(Exception):
    pass


def find_database(given):
    for p in (given, os.environ.get("EMANICA_DB"), TARGET, HERE.parents[1] / "emanica.db"):
        if p and pathlib.Path(p).expanduser().is_file():
            return pathlib.Path(p).expanduser().resolve()
    raise SystemExit("Could not find your emanica.db. Pass it with --db \"<path to emanica.db>\".")


def europe_tools(source, work):
    """The package's expand.py, from the zip itself or an extracted folder."""
    source = pathlib.Path(source).expanduser().resolve()
    if source.is_file() and source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as z:
            missing = [n for n in NEEDED if n not in z.namelist()]
            if missing:
                raise SystemExit(f"{source.name} is not the Emanica-Europe package (missing {missing[0]}).")
            for n in NEEDED:
                target = work / n
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(n))
        return work / "Emanica" / "tools" / "expand.py"
    for root in (source, source / "Emanica"):
        if (root / "tools" / "expand.py").is_file() and (root / "tools" / "markets.json.gz").is_file():
            return root / "tools" / "expand.py"
    raise SystemExit(f"No Emanica-Europe package at {source}. Give the zip you downloaded, or its extracted folder.")


def version(db):
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as c:
        return c.execute("PRAGMA user_version").fetchone()[0]


def run(step, args):
    print(f"\n{step}", flush=True)
    result = subprocess.run([sys.executable, *map(str, args)])
    if result.returncode:
        raise SystemExit(f"Stopped: {step.split(': ', 1)[-1].rstrip('.…')} did not finish (see above). Your database is unchanged.")


def swap_in(new, target):
    """Put `new` at `target`; an existing file there becomes a dated backup. Retries while
    Windows holds the old file (an antivirus scan or a sync can, for a moment)."""
    stamp, n = datetime.date.today().isoformat(), 1
    backup = target.with_name(f"emanica-v1-backup-{stamp}.db")
    while backup.exists():
        n += 1
        backup = target.with_name(f"emanica-v1-backup-{stamp}-{n}.db")
    moved, error = False, None
    for attempt in range(TRIES):
        try:
            if target.exists():
                target.rename(backup)
                moved = True
                for extra in ("-wal", "-shm"):          # an unclosed journal belongs with the old file
                    side = target.with_name(target.name + extra)
                    if side.exists():
                        side.rename(backup.with_name(backup.name + extra))
            new.rename(target)
            return backup if moved else None
        except OSError as e:
            error = e
            if attempt == 0:
                print("Windows is still holding the old database file; waiting for it to let go…", flush=True)
            time.sleep(2)
    raise Locked(error)


def finish():
    if not READY.is_file():
        raise SystemExit(f"Nothing to finish: there is no {READY.name} in {DATA}.")
    try:
        backup = swap_in(READY, TARGET)
    except Locked as e:
        raise SystemExit(f"Windows still has {TARGET} open ({e}). Close every Emanica window and DB Browser, "
                         "or restart the computer, then run this again with --finish.")
    report(TARGET, backup)


def report(db, backup):
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as c:
        counts = dict(c.execute("SELECT agency, count(*) FROM appraisals GROUP BY agency"))
    print(f"\nDone. {db} now holds {sum(counts.values()):,} records: " +
          ", ".join(f"{k} {v:,}" for k, v in sorted(counts.items())) + ".")
    if backup:
        print(f"The previous database is kept as {backup.name} in the same folder. Delete it once you are happy.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--europe", help="Emanica-Europe.zip, or the folder it was extracted to")
    p.add_argument("--db", default=None, help="your emanica.db (default: EMANICA_DB, else Emanica-data in your home folder)")
    p.add_argument("--finish", action="store_true", help="put a waiting emanica-v2-ready.db in place (after a restart)")
    a = p.parse_args()
    if a.finish:
        return finish()
    if not a.europe:
        p.error("give --europe with the Emanica-Europe zip (or --finish)")
    db = find_database(a.db)
    print(f"Your database: {db}")
    current = version(db)
    if current == 2:
        raise SystemExit("This database is already version 2, with the five new sources. Nothing to do.")
    if current != 1:
        raise SystemExit(f"Unexpected database version {current}.")
    DATA.mkdir(exist_ok=True)
    if shutil.disk_usage(DATA).free < 2.6 * db.stat().st_size:
        raise SystemExit(f"Not enough free space in {DATA}: about {2.6 * db.stat().st_size / 1e6:,.0f} MB is needed.")
    building = DATA / "emanica-v2-building.db"
    for leftover in (building, READY):
        leftover.unlink(missing_ok=True)          # from an earlier attempt that stopped
    with tempfile.TemporaryDirectory() as tmp:
        expand = europe_tools(a.europe, pathlib.Path(tmp))
        try:
            run("1 of 3: adding the five new sources to a copy of your database…", [expand, db, building])
            run("2 of 3: bringing the HAS economics up to date in the copy…", [HERE.with_name("sync_has_econ.py"), "--db", building, "--out", READY])
        finally:
            building.unlink(missing_ok=True)
    if not READY.is_file() or version(READY) != 2:
        raise SystemExit("Stopped: the upgraded copy is missing. Your database is unchanged.")
    print(f"\n3 of 3: putting the upgraded database in {DATA}…", flush=True)
    # clinical.sqlite belongs beside the database (endpoint tables for the Explorer and the site)
    clinical = db.with_name("clinical.sqlite")
    if clinical.is_file() and not (DATA / "clinical.sqlite").is_file():
        shutil.copy2(clinical, DATA / "clinical.sqlite")
    try:
        backup = swap_in(READY, TARGET)
    except Locked as e:
        raise SystemExit(f"\nThe upgraded database is ready as {READY}, but Windows still has {TARGET} open ({e}).\n"
                         "Close every Emanica window and DB Browser, or restart the computer, then run:\n"
                         "    py -3 Emanica\\tools\\upgrade_database.py --finish")
    report(TARGET, backup)
    if db != TARGET:
        print(f"Your old database at {db} was only read, and is unchanged. Start-Windows.bat now uses the one in {DATA}.")
        env = os.environ.get("EMANICA_DB")
        if env and pathlib.Path(env).expanduser().resolve() != TARGET:
            print(f"EMANICA_DB still points at {env}: set it to {TARGET}, or remove it.")


if __name__ == "__main__":
    main()
