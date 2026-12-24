"""Shared helpers for the pooled-question-bank scripts.

Every script takes the path of config.json as its only argument. Paths inside the
config are relative to the folder that holds config.json.
"""
import glob, hashlib, json, os, re, sys, html
from difflib import SequenceMatcher

def load_config(argv=None):
    argv = argv if argv is not None else sys.argv
    if len(argv) < 2:
        sys.exit(f'usage: python3 {os.path.basename(argv[0])} path/to/config.json')
    path = os.path.abspath(argv[1])
    cfg = json.load(open(path))
    base = os.path.dirname(path)
    cfg['_base'] = base
    for k in ('pdf', 'work_dir', 'out_pdf'):
        if k in cfg and not os.path.isabs(cfg[k]):
            cfg[k] = os.path.join(base, cfg[k])
    os.makedirs(cfg['work_dir'], exist_ok=True)
    cfg['_set_order'] = [s['key'] for s in cfg['sets']]
    cfg['_tag'] = {s['key']: s['tag'] for s in cfg['sets']}
    return cfg

def wpath(cfg, name):
    return os.path.join(cfg['work_dir'], name)

def load_json(path, default=None):
    return json.load(open(path)) if os.path.exists(path) else default

def dump_json(obj, path):
    json.dump(obj, open(path, 'w'), indent=1, ensure_ascii=False)

