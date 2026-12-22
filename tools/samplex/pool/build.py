"""Build the pooled question bank: HTML -> Chrome PDF -> footer, bookmarks, compression.

    python3 build.py config.json

Needs <work>/items.json, <work>/units.json and <work>/notes.json:
  {"labels":  {uid: "short label for the cover's most-repeated list"},
   "notes":   {uid: "HTML note shown above the rationale; start with ⚠ for a key conflict"},
   "conflict_variants": [ids of repeat versions whose printed key is doubtful],
   "rationales": {uid: "HTML rationale, only for items the samplex did not rationalize"},
   "note_claude_key": "optional: note shown on a unit whose canonical key was written for the bank",
   "why_not":   {uid: {"B": "why B is wrong", ...}}   (✎, mixed sources: see structure_todo.py),
   "takeaways": {uid: "one high-yield line"}            (✎, mixed sources)}
   "stars": {uid: "one-line reason after the ★ answer"} (✎, mixed sources)
stars / why_not / takeaways may also live in <work>/structure_*.json (one file per topic), merged at build.
Every row has the layout of a compiled TGC samplex: ★ answer + one-line reason → the samplex's own
rationale (or a ✎ one) → "Why not the others: A (choice) …" → italic takeaway line. For mixed sources (config "complete_structure", default on unless the samplex is
a typed TGC paper) the build stops and names every unit still missing a why-not or a takeaway.
Items may carry "flags": "claude_key" (key written for the bank; always shown with ⚠) and
"key_from_rationale" (no key letter printed; key read from the item's own rationale). Items with no
choices (answer-key-only papers) show their answer as a ★ line and "see ★" in the ANS column.
Rationales from notes.json ("rationales") are printed as the ★ line's reason, marked ✎.
Writes <work>/bank.html, the PDF at config "out_pdf", and <work>/build_report.json
(page count, page fill, variant additions, every repeat-version bullet that was dropped
as redundant and why).
"""
import sys, re, html, json, collections, subprocess, io, os, glob, shutil
from difflib import SequenceMatcher
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from common import load_config, wpath, load_json, dump_json, plain, squash, table_text, load_structure, structure_needs, qtype, explains_choices, split_why, signs, has_fact, same_papers, trans_note

cfg = load_config()
HERE = os.path.dirname(os.path.abspath(__file__))
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
units = load_json(wpath(cfg, 'units.json'))
N_EXAMS = len(set(same_papers(cfg, items.values())[0].values()))      # one paper in two files is one exam
notes = load_json(wpath(cfg, 'notes.json'), {})
LABEL, NOTE = notes.get('labels', {}), notes.setdefault('notes', {})
TRANS = load_json(wpath(cfg, 'trans_check.json'), {})
CONFLICT = set(notes.get('conflict_variants', [])); RAT = notes.get('rationales', {})
TOPICS = {int(k): v for k, v in cfg['topics'].items()}
def tlabel(t):
    """the topic's number as printed: the user's lecture number (config topics[N].num, e.g. "10.1"), else 01, 02 …"""
    return str(TOPICS[t].get('num') or f'{t:02d}')
LABEL_TOPIC = {tlabel(t): t for t in TOPICS}
assert len(LABEL_TOPIC) == len(TOPICS), 'two topics have the same "num" in config.json'
ORDER = {s: i for i, s in enumerate(cfg['_set_order'])}
TOP_MIN = cfg.get('top_min', 4)
esc = html.escape
CK_NOTE = '⚠ The source has no answer key for this item; the key and rationale were written for this bank, not taken from a samplex. Check them against your trans.'

# ---------- build-time assertions
allm = [m for u in units for m in u['members']]
assert sorted(allm) == sorted(items), 'units.json does not cover every item exactly once — rerun units.py'
missing_lab = [u['uid'] for u in units if u['n'] >= TOP_MIN and u['uid'] not in LABEL]
assert not missing_lab, f'notes.json "labels" is missing cover labels for: {missing_lab}'
for k in NOTE: assert any(u['uid'] == k for u in units), f'notes.json note for {k}, which is not a unit uid'
no_rat = [u['uid'] for u in units if not items[u['uid']]['blocks'] and u['uid'] not in RAT]
assert not no_rat, f'units with no rationale (samplex had none and notes.json "rationales" has none): {no_rat}'
STAR, WHY, TAKE = load_structure(cfg, notes)
no_struct = [(u['uid'], n) for u in units for n in structure_needs(cfg, items[u['uid']], STAR, WHY, TAKE)]
assert not no_struct, (f'{len(no_struct)} parts of the rationale structure are missing (run structure_todo.py and write them to '
                       f'work/structure_NN.json): {no_struct[:30]}')
