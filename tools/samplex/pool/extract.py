"""Extract every item of a typed three-column samplex (QUESTION | RATIONALIZATION | ANS).

    python3 extract.py config.json

Writes <work>/items.json: one record per item with stem, choices, key, topic, question
images and the rationale as ordered blocks (star, bul, why, para, table, diag) plus the
italic takeaway ("pearl") and the trans reference ("src"). Full-width rows that span all
three columns and head a range of items ("CASE 1 (for numbers 16-19): ...", "MATCHING TYPE
(for numbers 99-100). ...") are lifted out whole and attached to every item in their range
as a "case" field, so the shared vignette prints above each of its questions.
Prints anything suspicious:
numbering gaps, odd choice counts, missing keys or rationale parts, unassigned topics.
Fix problems by changing config.json (or this script), never by editing items.json.

Several PDFs: set "sources" in config.json to a list of {"pdf": ..., "skip_pages": [...],
"layout": {overrides}, "set_header_regex": ...}; anything left out falls back to the
top-level values. A set that appears in more than one PDF (e.g. an old batch re-printed in
a newer compilation) is taken from the FIRST PDF listed; its other copies are only used to
cross-check keys and choices ("KEY CHECK" lines).
"""
import sys, re, json, html, subprocess, os, collections
import pdfplumber
import corrections
from PIL import Image
from common import load_config, wpath, dump_json, fix_text, same_question

cfg = load_config()
L = cfg['layout']
PDF = cfg.get('pdf')
QMAX, RMAX = L['q_col_max_x'], L['r_col_max_x']
TOP, BOT = L['body_top'], L['body_bottom']
BS = L['body_size']
def is_body(s): return BS[0] < s < BS[1]
def within(x, r): return r[0] < x < r[1]
DIAG = wpath(cfg, 'diag'); IMG = wpath(cfg, 'img')
os.makedirs(DIAG, exist_ok=True); os.makedirs(IMG, exist_ok=True)
set_re = re.compile(cfg['set_header_regex'])

def col(x): return 'Q' if x < QMAX else ('R' if x < RMAX else 'A')
def isbold(w): return 'Bold' in w['fontname']
def isital(w): return 'Italic' in w['fontname'] or 'Oblique' in w['fontname']
def runs_html(ws):
    out, cur, buf = [], None, []
    for w in ws:
        b = isbold(w)
        if b != cur and buf:
            t = html.escape(' '.join(buf)); out.append(f'<b>{t}</b>' if cur else t); buf = []
        cur = b; buf.append(w['text'])
    if buf:
        t = html.escape(' '.join(buf)); out.append(f'<b>{t}</b>' if cur else t)
    s = re.sub(r'\s+([,.;:)])', r'\1', ' '.join(out))
    return re.sub(r'\( ', '(', s)
def plain_ws(ws): return re.sub(r'\( ', '(', re.sub(r'\s+([,.;:)])', r'\1', ' '.join(w['text'] for w in ws)))
def crop(pi, bbox, fn, fmt='png'):
    sc = 200 / 72
    subprocess.run(['pdftoppm', f'-{fmt}', '-r', '200', '-f', str(pi), '-l', str(pi),
                    '-x', str(int(bbox[0] * sc)), '-y', str(int(bbox[1] * sc)),
                    '-W', str(int((bbox[2] - bbox[0]) * sc)), '-H', str(int((bbox[3] - bbox[1]) * sc)),
                    '-singlefile', PDF, fn], check=True)
    return fn + ('.png' if fmt == 'png' else '.jpg')

GRP_RE = re.compile(r'^(MATCHING TYPE|TRUE OR FALSE|QUANTITATIVE (COMPARISON|RELATIONSHIPS?|ANALYSIS))\b')
def gstar(g):
    b = next((b for b in g['blocks'] if b['k'] == 'star'), None)
    return re.sub(r'\s+', ' ', ' '.join(b['t'])).strip() if b else ''
def gnums(g):
    return [int(x) for x in re.findall(r'(?:^|·)\s*(\d+)\s*–', re.sub(r'<[^>]+>', '', gstar(g)))]
