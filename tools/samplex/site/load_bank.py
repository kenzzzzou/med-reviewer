"""Read the pooled bank's site data file (<PDF name>.site.json, written by the pooled-question-bank skill's build.py)
into the items.json that plan.py and build_banks.py read. It replaces parse_bank.py when the data file exists:
nothing is read back from the PDF's page layout, so there are no split sentences, glyph maps, warnings stuck in
tables or letters to rewrite in why-nots.

    python3 -I load_bank.py BANK.site.json OUT/items.json [--unchecked "reason"]

Must end in LOAD OK. A bank is refused, and no items.json is left, unless receipt.py passed on exactly these questions.
--unchecked lets a bank without those results through (an older one) and records the reason; it never excuses a bank
whose own data is wrong (counts, a key without a choice).

What it does on top of copying the fields:
  * topics carry the user's lecture numbers from the bank (config "num"), so plan.py needs no --numbers;
  * "Why not the others" is rebuilt from its per-choice parts with each wrong choice named by its TEXT in bold
    (choices shuffle on the site), joined in one rx-why paragraph;
  * text written for the bank (✎ in the PDF) is marked "✎ Claude", so nobody takes it for the samplex's;
  * ⚠ notes are their own rx-warn boxes, never table rows;
  * the ★ line gets its reason: a written ★ reason, else the first sentence of the first bullet (moved, not reworded);
  * images are written to OUT/imgs/ as JPEG.
Letters inside other text (bullets, paragraphs) are left to build_banks.py's usual rewrite.
"""
import base64, html, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, '..', 'pool'), HERE]      # in the skill, common.py lies beside this script
from common import bank_gate, unchecked

FORMAT = 'pooled-bank-site/1'
(src, out), REASON = unchecked(sys.argv[1:])
if os.path.exists(out):
    if os.path.exists(src) and os.path.samefile(src, out): sys.exit('the bank and items.json are the same file')
    os.remove(out)      # a refused bank must not leave the last load's items behind
D = json.load(open(src))
if D.get('format') != FORMAT: sys.exit(f'{src}: not a {FORMAT} file (format {D.get("format")!r})')

def vis(h): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', h))).strip()
L = 'ABCDEFGH'
TOPIC = {t['key']: t for t in D['topics']}
bad = [f"topic {t['num']}: the file says {t['count']} items, it holds {sum(u['topic'] == t['key'] for u in D['units'])}"
       for t in D['topics'] if t['count'] != sum(u['topic'] == t['key'] for u in D['units'])]
for u in D['units']:
    if u['topic'] not in TOPIC: bad.append(f"{u['uid']}: topic {u['topic']} is not in the file's list of topics")
    if not u['stem'].strip(): bad.append(f"{u['uid']}: no question text")
    if u['ans'] in ('TRUE', 'FALSE') or not u['choices']: continue           # items with no choices: build_banks.py asks about them
    i = L.find(u['ans']) if len(u['ans'] or '') == 1 else -1
    if not 0 <= i < len(u['choices']): bad.append(f"{u['uid']}: key {u['ans']!r} has no choice")
    elif vis(u['choices'][i]) != vis(u['anstext']): bad.append(f"{u['uid']}: key {u['ans']} is “{u['choices'][i]}” but the answer text says “{u['anstext']}”")
why = bank_gate(D); GATE = {'ok': not why, 'why': why, 'unchecked': REASON if why else ''}
for x in bad + why: print('  ✗', x)
K = D.get('checks') or {}; T = K.get('trans') or {}
if (K.get('verify') or {}).get('accepted'): print(f"verify.py: false alarms accepted: {K['verify']['accepted']}")
if T.get('status') == 'ok': print('TRANS CHECK: ok ' + ', '.join(f'{n} {k}' for k, n in T.get('counts', {}).items()))
else: print(f"TRANS CHECK: {(T.get('status') or 'not recorded').upper()}. {T.get('why', '')} Tell the user")
if bad or why and not REASON:
    print('LOAD NEEDS ATTENTION — ' + ('fix the bank and build it again' if bad else 'run what is named above, then load again (a bank from before these checks: --unchecked "reason")')); sys.exit(1)

