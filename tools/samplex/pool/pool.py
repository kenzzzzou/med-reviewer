"""Turn the raw_<sec>.json files from extract_tables.py / extract_lists.py into <work>/items.json:
assign exam sets, merge a paper's re-listing, classify topics, apply hand fixes, clean text.

    python3 pool.py config.json

Config:
  sections / list_sources: each has "set" (the exam-set key it belongs to). Optional:
    "set_by_heading": [[regex, set_key], ...]  — one PDF section holding two exams (e.g. "CLUSTER EXAM 4"
        heading mid-file). Sticky: once a heading matches, later items go to that set until another matches.
    "relisted": true — the same paper printed twice in the section (e.g. once grouped by lecture with
        rationales, once in exam order). The longest run numbered from 1 is kept as the paper; each of its
        items takes the rationale/key of the matching re-listed copy when its own is missing.
  topic_heading_rules: [[regex, topic], ...]  tried against the item's section heading first.
  topic_ranges:        {"SETKEY": [[from_n, to_n, topic], ...]}  next: for papers printed in lecture
                       order with no headings or citations (department finals keys), give the item ranges.
  topic_ref_rules:     [[regex, topic], ...]  then against its dropped trans/book citations (majority wins).
  topic_keywords:      {"topic": regex}       then keyword counts in stem + choices + answer.
  set_topics:          {set_key: [topics]}    topics allowed for a set (e.g. a cluster exam covering two lectures).
  Topic 0 = out of scope (dropped). Topic -1 = could not classify (listed; fix with an override).
  choice_junk: [strings] — cut a choice at any of these (footer text, the next row leaking in).
Hand fixes in <work> (all optional; keys are "SETKEY-n", except claude_keys which use item ids):
  topic_overrides.json {"25LE3b-29": 0}       — after reading pool_review.txt
  key_fixes.json       {"27CE3-4": "A"}       — no key letter printed; key read from the item's own rationale
                                                (flagged "key_from_rationale" and shown as such in the bank)
  patch_items.json     [ {raw item with "set" and "n"} ] — replaces or adds an item the extractor got wrong
  claude_keys.json     {"28S2-5": "D"}        — keys written for the bank (source had none). Always flagged ⚠.
Writes <work>/items.json (in-scope items) and <work>/pool_review.txt: every item NOT classified by its
heading, with topic and how it was decided — read it all and add overrides.
"""
import json, re, os, collections, html
import corrections
from difflib import SequenceMatcher
from common import load_config, wpath, load_json, dump_json, same_question

cfg = load_config()
W = cfg['work_dir']
TAG = {s['key']: s['tag'] for s in cfg['sets']}
def raw(sec): return load_json(wpath(cfg, f'raw_{sec}.json'), [])
def sim(a, b): return SequenceMatcher(None, a.lower()[:150], b.lower()[:150]).ratio()

pool, relisted = [], []
for src in cfg.get('sections', []) + cfg.get('list_sources', []):
    d = raw(src['sec'])
    if src.get('relisted'):
        runs, cur = [], []
        for it in d:
            if it['n'] == 1 and cur: runs.append(cur); cur = []
            cur.append(it)
        runs.append(cur)
        full = max(runs, key=len); other = [it for r in runs if r is not full for it in r]
        for g in other:      # a copy the paper itself does not hold is a question of its own: never dropped silently
            relisted.append(dict(g, set=src.get('set'), pdf=src['pdf'], fate='relisted' if any(same_question(g['stem'], it['stem']) for it in full) else 're-listed but not in the paper'))
        merged = []
        for it in full:
            it = dict(it, heading='')
            sc = [(sim(it['stem'], g['stem']), j) for j, g in enumerate(other)]
            if sc and max(sc)[0] > 0.85:
                g = other[max(sc)[1]]
                if len(g['blocks']) > len(it['blocks']): it['blocks'], it['refs'] = g['blocks'], g['refs']
                if not it['ans'] and g['ans']: it['ans'], it['anstext'] = g['ans'], g['anstext']
                if g['ans'] and it['ans'] and g['ans'] != it['ans']: print(f"KEY CHECK {src['sec']}-{it['n']}: paper {it['ans']}, re-listing {g['ans']}")
                it['heading'] = g['heading']
            merged.append(it)
        d = merged
    cur_set = src.get('set') or src['set_runs'][0]
    run, prev = 0, None
    for it in d:
        if src.get('set_runs'):   # one set per numbering run: a new paper starts whenever the number drops
            if prev is not None and it['n'] <= prev: run += 1
            prev = it['n']; cur_set = src['set_runs'][min(run, len(src['set_runs']) - 1)]
        for rx, key in src.get('set_by_heading', []):
            if re.search(rx, it.get('heading', '')): cur_set = key
        pool.append(dict(it, set=cur_set, pdf=src['pdf']))

