"""The receipt: where did every question of every PDF go? Run after build.py; it must end in RECEIPT OK.

    python3 receipt.py config.json

extract.py (typed samplex) or pool.py (mixed sources) writes <work>/read_log.json: one line per question as it was
read, with what happened to it. This script follows each one to the bank and to the .site.json file and fails when
  * a question was lost: same exam and number as another one but a different question, a re-listed copy that matches
    nothing, no topic, or missing from the bank or the site file;
  * a paper's numbering has holes nobody has explained. Look at the page: add what was missed, or list the numbers the
    samplex really does not have in config "known_gaps": {"SETKEY": [12, 40]};
  * a set in the config has no questions, or a question has no answer.
Questions left out as out of scope are listed, never hidden. A copy of the receipt goes into the .site.json file, and
site_receipt.py (load-samplex-to-site) carries it on to the site.
"""
import collections, json, os, re
from common import load_config, wpath, load_json, dump_json

FINE = {'pooled', 'copy', 'relisted', 'out of scope'}      # every other fate is a lost question

def receipt(cfg, log, items, units, site):
    """(rows per PDF and set, problems)"""
    bad, ids = [], {i['id'] for i in items}
    placed = collections.Counter(m for u in units for m in u['members'])
    on_site = collections.Counter(t for u in site['units'] for t in u['tags'])
    rows = collections.OrderedDict()
    for r in log:
        c = rows.setdefault((r['pdf'], r['set']), collections.Counter()); c['read'] += 1; c[r['fate']] += 1
        where = f"{r['id']} ({r['pdf']} p.{r['page']}) {r['stem'][:80]!r}"
        if r['fate'] not in FINE: bad.append(f"LOST, {r['fate']}: {where}")
        elif r['fate'] == 'pooled' and r['id'] not in ids: bad.append(f'LOST, not in items.json: {where}')
    key = {r['id']: r.get('key') for r in log}
    bad += [f"{i['id']}: no answer" + (f", but the paper prints {key[i['id']]!r}" if key.get(i['id']) else '') + f": {i['stem'][:80]!r}" for i in items if not (i['ans'] or i['anstext'])]
    known = {r['id'] for r in log if r['fate'] == 'pooled'}
    bad += [f'{i}: in the bank but never read from a PDF' for i in sorted(ids - known)]
    for i in sorted(ids):
        if placed[i] != 1: bad.append(f'{i}: in {placed[i]} questions of the bank, should be 1')
        if on_site[i] != 1: bad.append(f'{i}: in {on_site[i]} questions of the site file, should be 1')
    for s in cfg['sets']:
        ns = {r['n'] for r in log if r['set'] == s['key']}
        if not ns: bad.append(f"{s['key']}: no questions read"); continue
        gap = sorted(set(range(1, max(ns) + 1)) - ns - set(cfg.get('known_gaps', {}).get(s['key'], [])))
        if gap: bad.append(f"{s['key']}: numbers {gap} were not read. Look at the page, then add them or list them in \"known_gaps\"")
    return rows, bad

if __name__ == '__main__':
    cfg = load_config()
    path = re.sub(r'\.pdf$', '', cfg['out_pdf']) + '.site.json'
    log, site = load_json(wpath(cfg, 'read_log.json')), load_json(path)
    if not log: raise SystemExit('no read_log.json: run extract.py or pool.py again')
    if not site: raise SystemExit(f'{path} is missing: run build.py first')
    units = load_json(wpath(cfg, 'units.json')); late = []
    if cfg.get('sections'):
        raws, two = [wpath(cfg, f"raw_{s['sec']}.json") for s in cfg['sections']], wpath(cfg, 'second_read.json')
        if not os.path.exists(two) or os.path.getmtime(two) < max(map(os.path.getmtime, raws)): late = ['run second_read.py: the papers have not been read a second time since they were extracted']
        elif not load_json(two)['ok']: late = [f"second_read.py: {len(load_json(two)['to_check'])} lines still to check"]
    rows, bad = receipt(cfg, log, load_json(wpath(cfg, 'items.json')), units, site)
    bad += late
    for (pdf, s), c in rows.items():
        print(f"{pdf} · {s}: {c['read']} read" + ''.join(f', {n} {k}' for k, n in c.items() if k != 'read'))
    out = [r for r in log if r['fate'] == 'out of scope']
    if out:
        open(wpath(cfg, 'out_of_scope.txt'), 'w').write('\n'.join(f"{r['id']}: {r['stem']}" for r in out) + '\n')
        print(f"{len(out)} left out as out of scope: skim {wpath(cfg, 'out_of_scope.txt')} for any that belong")
    print(f"\n{sum(c['read'] for c in rows.values())} read -> {sum(c['pooled'] for c in rows.values())} pooled -> {len(units)} questions in the bank")
    site['receipt'] = {'ok': not bad, 'read': len(log), 'pooled': sum(c['pooled'] for c in rows.values()), 'units': len(units),
                       'papers': [{'pdf': p, 'set': s, **c} for (p, s), c in rows.items()]}
    json.dump(site, open(path, 'w'), ensure_ascii=False)
    for b in bad: print('  ✗', b)
    print('RECEIPT OK' if not bad else f'RECEIPT: {len(bad)} PROBLEMS')
    raise SystemExit(1 if bad else 0)