outdir = os.path.dirname(os.path.abspath(out)); imgdir = os.path.join(outdir, 'imgs'); os.makedirs(imgdir, exist_ok=True)
IMG = {}
for k, uri in D['images'].items():
    f = os.path.join(imgdir, f'{k}.jpg'); open(f, 'wb').write(base64.b64decode(uri.split(',', 1)[1])); IMG[k] = f

def tidy(h):
    """text repairs that need no judgement: entities the site writes as characters, words the samplex's line
    breaks left split ("17α- hydroxylase", "150– 160")"""
    h = h.replace('&#x27;', "'").replace('&quot;', '"')
    h = re.sub(r'(?<=[^\W\d_])- (?=[a-z])(?!(?:and|or|to|nor)\b)', '-', h)
    h = re.sub(r'(?<=\d)([–-]) (?=\d)', r'\1', h)
    h = re.sub(r'(?<=[A-Z]{2})- (?=\d)', '-', h)                       # "RU- 486"

    return h

def strip_end(s): return re.sub(r'[\s.]+$', '', s)

def table_block(rows):
    nc = max(len(r) for r in rows)
    out = []
    for n, r in enumerate(rows):
        row = []
        for m, c in enumerate(r):
            span = nc - len(r) + 1 if m == len(r) - 1 and len(r) < nc else 1
            row.append({'h': re.sub(r'</?b>', '', c) if n == 0 else c, 'th': n == 0, 'span': span})   # header cells are bold already
        out.append(row)
    return {'k': 'table', 'rows': out}

def first_sentence(h):
    """(first sentence, rest) of an html run, cut only outside tags and bold runs"""
    i, n = 0, len(h)
    while i < n:
        if h[i] == '<': i = h.find('>', i) + 1; continue
        if h[i] in '.!?' and i + 1 < n:
            k = i + 1
            while h.startswith('</', k): k = h.find('>', k) + 1
            if k < n and h[k] == ' ' and k + 1 < n and re.match(r'[A-Z0-9(“"↑↓<→]', h[k + 1]) \
                    and not re.search(r'\b(e\.g|i\.e|vs|approx|ca|St|Dr|mg|No|esp|etc|incl|cf|resp|[A-Z])\.$', h[:i + 1]):
                a, b = h[:k], h[k + 1:]
                if a.count('<b>') == a.count('</b>') and a.count('<i>') == a.count('</i>'): return a, b
        i += 1
    return h, ''

def choice_label(u, letters):
    names = []
    for x in letters:
        i = L.index(x)
        names.append('<b>%s</b>' % html.escape(strip_end(u['choices'][i])) if i < len(u['choices']) else x)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]

