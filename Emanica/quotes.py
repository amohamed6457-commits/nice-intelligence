"""Where a committee's words stand in its own document.

The Explorer quotes the committees: the HAS Transparency Committee's SMR and ASMR
reasoning and the summary of its opinion, and the G-BA's grounds for a resolution. That
wording reaches the database from the agencies' web pages, but the text of record is the
opinion PDF (HAS) or the "Tragende Gründe" PDF (G-BA). tools/locate_committee_quotes.py
finds every sentence of that wording in the PDF and stores the page; explorer.detail()
turns the pages into a map the browser uses to cite "p. 12" of the document itself.

Matching ignores layout: both sides are reduced to lower-case letters and digits, so line
breaks, hyphenation at a line end, ligatures, curly quotes and bullets do not matter.
A sentence that runs over a page break, or carries a footnote number in the PDF, is found
from its first and last words; a sentence the PDF words a little differently is found from
most of its 30-letter stretches. Nothing is placed on a page it was not found on.
Letters leave out signs, so each page also keeps where < ≤ > ≥ stand before a number and
+ or − after a marker's name (signs()): a quote about TPS < 50 % never lands on the page
about TPS ≥ 50 %."""
import gzip, hashlib, json, re, unicodedata
from urllib.parse import urlparse

# JavaScript's \s, so the offsets below agree with the browser's text.replace(/\s+/g,' ').
JS_SPACE = re.compile('[\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+')
MIN_LETTERS = 25          # shorter stretches are too common to place on one page


def flat(text):
    """The text with runs of white space as single spaces, as the browser shows it."""
    return JS_SPACE.sub(' ', str(text or ''))


def letters(text):
    """Lower-case letters and digits only: what survives any PDF layout."""
    t = unicodedata.normalize('NFKD', str(text or '')).lower()
    t = t.replace('ß', 'ss').replace('œ', 'oe').replace('æ', 'ae').replace('ø', 'o').replace('ı', 'i')
    return re.sub(r'[^a-z0-9]', '', ''.join(c for c in t if not unicodedata.combining(c)))


def key(text):
    return hashlib.sha1(letters(text).encode('ascii')).hexdigest()[:16]


# ── Signs the letters drop ───────────────────────────────────────────────────────────
# letters() keeps no signs, so "TPS < 50 %" reads as "TPS ≥ 50 %" and "HR+" as "HR−".
# A page's text therefore keeps, beside its letters, the signs that set a bound before a
# number (< ≤ > ≥) or close a marker's name (HER2+, RH−, Ph+), at the letter where they
# stand; a quote is not placed where the page's sign is the opposite of its own.
_BOUND = {'<': '<', '≤': '≤', '⩽': '≤', '≦': '≤', '\uf0a3': '≤', '\uf03c': '<',
          '>': '>', '≥': '≥', '⩾': '≥', '≧': '≥', '\uf0b3': '≥', '\uf03e': '>'}   # \uf0..: the Symbol font
_MARK = {'+': '+', '\uf02b': '+', '-': '−', '–': '−', '−': '−', '\uf02d': '−'}
SIDE = {'<': '<', '≤': '<', '>': '>', '≥': '>', '+': '+', '−': '−'}
_BOUND_AT = re.compile('(=?)([' + ''.join(_BOUND) + '])(=?)\\s*(?=\\d)')
_MARK_AT = re.compile(r'(?<!\w)([^\W_]{1,6})([+\-–−\uf02b\uf02d])(?![^\W_])')


def _marker(name):
    """HER2, RH, PD-L1's L1, EBV, CD20, Ph: a short name in capitals, or with a digit; not
    a stage or phase in Roman numerals ("Phase III- und IV-Studien")."""
    caps = sum(c.isupper() for c in name)
    if re.fullmatch(r'[IVX]+', name):
        return False
    return caps >= 2 or (caps and any(c.isdigit() for c in name)) or name in ('Ph', 'Rh')


def signs(text):
    """{letter index: signs} for a text: where in letters(text) a bound (< ≤ > ≥) stands
    before a number, or a + or − closes a marker's name. "Vor- und Nachteile" or
    "pembrolizumab + chimiothérapie" give none."""
    found = []
    for m in _BOUND_AT.finditer(text):
        ch = _BOUND[m.group(2)]
        if m.group(1) or m.group(3):                  # >= => <= =<
            ch = {'<': '≤', '>': '≥'}.get(ch, ch)
        found.append((m.start(2), ch))
    for m in _MARK_AT.finditer(text):
        if _marker(m.group(1)):
            found.append((m.start(2), _MARK[m.group(2)]))
    out, done, n = {}, 0, 0
    for pos, ch in sorted(found):
        n += len(letters(text[done:pos]))
        done = pos
        out[n] = out.get(n, '') + ch
    return out


class Page(str):
    """A page's letters, with `signs` ({letter index: signs}, as signs() gives them), or
    None for page text kept by a version that did not keep its signs."""
    def __new__(cls, text='', signs=None):
        page = super().__new__(cls, text)
        page.signs = signs
        return page


def read_pages(raw):
    """The letters and signs of each page's text."""
    return [Page(letters(t), signs(unicodedata.normalize('NFC', str(t or '')))) for t in raw]