for k, d in WHY.items():
    c = items.get(k)
    assert c, f'why_not for {k}, which is not an item id'
    bad = [L for k in d for L in k.split(',') if L == c['ans'] or 'ABCDE'.find(L) < 0 or 'ABCDE'.find(L) >= len(c['ch'])]
    assert not bad, f'why_not for {k} explains {bad}: the key or a letter with no choice'

import site_export
# what the trans check and the site's corrections say goes into the same note box, ⚠ first (site_export reads the same dict)
for _u in units:
    _k, _c = _u['uid'], items[_u['uid']]
    _new = [x for x in (trans_note(TRANS.get(_k)), _c.get('corrected')) if x and x not in NOTE.get(_k, '')]
    if not _new: continue
    if _k in NOTE: _new.append(NOTE[_k])
    elif 'claude_key' in _c.get('flags', []): _new.append(notes.get('note_claude_key', CK_NOTE))
    NOTE[_k] = '<br>'.join(sorted(_new, key=lambda x: not x.startswith('⚠')))
SX = site_export.Exporter(cfg, items, notes, STAR, WHY, TAKE, RAT, TOPICS, tlabel, CK_NOTE)
ids = list(items)
SIM = cosine_similarity(TfidfVectorizer().fit_transform([items[k]['stem'] for k in ids])); IDX = {k: n for n, k in enumerate(ids)}
def img_tags(paths): return ''.join(f'<img src="file://{os.path.abspath(p)}">' for p in paths)
def table_html(b):
    nc = max(len(r) for r in b['rows']); rows = []
    for n, r in enumerate(b['rows']):
        cells = []
        for m, x in enumerate(r):
            span = nc - len(r) + 1 if m == len(r) - 1 and len(r) < nc else 1
            td = 'th' if n == 0 else 'td'
            cells.append(f'<{td}{f" colspan={span}" if span > 1 else ""}>{x}</{td}>')
        rows.append('<tr>' + ''.join(cells) + '</tr>')
    return '<table class="rt">' + ''.join(rows) + '</table>'

SEEN = {}                                   # (topic, squashed content) -> tag of the row that printed it
REPORT = {'dropped_bullets': [], 'not_shown': [], 'variant_added': collections.Counter(), 'same_as_refs': 0}

def render_blocks(c, u):
    out, ul = [], []
    def flush():
        if ul: out.append('<ul>' + ''.join(f'<li class="l{lv}">{x}</li>' for x, lv in ul) + '</ul>'); ul.clear()
    for b in c['blocks']:
        k = b['k']
        if k == 'bul': ul.append((b['t'], b.get('lvl', 0))); continue
        flush()
        if k == 'star':      # a bare samplex ★ line ("★ Codeine.") gets a written reason when one was written (✎)
            add = f' {STAR[u["uid"]]} <span class="mine">✎</span>' if u['uid'] in STAR and bare_star(b['t']) else ''
            out.append(f'<p class="star">★ {b["t"]}{add}</p>')
        elif k == 'why':   # the samplex's own why-not, plus any wrong choice it skipped (written, ✎)
            extra = ' '.join(f'{why_label(c, L)} {t}' for L, t in sorted(WHY.get(u['uid'], {}).items()))
            out.append(f'<p class="why">{b["t"]}' + (f' {extra} <span class="mine">✎</span>' if extra else '') + '</p>')
        elif k == 'para': out.append(f'<p>{b["t"]}</p>')
        elif k == 'table':
            key = (u['topic'], squash(table_text(b)))
            if key in SEEN:     # exact copy earlier in this topic
                head = ' · '.join(re.sub('<.*?>', '', x) for x in b['rows'][0])
                out.append(f'<p class="see">▦ Table <i>{esc(head)}</i> — same as under {SEEN[key]} above.</p>'); REPORT['same_as_refs'] += 1; continue
            SEEN[key] = c['id']; out.append(table_html(b))
        elif k == 'diag':
            key = (u['topic'], squash(b['text']))
            if key in SEEN:
                out.append(f'<p class="see">▣ Diagram — same as under {SEEN[key]} above.</p>'); REPORT['same_as_refs'] += 1; continue
            SEEN[key] = c['id']; out.append(f'<img class="diag" src="file://{os.path.abspath(b["f"])}">')
    flush()
    return ''.join(out)

