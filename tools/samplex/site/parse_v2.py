"""Parser for the full-rationale pooled bank layout (pooled-question-bank skill, Dec 2026 onwards).

Called by parse_bank.py when the PDF has the "QUESTION & CHOICES | RATIONALIZATION | ANS" header with a
"TOPIC 01 · NAME · N items" sub-row. It reads the page drawing as well as the text:

  * rows      = the question column's left border segments; a row split over pages is joined back
                (a row ends with its grey source-tag line);
  * question  = bold stem (+ "×N" pill), optional shaded case box, choices "A. …", question images;
  * rationale = ordered blocks, with bold/italic kept as <b>/<i>:
                note / warn boxes, ★ line, paragraphs ("Why not the others: …"), bullets (the drawn dots),
                tables (rebuilt from their cell rectangles, colspans included), diagrams (cropped to JPEG),
                "same as under TAG above" references (resolved to a copy of that table/diagram), the italic takeaway;
  * Also asked as = each version's stem → answer [TAG], or "[TAG] same question — what its rationale adds:",
                with that version's own ★ line, bullets, tables and diagrams;
  * answer    = the ANS column.

Item fields (on top of the legacy ones build_banks.py reads): case, blocks, also[].blocks / also[].same,
qimgs, fmt="v2". `rat` is the plain text of the main blocks (for the T/F and flag checks).
"""
import pdfplumber, logging, re, os, html, subprocess, collections

logging.disable(logging.WARNING)

GLYPHS = {'': '(', '': ')', '': '[', '': ']', '': '-', '': '–',
          '': '—', '': ':', '': '<', '': '>', '': '≥', '': '=',
          '': '+', '': '×', '': '~', '': '→', 'ˮ': '”', 'ʼ': '’',
          '': '-', '': '→', '': '×', '': '(', '': ')', '': '–', '': ':', '': '—',
          '': '=', '': '+', '': '−', '': '>'}
unmapped = collections.Counter()
TAG = r'[A-Z]{1,6}\d{0,4}-\d{1,4}[a-z]?'
TAG_RE = re.compile('^' + TAG + '$')
TOPIC_RE = re.compile(r'^TOPIC\s+(\d{1,2}(?:\.\d+)?[A-Za-z]?)\s*·\s*(.+?)\s*·\s*(\d+)\s+items?$')

# colours used by the bank's style.css (rounded to 2 decimals)
def C(rgb): return tuple(round(x, 2) for x in rgb)
HEAD_FILL = C((0.122, 0.372, 0.228))      # thead
SUB_FILL = C((0.894, 0.937, 0.91))        # topic sub-row
ROW_BORDER = C((0.749, 0.828, 0.776))     # table.qb td border
RT_BORDER = C((0.788, 0.726, 0.659))      # table.rt cell border
RT_TH = C((0.984, 0.89, 0.828))           # table.rt th fill
WHITE = (1.0, 1.0, 1.0)
WARN_FILL = C((1.0, 0.941, 0.925))
NOTE_FILL = C((0.933, 0.961, 0.941))
CASE_FILL = C((0.945, 0.957, 0.949))
TAGS_GREY = C((0.541, 0.541, 0.541))
T_GREY = C((0.467, 0.467, 0.467))         # .also .t  ([TAG])
SEE_GREY = C((0.333, 0.333, 0.333))
WHY_GREY = C((0.169, 0.169, 0.169))
PEARL_GREEN = C((0.09, 0.267, 0.169))


def col(o):
    v = o.get('non_stroking_color')
    if v is None: return None
    if isinstance(v, (int, float)): v = (v, v, v)
    if len(v) == 1: v = (v[0],) * 3
    if len(v) == 4:   # cmyk → rgb (not expected)
        c, m, y, k = v; v = ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    return C(v)


def near(a, b, tol=0.025):
    return a is not None and b is not None and all(abs(x - y) <= tol for x, y in zip(a, b))


def is_bold(fn): return any(k in fn for k in ('Bold', 'Black', 'Heavy', 'Semi'))
def is_ital(fn): return 'Italic' in fn or 'Oblique' in fn


