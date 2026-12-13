"""Fill the why-nots that need no judgement, before structure_todo.py lists what is left to write.

    python3 structure_auto.py config.json

Matching-type groups: each item of a group (same instruction, same choice list) has its own key, so a wrong
choice of one item is the answer of a sibling item: "B (Additive) is the match for “Salbutamol and ipratropium”."
Written to <work>/structure_auto.json as why_not entries (shown ✎, like everything written for the bank).
Siblings are looked up among all items, repeats included. Choices no sibling answers are left for structure_todo.py.
Hand-written why_not entries (structure_NN.json, notes.json) always win over these.
"""
import re, collections, os, json
from common import load_config, wpath, load_json, dump_json, plain, qtype, missing_why

cfg = load_config()
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
units = load_json(wpath(cfg, 'units.json'))

def gkey(it):
    return (re.sub(r'\W+', ' ', plain(it.get('case') or '')).strip(), tuple(re.sub(r'\W+', ' ', c.lower()).strip() for c in it['ch']))

groups = collections.defaultdict(dict)        # group → {answer text: stem}
for it in items.values():
    if qtype(it) != 'match' or not it['ch'] or it['ans'] not in 'ABCDE' or 'ABCDE'.index(it['ans']) >= len(it['ch']): continue
    groups[gkey(it)].setdefault(re.sub(r'\W+', ' ', it['anstext'].lower()).strip(), it['stem'].strip())

why, filled, left = {}, 0, 0
for u in units:
    it = items[u['uid']]
    if qtype(it) != 'match': continue
    need = missing_why(it, {})
    if not need: continue
    g = groups.get(gkey(it), {})
    for L in need:
        ch = re.sub(r'\W+', ' ', it['ch']['ABCDE'.index(L)].lower()).strip()
        stem = g.get(ch)
        if stem and stem != it['stem'].strip():
            why.setdefault(u['uid'], {})[L] = f'is the match for “{stem.rstrip(". ")}”.'; filled += 1
        else: left += 1
dump_json({'why_not': why}, os.path.join(cfg['work_dir'], 'structure_auto.json'))
print(f'matching groups: {filled} why-nots filled from sibling items in {len(why)} units; {left} wrong choices no sibling answers '
      f'(structure_todo.py lists them)')
