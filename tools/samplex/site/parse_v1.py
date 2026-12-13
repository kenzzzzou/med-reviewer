#!/usr/bin/env python3
"""Parser for the OLDER pooled bank layout (short rationale paragraphs, before Dec 2026). parse_bank.py calls it
when the PDF is not in the full-rationale layout that parse_v2.py reads.

Parse a pooled question bank PDF (the column layout made by the pooled-question-bank skill) into items.json.

Usage:  python3 -I parse_bank.py BANK.pdf OUT.json [--glyphs MAP.json] [--dump-page N]

Layout it expects (found from the page, not hard-coded):
  * a column-header line with QUESTION · RATIONALIZATION (or RATIONALE/EXPLANATION) · ANS (or ANSWER/KEY),
    optionally a WHY-NOT column between them;
  * topic header lines "07 · Intestinal Cestodes · 134 items" (repeated on continuation pages);
  * one table row per item: question + lettered choices (A. … E.) on the left, an "×N" repeat badge for items
    asked in 2+ sets, rationalization in the middle (optional "Also asked as:" list of TAG + wording → answer,
    optional "Label:" sections such as "Why not the others:", a last line of source tags "S22-9 · S23-9"),
    and the keyed answer (letter or TRUE/FALSE) in the answer column.
Output: {"meta": {...}, "items": [{topic, topic_name, n, q, choices:[[L,text]], ans, rat, sections:[[label,text]],
         also:[{tag,q,a}], src:[tags], page}]}
Checks printed at the end: per-topic counts vs the "N items" headers, repeat profile, glyphs that weren't mapped.
"""
import pdfplumber, logging, json, re, sys, collections
logging.disable(logging.WARNING)

# private-use glyphs seen in the pooled banks' fonts (extend with --glyphs if a new PDF prints others)
GLYPHS = {'': '-', '': '→', '': '×', '': '(', '': ')', '': '–',
          '': ':', '': '—', '': '=', '': '+', '': '−', '': '>',
          'ˮ': '”', '\ue097': '<', '\ue0a3': '~', '\ue098': '>', '\ue09b': '=', '\ue09d': '+',
          '\ue08b': '—', '\ue089': '–', '\ue092': ':', 'ʼ': '’'}
TAG = r'[A-Z]{1,6}\d{0,4}-\d{1,4}[a-z]?'
TAG_RE = re.compile('^' + TAG + '$')
TOPIC_RE = re.compile(r'^(\d{1,2}[A-Za-z]?)\s*·\s*(.+?)\s*·\s*(\d+)\s+items?$')
HEAD_Q = re.compile(r'^QUESTIONS?$')
HEAD_R = re.compile(r'^(RATIONALI[SZ]ATION|RATIONALE|EXPLANATION)S?$')
HEAD_W = re.compile(r'^WHY$')
HEAD_A = re.compile(r'^(ANS|ANSWERS?|KEY)$')
unmapped = collections.Counter()
FOOT = 30   # points kept clear at the page bottom (running footer + page number)

def fix(s):
    for k, v in GLYPHS.items(): s = s.replace(k, v)
    for ch in s:
        if 0xE000 <= ord(ch) <= 0xF8FF: unmapped[ch] += 1
    return s

def J(a, b):
    """join line fragments; 'word-' / ')-' at a line end continues without a space (tags like 'S26-' too)"""
    if not a: return b
    if re.search(r'[A-Za-z0-9)]-$', a): return a + b
    return a + ' ' + b

def lines_of(words, tol=2.2):
    out = []
    for w in sorted(words, key=lambda w: (w['top'], w['x0'])):
        if out and abs(w['top'] - out[-1]['top']) <= tol: out[-1]['w'].append(w)
        else: out.append({'top': w['top'], 'w': [w]})
    for l in out:
        l['w'].sort(key=lambda w: w['x0']); l['text'] = ' '.join(w['text'] for w in l['w'])
    return out

def bold(w): return 'Bold' in w['fontname'] or 'Black' in w['fontname'] or 'Heavy' in w['fontname']

