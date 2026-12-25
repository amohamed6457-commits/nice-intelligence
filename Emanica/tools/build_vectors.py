"""Embed the public site's records for meaning search in PICO screening.

Run it once the site has a Workers AI binding named AI (site/README.md), and again
after a publish that adds or changes records: publish_site.py keeps the vectors of
records whose text has not changed and tells you how many are missing.

    py -3 emanica/tools/build_vectors.py --site https://emanica.uk

It needs the site's ADMIN_KEY. If it is not set in the window ($env:ADMIN_KEY = "..."),
the tool looks for it in your browsers' history, in the address of the visitor list
(.../api/visitors?key=...), checks it with the site, and uses it without showing it.
--copy-key puts the key on your clipboard instead, to keep in a password manager.

It reads what the public site already shows (site/public/data), sends each record's
text to the site's own /api/embed, 50 at a time, and writes site/public/data/vectors.bin.
Then commit site and push. A run that stops part-way carries on where it left off.
"""
import argparse, base64, datetime, gzip, json, os, pathlib, re, shutil, sqlite3, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from array import array

HERE = pathlib.Path(__file__).resolve()
EMANICA = HERE.parents[1]
sys.path.insert(0, str(EMANICA))
import meaning

AGENT = "emanica-build-vectors/1.0"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SystemExit(f"The site redirected the request to {newurl}. Run again with --site {newurl.split('/api/')[0]}")


OPENER = urllib.request.build_opener(NoRedirect)


def embed(site, key, texts):
    body = json.dumps({"texts": texts}).encode("utf-8")
    req = urllib.request.Request(site + "/api/embed", data=body, method="POST", headers={
        "content-type": "application/json", "accept": "application/json", "x-admin-key": key, "user-agent": AGENT})
    for attempt in range(5):
        try:
            with OPENER.open(req, timeout=90) as res:
                out = json.loads(res.read())
            if out.get("model") != meaning.MODEL:
                raise SystemExit(f"The site embeds with {out.get('model')}, but this tool expects {meaning.MODEL}. Update the code on both sides.")
            vectors = out.get("vectors")
            if not isinstance(vectors, list) or len(vectors) != len(texts) or any(len(v) != meaning.DIMS for v in vectors):
                raise ValueError("unexpected answer")
            return vectors
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise SystemExit("The site answered 'not found'. Check that the code with site/functions/api/embed.js is deployed, "
                                 "that the Workers AI binding is named AI (then redeploy), and that ADMIN_KEY matches the site's secret.")
            if e.code in (400, 413):
                raise SystemExit(f"The site refused a batch ({e.code}). Try --batch 10.")
            if e.code == 403:
                raise SystemExit("Cloudflare refused the request (403). If Bot Fight Mode is on for the domain, switch it off while this runs.")
            wait = (2, 5, 15, 30, 60)[attempt]
            print(f"  the site answered {e.code}; trying again in {wait} s", flush=True)
        except (urllib.error.URLError, TimeoutError, ValueError, ConnectionError) as e:
            wait = (2, 5, 15, 30, 60)[attempt]
            print(f"  {getattr(e, 'reason', e)}; trying again in {wait} s", flush=True)
        time.sleep(wait)
    raise SystemExit("The site did not answer after five tries. Run the same command again later: finished batches are kept.")


NEW_KEY = """Make a new key instead. In this PowerShell window:

    $env:ADMIN_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'); $env:ADMIN_KEY | Set-Clipboard

That sets it for this window and puts it on your clipboard without showing it. Paste it
into your password manager, and in Cloudflare: Workers & Pages > your project > Settings >
Variables and Secrets > ADMIN_KEY > Edit, paste, tick Encrypt, Save. It applies from the
next deployment (your next push, or Deployments > Retry deployment). Then run this
command again in the same window. Your visitor-list address will use the new key."""


