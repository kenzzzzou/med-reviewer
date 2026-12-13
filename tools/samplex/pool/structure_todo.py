"""List what each pooled item still needs for the full rationale layout (mixed sources).

    python3 structure_todo.py config.json

Every row should read: ★ answer → rationale → Why not the others → Takeaway. A single compiled TGC
samplex already has all four; separate batch papers usually don't (many explain only the answer,
few have a takeaway, answer keys have nothing). Run after units.py and after notes.json has its
"rationales". Writes <work>/structure_todo_NN.txt per topic, listing for each unit:
  uid, what it needs (STAR = one-line reason for the ★ answer, WHY = why-not for the listed wrong
  choices, TAKEAWAY = takeaway),
  stem, choices with the key marked, and the rationale it already has.
Write the missing parts to <work>/structure_NN.json, one file per topic, as you finish it:
  {"stars": {"UID": "..."}, "why_not": {"UID": {"B": "...", "C": "...", "D": "..."}}, "takeaways": {"UID": "..."}}
The row then reads like a compiled TGC samplex:
  ★ Gout. Sudden severe 1st MTP inflammation is podagra.
  Why not the others: A (hallux valgus) is a chronic malalignment, not an acute inflammation. B (…) …
  A normal serum uric acid during a flare is expected, not reassuring.        (italic takeaway)
Rules for what you write (it is shown marked ✎):
  - Star: one short sentence after the answer saying why it is right (the bank prints "★ Answer." first).
  - Why not: per wrong choice, text that continues after the printed label "A (choice)" — start with a
    verb: "is a chronic malalignment, not an acute inflammation." Say what that choice actually is or
    when it WOULD be right, not just "it is incorrect". Agree with the samplex rationale and the key.
  - Takeaway: one line, the testable fact or rule (numbers, cutoffs, drug names exact), the kind of
    line a student would highlight. Not a restatement of the stem.
build.py merges these files and stops until nothing is missing. Re-run this to see what is left.
"""
import os, collections
from common import load_config, wpath, load_json, plain, load_structure, structure_needs, missing_why
cfg = load_config()
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
units = load_json(wpath(cfg, 'units.json'))
notes = load_json(wpath(cfg, 'notes.json'), {})
RAT = notes.get('rationales', {})
STAR, WHY, TAKE = load_structure(cfg, notes)
by = collections.defaultdict(list); tot = collections.Counter()
for u in units:
    c = items[u['uid']]
    need = structure_needs(cfg, c, STAR, WHY, TAKE)
    if not need: continue
    for n in need: tot[n] += 1
    wrong = missing_why(c, WHY) if 'why_not' in need else []
    rat = ' '.join(plain(b['t']) if b.get('t') else '[table: ' + plain(' / '.join(' '.join(r) for r in b['rows'])) + ']' if b['k'] == 'table'
                   else '[picture]' if b['k'] == 'diag' else '' for b in c['blocks']).strip() or ('✎ ' + plain(RAT.get(u['uid'], '')))
    ch = ' | '.join(f'{"*" if L == c["ans"] else ""}{L}. {x}' for L, x in zip('ABCDE', c['ch']))
    by[u['topic']].append(f"{u['uid']}  ×{u['n']}  NEEDS: {' + '.join(('WHY ' + ','.join(wrong)) if n == 'why_not' else n.upper() for n in need)}\n"
                          f"  Q: {plain(c.get('case', ''))[:300] + ' // ' if c.get('case') else ''}{c['stem']}\n  CH: {ch or '(no choices)'}  KEY: {c['ans']} {c['anstext']}\n"
                          f"  R: {rat[:900]}\n")
for t, rows in sorted(by.items()):
    open(wpath(cfg, f'structure_todo_{t:02d}.txt'), 'w').write(f'# topic {t:02d}: {len(rows)} units -> write work/structure_{t:02d}.json\n\n' + '\n'.join(rows))
print(f"still needed: {tot['star']} ★ reasons, {tot['why_not']} why-not, {tot['takeaway']} takeaways in {len(by)} topics"
      + ''.join(f"\n  topic {t:02d}: {len(r)} units -> structure_todo_{t:02d}.txt" for t, r in sorted(by.items())))
