"""The receipt: where did every question of every PDF go? The last step, after build.py and verify.py; it must end in
RECEIPT OK. After another build.py, run verify.py and this again: load_bank.py refuses a bank without it.

    python3 receipt.py config.json

extract.py (typed samplex) or pool.py (mixed sources) writes <work>/read_log.json: one line per question as it was
read, with what happened to it. This script follows each one to the bank and to the .site.json file and fails when
  * a question was lost: same exam and number as another one but a different question, a re-listed copy that matches
    nothing, no topic, or missing from the bank or the site file;
  * a paper's numbering has holes nobody has explained. Look at the page: add what was missed, or list the numbers the
    samplex really does not have in config "known_gaps": {"SETKEY": [12, 40]};
  * a set in the config has no questions, a question has no answer, or one row holds several answers;
  * a page or a PDF beside the samplexes was never read ("skipped_pages", "skipped_files" when that is right);
  * verify.py was not run on this build, or found a problem not listed with its reason in config "verify_accepted";
  * the trans check has something to settle. No trans at all, or none for some topics, does not fail: tell the user.
Questions left out as out of scope are listed, never hidden. A copy of the receipt and of
the check results ("checks", with a digest of the questions) goes into the .site.json file, and
site_receipt.py (load-samplex-to-site) carries it on to the site.
"""
import collections, glob, json, os, re, subprocess
from common import load_config, wpath, load_json, dump_json, digest, bank_stamp, verify_state
import trans_check

FINE = {'pooled', 'copy', 'relisted', 'out of scope'}      # every other fate is a lost question

def unread(cfg, count):
    """pages and files nobody told the scripts to read; count(path) = number of pages"""
    at = lambda p: os.path.normpath(p if os.path.isabs(p) else os.path.join(cfg['_base'], p))
    skip = {at(p): r for p, r in cfg.get('skipped_pages', {}).items()}; bad = []
    pages = collections.defaultdict(set); whole = {at(s['pdf']) for s in [*cfg.get('list_sources', []), *cfg.get('sources', []), *([cfg] if cfg.get('pdf') else [])]}
    for s in cfg.get('sections', []): pages[at(s['pdf'])].update(range(s['pages'][0], s['pages'][-1] + 1))
    for p, got in sorted(pages.items()):
        if p in whole: continue
        left = sorted(set(range(1, count(p) + 1)) - got - {n for a, b in skip.get(p, []) for n in range(a, b + 1)})
        if left: bad.append(f'{os.path.basename(p)}: pages {left} belong to no section. Add the papers on them, or list them in "skipped_pages": {{"file.pdf": [[from, to]]}}')
    used = whole | set(pages) | {at(p) for v in cfg.get('trans', {}).values() for p in ([v] if isinstance(v, str) else v)} | {at(p) for p in cfg.get('skipped_files', [])} | {at(cfg['out_pdf'])}
    for f in sorted({f for p in whole | set(pages) for f in glob.glob(os.path.join(glob.escape(os.path.dirname(p)), '*.[pP][dD][fF]'))} - used):
        bad.append(f'{os.path.basename(f)}: this file lies beside the samplexes but was not read. Add it, or list it in "skipped_files"')
    return bad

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
    for r in log:
        many = re.findall(r'\b[A-H]\b', r.get('key') or '')
        if len(many) > 1 and r['fate'] == 'pooled' and not r.get('pair'): bad.append(f"{r['id']}: the paper prints {len(many)} answers in this row ({' '.join(many)}): split it into its questions with patch_items.json")
    known = {r['id'] for r in log if r['fate'] == 'pooled'}
    bad += [f'{i}: in the bank but never read from a PDF' for i in sorted(ids - known)]
    for i in sorted(ids):
        if placed[i] != 1: bad.append(f'{i}: in {placed[i]} questions of the bank, should be 1')
        if on_site[i] != 1: bad.append(f'{i}: in {on_site[i]} questions of the site file, should be 1')
    for s in cfg['sets']:
        ns = {r['n'] for r in log if r['set'] == s['key']}
        if not ns: bad.append(f"{s['key']}: no questions read"); continue
        gap = sorted(set(range(1, int(max(ns)) + 1)) - ns - set(cfg.get('known_gaps', {}).get(s['key'], [])))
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
        raws, two = [wpath(cfg, 'items.json'), *(wpath(cfg, f"raw_{s['sec']}.json") for s in cfg['sections'])], wpath(cfg, 'second_read.json')
        if not os.path.exists(two) or os.path.getmtime(two) < max(map(os.path.getmtime, raws)): late = ['run second_read.py: the papers have not been read a second time since they were last pooled']
        elif not load_json(two)['ok']: late = [f"second_read.py: {len(load_json(two)['to_check'])} lines still to check"]
    rows, bad = receipt(cfg, log, load_json(wpath(cfg, 'items.json')), units, site)
    bad += late + unread(cfg, lambda p: int(re.search(r'Pages:\s*(\d+)', subprocess.run(['pdfinfo', p], capture_output=True, text=True, check=True).stdout).group(1)))
    verified, open_, fine = verify_state(load_json(wpath(cfg, 'verify.json')), bank_stamp(cfg, site), cfg.get('verify_accepted', {}))
    trans, unsettled = trans_check.result(cfg, site['units'], load_json(wpath(cfg, 'trans_check.json'), {}), trans_check.page_text(trans_check.read_trans(cfg)))
    bad += open_ + [f'trans_check.py: {b}' for b in unsettled]
    for (pdf, s), c in rows.items():
        print(f"{pdf} · {s}: {c['read']} read" + ''.join(f', {n} {k}' for k, n in c.items() if k != 'read'))
    out = [r for r in log if r['fate'] == 'out of scope']
    if out:
        open(wpath(cfg, 'out_of_scope.txt'), 'w').write('\n'.join(f"{r['id']}: {r['stem']}" for r in out) + '\n')
        print(f"{len(out)} left out as out of scope: skim {wpath(cfg, 'out_of_scope.txt')} for any that belong")
    print(f"\n{sum(c['read'] for c in rows.values())} read -> {sum(c['pooled'] for c in rows.values())} pooled -> {len(units)} questions in the bank")
    site['receipt'] = {'ok': not bad, 'read': len(log), 'pooled': sum(c['pooled'] for c in rows.values()), 'units': len(units),
                       'papers': [{'pdf': p, 'set': s, **c} for (p, s), c in rows.items()]}
    site['checks'] = {'verify': verified, 'trans': trans, 'digest': digest(site['units'])}
    for p, r in fine: print(f'verify.py, accepted as a false alarm: {p} — {r}')
    if trans['status'] == 'not done': print(f"TRANS CHECK NOT DONE: {trans['why']}. Tell the user")
    else: print('trans check: ' + ', '.join(f'{n} {k}' for k, n in trans['counts'].items()))
    json.dump(site, open(path, 'w'), ensure_ascii=False)
    for b in bad: print('  ✗', b)
    print('RECEIPT OK' if not bad else f'RECEIPT: {len(bad)} PROBLEMS')
    raise SystemExit(1 if bad else 0)