MINE = ' <span style="font-size:12px;color:var(--muted)">✎ Claude</span>'
def why_html(u, b, locked):
    """one rx-why paragraph; the wrong choices by their text (or by letter when the site keeps the order)"""
    if b['items'] is None:      # could not be split safely: the samplex paragraph, letters rewritten later by build_banks
        extra = why_html(u, {'items': b['written_items']}, locked)[0].split('</b> ', 1)[1] if b.get('written_items') else ''
        return b['raw'] + (' ' + extra if extra else ''), False
    segs, whole = [], all(p.get('written') for p in b['items'])      # all of it written: one mark at the end
    for p in b['items']:
        lab = choice_label(u, p['letters']) if not locked else ', '.join(f'<b>{x}</b>' for x in p['letters'])
        t = p['html'].strip()
        if p.get('paren'):       # "A (M. kansasii) is …": the samplex's own words for the choice, which can say more than the choice
            own = re.match(r'\(((?:[^()]|\([^()]*\))*)\)\s*', t)
            names = [own.group(1)] if own else [re.sub(r'^\((.*)\)$', r'\1', n.strip()) for n in p['echo'].split(' · ')]
            if own: t = t[own.end():]
            if locked and len(names) == len(p['letters']): names = [f'{x} ({n})' for x, n in zip(p['letters'], names)]
            elif locked: names = [f'{" and ".join(p["letters"])} ({names[0]})']
            lab = ' and '.join(f'<b>{n[:1].upper() + n[1:]}</b>' for n in names)
        if p.get('paren') or p.get('written') and re.match(r'[a-z]', t):          # reads on from the choice: "<b>Choice</b> is …"
            segs.append(f'{lab} {t}' + ('' if re.search(r'[.!?)”"]$', vis(t)) else '.') + (MINE if p.get('written') and not whole else '')); continue
        t = t[0].upper() + t[1:] if t and t[0].islower() and not re.match(r'(e\.g\.|i\.e\.|vs\b|pH|mg|mL)', t) else t
        if t and not re.search(r'[.!?)”"]$', vis(t)): t += '.'
        segs.append(f'{lab}: {t}' + (MINE if p.get('written') and not whole else ''))
    return '<b>Why not the others:</b> ' + ' '.join(segs) + (MINE if whole else ''), True

def is_locked(u):
    if [c.lower() for c in u['choices']] == ['true', 'false']: return True
    return any(re.search(r'\b(all|none|both|any|neither)\b.*\b(above|these)\b|^\s*(both\s+)?([a-e]|i{1,3}|iv|v|\d)\s*(,|and|&|\+)\s*([a-e]|i{1,3}|iv|v|\d)\b', c, re.I)
               for c in u['choices'])

