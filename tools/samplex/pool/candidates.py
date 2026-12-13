"""Material for deciding which items are the same question (the judgment step).

    python3 candidates.py config.json            # first pass
    python3 candidates.py config.json --second   # after writing concepts.txt

Writes, in <work>:
  topic_NN.txt      every item of topic NN on one line: id, stem, key and answer text.
                    Read these in full — this is where clusters are actually decided.
  candidates.txt    first pass: for each item, its top matches in LATER sets (TF-IDF > 0.30).
  candidates2.txt   second pass: same-topic pairs from different sets that are still in
                    different units (cosine > 0.33, stem + choices). Catches misses.
  concepts.txt      exact repeats are grouped for you first (different sets, no figure,
                    same choices, same key, stems differing only in names/numbers/filler),
                    marked "# auto". Lines already in concepts.txt are kept; an exact repeat
                    of an item already on a line is appended to that line ("# +auto").
Then finish <work>/concepts.txt by hand: one cluster per line, canonical item first,
ids separated by spaces, '#' starts a comment. Items not listed stay single. You may
edit or delete any auto line.
"""
import sys, json, re
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import os
from common import load_config, wpath, load_json, exact_repeat

cfg = load_config()
items = load_json(wpath(cfg, 'items.json'))
order = {s: i for i, s in enumerate(cfg['_set_order'])}
second = '--second' in sys.argv

if not second:
    for t in sorted({i['topic'] for i in items if i['topic'] is not None}):
        with open(wpath(cfg, f'topic_{int(t):02d}.txt'), 'w') as f:
            for i in items:
                if i['topic'] == t:
                    f.write(f"{i['id']}: {i['stem']} => {i['ans']}. {i['anstext']}\n")
    X = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english').fit_transform([i['stem'] + ' ' + i['anstext'] for i in items])
    S = cosine_similarity(X)
    with open(wpath(cfg, 'candidates.txt'), 'w') as f:
        for a, i in enumerate(items):
            c = sorted([(S[a, b], b) for b, j in enumerate(items) if order[j['set']] > order[i['set']] and S[a, b] >= 0.30], reverse=True)[:3]
            if not c: continue
            f.write(f"\n[{i['id']}] (topic {i['topic']}) {i['stem'][:160]} => {i['anstext'][:70]}\n")
            for s, b in c:
                j = items[b]; f.write(f"   {s:.2f} [{j['id']}] (topic {j['topic']}) {j['stem'][:160]} => {j['anstext'][:70]}\n")
    # ---- exact repeats: group them automatically (union-find), merging into any existing concepts.txt
    cpath = wpath(cfg, 'concepts.txt')
    lines = [l.rstrip('\n') for l in open(cpath)] if os.path.exists(cpath) else []
    line_of = {}
    for n, l in enumerate(lines):
        for x in l.split('#')[0].split(): line_of[x] = n
    parent = {}
    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    npairs = 0
    for a, A in enumerate(items):
        for B in items[a + 1:]:
            if exact_repeat(A, B): parent[find(A['id'])] = find(B['id']); npairs += 1
    groups = {}
    for x in parent: groups.setdefault(find(x), []).append(x)
    added, newlines = 0, []
    for g in groups.values():
        if len(g) < 2: continue
        g.sort(key=lambda k: (order[next(i['set'] for i in items if i['id'] == k)], int(k.rsplit('-', 1)[1])))
        homes = {line_of[x] for x in g if x in line_of}
        loose = [x for x in g if x not in line_of]
        if len(homes) > 1:
            print('NOTE: exact repeats', g, 'sit on different concepts.txt lines', sorted(homes), '— merge them by hand if right'); continue
        if homes:
            n = homes.pop()
            if loose:
                body, _, com = lines[n].partition('#')
                lines[n] = body.rstrip() + ' ' + ' '.join(loose) + '   # ' + (com.strip() + ' ' if com.strip() else '') + '+auto: ' + ' '.join(loose)
                added += len(loose)
        else:
            newlines.append(' '.join(g) + '   # auto'); added += len(g)
    if newlines: lines += ['# --- auto: exact repeats (same choices, same key, same wording) — edit or delete if wrong'] + newlines
    open(cpath, 'w').write('\n'.join(lines) + '\n')
    print(f'{npairs} exact-repeat pairs; {added} ids grouped automatically into concepts.txt')
    print('wrote topic_NN.txt files and candidates.txt in', cfg['work_dir'])
else:
    unit = {}
    for line in open(wpath(cfg, 'concepts.txt')):
        ids = line.split('#')[0].split()
        for x in ids: unit[x] = ids[0]
    X = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english').fit_transform([i['stem'] + ' ' + ' '.join(i['ch']) for i in items])
    S = cosine_similarity(X); out = []
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            A, B = items[a], items[b]
            if A['set'] != B['set'] and A['topic'] == B['topic'] and unit.get(A['id'], A['id']) != unit.get(B['id'], B['id']) and S[a, b] > 0.33:
                out.append((S[a, b], A, B))
    with open(wpath(cfg, 'candidates2.txt'), 'w') as f:
        for s, A, B in sorted(out, key=lambda x: -x[0]):
            f.write(f"{s:.2f} {A['id']}[{unit.get(A['id'], A['id'])}] {A['stem'][:100]} => {A['anstext'][:45]}\n"
                    f"     {B['id']}[{unit.get(B['id'], B['id'])}] {B['stem'][:100]} => {B['anstext'][:45]}\n")
    print(f'wrote candidates2.txt ({len(out)} pairs) in', cfg['work_dir'])
