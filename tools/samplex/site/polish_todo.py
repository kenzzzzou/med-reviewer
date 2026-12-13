#!/usr/bin/env python3
"""List the rationales that are not in house style (house_style.py), one work file per exam, for step 5b.

Usage:
  python3 -I polish_todo.py banks.json OUTDIR                      a load in progress (rows from build_banks.py)
  python3 -I polish_todo.py --site REPO --group GROUP_ID OUTDIR    a samplex already on the site
  [--all]  list every item, even those already in house style

Writes OUTDIR/todo_<CONST>.txt (one per exam, in exam order) and OUTDIR/todo.json
({"source": ..., "consts": {CONST: [tags]}}), and prints per exam how many items need polishing.
Each item shows its key (the first source tag — the key polish files and fixes use), stem, choices with the
keyed one starred, the problems found, the current main rationale HTML, and each "Also asked as" version's
stem → answer and additions HTML.
"""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import house_style as HS

a = sys.argv[1:]
ALL = '--all' in a
a = [x for x in a if x != '--all']
if a[0] == '--site':
    repo, group, out = a[1], a[a.index('--group') + 1], a[-1]
    reg = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo]))
    folders = [k for k in reg['catOrder'] if reg['categories'][k]['parent'] == group]
    consts = [reg['exams'][e]['raw'] for e in reg['examOrder'] if reg['exams'][e]['category'] in folders and reg['exams'][e]['raw']]
    reg = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, '--banks', ','.join(consts)]))
    banks = {c: reg['banks'][c] for c in consts}
    source = {'site': repo, 'group': group}
else:
    out = a[1]
    banks = json.load(open(a[0]))['banks']
    source = {'banks': os.path.abspath(a[0])}
os.makedirs(out, exist_ok=True)

summary = {'source': source, 'consts': {}}
total = need = 0
for const, rows in banks.items():
    lines, tags = [], []
    for i, r in enumerate(rows):
        total += 1
        probs = HS.check(r)
        if not probs and not ALL: continue
        need += bool(probs)
        tag = HS.first_tag(r) or f'#{const}:{i}'
        tags.append(tag)
        main, also, _ = HS.split(r[4])
        ch = '\n'.join(f"  {'★' if k == r[3] else ' '} {'ABCDEFGH'[k]}) {c}" for k, c in enumerate(r[2]))
        lines.append(f'=== {tag}   [{const} #{i + 1}]\nPROBLEMS: ' + ('; '.join(probs + HS.minor(r)) or 'none') +
                     f'\nQ: {r[1].replace(chr(0x200b), "")}\n{ch}\n--- main rationale ---\n{main}\n')
        vs = HS.versions(also)
        if vs:
            lines.append('--- also asked as ---')
            for seg in re.split(r'(?=<li><span class="rx-tag">)', also)[1:]:
                vt = HS.text(re.match(r'<li><span class="rx-tag">(.*?)</span>', seg).group(1))
                head = HS.text(seg.split('<div class="rx-vx">')[0])
                lines.append(f'[{vt}] {head.strip()}\n{vs.get(vt, "") or "(no additions)"}')
            lines.append('')
    summary['consts'][const] = tags
    with open(os.path.join(out, f'todo_{const}.txt'), 'w') as f:
        f.write(f'# {const}: {len(tags)} item(s) to polish\n\n' + '\n'.join(lines))
    print(f'{const}: {len(tags)}/{len(rows)} to polish')
json.dump(summary, open(os.path.join(out, 'todo.json'), 'w'), ensure_ascii=False, indent=1)
print(f'TOTAL: {need}/{total} not in house style → {out}/todo_*.txt')