items, stats = [], {'why_named': 0, 'why_raw': 0, 'star_reason_moved': 0, 'star_reason_written': 0}
for u in D['units']:
    tf = u['ans'] in ('TRUE', 'FALSE')
    locked = is_locked(u)
    blocks = []
    if u['note']: blocks.append({'k': u['note']['kind'], 'h': u['note']['html']})
    # ★ line: "★ <b>Answer</b> — reason"
    st = u['star']
    if st['html']:
        bold = re.match(r'\s*<b>(.*?)</b>\s*(.*)$', st['html'], re.S)
        star_ans, reason = (strip_end(bold.group(1)), bold.group(2).strip(' .—–-')) if bold else (strip_end(vis(st['html'])), '')
        if st.get('reason') and len(vis(reason)) < 15: reason = st['reason'] + MINE      # written for the bank (bare samplex ★)
    else: star_ans, reason = strip_end(st['answer']), st['reason'] + (MINE if st.get('written') and st['reason'] else '')
    if not tf and u['choices'] and not re.fullmatch(r'[A-H]', u['anstext'].strip()):   # the answer as the choice reads
        star_ans = html.escape(strip_end(u['anstext']))
    if st.get('written') and st['reason']: stats['star_reason_written'] += 1
    body = [dict(b) for b in u['body']]
    if not vis(reason):     # the first sentence of the first bullet becomes the reason (moved, not reworded)
        fb = next((b for b in body if b['k'] in ('bul', 'para')), None)
        if fb and body.index(fb) <= 1:
            a, rest = first_sentence(fb['html'])
            if len(vis(a)) < 400:
                reason, fb['html'] = strip_end(a.strip()) + '.', rest.strip()
                if not vis(fb['html']): body.remove(fb)
                stats['star_reason_moved'] += 1
    blocks.append({'k': 'star', 'h': f'★ <b>{star_ans}</b>' + (f' — {reason}' if vis(reason) else '')})
    warns = [b for b in body if b['k'] == 'warn']
    for b in warns: blocks.insert(1 if u['note'] else 0, {'k': 'warn', 'h': b['html']})
    for b in body:
        k = b['k']
        if k == 'warn': continue
        if k == 'bul':
            if blocks and blocks[-1]['k'] == 'ul': blocks[-1]['items'].append(b['html'])
            else: blocks.append({'k': 'ul', 'items': [b['html']]})
        elif k == 'para': blocks.append({'k': 'p', 'h': b['html']})
        elif k == 'table': blocks.append(table_block(b['rows']))
        elif k == 'diag': blocks.append({'k': 'img', 'f': IMG[b['img']]})
        elif k == 'why':
            if tf: blocks.append({'k': 'p', 'h': b['raw'] or ''}); continue
            h, named = why_html(u, b, locked); stats['why_named' if named else 'why_raw'] += 1
            blocks.append({'k': 'why', 'h': h})
    if u['takeaway']: blocks.append({'k': 'pearl', 'h': f'<i>{u["takeaway"]["html"]}</i>' + (MINE if u['takeaway'].get('written') else '')})
    also = []
    for v in u['also']:
        vb = []
        if v['star']: vb.append({'k': 'star', 'h': '★ ' + v['star']})
        if v['bullets']: vb.append({'k': 'ul', 'items': [x['html'] for x in v['bullets']]})
        vb += [table_block(t['rows']) for t in v['tables']] + [{'k': 'img', 'f': IMG[i]} for i in v['diags']]
        if v['nochoices'] or v['ans'] in ('TRUE', 'FALSE'): a = v['anstext']
        else: a = f'{v["ans"]}. {v["anstext"]}'
        vq = (vis(v['case']) + ' ' if v['case'] else '') + v['stem']
        also.append({'tag': v['tag'], 'q': vq, 'a': a, 'same': v['same'], 'warn': v['warn'], 'blocks': vb,
                     'flags': v['flags'], 'qimgs': [IMG[i] for i in v.get('qimgs', [])]})
    t = TOPIC[u['topic']]
    items.append({'fmt': 'v2', 'topic': t['num'], 'topic_name': t['name'], 'page': 0, 'n': u['n'], 'badge': u['n'],
                  'qimgs': [IMG[i] for i in u['qimgs']], 'case': vis(u['case']), 'q': u['stem'],
                  'choices': [] if tf else [[L[i], c] for i, c in enumerate(u['choices'])], 'ans': u['ans'],
                  'src': u['tags'], 'blocks': blocks, 'also': also, 'sections': [],
                  'rat': vis(' '.join(b.get('h', '') or ' '.join(b.get('items', [])) for b in blocks if b['k'] != 'table')),
                  'from_bank_file': True})
meta = {'title': D['title'], 'subtitle': D['subtitle'], 'semester': D.get('semester'), 'format': 'v2', 'source': 'site-data-file',
        'numbers_from_bank': all(t.get('num_confirmed') for t in D['topics']),
        'expected': {t['num']: {'name': t['name'], 'count': t['count']} for t in D['topics']}}
def deep(x):
    if isinstance(x, str): return tidy(x)
    if isinstance(x, list): return [deep(y) for y in x]
    if isinstance(x, dict): return {k: (deep(v) if k in ('h', 'items', 'rows', 'q', 'a', 'case', 'blocks', 'also', 'rat') else v) for k, v in x.items()}
    return x
items = [deep(i) for i in items]
meta['gate'] = GATE
json.dump({'meta': meta, 'items': items}, open(out, 'w'), indent=1, ensure_ascii=False)
print(f"{len(items)} items in {len(D['topics'])} topics ({', '.join(t['num'] for t in D['topics'])}"
      f"{'' if meta['numbers_from_bank'] else ' — NOT confirmed lecture numbers: ask the user, then use --numbers'}) · "
      f"why-nots named by choice text {stats['why_named']}, left for the letter rewrite {stats['why_raw']} · "
      f"★ reasons moved from the first bullet {stats['star_reason_moved']}, written {stats['star_reason_written']} · {len(IMG)} images")
print(f'LOAD OK, UNCHECKED: {REASON}' if why else 'LOAD OK')