group_problems = []
def split_group(g):
    """Give every member of a grouped row its own key, ★ answer, '#N' rationale part, plus the shared blocks."""
    st = re.sub(r'<[^>]+>', '', gstar(g))
    parts = {int(a): b.strip() for a, b in re.findall(r'(?:^|·)\s*(\d+)\s*–\s*(.*?)(?=\s*·\s*\d+\s*–|$)', st)}
    mems = g['members']; ids = [f"{m['tag']}-{m['n']}" for m in mems]
    if sorted(parts) != [m['n'] for m in mems]: group_problems.append(f"GROUP {g['tag']} {ids}: ★ line lists {sorted(parts)}")
    if len(g['gans']) != len(mems): group_problems.append(f"GROUP {g['tag']} {ids}: {len(g['gans'])} keys {g['gans']}")
    first_star = next((i for i, b in enumerate(g['blocks']) if b['k'] == 'star'), None)
    own = {m['n']: [] for m in mems}; shared = []; curm = None
    for i, b in enumerate(g['blocks']):
        if i == first_star: continue
        if b.get('m') is not None:
            curm = b['m'] if b['m'] in own else None
            if curm is None: group_problems.append(f"GROUP {g['tag']} {ids}: part #{b['m']} has no member")
            (own[curm] if curm else shared).append(b); continue
        if b['k'] in ('why', 'bul') and curm: own[curm].append(b); continue
        if b['k'] == 'para' and curm and own[curm] and own[curm][-1]['k'] == 'para' and False: continue
        curm = None; shared.append(b)
    for k, m in enumerate(mems):
        m['ans'] = g['gans'][k] if k < len(g['gans']) else None
        if not m['ch']: m['ch'] = list(g['ch'])
        if not own[m['n']] and len(mems) > 0: group_problems.append(f"GROUP {m['tag']}-{m['n']}: no #{m['n']} rationale part")
        m['blocks'] = ([{'k': 'star', 't': [parts.get(m['n'], '')]}] if parts.get(m['n']) else []) + json.loads(json.dumps(own[m['n']] + shared))
        for b in m['blocks']: b.pop('m', None)
        m['pearl'] = list(g['pearl']); m['src'] = list(g['src']); m['images'] = list(g['images'])
        m['case'] = ' '.join(g['stem']); m['qextra'] += g['qextra']
        m['group_ids'] = ids; m.pop('grp', None)