def fix_chars(page):
    for c in page.chars:
        t = c['text']
        if t in GLYPHS: c['text'] = GLYPHS[t]
        elif 0xE000 <= ord(t[0]) <= 0xF8FF: unmapped[t] += 1
    return page.chars


# ---------------------------------------------------------------- words → lines → html
def words_in(page, x0, x1, t0, t1):
    out = []
    for w in page._W:
        cx = (w['x0'] + w['x1']) / 2
        if x0 <= cx < x1 and t0 - 0.5 <= w['top'] < t1 - 0.5: out.append(w)
    return out


def to_lines(ws, tol=2.4):
    lines = []
    for w in sorted(ws, key=lambda w: (w['top'], w['x0'])):
        # group by baseline: words of one line share `bottom` within tol
        for l in lines[-3:]:
            if abs(w['bottom'] - l['bottom']) <= tol: l['w'].append(w); break
        else:
            lines.append({'top': w['top'], 'bottom': w['bottom'], 'w': [w]})
    for l in lines:
        l['w'].sort(key=lambda w: w['x0'])
        l['x0'] = l['w'][0]['x0']; l['top'] = min(w['top'] for w in l['w'])
        l['size'] = max(w['size'] for w in l['w'])
        l['text'] = plain_of(l['w'])
    lines.sort(key=lambda l: l['top'])
    return lines


def _gap_space(a, b):
    return (b['x0'] - a['x1']) > 0.6


def plain_of(ws):
    s = ''
    for i, w in enumerate(ws):
        if i and _gap_space(ws[i - 1], w): s += ' '
        s += w['text']
    return s


def html_of(ws, allow_bold=True):
    """words → html with <b>/<i> runs"""
    out, cur = [], None
    for i, w in enumerate(ws):
        st = ((allow_bold and is_bold(w['fontname'])), is_ital(w['fontname']))
        sp = ' ' if i and _gap_space(ws[i - 1], w) else ''
        if st != cur:
            if cur is not None:
                out.append(('</i>' if cur[1] else '') + ('</b>' if cur[0] else ''))
            out.append(sp); sp = ''
            out.append(('<b>' if st[0] else '') + ('<i>' if st[1] else ''))
            cur = st
        out.append(sp + html.escape(w['text'], quote=False))
    if cur is not None: out.append(('</i>' if cur[1] else '') + ('</b>' if cur[0] else ''))
    h = ''.join(out)
    # move spaces out of tags, drop empty tags
    for _ in range(2):
        h = re.sub(r'<(b|i)>(\s+)', r'\2<\1>', h); h = re.sub(r'(\s+)</(b|i)>', r'</\2>\1', h)
        h = re.sub(r'<(b|i)></\1>', '', h)
    return h


def J(a, b):
    """join two line fragments (plain or html): 'word-' at a line end continues without a space"""
    if not a: return b
    if not b: return a
    tail = re.sub(r'(</?[bi]>)+$', '', a)
    if re.search(r'[^\W_)][-/]$|\)-$', tail): return a + b
    return a + ' ' + b


def tidy_html(h):
    h = re.sub(r'</b>(\s*)<b>', r'\1', h); h = re.sub(r'</i>(\s*)<i>', r'\1', h)
    return re.sub(r'\s+', ' ', h).strip()


def strip_tags(h): return html.unescape(re.sub(r'<[^>]+>', '', h))


# ---------------------------------------------------------------- page geometry
def page_layout(page):
    rects = page.rects
    heads = sorted([r for r in rects if near(col(r), HEAD_FILL) and r['top'] < 80 and (r['x1'] - r['x0']) > 20],
                   key=lambda r: r['x0'])
    if len(heads) < 3: return None
    q, rr, a = heads[0], heads[1], heads[-1]
    sub = [r for r in rects if near(col(r), SUB_FILL) and r['top'] < 100 and (r['x1'] - r['x0']) > 200]
    body_top = (sub[0]['bottom'] if sub else q['bottom']) - 2.5
    return {'q': (q['x0'], q['x1']), 'r': (rr['x0'], rr['x1']), 'a': (a['x0'], a['x1']),
            'head_top': q['top'], 'sub': sub[0] if sub else None, 'top': body_top}


