import argparse
import collections
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CANDIDATES = ["chapter_sections.json", "nice_chapters.json", "nice_chapters"]

COMPARATOR_CUE = re.compile(
    r"\bcompar(?:ator|ators|ed with|ison)\b|"
    r"\brelevant compar|\bcurrent (?:standard|practice|treatment)\b|"
    r"\bstandard of care\b|\bclinical pathway\b|\bplace in the (?:treatment )?"
    r"pathway\b|\bappropriate compar", re.I)

TA = re.compile(r"\b(TA\d{1,4})\b", re.I)


def walk(value, path=""):
    """Yields (path, key, text) for every string long enough to be prose,
    whatever shape the file turns out to have."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, f"{path}/{key}" if path else str(key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")
    elif isinstance(value, str) and len(value) > 200:
        yield path, value


def load(target):
    if os.path.isdir(target):
        blob = {}
        for name in sorted(os.listdir(target)):
            full = os.path.join(target, name)
            if not os.path.isfile(full):
                continue
            if name.lower().endswith(".json"):
                try:
                    with open(full, encoding="utf-8") as fh:
                        blob[name] = json.load(fh)
                except (OSError, ValueError) as exc:
                    print(f"  could not read {name}: {exc}")
            elif name.lower().endswith((".txt", ".html", ".htm", ".md")):
                try:
                    with open(full, encoding="utf-8", errors="replace") as fh:
                        blob[name] = fh.read()
                except OSError as exc:
                    print(f"  could not read {name}: {exc}")
        return blob
    with open(target, encoding="utf-8") as fh:
        return json.load(fh)


def describe(blob):
    if isinstance(blob, dict):
        keys = list(blob)
        print(f"top level: dict, {len(keys):,} keys")
        print(f"  first keys: {keys[:5]}")
        sample = blob[keys[0]] if keys else None
    elif isinstance(blob, list):
        print(f"top level: list, {len(blob):,} entries")
        sample = blob[0] if blob else None
    else:
        print(f"top level: {type(blob).__name__}")
        sample = blob
    if isinstance(sample, dict):
        print(f"  an entry has fields: {list(sample)[:14]}")
        for field, value in list(sample.items())[:14]:
            shown = str(value).replace("\n", " ")[:88]
            print(f"    {field:<22} {type(value).__name__:<6} {shown}")
    elif isinstance(sample, list) and sample:
        print(f"  an entry is a list of {type(sample[0]).__name__}")
        if isinstance(sample[0], dict):
            print(f"  its items have fields: {list(sample[0])[:14]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="")
    ap.add_argument("--show", type=int, default=6)
    args = ap.parse_args()

    target = args.file
    if not target:
        target = next((c for c in CANDIDATES if os.path.exists(c)), "")
    if not target:
        print("None of these are here: " + ", ".join(CANDIDATES))
        print("Pass the file or folder with --file.")
        return
    size = (os.path.getsize(target) if os.path.isfile(target)
            else sum(os.path.getsize(os.path.join(target, f))
                     for f in os.listdir(target)
                     if os.path.isfile(os.path.join(target, f))))
    print(f"reading {target} ({size / 1e6:.1f} MB)\n")

    blob = load(target)
    describe(blob)

    print("\nscanning every string over 200 characters...")
    texts = list(walk(blob))
    print(f"  {len(texts):,} prose strings")

    heads = collections.Counter()
    appraisals = set()
    with_cue = []
    for path, text in texts:
        leaf = path.split("/")[-1]
        heads[re.sub(r"\[\d+\]", "[]", leaf)] += 1
        found = TA.search(path) or TA.search(text[:400])
        if found:
            appraisals.add(found.group(1).upper())
        if COMPARATOR_CUE.search(text):
            with_cue.append((path, text))

    print(f"  {len(appraisals):,} distinct TA numbers seen")
    print("\n  commonest field the prose sits in:")
    for name, count in heads.most_common(10):
        print(f"    {count:>7,}  {name}")

    print(f"\n  {len(with_cue):,} strings mention a comparator "
          f"({len(with_cue) / max(1, len(texts)):.0%})")

    print(f"\nfirst {args.show} comparator sentences, so the parser can be "
          "written against the real wording:\n")
    shown = 0
    for path, text in with_cue:
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if COMPARATOR_CUE.search(sentence) and 60 < len(sentence) < 420:
                print(f"  [{path[:60]}]")
                print(f"    {sentence.strip()}\n")
                shown += 1
                break
        if shown >= args.show:
            break

    print("Send this output back and the extractor gets written against "
          "these shapes rather than a guess.")


if __name__ == "__main__":
    main()