def bare_star(t): return len(re.sub(r'<b>.*?</b>', '', t, count=1).strip(' .—–-')) < 15

def why_label(c, L):
    """L may name a group, "B,D" (one reason for both): B (x) and D (y)"""
    if ',' in L: return ' and '.join(why_label(c, x) for x in L.split(','))
    ch = c['ch']['ABCDE'.index(L)]
    return f'<b>{L} ({esc(ch.rstrip("."))})</b>' if len(ch) <= 45 else f'<b>{L}</b>'

def ans_differs(v, c):
    a = c['anstext'].lower().strip(' .'); b = v['anstext'].lower().strip(' .')
    return SequenceMatcher(None, a, b).ratio() < 0.5 and a not in b and b not in a

def key_facts(t):
    """Bold terms and numbers with their unit: the samplex bolds its key facts, so these are the
    redundancy test. Tiny items (a lone digit, a 1–3 letter word) would match anything, so they don't count."""
    bold = [plain(x).strip(' .,:;') for x in re.findall(r'<b>(.*?)</b>', t, re.S)]
    nums = re.findall(r'[<>≤≥]?\d+(?:[.,–-]\d+)*\s?(?:%|cm|mm|min|minutes|hours|seconds|weeks|months|years|bpm|mmhg|°|/µl|mg)?', plain(t))
    return [x for x in bold if len(x) >= 4] + [n.strip() for n in nums if len(n.strip()) >= 2]

def content_words(s):
    return {w for w in re.findall(r'[a-z][a-z-]{4,}', s)}