for p in load_json(wpath(cfg, 'patch_items.json'), []):
    pool = [it for it in pool if not (it['set'] == p['set'] and it['n'] == p['n'])] + [dict(p, blocks=p.get('blocks', []), refs=p.get('refs', []), images=p.get('images', []), heading=p.get('heading', ''))]
kf = load_json(wpath(cfg, 'key_fixes.json'), {})
for it in pool:
    k = f"{it['set']}-{it['n']}"
    if k in kf:
        it['ans'] = kf[k]; it['anstext'] = it['ch']['ABCDE'.index(kf[k])]; it['key_from_rationale'] = True

HEAD = [(re.compile(r, re.I), t) for r, t in cfg.get('topic_heading_rules', [])]
REF = [(re.compile(r, re.I), t) for r, t in cfg.get('topic_ref_rules', [])]
KW = {int(t): re.compile(r, re.I) for t, r in cfg.get('topic_keywords', {}).items()}
ALLOW = {k: set(v) for k, v in cfg.get('set_topics', {}).items()}
RANGES = cfg.get('topic_ranges', {})
def topic(it):
    ok = ALLOW.get(it['set'])
    for rx, t in HEAD:
        if rx.search(it.get('heading', '')) and (ok is None or t in ok or t == 0): return t, 'heading'
    for lo, hi, t in RANGES.get(it['set'], []):
        if lo <= it['n'] <= hi: return t, 'range'
    hits = collections.Counter()
    refs = ' '.join(it.get('refs', []))
    for rx, t in REF: hits[t] += len(rx.findall(refs))
    text = ' '.join([it['stem']] + it['ch'] + [it['anstext']])
    kw = collections.Counter({t: len(rx.findall(text)) for t, rx in KW.items()})
    if ok is not None:
        for c in (hits, kw):
            for t in list(c):
                if t not in ok: del c[t]
    hits, kw = +hits, +kw
    it['_kw'] = kw.most_common(1)[0][0] if kw else None
    if hits: return hits.most_common(1)[0][0], 'ref' + ('' if it['_kw'] in (None, hits.most_common(1)[0][0]) else f' (keywords say {it["_kw"]})')
    if kw: return kw.most_common(1)[0][0], 'keyword'
    return -1, 'none'
over = load_json(wpath(cfg, 'topic_overrides.json'), {})
for it in pool:
    it['topic'], it['how'] = topic(it)
    k = f"{it['set']}-{it['n']}"
    if k in over: it['topic'], it['how'] = over[k], 'override'

# ---- item groups: True/False, quantitative-comparison, variation and matching items have no printed
# choices; give them the choices their instruction defines, and attach the shared instruction + table.
TYPES = cfg.get('choice_types', {
    'tf': ['True', 'False'],
    'qc': ['1 > 2', '1 < 2', '1 = 2'],
    'var': ['An increase in 1 is followed by an increase in 2', 'An increase in 1 is followed by a decrease in 2',
            'An increase in 1 does not change 2']})
CASE_TEXT = cfg.get('case_texts', {})
def first_table(it):
    for b in it.get('blocks', []):
        if b['k'] == 'table': return b['rows']
    c = it.get('case') or {}
    return (c.get('tables') or [None])[0]
