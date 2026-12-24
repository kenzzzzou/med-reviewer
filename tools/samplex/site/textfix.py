"""Automatic text clean-ups for pooled-bank items, used by build_banks.py.

* lock_choices(): choices that refer to other letters are reworded so the site keeps them in place
  ("Only B and C" → "Both B and C", "All of the statements are correct" → "All of the above").
* is_locked(): the site never shuffles True/False items or items with a LOCKED_CHOICE choice (same regex as
  public/index.html), so their A/B/C/D letters still match the screen and are left alone.
* rewrite_letters(): in items whose choices DO shuffle, letter references in the rationale become the choice text:
    "B (EIEC) invades …"            → "EIEC invades …"
    "B is wrong — …" / "D describes" → "“<choice text>” is wrong — …"
    "B, C and D are all accurate"    → "The other three statements are all accurate"
    "which is what makes D the answer" → "… makes “All of the above” the answer"
  Letters that are not choice references are kept: lipid A, subunit B, Category A agent, serogroups A, B, C,
  serovars A–C, Type A, Group A drug, a sentence starting "A 22-year-old …".
* clean_stem(): removes "CASE 2 (for numbers 81–82):" / "Case for questions numbers 34 to 36" headers.
* join_initials(): "<b>E</b> nterobacter, <b>S</b> erratia …" mnemonics → "<b>E</b>nterobacter, …".
* fix_subscripts(): restores subscripts/superscripts the PDF text layer drops (H₂S, CO₂, H⁺/K⁺-ATPase …).
* extra_flags(): things that still need a decision (matching-type stems, stems that lean on the previous
  item, a lone "CO" or "G" that may have lost its subscript, letter references the rewrite could not place).
"""
import difflib, html, os, re, sys, unicodedata
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pool'))      # common.py: there, or next to this file in the skill
from common import same_question, squash, signs, diff_words

# the site's own rule (public/index.html, LOCKED_CHOICE): these choices keep their position, so letters stay valid
LOCKED_CHOICE = re.compile(r'\b(all|none|both|any|neither)\b.*\b(above|these)\b'
                           r'|^\s*(both\s+)?([a-e]|i{1,3}|iv|v|\d)\s*(,|and|&|\+)\s*([a-e]|i{1,3}|iv|v|\d)\b', re.I)


def lock_choices(choices):
    """reword letter-combination choices into forms the site locks in place; returns (choices, changed)"""
    out, changed = [], []
    for c in choices:
        n = c
        m = re.fullmatch(r'\s*(?:only\s+)?([A-E])\s*(?:,|&|and)\s*([A-E])(?:\s+only)?\s*\.?\s*', c, re.I)
        if m and not LOCKED_CHOICE.search(c):
            n = f'Both {m.group(1).upper()} and {m.group(2).upper()}'
        elif re.fullmatch(r'\s*all of the (statements|choices|options)\b.*', c, re.I):
            n = 'All of the above'
        elif re.fullmatch(r'\s*none of the (statements|choices|options)\b.*', c, re.I):
            n = 'None of the above'
        if n != c: changed.append((c, n))
        out.append(n)
    return out, changed


def is_locked(choices):
    if len(choices) == 2 and choices[0].strip().lower() == 'true' and choices[1].strip().lower() == 'false':
        return True
    return any(LOCKED_CHOICE.search(str(c)) for c in choices)


def _cap(s): return s[:1].upper() + s[1:]


def _quote(s, n=70):
    s = re.sub(r'<[^>]+>', '', s).strip().rstrip('.')
    if len(s) > n: s = s[:n].rsplit(' ', 1)[0] + '…'
    return '“' + s + '”'


_NOT_A_CHOICE = re.compile(r'(Group|Serogroup|Category|Type|type|group|toxin|lipid|subunit|Exotoxin|vitamin|'
                           r'amphotericin|serovars?|serotype|Hepatitis|hepatitis|the|Statement|biotype|protein|'
                           r'immunoglobulin|Ig|factor|Factor|Plan|plan|Zone|zone|class|Class)\s$')
_VERBS = (r'(?:is|are|was|names|describes|wrongly|fails|inverts|conflates|states|would|corresponds|qualifies|'
          r'swaps|cannot|pair|pairs|has|have|both|refers|gives|lists|confuses|mixes|matches|reverses|overstates|'
          r'understates|misses|omits|belongs|suggests|points|applies|describe)')