def columns(ws):
    """x-bounds of the columns from the header words on this page (None if no header)"""
    hq = [w for w in ws if HEAD_Q.match(w['text'])]
    hr = [w for w in ws if HEAD_R.match(w['text'])]
    ha = [w for w in ws if HEAD_A.match(w['text'])]
    if not (hq and hr and ha): return None
    q, r, a = hq[0], hr[0], ha[0]
    hw = [w for w in ws if HEAD_W.match(w['text']) and abs(w['top'] - r['top']) < 3 and r['x0'] < w['x0'] < a['x0']]
    col = {'top': max(q['bottom'], r['bottom'], a['bottom']), 'q0': q['x0'] - 8,
           'r0': r['x0'] - 4, 'w0': (hw[0]['x0'] - 4) if hw else None, 'a0': a['x0'] - 6}
    return col

def which(w, col):
    x = w['x0']
    if x >= col['a0']: return 'a'
    if col['w0'] and x >= col['w0']: return 'w'
    if x >= col['r0']: return 'r'
    return 'q'

def parse(path, dump=None):
    pdf = pdfplumber.open(path)
    items, topic, tname, expected, col = [], None, None, {}, None
    meta = {'title': '', 'subtitle': ''}
    first = pdf.pages[0].extract_text() or ''
    fl = [l.strip() for l in first.splitlines() if l.strip()]
    if fl: meta['title'] = fl[0]
    if len(fl) > 1: meta['subtitle'] = fl[1]
    for pno, p in enumerate(pdf.pages, start=1):
        ws = [dict(w, text=fix(w['text'])) for w in p.extract_words(extra_attrs=['fontname', 'size'])]
        c = columns(ws)
        if c: col = c
        if not c: continue          # cover / overview pages have no table header
        body = [w for w in ws if w['top'] > col['top'] + 1 and w['top'] < p.height - FOOT]
        # topic header lines (full-width, above the rows)
        hdr_tops = []
        for l in lines_of(body):
            m = TOPIC_RE.match(l['text'])
            if m:
                topic, tname = m.group(1).zfill(2) if m.group(1).isdigit() else m.group(1), m.group(2)
                expected[topic] = (tname, int(m.group(3))); hdr_tops.append(l['top'])
        if dump == pno:
            for l in lines_of(body):
                print(round(l['top'], 1), [(round(w['x0']), which(w, col), ('B' if bold(w) else 'R') + str(round(w['size'], 1)), w['text']) for w in l['w']])
        # row anchors = answer-column lines
        alines = [l for l in lines_of([w for w in body if which(w, col) == 'a']) if l['top'] not in hdr_tops]
        if not alines: continue
        # row tops: the separator/background rects spanning the question column, else answer anchors
        qw = col['r0'] - col['q0']
        seps = sorted({round(r['top'], 1) for r in p.rects + p.lines
                       if r['x0'] <= col['q0'] + 14 and r['x1'] >= col['r0'] - 14 and (r['x1'] - r['x0']) > qw * 0.7
                       and col['top'] < r['top'] < p.height - FOOT})
        bounds = []
        for s in seps:
            if not bounds or s - bounds[-1] > 3: bounds.append(s)
        bounds.append(p.height - FOOT)
        segs = [(t, b) for t, b in zip(bounds, bounds[1:])]
        # a box drawn inside a row (e.g. a "CASE 2 (for numbers 81–82)" intro) adds an extra border; the piece above
        # it then has no answer, so it belongs to the row below (it holds that row's badge and first rationale lines)
        merged, carry = [], None
        for t_, b_ in segs:
            if carry is not None: t_, carry = carry, None
            if any(t_ - 1 <= l['top'] < b_ - 1 for l in alines): merged.append((t_, b_))
            elif any(t_ - 1 <= w['top'] < b_ - 1 for w in body if not any(abs(w['top'] - h) < 2 for h in hdr_tops)):
                carry = t_
        segs = merged
        good = [s for s in segs if any(s[0] - 1 <= l['top'] < s[1] - 1 for l in alines)]
        ok = len(good) == len(alines) and all(sum(1 for l in alines if s[0] - 1 <= l['top'] < s[1] - 1) == 1 for s in good)
        if not ok:   # fall back to answer-anchored rows
            tops = [l['top'] - 8 for l in alines]
            last_hdr = max([t for t in hdr_tops] + [col['top']])
            tops[0] = max(min(tops[0], alines[0]['top'] - 8), last_hdr + 6)
            good = list(zip(tops, tops[1:] + [p.height - FOOT]))
        for t, b in good:
            rw = [w for w in body if t - 1 <= w['top'] < b - 1 and not any(abs(w['top'] - h) < 2 for h in hdr_tops)]
            if not any(which(w, col) == 'a' for w in rw): continue
            it = row(rw, col); it.update(topic=topic, topic_name=tname, page=pno)
            items.append(it)
    return meta, items, expected