BYKEY = {f"{it['set']}-{it['n']}": it for it in pool}
for g in cfg.get('item_groups', []):
    lo, hi = g['range']
    for n in range(lo, hi + 1):
        it = BYKEY.get(f"{g['set']}-{n}")
        if not it: continue
        if g.get('type'): it['qtype'] = g['type']
        if g.get('type') and (not it['ch'] or g.get('force')):
            it['ch'] = list(g['choices']) if g['type'] == 'match' else list(TYPES[g['type']])
            if not it['ans']:   # key printed as text ("True" / "False") rather than a letter
                for j, ch in enumerate(it['ch']):
                    if (it.get('a_raw') or it.get('at_raw') or '').strip().lower() == ch.lower(): it['ans'] = 'ABCDE'[j]
            i = 'ABCDE'.find(it['ans'])
            it['anstext'] = it['ch'][i] if 0 <= i < len(it['ch']) else ''
        c = dict(it.get('case') or {'text': '', 'tables': [], 'images': []})
        if 'case' in g: c['text'] = CASE_TEXT.get(g['case'], g['case'])
        if g.get('table'): c['tables'] = [g['table']]
        elif g.get('table_from'):
            t = first_table(BYKEY[g['table_from']])
            assert t, f"no table in {g['table_from']}"
            c['tables'] = [t]
        if g.get('image_from'):   # the shared table is a picture inside the first item's question cell
            src = BYKEY[g['image_from']]
            if src.get('images'): c['images'] = list(src['images'])
        it['case'] = c
for g in cfg.get('item_groups', []):
    if g.get('image_from'): BYKEY[g['image_from']]['images'] = []
TF_AUTO = re.compile(r'^\s*(true or false|shade a if|write a if)', re.I)
for it in pool:
    c = it.get('case') or {}
    if not it['ch'] and (TF_AUTO.match(it['stem']) or re.search(r'true or false|statement is true', c.get('text', ''), re.I)):
        it['ch'] = list(TYPES['tf']); i = 'AB'.find(it['ans']); it['anstext'] = it['ch'][i] if 0 <= i < 2 else ''
    opts = re.split(r'\s(?=[A-H]\.\s)', c.get('text', ''))[1:]      # a matching set: its options are printed once, in the instruction
    if not it['ch'] and len(opts) > 1 and [o[0] for o in opts] == list('ABCDEFGH'[:len(opts)]):
        it['ch'] = [o[2:].strip() for o in opts]; i = 'ABCDEFGH'.find(it['ans'] or '?'); it['anstext'] = it['ch'][i] if 0 <= i < len(opts) else ''
BSTRIP = [re.compile(r) for r in cfg.get('block_strip', [])]
STEM_STRIP = [re.compile(r, re.I) for r in cfg.get('stem_strip', [])]
FIXES = cfg.get('text_fixes', [])
def tfix(t):
    for a, b in FIXES: t = t.replace(a, b)
    return t
def case_html(c):
    if not c or not (c.get('text') or c.get('tables')): return ''
    h = html.escape(tfix(c.get('text', '')), quote=False)
    for t in c.get('tables', []):
        nc = max(len(r) for r in t)
        h += '<table class="rt">' + ''.join('<tr>' + ''.join(f'<{"th" if k == 0 else "td"}>{html.escape(tfix(x), quote=False)}</{"th" if k == 0 else "td"}>' for x in r + [''] * (nc - len(r))) + '</tr>' for k, r in enumerate(t)) + '</table>'
    h += ''.join(f'<img src="file://{os.path.abspath(f)}">' for f in c.get('images', []))
    return h

# ---- put each trans team's rationale into the compiled-samplex layout, WITHOUT rewording it:
#   "A. Correct – reason" (the keyed letter)  -> the ★ line: "★ Answer. reason"
#   "B. Incorrect – reason" (other letters)   -> one "Why not the others: B (choice) reason …" paragraph
#   other text lines                          -> bullets;  bare labels ("Rationalization:") dropped
#   tables and pictures                       -> after the why-not, as in the compiled samplex
CHOICE_LINE = re.compile(r'^\(?([A-E])\)?\s*[.):]?\s*(?:is\s+)?(?:the\s+)?(correct|incorrect|wrong|false|true|right)'
                         r'(?:\s+(?:answer|match|option|choice))?\b\s*[:–—-]?\s*', re.I)
