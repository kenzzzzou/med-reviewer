#!/usr/bin/env python3
"""Check the house-style rewrites written in step 5b and store them.

Polish files: POLISH_DIR/polish_*.json, each {"<first source tag>": {"rx": "<main rationale html>",
              "also_rx": {"<version tag>": "<additions html, or empty for none>"}}}.

Usage:
  python3 -I polish_apply.py POLISH_DIR banks.json --fixes fixes.json
        a load in progress: checks against the built rows, merges rx/also_rx into fixes.json → rebuild (step 4)
  python3 -I polish_apply.py POLISH_DIR --site REPO --group GROUP_ID [--dry]
        a samplex already on the site: checks, rewrites those rows in the data file (wording, choices and study
        progress untouched), bumps the data file's ?v=, and merges rx/also_rx into samplex-fixes/<group>.json so
        the next update of the samplex keeps them.

For every polished item it prints problems that block (house-style check failing on the new row, a diagram that
was in the old rationale and is not in the new one, HTML that does not balance) and, for review, the numbers and
long words of the old rationale that are missing from the new one. Ends with POLISH OK or POLISH NEEDS ATTENTION.
"""
import json, os, re, subprocess, sys, glob, datetime
from html.parser import HTMLParser
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import house_style as HS

a = sys.argv[1:]
pdir = a[0]
pol = {}
for f in sorted(glob.glob(os.path.join(pdir, 'polish_*.json'))):
    for k, v in json.load(open(f)).items(): pol[k] = v
print(f'{len(pol)} polished item(s) from {pdir}')
SITE = '--site' in a
if SITE:
    repo, group = a[a.index('--site') + 1], a[a.index('--group') + 1]
    reg = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo]))
    folders = [k for k in reg['catOrder'] if reg['categories'][k]['parent'] == group]
    consts = [reg['exams'][e]['raw'] for e in reg['examOrder'] if reg['exams'][e]['category'] in folders and reg['exams'][e]['raw']]
    reg2 = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, '--banks', ','.join(consts)]))
    banks = {c: reg2['banks'][c] for c in consts}
    files = {c: f for f, names in reg['dataFiles'].items() for c in names if c in banks}
else:
    banks = json.load(open(a[1]))['banks']

class Bal(HTMLParser):
    VOID = {'img', 'br', 'hr'}
    def __init__(s): super().__init__(); s.st = []; s.bad = False
    def handle_starttag(s, t, _):
        if t not in s.VOID: s.st.append(t)
    def handle_endtag(s, t):
        if t in s.VOID: return
        if not s.st or s.st.pop() != t: s.bad = True
def balanced(h):
    p = Bal(); p.feed(h); p.close(); return not p.bad and not p.st

block, review, done = [], [], {}
where = {}
for c, rows in banks.items():
    for i, r in enumerate(rows):
        t = HS.first_tag(r)
        if t: where.setdefault(t, (c, i))
for tag, fx in pol.items():
    if tag not in where: block.append(f'{tag}: no row with this first source tag'); continue
    c, i = where[tag]; r = banks[c][i]
    main, also, foot = HS.split(r[4])
    new_main = fx.get('rx', main)
    new_also = HS.set_versions(also, fx.get('also_rx', {}))
    bad_v = [v for v in fx.get('also_rx', {}) if v not in HS.versions(also)]
    if bad_v: block.append(f'{tag}: also_rx names versions this item does not have: {bad_v}')
    nr = list(r); nr[4] = new_main + new_also + foot
    for p in HS.check(nr): block.append(f'{tag}: {p}')
    for h, what in ((new_main, 'rx'), *((v, f'also_rx {k}') for k, v in fx.get('also_rx', {}).items())):
        if not balanced(h): block.append(f'{tag}: {what} HTML does not balance')
        if re.search(r'(?<![\w“"‘(])[A-E]\)|\b(choice|option|letter) [A-E]\b', HS.text(h)) and what == 'rx':
            block.append(f'{tag}: rx refers to a choice by letter — choices shuffle on screen; name the choice text')
    lost = [f for f in HS.figures(main + also) if f not in HS.figures(new_main + new_also)]
    if lost: block.append(f'{tag}: diagram dropped: {lost}')
    excl = r[1] + ' ' + ' '.join(map(str, r[2]))
    miss = [w for w in HS.tokens(main + also, excl) if w not in HS.tokens(new_main + new_also)]
    if miss: review.append(f'{tag}: not in the rewrite: {", ".join(miss[:25])}')
    done[tag] = (c, i, nr, dict(fx, rx_src=HS.tokens(main, excl)))

print(f'\nBLOCKING ({len(block)}):'); [print('  ', x) for x in block]
print(f'\nREVIEW — facts from the old rationale missing in the rewrite ({len(review)}); each must be a pasted choice, '
      'a repeat or a label, otherwise put it back:'); [print('  ', x) for x in review]

def merge_fixes(path):
    fixes = json.load(open(path)) if os.path.exists(path) else {}
    for tag, (_, _, _, fx) in done.items():
        e = fixes.setdefault(tag, {})
        e.pop('rat', None)                  # rat pairs were edits to the old layout; rx carries the corrected text
        e.update({k: v for k, v in fx.items() if k in ('rx', 'also_rx', 'rx_src')})
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(fixes, open(path, 'w'), ensure_ascii=False, indent=1)
    return len(fixes)

if block:
    print('\nPOLISH NEEDS ATTENTION — fix the polish files and run again; nothing was written.'); sys.exit(1)
if '--dry' in a: print('\nPOLISH OK (dry run, nothing written)'); sys.exit(0)
if not SITE:
    n = merge_fixes(a[a.index('--fixes') + 1])
    print(f'\n{len(done)} polish entries merged into the fixes ({n} entries). Rebuild (step 4) to apply.\nPOLISH OK')
    sys.exit(0)

# ---- site mode: rewrite the rows in place
J = lambda x: json.dumps(x, ensure_ascii=False)
changed_files = set()
for tag, (c, i, nr, _) in done.items():
    path = os.path.join(repo, 'public/data', files[c])
    src = open(path).read()
    m = re.search(r'^const ' + re.escape(c) + r'\s*=\s*\[\n', src, re.M)
    end = src.index('\n];', m.end() - 1)
    old_line = J(banks[c][i])
    seg = src[m.end():end]
    if seg.count(old_line) == 1: seg = seg.replace(old_line, J(nr))
    else:                                   # row not written one-per-line as emit.py does: rewrite the whole array
        rows = banks[c]; rows[i] = nr; seg = ',\n'.join(J(r) for r in rows)
    banks[c][i] = nr
    src = src[:m.end()] + seg + src[end:]
    open(path, 'w').write(src); changed_files.add(files[c])
ipath = os.path.join(repo, 'public/index.html'); h = open(ipath).read()
today = datetime.date.today().strftime('%Y%m%d')
for f in changed_files:
    m = re.search(r'data/' + re.escape(f) + r'\?v=([\w-]+)', h)
    old = m.group(1)
    nv = today + (chr(ord(old[-1]) + 1) if old.startswith(today) and old[-1].isalpha() else 'a')
    h = h.replace(f'data/{f}?v={old}', f'data/{f}?v={nv}')
    print(f'{f}: ?v={old} → {nv}')
open(ipath, 'w').write(h)
n = merge_fixes(os.path.join(repo, 'samplex-fixes', group + '.json'))
print(f'{len(done)} row(s) rewritten; samplex-fixes/{group}.json now has {n} entries.\nPOLISH OK')