items = []; key_checks = []
def extract_pdf(src):
    """Extract one PDF; returns its items. Layout values can be overridden per source."""
    global L, PDF, QMAX, RMAX, TOP, BOT, BS, set_re, SRCNAME
    SRCNAME = re.sub(r'\W+', '_', os.path.splitext(os.path.basename(src['pdf']))[0])[:30]
    L = {**cfg['layout'], **src.get('layout', {})}; PDF = src['pdf']
    QMAX, RMAX = L['q_col_max_x'], L['r_col_max_x']; TOP, BOT = L['body_top'], L['body_bottom']; BS = L['body_size']
    set_re = re.compile(src.get('set_header_regex', cfg['set_header_regex']))
    out = []; cur = None; batch = None; section = None; pend_case = []; grp = None; groups = []; gcount = 0
    pdf = pdfplumber.open(PDF)
    for pi, p in enumerate(pdf.pages, start=1):
        if pi in src.get('skip_pages', cfg.get('skip_pages', [])): continue
        ws = p.extract_words(extra_attrs=['size', 'fontname', 'non_stroking_color'])
        # ---- full-width shared rows ("CASE 1 (for numbers 16–19): ...", "MATCHING TYPE (for numbers 99–100). ...")
        #      span all three columns; lift them out whole and attach them to the items in their range as 'case'.
        heads = [w for w in ws if w['x0'] < L['item_num_max_x'] and isbold(w) and w['text'] in ('CASE', 'MATCHING')]
        for h in sorted(heads, key=lambda w: w['top']):
            if h not in ws: continue
            nxt = [w['top'] for w in ws if w['top'] > h['top'] + 3 and w['x0'] < L['item_num_max_x'] and is_body(w['size'])
                   and (re.match(r'^\d+\.$', w['text']) or w['text'].startswith(L['topic_marker']))]
            y1 = min(nxt) - 5 if nxt else BOT
            band = [w for w in ws if h['top'] - 2 <= w['top'] < y1]
            bl = []
            for w in sorted(band, key=lambda w: (w['top'], w['x0'])):
                if bl and abs(bl[-1][0]['top'] - w['top']) < 2.6: bl[-1].append(w)
                else: bl.append([w])
            htm = ' '.join(runs_html(sorted(b, key=lambda w: w['x0'])) for b in bl)
            m = re.search(r'for numbers (\d+)\s*[–-]\s*(\d+)', plain_ws([w for b in bl for w in b]))
            if m:
                pend_case.append({'pg': pi, 'lo': int(m.group(1)), 'hi': int(m.group(2)), 'html': htm})
                ws = [w for w in ws if w not in band]
        dots = [o for o in p.curves + p.rects if within(o['x0'], L['bullet_dot_x']) and o['width'] < 3.3 and o['height'] < 3.3]
        special = []
        # ---- rationale tables: real grids only (>=2 rows, >=2 columns); single-cell frames are diagram panels
        for t in p.find_tables():
            if not (t.bbox[0] > QMAX - 5 and t.bbox[2] < RMAX + 4): continue
            if len(t.rows) < 2 or max(len([c for c in r.cells if c]) for r in t.rows) < 2: continue
            rows = []
            for r in t.rows:
                cells = []
                for cb in r.cells:
                    if cb is None: continue
                    cw = [w for w in ws if cb[0] - 1 <= w['x0'] < cb[2] and cb[1] - 1 <= w['top'] < cb[3]]
                    cw.sort(key=lambda w: (round(w['top']), w['x0']))
                    cells.append(runs_html(cw))
                rows.append(cells)
            special.append({'kind': 'table', 'bbox': t.bbox, 'rows': rows})
        def inbox(w, b, pad=1): return b[0] - pad <= w['x0'] <= b[2] + pad and b[1] - pad <= w['top'] <= b[3] + pad
        # ---- drawn diagrams: clusters of non-body words in the rationale column + the vector art around them
        orph = []
        for w in ws:
            if not (QMAX < w['x0'] < RMAX) or w['top'] < TOP or w['top'] > BOT: continue
            if any(inbox(w, s['bbox']) for s in special): continue
            if is_body(w['size']): continue
            if (within(w['size'], L['pearl_size']) or within(w['size'], L['src_size'])) and isital(w): continue
            if 'warn_size' in L and within(w['size'], L['warn_size']): continue    # ⚠ notes: kept as text
            if w['text'] == '★' and within(w['size'], L['pearl_size']): continue   # star glyph of an italic takeaway line
            orph.append(w)
        orph.sort(key=lambda w: w['top']); clus = []
        for w in orph:
            if clus and w['top'] - clus[-1][-1]['top'] < 30: clus[-1].append(w)
            else: clus.append([w])
        gfx = [o for o in p.curves + p.lines + p.rects if o['x0'] > QMAX + 2 and o['x1'] < RMAX - 1 and o['width'] < 340
               and o['height'] < 220 and not (o['width'] < 3.3 and o['height'] < 3.3) and not (o['height'] < 1.5 and o['width'] < 10)]
        others = [w for w in ws if QMAX < w['x0'] < RMAX and TOP < w['top'] < BOT and w not in orph
                  and not any(inbox(w, s['bbox']) for s in special)]
        diags = []
        for c in clus:
            if len(c) < 6: continue
            y0 = min(w['top'] for w in c) - 3; y1 = max(w['bottom'] for w in c) + 3
            for _ in range(3):
                for o in gfx:
                    if o['bottom'] > y0 - 2 and o['top'] < y1 + 2 and not any(o['top'] >= s['bbox'][1] - 1 and o['bottom'] <= s['bbox'][3] + 1 for s in special):
                        y0 = min(y0, o['top']); y1 = max(y1, o['bottom'])
            cmin = min(w['top'] for w in c); cmax = max(w['top'] for w in c)
            below = [w['top'] for w in others if w['top'] > cmax]; above = [w['bottom'] for w in others if w['bottom'] < cmin]
            if below: y1 = min(y1, min(below) - 4)
            if above: y0 = max(y0, max(above) + 2)
            diags.append({'kind': 'diag', 'bbox': (QMAX + 1, y0 - 2, RMAX, y1 + 2), 'text': ' '.join(w['text'] for w in c)})
        for im in p.images:
            if QMAX - 2 < im['x0'] and im['x1'] < RMAX + 2 and TOP - 20 < im['top'] < BOT and im['width'] > 20 and im['height'] > 20:
                diags.append({'kind': 'diag', 'bbox': (QMAX + 1, im['top'] - 2, RMAX, im['bottom'] + 2), 'text': '[picture]'})
        merged = []
        for s in sorted(diags, key=lambda s: s['bbox'][1]):      # a title cluster and its body can come out split
            if merged and s['bbox'][1] - merged[-1]['bbox'][3] < 45:
                m = merged[-1]; m['bbox'] = (m['bbox'][0], min(m['bbox'][1], s['bbox'][1]), m['bbox'][2], max(m['bbox'][3], s['bbox'][3])); m['text'] += ' ' + s['text']
            else: merged.append(s)
        special += merged
        # ---- question-column images (auscultograms, radiographs, echo frames)
        for im in p.images:
            if im['x0'] < QMAX and TOP - 20 < im['top'] < BOT:
                special.append({'kind': 'qimg', 'bbox': (im['x0'], im['top'], im['x1'], im['bottom'])})
        ws = [w for w in ws if not (QMAX < w['x0'] < RMAX and any(s['kind'] in ('table', 'diag') and inbox(w, s['bbox'], 0.5) for s in special))]
        # ---- group words into lines per column
        lines = []
        for w in sorted(ws, key=lambda w: (w['top'], w['x0'])):
            c = col(w['x0'])
            if w['text'].startswith(L['topic_marker']) and w['x0'] < L['topic_marker_max_x']: c = 'T'
            for Ln in lines:
                if abs(Ln['top'] - w['top']) < 2.6 and (Ln['c'] == c or Ln['c'] == 'T'):
                    Ln['ws'].append(w); break
            else:
                lines.append({'c': c, 'top': w['top'], 'ws': [w]})
        for Ln in lines:
            Ln['ws'].sort(key=lambda w: w['x0'])
            Ln['key'] = Ln['top'] + (3.5 if Ln['c'] == 'R' else 1 if Ln['c'] == 'A' else 0)   # the star glyph sits a little above the item number
        for s in special:
            lines.append({'c': 'S', 'top': s['bbox'][1], 'key': s['bbox'][1] + (0 if s['kind'] == 'qimg' else 3.5), 'ws': [], 's': s})
        lines.sort(key=lambda Ln: Ln['key'])
        for Ln in lines:
            if Ln['c'] == 'S':
                if cur is None: continue
                s = Ln['s']
                if s['kind'] == 'table': cur['blocks'].append({'k': 'table', 'rows': s['rows']})
                elif s['kind'] == 'diag':
                    n = sum(1 for b in cur['blocks'] if b['k'] == 'diag')
                    cur['blocks'].append({'k': 'diag', 'f': crop(pi, s['bbox'], f"{DIAG}/{SRCNAME}_{cur['tag']}-{cur['n']}_{n}"), 'text': s['text']})
                else:
                    n = len(cur['images'])
                    f = crop(pi, s['bbox'], f"{IMG}/{SRCNAME}_{cur['tag']}-{cur['n']}_{n}")
                    jf = f[:-4] + '.jpg'; Image.open(f).convert('RGB').save(jf, quality=82, optimize=True); os.remove(f)
                    cur['images'].append(jf)
                continue
            ws_ = Ln['ws']; w0 = ws_[0]; txt = plain_ws(ws_)
            colr = w0.get('non_stroking_color')
            white = isinstance(colr, (tuple, list)) and len(colr) >= 3 and min(colr[:3]) > 0.95
            # a long heading runs on into the next column: match the whole printed row, not only this column's part
            m = w0['x0'] < L['set_header_max_x'] and set_re.match(plain_ws(sorted((w for w in ws if abs(w['top'] - Ln['top']) < 2.6), key=lambda w: w['x0'])))
            if m:
                batch = m.group(1); assert batch in cfg['_tag'], f'set {batch} is not in config "sets"'; continue
            if Ln['c'] == 'T':
                section = re.sub('^' + re.escape(L['topic_marker']) + r'\s*', '', txt).strip(); continue
            if white or Ln['top'] < TOP or Ln['top'] > BOT: continue
            size = round(w0['size'], 1)
            if Ln['c'] == 'Q':
                # ---- grouped rows (pharma TGC): one row holds several numbered items under a shared instruction
                #      ("MATCHING TYPE:", "TRUE OR FALSE:", "QUANTITATIVE COMPARISON:"), with a combined ★ line
                #      "7 – X · 8 – Y", stacked keys, "#N:" rationale parts and shared choices at the end.
                if (GRP_RE.match(txt) or (cur is not None and cur['ch'] and isbold(w0) and not re.match(r'^\d+\.$', w0['text']) and not set_re.match(txt) and not txt.startswith('BATCH'))) and w0['x0'] < L['item_num_max_x'] and is_body(size):
                    gcount += 1
                    cur = grp = {'group': True, 'set': batch, 'tag': cfg['_tag'][batch], 'n': f'g{gcount}', 'section': section, 'page': pi,
                                 'stem': [runs_html(ws_)], 'ch': [], 'ans': None, 'blocks': [], 'pearl': [], 'src': [], 'images': [], 'qextra': [],
                                 'members': [], 'gans': [], 'mem': None}
                    groups.append(grp); continue
                if grp is not None and cur is grp:
                    starnums = gnums(grp)
                    if re.match(r'^\d+\.$', w0['text']) and w0['x0'] < L['item_num_max_x'] and is_body(size):
                        _n = int(w0['text'][:-1])
                        if _n in starnums or (not starnums and not grp['ch']):
                            m = {'set': batch, 'tag': cfg['_tag'][batch], 'n': _n, 'section': section, 'page': pi,
                                 'stem': [plain_ws(ws_[1:])], 'ch': [], 'ans': None, 'blocks': [], 'pearl': [], 'src': [], 'images': [], 'qextra': [], 'grp': grp}
                            grp['members'].append(m); grp['mem'] = m; out.append(m); continue
                        if grp['ch'] or (starnums and _n == max(starnums) + 1):
                            grp = None; cur = None   # group over: fall through to a normal item
                        else:
                            (grp['mem'] or grp)['stem'].append(txt); continue
                    else:
                        if re.match(r'^[A-E]\.$', w0['text']) and within(w0['x0'], L['choice_x']):
                            grp['ch'].append(plain_ws(ws_[1:])); continue
                        if not is_body(size): grp['qextra'].append(txt); continue
                        if grp['ch']:
                            if w0['x0'] > L['choice_x'][0]: grp['ch'][-1] += ' ' + txt
                            else: grp['qextra'].append(txt)
                        elif grp['mem']: grp['mem']['stem'].append(txt)
                        else: grp['stem'].append(runs_html(ws_))
                        continue
                if re.match(r'^\d+\.$', w0['text']) and w0['x0'] < L['item_num_max_x'] and is_body(size) and not (cur and not cur['ch'] and int(w0['text'][:-1]) != cur['n'] + 1):
                    _n = int(w0['text'][:-1])
                    eff = next((k for lo, hi, k in cfg.get('set_ranges', {}).get(batch, []) if lo <= _n <= hi), batch)
                    cur = {'set': eff, 'tag': cfg['_tag'][eff], 'n': int(w0['text'][:-1]), 'section': section, 'page': pi,
                           'stem': [plain_ws(ws_[1:])], 'ch': [], 'ans': None, 'blocks': [], 'pearl': [], 'src': [], 'images': [], 'qextra': []}
                    cs = [c for c in pend_case if c['lo'] <= cur['n'] <= c['hi'] and 0 <= pi - c['pg'] <= 4]
                    if cs: cur['case'] = cs[-1]['html']
                    out.append(cur); continue
                if cur is None: continue
                if re.match(r'^[A-E]\.$', w0['text']) and within(w0['x0'], L['choice_x']):
                    cur['ch'].append(plain_ws(ws_[1:])); continue
                if not is_body(size): cur['qextra'].append(txt); continue
                if cur['ch']:
                    if w0['x0'] > L['choice_x'][0]: cur['ch'][-1] += ' ' + txt
                    else: cur['qextra'].append(txt)
                else: cur['stem'].append(txt)
            elif Ln['c'] == 'A':
                if cur is None: continue
                if cur.get('group'): cur['gans'] += txt.split(); continue
                if re.fullmatch(r'[A-E]|TRUE|FALSE', txt) and not cur['ans']: cur['ans'] = txt
                else: cur.setdefault('ans_extra', []).append(txt)
            else:
                if cur is None: continue
                x = w0['x0']
                if is_body(size):
                    if w0['text'] == '★' and not cur.get('group') and not cur['blocks'] and re.match(r'(\d+)\s*–', plain_ws(ws_[1:])) \
                            and int(re.match(r'(\d+)', plain_ws(ws_[1:])).group(1)) == cur['n']:
                        # a grouped row with no heading line: its first item carries the combined ★ line
                        gcount += 1
                        g = {'group': True, 'set': cur['set'], 'tag': cur['tag'], 'n': f'g{gcount}', 'section': cur['section'], 'page': pi,
                             'stem': [], 'ch': [], 'ans': None, 'blocks': [], 'pearl': [], 'src': [], 'images': [], 'qextra': [],
                             'members': [cur], 'gans': [cur['ans']] if cur['ans'] else [], 'mem': cur}
                        cur['ans'] = None; groups.append(g); cur = grp = g
                    if w0['text'] == '★':
                        cur['blocks'].append({'k': 'star', 't': [runs_html(ws_[1:])]}); continue
                    mm = re.match(r'#(\d+):\s*', txt)
                    if mm and cur.get('group'):
                        cur['blocks'].append({'k': 'para', 't': [re.sub(r'^(<b>)?#\d+:\s*', r'\1', runs_html(ws_)).replace('<b></b>', '')], 'm': int(mm.group(1))}); continue
                    if cur.get('group') and cur['blocks'] and cur['blocks'][-1].get('m') and (within(x, L['bullet_text_x']) or within(x, L['para_x'])) and not txt.startswith('Why not'):
                        cur['blocks'][-1]['t'].append(runs_html(ws_)); continue
                    if within(x, L['para_x']):
                        if txt.startswith('Why not the others'): cur['blocks'].append({'k': 'why', 't': [runs_html(ws_)]})
                        elif cur['blocks'] and cur['blocks'][-1]['k'] in ('why', 'para'): cur['blocks'][-1]['t'].append(runs_html(ws_))
                        else: cur['blocks'].append({'k': 'para', 't': [runs_html(ws_)]})
                        continue
                    if within(x, L['bullet_text_x']):
                        newb = any(abs(d['top'] - (Ln['top'] + 3.6)) < 3 for d in dots)
                        if newb or not cur['blocks'] or cur['blocks'][-1]['k'] not in ('star', 'bul'):
                            cur['blocks'].append({'k': 'bul', 't': [runs_html(ws_)]})
                        else: cur['blocks'][-1]['t'].append(runs_html(ws_))
                        continue
                    if within(x, L['star_cont_x']) and cur['blocks'] and cur['blocks'][-1]['k'] == 'star':
                        cur['blocks'][-1]['t'].append(runs_html(ws_)); continue
                    cur.setdefault('rother', []).append(txt)
                elif 'warn_size' in L and within(size, L['warn_size']):
                    if w0['text'] == '⚠' or not (cur['blocks'] and cur['blocks'][-1].get('warn')):
                        cur['blocks'].append({'k': 'para', 't': [runs_html(ws_)], 'warn': True})
                    else: cur['blocks'][-1]['t'].append(runs_html(ws_))
                elif within(size, L['pearl_size']) and w0['text'] == '★' and len(ws_) > 1 and isital(ws_[1]):
                    cur['pearl'].append(('★ ' if cur['pearl'] else '') + plain_ws(ws_[1:]))   # a takeaway line opens with a ★ glyph
                elif within(size, L['pearl_size']) and isital(w0) and within(x, L['para_x']):
                    gray = isinstance(colr, (tuple, list)) and len(colr) >= 3 and 0.3 < colr[0] < 0.9
                    if not gray: cur['pearl'].append(txt)
                elif within(size, L['src_size']) and isital(w0) and within(x, L['para_x']):
                    cur['src'].append(txt)


    for g in groups: split_group(g)
    for it in out: it['pdf'] = os.path.basename(PDF)
    return out