_LIST = re.compile(r'(?<![\w-])[A-H](?: \((?:[^()]|\([^()]*\))*\))?\s*(?:,\s*(?:and|or)?|and|or|&|&amp;)$')
_LEADS = re.compile(r'(?:^|[.:;!?)”"—–>]|,|\b(?:and|or|nor|but|so|while|whereas|because|although|though|since|that|why|makes|only|both|choices?|options?|answers?|letters?))$', re.I)
def _leads(pre):
    """True when a letter after `pre` opens a sentence, clause or list of choices. Anywhere else it belongs to the
    word before it: "toxin A (enterotoxin)", "Influenza A has", "vitamin D is", "hepatitis A and B are"."""
    p = re.sub(r'</?[a-z][^>]*>', '', pre).rstrip()
    while m := _LIST.search(p): p = p[:m.start()].rstrip()
    return bool(_LEADS.search(p))


def rewrite_letters(text, choices, ans):
    """rewrite letter references for an item whose choices shuffle; ans is the keyed letter. Only a letter that opens
    a sentence, clause or list is rewritten (_leads); the rest is left for the FLAGS list."""
    L = 'ABCDEFGH'[:len(choices)]

    # "B, “Known as traveler's diarrhea…”" (letter + the choice quoted) → just the quote
    def lq(m):
        x = m.group(1)
        if x not in L: return m.group(0)
        q_ = re.sub(r'[^a-z0-9]', '', m.group(2).lower()); c_ = re.sub(r'[^a-z0-9]', '', re.sub(r'<[^>]+>', '', choices[L.index(x)]).lower())
        if q_ and c_ and (q_[:25] in c_ or c_[:25] in q_): return '“' + m.group(2) + '”'
        return m.group(0)
    text = re.sub(r'(?<![\w.’\'°-])([A-H]),?\s+“([^”]{3,})”', lq, text)

    # "B (EIEC) …" → "EIEC …" (one nesting level of parentheses inside)
    def par(m):
        if m.group(1) not in L: return m.group(0)
        a, b = (re.sub(r'[^a-z0-9]', '', re.sub(r'<[^>]+>', '', x).lower()) for x in (m.group(2), choices[L.index(m.group(1))]))
        if not _leads(text[:m.start()]) and difflib.SequenceMatcher(None, a, b).ratio() < .6: return m.group(0)   # "toxin A (enterotoxin)"
        pre = text[:m.start()].rstrip()
        s = m.group(2)
        if not pre or pre.endswith((':', '.', '>', '—')): s = _cap(s)
        return s
    text = re.sub(r'(?<![\w.’\'°-])([A-H]) \(((?:[^()]|\([^()]*\))*)\)', par, text)

    # "B, C and D are …" / "C and D both …"
    def grp(m):
        ls = re.findall(r'[A-H]', m.group(0))
        if any(x not in L for x in ls) or not _leads(text[:m.start()]): return m.group(0)
        others = [x for x in L if x != ans]
        if sorted(ls) == others:
            noun = 'statements' if any(len(c) > 60 or c.rstrip().endswith('.') for c in choices) else 'options'
            word = {2: 'two', 3: 'three', 4: 'four'}.get(len(others), '')
            pre = text[:m.start()].rstrip()
            lead = 'The other' if (not pre or pre.endswith((':', '.', '>'))) else 'the other'
            return f'{lead} {word} {noun}'.replace('  ', ' ')
        return ', '.join(_quote(choices[L.index(x)], 50) for x in ls[:-1]) + ' and ' + _quote(choices[L.index(ls[-1])], 50)
    text = re.sub(r'(?<![\w.’\'°–-])[A-H](?:, [A-H])* and [A-H](?![\w.’\'–-])(?=\s+' + _VERBS + r'\b|\s+—)', grp, text)

    # single letters used as the subject of a sentence: "B is wrong", "D describes", "D —"
    def one(m):
        if not _leads(text[:m.start()]): return m.group(0)
        x = m.group(1)
        if x not in L: return m.group(0)
        return _quote(choices[L.index(x)])
    text = re.sub(r'(?<![\w.’\'°–-])([A-H])(?![\w’\'–-])(?=\s+' + _VERBS + r'\b|\s+—|\s+the answer|\s+is excluded)', one, text)
    text = re.sub(r'\b(makes|keys?|keyed|takes|accepts|chose|choose) ([A-H])(?=\s+the answer\b|,|;|\s—|\.(?!\s*[A-Za-z]))',
                  lambda m: m.group(1) + ' ' + _quote(choices[L.index(m.group(2))]) if m.group(2) in L else m.group(0), text)
    text = re.sub(r'\bStatement ([A-H]) is\b', lambda m: 'This statement is' if m.group(1) == ans else
                  (_quote(choices[L.index(m.group(1))]) + ' is' if m.group(1) in L else m.group(0)), text)
    return text


