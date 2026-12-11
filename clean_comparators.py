import argparse
import collections
import json
import re
import sys

JOIN = re.compile(r"\s+plus\s+|\s*\+\s*", re.I)

# Above this many active ingredients, a "plus" chain is a list of
# alternatives that was welded together rather than a real regimen. R-CHOP
# is five, so the threshold sits above the largest combination anyone
# actually prescribes.
MAX_ACTIVES = 6

# Connectives only. Placebo and best supportive care belong nowhere near
# this list: they are two of the commonest comparators in HTA, and having
# them here silently deleted them from every appraisal that used one.
CARRIER = {"plus", "and", "with", "alone", "monotherapy", "therapy",
           "combination", "the"}


# Relative-clause and qualifier words that get swept up when a comparator
# is cut out of a sentence: "people for whom TNF-alpha inhibitors were
# contraindicated" becomes "Whom Tnf-Alpha Inhibitors", and "had prior
# TNF-alpha inhibitors" becomes "Prior Tnf-Alpha Inhibitors". Three
# spellings of one comparator, none of them a drug name.
LEADING = re.compile(
    r"^(?:whom|who|whose|which|that|had|has|have|prior|previous|previously|"
    r"received|receiving|taking|taken|on|after|following|given|used|using|"
    r"with|without|other|another|the|a|an|both|either|all|any|people|"
    r"patients|adults|those)\b[\s,]*", re.I)


def strip_qualifiers(name):
    """A comparator with the sentence scaffolding taken off its front."""
    text = " ".join(str(name or "").split())
    for _ in range(4):
        shorter = LEADING.sub("", text).strip(" ,;-")
        if shorter == text:
            break
        text = shorter
    return text


def actives(name):
    """The distinct active ingredients a regimen names."""
    return [p.strip() for p in JOIN.split(str(name or "")) if p.strip()]


def strip_intervention(name, intervention_tokens):
    """The comparator with the appraised drug taken out of it.

    A comparator is what the intervention was compared against, so the
    intervention appearing inside one means a list of alternatives was
    read as a combination - "filgotinib plus rituximab" is filgotinib and
    rituximab being compared, not a regimen anybody receives. Add-on
    designs are the exception and are left alone, because there the
    comparator is the backbone without the intervention, which is what
    removing it already produces."""
    parts = actives(name)
    if len(parts) < 2:
        return name
    kept = [p for p in parts
            if not (set(re.findall(r"[a-z]{4,}", p.lower()))
                    & intervention_tokens)]
    if not kept or len(kept) == len(parts):
        return name if kept else ""
    return " plus ".join(kept)


def split_collapsed(name):
    """One welded chain back into the alternatives it was built from."""
    parts = actives(name)
    if len(parts) < MAX_ACTIVES:
        return [name]
    return parts


def clean_entry(name, intervention_tokens):
    """[] when the entry should be dropped, else the comparators it means."""
    stripped = strip_intervention(strip_qualifiers(name),
                                  intervention_tokens)
    if not stripped.strip():
        return []
    out = []
    for piece in split_collapsed(stripped):
        text = strip_qualifiers(" ".join(str(piece).split()).strip(" ;,"))
        if not text:
            continue
        words = set(re.findall(r"[a-z]{4,}", text.lower()))
        if words and words <= CARRIER:
            continue
        if text not in out:
            out.append(text)
    return out


def tokens_for(generic):
    """The intervention's own words, for the contamination test."""
    return {w for w in re.findall(r"[a-z]{4,}", str(generic or "").lower())
            if w not in CARRIER}


def main():
    ap = argparse.ArgumentParser(
        description="Audit or repair comparators that swept the appraised "
                    "drug into their own comparator list.")
    ap.add_argument("--store", default="nice_comparators.json")
    ap.add_argument("--out", default="",
                    help="Write the repaired store here. Omit to audit "
                         "only and change nothing.")
    args = ap.parse_args()

    sys.path.insert(0, ".")
    import pico_simulator as sim
    frame = sim.load()["nice"]
    generic = {}
    for aid, name in zip(frame["appraisal_id"].astype(str),
                         frame["generic_name"].astype(str)):
        generic.setdefault(aid.strip().upper(), name)

    with open(args.store, encoding="utf-8") as fh:
        store = json.load(fh)

    log = collections.Counter()
    examples, repaired = [], {}
    for aid, entries in store.items():
        tokens = tokens_for(generic.get(str(aid).strip().upper(), ""))
        kept = []
        for entry in entries:
            name = entry.get("comparator", "")
            log["entries"] += 1
            if len(actives(name)) >= MAX_ACTIVES:
                log["over_long"] += 1
            cleaned = clean_entry(name, tokens) if tokens else [name]
            if cleaned != [name]:
                log["changed"] += 1
                if len(examples) < 12:
                    examples.append((aid, name, cleaned))
            if not cleaned:
                log["dropped"] += 1
            for text in cleaned:
                item = dict(entry)
                item["comparator"] = text
                kept.append(item)
        repaired[aid] = kept

    print(f"{log['entries']} comparator entries across {len(store)} "
          f"appraisals")
    print(f"{log['changed']} changed, {log['dropped']} dropped entirely, "
          f"{log['over_long']} had {MAX_ACTIVES}+ actives before cleaning")
    print("\nExamples:")
    for aid, before, after in examples:
        print(f"\n  {aid}")
        print(f"    before: {before[:150]}")
        print(f"    after : {after}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(repaired, fh, ensure_ascii=False, indent=1)
        print(f"\nWritten to {args.out}")
    else:
        print("\nAudit only. Re-run with --out to write a repaired store.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
