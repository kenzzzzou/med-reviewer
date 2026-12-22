"""Extract items from samplexes laid out as PDF tables (Google Docs / Word tables exported to PDF),
one section at a time, as listed in config "sections". Use it for any samplex the TGC-specific
extract.py cannot read: several PDFs, different layouts, a number column, an answer-text column, etc.

    python3 extract_tables.py config.json            # every section
    python3 extract_tables.py config.json 25LE3a     # one section (to tune its column edges)

Each section: {"sec": "25LE3a", "pdf": "src/x.pdf", "pages": [18, 30],
               "cols": [["num", 33], ["q", 259], ["r", 521], ["at", 620]]}
cols are (name, right edge in PDF points) from left to right: num = item number column,
q = question + choices, r = rationale, a = answer letter, at = answer text (letter derived by
matching the text to the choices; a lone letter there is taken as the key). Read the edges off
probe.py or `python3 probe_table.py config.json PDF PAGE`.
"pair_rows": true reads a matching pair answered on one row ("31-32" | "A&B") as one item numbered
by its first number, instead of as a case row heading items 31-32; split it into two items by hand.

How rows are found: each table row = one cell of the table's LEFTMOST column. Item numbers are
often vertically centred in merged cells, so the table's own row list splits items wrongly.
Rows with no number continue the previous item (page breaks). Short all-caps rows are headings
(kept on each item as "heading", used for topic and set assignment). Nested tables in the
rationale become table blocks; pictures become diagram blocks (rationale) or question images.
Lines that look like trans / textbook / web citations are dropped from the rationale and kept in
"refs" (used for topic classification). Add patterns to config "cite_patterns" if needed.

Writes <work>/raw_<sec>.json and prints, per section: item count, numbering gaps and duplicates,
items with no key and items with no choices. Read that line for every section.
"""
import json, re, sys, os, hashlib
import pdfplumber
from difflib import SequenceMatcher

from common import load_config
cfg = load_config()
BASE = cfg['_base']
SECS = cfg['sections']
OUT = cfg['work_dir']; IMG = os.path.join(OUT, 'img')
os.makedirs(IMG, exist_ok=True)
only = sys.argv[2:]
EXTRA_CITE = [re.compile(p) for p in cfg.get('cite_patterns', [])]

CITE_START = re.compile(r'^\(?\s*(?:\d{4}\s*)?(?:\[SUR|SURG|SUR1|(?i:schwartz|brunicardi|https?:|www\.|shah, p|russeau|fredericks|metabolic alkalosis\. medscape|ncbi|fluid physiology|ref:|reference|source:)|\(\d{4}\s*\[SUR)')
CITE_ANY = re.compile(r'(Trans,? 20\d\d|\bTrans\s*$|Plenary\)|StatPearls|Principles of Surgery,? ?(11|10)|Schwartz’?s? Principles|SURG ?1?\.S\d|SURG1\.S\d|\[SUR1?\]|quizlet\.com|PS0?\d[ -]|edition\)?\s*$|ed\.,? ?Vol|page ?\d+\s*\.*\)?\s*$|pages? \d+ ?(?:-|&|and) ?\d+\.*\s*$|pp?\. ?\d+(?: ?[-–,] ?\d+)?\.?\)?\s*$|pg\.? ?\d+)', re.I)
MARK = {'●': 0, '•': 0, '○': 1, '■': 2, '➤': 2, '▪': 2, '◦': 1}

def is_cite(t):
    s = t.strip()
    if not s: return True
    if CITE_START.match(s): return True
    if CITE_ANY.search(s) and len(s) < 150: return True
    if any(p.search(s) for p in EXTRA_CITE): return True
    if ' ' not in s and ('%20' in s or s.count('/') >= 2 or '#:~' in s or s.endswith('/') or s.startswith(':text=')) and len(s) > 12: return True
    return False

def join_dropped_initials(words):
    """Some Google-Docs exports print the first glyph of a line a few points lower than the rest
    ("s uctioning", "1 00." for 100). Glue a 1–2 character word onto the word that starts right
    where it ends, on a slightly different baseline."""
    out, used = [], set()
    for i, w in enumerate(words):
        if len(w['text']) <= 2:
            for j, v in enumerate(words):
                if j != i and j not in used and abs(v['x0'] - w['x1']) < 2.5 and 1.5 < abs(v['top'] - w['top']) < 9:
                    words[j] = dict(v, text=w['text'] + v['text'], x0=w['x0']); used.add(i); break
    return [w for i, w in enumerate(words) if i not in used]