def leftover_letters(text, n_choices):
    """letter references that may still point at a choice (for the FLAGS list)"""
    L = 'ABCDEFGH'[:n_choices]
    out = []
    for m in re.finditer(r'(?<![\w.’\'°–-])([A-H])(?![\w.’\'–-])', text):
        if m.group(1) not in L: continue
        pre = text[max(0, m.start() - 16):m.start()]
        post = text[m.end():m.end() + 14]
        if _NOT_A_CHOICE.search(pre): continue
        if re.match(r'\s+[\dA-Za-z]', post) and not re.match(r'\s+(and|or|—|' + _VERBS + r')\b', post): continue   # "A 22-year-old", "A Gram-negative rod"
        if re.match(r'\s*[–-]\s*[A-H]\b', post) or re.search(r'[A-H]\s*[–-]\s*$', pre): continue                  # ranges A–C
        if re.match(r',\s*[A-H],', post) or re.search(r'[A-H],\s*$', pre): continue                                # serogroups A, B, C, W-135
        if re.match(r'^\s*(antigen|subunit|toxin|protein|drug|bioterrorism)', post): continue
        out.append(text[max(0, m.start() - 35):m.end() + 30])
    return out


_CASE_HEAD = [
    re.compile(r'^\s*CASE\s*\d+\s*\((?:for\s+)?(?:numbers?|nos?\.?|items?|questions?)\s*[\d–\-, to]+\)\s*[:.]\s*', re.I),
    re.compile(r'^\s*Case for (?:questions?\s+)?(?:numbers?|nos?\.?|items?)\s*\d+\s*(?:to|–|-)\s*\d+\s*[:.]?\s*', re.I),
]


def clean_stem(q):
    for r in _CASE_HEAD: q = r.sub('', q)
    return q


_SUBS = [
    (re.compile(r'\bH S\b'), 'H₂S'),
    (re.compile(r'(\d\s?%\s)CO(?![₂\w])'), r'\1CO₂'),
    (re.compile(r'\b(ammonia and|urea to ammonia and) CO(?![₂\w])'), r'\1 CO₂'),
    (re.compile(r'\bfrom CO and H(?![₂\w])'), 'from CO₂ and H₂'),
    (re.compile(r'\bH\s*\+?\s*/\s*K\s*\+?\s*-?\s*ATPase'), 'H⁺/K⁺-ATPase'),   # also "H + /K + -ATPase" (MIC B26-18)
    (re.compile(r'(oxidation-reduction potential \()E(\))'), r'\1Eₕ\2'),
    (re.compile(r'\bribosylates G, locking'), 'ribosylates Gₛ, locking'),
]


def join_initials(h):
    """mnemonic initials the PDF split off their words: "<b>E</b> nterobacter, <b>S</b> erratia, <b>C</b> itrobacter"
    → "<b>E</b>nterobacter, …" (only when 3+ such initials run together, so ordinary "<b>A</b> word" is untouched)"""
    pat = re.compile(r'<b>([A-Z])</b> ([a-z]{2,})')
    if len(pat.findall(h)) < 3: return h
    return pat.sub(r'<b>\1</b>\2', h)


def fix_subscripts(s):
    for r, new in _SUBS: s = r.sub(new, s)
    return s