def _cut(page, start=0, stop=None):
    """page[start:stop] with its signs."""
    text = str.__getitem__(page, slice(start, stop))
    have = getattr(page, 'signs', None)
    if have is None:
        return Page(text)
    s, e, _ = slice(start, stop).indices(len(page))
    return Page(text, {i - s: c for i, c in have.items() if s <= i <= e})


def _join(p, q):
    """Two pages' letters as one text, with their signs when both kept them."""
    sp, sq = getattr(p, 'signs', None), getattr(q, 'signs', None)
    if sp is None or sq is None:
        return Page(str(p) + str(q))
    both = dict(sp)
    for i, c in sq.items():
        both[len(p) + i] = both.get(len(p) + i, '') + c
    return Page(str(p) + str(q), both)


def shown(page, start, end):
    """page[start:end] with its signs put back where they stand: 'tpsvon≥50pdl1'."""
    have = getattr(page, 'signs', None) or {}
    start, end = max(0, start), min(end, len(page))
    return ''.join(have.get(i, '') + page[i] for i in range(start, end)) + (have.get(end, '') if end == len(page) else '')


class Sign:
    """A sign the quote sets: `ch` at letter `at` of the quote's letters `said`."""
    __slots__ = ('said', 'at', 'ch')

    def __init__(self, said, at, ch):
        self.said, self.at, self.ch = said, at, ch

    def __repr__(self):
        return self.said[max(0, self.at - 12):self.at] + self.ch + self.said[self.at:self.at + 6]

    def on(self, text, have, lo, hi):
        """'same', 'differs' or 'unknown': the sign the page sets beside the same letters,
        within text[lo:hi]."""
        side = SIDE[self.ch]
        pair = '<>' if side in '<>' else '+−'
        for back, ahead in ((12, 6), (8, 3), (5, 1)):
            before, after = self.said[max(0, self.at - back):self.at], self.said[self.at:self.at + ahead]
            if len(before + after) < 5:
                continue
            j = text.find(before + after, lo, hi)
            if j < 0:
                continue
            sides = set()
            while j >= 0:
                sides.update(SIDE[c] for c in have.get(j + len(before), '') if SIDE[c] in pair)
                j = text.find(before + after, j + 1, hi)
            return 'same' if side in sides else 'differs' if sides else 'unknown'
        return 'unknown'


def sign_state(rules, text, a, end):
    """'same' when the page sets each sign of the quote (rules ('sign', Sign)) beside the
    same letters near text[a:end], or the quote sets none; 'differs' when it sets the
    opposite of one (≥ for <, − for +); else 'unknown' (the page's signs were not kept,
    or it words that part differently)."""
    marks = [v for k, v in rules if k == 'sign']
    if not marks:
        return 'same'
    have = getattr(text, 'signs', None)
    if have is None:
        return 'unknown'
    state = 'same'
    for mark in marks:
        got = mark.on(text, have, max(0, a - 40), end + 40)
        if got == 'differs':
            return got
        if got == 'unknown':
            state = got
    return state


# A segment ends after . ! ? ; or : followed by a space, and before a bullet. Segments
# shorter than MIN_LETTERS join the one before (or the next, at the start).
_END = re.compile(r'(?<=[.!?;:»])\s+|\s+(?=[•▪◦●■➔➢►✓–—-]\s)|\s+(?=\(\d{1,2}\)\s)')


def segments(text):
    """[(start, end)] character spans of the flattened text, in reading order."""
    t = flat(text)
    spans, start = [], 0
    for m in _END.finditer(t):
        if m.start() > start:
            spans.append((start, m.start()))
        start = m.end()
    if start < len(t):
        spans.append((start, len(t)))
    merged = []
    for s, e in spans:
        if merged and len(letters(t[merged[-1][0]:merged[-1][1]])) < MIN_LETTERS:
            merged[-1] = (merged[-1][0], e)
        elif merged and len(letters(t[s:e])) < MIN_LETTERS:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return t, [(s, e) for s, e in merged if t[s:e].strip()]


def utf16_offsets(t):
    """Offsets in UTF-16 code units, as JavaScript counts them, for each character index."""
    out, n = [0] * (len(t) + 1), 0
    for i, ch in enumerate(t):
        out[i] = n
        n += 2 if ord(ch) > 0xFFFF else 1
    out[len(t)] = n
    return out


PIECE = 12
NUMBERS = re.compile(r'\d+')


def pieces(seg, size=PIECE):
    """A segment's letters in 12-letter pieces (the last one ending on its last letter)."""
    out = [seg[j:j + size] for j in range(0, max(1, len(seg) - size + 1), size)]
    if len(seg) > size and len(seg) % size:
        out.append(seg[-size:])
    return out


def number_tokens(sentence, within=None):
    """The numbers of a sentence as digits ('46,1' -> '461'), keeping those that stand in
    `within` (the letters actually searched for) when given."""
    out = [re.sub(r'\D', '', x) for x in re.findall(r'\d+(?:[.,]\d+)?', str(sentence or ''))]
    return [x for x in out if x and (within is None or x in within)]