ANSWER_LINE = re.compile(r'^(?:(?:the\s+)?(?:correct\s+)?answer\s*(?:is)?|matched with)\s*[:–-]?\s*\(?([A-E])\)?\b[.)]?\s*', re.I)
NEGATIVE_STEM = re.compile(r'\b(?:EXCEPT|NOT|LEAST|FALSE|INCORRECT|UNTRUE)\b|\bexcept\b|\bnot true\b|\bfalse\b')
LABEL_ONLY = re.compile(r'^(?:ratio|rationale|rationalization|explanation|high[- ]yield explanation|discussion|answer)\s*:?\s*$', re.I)
LABEL_PREFIX = re.compile(r'^(?:rationale|rationalization|explanation|high[- ]yield explanation|discussion)\s*:\s*', re.I)
def vis(h): return html.unescape(re.sub(r'<.*?>', '', h))
def cut_visible(h, n):
    """Drop the first n visible characters of an HTML fragment (and any tags among them), keeping <b> balanced."""
    out, k = [], 0
    for tok in re.split(r'(<[^>]+>|&#?\w+;)', h):
        if not tok: continue
        if k >= n: out.append(tok); continue
        if tok.startswith('<'): continue
        if tok.startswith('&') and tok.endswith(';'): k += 1; continue
        take = min(len(tok), n - k); k += take
        if take < len(tok): out.append(tok[take:])
    r = ''.join(out).lstrip(' –—-:')
    o, c = r.count('<b>'), r.count('</b>')
    return ('<b>' * (c - o) + r if c > o else r + '</b>' * (o - c)).strip()
def normalize(blocks, ch, ans, anstext, iid, stem, n):
    # a shared rationale cell ("Number 9 … Number 10 …"): keep only this item's part
    marks = [(k, int(re.match(r'^(?:number|no\.?|item)\s*(\d{1,3})\s*:?$', vis(b.get('t', '')).strip(), re.I).group(1)))
             for k, b in enumerate(blocks) if b.get('t') and re.match(r'^(?:number|no\.?|item)\s*(\d{1,3})\s*:?$', vis(b['t']).strip(), re.I)]
    if marks:
        mine = [k for k, m in marks if m == n]
        start = mine[0] + 1 if mine else 0
        end = next((k for k, m in marks if k >= start and m != n), len(blocks))
        blocks = [b for k, b in enumerate(blocks) if start <= k < end or b['k'] in ('table', 'diag')]
    neg = bool(NEGATIVE_STEM.search(stem))   # "Which is FALSE / all EXCEPT": the true statements are the wrong choices
    star, why, text, media, last = None, {}, [], [], None
    for b in blocks:
        if b['k'] in ('table', 'diag'): media.append(b); last = None; continue
        if b['k'] not in ('para', 'bul'): text.append(b); last = None; continue
        v = vis(b['t']).strip()
        if LABEL_ONLY.match(v) or re.fullmatch(r'\d{1,3}', v): continue   # bare labels and stray page numbers
        if last and re.match(r'^[a-z(]', v):   # a line broken across a page: continues the previous one
            if last == 'star': star += ' ' + b['t']
            elif last[0] == 'why': why[last[1]] += ' ' + b['t']
            else: text[-1]['t'] += ' ' + b['t']
            continue
        m = CHOICE_LINE.match(v)
        if m and ch and 'ABCDE'.index(m.group(1).upper()) < len(ch):
            L, good = m.group(1).upper(), m.group(2).lower() in ('correct', 'true', 'right')
            rest = cut_visible(b['t'], m.end())
            if neg and m.group(2).lower() in ('true', 'false'): good = not good   # "C is false" = the answer to a FALSE stem
            if good and L == ans and star is None: star = rest; last = 'star'; continue
            if not good and L != ans: why[L] = (why.get(L, '') + ' ' + rest).strip(); last = ('why', L); continue
            if neg and L != ans: why[L] = (why.get(L, '') + ' ' + rest).strip(); last = ('why', L); continue
            if good and L != ans: warn.append(f'{iid}: its rationale calls {L} correct but the key is {ans} — check the key')
        m = re.match(r'^\(?([A-E])\)?[.)]\s+', v)   # "B. <the choice, repeated> Rationalization: …"
        if m and ch and 'ABCDE'.index(m.group(1)) < len(ch):
            L, chv = m.group(1), ch['ABCDE'.index(m.group(1))]
            body = v[m.end():]
            if len(chv) >= 3 and body.lower().startswith(chv.lower()[:40]):
                rest = cut_visible(b['t'], m.end() + len(chv))
                pre = LABEL_PREFIX.match(vis(rest).strip())
                rest = cut_visible(rest, len(vis(rest)) - len(vis(rest).lstrip()) + pre.end()) if pre else rest
                if L == ans and star is None: star = rest; last = 'star'; continue
                if L != ans and vis(rest).strip(): why[L] = (why.get(L, '') + ' ' + rest).strip(); last = ('why', L); continue
        m = ANSWER_LINE.match(v)
        if m and m.group(1).upper() == ans:
            rest = cut_visible(b['t'], m.end())
            if not vis(rest).strip() or SequenceMatcher(None, vis(rest).lower().strip(' .'), anstext.lower().strip(' .')).ratio() > 0.8: continue
        pre = LABEL_PREFIX.match(v)
        t = cut_visible(b['t'], pre.end()) if pre else b['t']
        text.append({'k': 'bul', 't': t, 'lvl': b.get('lvl', 0) if b['k'] == 'bul' else 0}); last = 'text'
    out = []
    if star is not None:
        out.append({'k': 'star', 't': f'<b>{html.escape(anstext.rstrip("."), quote=False)}.</b> {star}'.strip()})   # "★ Gout. reason"
    out += text
    if why:
        lab = lambda L: f'<b>{L} ({html.escape(ch["ABCDE".index(L)].rstrip("."), quote=False)})</b>' if len(ch["ABCDE".index(L)]) <= 45 else f'<b>{L}</b>'
        end = lambda t: t if re.search(r'[.!?;:)]\s*(?:</b>)?\s*$', t) else t + '.'   # trans lines often lack the final period
        out.append({'k': 'why', 't': '<b>Why not the others:</b> ' + ' '.join(f'{lab(L)} {end(why[L])}' for L in sorted(why)), 'letters': sorted(why)})
    return out + media, sorted(why)
