"""Checks for the citation grading in pico_simulator.

Run: python test_traceability.py
Self-contained: the page texts below are short excerpts in the shape the
page index stores (whitespace collapsed, headings inline)."""
import sys

import pico_simulator as sim

AVIS = ("https://www.has-sante.fr/upload/docs/evamed/"
        "CT-16471_KISQALI_PIC_INS_Avis2_CT16471.pdf")
CEESP = "https://www.has-sante.fr/upload/docs/application/pdf/ceesp_avis_efficience_kisqali.pdf"
GBA = ("https://www.g-ba.de/downloads/39-261-4423/"
       "2020-08-20_AM-RL-XII_Ribociclib_D-517.pdf")
NICE = "https://www.nice.org.uk/guidance/ta496/chapter/3-Committee-discussion"

P7 = ("06 COMPARATEURS CLINIQUEMENT PERTINENTS 06.1 Médicaments Les "
      "comparateurs cliniquement pertinents de ribociclib (KISQALI) sont les "
      "traitements utilisés dans la prise en charge du cancer du sein avancé "
      "RH+/HER2-, en première ligne, chez les femmes ménopausées.")
P9 = ("Pour les mêmes raisons, AFINITOR (everolimus) en association à "
      "l’exemestane n’est pas un comparateur cliniquement pertinent de "
      "KISQALI. 06.2 Comparateurs non médicamenteux Sans objet Conclusion "
      "Les comparateurs cliniquement pertinents sont ceux cités dans le "
      "tableau (monothérapie par anastrozole ou letrozole ou bithérapie "
      "associant letrozole et palbociclib).")
P27 = ("10.2 Amélioration du Service Médical Rendu 10.2.1 En association au "
       "letrozole, en l’absence d’atteinte viscérale. Un progrès "
       "thérapeutique par rapport au letrozole seul.")
P30 = ("En association au fulvestrant chez les femmes ménopausées, comme "
       "traitement initial à base d’hormonothérapie.")
G2 = ("1. Zusatznutzen des Arzneimittels im Verhältnis zur zweckmäßigen "
      "Vergleichstherapie a) Postmenopausale Frauen mit HR-positivem, "
      "HER2-negativem, lokal fortgeschrittenem Brustkrebs als initiale "
      "endokrine Therapie Zweckmäßige Vergleichstherapie: Anastrozol oder "
      "Letrozol oder Fulvestrant oder ggf. Tamoxifen")


def entry(page, url, text, section=""):
    return (page, sim.content_tokens(text), url, text, True, section)


INDEX = {"CT-16471": [entry(7, AVIS, P7), entry(9, AVIS, P9),
                      entry(27, AVIS, P27), entry(30, AVIS, P30),
                      entry(3, CEESP, "letrozole versus ribociclib "
                                      "par rapport au letrozole")],
         "D-517": [entry(2, GBA, G2, "Decision / subgroup findings")]}

checks = []


def check(name, got, want):
    ok = got == want
    checks.append(ok)
    print(("PASS " if ok else "FAIL ") + name
          + ("" if ok else f"\n     got  {got!r}\n     want {want!r}"))


# Quote verification on normalised text
check("exact quote", sim.quote_on_page("Les comparateurs cliniquement "
                                       "pertinents de ribociclib", P7), 1.0)
check("accents, quotes and case ignored", sim.quote_on_page(
    "AFINITOR (everolimus) en association a l'exemestane", P9), 1.0)
check("ellipsis-joined parts", sim.quote_on_page(
    "Les comparateurs cliniquement pertinents de ribociclib … en première "
    "ligne, chez les femmes ménopausées", P7), 1.0)
check("platform note stripped", sim.quote_on_page(
    "[Not located in the linked document] Un progrès thérapeutique par "
    "rapport au letrozole seul", P27), 1.0)
check("absent quote scores low",
      sim.quote_on_page("Le comité retient le tamoxifène comme comparateur",
                        P7) < 0.5, True)

# Document kinds
check("HAS avis", sim.doc_kind(AVIS), "HAS clinical opinion (avis)")
check("HAS economic", sim.doc_kind(CEESP), "HAS economic opinion")
check("G-BA resolution", sim.doc_kind(GBA), "G-BA resolution")
check("G-BA English resolution", sim.doc_kind(GBA.replace(".pdf", "_EN.pdf")),
      "G-BA resolution (English)")
check("G-BA reasons", sim.doc_kind(GBA.replace(".pdf", "_TrG.pdf")),
      "G-BA reasons (Tragende Gründe)")
check("NICE chapter", sim.doc_kind(NICE), "NICE guidance")

# Sections from inline headings
check("HAS subsection", sim.section_before(P7, P7.find("Les comparateurs")),
      "06.1 Médicaments")
check("HAS ASMR subsection", sim.section_before(P27, P27.find("Un progr")),
      "10.2.1 En association au letrozole")


def graded(source, index=INDEX, value="", field="comparator"):
    source = dict(source)
    status, why = sim.trace_source(source, index, value, field)
    return status, source