# Endings of international non-proprietary names (the WHO stems), for spotting a drug's
# name in a quote: durvalumab, osimertinib, olaparib, semaglutide, ...
_INN = re.compile(r'(?:mab|tinib|ciclib|parib|lisib|rafenib|degib|zomib|platine?|taxel|rubicine?|mustine|glutide'
                  r'|gliptine?|gliflozine?|sartan|prile?|olol|dipine|statine?|previr|buvir|tegravir|navir|cilline'
                  r'|floxacine?|conazole|prazole|setron|triptan|lukast|parine?|xaban|gatran|cept|kinra|lidomide'
                  r'|rsen|siran|leucel|poetine?|grastim|plase|relix|gestrel|sterone|azepam|zolam|tropium|terol'
                  r'|bactam|penem|cycline|vudine|citabine|trexate|limus|fungine|mycine?)$', re.I)


def key_tokens(sentence, within=None):
    """What a quote must have on the page to be placed there: its numbers ('46,1' -> '461')
    and the drug and product names in it (an INN, a name in capitals), as letters; only
    those that stand in `within` (the letters actually looked for) when it is given."""
    text = str(sentence or '')
    out = [re.sub(r'\D', '', x) for x in re.findall(r'\d+(?:[.,]\d+)?', text)]
    for w in re.findall(r'[^\W\d_]+', text):
        if (len(w) >= 4 and w.isupper()) or (len(w) >= 7 and _INN.search(w)):
            out.append(letters(w))
    seen, keep = set(), []
    for x in out:
        if x and x not in seen and (within is None or x in within):
            seen.add(x)
            keep.append(x)
    return keep


def numbers_in(numbers, text):
    """Every number of the quote stands in the stretch of the page: a quote whose dose,
    age, date or result differs from the page is never placed on it."""
    return all(x in text for x in numbers)


# What HAS's web page adds around the committee's words: the headings of its summary
# ("L'essentiel", "Quel progrès ?", "Quelle place dans la stratégie thérapeutique ?") and
# notes that are not in the opinion (links, early-access status). In letters.
_LEAD = 'lessentiel'
_HEADS = ('quelleplacedanslastrategietherapeutique', 'quelprogres')
# HAS's own lead-in to an early-access decision ("Autorisation d'accès précoce renouvelée
# pour la deuxième fois à la spécialité ..."): the decision says it in its own words, so
# what is looked for starts at "spécialité" and the medicine and indication that follow.
# The decision the lead-in names is not forgotten: when the page states a decision right
# next to the stretch found (the Collège's "est octroyée à la spécialité", "... est
# renouvelée pour une durée de 12 mois", the Commission's "avis favorable au
# renouvellement"), it must be the same one. (name, the lead-in says, the page says), in
# the order that settles a tie.
_AP_LEAD = re.compile(r'^(?:renouvellementde|refusde)?l?autorisationdaccesprecoce[a-z]{0,60}?(?=specialite)')
_AP_DECISIONS = (
    ('refused', r'nestpas|nepas|refus|defavorable', r'refus|defavorable|nestpas(?:octroy|accord|renouvel)'),
    ('withdrawn', r'retir|retrait|abrog|prendfin|misfin', r'retir|retrait|abrog'),
    ('suspended', r'suspen', r'suspen'),
    ('renewed', r'renouvel', r'renouvel'),
    ('granted', r'octroy|accord', r'(?<!nestpas)octroy|(?<!nestpas)accord|(?<!de)favorable'),
)
_AP_PAGE = tuple((name, re.compile(page)) for name, _, page in _AP_DECISIONS)
_WEB_ONLY = re.compile(r'(?:accedezalanotice|pourensavoirplus|telechargezlasynthese|cemedicamentnentreplus'
                       r'|cemedicamentaunammdanscetteindicationetfaittoujourslobjet'
                       r'|cemedicamentafaitlobjetdunrenouvellementtacite)')


def _committee(lt):
    """A segment's letters without the headings and notes the agency's web page adds."""
    at = lt.find(_LEAD)
    if 0 <= at <= 240:
        lt = lt[at + len(_LEAD):]
    changed = True
    while changed:
        changed = False
        for h in _HEADS:
            if lt.startswith(h):
                lt, changed = lt[len(h):], True
            if lt.endswith(h):
                lt, changed = lt[:-len(h)], True
    return '' if _WEB_ONLY.match(lt) else lt


def ap_lead(lt):
    """(where the words looked for start, the decision the lead-in names or None) when the
    letters open with HAS's lead-in to an early-access decision, else None."""
    m = _AP_LEAD.match(lt)
    if not m or len(lt) - m.end() < MIN_LETTERS + 10:
        return None
    for name, said, _ in _AP_DECISIONS:
        if re.search(said, m.group()):
            return m.end(), name
    return m.end(), None


def decision_beside(text, a, end, before=120, after=80):
    """The early-access decision the page states nearest a stretch text[a:end]: in the
    letters just before it (where "est octroyée à la" names the medicine) or just after it
    (where "... est renouvelée pour une durée" closes the indication); None if none."""
    best = None
    for rank, (name, rx) in enumerate(_AP_PAGE):
        for m in rx.finditer(text, max(0, a - before), a):
            d = (a - m.end(), rank)
            best = min(best, (d, name)) if best else (d, name)
        m = rx.search(text, end, end + after)
        if m:
            d = (m.start() - end, rank)
            best = min(best, (d, name)) if best else (d, name)
    return best[1] if best else None