def extra_flags(q, rat_text):
    """stems/rationales that need a judgement call"""
    f = []
    if re.match(r'\s*same\b[^:;?]{3,60}[:;]', q, re.I): f.append('stem opens with "Same … case": students see no earlier question, reword it')
    if re.search(r'\bMATCHING\b|\bMatch the\b|\bmatch each\b', q, re.I):
        f.append('matching-type stem: rewrite it as a single question ("Which … causes …?") and check the choices')
    if re.search(r'\b(this|the given|the above|the same|previous) (case|patient|scenario)\b', q, re.I) \
            and len(q) < 140 and not re.search(r'\d+[- ]?(year|month|day)s?[- ]old|\b\d+/[MF]\b', q):
        f.append('stem leans on the previous item (no case details here): give it its own short case')
    if not re.search(r'[?:.…)]\s*$|\(T/F\)\s*$', q):
        f.append('stem does not end like a question: add "What is the most likely …?" or similar')
    elif len(q) > 180 and '?' not in q and not q.rstrip().endswith(':') and not q.rstrip().endswith('(T/F)'):
        f.append('long case stem with no question: the PDF row probably lost its question line — add one '
                 '("What is the most likely organism?")')
    for m in re.finditer(r'(?<![\w₂])CO(?=[\s,.;)])', rat_text + ' ' + q):
        f.append('possible lost subscript: "…' + (rat_text + ' ' + q)[max(0, m.start() - 25):m.end() + 15] + '…" (CO₂ or carbon monoxide?)')
    for m in re.finditer(r'\bG[ₒᵒ°](?=\s|\b)|ribosylates G(?=[\s,.])', rat_text):
        f.append('check the G-protein subunit: "…' + rat_text[max(0, m.start() - 30):m.end() + 20] + '…" (Gₛ, Gᵢ or Gₒ?)')
    return f


# ---------- layout clean-ups of rationale blocks (full-rationale PDFs), run before the blocks become HTML
_TAGS = re.compile(r'<[^>]+>')
def _txt(h): return re.sub(r'\s+', ' ', _TAGS.sub('', h)).strip()
_CHOICE_LINE = re.compile(r'^[A-E][.)]\s+[A-Z0-9“"(]')
_ENDS = re.compile(r'[.!?:;)\]”"…]$')


def _join_html(a, b):
    """join two pieces of one sentence the PDF broke apart; "<i>x</i>" + "<i>y</i>" → "<i>x y</i>" """
    if a.endswith('</i>') and b.startswith('<i>'): return a[:-4] + ' ' + b[3:]
    return a.rstrip() + ' ' + b.lstrip()


def tidy_spacing(h):
    """"immunomodulatory ." → "immunomodulatory."; "radical formation , less" → "radical formation, less" """
    return re.sub(r'(\w|\))\s+([.,;])(?=\s|<|$)', r'\1\2', h)


def clean_blocks(blocks, choices=None):
    """Layout repairs that need no judgement (the text itself is never changed):
       * a bullet or paragraph broken mid-sentence is joined back ("… improved" + "microcirculation");
       * the item's own choices pasted into the rationale as bullets ("A. Increased immune dysfunction") are dropped
         — a single line only when it matches one of this item's choices, a run of 3+ "A./B./C." lines always;
       * spaces before . , ; are removed."""
    norm = lambda s: re.sub(r'[^a-z0-9]', '', s.lower())
    chs = [norm(_txt(str(c))) for c in (choices or [])]
    out = []
    for b in blocks:
        b = dict(b)
        if b['k'] == 'ul':
            items = []
            for x in b['items']:
                t = _txt(x)
                if items and re.match(r'^[a-z]', t) and not _ENDS.search(_txt(items[-1])) \
                        and not re.match(r'^(e\.g\.|i\.e\.|vs\b|pH\b)', t):
                    items[-1] = _join_html(items[-1], x)
                else:
                    items.append(x)
            keep, run = [], []
            def flush():
                if len(run) >= 3: pass                                          # a pasted A–D choice list
                else:
                    for x in run:
                        body = norm(re.sub(r'^[A-E][.)]\s+', '', _txt(x)))
                        if not (body and any(body == c or (len(body) > 8 and (c.startswith(body) or body.startswith(c))) for c in chs if c)):
                            keep.append(x)
                run.clear()
            for x in items:
                if _CHOICE_LINE.match(_txt(x)) and len(_txt(x)) < 120: run.append(x)
                else: flush(); keep.append(x)
            flush()
            b['items'] = [tidy_spacing(x) for x in keep]
            if not b['items']: continue
            if out and out[-1]['k'] == 'ul': out[-1]['items'] += b['items']; continue
        elif 'h' in b:
            b['h'] = tidy_spacing(b['h'])
            if out and out[-1]['k'] == 'p' and b['k'] == 'p':
                prev = _txt(out[-1]['h']); t = _txt(b['h'])
                if (prev.count('(') > prev.count(')') or re.match(r'^[a-z]', t)) and not _ENDS.search(prev):
                    out[-1]['h'] = _join_html(out[-1]['h'], b['h']); continue
        out.append(b)
    return out


