import extract_has_design as ex

# Wording patterned on real Commission de la Transparence avis. Both the
# accented and unaccented forms are tested, because extracted PDF text
# loses accents often enough that an extractor which needs them returns
# nothing for a large slice of the corpus.
CASES = [
    {
        "name": "randomised double-blind against placebo",
        "text": "L'étude ASCEND-4 est un essai clinique randomisé, "
                "en double aveugle, contre placebo, mené chez 376 "
                "patients inclus dans 23 centres.",
        "designs": {"Randomised controlled trial", "Double-blind",
                    "Placebo-controlled"},
        "phases": set(),
        "enrolled": 376,
    },
    {
        "name": "accents stripped by the PDF extraction",
        "text": "L'etude est un essai randomise en double aveugle contre "
                "placebo de phase III chez 376 patients inclus.",
        "designs": {"Randomised controlled trial", "Double-blind",
                    "Placebo-controlled"},
        "phases": {"Phase 3"},
        "enrolled": 376,
    },
    {
        "name": "single-arm non-comparative",
        "text": "Il s'agit d'une étude de phase II à bras unique, "
                "non comparative, incluant N = 54 patients.",
        "designs": {"Single-arm"},
        "phases": {"Phase 2"},
        "enrolled": 54,
    },
    {
        "name": "open-label extension",
        "text": "Une étude d'extension en ouvert a permis un suivi "
                "à long terme des patients.",
        "designs": {"Open-label", "Extension or follow-up"},
        "phases": set(),
        "enrolled": None,
    },
    {
        "name": "non-inferiority against active comparator",
        "text": "L'essai comparatif de non-infériorité versus "
                "traitement actif a porté sur 1 204 patients "
                "randomisés.",
        "designs": {"Active-controlled", "Non-inferiority",
                    "Randomised controlled trial"},
        "phases": set(),
        "enrolled": 1204,
    },
    {
        "name": "real-world registry data",
        "text": "Les données de vie réelle issues du registre "
                "national ont été analysées de "
                "manière rétrospective.",
        "designs": {"Observational or registry"},
        "phases": set(),
        "enrolled": None,
    },
    {
        "name": "multicentre crossover",
        "text": "Étude multicentrique en cross-over, de phase 3, "
                "effectif de 88.",
        "designs": {"Multicentre", "Crossover"},
        "phases": {"Phase 3"},
        "enrolled": 88,
    },
    {
        "name": "a dose is not a population",
        "text": "Les patients ont reçu 400 mg par jour. Il s'agit "
                "d'une étude randomisée.",
        "designs": {"Randomised controlled trial"},
        "phases": set(),
        "enrolled": None,
    },
    {
        "name": "the largest count wins over a subgroup",
        "text": "Au total 512 patients inclus, dont 98 patients inclus "
                "dans le sous-groupe principal.",
        "designs": set(),
        "phases": set(),
        "enrolled": 512,
    },
    {
        "name": "explicitly not randomised",
        "text": "\u00c9tude comparative non randomis\u00e9e, men\u00e9e en "
                "ouvert chez 212 patients inclus.",
        "designs": {"Non-randomised", "Active-controlled", "Open-label"},
        "phases": set(),
        "enrolled": 212,
        "forbidden": {"Randomised controlled trial"},
    },
    {
        "name": "negated with pas",
        "text": "Il ne s'agit pas d'une \u00e9tude randomis\u00e9e.",
        "designs": {"Non-randomised"},
        "phases": set(),
        "enrolled": None,
        "forbidden": {"Randomised controlled trial"},
    },
    {
        "name": "a later assertion outweighs an earlier denial",
        "text": "L'\u00e9tude pivot est un essai randomis\u00e9. Une "
                "\u00e9tude de support non randomis\u00e9e est "
                "\u00e9galement fournie.",
        "designs": {"Randomised controlled trial"},
        "phases": set(),
        "enrolled": None,
    },
    {
        "name": "no design stated yields nothing",
        "text": "Le laboratoire a soumis un dossier.",
        "designs": set(),
        "phases": set(),
        "enrolled": None,
        "expect_empty": True,
    },
]

SHAPES = [
    ("plain string", "essai randomisé en double aveugle"),
    ("list of strings", ["essai randomisé", "en double aveugle"]),
    ("dict with text", {"text": "essai randomisé en double aveugle"}),
    ("list of dicts", [{"page": 3,
                        "text": "essai randomisé en double aveugle"}]),
    ("nested dict", {"3": {"body": "essai randomisé en double "
                                   "aveugle"}}),
]


def run():
    failures = []
    for case in CASES:
        got = ex.extract(case["text"])
        if case.get("expect_empty"):
            if got:
                failures.append(f"{case['name']}: expected {{}}, got {got}")
            continue
        designs = set(got.get("study_design", []))
        missing = case["designs"] - designs
        if missing:
            failures.append(f"{case['name']}: missing designs {missing}")
        phases = set(got.get("phases", []))
        if case["phases"] - phases:
            failures.append(f"{case['name']}: missing phases "
                            f"{case['phases'] - phases}")
        if got.get("patients_enrolled") != case["enrolled"]:
            failures.append(f"{case['name']}: enrolled "
                            f"{got.get('patients_enrolled')} not "
                            f"{case['enrolled']}")
        for bad in case.get("forbidden", set()):
            if bad in designs:
                failures.append(f"{case['name']}: wrongly reported '{bad}'")
        if case["designs"] and not got.get("quote"):
            failures.append(f"{case['name']}: no quote returned")

    # The clinical-section store has changed shape across builds; every
    # shape must yield the same designs or a rebuild silently returns zero.
    for name, value in SHAPES:
        got = ex.extract(value)
        designs = set(got.get("study_design", []))
        if {"Randomised controlled trial", "Double-blind"} - designs:
            failures.append(f"shape '{name}': got {designs}")

    total = len(CASES) + len(SHAPES)
    print(f"{total - len(failures)} of {total} checks passed")
    for failure in failures:
        print(f"  FAIL {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(run())