def core(lt):
    """The committee's words in a segment's letters, without the headings and notes the
    agency's web page adds; '' when nothing of the committee's is left to look for."""
    lt = _committee(lt)
    lead = ap_lead(lt)
    if lead:
        lt = lt[lead[0]:]
    return lt if len(lt) >= MIN_LETTERS else ''


# Words that carry a verdict: a level of benefit (important, modéré, faible, insuffisant,
# mineure, ASMR I to V, progrès; gering, beträchtlich, erheblich, nicht quantifizierbar),
# its certainty (Anhaltspunkt, Hinweis, Beleg), favourable or not, superior or not
# inferior, an advantage or a disadvantage. Each must stand in the stretch found or within
# a few words of it: a page may say "important dans l'ensemble des indications à
# l'exception de X où le SMR est modéré" for "modéré dans X". A sentence one word away
# from the quote ("avis favorable" for "service médical rendu important") is another
# verdict, not a small wording difference. (a word of the quote, as letters, starting
# with; what the page must then say)
_VERDICT_WORDS = (
    ('insuffisan', r'insuffisan'), ('suffisan', r'(?<!in)suffisan'), ('important', r'important'),
    ('moder', r'moder'), ('faible', r'faible'), ('mineur', r'mineur'), ('majeur', r'majeur'),
    ('defavorable', r'defavorable'), ('favorable', r'(?<!de)favorable'), ('progres', r'progres'),
    ('superiorit', r'superiorit'), ('inferiorit', r'inferiorit'),
    ('radiation', r'radiation'), ('maintien', r'maintien'),
    ('gering', r'gering'), ('betrachtlich', r'betrachtlich'), ('erheblich', r'erheblich'),
    ('quantifizierbar', r'quantifizierbar'), ('anhaltspunkt', r'anhaltspunkt'), ('hinweis', r'hinweis'),
    ('vorteil', r'vorteil'), ('nachteil', r'nachteil'),
)
_VERDICT_EXACT = (('beleg', r'beleg(?!t)'),)            # the noun, not "belegt"
_VERDICT_PHRASES = (('pasdeprogres', r'pasdeprogres'), ('noninferiorit', r'noninferiorit'))
_ASMR = re.compile(r'\b(?:ASMR|[Nn]iveau)\s*(?:de\s+niveau\s+)?(IV|V|I{1,3})\b')
_NEAR = 80               # letters either side of a stretch where its verdict may stand
_LOOK_BACK = 40          # letters before a stretch where its first words may stand
_LOOK_ON = 24            # and after it, where a page puts a label it opens with ("Erstlinie")

# Words that decide which patients, which line of treatment or which schedule a quote is
# about ("ohne bekannte kardiovaskuläre Erkrankung", "BRAF-V600-Wildtyp", "non éligibles",
# "en 2ème ligne", "une injection hebdomadaire"). They must stand in the stretch itself,
# not merely near it: a page about the opposite group, worded almost the same, is not the
# quote's page. (a word of the quote, as letters, starting with; what the stretch must hold)
_WHO_WORDS = (
    ('ohne', r'ohne'), ('nicht', r'nicht'), ('kein', r'kein'), ('sans', r'sans'), ('non', r'non'),
    ('wildtyp', r'wildtyp'), ('sauvage', r'sauvage'),
    ('mutation', r'mutation|mutiert|mutant|mute'), ('mutiert', r'mutation|mutiert|mutant'),
    ('mutant', r'mutation|mutiert|mutant|mute'), ('mute', r'mutation|mute|mutant'),
    ('therapienaiv', r'therapienaiv|nichtvorbehandelt|unbehandelt'),
    ('therapieerfahren', r'therapieerfahren|(?<!nicht)vorbehandelt'),
    ('naif', r'naif|naiv'), ('naiv', r'naif|naiv|nichtvorbehandelt|unbehandelt'),
    ('hebdomadaire', r'hebdomadaire'), ('quotidien', r'quotidien'), ('mensuel', r'mensuel'),
    ('wochentlich', r'wochentlich'), ('taglich', r'taglich'), ('monatlich', r'monatlich'),
    ('erstlinie', r'erstlinie'), ('zweitlinie', r'zweitlinie'), ('drittlinie', r'drittlinie'),
)
_LINES = (r'(?:1ere|1re|premiere)ligne', r'(?:2eme|2e|deuxieme|seconde)ligne', r'(?:3eme|3e|troisieme)ligne')
# A word and the prefixes that turn it into its opposite ("éligibles" / "inéligibles",
# "non éligibles"; "adjuvant" / "néoadjuvant"; "geeignet" / "ungeeignet", "nicht geeignet").
_STEMS = (
    ('eligibl', ('in', 'non')), ('operabl', ('in', 'non')), ('resecabl', ('ir', 'non')),
    ('menopaus', ('non',)), ('neutropen', ('non',)), ('adjuvant', ('neo',)),
    ('geeignet', ('un', 'nicht')), ('resezierbar', ('nicht', 'un')),
)
# (the quote says, unless it also says, then the stretch may not say): "Wildtyp" is never
# placed on "Mutation", "positif" on "négatif", treatment-naive patients on pretreated ones.
_OPPOSITES = (
    (r'wildtyp|sauvage', r'mutation|mutiert|mutant|mute(?!r)', r'mutation|mutiert|mutant|mute(?!r)'),
    (r'mutation|mutiert|mutant|mute(?!r)', r'wildtyp|sauvage', r'wildtyp|sauvage'),
    (r'positi(?:f|v)', r'negati(?:f|v)', r'negati(?:f|v)'),
    (r'negati(?:f|v)', r'positi(?:f|v)', r'positi(?:f|v)'),
    (r'therapienaiv|naif|naive', r'therapieerfahren|vorbehandelt|pretrait',
     r'therapieerfahren|(?<!nicht)vorbehandelt|(?<!non)pretrait'),
    (r'therapieerfahren|(?<!nicht)vorbehandelt|(?<!non)pretrait', r'therapienaiv|naif|naive|nichtvorbehandelt|nonpretrait',
     r'therapienaiv|nichtvorbehandelt|naif|naive'),
)
# Denials the stretch may not add when the quote makes none: "kein Zusatznutzen" for
# "ein Zusatznutzen", "ohne" for "mit", "défavorable", "pas de progrès". ("nicht" is not
# among them: a page often adds it without changing who is meant, as in "bei den nicht
# schwerwiegenden Nebenwirkungen (Diarrhoe)" for "für Diarrhoe".)
_DENIALS = ('kein', 'ohne', 'defavorable', 'pasdeprogres')