def only_repeats_answer(blocks, answer):
    """a version whose rationale is just "★ <its answer>" adds nothing — the arrow already shows the answer"""
    if len(blocks) != 1 or blocks[0]['k'] != 'star': return False
    norm = lambda s: re.sub(r'[^a-z0-9]', '', s.lower())
    s, a = norm(_txt(blocks[0]['h']).lstrip('★ ')), norm(answer or '')
    return bool(s) and (s == a or (a and (s in a or a in s and len(s) - len(a) < 15)) or len(s) < 4)      # longer: it gives a reason


# ---------- is it the same question? (tags are reused, and wording is cleaned up on the way to the site)
_MARKUP = re.compile(r'</?(?:p|ul|li|div|span|table|thead|tbody|tr|th|td|figure|img|br|b|i|u|em|strong|sub|sup)(?:\s[^<>]*)?/?>', re.I)      # "< 5 … > 3" is not a tag
_GREEK = {c: unicodedata.name(c).split()[-1].lower() for c in 'αβγδεζηθικλμνξοπρστυφχψω'}
def spelled(s):
    """no markup, one spelling: α → alpha, 10³ → 103, CO₂ → CO2, é → e"""
    s = html.unescape(_MARKUP.sub('', str(s))).replace('≠', '=/=').replace('\u200b', '')
    s = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c))
    return re.sub('[−–]', '-', ''.join(_GREEK.get(c.lower(), c) for c in s))
def bare(s):
    """what two texts are compared by: letters, digits and the signs that change a meaning (<, >, =, +, ↑, a minus before a number or at the end,
    and what stands inside a number: 2.5, 2-4, 1:10, 1/2)"""
    s = re.sub(r'(?<=\d),(?=\d{3}(?!\d))', '', spelled(s).lower().replace('⁄', '/'))
    s = re.sub(r'(?<=\d)\s*-\s*(?=\d)', '–', s)      # a range: 2-4 is not 24
    s = re.sub(r'(?<=[^\s(])-(?!\s*(?:$|[,;)/]))|-(?!\d|\s*(?:$|[,;)/]))', '', s)
    return re.sub(r'(?<!\d)[.:/]|[.:/](?!\d)|[^\w<>=≤≥±↑↓+\-–.:/]|_', '', s)
def marks(s):
    """Greek letters and comparison signs of a question: a different one is a different question"""
    return sorted(re.findall('[<>=≤≥±↑↓]|' + 'alpha|beta|gamma|delta|epsilon|kappa|lambda|omega|sigma', spelled(s).lower()))

_SUBDIGITS = str.maketrans('₀₁₂₃₄₅₆₇₈₉₊₋⁺⁻', '0123456789+-+-')
def plain_stem(q):
    """a question without what the build adds or cleans: (T/F), case header, subscripts, zero-width spaces, markup"""
    q = html.unescape(_MARKUP.sub(' ', str(q))).replace('\u200b', '').strip()
    q = re.sub(r'\s*\((T/F|[A-Z0-9-]+ version)\)\s*$', '', q)
    q = re.sub(r'^\s*(True or False|T or F)\s*[:.-]\s*|\s*(True or False|T or F)\s*[:.?]?\s*$', '', q, flags=re.I)
    return fix_subscripts(clean_stem(q)).translate(_SUBDIGITS).strip()


def same_wording(a, b):
    """same_question(), but a swapped word, number or "not" is another question, and so is another question about one long case"""
    a, b = plain_stem(a), plain_stem(b); x, y = bare(a), bare(b)
    if not x or not y: return False
    if x == y or min(len(x), len(y)) > 15 and (x.endswith(y) or y.endswith(x)): return True      # a case or instruction before it
    tail = lambda s: re.split(r'(?<=[.!?:;])\s+', s)[-1]
    if marks(a) != marks(b): return False
    a, b = spelled(a), spelled(b); d = diff_words(a, b); mine = {w for w in d if re.search(r'(?<![a-z])' + re.escape(w) + r'(?![a-z])', a.lower())}
    typo = lambda w, other: difflib.get_close_matches(w, other, 1, .8)
    return (same_question(a, b) and same_question(tail(a), tail(b)) and signs(a.lower()) == signs(b.lower())
            and all(typo(w, d - mine) for w in mine) and all(typo(w, mine) for w in d - mine))


def stems(case, q):
    """the question with its case, and alone unless it says too little by itself ("What is the diagnosis?")"""
    return [f'{case} {q}'.strip()] + [q] * (not case or len(squash(q)) > 40)


def with_pairs(q, pairs):
    for old, new in pairs or []:
        if q.count(old) == 1: q = q.replace(old, new)
    return q