# ---- check results: verify.py and receipt.py record them, load_bank.py and emit.py refuse a bank without them
def digest(units):
    return hashlib.sha256(json.dumps(units, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def bank_stamp(cfg, site):
    """one value for everything verify.py compares: another build, or a work file edited since, gives another one"""
    h = hashlib.sha256(digest({k: v for k, v in (site or {}).items() if k not in ('receipt', 'checks')}).encode())      # receipt.py adds those two
    for f in [cfg['out_pdf'], *(wpath(cfg, n) for n in ('bank.html', 'items.json', 'units.json', 'notes.json', 'trans_check.json')), *sorted(glob.glob(wpath(cfg, 'structure_*.json')))]:
        if os.path.exists(f): h.update(open(f, 'rb').read())
    return h.hexdigest()

def verify_state(rec, stamp, accepted):
    """(checks["verify"], problems, false alarms accepted [(line, reason)]). rec = what verify.py recorded; accepted = config
    "verify_accepted" {"the problem exactly as verify.py prints it": "why it is a false alarm"}: a new problem is never covered"""
    none = {'ok': False, 'problems': 0, 'accepted': ''}
    if not rec: return none, ['run verify.py: this bank has not been verified'], []
    if rec['stamp'] != stamp: return none, ['run verify.py again: the bank was built again, or its work files changed, after it ran'], []
    fine = [(p, str(accepted.get(p) or '').strip()) for p in rec['problems']]
    bad = [f'verify.py: {p}' for p, r in fine if not r]; fine = [(p, r) for p, r in fine if r]
    return {'ok': not bad, 'problems': len(rec['problems']), 'accepted': '; '.join(dict.fromkeys(r for _, r in fine))}, bad, fine

def bank_gate(D):
    """why this .site.json may not go on the site; [] when receipt.py, the last step of the pool, found all in order"""
    R, K = D.get('receipt'), D.get('checks')
    if not R: return ['this bank has no receipt: run verify.py, then receipt.py']
    why = [] if R.get('ok') is True else ['its receipt has problems: run receipt.py, settle what it names, and run it again']
    if not K: return why + ['nothing shows that verify.py and trans_check.py were run: run verify.py, then receipt.py']
    v, t = K.get('verify') or {}, K.get('trans') or {}
    if v.get('ok') is not True: why.append(f'verify.py is missing, out of date or has open problems ({v.get("problems", 0)} found): run verify.py, then receipt.py')
    if t.get('status') not in ('ok', 'not done'): why.append(f'the trans check is not settled ({t.get("why") or "no result"}): run trans_check.py --check, then build.py, verify.py and receipt.py')
    if K.get('digest') != digest(D['units']): why.append('the questions were changed after the receipt: run build.py, verify.py and receipt.py again')
    return why

def unchecked(argv):
    """(the other arguments, the reason after --unchecked or '')"""
    if '--unchecked' not in argv: return argv, ''
    i = argv.index('--unchecked'); why = argv[i + 1].strip() if i + 1 < len(argv) else ''
    if not why or why.startswith('--'): sys.exit('--unchecked needs the reason in quotes: --unchecked "older bank, made before the checks"')
    return argv[:i] + argv[i + 2:], why

def same_question(a, b):
    """Two printings of one stem? Typing differences pass; another question does not."""
    a, b = squash(a), squash(b)
    return a == b or (min(len(a), len(b)) > 20 and (a in b or b in a)) or SequenceMatcher(None, a, b, autojunk=False).ratio() > 0.8

def trans_note(v):
    """the ⚠ of a trans_check.json verdict (trans_check.py), or None"""
    if not v or v.get('verdict') != 'contradicts': return None
    return f"⚠ Your trans disagrees with this key: {html.escape(v['says'], quote=False)} ({html.escape(v['where'], quote=False)}). The samplex's key is kept; check it."

def same_papers(cfg, items):
    """({tag: tag it counts as}, problems, copies [(id, id)]). One exam paper in two files would make every question of it look
    repeated. Different exams overlap by up to 40 %, copies by nearly all of the smaller one.
    config "same_paper": [["B28", "S28"]] counts them once; "different_papers": [[…]] settles a pair as two exams."""
    # shortcut: compares wording, so two students' differently worded recalls of one exam are not caught; compare topics and keys too if that turns up
    import itertools
    words, by = {}, {}
    for i in items:
        words[i['id']] = set(re.findall(r'[a-z0-9]+', (i['stem'] + ' ' + ' '.join(i['ch'])).lower())); by.setdefault(i['tag'], []).append(i['id'])
    paper = {t: t for t in by}; bad, copies = [], []
    settled = {frozenset(p) for k in ('same_paper', 'different_papers') for g in cfg.get(k, []) for p in itertools.combinations(g, 2)}
    for t in {t for p in settled for t in p} - set(cfg['_tag'].values()): bad.append(f'same_paper / different_papers: unknown set tag {t}')
    for g in cfg.get('same_paper', []):
        first = min((paper.get(t, t) for t in g), key=list(cfg['_tag'].values()).index)
        old = {paper.get(t, t) for t in g}; paper = {t: first if p in old else p for t, p in paper.items()}
    for a, b in itertools.combinations(by, 2):
        x, y = sorted((by[a], by[b]), key=len); m = []
        for i in x:
            j = max(y, key=lambda k: len(words[i] & words[k]) / (len(words[i] | words[k]) or 1))
            if len(words[i] & words[j]) >= .8 * len(words[i] | words[j]): m.append((i, j))
        if paper[a] == paper[b]: copies += m
        elif len(m) >= 5 and len(m) >= .5 * len(x) and frozenset((a, b)) not in settled:
            bad.append(f'{a} and {b} look like the SAME EXAM PAPER: {len(m)} of the {len(x)} questions of the smaller one are in both ({", ".join("=".join(p) for p in m[:3])} …). '
                       f'Compare them in the PDFs, ask the user if unsure, then add ["{a}", "{b}"] to "same_paper" or "different_papers" in config.json')
    return paper, bad, copies

HY = re.compile(r'(?<=[A-Za-z])- (?=(?:<b>)?[a-z])')   # "non- inflammatory" -> "non-inflammatory"

def fix_text(s):
    return HY.sub('-', s.replace('</b> <b>', ' '))

def plain(s):
    """Visible text of an HTML fragment, lower-cased, whitespace collapsed."""
    return re.sub(r'\s+', ' ', html.unescape(re.sub('<.*?>', ' ', s))).strip().lower()

def squash(s):
    """Text with all markup, punctuation and whitespace removed — for exact-copy comparisons."""
    return re.sub(r'\W+', '', html.unescape(re.sub('<.*?>', ' ', s))).lower()

# ---- is a repeat version's bullet really already in the row? (build.py decides, verify.py checks)
_NUMS = re.compile(r'\d+(?:[.,]\d+)*')
_SENSE = re.compile(r"\b(?:not|no|non|nor|never|cannot|without|except|high|higher|low|lower|increase[sd]?|decrease[sd]?|positive|negative|more|less|most|least|before|after)\b|n['’]t\b")
def signs(t):
    """the numbers and the words that turn a statement around: near-copies that differ in these say different things"""
    return sorted(_NUMS.findall(t)), sorted(_SENSE.findall(t))
def has_fact(f, text):
    """f stands in text as a whole term: "5 min" is not in "15 min", nor "contraindicated" in "not contraindicated" """
    return re.search(r'(?<![\w.])(?<!\bnot )(?<!\bnon-)' + re.escape(f) + r'(?![\w]|[.,]\d)', text) is not None

def table_text(b):
    return ' '.join(' '.join(r) for r in b['rows'])

STOP = {'what','which','following','among','these','those','this','that','with','from','most','likely','does','will','have','there','their','your','about','into','were','been'}
def norm(s): return re.sub(r'\W+', ' ', s.lower()).strip()
SMALL = set('a an the of in is to for her his he she him was are be and or on at by it its as has had who you i so do did'.split())
def diff_words(a, b):
    """Content words in one stem but not the other, ignoring a patient's name at the start of a vignette
    ("Rosa, an 85-year-old…"), numbers and filler. Eponyms later in the stem (Tinel, Phalen) still count, and so do
    short terms (IgM / IgA, HSV / VZV, hepatitis A / B)."""
    def toks(s):
        out, vignette = set(), _AGE.search(s.lower())
        for n, w in enumerate(re.findall(r"[A-Za-z][A-Za-z'-]*", s)):
            if vignette and n < 2 and w[0].isupper() and not w.isupper(): continue
            w = w.lower()
            if w not in STOP and w not in SMALL: out.add(w)
        return out
    return toks(a) ^ toks(b)
_AGE = re.compile(r'\b\d+\s*-?\s*(?:years?|yrs?|months?|mos?|weeks?|days?|y)[\s/-]*(?:old|o)\b|\b\d+\s*/?\s*[fm]\b')
def exact_repeat(A, B):
    """Safe to group without reading: different sets, no figures, the same choices, the same key, and stems
    that differ only in names, ages or filler words (never in a "not" or another number). Everything else is left for a human-quality read."""
    if A['set'] == B['set'] or A.get('images') or B.get('images'): return False
    if sorted(map(norm, A['ch'])) != sorted(map(norm, B['ch'])) or norm(A['anstext']) != norm(B['anstext']): return False
    if [c.lower() for c in A['ch']] == ['true', 'false'] and norm(A['stem']) != norm(B['stem']): return False      # every statement has these choices
    if SequenceMatcher(None, norm(A['stem']), norm(B['stem'])).ratio() < 0.88: return False
    if signs(_AGE.sub('', A['stem'].lower())) != signs(_AGE.sub('', B['stem'].lower())): return False
    return not diff_words(A['stem'], B['stem'])

# ---- rationale structure (★ → rationale → why not the others → takeaway)
def is_typed(cfg):
    return cfg.get('typed_three_column', 'sections' not in cfg and 'list_sources' not in cfg)

QC_CHOICE = re.compile(r'^(If )?(1\s*[><=≥≤]\s*2|2\s*[><=≥≤]\s*1|A\s*[><=]\s*B|B\s*[><=]\s*A|Not related|No relationship|Relationship cannot be determined|1\) (is|and)\b.*|They cannot be compared|Cannot be determined)\.?$', re.I)
def qtype(it):
    """mcq | tf | qc (quantitative comparison) | var (variation) | match | nochoice.
    A typed samplex marks none of them, so they are read off the item: every choice a comparison ("1 > 2") → qc;
    a "MATCHING TYPE" / "Match …" instruction → match."""
    if it.get('qtype'): return it['qtype']
    if not it['ch']: return 'nochoice'
    if it['ch'] == ['True', 'False']: return 'tf'
    if all(QC_CHOICE.match(c.strip()) for c in it['ch']): return 'qc'
    if re.match(r'\s*(?:<b>)?\s*(MATCHING TYPE|Match\b)', (it.get('case') or '') + ' ' + it['stem'], re.I): return 'match'
    return 'mcq'

WHY_RX = re.compile(r'(?i)why not|other (?:choices|options)|(?:is|are) (?:incorrect|wrong) because|distractor')
def explains_choices(it):
    """True when the samplex's own rationale already deals with the wrong choices: a "why not the
    others" block, or most wrong letters addressed one by one ("B. Incorrect – …", "C is wrong …")."""
    if any(b['k'] == 'why' for b in it['blocks']): return True
    text = [plain(b.get('t', '')) for b in it['blocks'] if b.get('t')]
    if any(WHY_RX.search(t) for t in text): return True
    wrong = {L for n, L in enumerate('ABCDE'[:len(it['ch'])]) if L != it['ans']}
    hit = set()
    for t in text:
        m = re.match(r'^\(?(?:choice |option |letter )?([a-e])\s*[.):–-]|^\(?([a-e])\)?\s+(?:is|are)\s+(?:incorrect|wrong|correct|true|false)', t)
        if m: hit.add((m.group(1) or m.group(2)).upper())
    return len(wrong) > 0 and len(hit & wrong) >= max(1, len(wrong) - 1)

def load_structure(cfg, notes):
    """stars {uid: one-line reason}, why_not {uid: {letter: text}} and takeaways {uid: text}: notes.json
    plus any <work>/structure_*.json (one per topic, saved as they are written)."""
    import glob
    star, why, take = dict(notes.get('stars', {})), {k: dict(v) for k, v in notes.get('why_not', {}).items()}, dict(notes.get('takeaways', {}))
    fs = sorted(glob.glob(os.path.join(cfg['work_dir'], 'structure_*.json')), key=lambda f: (not f.endswith('structure_auto.json'), f))
    for f in fs:        # structure_auto.json (structure_auto.py) first: anything written by hand wins, letter by letter
        d = json.load(open(f))
        star.update(d.get('stars', {})); take.update(d.get('takeaways', {}))
        for uid, letters in d.get('why_not', {}).items(): why.setdefault(uid, {}).update(letters)
    return star, why, take

def missing_why(it, why):
    """Wrong choices of a multiple-choice/matching item that nothing explains yet."""
    if qtype(it) not in ('mcq', 'match') or len(it['ch']) < 3: return []
    wrong = {L for L in 'ABCDE'[:len(it['ch'])] if L != it['ans']}
    if 'why_letters' in it: covered = set(it['why_letters'])       # normalized by pool.py
    elif explains_choices(it): return []
    else: covered = set()
    done = {L for k in why.get(it['id'], {}) for L in k.split(',')}      # a key may name a group: "B,D"
    return sorted(wrong - covered - done)

def structure_needs(cfg, it, star, why, take):
    """What a unit's canonical still needs for the full layout (config "complete_structure"):
    true (default for mixed sources) = ★ reason, why-not and takeaway; "why" (default for a typed samplex, whose
    ★ line and takeaway stand) = only wrong choices nothing explains; false = nothing."""
    mode = cfg.get('complete_structure', 'why' if is_typed(cfg) else True)
    if not mode: return []
    if mode == 'why':     # typed samplex: its own ★ line and takeaway stand; only unexplained wrong choices need writing
        return ['why_not'] if missing_why(it, why) else []
    need = []
    if it['blocks'] and not any(b['k'] == 'star' for b in it['blocks']) and it['id'] not in star: need.append('star')   # no blocks: the ✎ rationale is the ★ reason
    if missing_why(it, why): need.append('why_not')
    if not it.get('pearl') and it['id'] not in take: need.append('takeaway')
    return need

# ---- "Why not the others" per choice (for the site data file; the PDF keeps printing the samplex's paragraph)
_WHY_HEAD = re.compile(r'^\s*(<b>)?\s*Why not the others\s*:?\s*(</b>)?\s*:?\s*', re.I)
_GRP = r'[A-E](?:\s*(?:</b>)?\s*(?:,|and|&|/|or)\s*(?:<b>)?\s*[A-E])*'
_LET = re.compile(r'(?:(?<=^)|(?<=[.;)!?]\s)|(?<=[.;)!?]</b>\s)|(?<=\.\s\s)|(?<=\band\s)|(?<=\bor\s)|(?<=,\s)|(?<=&amp;\s)|(?<=\(=\s))(<b>)?\s*(' + _GRP + r')\s*(</b>)?(?:\s*[.:)]|\s*(?=[–—-]\s)|\s+(?=\())\s*(</b>)?\s*')

def vis(s):
    """Visible text of an HTML fragment, case kept."""
    return re.sub(r'\s+', ' ', html.unescape(re.sub('<.*?>', ' ', s))).strip()

def balance_b(h):
    """drop stray </b>, close an open <b> (a split can cut a bold run)"""
    out, depth = [], 0
    for part in re.split(r'(</?b>)', h):
        if part == '<b>': depth += 1; out.append(part)
        elif part == '</b>':
            if depth: depth -= 1; out.append(part)
        else: out.append(part)
    h = ''.join(out) + '</b>' * depth
    return re.sub(r'<b>\s*</b>', '', h).strip()

def _same_text(a, b):
    from difflib import SequenceMatcher
    na, nb = re.sub(r'[^a-z0-9]', '', a.lower()), re.sub(r'[^a-z0-9]', '', b.lower())
    return bool(na) and (na == nb or SequenceMatcher(None, na, nb).ratio() >= .85)

def split_why(h, choices, ans=None):
    """Split a samplex "Why not the others" paragraph into its per-choice parts.
    Returns [{"letters": ["C", "D"], "html": "reason", "echo": "choice text the samplex repeated, or ''",
    "paren": True when written "A (choice) reason"}]
    or None when the paragraph cannot be split safely (the site then gets the paragraph as it is).
    Handles "A: reason. C, D: reason.", "A. Choice — reason.", "A (choice) reason" and named choices
    ("Spironolactone: reason."). An echo is only removed when it is the choice's own text; a different
    name (the samplex discussing another organism) stays in the reason, so no fact is lost."""
    body = _WHY_HEAD.sub(lambda m: '<b>' if m.group(1) and not m.group(2) else '', h, count=1).strip()
    body = re.sub(r'<b>\s*(' + _GRP + r')\s*([.:)])?\s*</b>', lambda m: m.group(1) + (m.group(2) or ''), body)   # "<b>C.</b>" → "C."
    body = re.sub(r'^<b>\s*(' + _GRP + r')(?=\s*[–—-]\s)', r'\1<b>', body)   # "<b>A, B, C</b> — …" after the header
    body = balance_b(body)
    allowed = 'ABCDE'[:len(choices)]
    cands = []
    for m in _LET.finditer(body):
        ls = re.findall(r'[A-E]', re.sub(r'</?b>', '', m.group(2)))
        if not ls or any(L not in allowed for L in ls): continue
        cands.append((m.start(), m.end(), ls))
    picked, used = [], set()
    def starts_choice(c):        # "D. nasal" right after the letter: the choice's own text follows
        first = re.sub(r'\W', '', vis(choices['ABCDE'.index(c[2][0])]).split(' ')[0].lower())
        nxt = re.sub(r'\W', '', vis(body[c[1]:c[1] + 60]).split(' ')[0].lower()) if vis(body[c[1]:c[1] + 60]) else ''
        return bool(first) and nxt.startswith(first[:5])
    for c in cands:
        if set(c[2]) & used: continue
        if picked and c[2][0] < max(used) and not starts_choice(c): continue
        if picked and not vis(body[picked[-1][1]:c[0]]).strip(): continue      # "D. E. coli": the E has no text before it
        picked.append(c); used |= set(c[2])
    if not picked or vis(body[:picked[0][0]]).strip(): return _split_by_name(body, choices, ans)
    raw = [(ls, balance_b(body[e: picked[k + 1][0] if k + 1 < len(picked) else len(body)])) for k, (s, e, ls) in enumerate(picked)]
    out, pend_l, pend_e, pend_p = [], [], [], False
    for ls, seg in raw:
        t = vis(seg)
        if not t: return None
        m_and = re.match(r'^(.*?)\s*(?:,|\band\b|\bor\b|&amp;|&)\s*$', seg, re.S)
        if m_and and len(ls) == 1 and len(vis(m_and.group(1))) <= 80:   # "B. Chloroform and C. carbon tetrachloride — shared reason"
            pend_l += ls; pend_e.append(vis(m_and.group(1))); pend_p |= t.startswith('('); continue
        for mm in re.finditer(r'(?:^|\s)([' + allowed + r'])\.\s+(\S+)', t):       # a letter it could not place
            first = re.sub(r'\W', '', vis(choices['ABCDE'.index(mm.group(1))]).split(' ')[0].lower())
            if first and re.sub(r'\W', '', mm.group(2).lower()).startswith(first[:5]): return None
        echo = ''
        mp = re.match(r'^\(([^()]{1,120})\)\s*(.*)$', seg, re.S)            # "A (choice) is …"
        mh = re.match(r'^(.{1,160}?)\s*(?:\s[–—-]\s|:\s)(.*)$', seg, re.S)  # "A. Choice — reason" / "A. Choice: reason"
        if len(ls) == 1 and mp and _same_text(vis(mp.group(1)), vis(choices['ABCDE'.index(ls[0])])):
            echo, seg = mp.group(1), mp.group(2)
        elif len(ls) == 1 and mh and _same_text(vis(mh.group(1)), vis(choices['ABCDE'.index(ls[0])])):
            echo, seg = mh.group(1), mh.group(2)
        elif len(ls) == 1 and pend_l and mh:                               # last of an "X and Y —" group: its echo is the head
            echo, seg = mh.group(1), mh.group(2)
        paren = bool(mp) if not pend_l else pend_p
        if pend_p and not (mp and echo == mp.group(1)): return None            # "A (…) and B (…) are": only when both name their choice
        echos = pend_e + [vis(echo)]
        letters = pend_l + ls
        if pend_l and not all(_same_text(e, vis(choices['ABCDE'.index(L)])) for e, L in zip(echos, letters)):
            # the samplex named the group its own way ("Ozone and SO2"): keep its words, drop nothing
            if pend_p: return None
            seg = ' and '.join(echos[:-1]) + (' and ' if len(echos) > 1 else '') + echos[-1] + ' — ' + seg; echos = []
        out.append({'letters': letters, 'html': balance_b(re.sub(r'^\s*[–—-]\s+', '', seg)), 'echo': ' · '.join(x for x in echos if x), 'was_paren': paren})
        pend_l, pend_e, pend_p = [], [], False
    if pend_l: return None
    for o in out:                # "A (choice) is …": the reason reads straight on from the choice
        o['paren'] = o.pop('was_paren')
    if ans and any(ans in o['letters'] for o in out): return None              # the key "explained" as wrong: not a why-not list
    return out

def _split_by_name(body, choices, ans):
    """ "Spironolactone: reason. HCTZ: reason." — wrong choices named instead of lettered."""
    from difflib import SequenceMatcher
    heads = [(m.start(), m.end(), vis(m.group(1)).strip()) for m in
             re.finditer(r'(?:(?<=^)|(?<=[.;!?]\s))((?:<b>)?[^.:;<]{2,60}?(?:</b>)?)\s*(?::|\s[–—-])\s+', body)]
    out, used = [], set()
    for k, (s, e, head) in enumerate(heads):
        best, L = 0, None
        for i, ch in enumerate(choices):
            c = vis(ch).lower().strip(' .'); h = head.lower()
            r = SequenceMatcher(None, h, c).ratio()
            if h in c or c in h or c.split(' ')[0] == h.split(' ')[0] and len(h.split(' ')[0]) > 3: r = max(r, .8)
            if r > best: best, L = r, 'ABCDE'[i]
        if best < .6 or L in used or L == ans: return None
        used.add(L)
        seg = balance_b(body[e: heads[k + 1][0] if k + 1 < len(heads) else len(body)])
        if _same_text(head, vis(choices['ABCDE'.index(L)])): out.append({'letters': [L], 'html': seg, 'echo': head})
        else: out.append({'letters': [L], 'html': f'{head}: {seg}', 'echo': ''})
    if not out or heads[0][0] != 0: return None
    return out