NORMALIZE = cfg.get('normalize_rationale', True)

HY = re.compile(r'(?<=[A-Za-z])- (?=(?!or\b|and\b|to\b)(?:<b>)?[a-z])')   # "non- inflammatory" -> joined; "naso- or oro-" kept
def fx(t): return HY.sub('-', re.sub(r'\s+', ' ', tfix(t))).strip()
JUNK = cfg.get('choice_junk', [])
ck = load_json(wpath(cfg, 'claude_keys.json'), {})
items, review, warn = [], [], []
for it in sorted(pool, key=lambda it: ([s['key'] for s in cfg['sets']].index(it['set']), it['n'])):
    iid = f"{TAG[it['set']]}-{it['n']}"
    if it['how'] not in ('heading', 'range'):
        review.append((0 if it['how'] in ('none', 'keyword') else 1 if 'keywords say' in it['how'] else 3 if it['how'] == 'override' else 2,
                       f"{iid}|{it['topic']}|{it['how']}| {it['stem'][:110]} => {it['anstext'][:40]}"))
    if it['topic'] <= 0: continue
    ch = []
    for c in it['ch']:
        for j in JUNK:
            if j in c: c = c[:c.index(j)]
        ch.append(fx(c))
    ans, flags = it['ans'], []
    if it.get('key_from_rationale'): flags.append('key_from_rationale')
    if iid in ck: ans = ck[iid]; flags.append('claude_key')
    anstext = ch['ABCDE'.index(ans)] if ans and ch and 'ABCDE'.index(ans) < len(ch) else fx(it['anstext'])
    if not ch: ans = ''
    printed = (it.get('a_raw') or '').strip()
    many = re.findall(r'\b[A-H]\b', printed)
    if len(many) > 1: warn.append(f'{iid}: the paper prints {len(many)} keys in this row ({" ".join(many)}), only {ans!r} was used: split it into its questions with patch_items.json')
    if len(ch) > 5 or len(ch) == 1 or (ch and not ans) or not (ans or anstext):
        warn.append(f'{iid}: {len(ch)} choices, key {ans!r}' + (f' — the paper prints {printed!r}: give the question its choices ("item_groups", type "match") or patch it' if printed and not ans else ''))
    blocks = []
    src_blocks = it['blocks']
    for k, b in enumerate(src_blocks):   # instruction for the NEXT range of items leaked into this rationale: cut it and what follows
        if any(re.search(rx, re.sub(r'<.*?>', '', b.get('t', ''))) for rx in cfg.get('block_cut', [])):
            src_blocks = src_blocks[:k]; break
    while src_blocks and src_blocks[-1]['k'] == 'table' and re.match(r'(?i)agents?$', (src_blocks[-1]['rows'][0] or [''])[0].strip()) \
            and not re.search(r'(?i)agent|table', it['stem']):   # the next T/F group's agents table, printed at the foot of this row
        src_blocks = src_blocks[:-1]
    for b in src_blocks:
        b = dict(b)
        if b['k'] == 'table': b['rows'] = [[html.escape(c, quote=False) for c in r] for r in b['rows']]
        elif 't' in b:
            for rx in BSTRIP: b['t'] = rx.sub('', b['t'])
            b['t'] = fx(b['t'])
            if not re.sub(r'<.*?>', '', b['t']).strip(): continue
        blocks.append(b)
    why_letters = None
    if NORMALIZE and blocks: blocks, why_letters = normalize(blocks, ch, ans, anstext, iid, it['stem'], it['n'])
    if ch == ['True', 'False'] and ans in ('A', 'B'): ans = 'TRUE' if ans == 'A' else 'FALSE'   # skill schema for T/F items
    stem = it['stem']
    for rx in STEM_STRIP: stem = rx.sub('', stem)
    items.append({'id': iid, 'set': it['set'], 'tag': TAG[it['set']], 'n': it['n'], 'stem': fx(stem), 'ch': ch, 'ans': ans,
                  'case': case_html(it.get('case')), 'qtype': it.get('qtype') or ('tf' if ch == ['True', 'False'] else 'mcq' if ch else 'nochoice'),
                  'anstext': anstext, 'topic': it['topic'], 'blocks': blocks, 'images': it.get('images', []), 'star': anstext,
                  'why': '', 'pearl': '', 'flags': flags, **({'why_letters': why_letters} if why_letters is not None else {}), 'refs': it.get('refs', []),
                  'pdf': it.get('pdf'), 'page': (it.get('pages') or [None])[0], 'section': it.get('heading', '')})
