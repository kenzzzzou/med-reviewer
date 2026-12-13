"""Adding a new samplex to an existing bank: where does each new item belong?

    python3 update.py config.json

Run after extract.py (with the old and new PDFs in "sources") and candidates.py (which
already appended exact repeats to the right concepts.txt lines). For every item of a
set marked "new": true in config.json that is still not in concepts.txt, writes the
three most similar existing units to <work>/update_candidates.txt, with each unit's
canonical stem and answer. Read it, then in concepts.txt either append the item to the
matching unit's line or leave it out (it becomes a new single unit). Every decision is
yours; nothing here edits concepts.txt.
"""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from common import load_config, wpath, load_json

cfg = load_config()
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
new_sets = {s['key'] for s in cfg['sets'] if s.get('new')}
assert new_sets, 'mark the new exam sets with "new": true in config.json "sets"'
lines = [l.split('#')[0].split() for l in open(wpath(cfg, 'concepts.txt'))]
lines = [l for l in lines if l]
placed = {x for l in lines for x in l}
units = lines + [[k] for k in items if k not in placed and items[k]['set'] not in new_sets]   # existing units (old items)
todo = [k for k, i in items.items() if i['set'] in new_sets and k not in placed]
done = [k for k, i in items.items() if i['set'] in new_sets and k in placed]
docs = [' '.join(items[m]['stem'] + ' ' + items[m]['anstext'] for m in u if items[m]['set'] not in new_sets) for u in units]
vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english').fit(docs + [items[k]['stem'] for k in todo])
U = vec.transform(docs)
with open(wpath(cfg, 'update_candidates.txt'), 'w') as f:
    for k in todo:
        i = items[k]
        s = cosine_similarity(vec.transform([i['stem'] + ' ' + i['anstext']]), U)[0]
        f.write(f"\n[{k}] (topic {i['topic']}) {i['stem'][:180]} => {i['ans']}. {i['anstext'][:70]}\n")
        for n in s.argsort()[::-1][:3]:
            c = items[units[n][0]]
            f.write(f"   {s[n]:.2f} unit {units[n][0]} ({len(units[n])} items) {c['stem'][:150]} => {c['anstext'][:60]}\n")
print(f'new sets {sorted(new_sets)}: {len(done) + len(todo)} items, {len(done)} already placed (exact repeats), {len(todo)} to decide')
print('wrote', wpath(cfg, 'update_candidates.txt'))