def lines_of(words, tol=2.5):
    words = join_dropped_initials(list(words))
    rows = []
    for w in sorted(words, key=lambda w: (round(w['top']), w['x0'])):
        for r in rows:
            if abs(r['top'] - w['top']) <= tol:
                r['w'].append(w); break
        else:
            rows.append({'top': w['top'], 'w': [w]})
    out = []
    for r in sorted(rows, key=lambda r: r['top']):
        ws = sorted(r['w'], key=lambda w: w['x0'])
        txt, html_, bold_open = [], [], False
        for w in ws:
            b = 'Bold' in w.get('fontname', '') or 'bold' in w.get('fontname', '')
            t = w['text'].replace('\u200b', '').replace('\ufeff', '')
            txt.append(t)
            esc = t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            if b and not bold_open: esc = '<b>' + esc; bold_open = True
            if not b and bold_open: html_[-1] += '</b>'; bold_open = False
            html_.append(esc)
        if bold_open: html_[-1] += '</b>'
        out.append({'top': r['top'], 'x0': ws[0]['x0'], 'text': ' '.join(txt), 'html': ' '.join(html_),
                    'size': ws[0].get('size', 9), 'bottom': max(w['bottom'] for w in ws)})
    return out

def colname(cols, x):
    for name, mx in cols:
        if x < mx: return name
    return cols[-1][0]

def inside(b, box, pad=1):
    return b[0] >= box[0] - pad and b[2] <= box[2] + pad and b[1] >= box[1] - pad and b[3] <= box[3] + pad

def process(sec):
    path = sec['pdf'] if os.path.isabs(sec['pdf']) else os.path.join(BASE, sec['pdf'])
    cols = sec['cols']
    rows = []   # (page, kind, dict col->lines, tables, images)
    with pdfplumber.open(path) as pdf:
        for pno in range(sec['pages'][0], sec['pages'][1] + 1):
            pg = pdf.pages[pno - 1]
            ts = pg.find_tables()
            ts = [t for t in ts if not (t.bbox[2] - t.bbox[0] > pg.width - 15 and t.bbox[3] - t.bbox[1] > pg.height - 15)]   # page-border frames (watermark tools)
            big = [t for t in ts if t.bbox[2] - t.bbox[0] > 450]
            if not big: continue
            # every full-width table that is not inside another one, top to bottom (a page can end one
            # exam's table and start the next exam's table below it)
            tops = sorted([t for t in big if not any(o is not t and inside(t.bbox, o.bbox, 3) for o in big)], key=lambda t: t.bbox[1])
            words_all = [w for w in pg.extract_words(x_tolerance=1.5, extra_attrs=['fontname', 'size']) if w['text'].replace('\u200b', '').strip()]
            imgs = [i for i in pg.images if (i['x1'] - i['x0']) > 25 and (i['bottom'] - i['top']) > 12]
            for main in tops:
                rows += table_rows(sec, pg, pno, main, ts, words_all, imgs, cols)
    return rows