def variant_extras(v, c, u, row):
    """What a repeat version adds to the row: its ★ line when its answer differs, its bullets that
    are not redundant, and tables/diagrams that are not exact copies. Never rewrites anything."""
    out = ''
    sv = {'star': None, 'bullets': [], 'tables': [], 'diags': []}      # the same choices, for the site data file
    if ans_differs(v, c) or v['id'] in CONFLICT:
        out += f'<p class="vstar">★ {v["star"]}</p>'; sv['star'] = v['star']
    buls = []
    for b in v['blocks']:
        if b['k'] != 'bul': continue
        t = plain(b['t'])
        near = max([SequenceMatcher(None, t, s).ratio() for s in row['buls'] if signs(s) == signs(t)] + [0])   # other numbers or a "not": not a copy
        facts = key_facts(b['t'])
        cw = content_words(t)
        # Redundant only if (a) it is a near-copy of a shown bullet, or it has >= 2 real key facts that are
        # all already in the row, AND (b) at most two of its content words (5+ letters) are missing from the
        # row, none of them long (9+ letters). (b) stops a near-copy that names a different lesion being dropped.
        missing = [w for w in cw if w not in row['text']]
        guard = len(missing) <= 2 and not any(len(w) >= 9 for w in missing)   # a long missing word is usually a real term
        covered = len(facts) >= 2 and all(has_fact(f, row['text']) for f in facts) and not signs(t)[1]
        if guard and (near > cfg.get('bullet_near_copy', 0.85) or covered):
            REPORT['dropped_bullets'].append({'unit': u['uid'], 'item': v['id'], 'reason': 'near-copy' if near > cfg.get('bullet_near_copy', 0.85) else 'facts already in row',
                                              'facts': facts, 'missing_words': [w for w in cw if w not in row['text']], 'text': b['t']})
            continue
        row['buls'].append(t); row['text'] += ' ' + t; buls.append((b['t'], b.get('lvl', 0))); sv['bullets'].append({'html': b['t'], 'lvl': b.get('lvl', 0)})
    for b in v['blocks']:         # a repeat's own why-not and paragraphs are not printed: count them; ⚠ paragraphs always show
        if b['k'] == 'para' and (b.get('warn') or plain(b['t']).startswith('⚠')):
            out += f'<p class="warn">{b["t"]}</p>'; sv['bullets'].append({'html': b['t'], 'lvl': 0}); row['text'] += ' ' + plain(b['t'])
        elif b['k'] in ('why', 'para'):
            new = sorted(w for w in set(re.findall(r'[a-z][a-z-]{8,}|\d+(?:\.\d+)?', plain(b['t']))) if w not in row['text'])
            REPORT['not_shown'].append({'unit': u['uid'], 'item': v['id'], 'kind': b['k'], 'new_words': new, 'text': b['t']})
    if v.get('pearl') and plain(v['pearl']) not in row['text']:
        REPORT['not_shown'].append({'unit': u['uid'], 'item': v['id'], 'kind': 'takeaway', 'new_words': [], 'text': v['pearl']})
    if buls: out += '<ul>' + ''.join(f'<li class="l{lv}">{x}</li>' for x, lv in buls) + '</ul>'; REPORT['variant_added']['bullets'] += len(buls)
    for b in v['blocks']:
        if b['k'] == 'table':
            key = (u['topic'], squash(table_text(b)))
            if key in SEEN: continue          # exact copy already printed in this topic (possibly in this row)
            SEEN[key] = v['id']; out += table_html(b); row['text'] += ' ' + plain(table_text(b)); REPORT['variant_added']['tables'] += 1
            sv['tables'].append({'rows': b['rows']})
        elif b['k'] == 'diag':
            key = (u['topic'], squash(b['text']))
            if key in SEEN: continue
            SEEN[key] = v['id']; out += f'<img class="diag" src="file://{os.path.abspath(b["f"])}">'; REPORT['variant_added']['diagrams'] += 1
            sv['diags'].append(SX.img(b['f'], squash(b['text'])))
    return out, sv

