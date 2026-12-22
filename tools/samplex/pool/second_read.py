"""Second reading for the mixed-sources route: python3 second_read.py config.json   (after pool.py; before clustering)

extract_tables.py reads with pdfplumber. This reads the same columns again with pdftotext, a different program, and
compares, for every section:
  * the answer letters, page by page and in order, with the ones the questions got  -> a difference is a problem;
  * every line of the question column with the questions' text                      -> a line in no question is a problem,
    unless it is listed in config "not_questions": ["regex", …] (headings, footers, notes).
Ends with SECOND READING OK. Look at the page for every ✗. An instruction or a piece of a question must be put back
(patch_items.json, or "item_groups" with "case"), after which its ✗ goes away; only headings and notes are listed.
"""
import collections, html, os, re, subprocess
from common import load_config, wpath, load_json, dump_json, squash, plain

LETTER = re.compile(r'^\(?([A-H]|T|F|TRUE|FALSE|True|False)[.)]?$')
def column(path, page, x0, x1):
    a = ['pdftotext', '-layout', '-r', '72', '-f', str(page), '-l', str(page), '-x', str(int(x0)), '-y', '0', '-W', str(int(x1 - x0)), '-H', '3000', path, '-']
    return [l.strip() for l in subprocess.run(a, capture_output=True, text=True, check=True).stdout.replace('\f', '').split('\n') if l.strip()]

def keys(path, page, x0, x1):
    """whole words of the answer column, top to bottom (a cropped column would cut the neighbour's words into letters)"""
    t = subprocess.run(['pdftotext', '-bbox', '-f', str(page), '-l', str(page), path, '-'], capture_output=True, text=True, check=True).stdout
    w = [(float(b), float(a), float(c), html.unescape(x)) for a, b, c, x in re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="[\d.]+">(.*?)</word>', t)]
    alone = lambda b, a: not any(abs(b2 - b) < 2 and 0 < a - c2 < 6 for b2, _, c2, _ in w)      # "SECTION B" is a heading, not an answer
    return letters([x for b, a, c, x in sorted(w) if x0 <= (a + c) / 2 <= x1 and alone(b, a)])

def letters(words): return [m.group(1).upper() for w in words for m in [LETTER.match(w)] if m]

def cells(i): return [b['rows'] for b in i.get('blocks', []) if b['k'] == 'table'] + ((i.get('case') or {}).get('tables') or [])

def compare(sec, pages, items, skip=(), final=()):
    """pages = {page: (question lines, answer letters or None)}; final = the same papers in items.json, where hand repairs show"""
    bad, have = [], ' '.join(squash(plain(' '.join([i['stem'], *i['ch'], i.get('anstext') or '', str((i.get('case') or {}).get('text', '')), *(c for t in cells(i) for r in t for c in r if c)]))) for i in items) + ' ' + ' '.join(squash(plain(' '.join([i['stem'], *i['ch'], i.get('case') or '']))) for i in final)
    want = collections.defaultdict(list)
    for i in items:
        k = letters((i.get('a_raw') or '').split()); want[i['pages'][0]] += k
    if any(a is not None for _, a in pages.values()):
        got = [x for p in sorted(pages) for x in pages[p][1] or []]; exp = [x for p in sorted(want) for x in want[p]]
        if got != exp:
            n = next((k for k, (a, b) in enumerate(zip(got, exp)) if a != b), min(len(got), len(exp)))
            keyed = [i for i in items if letters((i.get('a_raw') or '').split())]
            bad.append(f"{sec}: {len(got)} answer letters on the page, {len(exp)} read; they first differ around question {keyed[min(n, len(keyed) - 1)]['n'] if keyed else '?'} (page {keyed[min(n, len(keyed) - 1)]['pages'][0] if keyed else '?'})")
    on = collections.Counter(l for p in pages for l in set(pages[p][0]))      # the same line on 3 pages is a running header
    for p in sorted(pages):
        for l in pages[p][0]:
            l0 = l; l = re.sub(r'^\W*[a-z]{0,3}\s*(?:numbers|items|nos?\.?)\s*\d{1,3}\s*(?:[-–]|to)\s*\d{1,3}\s*[.:)]*\s*', '', l, flags=re.I)      # "For numbers 6 to 10:" is not kept in the case text
            t = [squash(re.sub(r'^\(?([A-Ha-h]|\d{1,3})\s*[.)]\s+', '', c)) for c in re.split(r'\s{3,}', l)]      # a table row: cell by cell
            if any(len(c) >= 6 and c not in have for c in t) and on[l0] < 3 and not any(re.search(rx, l0) for rx in skip): bad.append(f'{sec} p.{p}: not in any question: {l0[:110]!r}')
    return bad

if __name__ == '__main__':
    cfg = load_config(); bad = []; done = 0; final = load_json(wpath(cfg, 'items.json'))
    for sec in cfg.get('sections', []):
        path = sec['pdf'] if os.path.isabs(sec['pdf']) else os.path.join(cfg['_base'], sec['pdf'])
        edge, x = {}, 0
        for name, right in sec['cols']: edge[name] = (x, right); x = right
        items = load_json(wpath(cfg, f"raw_{sec['sec']}.json")); done += len(items)
        pages = {p: (column(path, p, *edge['q']), keys(path, p, *edge['a']) if 'a' in edge else None) for p in range(sec['pages'][0], sec['pages'][-1] + 1)}
        sets = {sec.get('set'), *sec.get('set_runs', []), *(k for _, k in sec.get('set_by_heading', []))}
        bad += compare(sec['sec'], pages, items, cfg.get('not_questions', []), [i for i in final if i['set'] in sets])
    if cfg.get('list_sources'): print('plain-list papers are not read twice: compare them with the page by eye:', [s['sec'] for s in cfg['list_sources']])
    for b in bad: print('  ✗', b)
    print(f'{done} questions compared with a second reading')
    print('SECOND READING OK' if not bad else f'SECOND READING: {len(bad)} TO CHECK')
    dump_json({'ok': not bad, 'to_check': bad}, wpath(cfg, 'second_read.json'))      # receipt.py asks for it
    raise SystemExit(1 if bad else 0)
