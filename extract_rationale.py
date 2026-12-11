import re

# NICE puts an explicit rationale box in the guidance. The wording of the
# heading has changed over the years, so all the forms are matched rather
# than the current one only - an extractor that knows just today's phrasing
# silently returns nothing for everything published before it.
RATIONALE_HEADS = [
    r"why\s+the\s+committee\s+made\s+these\s+recommendations?",
    r"why\s+the\s+committee\s+made\s+this\s+recommendation",
    r"why\s+the\s+committee\s+made\s+these\s+decisions?",
    r"the\s+committee'?s?\s+(?:conclusions?|discussion)\s+and\s+"
    r"recommendations?",
    r"reasons?\s+for\s+the\s+recommendations?",
    r"rationale\s+for\s+the\s+recommendations?",
]

HEAD = re.compile(r"^\s*(?:\d+(?:\.\d+)*\s+)?(" + "|".join(RATIONALE_HEADS)
                  + r")\s*:?\s*$", re.I | re.M)

# A following heading ends the box. Numbered section marks and short
# title-case lines both count, which is what the chapter text looks like
# once the HTML is stripped.
# A top-level chapter number ends the box - "2 Information about X". A
# dotted number does not: 1.1 and 3.2 are numbered paragraphs, and treating
# those as headings truncates the rationale at its first paragraph break.
NEXT_HEAD = re.compile(
    r"^\s*(?:\d+\s+[A-Z][^\n]{0,90}|[A-Z][A-Za-z ,'\-()]{3,70})\s*$", re.M)

RESTRICTION = re.compile(
    r"\b(?:only\s+if|only\s+in|recommended\s+only|restricted\s+to|"
    r"option\s+only|if\s+the\s+company\s+provides|within\s+its\s+marketing"
    r"\s+authorisation|narrower\s+(?:than|population)|managed\s+access|"
    r"commercial\s+arrangement|patient\s+access\s+scheme)\b", re.I)


def _trim(text, limit=2600):
    body = " ".join(str(text or "").split())
    if len(body) <= limit:
        return body
    cut = body[:limit]
    stop = cut.rfind(". ")
    return (cut[:stop + 1] if stop > limit * 0.6 else cut).strip()


def rationale_in(page):
    """The 'why the committee made these recommendations' box, verbatim.

    Returned as the page's own words with nothing paraphrased. This is the
    one part of a NICE appraisal that states the reasoning behind the
    decision, and the value of having it is that a reader can check it
    against the source; a summary of it could not be checked."""
    body = str(page or "")
    head = HEAD.search(body)
    if not head:
        return ""
    start = head.end()
    rest = body[start:]
    end = len(rest)
    for mark in NEXT_HEAD.finditer(rest):
        # A heading in the first few characters is the blank line right
        # after the one just matched, not the end of the section.
        if mark.start() > 120:
            end = mark.start()
            break
    return _trim(rest[:end])


def restriction_in(text):
    """The sentences that say what the recommendation was limited to.

    An Optimised decision is a recommendation in a narrower population
    than the licence, and the restriction is the commercially important
    half of it - "recommended" and "recommended only if" are different
    answers to a market access question."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(str(text).split())):
        if RESTRICTION.search(sentence) and 30 < len(sentence) < 400:
            out.append(sentence.strip())
    return out[:3]


def extract(pages):
    """{'rationale', 'restrictions', 'url'} for one appraisal, or {}."""
    for url, page in pages:
        found = rationale_in(page)
        if found:
            return {"rationale": found,
                    "restrictions": restriction_in(found),
                    "url": url}
    return {}