def history_keys(site):
    """Admin keys in this computer's browser history, newest first: the visitor list's
    address (.../api/visitors?key=...) on this site, a pages.dev address or an Emanica
    domain. Nothing else in the history is used, and nothing is changed: each history
    file is copied first."""
    host = urllib.parse.urlsplit(site).hostname
    local, roaming = os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")
    places = [("Chrome", local, "Google/Chrome/User Data"), ("Edge", local, "Microsoft/Edge/User Data"),
              ("Brave", local, "BraveSoftware/Brave-Browser/User Data"), ("Vivaldi", local, "Vivaldi/User Data"),
              ("Opera", roaming, "Opera Software")]
    found = []
    with tempfile.TemporaryDirectory() as tmp:
        def rows(db, sql, wal=False):
            copy = pathlib.Path(tmp, f"h{len(found)}-{abs(hash(str(db)))}.sqlite")
            try:
                shutil.copyfile(db, copy)
                if wal and pathlib.Path(str(db) + "-wal").is_file():
                    shutil.copyfile(str(db) + "-wal", str(copy) + "-wal")
                con = sqlite3.connect(copy)
                try:
                    return con.execute(sql).fetchall()
                finally:
                    con.close()
            except (OSError, sqlite3.Error):
                return []
        for browser, base, sub in places:
            if base and pathlib.Path(base, sub).is_dir():
                for db in pathlib.Path(base, sub).glob("*/History"):
                    for url, t in rows(db, "SELECT url, last_visit_time FROM urls WHERE url LIKE '%/api/visitors%key=%'"):
                        found.append(((t or 0) / 1e6 - 11644473600, browser, url))   # Chromium counts from 1601
        if roaming:
            for db in pathlib.Path(roaming, "Mozilla/Firefox/Profiles").glob("*/places.sqlite"):
                for url, t in rows(db, "SELECT url, last_visit_date FROM moz_places WHERE url LIKE '%/api/visitors%key=%'", wal=True):
                    found.append(((t or 0) / 1e6, "Firefox", url))
    keys, seen = [], set()
    for _, browser, url in sorted(found, key=lambda f: f[0], reverse=True):
        parts = urllib.parse.urlsplit(url)
        if not parts.path.rstrip("/").endswith("/api/visitors"):
            continue
        name = parts.hostname or ""
        if name != host and not name.endswith(".pages.dev") and "emanica" not in name:
            continue
        for k in urllib.parse.parse_qs(parts.query).get("key", []):
            if k.strip() and k.strip() not in seen:
                seen.add(k.strip())
                keys.append((browser, k.strip()))
    return keys