def fragments(page, L):
    """row pieces on this page: vertical border segments at the question column's left edge"""
    xs = L['q'][0]
    segs = sorted((r['top'], r['bottom']) for r in page.rects
                  if near(col(r), ROW_BORDER) and abs(r['x0'] - (xs - 1)) < 2.5 and (r['x1'] - r['x0']) < 2
                  and (r['bottom'] - r['top']) > 2 and r['bottom'] > L['top'])
    out = []
    for t, b in segs:
        t = max(t, L['top'])
        if out and t <= out[-1][1] + 1.2 and False: out[-1][1] = max(out[-1][1], b)
        else: out.append([t, b])
    # horizontal borders split joined segments too (one vertical rect may span several rows)
    hz = sorted({round(r['top'], 1) for r in page.rects if near(col(r), ROW_BORDER) and (r['x1'] - r['x0']) > 100
                 and r['x0'] < L['q'][0] + 5 and r['bottom'] - r['top'] < 2})
    res = []
    for t, b in out:
        cuts = [h for h in hz if t + 2 < h < b - 2]
        pts = [t] + cuts + [b]
        res += [[pts[i], pts[i + 1]] for i in range(len(pts) - 1)]
    # de-duplicate overlapping pieces
    res.sort(); fin = []
    for t, b in res:
        if fin and t < fin[-1][1] - 1: fin[-1][1] = max(fin[-1][1], b); continue
        fin.append([t, b])
    return fin