def checks(sentence, lt=None):
    """What a stretch of a page must say for the quote to be placed on it, as a tuple of
    rules for says(): ('near', pattern) each verdict word of the quote, within _NEAR
    letters of the stretch; ('in', pattern) each word that decides who the quote is
    about, in the stretch or the few letters either side of it; ('not', pattern) a
    denial or an opposite the quote does not state, not in the stretch; ('decision',
    name) the early-access decision the quote states, which must be the one the page
    states beside the stretch, if it states one; ('sign', Sign) each bound or marker sign
    it sets (< 50 %, HER2−), which the page may not set the other way (see locate()).
    Only words that stand in `lt` (the letters looked for) count."""
    text = unicodedata.normalize('NFC', str(sentence or ''))
    said = letters(text)
    within = said if lt is None else lt
    out = []

    def rule(kind, value):
        if (kind, value) not in out:
            out.append((kind, value))

    words = [letters(x) for x in re.findall(r'\w+', text)]
    for i, w in enumerate(words):
        if not w or w not in within:
            continue
        # "non éligibles", "nicht geeignet": the next word's own rule takes "inéligibles",
        # "ungeeignet" as the same
        if i + 1 < len(words) and any(words[i + 1].startswith(st) and w in pre for st, pre in _STEMS):
            continue
        for start, pattern in _VERDICT_WORDS:
            if w.startswith(start):
                rule('near', pattern)
                break
        for word, pattern in _VERDICT_EXACT:
            if w == word:
                rule('near', pattern)
        for start, pattern in _WHO_WORDS:
            if w.startswith(start):
                rule('in', pattern)
                break
    for phrase, pattern in _VERDICT_PHRASES:
        if phrase in within:
            rule('near', pattern)
    for num in _ASMR.findall(text):
        pattern = r'(?:asmr|niveau)(?:deniveau)?' + num.lower() + r'(?![iv])'
        if re.search(pattern, within):
            rule('near', pattern)
    for pattern in _LINES:
        if re.search(pattern, within):
            rule('in', pattern)
    for stem, prefixes in _STEMS:
        for m in re.finditer(stem, within):
            if any(within[:m.start()].endswith(x) for x in prefixes):
                rule('in', '(?:' + '|'.join(prefixes) + ')' + stem)
            else:
                rule('in', ''.join(f'(?<!{x})' for x in prefixes) + stem)
    for says_, unless, never in _OPPOSITES:
        if re.search(says_, within) and not re.search(unless, said):
            rule('not', never)
    for word in _DENIALS:
        if word not in said:
            rule('not', word)
    lead = ap_lead(_committee(said))
    if lead and lead[1]:
        rule('decision', lead[1])
    marks = [('sign', Sign(said, at, ch)) for at, chars in signs(text).items() for ch in chars
             if said[max(0, at - 8):at + 3] in within]
    return tuple((kind, re.compile(v) if kind not in ('decision', 'sign') else v) for kind, v in out) + tuple(marks)


def says(rules, text, a, end, lead=0):
    """The stretch text[a:end] says what the quote says (see checks()). `lead` letters
    before it are the quote's first words when the match skipped them (a heading): what
    the page says there may not contradict the quote either."""
    for kind, value in rules:
        if kind == 'near':
            if not value.search(text, max(0, a - _NEAR), end + _NEAR):
                return False
        elif kind == 'in':
            if not value.search(text, max(0, a - _LOOK_BACK), end + _LOOK_ON):
                return False
        elif kind == 'not':
            if value.search(text, max(0, a - lead), end):
                return False
        elif kind in ('decision', 'stated'):
            stated = decision_beside(text, a, end)
            if (kind == 'stated' or stated) and stated != value:
                return False
    return sign_state(rules, text, a, end) != 'differs'


def run_ok(found, gap=2):
    """No more than `gap` pieces missing in a row: one changed word or a footnote mark
    costs a piece or two; a changed phrase (another population, line of treatment or
    combination) costs more and the sentence is not placed."""
    run = 0
    for hit in found:
        run = 0 if hit else run + 1
        if run > gap:
            return False
    return True