def row(u):
    c = items[u['uid']]
    cls = 'r3' if u['n'] >= 3 else ('r2' if u['n'] == 2 else '')
    badge = f'<span class="x">×{u["n"]}</span>' if u['n'] >= 2 else ''
    q = (f'<div class="case">{c["case"]}</div>' if c.get('case') else '') + f'<div class="stem">{badge}{esc(c["stem"])}</div>' + img_tags(c.get('images', []))
    if c['ch'] != ['True', 'False']:
        q += ''.join(f'<div class="ch">{"ABCDE"[n]}. {esc(ch)}</div>' for n, ch in enumerate(c['ch']))
    r = ''
    if 'claude_key' in c.get('flags', []) and u['uid'] not in NOTE:
        r += f'<p class="warn">{notes.get("note_claude_key", CK_NOTE)}</p>'
    if 'key_from_rationale' in c.get('flags', []) and u['uid'] not in NOTE:
        r += '<p class="note">No key letter is printed for this item in the samplex; the key shown was read from its own rationale.</p>'
    if u['uid'] in NOTE:
        r += f'<p class="{"warn" if NOTE[u["uid"]].startswith("⚠") else "note"}">{NOTE[u["uid"]]}</p>'
    if not any(b['k'] == 'star' for b in c['blocks']):   # same layout in every row: ★ Answer. one-line reason
        ans = esc(c['anstext']).rstrip('.')
        reason = STAR.get(u['uid']) or ('' if c['blocks'] else RAT[u['uid']])
        r += f'<p class="star">★ <b>{ans}.</b>' + (f' {reason} <span class="mine">✎</span>' if reason else '') + '</p>'
    r += render_blocks(c, u)
    if u['uid'] in WHY and not any(b['k'] == 'why' for b in c['blocks']):   # "Why not the others: A (hallux valgus) is …"
        r += ('<p class="why"><b>Why not the others:</b> ' + ' '.join(f'{why_label(c, L)} {WHY[u["uid"]][L]}' for L in sorted(WHY[u['uid']]))
              + ' <span class="mine">✎</span></p>')
        REPORT['written_why_not'] = REPORT.get('written_why_not', 0) + 1
    if c.get('pearl'): r += f'<p class="pearl">{esc(c["pearl"])}</p>'
    elif u['uid'] in TAKE:
        r += f'<p class="pearl">{TAKE[u["uid"]]} <span class="mine">✎</span></p>'
        REPORT['written_takeaways'] = REPORT.get('written_takeaways', 0) + 1
    rowstate = {'buls': [plain(b['t']) for b in c['blocks'] if b['k'] == 'bul'], 'text': plain(r)}
    vs = []; site_also = []
    for m in u['members'][1:]:
        v = items[m]
        hidden = SIM[IDX[m], IDX[c['id']]] > cfg.get('hide_variant_similarity', 0.75) and v['anstext'].strip().lower() == c['anstext'].strip().lower() \
            and m not in CONFLICT and not v.get('images') and not (v.get('case') and v['case'] != c.get('case'))
        extra, sv = variant_extras(v, c, u, rowstate) if v['blocks'] else ('', None)
        if not (hidden and not extra): site_also.append(SX.version(v, c, hidden, m in CONFLICT, sv))   # as printed
        tag = f'<span class="t">[{m}]</span>'
        if hidden:
            if extra: vs.append(f'<div class="v"><span class="t">[{m}] same question — what its rationale adds:</span>{extra}</div>')
            continue
        warn = '⚠ ' if m in CONFLICT else ''
        fl = v.get('flags', [])
        if 'claude_key' in fl: tag += ' <span class="mine">⚠ key written for this bank</span>'
        if 'key_from_rationale' in fl: tag += ' <span class="mine">(no key printed; read from its rationale)</span>'
        if not v['ch']: tag += ' <span class="mine">(answer key only; choices not released)</span>'
        lead = f'{v["ans"]}. ' if v['ans'] and v['ans'] not in ('TRUE', 'FALSE') else ''
        vcase = f'<div class="case">{v["case"]}</div>' if v.get('case') and v['case'] != c.get('case') else ''
        vs.append(f'<div class="v">{vcase}{warn}{esc(v["stem"])}{img_tags(v.get("images", []))} → <b>{lead}{esc(v["anstext"])}</b> {tag}{extra}</div>')
    if vs:   # the label sits inside the first variant so a page break can't strand it
        vs[0] = vs[0].replace('<div class="v">', '<div class="v"><span class="lab">Also asked as:</span>', 1)
        r += '<div class="also">' + ''.join(vs) + '</div>'
    r += '<div class="tags">' + ' · '.join(sorted(u['members'], key=lambda m: (ORDER[items[m]['set']], items[m]['n']))) + '</div>'
    a = c['ans'] if c['ans'] not in ('TRUE', 'FALSE') else f'<span style="font-size:8pt">{c["ans"]}</span>'
    if not c['ch']: a = '<span style="font-size:7pt">see ★</span>'
    if 'claude_key' in c.get('flags', []): a += '<div style="font-size:6.5pt;color:#b45309">⚠ key not from samplex</div>'
    SX.add_unit(u, c, sorted(u['members'], key=lambda m: (ORDER[items[m]['set']], items[m]['n'])), site_also)
    est = len(plain(r)) + len(plain(q)) * 0.3 + 900 * r.count('<img') + 900 * q.count('<img') + 60 * r.count('<tr>')
    tall = ' data-tall="1"' if est > cfg.get('tall_row_chars', 2200) else ''
    return f'<tr class="{cls}"{tall}><td class="q">{q}</td><td class="r">{r}</td><td class="a">{a}</td></tr>'

by_topic = collections.defaultdict(list)
for u in units: by_topic[u['topic']].append(u)
body = []
for t in TOPICS:
    us = by_topic.get(t, [])
    if not us: continue
    body.append(f'<section class="topic" id="t{t:02d}"><table class="qb"><colgroup><col style="width:33%"><col style="width:60%"><col style="width:7%"></colgroup>'
                f'<thead><tr><th>QUESTION &amp; CHOICES</th><th>RATIONALIZATION</th><th>ANS</th></tr>'
                f'<tr class="tn"><th colspan="3">TOPIC {tlabel(t)} · {TOPICS[t]["name"].upper()} · {len(us)} items</th></tr></thead><tbody>')
    body += [row(u) for u in us]
    body.append('</tbody></table></section>')