# ---------------------------------------------------------------- rationale column: elements
def r_elements(page, pno, L, t0, t1, imgdir, pid):
    x0, x1 = L['r']
    inside = lambda o, pad=0.5: o['x0'] >= x0 - pad and o['x1'] <= x1 + pad and o['top'] >= t0 - 1 and o['bottom'] <= t1 + 1
    els = []
    # tables: cell fill rects (white td / th colour) surrounded by RT borders
    cells = [r for r in page.rects if inside(r) and (near(col(r), RT_TH) or near(col(r), WHITE))
             and (r['x1'] - r['x0']) > 4 and (r['bottom'] - r['top']) > 4]
    borders = [r for r in page.rects if inside(r) and near(col(r), RT_BORDER)]
    cells = [c for c in cells if any(abs(b['x0'] - c['x0']) < 1.6 or abs(b['top'] - c['top']) < 1.6 for b in borders)]
    # one table = cells that touch each other (union-find)
    par = list(range(len(cells)))
    def find(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for i, a in enumerate(cells):
        for j in range(i):
            b = cells[j]
            if a['x0'] <= b['x1'] + 2.5 and b['x0'] <= a['x1'] + 2.5 and a['top'] <= b['bottom'] + 2.5 and b['top'] <= a['bottom'] + 2.5:
                par[find(i)] = find(j)
    groups = collections.defaultdict(list)
    for i, c in enumerate(cells): groups[find(i)].append(c)
    tables = [{'cells': g, 'top': min(c['top'] for c in g), 'bottom': max(c['bottom'] for c in g),
               'x0': min(c['x0'] for c in g), 'x1': max(c['x1'] for c in g)} for g in groups.values()]
    used = []
    for t in tables:
        xs = sorted({round(c['x0']) for c in t['cells']} | {round(c['x1']) for c in t['cells']})
        rows_y = sorted({round(c['top'], 1) for c in t['cells']})
        grid = []
        for ry in rows_y:
            rc = sorted([c for c in t['cells'] if abs(c['top'] - ry) < 1.2], key=lambda c: c['x0'])
            row = []
            for c in rc:
                span = sum(1 for k in range(len(xs) - 1) if xs[k] >= round(c['x0']) - 1 and xs[k + 1] <= round(c['x1']) + 1)
                ws = words_in(page, c['x0'], c['x1'], c['top'], c['bottom'])
                used += ws
                th = near(col(c), RT_TH)
                h = ''
                for l in to_lines(ws): h = J(h, html_of(l['w'], allow_bold=not th))
                row.append({'h': tidy_html(h), 'th': th, 'span': max(1, span)})
            grid.append(row)
        els.append({'k': 'table', 'top': t['top'], 'bottom': t['bottom'], 'rows': grid, 'page': pno,
                    'head': bool(grid and grid[0] and all(c['th'] for c in grid[0]))})
    # images (diagrams)
    for n, im in enumerate(sorted([i for i in page.images if inside(i, 2)], key=lambda i: i['top'])):
        f = os.path.join(imgdir, f'{pid}_p{pno}_{n + 1}.jpg')
        crop_image(page, pno, im, f)
        els.append({'k': 'img', 'top': im['top'], 'bottom': im['bottom'], 'f': f, 'w': im['x1'] - im['x0'], 'page': pno})
    # boxes (note / warn)
    boxes = [(r, 'warn' if near(col(r), WARN_FILL) else 'note') for r in page.rects if inside(r)
             and (near(col(r), WARN_FILL) or near(col(r), NOTE_FILL)) and (r['x1'] - r['x0']) > 50]
    # bullet dots
    dots = [c for c in page.curves if inside(c) and 1.5 < (c['x1'] - c['x0']) < 3.2 and 1.5 < (c['bottom'] - c['top']) < 3.2]
    # dashed "also" separator (many 2.2×0.7 dashes)
    dashes = [c for c in page.curves + page.rects if inside(c) and (c['bottom'] - c['top']) < 1 and 1.5 < (c['x1'] - c['x0']) < 3]
    dash_y = sorted({round(d['top']) for d in dashes if sum(1 for e in dashes if abs(e['top'] - d['top']) < .5) > 10})
    uid = {id(w) for w in used}
    ws = [w for w in words_in(page, x0, x1, t0, t1) if id(w) not in uid
          and not any(e['k'] == 'img' and e['top'] - 1 <= w['top'] <= e['bottom'] + 1 for e in els)]
    for l in to_lines(ws):
        box = next((k for r, k in boxes if r['top'] - 1 <= l['top'] <= r['bottom']), None)
        dot = any(abs(((d['top'] + d['bottom']) / 2) - ((l['top'] + l['bottom']) / 2)) < 3.2 and d['x1'] < l['x0'] for d in dots)
        fw = l['w'][0]
        els.append({'k': 'line', 'top': l['top'], 'bottom': l['bottom'], 'x0': l['x0'], 'size': l['size'],
                    'w': l['w'], 'text': l['text'], 'box': box, 'dot': dot, 'color': col(fw),
                    'bold0': is_bold(fw['fontname']), 'ital': all(is_ital(w['fontname']) for w in l['w']),
                    'page': pno, 'dashed': any(abs(y - l['top']) < 6 and y < l['top'] for y in dash_y)})
    els.sort(key=lambda e: e['top'])
    return els


def crop_image(page, pno, im, f):
    """render the image's box at about its own resolution (capped at 1100 px wide, at least 200 dpi)"""
    if os.path.exists(f): return
    wpt = max(1.0, im['x1'] - im['x0'])
    native = (im.get('srcsize') or (0, 0))[0] or 0
    target = min(1100, max(native, wpt * 200 / 72))
    dpi = max(200, int(72 * target / wpt))
    s = dpi / 72
    x, y = int(im['x0'] * s), int(im['top'] * s)
    w, h = int((im['x1'] - im['x0']) * s), int((im['bottom'] - im['top']) * s)
    base = f[:-4]
    subprocess.run(['pdftoppm', '-r', str(dpi), '-f', str(pno), '-l', str(pno), '-x', str(x), '-y', str(y),
                    '-W', str(w), '-H', str(h), '-jpeg', '-jpegopt', 'quality=85', '-singlefile',
                    page.pdf._path, base], check=True)


# ---------------------------------------------------------------- question column
def q_part(page, pno, L, t0, t1, imgdir, pid):
    x0, x1 = L['q']
    ws = words_in(page, x0, x1, t0, t1)
    badge = None
    keep = []
    for w in ws:
        if near(col(w), WHITE):
            m = re.match(r'^×?(\d+)$', w['text'])
            if m: badge = int(m.group(1))
            continue
        keep.append(w)
    case_r = [r for r in page.rects if near(col(r), CASE_FILL) and r['x0'] >= x0 - 1 and r['x1'] <= x1 + 1
              and r['top'] >= t0 - 1 and r['bottom'] <= t1 + 1]
    imgs = []
    for n, im in enumerate(sorted([i for i in page.images if i['x0'] >= x0 - 2 and i['x1'] <= x1 + 2 and t0 - 1 <= i['top'] <= t1 + 1],
                                  key=lambda i: i['top'])):
        f = os.path.join(imgdir, f'{pid}_p{pno}_q{n + 1}.jpg'); crop_image(page, pno, im, f); imgs.append(f)
    lines = to_lines(keep)
    for l in lines:
        l['case'] = any(r['top'] - 1 <= l['top'] <= r['bottom'] for r in case_r)
        l['bold'] = sum(len(w['text']) for w in l['w'] if is_bold(w['fontname'])) > 0.6 * len(l['text'].replace(' ', ''))
    return {'badge': badge, 'lines': lines, 'imgs': imgs}


# ---------------------------------------------------------------- whole document
def parse(path, imgdir, pid='bank'):
    os.makedirs(imgdir, exist_ok=True)
    pdf = pdfplumber.open(path)
    pdf._path = path
    meta = {'title': '', 'subtitle': '', 'format': 'v2'}
    first = pdf.pages[0]; fix_chars(first)
    fl = [l.strip() for l in (first.extract_text() or '').splitlines() if l.strip()]
    if fl: meta['title'] = fl[0]
    if len(fl) > 1: meta['subtitle'] = fl[1]
    names = {}
    try:
        for o in pdf.doc.get_outlines():
            m = re.match(r'^(\d{1,2}(?:\.\d+)?[a-z]?)\s*·\s*(.+)$', o[1])
            if m: names[m.group(1).zfill(2) if m.group(1).isdigit() else m.group(1)] = m.group(2).strip()
    except Exception:
        pass
    expected, frags = {}, []
    topic = None
    for pno, p in enumerate(pdf.pages, start=1):
        fix_chars(p)
        p._W = p.extract_words(extra_attrs=['fontname', 'size', 'non_stroking_color'], use_text_flow=False, keep_blank_chars=False)
        L = page_layout(p)
        if not L: continue
        if L['sub']:
            st = plain_of(sorted(words_in(p, 0, p.width, L['sub']['top'], L['sub']['bottom'] + 1), key=lambda w: w['x0']))
            m = TOPIC_RE.match(st.strip())
            if m:
                tn = m.group(1).zfill(2) if m.group(1).isdigit() else m.group(1)
                if tn != topic: topic = tn
                expected[tn] = (names.get(tn) or m.group(2).title(), int(m.group(3)))
        for t, b in fragments(p, L):
            a_ws = words_in(p, L['a'][0], L['a'][1], t, b)
            frags.append({'page': pno, 'top': t, 'bottom': b, 'topic': topic,
                          'q': q_part(p, pno, L, t, b, imgdir, pid),
                          'r': r_elements(p, pno, L, t, b, imgdir, pid),
                          'a': plain_of(sorted(a_ws, key=lambda w: w['x0'])).strip()})
    # join pieces of a row split over pages: a row is complete when its last rationale line is the grey tag line
    rows, cur = [], None
    for f in frags:
        if not f['q']['lines'] and not f['r'] and not f['a']: continue
        if cur is None: cur = {'pieces': [f]}
        else: cur['pieces'].append(f)
        lines = [e for e in f['r'] if e['k'] == 'line']
        if lines and near(lines[-1]['color'], TAGS_GREY) and lines[-1]['size'] < 7.2:
            rows.append(cur); cur = None
    if cur: rows.append(cur)
    items = [build_item(r, expected) for r in rows]
    resolve_refs(items)
    return meta, items, expected


# ---------------------------------------------------------------- one row → item
def build_item(row, expected):
    P = row['pieces']
    topic = P[0]['topic']
    it = {'fmt': 'v2', 'topic': topic, 'topic_name': (expected.get(topic) or ('', 0))[0], 'page': P[0]['page'],
          'n': 1, 'qimgs': [], 'case': ''}
    # ---- question
    qlines = [l for f in P for l in f['q']['lines']]
    badge = next((f['q']['badge'] for f in P if f['q']['badge']), None)
    stem, case, choices, cur = '', '', [], None
    left = min((l['x0'] for l in qlines), default=0)
    for l in qlines:
        if l['case']: case = J(case, l['text']); continue
        m = re.match(r'^([A-H])\.\s+(.*)$', l['text'])
        expect = chr(ord('A') + len(choices))
        if m and not l['bold'] and m.group(1) == expect and l['x0'] < left + 3:
            cur = [m.group(1), m.group(2)]; choices.append(cur); continue
        if cur is not None and not l['bold']: cur[1] = J(cur[1], l['text']); continue
        stem = J(stem, l['text'])
    it['q'] = re.sub(r'\s+', ' ', stem).strip(); it['case'] = re.sub(r'\s+', ' ', case).strip()
    it['choices'] = [[k, re.sub(r'\s+', ' ', v).strip()] for k, v in choices]
    it['ans'] = ' '.join(f['a'] for f in P if f['a']).strip()
    if not choices and it['ans'] in ('A', 'B'):      # True/False items print no choices; A = True, B = False
        it['ans'] = 'TRUE' if it['ans'] == 'A' else 'FALSE'
    it['qimgs'] = [f_ for f in P for f_ in f['q']['imgs']]
    # ---- rationale
    els = [e for f in P for e in f['r']]
    # the grey source-tag line(s) at the end
    tag_lines = []
    while els and els[-1]['k'] == 'line' and near(els[-1]['color'], TAGS_GREY):
        tag_lines.insert(0, els.pop())
    src = re.sub(r'([A-Z]{1,6}\d{0,4}-)\s+(\d)', r'\1\2', ' '.join(l['text'] for l in tag_lines))
    it['src'] = [s.strip() for s in src.split('·') if s.strip()]
    ai = next((i for i, e in enumerate(els) if e['k'] == 'line' and e['text'].strip() == 'Also asked as:'), None)
    if ai is None:   # label may share a line with the first variant
        ai = next((i for i, e in enumerate(els) if e['k'] == 'line' and e['text'].startswith('Also asked as:')), None)
    main_els, also_els = (els, []) if ai is None else (els[:ai], els[ai:])
    it['blocks'] = blocks_of(main_els)
    it['also'] = variants_of(also_els)
    it['rat'] = ' '.join(strip_tags(b.get('h', '')) for b in it['blocks'] if b['k'] in ('star', 'p', 'why', 'warn', 'note')).lstrip('★ ')
    it['sections'] = []
    sets = len({t.rsplit('-', 1)[0] for t in it['src'] if '-' in t})
    it['badge'] = badge or 1
    it['n'] = max(badge or 1, sets)
    return it


def kind_of_line(e, base_x):
    t = e['text']
    if e['box']: return e['box']
    if t.startswith('★'): return 'star'
    if t.startswith(('▦', '▣')) or near(e['color'], SEE_GREY): return 'see'
    if e['ital'] and near(e['color'], PEARL_GREEN): return 'pearl'
    if near(e['color'], WHY_GREY): return 'why'
    return 'p'


def blocks_of(els, base=None):
    """rationale elements → blocks [{k:'p'|'star'|'why'|'warn'|'note'|'pearl'|'see'|'ul'|'table'|'img', ...}].
    Paragraphs, list items and table rows never break across pages (the bank's CSS), so a line on a new page
    always opens a new block; a table continued on the next page is joined back."""
    out = []
    if base is None: base = min((e['x0'] for e in els if e['k'] == 'line'), default=0)
    prev = None
    for e in els:
        if e['k'] == 'table':
            if out and out[-1]['k'] == 'table' and not e['head'] and prev and prev['k'] == 'table' and prev['page'] != e['page']:
                out[-1]['rows'] += e['rows']           # a table continued on the next page
            else:
                out.append({'k': 'table', 'rows': e['rows']})
            prev = e; continue
        if e['k'] == 'img':
            out.append({'k': 'img', 'f': e['f'], 'w': e['w']}); prev = e; continue
        h = tidy_html(html_of(e['w']))
        same_par = (prev is not None and prev['k'] == 'line' and prev['page'] == e['page'] and prev['box'] == e['box']
                    and e['top'] - prev['top'] < e['size'] * 1.32 + 1.0)
        if e['dot']:
            if out and out[-1]['k'] == 'ul' and prev is not None and prev['k'] == 'line' and prev['page'] == e['page']:
                out[-1]['items'].append(h)
            else: out.append({'k': 'ul', 'items': [h]})
            prev = e; continue
        if out and out[-1]['k'] == 'ul' and e['x0'] > base + 4 and same_par:
            out[-1]['items'][-1] = J(out[-1]['items'][-1], h); prev = e; continue
        k = kind_of_line(e, base)
        if (same_par and out and out[-1]['k'] not in ('ul', 'table', 'img') and not e['text'].startswith('★')
                and (k == out[-1]['k'] or k == 'p')):
            out[-1]['h'] = J(out[-1]['h'], h)
        else:
            out.append({'k': k, 'h': h})
        prev = e
    for b in out:
        if 'h' in b: b['h'] = tidy_html(b['h'])
        if b['k'] == 'ul': b['items'] = [tidy_html(x) for x in b['items']]
    return out


VSPLIT = re.compile(r'^(.*?)\s*→\s*(.+?)\s*\[(' + TAG + r')\]\s*$')


def variants_of(els):
    """'Also asked as' elements → [{tag, q, a, same, blocks}]"""
    if not els: return []
    first = els[0]
    if first['k'] == 'line':
        rest = re.sub(r'^Also asked as:\s*', '', first['text'])
        if rest: first = dict(first, text=rest, w=[w for w in first['w'] if not re.match(r'^(Also|asked|as:)$', w['text'])])
        else: els = els[1:]
        if rest: els = [first] + els[1:]
    out, cur, stem_open, prev = [], None, False, None
    base = min((e['x0'] for e in els if e['k'] == 'line'), default=0)
    for e in els:
        if e['k'] in ('table', 'img'):
            if cur is not None: cur['els'].append(e)
            stem_open = False; prev = e; continue
        t = e['text']
        same = re.match(r'^\[(' + TAG + r')\]\s*same question', t)
        if same:
            cur = {'tag': same.group(1), 'q': '', 'a': '', 'same': True, 'els': [], 'stem': []}; out.append(cur)
            stem_open = False; prev = e; continue
        is_star_cont = (prev is not None and prev['k'] == 'line' and cur is not None and cur['els'] and cur['els'][-1]['k'] == 'line'
                        and cur['els'][-1]['text'].startswith('★') is False and False)
        if stem_open:
            cur['stem'].append(e)
            acc = ''
            for l in cur['stem']: acc = J(acc, l['text'])
            if re.search(r'\[' + TAG + r'\]\s*$', acc) or re.search(r'\[' + TAG + r'\]\s*same question', acc):
                stem_open = False
                if 'same question' in acc:
                    cur.update(tag=re.search(r'\[(' + TAG + r')\]', acc).group(1), same=True, stem=[])
                else: finish_stem(cur)
            prev = e; continue
        if e['dot'] or t.startswith('★') or (e['x0'] > base + 4) or star_continues(cur, prev, e):
            if cur is not None: cur['els'].append(e)
            prev = e; continue
        # a new reworded version
        cur = {'tag': '', 'q': '', 'a': '', 'same': False, 'els': [], 'stem': [e]}; out.append(cur)
        if re.search(r'\[' + TAG + r'\]\s*$', t): finish_stem(cur)
        else: stem_open = True
        prev = e
    for v in out:
        if v['stem'] and not v['tag']: finish_stem(v)
        v['blocks'] = blocks_of(v.pop('els'), base)
        v.pop('stem', None)
    return out


def star_continues(cur, prev, e):
    """a line that continues a version's own ★ line (no gap, same x)"""
    if cur is None or prev is None or prev['k'] != 'line' or not cur['els']: return False
    last = cur['els'][-1]
    if last['k'] != 'line' or last['dot']: return False
    # walk back to the start of this paragraph
    k = len(cur['els']) - 1
    while k > 0 and cur['els'][k - 1]['k'] == 'line' and not cur['els'][k]['text'].startswith('★') and not cur['els'][k - 1]['dot']:
        k -= 1
    if not cur['els'][k]['text'].startswith('★'): return False
    return e['page'] == prev['page'] and e['top'] - prev['top'] < e['size'] * 1.32 + 1.0


def finish_stem(v):
    ws = [w for l in v['stem'] for w in l['w']]
    t = ''
    for l in v['stem']: t = J(t, l['text'])
    t = re.sub(r'\s+', ' ', t).strip()
    warn = t.startswith('⚠')
    m = VSPLIT.match(t.lstrip('⚠ '))
    if m:
        v['q'], v['a'], v['tag'] = m.group(1).strip(), m.group(2).strip(), m.group(3)
    else:
        m2 = re.search(r'\[(' + TAG + r')\]\s*$', t)
        v['tag'] = m2.group(1) if m2 else ''
        v['q'] = re.sub(r'\s*\[' + TAG + r'\]\s*$', '', t).lstrip('⚠ ')
    if warn: v['a'] = (v['a'] + ' ⚠').strip()
    v['warn'] = warn


# ---------------------------------------------------------------- "same as under TAG above" → copy the table/diagram
def resolve_refs(items):
    by_tag = collections.defaultdict(list)       # tag of the row/version that printed it → [blocks]
    for it in items:
        for b in it['blocks']:
            if b['k'] in ('table', 'img') and it['src']: by_tag[(it['topic'], it['src'][0])].append(b)
        for v in it['also']:
            for b in v['blocks']:
                if b['k'] in ('table', 'img'): by_tag[(it['topic'], v['tag'])].append(b)
        # the canonical row's own tag is also the first member of its tag list
    # also index main-row tables under every tag in the row's own list (the canonical id may not be src[0])
    for it in items:
        for t in it['src']:
            for b in it['blocks']:
                if b['k'] in ('table', 'img') and b not in by_tag[(it['topic'], t)]: by_tag[(it['topic'], t)].append(b)
    unresolved = []
    for it in items:
        for owner in [it] + it['also']:
            nb = []
            for b in owner['blocks']:
                if b['k'] == 'see':
                    txt = strip_tags(b['h'])
                    m = re.search(r'same as under (' + TAG + r') above', txt)
                    head = re.search(r'Table\s+(.*?)\s+—\s+same as', txt)
                    cands = by_tag.get((it['topic'], m.group(1)), []) if m else []
                    if txt.startswith('▦'):
                        cands = [c for c in cands if c['k'] == 'table']
                        if head and len(cands) > 1:
                            hn = re.sub(r'\W', '', head.group(1).lower())
                            cands = [c for c in cands if re.sub(r'\W', '', ' · '.join(strip_tags(x['h']) for x in c['rows'][0]).lower()) == hn] or cands
                    else:
                        cands = [c for c in cands if c['k'] == 'img']
                    if cands:
                        nb.append(dict(cands[0], ref=m.group(1))); continue
                    unresolved.append(f"p{it['page']} {(it['src'] or ['?'])[0]}: {txt[:90]}")
                nb.append(b)
            owner['blocks'] = nb
    resolve_refs.unresolved = unresolved