# ---------- questions that rely on something the student cannot see
_PIC = r'(?:pictures?|photos?|photographs?|images?|figures?|graphs?|tracings?|auscultograms?|diagrams?|illustrations?|tables?)'
_SCAN = r'(?:ecgs?|ekgs?|x-?rays?|radiographs?|slides?|scans?|films?|smears?|curves?|specimens?|plots?)'
_WHO = r'(?:case|patient|scenario|vignette|question|item|number|study)'
_UNSEEN = [(re.compile(rx, re.I), why) for rx, why in (
    (r'\bnot reproduced\b', 'its picture is not there'),
    (rf'\b{_PIC}(?: \w+){{0,2}},? (?:shown|below|above|attached|provided|(?:to|on|at) the (?:right|left))\b'
     rf'|\b(?:{_PIC}|{_SCAN})(?: (?:is|are|was))? (?:as )?(?:shown|given|attached|provided)(?: (?:here|below|above))?(?=[.,:;?)]|$| (?:to|on) the)'
     rf'|\b(?:{_PIC}|{_SCAN})(?: is| are)? below\b|\bfollowing {_PIC}\b|\bthe {_PIC} (?:shows?|depicts?)\b'
     rf'|\b(?:refer to|based on|see|in|from|on|using|identify) (?:the|this) (?:(?!clinical)\w+ ){{0,3}}{_PIC}\b(?! of\b)'
     rf'|\bbelow is an? {_PIC}\b|\b(?:is|are) shown below\b|\b(?:show\w* \w+|based on) the forest plot\b|\bplot for numbers\b|\b(?:agent|fiber|drug) [A-H]\b.* (?:most|more|than|versus|last|longest|fastest)\b|\b(?:data|information) given\b|\bgiven (?:\w+ )?{_SCAN}\b', 'mentions a picture, but the question has none'),
    (r'\bsamplex\b', 'names a case that is not given'),
    (rf'^\s*same {_WHO}\b|\b(?:the above|above|previous|preceding|the same) {_WHO}\b(?! group)|\b{_WHO} above\b(?! (?:\d|the age))', 'leans on another question'),
    (r'^\s*(?:matching[- ]type\b[^.:]*[.:]?\s*)?(?:match\b[^.:]*[.:]?)?\s*$|\bcolumn [AB12]\b', 'leftover matching-type item'))]
_LOST_CASE = re.compile(r'(?:which|what|how|why)\b(?:(?!patient|person|\ban? ).)*\b(?:his|her|him|he|she)\b.*|(?:which|what)(?: \w+){1,3} (?:will|would|should) you (?:give|do|prescribe|request|order)\?'
                        r'|(?:which|what)\b(?:(?!patient|person|\ban? ).)* at this (?:time|point)\?', re.I)


def context_gap(q, choices, has_pic):
    """(why the question may not be answerable as the student sees it, sure?). Not sure when it brings a case or data of its own"""
    q, maybe = q.replace('\u200b', '').strip(), ''
    tf, numbers = list(choices or [])[:1] == ['True'], len(re.findall(r'\d+(?:[.,]\d+)*', q))
    for n, (rx, why) in enumerate(_UNSEEN):
        if n == 1 and has_pic or not (m := rx.search(q)): continue
        said = f'{why} (“{m.group(0).strip()}”)'
        if (n == 1 and (numbers >= 4 and re.search(r'\btable', m[0], re.I) or numbers >= 2 and re.search(r'\b(?:data|information) given|^(?:agent|fiber|drug) ', m[0], re.I))
                or n == 3 and (re.match(r'.{30,}?[.!?:]\s', q[:m.start()], re.S) or tf and 'same' in m[0].lower())
                or n == 4 and re.search(r'[.:]\s*\S{3,}', q[m.end():])): maybe = maybe or said
        else: return said, True
    if not has_pic and choices and all(re.match(r'\s*(?:agent|curve|figure|graph|picture|image|point|arrow|tracing|auscultogram) [A-H1-9]\b', str(c), re.I) for c in choices): return 'its choices point into a picture, but the question has none', not maybe
    if len(q) < 90 and _LOST_CASE.fullmatch(q): return 'its case is missing', True
    return maybe, False


def missing_context(q, choices, has_pic):
    """why the question cannot be answered as the student sees it (a case, picture or list that is not there), or ''"""
    why, sure = context_gap(q, choices, has_pic)
    return why if sure else ''