PAIRS = {s['sec'] for s in cfg.get('sections', []) if s.get('pair_rows')}      # there, one question with two answers is right
def line(i, fate): return {'id': f"{TAG.get(i['set'], '?')}-{i['n']}", 'pdf': os.path.basename(i.get('pdf') or 'patch_items.json'), 'page': (i.get('pages') or [None])[0], 'set': i['set'], 'n': i['n'], 'stem': i['stem'], 'fate': fate, 'key': (i.get('a_raw') or '').strip(), 'pair': i.get('sec') in PAIRS}
dump_json([line(i, 'pooled' if i['topic'] > 0 else 'out of scope' if i['topic'] == 0 else 'no topic') for i in pool] + [line(i, i['fate']) for i in relisted], wpath(cfg, 'read_log.json'))   # for receipt.py
ids = [i['id'] for i in items]
dup = sorted({x for x in ids if ids.count(x) > 1})
assert not dup, f'duplicate ids (two items with the same set and number): {dup} — split the section or patch'
corrections.apply(cfg, items)
dump_json(items, wpath(cfg, 'items.json'))
# least reliable first: no rule or keywords only, then citations that the keywords disagree with,
# then citations the keywords agree with, then your own overrides
HDR = {0: '# ---- classified by keywords only (or not at all): read every line', 1: '# ---- by trans citation, but the keywords point elsewhere: check these',
       2: '# ---- by trans citation, keywords agree: skim', 3: '# ---- your overrides'}
out, last = [], None
for g, line in sorted(review, key=lambda r: r[0]):
    if g != last: out.append(HDR[g]); last = g
    out.append(line)
review = [l for _, l in review]
open(wpath(cfg, 'pool_review.txt'), 'w').write('\n'.join(out) + '\n')
c = collections.Counter((it['set'], it['topic']) for it in pool)
for s in cfg['sets']:
    print(s['key'], {t: c[(s['key'], t)] for t in sorted({t for (_, t) in c}) if c[(s['key'], t)]})
print(f"{len(pool)} items read, {len(items)} in scope -> items.json; {sum(1 for it in pool if it['topic'] == -1)} unclassified; "
      f"{len(review)} lines in pool_review.txt to read")
for w in warn: print('CHECK', w)
