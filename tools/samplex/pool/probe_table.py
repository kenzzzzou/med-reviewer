"""Column edges of the main table on each page of a PDF, to fill config "sections".

    python3 probe_table.py path/to.pdf            # every page: x of each column's left edge (printed when it changes)
    python3 probe_table.py path/to.pdf 7          # one page: also the first rows' cells and words with x positions

Section headers ("LONG EXAM 3", "CLUSTER EXAM 4", "SHIFTING EXAM 2", lecture names) show up as the
first lines of a page; use the change points to set each section's page range. Column right edges
for "cols" sit a few points left of the next column's left edge.
"""
import sys, collections, pdfplumber
f = sys.argv[1]; one = int(sys.argv[2]) if len(sys.argv) > 2 else None
with pdfplumber.open(f) as pdf:
    prev = None
    for i, pg in enumerate(pdf.pages, 1):
        if one and i != one: continue
        ts = [t for t in pg.find_tables() if t.bbox[2] - t.bbox[0] > 450]
        head = ' | '.join(l for l in (pg.extract_text() or '').split('\n')[:3])[:140]
        if not ts: print(i, 'NO MAIN TABLE  ', head); continue
        t = max(ts, key=lambda t: (t.bbox[3] - t.bbox[1]))
        xs = collections.Counter(round(c[0]) for c in t.cells)
        edges = tuple(sorted(x for x, n in xs.items() if n >= 2))
        if edges != prev or one: print(i, edges, '  ', head)
        prev = edges
        if one:
            for r in t.extract(x_tolerance=1.5)[:4]:
                print('   |', ' || '.join((c or '').replace('\n', ' / ')[:60] for c in r))
            lines = collections.defaultdict(list)
            for w in pg.extract_words(x_tolerance=1.5): lines[round(w['top'])].append(w)
            for top in sorted(lines)[:30]:
                print('  ', top, ' '.join(f"{w['x0']:.0f}:{w['text']}" for w in sorted(lines[top], key=lambda w: w['x0']))[:200])
