"""Print the layout numbers config.json needs, from one or more body pages.

    python3 probe.py config.json 2 3

Shows where the QUESTION / RATIONALIZATION / ANS headers sit (column bounds), the
font-size histogram (body size = the most common), the x positions where lines start
in each column (item numbers, choices, paragraphs, bullet text), the tiny bullet dots
and any raster images. Read the numbers off and fill the "layout" block.
"""
import sys, collections, pdfplumber
from common import load_config

cfg = load_config(sys.argv[:2])
pages = [int(x) for x in sys.argv[2:]] or [2]
pdf = pdfplumber.open(cfg['pdf'])
for pn in pages:
    p = pdf.pages[pn - 1]
    ws = p.extract_words(extra_attrs=['size', 'fontname', 'non_stroking_color'])
    print(f'=== page {pn}  ({p.width:.0f} x {p.height:.0f} pt)')
    for w in ws:
        if w['text'] in ('QUESTION', 'RATIONALIZATION', 'ANS'):
            print(f"  header {w['text']:<16} x0={w['x0']:.1f} top={w['top']:.1f}")
    sizes = collections.Counter(round(w['size'], 1) for w in ws)
    print('  font sizes (size: words):', dict(sizes.most_common(8)))
    starts = collections.defaultdict(collections.Counter)
    lines = collections.defaultdict(list)
    for w in ws:
        lines[round(w['top'])].append(w)
    for top, l in lines.items():
        l.sort(key=lambda w: w['x0'])
        prev = None
        for w in l:
            if prev is None or w['x0'] - prev['x1'] > 15:
                starts[round(w['size'], 1)][round(w['x0'], 1)] += 1
            prev = w
    for s, c in sorted(starts.items(), key=lambda kv: -sum(kv[1].values()))[:4]:
        print(f'  line-start x for size {s}:', dict(c.most_common(10)))
    edges = collections.Counter()
    for o in p.rects + p.lines:
        if o['height'] > 40 and o['width'] < 2: edges[round(o['x0'])] += 1
        elif o['height'] > 40:
            edges[round(o['x0'])] += 1; edges[round(o['x1'])] += 1
    print('  vertical cell edges x (column bounds; q_col_max_x / r_col_max_x are the inner ones):', sorted(edges))
    dots = [o for o in p.curves + p.rects if 1.2 < o['width'] < 3 and 1.2 < o['height'] < 3 and abs(o['width'] - o['height']) < .5]
    print('  tiny dots (bullet markers) x0:', sorted({round(o['x0'], 1) for o in dots})[:10])
    print('  raster images (x0, top, w, h):', [(round(i['x0']), round(i['top']), round(i['x1'] - i['x0']), round(i['bottom'] - i['top'])) for i in p.images])
    sample = [w for w in ws if w['text'][:1].isdigit() and w['text'].endswith('.')][:5]
    print('  item-number-like tokens:', [(w['text'], round(w['x0'], 1), round(w['size'], 1)) for w in sample])