def table_rows(sec, pg, pno, main, ts, words, imgs, cols):
            rows = []
            nested = []
            for t in ts:
                if t is main or not inside(t.bbox, main.bbox, 3): continue
                data = t.extract(x_tolerance=1.5)
                ncol = max(len([c for c in r if c not in (None, '')]) for r in data) if data else 0
                if len(data) >= 2 and ncol >= 2: nested.append((t.bbox, data))
            if sec.get('row_mode') == 'rules':
                # rows = stretches between horizontal rules spanning ≥90% of the table width (nested tables
                # inside a rationale cell draw their own rules, which would otherwise split an item)
                by = {}
                for e in pg.edges:
                    if e['orientation'] == 'h' and main.bbox[1] - 2 <= e['top'] <= main.bbox[3] + 2:
                        by.setdefault(round(e['top']), []).append((e['x0'], e['x1']))
                ys = []
                for y, segs in sorted(by.items()):
                    segs.sort(); cov, cur = 0, None
                    for a, b in segs:
                        if cur is None or a > cur[1] + 2:
                            if cur: cov += cur[1] - cur[0]
                            cur = [a, b]
                        else: cur[1] = max(cur[1], b)
                    cov += cur[1] - cur[0]
                    if cov > (main.bbox[2] - main.bbox[0]) * 0.9 and (not ys or y - ys[-1] > 4): ys.append(y)
                    elif cov > (main.bbox[2] - main.bbox[0]) * 0.9: ys[-1] = y
                bands = list(zip(ys, ys[1:]))
            else:
                xl = min(c[0] for c in main.cells)
                bands = sorted({(round(c[1], 1), round(c[3], 1)) for c in main.cells if abs(c[0] - xl) < 3})
            # drop bands fully containing another band's interior duplicates
            clean = []
            for b in bands:
                if clean and b[0] < clean[-1][1] - 1: clean[-1] = (clean[-1][0], max(clean[-1][1], b[1])); continue
                clean.append(b)
            # rows whose leftmost cell has no top/bottom border (first row on a page, continuing from the
            # previous page) are missing from the cell list: cover every uncovered stretch of the table too
            filled, y = [], main.bbox[1]
            for b in clean:
                if b[0] - y > 8: filled.append((y, b[0]))
                filled.append(b); y = b[1]
            if main.bbox[3] - y > 8: filled.append((y, main.bbox[3]))
            clean = filled
            for top, bot in clean:
                band = [w for w in words if top <= (w['top'] + w['bottom']) / 2 < bot]
                tabs = [(b, d) for b, d in nested if top <= (b[1] + b[3]) / 2 < bot]
                band = [w for w in band if not any(inside((w['x0'], w['top'], w['x1'], w['bottom']), b, 1) for b, _ in tabs)]
                cells = {}
                for w in band:
                    cells.setdefault(colname(cols, (w['x0'] + min(w['x1'], w['x0'] + 12)) / 2), []).append(w)
                lines = {k: lines_of(v) for k, v in cells.items()}
                ims = []
                for i in imgs:
                    cy = (i['top'] + i['bottom']) / 2
                    if top <= cy < bot:
                        box = (max(i['x0'], 0), max(i['top'], 0), min(i['x1'], pg.width), min(i['bottom'], pg.height))
                        h = hashlib.md5(f"{sec['sec']}{pno}{box}".encode()).hexdigest()[:10]
                        f = os.path.join(IMG, f"{sec['sec']}_p{pno}_{h}.png")
                        if not os.path.exists(f):
                            pg.crop(box).to_image(resolution=170).save(f)
                        ims.append({'top': box[1], 'col': colname(cols, (box[0] + box[2]) / 2 if box[2] - box[0] < 250 else box[0] + 30), 'f': f, 'box': box})
                rows.append({'page': pno, 'top': top, 'lines': lines, 'full': lines_of(band),
                             'tables': [{'top': b[1], 'rows': [[(c or '').replace('\n', ' ') for c in rr] for rr in d]} for b, d in tabs],
                             'images': ims})
            return rows

NUMQ = re.compile(r'^(\d{1,3})\s*[.)]\s*(.*)$')

