"""Put the best canonical first on every concepts.txt line, in place.

    python3 order_concepts.py config.json

Best = has choices, has a rationale, carries a printed key (not a key written for the bank, not a key
read off a rationale), then newest set. A line whose comment contains "keep" is left as written — use it
when the newest version has a wrong key and an older one should lead ("26C4-40 25L4a-25 27C4-64  # keep").
"""
from common import load_config, wpath, load_json
cfg = load_config()
order = {s: i for i, s in enumerate(cfg['_set_order'])}
I = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
def key(x):
    i = I[x]; f = i.get('flags', [])
    return (not i['ch'], not i['blocks'], 'claude_key' in f, 'key_from_rationale' in f, order[i['set']], i['n'])
out = []
for line in open(wpath(cfg, 'concepts.txt')):
    body, hsh, com = line.rstrip('\n').partition('#')
    ids = body.split()
    if len(ids) > 1 and 'keep' not in com:
        for x in ids: assert x in I, f'unknown id {x}'
        ids.sort(key=key); line = ' '.join(ids) + (f'   #{com}' if hsh else '') + '\n'
    out.append(line if line.endswith('\n') else line + '\n')
open(wpath(cfg, 'concepts.txt'), 'w').write(''.join(out))
print('reordered', wpath(cfg, 'concepts.txt'))
