"""Access passwords for pilot access on the public site.

The sources added in database versions 2 and 3 (Spain's AEMPS and Ministry of Health,
Italy's AIFA, the Netherlands' ZIN, Belgium's INAMI-RIZIV; Poland's AOTMiT, Portugal's
INFARMED, Denmark's Medicinrådet), with the evidence read from their documents, are
published only encrypted (AES-256-GCM) under a random data key. Each password added here keeps its own
copy of that key, wrapped with a key derived from the password (PBKDF2-SHA256), so any
one of them unlocks the records in a browser. Passwords are never stored. The keys live
in site-access.json beside your database, never in the repository: keep it as private
as the database.

    py -3 emanica\\tools\\site_access.py add owner            your own password
    py -3 emanica\\tools\\site_access.py add "GMAS pilot"     a password for a pilot client
    py -3 emanica\\tools\\site_access.py list
    py -3 emanica\\tools\\site_access.py check                which name a password belongs to
    py -3 emanica\\tools\\site_access.py remove "GMAS pilot"  --rotate

Then publish (tools/publish_site.py), commit site and push: a change applies from the
next deployment. A removed password stops working then. Add --rotate when removing one
to change the data key as well (it asks for the passwords you keep), so a browser that
unlocked with the removed password cannot read later publishes either.

Needs the cryptography package once:  py -3 -m pip install cryptography
"""
import argparse, base64, datetime, getpass, hashlib, json, os, pathlib, sys, unicodedata

HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from store import DB

ITERATIONS = 600_000            # PBKDF2-SHA256, as OWASP advises; vault.js reads it from vault.json
WRAP = b"emanica-pilot-key"     # associated data of every wrapped key
MIN_LENGTH = 12


def aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise SystemExit("This needs the cryptography package. Install it once:  py -3 -m pip install cryptography")
    return AESGCM


def default_path():
    return DB.with_name("site-access.json")


def inside_repository(path):
    return any((p / ".git").exists() for p in path.resolve().parents)


def load(path=None):
    """The key file, or None when no password has been added yet."""
    path = pathlib.Path(path or default_path())
    if not path.is_file():
        return None
    ring = json.loads(path.read_text(encoding="utf-8"))
    if ring.get("v") != 1 or len(base64.b64decode(ring["data_key"])) != 32:
        raise SystemExit(f"{path} is not a key file this version can read.")
    return ring


def save(path, ring):
    path = pathlib.Path(path)
    if inside_repository(path):
        raise SystemExit(f"Refusing to keep access keys inside a git repository ({path}). Point EMANICA_DB at your "
                         "database outside the repository (for example C:\\Users\\you\\Emanica-data), or pass --keys.")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ring, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def kek(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFC", password).encode("utf-8"), salt, iterations, 32)


def wrap(data_key, password, iterations=ITERATIONS):
    salt, iv = os.urandom(16), os.urandom(12)
    sealed = aesgcm()(kek(password, salt, iterations)).encrypt(iv, data_key, WRAP)
    b = lambda x: base64.b64encode(x).decode("ascii")
    return {"salt": b(salt), "iv": b(iv), "key": b(sealed)}


def unwrap(slot, password, iterations):
    from cryptography.exceptions import InvalidTag
    d = lambda k: base64.b64decode(slot[k])
    try:
        return aesgcm()(kek(password, d("salt"), iterations)).decrypt(d("iv"), d("key"), WRAP)
    except InvalidTag:
        return None


def owner_of(ring, password):
    for slot in ring["slots"]:
        if unwrap(slot, password, ring["iterations"]):
            return slot["name"]
    return None


def ask(prompt, confirm=False):
    password = getpass.getpass(prompt)
    if confirm:
        if len(password) < MIN_LENGTH:
            raise SystemExit(f"Use at least {MIN_LENGTH} characters: a passphrase of three or four words works well.")
        if getpass.getpass("Type it again: ") != password:
            raise SystemExit("The two entries differ. Nothing was changed.")
    return password


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--keys", type=pathlib.Path, default=None, help="the key file (default: site-access.json beside the database)")
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("add", help="add an access password"); a.add_argument("name")
    sub.add_parser("list", help="list the access passwords by name")
    sub.add_parser("check", help="say which name a password belongs to")
    r = sub.add_parser("remove", help="remove an access password"); r.add_argument("name")
    r.add_argument("--rotate", action="store_true", help="also change the data key (asks for the passwords you keep)")
    args = p.parse_args()
    path = (args.keys or default_path()).resolve()
    ring = load(path)
    now = datetime.date.today().isoformat()

    if args.command == "add":
        name = args.name.strip()[:60]
        if not name:
            raise SystemExit("Give the password a name, such as owner.")
        if ring and any(s["name"].lower() == name.lower() for s in ring["slots"]):
            raise SystemExit(f"There is already a password named {name!r}. Remove it first, or choose another name.")
        password = ask(f"New access password for {name!r}: ", confirm=True)
        if ring and (taken := owner_of(ring, password)):
            raise SystemExit(f"That password is already in use for {taken!r}. Choose a different one.")
        if not ring:
            ring = {"v": 1, "iterations": ITERATIONS, "data_key": base64.b64encode(os.urandom(32)).decode("ascii"), "slots": []}
        ring["slots"].append({"name": name, "added": now, **wrap(base64.b64decode(ring["data_key"]), password, ring["iterations"])})
        save(path, ring)
        print(f"Added {name!r} ({len(ring['slots'])} access password{'s' if len(ring['slots']) != 1 else ''}), kept in {path}.")
        print("Next: py -3 emanica\\tools\\publish_site.py, then commit site and push.")
    elif args.command == "list":
        if not ring or not ring["slots"]:
            print("No access passwords yet. Add yours with:  py -3 emanica\\tools\\site_access.py add owner")
        for s in (ring or {}).get("slots", []):
            print(f"  {s['name']}  (added {s.get('added', '?')})")
    elif args.command == "check":
        if not ring:
            raise SystemExit("No access passwords yet.")
        name = owner_of(ring, ask("Access password: "))
        print(f"That password belongs to {name!r}." if name else "That password does not match any access password.")
    elif args.command == "remove":
        if not ring or not any(s["name"] == args.name for s in ring["slots"]):
            raise SystemExit(f"No access password named {args.name!r}.")
        kept = [s for s in ring["slots"] if s["name"] != args.name]
        if args.rotate:
            fresh = os.urandom(32)
            for s in kept:
                password = ask(f"Password for {s['name']!r} (to keep it working): ")
                if not unwrap(s, password, ring["iterations"]):
                    raise SystemExit(f"That is not the password for {s['name']!r}. Nothing was changed.")
                s.update(wrap(fresh, password, ring["iterations"]))
            ring["data_key"] = base64.b64encode(fresh).decode("ascii")
        ring["slots"] = kept
        save(path, ring)
        print(f"Removed {args.name!r}{' and changed the data key' if args.rotate else ''}. It stops working once you publish and push.")


if __name__ == "__main__":
    main()
