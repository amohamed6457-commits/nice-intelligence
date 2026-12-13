import extract_nice_endpoints as ex

# Wording patterned on real NICE committee chapters. Each case states what
# the extractor must get out of it, so a regex change that breaks one of
# these fails here rather than in a 1,442-appraisal run.
CASES = [
    {
        "name": "RCT with immature OS",
        "text": "The clinical evidence came from KEYNOTE-189, a randomised, "
                "double-blind, placebo-controlled phase 3 trial. The primary "
                "outcomes were overall survival and progression-free "
                "survival. The committee concluded that the overall "
                "survival data were immature because there were few events "
                "in the intervention arm.",
        "outcomes": {"Overall survival", "Progression-free survival"},
        "designs": {"Randomised controlled trial", "Double-blind",
                    "Placebo-controlled"},
        "phases": {"Phase 3"},
        "trials": {"KEYNOTE-189"},
        "treatment": ("Overall survival", "immature"),
    },
    {
        "name": "single-arm with surrogate outcome",
        "text": "Evidence came from the single-arm study ZUMA-1. The "
                "objective response rate was the primary endpoint. The "
                "committee noted that response rate is not a validated "
                "surrogate for overall survival in this population.",
        "outcomes": {"Response rate", "Overall survival"},
        "designs": {"Single-arm"},
        "phases": set(),
        "trials": {"ZUMA-1"},
        "treatment": ("Response rate", "surrogate"),
    },
    {
        "name": "open-label with crossover adjustment",
        "text": "The trial was open-label and permitted crossover. The "
                "company adjusted for crossover using the two-stage method "
                "in its overall survival analysis.",
        "outcomes": {"Overall survival"},
        "designs": {"Open-label", "Crossover"},
        "phases": set(),
        "trials": set(),
        "treatment": ("Overall survival", "crossover-adjusted"),
    },
    {
        "name": "quality of life accepted",
        "text": "Health-related quality of life was measured using EQ-5D-5L. "
                "The committee accepted that the utility values were "
                "appropriate for the economic model.",
        "outcomes": {"Health-related quality of life"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": ("Health-related quality of life", "accepted"),
    },
    {
        "name": "adverse events and discontinuation",
        "text": "Serious adverse events were more frequent in the "
                "intervention arm. Discontinuation due to toxicity was "
                "reported in 14% of patients.",
        "outcomes": {"Adverse events"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "observational supporting evidence",
        "text": "The company submitted real-world evidence from a "
                "retrospective cohort alongside the randomised controlled "
                "trial. The committee considered the registry data to be "
                "highly uncertain.",
        "outcomes": set(),
        "designs": {"Observational or registry",
                    "Randomised controlled trial"},
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "relapse rate in MS",
        "text": "The annualised relapse rate was the primary outcome of "
                "the phase III trial. The committee agreed that the "
                "reduction was clinically meaningful.",
        "outcomes": {"Disease activity"},
        "designs": set(),
        "phases": {"Phase 3"},
        "trials": set(),
        "treatment": ("Disease activity", "accepted"),
    },
    {
        "name": "non-inferiority head to head",
        "text": "The trial was an active-controlled non-inferiority study "
                "comparing the technology head-to-head with adalimumab. "
                "PASI 90 response was the primary endpoint.",
        "outcomes": {"Response rate"},
        "designs": {"Active-controlled", "Non-inferiority"},
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "a neutral reporting verb is not acceptance",
        "text": "The committee concluded that the overall survival data "
                "were immature.",
        "outcomes": {"Overall survival"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": ("Overall survival", "immature"),
        "forbidden": ("Overall survival", "accepted"),
    },
    {
        "name": "an instrument is not a trial",
        "text": "Health-related quality of life was measured with EQ-5D-3L "
                "and the EORTC QLQ-C30 in the ASCEND-4 trial.",
        "outcomes": {"Health-related quality of life"},
        "designs": set(),
        "phases": set(),
        "trials": {"ASCEND-4"},
        "treatment": None,
    },
    {
        "name": "a numbered paragraph mark splits the sentence",
        "text": "The committee concluded that the overall survival data "
                "were immature. 3.8 Health-related quality of life was "
                "measured with EQ-5D-3L.",
        "outcomes": {"Overall survival", "Health-related quality of life"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": ("Overall survival", "immature"),
        "forbidden": ("Health-related quality of life", "immature"),
    },
    {
        "name": "a modelling critique does not carry to a clinical outcome",
        "text": "Serious adverse events were more common with the "
                "combination. The ERG noted the ICER was uncertain.",
        "outcomes": {"Adverse events"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
        "forbidden": ("Adverse events", "uncertain"),
    },
    {
        "name": "explicitly not randomised",
        "text": "This was a non-randomised, single-arm study of 54 "
                "patients. Overall survival was the primary outcome.",
        "outcomes": {"Overall survival"},
        "designs": {"Non-randomised", "Single-arm"},
        "phases": set(),
        "trials": set(),
        "treatment": None,
        "forbidden_design": {"Randomised controlled trial"},
    },
    {
        "name": "a later assertion outweighs an earlier denial",
        "text": "The pivotal study was randomised. A supporting "
                "non-randomised cohort was also submitted.",
        "outcomes": set(),
        "designs": {"Randomised controlled trial"},
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "treatment switching is not a crossover design",
        "text": "Patients in the control arm were permitted to cross over. "
                "The company applied a crossover adjustment using RPSFTM "
                "in its overall survival analysis.",
        "outcomes": {"Overall survival"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": ("Overall survival", "crossover-adjusted"),
        "forbidden_design": {"Crossover"},
    },
    {
        "name": "a genuine crossover design is kept",
        "text": "This was a randomised, double-blind crossover trial.",
        "outcomes": set(),
        "designs": {"Crossover", "Randomised controlled trial"},
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "mixed-case trial names",
        "text": "Evidence came from CheckMate-227 and the IMpower150 "
                "study.",
        "outcomes": set(),
        "designs": set(),
        "phases": set(),
        "trials": {"CheckMate-227", "IMpower150"},
        "treatment": None,
    },
    {
        "name": "an acronym without trial context is not a trial",
        "text": "The committee noted that CHMP and DHSC had both "
                "commented, and that PD-L1 expression per RECIST was "
                "reported in the ITT population.",
        "outcomes": set(),
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "a guidance number is not a trial",
        "text": "This guidance replaces TA676 and updates HST12. Project "
                "GID-TA10123 was referred alongside NG28. Overall "
                "survival was the primary outcome of the trial.",
        "outcomes": {"Overall survival"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "document furniture is not a trial",
        "text": "Table 2 and Figure 1 of Appendix D show the Phase 3 "
                "data discussed in Section 4 of the study report.",
        "outcomes": set(),
        "designs": set(),
        "phases": {"Phase 3"},
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "an outcome carries the trial from its own paragraph",
        "text": "3.2 The PACE trial was a randomised phase 3 study. "
                "Overall survival was the primary outcome and the "
                "committee concluded the data were immature. 3.6 In the "
                "ASCEND-4 trial, health-related quality of life was "
                "measured. The committee accepted these values.",
        "outcomes": {"Overall survival",
                     "Health-related quality of life"},
        "designs": {"Randomised controlled trial"},
        "phases": {"Phase 3"},
        "trials": {"PACE", "ASCEND-4"},
        "treatment": ("Overall survival", "immature"),
        "outcome_trials": {"Overall survival": {"PACE"},
                           "Health-related quality of life": {"ASCEND-4"}},
    },
    {
        "name": "a verdict does not cross a paragraph boundary",
        "text": "3.21 It is unlikely to affect quality of life. 3.23 The "
                "committee considered that all matching analyses were "
                "associated with high levels of uncertainty.",
        "outcomes": {"Health-related quality of life"},
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
        "forbidden": ("Health-related quality of life", "uncertain"),
    },
    {
        "name": "chapters_for yields (url, text) pairs",
        "text": None,
        "pages": [("https://www.nice.org.uk/guidance/ta604/chapter/3",
                   "Evidence came from the DELTA trial. Overall survival "
                   "was immature.")],
        "outcomes": {"Overall survival"},
        "designs": set(),
        "phases": set(),
        "trials": {"DELTA"},
        "treatment": ("Overall survival", "immature"),
    },
    {
        "name": "noise words are not trials",
        "text": "The ERG considered that the ICER was above the range NICE "
                "normally considers acceptable. The NHS would fund this "
                "through the CDF. QALY gains were small.",
        "outcomes": set(),
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
    },
    {
        "name": "empty page yields nothing",
        "text": "   ",
        "outcomes": set(),
        "designs": set(),
        "phases": set(),
        "trials": set(),
        "treatment": None,
        "expect_empty": True,
    },
]


def run():
    failures = []
    for case in CASES:
        got = ex.extract(case.get("pages") or [case["text"]])
        if case.get("expect_empty"):
            if got:
                failures.append(f"{case['name']}: expected {{}}, got {got}")
            continue
        outcomes = {o["outcome"] for o in got.get("outcomes", [])}
        missing = case["outcomes"] - outcomes
        if missing:
            failures.append(f"{case['name']}: missing outcomes {missing}")
        designs = set(got.get("study_design", []))
        missing = case["designs"] - designs
        if missing:
            failures.append(f"{case['name']}: missing designs {missing}")
        phases = set(got.get("phases", []))
        if case["phases"] - phases:
            failures.append(f"{case['name']}: missing phases "
                            f"{case['phases'] - phases}")
        trials = set(got.get("trials", []))
        missing = case["trials"] - trials
        if missing:
            failures.append(f"{case['name']}: missing trials {missing}")
        for outcome, want in (case.get("outcome_trials") or {}).items():
            record = next((o for o in got.get("outcomes", [])
                           if o["outcome"] == outcome), None)
            if record is None:
                failures.append(f"{case['name']}: no record for {outcome}")
            elif set(record.get("trials") or []) != want:
                failures.append(
                    f"{case['name']}: {outcome} trials "
                    f"{record.get('trials')} not {sorted(want)}")
        for bad in case.get("forbidden_design", set()):
            if bad in designs:
                failures.append(f"{case['name']}: wrongly reported '{bad}'")
        spurious = trials - case["trials"]
        if spurious:
            failures.append(f"{case['name']}: invented trials {spurious}")
        if case["treatment"]:
            outcome, note = case["treatment"]
            record = next((o for o in got["outcomes"]
                           if o["outcome"] == outcome), None)
            if record is None:
                failures.append(f"{case['name']}: no record for {outcome}")
            elif note not in record["committee_treatment"]:
                failures.append(
                    f"{case['name']}: {outcome} missing treatment "
                    f"'{note}', got {record['committee_treatment']}")
        if case.get("forbidden"):
            outcome, note = case["forbidden"]
            record = next((o for o in got.get("outcomes", [])
                           if o["outcome"] == outcome), None)
            if record and note in record["committee_treatment"]:
                failures.append(
                    f"{case['name']}: {outcome} wrongly marked '{note}'")

    print(f"{len(CASES) - len(set(f.split(':')[0] for f in failures))} "
          f"of {len(CASES)} cases passed")
    for failure in failures:
        print(f"  FAIL {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(run())