BODY = '\n'.join(body)

prof = collections.Counter(u['n'] for u in units)
per_set = collections.Counter(i['set'] for i in items.values())
rationalized = any(i['blocks'] for i in items.values())
def cover(start_pages):
    o = [f'<div class="cover{" many" if len(cfg["sets"]) > 12 else ""}"><h1>{esc(cfg["title"])}</h1><div class="sub">{esc(cfg["subtitle"])}</div><span class="pill">{esc(cfg["pill"])}</span>']
    n_mine = sum(1 for u in units if not items[u['uid']]['blocks'])
    ck_sets = sorted({items[k]['tag'] for k in items if 'claude_key' in items[k].get('flags', [])})
    if not rationalized:
        what = 'Rationalizations are written for this bank: why the answer is right and why the distractors are wrong.'
    else:
        what = ('Rationalizations are the samplexes’ own, as printed: explanation, bullets, “why not the others”, tables and pictures; only the trans and textbook page references are left out. '
                'A table or picture repeated within a topic is shown once; a repeat version’s bullet is left out only when it is a near-copy, or when every bold term and number in it is already in that row. '
                'A repeat version’s own “why not the others” and takeaway line are not printed.')
        if n_mine: what += f' Where no samplex rationalized an item ({n_mine} items), a short rationale was written for this bank and is marked ✎.'
        n_s = sum(1 for u in units if u['uid'] in STAR); n_w = sum(1 for u in units if u['uid'] in WHY); n_t = sum(1 for u in units if u['uid'] in TAKE)
        if n_s or n_w or n_t: what += (f' Where a samplex gave no reason for the ★ answer ({n_s}), did not explain the wrong choices ({n_w}) or gave no takeaway ({n_t}), '
                                       'these were written for this bank and are marked ✎.')
    ck_ids = sorted(k for k in items if 'claude_key' in items[k].get('flags', []))
    ck_full = [t for t in ck_sets if sum(1 for k in items if items[k]['tag'] == t) == sum(1 for k in ck_ids if items[k]['tag'] == t)]
    if ck_full: what += f' {", ".join(ck_full)} came without an answer key, so those keys were written for this bank and are marked ⚠.'
    elif ck_ids: what += f' {len(ck_ids)} item{"s" if len(ck_ids) > 1 else ""} ({", ".join(ck_ids[:6])}) had no printed key, so {"those keys were" if len(ck_ids) > 1 else "its key was"} written for this bank and {"are" if len(ck_ids) > 1 else "is"} marked ⚠.'
    n_kr = sum(1 for k in items if 'key_from_rationale' in items[k].get('flags', []))
    if n_kr: what += f' {n_kr} items had no key letter printed; their keys were read from their own rationale and are marked so.'
    o.append(f'<div class="intro">Every question from <b>{N_EXAMS} past exams</b> pooled into one bank: <b>{len(items)} raw questions</b> collapse into '
             f'<b>{len(units)} pooled items</b> once repeats are merged. Items are grouped by lecture and sorted so the most-repeated questions come first. {what}</div>')
    o.append('<div class="tiles">' + ''.join(
        f'<a class="tile" href="#t{t:02d}"><span class="pg">p. {start_pages.get(t, "")}</span><div class="no">{tlabel(t)}</div><div class="nm">{esc(TOPICS[t]["name"])}</div>'
        f'<div class="ct">{len(by_topic[t])} items · {sum(len(u["members"]) for u in by_topic[t])} questions</div></a>' for t in TOPICS if by_topic.get(t)) + '</div>')
    o.append('<div class="cols2"><div><h3>Sources</h3><table class="src"><tr><th>Tag</th><th>Exam set</th><th>Year</th><th>Items</th></tr>')
    for s in cfg['sets']:
        o.append(f'<tr><td><b>{s["tag"]}</b></td><td>{esc(s["label"])}{" ★" if s.get("new") else ""}</td><td>{esc(s.get("year", ""))}</td><td>{per_set[s["key"]]}</td></tr>')
    o.append(f'<tr><td></td><td><b>Total</b></td><td></td><td><b>{len(items)}</b></td></tr></table>')
    o.append('<h3>Repeat profile</h3><div class="prof">' + ''.join(f'<span><span class="x">×{n}</span>{prof[n]} item{"s" if prof[n] != 1 else ""}</span>' for n in sorted(prof, reverse=True)) + '</div></div>')
    o.append('<div><h3>How to use it</h3><div class="howto"><ul>'
             '<li>To drill, cover <b>everything right of the question column</b> — the ★ line opens with the answer, and “Also asked as” shows the other versions’ answers.</li>'
             '<li><span class="x">×N</span> = asked in N different exams. <span style="background:#f4f0fa;padding:0 1mm">Purple</span> rows: 3+; <span style="background:#fff7e8;padding:0 1mm">amber</span>: 2.</li>'
             '<li><b>Also asked as</b> lists reworded versions with their own key, plus what their rationale adds. Choice orders differ between exams, so learn the answer text, not the letter.</li>'
             '<li>⚠ marks a printed key that disagrees with the trans or with the other exams (the ANS column keeps the printed key), and every key written for this bank. ✎ marks a rationale written for this bank. “see ★” = answer-key-only item, choices not released.</li>'
             f'<li>Tags like {items[units[0]["uid"]]["id"]} = exam tag, item number. Tap a topic tile, or use the PDF bookmarks, to jump to a topic.</li></ul></div></div></div>')
    top = sorted([u for u in units if u['n'] >= TOP_MIN], key=lambda u: (-u['n'], u['topic']))
    o.append(f'<h3>Most repeated questions (asked in {TOP_MIN}+ of {N_EXAMS} exams)</h3><div class="top">' + ''.join(
        f'<div><span class="x">×{u["n"]}</span>{esc(LABEL[u["uid"]])} — <span class="a">{esc(items[u["uid"]]["anstext"])}</span></div>' for u in top) + '</div></div>')
    return '\n'.join(o)

