import re
import sys

sys.path.insert(0, "/home/claude/nt")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import divergence as dv
import pico_simulator as sim
from extract_nice_comparators import comparators_in

CASES = [
    ("TA1206", "tafasitamab lenalidomide rituximab",
     "At the first committee meeting, clinical experts noted that clinical "
     "trial evidence for tafasitamab plus R 2 showed improved efficacy and "
     "no additional toxicity concerns compared with placebo plus R 2 .",
     {"Placebo"}, set()),

    ("TA1206", "tafasitamab lenalidomide rituximab",
     "The committee noted that there were a range of treatment pathways "
     "used in practice, but concluded that the most relevant comparator "
     "for tafasitamab plus R 2 is R 2 at both second and third line.",
     set(), set()),

    ("TA1206", "tafasitamab lenalidomide rituximab",
     "Clinical trial evidence shows that, compared with lenalidomide plus "
     "rituximab, tafasitamab plus lenalidomide and rituximab increases how "
     "long people have before their condition gets worse.",
     {"Lenalidomide plus Rituximab"}, set()),

    ("TA1206", "tafasitamab lenalidomide rituximab",
     "So, the committee concluded that epcoritamab was of limited "
     "relevance as a comparator.",
     set(), {"Epcoritamab"}),

    ("TA1202", "trastuzumab deruxtecan",
     "Trastuzumab deruxtecan had not been directly compared with the "
     "tucatinib combination in a clinical trial, so the company did an "
     "indirect treatment comparison using data from HER2CLIMB.",
     {"Tucatinib"}, set()),

    ("TA1202", "trastuzumab deruxtecan",
     "Trastuzumab deruxtecan has not been directly compared in a clinical "
     "trial with tucatinib plus trastuzumab and capecitabine.",
     {"Capecitabine plus Trastuzumab plus Tucatinib"}, set()),

    ("TA1202", "trastuzumab deruxtecan",
     "The committee concluded that the comparators for this evaluation "
     "were trastuzumab emtansine for the second-line treatment, and the "
     "tucatinib combination for the third-line treatment.",
     {"Trastuzumab Emtansine plus Tucatinib"}, set()),

    ("TA1202", "trastuzumab deruxtecan",
     "Clinical trial evidence shows that trastuzumab deruxtecan increases "
     "how long people have before their condition gets worse and how long "
     "they live compared with trastuzumab emtansine.",
     {"Trastuzumab Emtansine"}, set()),

    ("TA1202", "trastuzumab deruxtecan",
     "The company did Bayesian network meta-analyses with the common "
     "comparator of trastuzumab plus capecitabine.",
     {"Capecitabine plus Trastuzumab"}, set()),

    ("TA1199", "nirogacestat",
     "The comparators in the NICE scope included established clinical "
     "management, such as chemotherapy or TKIs, and best supportive care.",
     {"Best supportive care"}, set()),

    ("TA1199", "nirogacestat",
     "The EAG thought that chemotherapy was a relevant comparator because "
     "it is the primary systemic treatment for desmoid tumours.",
     {"Chemotherapy"}, set()),

    ("TA1199", "nirogacestat",
     "But it concluded that because chemotherapy is currently used in this "
     "population, it should be included as a comparator.",
     {"Chemotherapy"}, set()),

    ("TA1199", "nirogacestat",
     "The original company submission did not include chemotherapy as a "
     "comparator.",
     set(), {"Chemotherapy"}),

    ("TA1199", "nirogacestat",
     "The EAG noted that the basket comparator introduced additional "
     "uncertainty because it relied on assumptions about the proportion of "
     "people who would have chemotherapy or best supportive care in "
     "clinical practice.",
     {"Best supportive care"}, set()),

    ("TA1199", "nirogacestat",
     "So, the committee considered that a basket comparator was a more "
     "appropriate reflection of NHS clinical practice than considering "
     "chemotherapy or best supportive care separately.",
     {"Best supportive care"}, set()),

    ("TA400", "nivolumab ipilimumab",
     "progression-free survival compared with ipilimumab alone (hazard "
     "ratio 0.42, 99.5% CI 0.31 to 0.57).",
     {"Ipilimumab (monotherapy)"}, set()),

    ("TA534", "dupilumab",
     "The committee concluded that it would appraise dupilumab for atopic "
     "dermatitis, compared with best supportive care.",
     {"Best supportive care"}, set()),

    ("TA534", "dupilumab",
     "The committee concluded that dupilumab plus topical corticosteroids "
     "is a cost-effective use of NHS resources for treating atopic "
     "dermatitis that has not responded to other systemic therapies, such "
     "as ciclosporin, methotrexate, azathioprine and mycophenolate "
     "mofetil.",
     set(), set()),
]


def main():
    known = dv.vocabulary(sim.load())
    passed = failed = 0
    for ta, intervention, sentence, want_pos, want_neg in CASES:
        from extract_nice_comparators import intervention_set
        own = intervention_set(intervention)
        good, bad = comparators_in(sentence, own, known)
        ok = set(good) == want_pos and set(bad) == want_neg
        passed += ok
        failed += not ok
        mark = "pass" if ok else "FAIL"
        print(f"  [{mark}] {ta}  {sentence[:58]}...")
        if not ok:
            print(f"         want +{sorted(want_pos)} -{sorted(want_neg)}")
            print(f"         got  +{sorted(good)} -{sorted(bad)}")
    print(f"\n{passed}/{passed + failed} pass")


if __name__ == "__main__":
    main()
