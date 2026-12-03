import argparse
import random
import re
import sys
from math import sqrt

import pandas as pd

import pico_simulator as P

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STOP = {"und", "oder", "mit", "der", "die", "das", "den", "des", "dem", "ein",
        "eine", "einer", "einem", "von", "im", "in", "bei", "zur", "zum",
        "nach", "unter", "als", "fuer", "für", "the", "and", "or", "with",
        "of", "a", "an", "to", "patienten", "patientinnen", "therapie",
        "behandlung", "berücksichtigung", "individuelle", "individueller"}


def tokens(text):
    key = P.comparator_key(text)
    return {t for t in key.split() if len(t) > 3 and t not in STOP}


def hit(truth, predicted):
    """A prediction counts when it names the same therapy. Compared on
    distinctive tokens rather than exact strings, because the same zVT is
    written many ways across resolutions."""
    a = tokens(truth)
    if not a:
        return False
    for guess in predicted:
        b = tokens(guess)
        if not b:
            continue
        if a <= b or b <= a:
            return True
        overlap = len(a & b) / len(a | b)
        if overlap >= 0.5:
            return True
    return False


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=60)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--show", type=int, default=6)
    args = ap.parse_args()

    data = P.load()
    gba = data["gba"]
    pool = gba[gba.comparator_therapy.notna()
               & (gba.comparator_therapy.astype(str).str.strip() != "")
               & gba.appraised_indication.notna()].copy()
    print(f"{len(pool):,} G-BA subgroups have both a zVT and an indication")

    random.seed(args.seed)
    picked = pool.sample(min(args.sample, len(pool)),
                         random_state=args.seed)

    hits = 0
    misses = []
    for _, row in picked.iterrows():
        truth = str(row.comparator_therapy)
        # Every subgroup of this appraisal is removed, so the answer cannot
        # be read back out of the molecule's own record.
        held = gba[gba.appraisal_id != row.appraisal_id]
        local = dict(data)
        local["gba"] = held
        report = P.simulate(local, {}, drug=None,
                            indication=str(row.appraised_indication),
                            top=args.top)
        guesses = [r["comparator"] for r in report.get("comparator_gba", [])
                   if not r.get("self")][:args.top]
        if hit(truth, guesses):
            hits += 1
        else:
            misses.append((row.appraised_indication, truth, guesses))

    n = len(picked)
    lo, hi = wilson(hits, n)
    print(f"\nzVT recovered in the top {args.top}: {hits}/{n} = "
          f"{hits / n:.0%}   95% CI {lo:.0%}-{hi:.0%}")
    print("(the appraisal itself is excluded, so this is prediction from "
          "precedent alone)")

    if misses:
        print(f"\n{len(misses)} misses - first {args.show}:")
        for ind, truth, guesses in misses[:args.show]:
            print(f"\n  indication : {str(ind)[:86]}")
            print(f"  actual zVT : {truth[:86]}")
            print(f"  predicted  : {guesses[0][:80] if guesses else '(nothing)'}")


if __name__ == "__main__":
    main()