# Verified: the CCP conclusion on page 9 of the avis
status, src = graded({"id": "CT-16471", "url": AVIS, "page": 9,
                      "passage": "Les comparateurs cliniquement pertinents "
                                 "sont ceux cités dans le tableau "
                                 "(monothérapie par anastrozole ou letrozole"},
                     value="Anastrozole")
check("CCP passage verified", status, sim.VERIFIED)
check("verified link anchors the page", src["url"], AVIS + "#page=9")
check("section filled from the page", src["section"],
      "06.2 Comparateurs non médicamenteux — Conclusion")

# Verified ASMR comparison
status, _ = graded({"id": "CT-16471", "url": AVIS + "#page=27", "page": 27,
                    "passage": "Un progrès thérapeutique par rapport au "
                               "letrozole seul."}, value="Letrozole")
check("ASMR comparison verified", status, sim.VERIFIED)

# Mentions the drug as a partner, not as the comparator
status, src = graded({"id": "CT-16471", "url": AVIS + "#page=30", "page": 30,
                      "passage": "En association au fulvestrant chez les "
                                 "femmes ménopausées"}, value="Fulvestrant")
check("partner mention needs review", status, sim.REVIEW)
check("unverified link loses its page anchor", src["url"], AVIS)

# Quote cited to a page it is not on
status, src = graded({"id": "CT-16471", "url": AVIS + "#page=7", "page": 7,
                      "passage": "Un progrès thérapeutique par rapport au "
                                 "letrozole seul."}, value="Letrozole")
check("quote not on the cited page", status, sim.LOCATED)
check("its link is the document", src["url"], AVIS)
check("unconfirmed page not shown", (src["page"], src.get("page_claimed")),
      (None, 7))

# Store quote that could not be located
status, _ = graded({"id": "CT-16471", "url": AVIS, "page": None,
                    "passage": "[Not located in the linked document] le "
                               "comparateur retenu est le letrozole"},
                   value="Letrozole")
check("unlocated store quote", status, sim.LOCATED)

# Economic opinion is a different document
status, _ = graded({"id": "CT-16471", "url": CEESP + "#page=3", "page": 3,
                    "passage": "par rapport au letrozole"}, value="Letrozole")
check("economic opinion needs review", status, sim.REVIEW)

# Page beyond the document's length
sim.PAGE_COUNTS[sim._doc_key(AVIS)] = 28
status, src = graded({"id": "CT-16471", "url": AVIS + "#page=37", "page": 37,
                      "passage": "par rapport au letrozole seul"},
                     value="Letrozole")
check("page past the end rejected", status, sim.REVIEW)
check("rejected page removed", src["page"], None)
sim.PAGE_COUNTS.clear()

# No document at all
status, _ = graded({"id": "CT-16471", "url": "", "passage": "x"},
                   value="Letrozole")
check("no document", status, sim.REVIEW)

# G-BA zVT from the resolution, section from the passages sheet
status, src = graded({"id": "D-517", "url": GBA + "#page=2", "page": 2,
                      "passage": "Anastrozol oder Letrozol oder Fulvestrant "
                                 "oder ggf. Tamoxifen"}, value="Letrozole")
check("G-BA zVT verified", status, sim.VERIFIED)
check("G-BA section kept", src["section"], "Decision / subgroup findings")

# G-BA population (no comparator-role test)
status, _ = graded({"id": "D-517", "url": GBA, "page": 2,
                    "passage": "Postmenopausale Frauen mit HR-positivem, "
                               "HER2-negativem, lokal fortgeschrittenem "
                               "Brustkrebs"}, value="", field="subgroup")
check("G-BA population verified", status, sim.VERIFIED)

# NICE: section-level
status, _ = graded({"id": "TA496", "url": NICE, "section": "3.3",
                    "passage": "The committee concluded that an aromatase "
                               "inhibitor was the appropriate comparator."},
                   index=None, value="Aromatase inhibitor")
check("NICE with section verified", status, sim.VERIFIED)
status, _ = graded({"id": "TA496", "url": NICE, "section": "",
                    "passage": "The committee concluded that an aromatase "
                               "inhibitor was the appropriate comparator."},
                   index=None, value="Aromatase inhibitor")
check("NICE without section located", status, sim.LOCATED)
status, _ = graded({"id": "TA496", "url": NICE, "section": "3.1",
                    "passage": "People usually have letrozole first."},
                   index=None, value="Letrozole")
check("NICE mention without role", status, sim.REVIEW)

# CCP reading quotes the page as written
named, ruled = sim.has_ccp(INDEX, "CT-16471")
check("CCP names", [n["comparator"] for n in named][:2],
      ["Anastrozole", "Letrozole"])
check("CCP passage keeps accents",
      "cités" in (named[0]["passage"] if named else ""), True)
check("CCP ruled out", [r["comparator"] for r in ruled],
      ["Everolimus + Exemestane"])
check("economic document not read for CCP",
      all(n["url"] == AVIS for n in named), True)

passed = sum(checks)
print(f"\n{passed} of {len(checks)} checks passed")
sys.exit(0 if passed == len(checks) else 1)