def write_html(start_pages):
    css = os.path.join(HERE, 'style.css')
    page = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><link rel="stylesheet" href="file://{css}"><title>{esc(cfg["title"])}</title></head><body>'
            + cover(start_pages) + BODY + '</body></html>')
    open(wpath(cfg, 'bank.html'), 'w').write(page)

CHROME = os.environ.get('CHROME') or next((p for p in map(shutil.which, ('google-chrome', 'chromium', 'chromium-browser')) if p),
                                          '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
def chrome(out):
    subprocess.run([CHROME, '--headless=new', '--no-sandbox', '--no-pdf-header-footer', f'--print-to-pdf={out}',
                    'file://' + os.path.abspath(wpath(cfg, 'bank.html'))], check=True, capture_output=True)

import pypdf
def topic_of_pages(path):
    r = pypdf.PdfReader(path); res = []
    for i, p in enumerate(r.pages):
        m = re.search(r'TOPIC (\S+) ·', re.sub(r'\s+', ' ', p.extract_text() or ''))
        res.append(None if i == 0 else (LABEL_TOPIC.get(m.group(1)) if m and m.group(1) in LABEL_TOPIC else (res[-1] if res else None)))
    return res

# pass 1: find where each topic starts; pass 2: print those pages on the cover tiles
raw = wpath(cfg, 'raw.pdf')
while True:   # the cover must fit on one page: if it runs over, list fewer most-repeated items
    write_html({}); chrome(raw)
    tp = topic_of_pages(raw)
    if len(tp) < 2 or tp[1] is not None: break
    assert any(u['n'] > TOP_MIN for u in units), 'the cover runs onto a second page even with no most-repeated list — shorten set labels / subtitle'
    TOP_MIN += 1; print(f'cover ran onto a second page: showing only items asked in {TOP_MIN}+ exams (set top_min to {TOP_MIN} to skip this)')
REPORT['top_min_used'] = TOP_MIN
starts = {}
for i, t in enumerate(tp):
    if t and t not in starts: starts[t] = i + 1
write_html(starts); chrome(raw)
tp2 = topic_of_pages(raw)
assert tp2 == tp, 'page layout changed between passes — check the cover still fits on one page'

# footer, bookmarks, compression
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
font = 'Helvetica'
for f in ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']:
    if os.path.exists(f): pdfmetrics.registerFont(TTFont('DV', f)); font = 'DV'
r = pypdf.PdfReader(raw); w = pypdf.PdfWriter(); N = len(r.pages)
for i, p in enumerate(r.pages):
    name = 'Overview' if i == 0 else TOPICS[tp[i]]['short']
    buf = io.BytesIO(); cv = canvas.Canvas(buf, pagesize=A4)
    cv.setFont(font, 6.8); cv.setFillColorRGB(.45, .45, .45)
    cv.drawString(31, 20, f'{cfg["subject"]} · Pooled Question Bank · {cfg["exam"]} · {name}')
    cv.drawRightString(A4[0] - 31, 20, f'{i + 1} / {N}')
    cv.setStrokeColorRGB(.12, .37, .23); cv.setLineWidth(.5); cv.line(31, 28, A4[0] - 31, 28); cv.save(); buf.seek(0)
    w.add_page(p).merge_page(pypdf.PdfReader(buf).pages[0])      # add first: pypdf 7 only merges into a writer's page
# cover tile links: Chrome writes named destinations (#tNN), which the merge drops — point them at pages directly
from pypdf.generic import ArrayObject, NameObject
for a in w.pages[0].get('/Annots', []):
    a = a.get_object(); d = str(a.get('/Dest', ''))
    m = re.fullmatch(r'/?t(\d\d)', d)
    if m and int(m.group(1)) in starts:
        a[NameObject('/Dest')] = ArrayObject([w.pages[starts[int(m.group(1))] - 1].indirect_reference, NameObject('/Fit')])
w.add_outline_item('Overview', 0)
for t, pg in starts.items(): w.add_outline_item(f'{tlabel(t)} · {TOPICS[t]["name"]}', pg - 1)
for p in w.pages: p.compress_content_streams()
w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
os.makedirs(os.path.dirname(cfg['out_pdf']), exist_ok=True)
w.write(cfg['out_pdf'])

# page fill: lowest inked row between the header band and the footer, per page
import numpy as np
from PIL import Image
lo = wpath(cfg, 'fill'); os.makedirs(lo, exist_ok=True)
for f in glob.glob(lo + '/*'): os.remove(f)
subprocess.run(['pdftoppm', '-gray', '-r', '20', cfg['out_pdf'], lo + '/p'], check=True)
fill = []
for n, f in enumerate(sorted(glob.glob(lo + '/p-*'))):
    last_of_topic = n == N - 1 or (n + 1 < N and tp[n + 1] != tp[n])
    if n == 0 or last_of_topic: continue      # the cover, and each topic's naturally part-empty last page
    a = np.array(Image.open(f)); h = a.shape[0]; b = a[int(h * .06):int(h * .93)]
    rows = np.where((b < 235).sum(1) > 2)[0]; fill.append((rows.max() + 1) / b.shape[0] if len(rows) else 0)
fill = np.array(fill if fill else [1.0])
fill = np.array(fill)
REPORT.update({'pages': N, 'topic_start_pages': starts, 'mean_fill': round(float(fill.mean()), 3), 'pages_under_60pct': int((fill < .6).sum()),
               'tall_rows': BODY.count('data-tall'), 'variant_added': dict(REPORT['variant_added'])})
dump_json(REPORT, wpath(cfg, 'build_report.json'))
site_path = SX.write()
print('site data file:', site_path, f'({SX.summary()})')
print(f"{N} pages · mean fill {fill.mean():.0%} · {int((fill < .6).sum())} pages under 60% · {REPORT['tall_rows']} tall rows allowed to split")
print(f"topic start pages {starts}")
print(f"repeat versions added {REPORT['variant_added']} · {len(REPORT['dropped_bullets'])} repeat-version bullets dropped as redundant · {REPORT['same_as_refs']} same-as references")
ns = collections.Counter(d['kind'] for d in REPORT['not_shown'])
print(f"repeat versions' own text not printed: {ns['why']} why-nots, {ns['takeaway']} takeaways, {ns['para']} paragraphs (build_report.json \"not_shown\") — verify.py lists the ones that may hold something new")
print('PDF:', cfg['out_pdf'])