sources = cfg.get('sources') or [{'pdf': cfg['pdf']}]
for src in sources:
    if not os.path.isabs(src['pdf']): src['pdf'] = os.path.join(cfg['_base'], src['pdf'])
    got = extract_pdf(src)
    have = {(i['set'], i['n']) for i in items}
    for it in got:
        if (it['set'], it['n']) in have: key_checks.append(it)
        else: items.append(it)
    print(f"{os.path.basename(src['pdf'])}: {len(got)} items read, {sum(1 for i in got if (i['set'], i['n']) not in have)} new")

# ---- tidy, assign topics, report
def j(lst): return re.sub(r'\s+', ' ', ' '.join(lst)).strip()
problems = []
for it in items:
    it['id'] = f"{it['tag']}-{it['n']}"
    it['stem'] = fix_text(j(it['stem'])); it['ch'] = [fix_text(j([c])) for c in it['ch']]
    for rx in cfg.get('stem_cut', {}).get(it['id'], []): it['stem'] = re.sub(rx, '', it['stem']).strip()   # junk the samplex itself pasted into a stem
    if not it['ch']:      # choices printed inside the question's own lines (grouped rows, "T. True F. False")
        m = re.match(r'(.+?)\s+A\.\s+(.+?)\s+B\.\s+(.+?)\s+C\.\s+(.+?)(?:\s+D\.\s+(.+?))?(?:\s+E\.\s+(.+?))?$', it['stem'])
        tf = re.match(r'(.+?)\s+T\.\s*True\s+F\.\s*False$', it['stem'], re.I)
        if m: it['stem'], it['ch'] = m.group(1), [x for x in m.groups()[1:] if x]
        elif tf:
            it['stem'], it['ch'] = tf.group(1), ['True', 'False']
            if not it['ans'] and it.get('ans_extra') in (['T'], ['F']): it['ans'] = 'AB'['TF'.index(it.pop('ans_extra')[0])]
    for b in it['blocks']:
        if 't' in b: b['t'] = fix_text(j(b['t']))
        if 'rows' in b: b['rows'] = [[fix_text(c) for c in r] for r in b['rows']]
    it['pearl'] = fix_text(j(it['pearl'])); it['src'] = j(it['src'])
    it['star'] = next((b['t'] for b in it['blocks'] if b['k'] == 'star'), '')
    it['why'] = ' '.join(b['t'] for b in it['blocks'] if b['k'] == 'why')
    it['anstext'] = it['ch']['ABCDE'.index(it['ans'])] if it['ans'] in list('ABCDE') and len(it['ch']) > 'ABCDE'.index(it['ans']) else (it['ans'] or '')
    probe = f"{it['src']} || {it['section']}"
    it['topic'] = cfg['topic_overrides'].get(it['id'])
    if it['topic'] is None:
        it['topic'] = next((t for rx, t in cfg['topic_rules'] if re.search(rx, probe)), None)
    if it['topic'] is None: problems.append(f"NO TOPIC {it['id']}: {probe[:120]}")
    if len(it['ch']) not in (4, 5) and it['ans'] not in ('TRUE', 'FALSE'): problems.append(f"CHOICES {it['id']}: {len(it['ch'])}")
    if not it['ans']: problems.append(f"NO KEY {it['id']}")
    if it.get('ans_extra'): problems.append(f"EXTRA ANS TEXT {it['id']}: {it['ans_extra']}")
    if not it['star']: problems.append(f"NO ★ LINE {it['id']}")
    if not it['why']: problems.append(f"NO WHY-NOT {it['id']}")
    if it.get('rother'): problems.append(f"UNPLACED RATIONALE TEXT {it['id']}: {it['rother'][:2]}")
    if it['qextra']: problems.append(f"IGNORED QUESTION-COLUMN TEXT (not rendered — check it is not part of the stem) {it['id']}: {it['qextra'][:2]}")
    if re.search(r'BATCH|SHIFTING|TOPIC', it['stem'] + ' '.join(it['ch'])): problems.append(f"LEAKED HEADER? {it['id']}")