def parse(sec, rows):
    items, cur, heading, case = [], None, '', None
    RNG = re.compile(r'^\(?(\d{1,3})\s*(?:[-–]|to)\s*(\d{1,3})\b\)?[.):]?\s*')
    for r in rows:
        L = r['lines']
        num = None
        # instruction row heading a range of items ("86-90. True or false: Shade A if ...", often with a table)
        lead = (L['num'][0]['text'] if 'num' in L else (L.get('q') or [{'text': ''}])[0]['text'])
        m = RNG.match(lead)
        fl = r['full'][0]['text'] if r['full'] else ''
        m2 = re.match(r'^\(?(?:For|Refer to the table above for) (?:numbers|items|nos?\.?)\s*(\d{1,3})\s*(?:[-–]|to)\s*(\d{1,3})\b\)?\s*[.:]?\s*', fl, re.I)
        own = m2 and 'num' in L and re.fullmatch(r'\d{1,3}[.)]?', L['num'][0]['text'].strip()) and int(m2.group(1)) <= int(re.match(r'\d+', L['num'][0]['text']).group()) <= int(m2.group(2)) and L.get('q')
        if own:            # a question of the range is in the same row, under the instruction: split at the blank line
            q = L['q']; gaps = [b['top'] - a['top'] for a, b in zip(q, q[1:])]
            at = max(range(len(gaps)), key=gaps.__getitem__) + 1 if gaps and max(gaps) > 1.4 * sorted(gaps)[(len(gaps) - 1) // 2] else 0
            if not at: print(f"CHECK {sec['sec']}-{L['num'][0]['text'].strip()}: the instruction \"{m2.group(0).strip()}\" was left in the question; see that its choices are right")
            else:
                case = {'lo': int(m2.group(1)), 'hi': int(m2.group(2)), 'text': ' '.join(l['text'] for l in q[:at]), 'tables': [], 'images': []}
                r = dict(r, lines=dict(L, q=q[at:])); L = r['lines']
            m2 = None
        if m2 and not m:   # full-width case row: "For numbers 31-33  A 10-year-old ..."
            txt = ' '.join(l['text'] for l in r['full'])
            case = {'lo': int(m2.group(1)), 'hi': int(m2.group(2)), 'text': txt[m2.end():].strip() if txt.startswith(fl) else txt,
                    'tables': r['tables'], 'images': r['images']}
            continue
        if m and sec.get('pair_rows') and int(m.group(2)) == int(m.group(1)) + 1 and any(k in L for k in ('a', 'at')):
            # a matching pair "31-32" answered on one row ("A&B"): one item, numbered by its first number
            L = dict(L); key = 'num' if 'num' in L else 'q'
            L[key] = [dict(L[key][0], text=str(int(m.group(1))) if key == 'num' else RNG.sub('', L[key][0]['text'], 1),
                           html=str(int(m.group(1))) if key == 'num' else RNG.sub('', L[key][0].get('html', L[key][0]['text']), 1))] + L[key][1:]
            if key == 'q': L['num'] = [{'text': str(int(m.group(1))), 'html': str(int(m.group(1)))}]
            r = dict(r, lines=L); m = None
        if m and int(m.group(1)) < int(m.group(2)) <= int(m.group(1)) + 30:
            txt = ' '.join(l['text'] for l in r['full'])
            case = {'lo': int(m.group(1)), 'hi': int(m.group(2)), 'text': RNG.sub('', txt, 1).strip(),
                    'tables': r['tables'], 'images': r['images']}
            continue
        if 'num' in L:
            m = re.match(r'^(\d{1,3})\b', L['num'][0]['text'])
            if m: num = int(m.group(1))
        q = L.get('q', [])
        if num is None and q:
            m = NUMQ.match(q[0]['text'])
            if m and not re.match(r'^\d+\s*[.)]\s*\d', q[0]['text']) and not q[0]['text'].startswith('0'): num = int(m.group(1))   # "01. Preop…" = lecture list in a header
        if num is not None and q:   # strip the duplicated "N." at the start of the stem
            m = NUMQ.match(q[0]['text'])
            if m and int(m.group(1)) == num:
                q[0] = dict(q[0], text=m.group(2)); q[0]['html'] = re.sub(r'^(<b>)?\s*\d{1,3}\s*[.)]\s*', r'\1', q[0]['html'])
        alltext = ' '.join(l['text'] for v in L.values() for l in v)
        has_ans = any(k in L for k in ('a', 'at'))
        if num is None and not has_ans and cur is None or (num is None and len(alltext) < 60 and not has_ans and not r['tables'] and not r['images']
                                                           and re.match(r'^[A-Z0-9 :&,.\-–]+$|^PS\d|^CLUSTER|^FOR MULTIPLE|^QUESTION', alltext.strip())):
            heading = alltext.strip() or heading
            if num is None and (cur is None or re.match(r'^(QUESTION|# |ITEM)', alltext.strip())): continue
            if cur is not None and alltext.strip() and re.match(r'^[A-Z0-9 :&,.\-–]+$|^PS\d|^CLUSTER', alltext.strip()):
                continue
        if num is not None:
            cur = {'sec': sec['sec'], 'n': num, 'heading': heading, 'q': [], 'r': [], 'a': [], 'at': [], 'tables': [], 'images': [], 'pages': []}
            if case and case['lo'] <= num <= case['hi']: cur['case'] = case
            items.append(cur)
        if cur is None: continue
        cur['pages'].append(r['page'])
        for k in ('q', 'r', 'a', 'at'):
            add = [dict(l, page=r['page']) for l in L.get(k, [])]
            if k == 'q':   # an instruction line for the next range inside this item's question cell
                for i, l in enumerate(add):
                    m = RNG.match(l['text'])
                    if i and m and int(m.group(1)) == cur['n'] + 1 and int(m.group(1)) < int(m.group(2)) <= int(m.group(1)) + 30:
                        case = {'lo': int(m.group(1)), 'hi': int(m.group(2)),
                                'text': RNG.sub('', ' '.join(x['text'] for x in add[i:]), 1).strip(), 'tables': [], 'images': []}
                        add = add[:i]; break
            cur[k] += add
        cur['tables'] += [dict(t, page=r['page']) for t in r['tables']]
        cur['images'] += [dict(i, page=r['page']) for i in r['images']]
    return items

CH = re.compile(r'^([A-Ha-h])\s*[.)]\s*(.*)$')

def split_q(qlines, sec):
    stem, ch, related = [], [], False
    texts = [l['text'].strip() for l in qlines]
    for i, l in enumerate(qlines):
        t = l['text'].strip()
        if re.match(r'^Related questions', t, re.I): related = True
        if related: continue
        m = CH.match(t)
        if not m and ch and len(ch) < 7:      # "B Atelectasis": the period is missing; no "B." comes later, but a "C." does
            here, after = 'ABCDEFGH'[len(ch)], 'ABCDEFGH'[len(ch) + 1]
            if re.match(here + r'\s+\S', t) and not any(re.match(here + r'\s*[.)]', x) for x in texts[i + 1:]) and any(re.match(after + r'\s*[.)]', x) for x in texts[i + 1:]): m = re.match(r'(\w)\s+(.*)$', t)
        if m and (ch or stem) and not (ch == [] and len(m.group(2)) > 0 and m.group(1).lower() not in 'ae'):
            ch.append(m.group(2)); continue
        if ch: ch[-1] += ' ' + t
        else: stem.append(t)
    return ' '.join(stem).strip(), [c.strip() for c in ch]

def answer_below(qlines):
    """section setting "answer_below_stem": the question is bold and its answer is typed under it in plain text.
    Returns (question lines, answer text), or (all lines, '') when the cell is not built that way."""
    k = len(qlines)
    while k and '<b>' not in qlines[k - 1]['html']: k -= 1
    return (qlines[:k], ' '.join(l['text'].strip() for l in qlines[k:]).strip()) if k else (qlines, '')

def blocks_of(item):
    out, dropped = [], []
    ev = [(l['page'], l['top'], 'l', l) for l in item['r']] + [(t['page'], t['top'], 't', t) for t in item['tables']] + \
         [(i['page'], i['top'], 'i', i) for i in item['images'] if i['col'] == 'r']
    ev.sort(key=lambda e: (e[0], e[1]))
    last = None
    for page, top, kind, x in ev:
        if kind == 't':
            out.append({'k': 'table', 'rows': x['rows']}); last = None; continue
        if kind == 'i':
            out.append({'k': 'diag', 'f': x['f'], 'text': os.path.basename(x['f'])}); last = None; continue
        t, h = x['text'].strip(), x['html'].strip()
        if is_cite(t): dropped.append(t); continue
        first = t[:1]
        lead = re.match(r'^((?:<b>)?)\s*([●•○■➤▪◦])\s*', h)
        if first in MARK:
            body = re.sub(r'^((?:<b>)?)\s*[●•○■➤▪◦]\s*', r'\1', h)
            out.append({'k': 'bul', 't': body, 'lvl': MARK[first], 'x': x['x0']}); last = out[-1]; last['_bot'] = x['bottom']; last['_pg'] = page; continue
        gap_ok = last is not None and last.get('_pg') == page and top - last['_bot'] < 1.2 * x['size'] + 4
        if last is not None and gap_ok and last['k'] == 'bul' and x['x0'] > last['x'] + 3:
            last['t'] += ' ' + h; last['_bot'] = x['bottom']; continue
        if last is not None and gap_ok and last['k'] == 'para' and len(last.get('_lastline', '')) > 40 and abs(x['x0'] - last['x']) < 25 \
                and not re.match(r'^([a-hA-H0-9]{1,2}[.)]|[★✤❐♥📗])', t):
            last['t'] += ' ' + h; last['_bot'] = x['bottom']; last['_lastline'] = t; continue
        out.append({'k': 'para', 't': h, 'x': x['x0'], '_bot': x['bottom'], '_pg': page, '_lastline': t}); last = out[-1]
    for b in out:
        for k in ('x', '_bot', '_pg', '_lastline'): b.pop(k, None)
        if 't' in b: b['t'] = re.sub(r'\s+', ' ', b['t']).replace('</b> <b>', ' ').strip()
    return out, dropped

def letter_from_text(at, ch):
    if not ch or not at: return ''
    best = max(range(len(ch)), key=lambda i: SequenceMatcher(None, at.lower(), ch[i].lower()).ratio())
    r = SequenceMatcher(None, at.lower(), ch[best].lower()).ratio()
    return 'ABCDEFGH'[best] if r > 0.55 or at.lower() in ch[best].lower() or ch[best].lower() in at.lower() else ''

for sec in SECS:
    if only and sec['sec'] not in only: continue
    rows = process(sec)
    raw = parse(sec, rows)
    res = []
    for it in raw:
        below = ''
        if sec.get('answer_below_stem'): it['q'], below = answer_below(it['q'])
        stem, ch = split_q(it['q'], sec)
        a_txt = ' '.join(l['text'] for l in it['a']).strip()
        at_txt = ' '.join(l['text'] for l in it['at']).strip() or below
        ans = ''
        tok = [t for t in a_txt.replace('.', ' ').split() if re.fullmatch(r'[A-Ea-e]', t)]
        if tok: ans = tok[0].upper()
        elif a_txt and ch: ans = letter_from_text(a_txt, ch)
        if not ans and re.fullmatch(r'[A-Ea-e]\.?', at_txt): ans = at_txt[0].upper(); at_txt = ''
        anstext = ''
        if ans and ch and 'ABCDE'.index(ans) < len(ch): anstext = ch['ABCDE'.index(ans)]
        if not ans and at_txt:
            ans = letter_from_text(at_txt, ch)
            anstext = ch['ABCDEFGH'.index(ans)] if ans else at_txt
        blocks, dropped = blocks_of(it)
        res.append({'sec': it['sec'], 'n': it['n'], 'heading': it['heading'], 'stem': stem, 'ch': ch, 'ans': ans, 'anstext': anstext,
                    'a_raw': a_txt, 'at_raw': at_txt, 'blocks': blocks, 'refs': dropped,
                    'images': [i['f'] for i in it['images'] if i['col'] == 'q'], 'pages': sorted(set(it['pages'])),
                    'case': ({'text': it['case']['text'], 'tables': [t['rows'] for t in it['case']['tables']],
                              'images': [i['f'] for i in it['case']['images']]} if it.get('case') else None)})
    # two questions printed in one table row: "...last choice 15. next stem" inside a choice
    fixed = []
    for x in res:
        fixed.append(x)
        for ci, c in enumerate(x['ch']):
            m = re.search(r'\s(\d{1,3})\.\s+(\S.*)$', c)
            if m and int(m.group(1)) == x['n'] + 1 and len(x['ch']) > ci + 2:
                nxt = dict(x, n=x['n'] + 1, stem=m.group(2), ch=x['ch'][ci + 1:], blocks=[], refs=[], images=[], split_from=x['n'])
                x['ch'] = x['ch'][:ci] + [c[:m.start()].strip()]
                toks = [t for t in x['a_raw'].replace('.', ' ').split() if re.fullmatch(r'[A-Ea-e]', t)]
                x['ans'] = toks[0].upper() if toks else x['ans']
                nxt['ans'] = toks[1].upper() if len(toks) > 1 else ''
                for y in (x, nxt):
                    i = 'ABCDE'.find(y['ans'])
                    y['anstext'] = y['ch'][i] if 0 <= i < len(y['ch']) else ''
                fixed.append(nxt)
                break
    res = fixed
    json.dump(res, open(os.path.join(OUT, f"raw_{sec['sec']}.json"), 'w'), indent=1, ensure_ascii=False)
    nums = [x['n'] for x in res]
    gaps = [n for n in range(1, max(nums) + 1) if n not in nums] if nums else []
    dup = sorted({n for n in nums if nums.count(n) > 1})
    print(f"{sec['sec']}: {len(res)} items, nums {min(nums) if nums else '-'}..{max(nums) if nums else '-'} gaps {gaps[:20]} dups {dup[:20]} "
          f"noans {[x['n'] for x in res if not x['ans'] and not x['anstext']][:15]} nochoice {len([x for x in res if not x['ch']])}")
    glued = [x['n'] for x in res if not x['ch'] and not x['ans'] and not x['anstext'] and re.search(r'\?\s+\S', x['stem'])]
    if glued: print(f'   {glued}: text after the question mark and no choices or key — look at the page. If the answer is typed under a bold question, set "answer_below_stem": true')
