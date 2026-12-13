"""First-run format check: show what extract.py read, next to the page images, for a by-eye comparison.

    python3 show.py config.json            # the first 10 items of the first set
    python3 show.py config.json B28-1 B28-7 # chosen items

For each item prints its page, stem, choices, key, topic, images, and its rationale as
the blocks the bank will print (★ line, each bullet, why-not, tables with their size,
diagrams, takeaway), and renders the source pages to <work>/show_pN.png. Open those pages
and compare line by line. Anything missing, merged or in the wrong place means the
layout settings (or the extractor) don't fit this samplex yet.
"""
import sys, re, subprocess
from common import load_config, wpath, load_json
import html as _h
def plain(s): return re.sub(r'\s+', ' ', _h.unescape(re.sub('<.*?>', '', s))).strip()

cfg = load_config(sys.argv[:2])
items = load_json(wpath(cfg, 'items.json'))
want = sys.argv[2:]
pick = [i for i in items if i['id'] in want] if want else [i for i in items if i['set'] == cfg['_set_order'][0]][:10]
pages = set()
for i in pick:
    if i.get('page'): pages.add((i.get('pdf'), i['page']))
    print(f"\n=== {i['id']}  (page {i.get('page')}{', ' + i['pdf'] if i.get('pdf') else ''}, topic {i['topic']}, section “{i.get('section')}”)")
    print('STEM:', i['stem'])
    for n, c in enumerate(i['ch']): print(f"  {'ABCDE'[n]}. {c}")
    print('KEY:', i['ans'], '=', i['anstext'], '| images:', len(i.get('images', [])))
    for b in i['blocks']:
        if b['k'] == 'table': print(f"  [table {len(b['rows'])} rows × {max(len(r) for r in b['rows'])} cols] header: {' | '.join(plain(x) for x in b['rows'][0])}")
        elif b['k'] == 'diag': print(f"  [diagram] {b['text'][:90]}  -> {b['f']}")
        else: print(f"  [{b['k']}] {plain(b['t'])[:220]}")
    if i.get('pearl'): print('  [takeaway]', i['pearl'])
    if i.get('src'): print('  [source line, not printed]', i['src'][:100])
srcs = {s.get('pdf'): s['pdf'] for s in (cfg.get('sources') or [])}
for pdfname, pg in sorted(pages, key=lambda x: (str(x[0]), x[1])):
    path = pdfname if 'sections' in cfg or 'list_sources' in cfg else \
        (next((v for k, v in srcs.items() if k and k.endswith(pdfname or '')), cfg['pdf']) if pdfname else cfg['pdf'])
    if not path.startswith('/'): path = cfg['_base'] + '/' + path
    out = wpath(cfg, 'show_' + re.sub(r'[^A-Za-z0-9]+', '_', str(pdfname or 'src'))[-30:] + f'_p{pg}')
    subprocess.run(['pdftoppm', '-png', '-r', '80', '-f', str(pg), '-l', str(pg), '-singlefile', path, out], check=True)
    print('rendered', out + '.png')