by = collections.defaultdict(list)
for it in items: by[it['set']].append(it['n'])
for s in cfg['_set_order']:
    ns = by.get(s, [])
    if not ns: problems.append(f'SET {s}: no items found'); continue
    gaps = [n for n in range(min(ns), max(ns) + 1) if n not in ns]; dup = [n for n, c in collections.Counter(ns).items() if c > 1]
    print(f'set {s}: {len(ns)} items ({min(ns)}..{max(ns)})' + (f'  GAPS {gaps}' if gaps else '') + (f'  DUPLICATES {dup}' if dup else ''))
first = {(i['set'], i['n']): i for i in items}
for k in key_checks:
    a = first[(k['set'], k['n'])]
    same_ch = [re.sub(r'\W', '', x).lower()[:20] for x in a['ch']] == [re.sub(r'\W', '', re.sub(r'\s+', ' ', x)).lower()[:20] for x in k['ch']]
    if a['ans'] != k['ans'] or not same_ch:
        problems.append(f"KEY CHECK {a['id']}: {a['pdf']} has {a['ans']}, {k['pdf']} has {k['ans']}" + ('' if same_ch else ' (choices differ)'))
    if not same_question(a['stem'], re.sub(r'\s+', ' ', ' '.join(k['stem']))):   # renumbered or another paper: dropping it would lose a question
        k['fate'] = 'same exam and number as another question'
        problems.append(f"DIFFERENT QUESTION, SAME NUMBER {a['id']}: {a['pdf']} {a['stem'][:70]!r} / {k['pdf']} {' '.join(k['stem'])[:70]!r}: give the second PDF's paper its own set")