def in_order(seg, text, numbers, need=0.8, slack=40, need_last=True, rules=()):
    """(share, start, end) of the best stretch of text holding a segment's 12-letter pieces
    in their own order, close together, ending on its last words and with all its numbers
    and names, or None. The first piece or two may be missing (a heading the web page
    adds), never the last (where a sentence states its population or combination),
    unless the sentence only leads into a list (it ends with a colon). The stretch must
    also say what the quote says (rules, from checks())."""
    ps = pieces(seg)
    if len(ps) < 3:
        return None
    n, best = len(seg), None
    span = int(1.3 * n) + slack
    # a heading may cost the first piece or two of a long sentence, never of a short one
    skip = 0 if len(ps) < 6 else 1 if len(ps) < 10 else 2
    for first in range(skip + 1):
        a = text.find(ps[first])
        while a >= 0:
            found, pos, end = [False] * first + [True], a + len(ps[first]), a + len(ps[first])
            for p in ps[first + 1:]:
                b = text.find(p, max(a, pos - PIECE), a + span)
                found.append(b >= 0)
                if b >= 0:
                    pos, end = b + len(p), b + len(p)
            share = sum(found) / (len(ps) - first)
            if (share >= need and (found[-1] or not need_last) and run_ok(found)
                    and (best is None or share > best[0])
                    and numbers_in(numbers, text[max(0, a - 40):end + (0 if need_last else _LOOK_ON)])
                    and says(rules, text, a, end, first * PIECE + 4)):
                best = (share, a, end)
            a = text.find(ps[first], a + 1)
        if best and best[0] >= 0.999:
            break
    return best


def locate(seg, pages, numbers=None, lead_in=False, rules=(), report=None):
    """See _locate(). An early-access quote is first looked for where the page states the
    same decision beside it (the Collège's decision, the Commission's opinion), and only
    then where it states none (a "considérant" or the context of the request).
    A quote that sets a sign (TPS < 50 %, HR+) is placed where the page sets the same sign
    beside it, or on the one page it stands on. When it also stands on other pages and no
    page shows the same sign (the page text was kept without its signs, or the sign was
    not read), it is not placed: that page could be the one about TPS ≥ 50 %. `report`
    (a dict) then counts it under 'signs', so the document can be read again."""
    if not any(kind == 'sign' for kind, _ in rules):
        hit = _decided(seg, pages, numbers, lead_in, rules)
        return hit and hit[:4]
    left, seen = list(pages), []
    for _ in range(8):
        hit = _decided(seg, left, numbers, lead_in, rules)
        if not hit:
            break
        if hit[4] == 'same':
            return hit[:4]
        seen.append(hit)
        for i in range(hit[0], hit[1] + 1):
            left[i - 1] = Page('', {})
    if len(seen) == 1:
        return seen[0][:4]
    if seen and report is not None:
        report['signs'] = report.get('signs', 0) + 1
    return None


def _decided(seg, pages, numbers, lead_in, rules):
    for kind, value in rules:
        if kind == 'decision':
            hit = _locate(seg, pages, numbers, lead_in, tuple(rules) + (('stated', value),))
            if hit:
                return hit
    return _locate(seg, pages, numbers, lead_in, rules)


