"""Turn concepts.txt into units (pooled items) and flag key conflicts.

    python3 units.py config.json

Reads <work>/concepts.txt (one cluster per line, canonical item first) and writes
<work>/units.json. Every item not listed becomes a unit of its own. Prints the repeat
profile, per-topic counts, and AUTO-CONFLICT lines for members that share the same
choice list but carry different keys — look at each one and decide what kind it is.
"""
import collections
from common import load_config, wpath, load_json, dump_json

cfg = load_config()
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
order = {s: i for i, s in enumerate(cfg['_set_order'])}
seen, clusters = {}, []
for ln, line in enumerate(open(wpath(cfg, 'concepts.txt')), 1):
    ids = line.split('#')[0].split()
    if not ids: continue
    for x in ids:
        assert x in items, f'concepts.txt line {ln}: unknown id {x}'
        assert x not in seen, f'concepts.txt line {ln}: {x} already in the cluster of {seen[x]}'
        seen[x] = ids[0]
    clusters.append(ids)
for k in items:
    if k not in seen: clusters.append([k])
units = []
for c in clusters:
    sets = sorted({items[x]['set'] for x in c}, key=order.get)
    units.append({'uid': c[0], 'members': c, 'sets': sets, 'n': len(sets), 'topic': items[c[0]]['topic']})
    for a in c:
        for b in c:
            A, B = items[a], items[b]
            if a < b and sorted(A['ch']) == sorted(B['ch']) and A['anstext'] != B['anstext']:
                print('AUTO-CONFLICT', a, A['anstext'][:40], '|', b, B['anstext'][:40])
units.sort(key=lambda u: (u['topic'], -u['n'], order[items[u['uid']]['set']], items[u['uid']]['n']))
dump_json(units, wpath(cfg, 'units.json'))
print(len(items), 'items ->', len(units), 'units')
print('repeat profile', sorted(collections.Counter(u['n'] for u in units).items(), reverse=True))
print('per topic', sorted(collections.Counter(u['topic'] for u in units).items()))