if key_checks: print(f'{len(key_checks)} items appear in more than one PDF; their keys were cross-checked')
# ---- two items printed in one row with one shared rationale: the second gets the second key and a copy of the rationale
idx = {i['id']: i for i in items}
for a, b in cfg.get('shared_rows', []):
    A, B = idx[a], idx[b]
    if A.get('ans_extra') and not B['ans']:
        B['ans'] = A['ans_extra'][0]; A['ans_extra'] = A['ans_extra'][1:]
    B['blocks'] = json.loads(json.dumps(A['blocks'])); B['star'] = A['star']; B['why'] = A['why']; B['pearl'] = B['pearl'] or A['pearl']; B['src'] = B['src'] or A['src']
    B['shared_with'] = a; A['shared_with'] = b
    B['anstext'] = B['ch']['ABCDE'.index(B['ans'])] if B['ans'] in list('ABCDE') and len(B['ch']) > 'ABCDE'.index(B['ans']) else (B['ans'] or '')
    problems[:] = [p for p in problems if not (p.split(' ')[-1].rstrip(':') in (a, b) or f' {a}:' in p or f' {b}:' in p or p.endswith(' ' + b))]
    print(f'shared row {a} + {b}: keys {A["ans"]} / {B["ans"]}')
dump_json([{'id': f"{i['tag']}-{i['n']}", 'pdf': i['pdf'], 'page': i['page'], 'set': i['set'], 'n': i['n'], 'stem': i['stem'] if isinstance(i['stem'], str) else ' '.join(i['stem']),
            'fate': i.get('fate') or ('copy' if c else 'no topic' if i['topic'] is None else 'pooled' if i['topic'] else 'out of scope')} for c, l in ((0, items), (1, key_checks)) for i in l], wpath(cfg, 'read_log.json'))   # for receipt.py
items = [i for i in items if i['topic'] != 0]      # topic 0 = out of scope: listed by receipt.py
corrections.apply(cfg, items)
dump_json(items, wpath(cfg, 'items.json'))
nb = collections.Counter(b['k'] for it in items for b in it['blocks'])
print(f"{len(items)} items · {nb['bul']} bullets · {nb['table']} tables · {nb['diag']} diagrams · {sum(len(i['images']) for i in items)} question images")
problems = group_problems + problems
print('\n'.join(problems) if problems else 'no problems flagged')