def key_works(site, key):
    """Whether the site accepts this admin key: its visitor list answers 'Not found' to any other."""
    req = urllib.request.Request(site + "/api/visitors?" + urllib.parse.urlencode({"key": key, "format": "csv"}),
                                 headers={"user-agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status == 200
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        if e.code == 503:          # right key; only the sign-in storage is missing
            return True
        raise SystemExit(f"The site answered {e.code} while checking the admin key. Try again in a minute.")
    except (urllib.error.URLError, TimeoutError) as e:
        raise SystemExit(f"Could not reach {site} ({getattr(e, 'reason', e)}). Use the address your site opens at.")


def admin_key(site):
    """The key set in this window, or else one found in the browser history; checked with the site."""
    key = os.environ.get("ADMIN_KEY", "").strip()
    if key and key_works(site, key):
        return key
    print(("The ADMIN_KEY set in this window is not the site's key" if key else "ADMIN_KEY is not set in this window") +
          ", so looking in your browser history for the visitor-list address (.../api/visitors?key=...). "
          "Nothing else there is used.", flush=True)
    keys = history_keys(site)
    if not keys:
        raise SystemExit("No visitor-list address with a key in this computer's browser history "
                         "(Chrome, Edge, Brave, Vivaldi, Opera, Firefox).\n\n" + NEW_KEY)
    for browser, key in keys[:10]:
        if key_works(site, key):
            print(f"Found it in {browser}'s history, and the site accepts it. It is not shown here.", flush=True)
            return key
    raise SystemExit(f"Found {len(keys)} key(s) in your browser history, but the site accepts none: "
                     "the key has been changed since.\n\n" + NEW_KEY)


def to_clipboard(text):
    for cmd in (["clip"], ["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except (OSError, subprocess.CalledProcessError):
            continue
    return False


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--site", required=True, help="the public site, e.g. https://emanica.uk")
    p.add_argument("--data", type=pathlib.Path, default=EMANICA.parent / "site" / "public" / "data", help="the published data folder")
    p.add_argument("--batch", type=int, default=50, help="records per request (at most 50)")
    p.add_argument("--rebuild", action="store_true", help="embed every record again, even unchanged ones")
    p.add_argument("--dry-run", action="store_true", help="count what would be sent, and send nothing")
    p.add_argument("--copy-key", action="store_true", help="find the admin key, check it, put it on the clipboard, and stop")
    a = p.parse_args()
    site = a.site.rstrip("/")
    if not (site.startswith("https://") or re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", site)):
        raise SystemExit("--site must start with https:// (the admin key must not travel unencrypted)")
    if a.copy_key:
        key = admin_key(site)
        if to_clipboard(key):
            print("Your admin key is on the clipboard (not shown here). Paste it into your password manager.")
        else:
            print("Could not reach the clipboard on this computer.")
        return
    key = "" if a.dry_run else admin_key(site)
    data = a.data.resolve()
    if not (data / "catalog.bin").is_file():
        raise SystemExit(f"No published data in {data}. Run tools/publish_site.py first.")

    texts = meaning.published(data)
    catalog = json.loads(gzip.decompress((data / "catalog.bin").read_bytes()))
    agencies = {r["agency"] for r in catalog["rows"]}
    if not agencies <= {"G-BA", "HAS"}:
        raise SystemExit(f"Refusing to send anything: the published data holds {sorted(agencies)}.")

    current = None if a.rebuild else meaning.read(data / meaning.FILE)
    records = dict(current["records"]) if current else {}
    todo = [i for i in texts if i not in records or records[i][0] != meaning.key(texts[i])]
    chars = sum(len(texts[i]) for i in todo)
    print(f"{len(texts):,} records; {len(texts) - len(todo):,} already embedded, {len(todo):,} to send "
          f"(about {chars / 3.5 / 1e6:.2f} million tokens, roughly {chars / 3.5 / 1e6 * 1841:,.0f} of the free 10,000 daily Workers AI neurons).")
    if a.dry_run or not todo:
        if not todo and current:
            n = meaning.write(data / meaning.FILE, current["cuts"], current["levels"], records, texts)
            print(f"Nothing to send: {n:,} records have vectors.")
        return

    # Finished batches go to a file in your temporary folder, never into the repository,
    # so a stopped run carries on where it left off. Deleted once the run completes.
    partial = pathlib.Path(tempfile.gettempdir()) / ("emanica-vectors-" + meaning.key(site + meaning.MODEL) + ".part")
    floats = {}
    if partial.is_file():
        for line in partial.read_text(encoding="utf-8").splitlines():
            ref, k, b = line.split("\t")
            if ref in texts and meaning.key(texts[ref]) == k:
                floats[ref] = array("f", base64.b64decode(b))
        if floats:
            print(f"Carrying on from an earlier run: {len(floats):,} records already done.")
    left = [i for i in todo if i not in floats]
    batch = max(1, min(50, a.batch))
    started = time.time()
    with partial.open("a", encoding="utf-8") as log:
        for n in range(0, len(left), batch):
            ids = left[n:n + batch]
            for ref, v in zip(ids, embed(site, key, [texts[i] for i in ids])):
                floats[ref] = array("f", v)
                log.write(f"{ref}\t{meaning.key(texts[ref])}\t{base64.b64encode(floats[ref].tobytes()).decode()}\n")
            log.flush()
            done = n + len(ids)
            if done % 1000 < batch or done == len(left):
                rate = done / max(1e-6, time.time() - started)
                mins = (len(left) - done) / rate / 60
                print(f"  {done:,} of {len(left):,} sent" + ("" if done == len(left) else ", under a minute left" if mins < 1 else f", about {mins:.0f} min left"), flush=True)

    if current:
        cuts, levels = current["cuts"], current["levels"]
    else:
        print("Fitting the two-bit code to all records…", flush=True)
        cuts, levels = meaning.fit([floats[i] for i in texts if i in floats])
    for ref in todo:
        records[ref] = (meaning.key(texts[ref]), meaning.encode(floats[ref], cuts))
    n = meaning.write(data / meaning.FILE, cuts, levels, records, texts)
    build = data / "build.json"
    if build.is_file():
        info = json.loads(build.read_text(encoding="utf-8"))
        info["meaning"] = {"records": n, "model": meaning.MODEL,
                           "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
        build.write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    partial.unlink(missing_ok=True)
    size = (data / meaning.FILE).stat().st_size
    print(f"Done: {n:,} of {len(texts):,} records have vectors ({size / 1e6:.1f} MB, loaded only when PICO screening is used).")
    print("Next: commit site and push. Then open the Explorer at /#meaning-check to see how it does.")


if __name__ == "__main__":
    main()