def row(rw, col):
    it = {'n': 1}
    # ---- question column
    stem, choices, cur = '', [], None
    left = min((w['x0'] for w in rw if which(w, col) == 'q'), default=col['q0'])
    for l in lines_of([w for w in rw if which(w, col) == 'q']):
        ws = l['w']
        badge = [w for w in ws if re.match(r'^×\d+$', w['text'])]
        if badge:
            it['n'] = int(badge[0]['text'][1:]); ws = [w for w in ws if w is not badge[0]]
            if not ws: continue
        # split a line into choice segments ("A. Ova" or "A. True  B. False" on one line).
        # A label must be the next letter in sequence, bold or at the left margin, and (when fonts differ)
        # followed by non-bold text -- so a stem line starting "E. histolytica" is not taken as choice E.
        segs, buf = [], []
        for idx, w in enumerate(ws):
            m = re.match(r'^\(?([A-H])[.)]$', w['text'])
            nxt = ws[idx + 1] if idx + 1 < len(ws) else None
            expect = chr(ord('A') + len(choices) + sum(1 for s_ in segs if s_[0] == 'lab'))
            is_lab = bool(m) and m.group(1) == expect and \
                ((idx == 0 and w['x0'] < left + 6) or (bold(w) and buf and idx > 0)) and \
                (nxt is None or not bold(nxt) or not bold(w))
            if is_lab:
                if buf: segs.append(('txt', buf))
                segs.append(('lab', m.group(1))); buf = []
            else:
                buf.append(w['text'])
        if buf: segs.append(('txt', buf))
        for kind, v in segs:
            if kind == 'lab':
                cur = [v, '']; choices.append(cur)
            else:
                txt = ' '.join(v)
                if cur is not None: cur[1] = J(cur[1], txt)
                else: stem = J(stem, txt)
    it['q'] = re.sub(r'\s+', ' ', stem).strip()
    it['choices'] = [[k, re.sub(r'\s+', ' ', v).strip()] for k, v in choices]
    # ---- why-not column (if the layout has one)
    secs = []
    wn = lines_of([w for w in rw if which(w, col) == 'w'])
    if wn:
        t = ''
        for l in wn: t = J(t, l['text'])
        secs.append(['Why not the others', re.sub(r'\s+', ' ', t).strip()])
    # ---- rationale column
    rl = lines_of([w for w in rw if which(w, col) == 'r'])
    # trailing source-tag lines
    def tagline(s):
        toks = s.replace('·', ' · ').split()
        return toks and all(t == '·' or re.match(r'^([A-Z]{1,6}\d{0,4}-?\d{0,4}[a-z]?|\d{1,4}[a-z]?)$', t) for t in toks) and \
            (('·' in toks) or any(TAG_RE.match(t) for t in toks)) and not re.search(r'[a-z]{2}', s)
    k = len(rl)
    while k > 0:
        t = rl[k - 1]['text']
        frag = re.fullmatch(r'\d{1,4}[a-z]?(\s*·.*)?', t) and k > 1 and rl[k - 2]['text'].endswith('-')
        if tagline(t) or frag: k -= 1
        else: break
    src_txt = ' '.join(l['text'] for l in rl[k:])
    src_txt = re.sub(r'([A-Z]{1,6}\d{0,4}-)\s+(\d)', r'\1\2', src_txt)
    it['src'] = [s.strip() for s in src_txt.split('·') if s.strip()]
    main, also, mode, label = '', [], 'main', None
    for l in rl[:k]:
        txt = l['text']
        m = re.match(r'^(Also asked as|Why not the others?|Why not|Note|Mnemonic|Trap|Tip)\s*:\s*(.*)$', txt, re.I)
        if m and bold(l['w'][0]):
            if m.group(1).lower() == 'also asked as':
                mode = 'also'
                if m.group(2): main = main
                continue
            mode, label = 'sec', m.group(1)
            secs.append([label, m.group(2)]); continue
        if mode == 'main': main = J(main, txt)
        elif mode == 'sec': secs[-1][1] = J(secs[-1][1], txt)
        else:
            first = l['w'][0]['text']
            if TAG_RE.match(first) and len(l['w']) > 1:
                also.append({'tag': first, 't': ' '.join(w['text'] for w in l['w'][1:])})
            elif also: also[-1]['t'] = J(also[-1]['t'], txt)
            else: main = J(main, txt)
    it['rat'] = re.sub(r'\s+', ' ', main).strip()
    it['sections'] = [[a, re.sub(r'\s+', ' ', b).strip()] for a, b in secs if b.strip()]
    for v in also:
        t = re.sub(r'\s+', ' ', v.pop('t')).strip()
        if '→' in t: a, b = t.rsplit('→', 1); v['q'], v['a'] = a.strip(), b.strip()
        else: v['q'], v['a'] = t, ''
    it['also'] = also
    it['ans'] = ' '.join(l['text'] for l in lines_of([w for w in rw if which(w, col) == 'a'])).strip()
    # repeat count = the ×N badge, cross-checked with the number of different exam sets in the source tags
    # (a tag is SET-ITEM, e.g. S28-81 / PF27-10; two items from one set count once)
    sets = len({t.rsplit('-', 1)[0] for t in it['src'] if '-' in t})
    it['badge'] = it['n']
    if sets > it['n']: it['n'] = sets
    return it