def _locate(seg, pages, numbers=None, lead_in=False, rules=()):
    """(page, page_end, quality, all_pages, signs) for one segment's letters, or None;
    signs is sign_state() of the stretch found.
    pages are the letters of each PDF page; page numbers start at 1.
      exact  the letters stand on the page as they are;
      split  the first and last words stand on the page (or across a page break) and
             what lies between them is the rest of the sentence, interrupted by a
             footnote, a page header or a line;
      close  nearly every 12-letter piece stands in order, close together, ending on
             its last words, with all its numbers and names: small wording
             differences only.
    A sentence is looked for on one page first, and over a page break only when it is
    long enough (60 letters) not to be pieced together from two unrelated lines. Whatever
    the match, the stretch must say what the quote says: its verdict words and its
    early-access decision (rules, from checks())."""
    n = len(seg)
    if n < MIN_LETTERS:
        return None
    hits, state = [], None
    for i, p in enumerate(pages):
        a = p.find(seg)
        while a >= 0 and not says(rules, p, a, a + n):
            a = p.find(seg, a + 1)
        if a >= 0:
            hits.append(i + 1)
            state = state or sign_state(rules, p, a, a + n)
    if hits:
        return hits[0], hits[0], 'exact', hits, state
    if numbers is None:
        numbers = NUMBERS.findall(seg)
    k = min(60, n // 2)
    head, tail, middle = seg[:k], seg[-k:], seg[k:n - k]

    def middle_holds(text):
        # the sentence between its first and last words: nearly all there, in order
        if not numbers_in(numbers, text):
            return False
        if len(middle) < 2 * PIECE:
            return True
        ps = pieces(middle)
        pos, found = 0, []
        for p in ps:
            b = text.find(p, max(0, pos - PIECE))
            found.append(b >= 0)
            if b >= 0:
                pos = b + len(p)
        return sum(found) >= len(ps) - max(1, len(ps) // 10) and run_ok(found)

    for i, p in enumerate(pages):
        a = p.find(head)
        while a >= 0:
            b = p.find(tail, a + k)
            if b >= 0 and b + k - a <= 1.3 * n + 60 and middle_holds(p[a:b + k]) and says(rules, p, a, b + k):
                return i + 1, i + 1, 'split', [i + 1], sign_state(rules, p, a, b + k)
            a = p.find(head, a + 1)
    best = None
    for i, p in enumerate(pages):
        hit = in_order(seg, p, numbers, need_last=not lead_in, rules=rules)
        if hit and (best is None or hit[0] > best[0]):
            best = (hit[0], i + 1, i + 1, sign_state(rules, p, hit[1], hit[2]))
    if best:
        return best[1], best[2], 'close', [best[1]], best[3]
    if n < 60:
        return None
    signed = any(kind == 'sign' for kind, _ in rules)
    join = _join if signed else (lambda x, y: x + y)
    # over a page break: the first words at the foot of one page, the last at the top of the next
    for i in range(len(pages) - 1):
        p, q = pages[i], pages[i + 1]
        a = p.find(head, max(0, len(p) - n - 400))
        while a >= 0:
            b = q.find(tail)
            if 0 <= b <= n + 600 and middle_holds(p[a:] + q[:b + k]):
                both = join(p, q)
                if says(rules, both, a, len(p) + b + k):
                    return i + 1, i + 2, 'split', [i + 1], sign_state(rules, both, a, len(p) + b + k)
            a = p.find(head, a + 1)
    for i in range(len(pages) - 1):
        foot = _cut(pages[i], -(2 * n + 400)) if signed else pages[i][-(2 * n + 400):]
        top = _cut(pages[i + 1], 0, 2 * n + 400) if signed else pages[i + 1][:2 * n + 400]
        both = join(foot, top)
        hit = in_order(seg, both, numbers, need_last=not lead_in, rules=rules)
        if hit and hit[1] < len(foot) < hit[2] and (best is None or hit[0] > best[0]):
            best = (hit[0], i + 1, i + 2, sign_state(rules, both, hit[1], hit[2]))
    if best:
        return best[1], best[2], 'close', [best[1]], best[3]
    return None


def nearest(seg, pages, size=12):
    """(page, share) of the page holding most of a segment's letters, in stretches of
    `size`: for reporting a sentence that was not found. Never used to cite a page."""
    chunks = [seg[j:j + size] for j in range(0, len(seg) - size + 1, size)] or [seg]
    best = (None, 0.0)
    for i, p in enumerate(pages):
        share = sum(1 for c in chunks if c in p) / len(chunks)
        if share > best[1]:
            best = (i + 1, share)
    return best


# ── Choosing the document a committee's wording is quoted from ──────────────────────────
HOSTS = {'HAS': ('www.has-sante.fr', 'has-sante.fr'), 'G-BA': ('www.g-ba.de', 'g-ba.de')}
NOT_OPINION = re.compile(r'synthese|summary|transcription|_en(?:[_.]|$)|anglais|english|version_anglaise|_val\.pdf'
                         r'|ansm|resume', re.I)   # ANSM's own opinions and summaries are not the committee's
PREFERENCE = [(re.compile(r'avisdef[_.]', re.I), 0), (re.compile(r'avis\d[_.]', re.I), 1),
              (re.compile(r'avis[_.]|_avis', re.I), 2), (re.compile(r'^ct_?\d{4,}\.pdf$', re.I), 3),
              (re.compile(r'\.pdf$', re.I), 4)]


def rank_of(name):
    for pat, rank in PREFERENCE:
        if pat.search(name):
            return rank
    return 99


def allowed(url, agency):
    try:
        loc = urlparse(str(url or '').strip())
    except ValueError:
        return False
    return loc.scheme == 'https' and loc.hostname in HOSTS.get(agency, ())


def candidates(db, ref, agency):
    """[(url, file name)] of the documents a committee's wording would be quoted from, the
    likeliest first: the Transparency Committee opinion (HAS; the CEESP economic opinion
    last), the Tragende Gründe (G-BA). IQWiG reports, transcripts, summaries and English
    versions are never among them."""
    rows = db.execute('SELECT document_type,document_title,source_url FROM documents WHERE appraisal_id=? ORDER BY row_id', (ref,)).fetchall()
    out = []
    for kind, title, url in rows:
        url = str(url or '').strip()
        name = url.rsplit('/', 1)[-1]
        if not allowed(url, agency) or not name.lower().endswith('.pdf') or NOT_OPINION.search(name):
            continue
        kind = str(kind or '')
        if agency == 'HAS':
            if re.search(r'ceesp economic opinion|economic committee paper', kind, re.I):
                out.append((6, name, url))      # last: for excerpts of the economic opinion
                continue
            rank = rank_of(name)
            opinion = re.search(r'committee opinion|committee decision|ct opinion', kind, re.I)
            # newer records list the opinion as an 'Official HAS document': taken when its
            # file is named as an opinion (…_AvisDef_CT21989.pdf)
            if not opinion and not (re.search(r'official', kind, re.I) and rank <= 2):
                continue
            out.append((rank, name, url))
        elif agency == 'G-BA':
            if not re.match(r'tragende gr', kind, re.I) or re.search(r'iqwig', name, re.I):
                continue
            out.append((0, name, url))
    seen, ranked = set(), []
    for _r, name, url in sorted(out):
        if url not in seen:
            seen.add(url)
            ranked.append((url, name))
    return ranked


# ── Page maps for the browser ──────────────────────────────────────────────────────────
def page_map(text, found, docs):
    """Flat list [start, end, page, page_end, document, ...] over the flattened text, in
    UTF-16 offsets; adjacent segments on the same pages are merged. found maps a segment
    key to (page, page_end, document url); docs is the list of document urls."""
    t, spans = segments(text)
    if not spans:
        return []
    u16, out, last = utf16_offsets(t), [], -2
    for i, (s, e) in enumerate(spans):
        hit = found.get(key(t[s:e]))
        if not hit or hit[2] not in docs:
            continue
        page, end, url = hit
        d = docs.index(url)
        # merge only with the segment just before, so no unlocated sentence is covered
        if out and last == i - 1 and out[-1][2] == page and out[-1][3] == end and out[-1][4] == d:
            out[-1][1] = u16[e]
        else:
            out.append([u16[s], u16[e], page, end, d])
        last = i
    return [x for seg in out for x in seg]


def cite_part(text, part, found, urls):
    """(url, page, page_end) of the stretch part of text (a substring once both are
    flattened and trimmed of '…'), when at least 90% of it lies on located segments."""
    t, spans = segments(text)
    p = flat(part).strip().strip('…').strip()
    at = t.find(p) if p else -1
    if at < 0:
        return None
    end, covered, lo, hi, url = at + len(p), 0, None, None, None
    for s, e in spans:
        if s >= end or e <= at:
            continue
        hit = found.get(key(t[s:e]))
        if not hit or hit[2] not in urls:
            continue
        if url is None:
            url = hit[2]
        elif hit[2] != url:
            continue
        covered += min(e, end) - max(s, at)
        lo = hit[0] if lo is None else min(lo, hit[0])
        hi = hit[1] if hi is None else max(hi, hit[1])
    if url is None or covered < 0.9 * (end - at):
        return None
    return url, lo, hi


def align(original, english, fmap):
    """The page map of a machine translation, read off the original's: sentence for
    sentence when both have as many segments, else by position, widening to every page
    the matching stretch of the original covers (at most three)."""
    if not fmap or not english:
        return []
    fo, fspans = segments(original)
    eo, espans = segments(english)
    if not fspans or not espans:
        return []
    fu, eu = utf16_offsets(fo), utf16_offsets(eo)
    segs = [fmap[i:i + 5] for i in range(0, len(fmap), 5)]

    def pages_between(a, b):
        hit = [s for s in segs if s[0] < b and s[1] > a]
        if not hit:
            return None
        lo, hi = min(s[2] for s in hit), max(s[3] for s in hit)
        docs = {s[4] for s in hit}
        if len(docs) != 1 or hi - lo > 2:
            return None
        return lo, hi, docs.pop()

    out = []
    for j, (s, e) in enumerate(espans):
        if len(espans) == len(fspans):
            fs, fe = fspans[j]
            got = pages_between(fu[fs], fu[fe])
        else:
            total_e, total_f = max(1, len(eo)), max(1, len(fo))
            a, b = s / total_e, e / total_e
            pad = 0.04
            got = pages_between(fu[int(max(0, a - pad) * total_f)], fu[min(len(fo), int(min(1, b + pad) * total_f))])
        if not got:
            continue
        lo, hi, d = got
        if out and out[-1][2] == lo and out[-1][3] == hi and out[-1][4] == d:
            out[-1][1] = eu[e]
        else:
            out.append([eu[s], eu[e], lo, hi, d])
    return [x for seg in out for x in seg]


# ── PDF text ───────────────────────────────────────────────────────────────────────────
def pdf_engine():
    """The PDF reader to use: PyMuPDF when installed (fast), else pypdf, else pdfplumber.
    EMANICA_PDF_ENGINE=pymupdf|pypdf|pdfplumber picks one."""
    import importlib.util, os
    order = ['pymupdf', 'fitz', 'pypdf', 'pdfplumber']
    want = os.environ.get('EMANICA_PDF_ENGINE', '').strip().lower()
    if want:
        order = [m for m in order if m.startswith(want[:5])] + order
    return next((m for m in order if importlib.util.find_spec(m)), None)


def pdf_pages(path):
    """The text of each page."""
    engine = pdf_engine()
    if engine in ('pymupdf', 'fitz'):
        mupdf = __import__(engine)
        with mupdf.open(str(path)) as doc:
            return [page.get_text('text') or '' for page in doc]
    if engine == 'pypdf':
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        out = []
        for page in reader.pages:
            try:
                out.append(page.extract_text() or '')
            except Exception:
                out.append('')
        return out
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        out = []
        for page in pdf.pages:
            try:
                out.append(page.extract_text() or '')
            except Exception:
                out.append('')
        return out


def save_pages(path, raw):
    """Keeps each page's letters and signs (read_pages()) in `path`, and returns them."""
    pages = read_pages(raw)
    with gzip.open(path, 'wt', encoding='utf-8') as fh:
        json.dump({'letters': pages, 'signs': [sorted(p.signs.items()) for p in pages]}, fh)
    return pages


def load_pages(path):
    """The pages kept by save_pages(); a list of letters (kept by a version that did not
    keep signs) gives pages whose signs are unknown (None)."""
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return [Page(p) for p in data]
    return [Page(p, {int(i): c for i, c in s}) for p, s in zip(data['letters'], data['signs'])]