def report(meta, items, expected):
    print('title:', meta['title'], '|', meta['subtitle'])
    got = collections.Counter(i['topic'] for i in items)
    ok = True
    for t, (name, n) in expected.items():
        flag = '' if got[t] == n else '   <-- MISMATCH'
        ok &= got[t] == n
        hy = sum(1 for i in items if i['topic'] == t and i['n'] >= 2)
        print(f'  {t} · {name}: {got[t]}/{n} parsed (repeated {hy}, once {got[t]-hy}){flag}')
    print('  total', len(items), '| repeat profile', sorted(collections.Counter(i['n'] for i in items).items(), reverse=True))
    probs = []
    for i in items:
        ks = [c[0] for c in i['choices']]
        tf = i['ans'].upper() in ('TRUE', 'FALSE', 'T', 'F')
        at = f"p{i['page']} {(i['src'] or ['?'])[0]}: "
        if not i['q']: probs.append(at + 'empty stem')
        if not tf and i['ans'] not in ks: probs.append(at + f"answer {i['ans']!r} not among choices {ks}")
        if not tf and ks != list('ABCDEFGH'[:len(ks)]): probs.append(at + f'choice letters {ks}')
        if not i['src']: probs.append(at + 'no source tags')
    fixed = [i for i in items if i.get('badge', i['n']) != i['n']]
    if fixed:
        print(f'  repeat count taken from the source tags for {len(fixed)} item(s) (×N badge missing or lower):')
        for i in fixed: print(f"    p{i['page']} {(i['src'] or ['?'])[0]}: badge ×{i['badge']} → asked in {i['n']} sets")
    for p in probs[:40]: print('  PROBLEM', p)
    if len(probs) > 40: print(f'  … {len(probs) - 40} more problems')
    if unmapped: print('  UNMAPPED GLYPHS (add to --glyphs):', {hex(ord(k)): v for k, v in unmapped.items()})
    print('PARSE OK' if ok and not probs and not unmapped else 'PARSE NEEDS ATTENTION')

