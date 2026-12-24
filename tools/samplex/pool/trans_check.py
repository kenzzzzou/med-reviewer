"""Does the lecture trans agree with the samplex's keys? Most repeated questions first. It never changes a key.

    python3 trans_check.py config.json            after units.py: writes the passages to read
    python3 trans_check.py config.json --check    after filling in the verdicts; then run build.py

config: "trans": {"1": ["src/11 Cardiovascular.pdf"], "2": [...]}    the trans of each topic key
        "trans_check_min": 2                                          optional: questions asked this often (1 = all)

Writes <work>/trans_review.txt (question, choices, key, and the best matching passages with file and page) and
<work>/trans_check.json, one entry per question to fill in:
  {"verdict": "supports" | "contradicts" | "not found", "where": "11 Cardiovascular.pdf p.5", "quote": "the trans's words",
   "says": "contradicts only: what the trans gives as the answer"}
Judge from the passage, not from memory; open the page when the passage is cut. "contradicts" only when the trans gives
another answer to this same question. --check looks every quote up on its page, so a verdict cannot rest on words
that are not there. A contradiction becomes a ⚠ note in the PDF and on the site. --check records its result in
<work>/trans_result.json. receipt.py does the same check once more on the finished bank, so a key or a question that
changed since is found, and the result goes into the bank for the user to hear.
"""
import collections, os, re, subprocess, sys
from common import load_config, wpath, load_json, dump_json, squash

def pages(path):
    r = subprocess.run(['pdftotext', path, '-'], capture_output=True, text=True)
    if r.returncode: raise SystemExit(f'cannot read {path}: {r.stderr.strip()[:200]}')
    return r.stdout.split('\f')

def passages(name, pp, size=14, step=7):
    for n, p in enumerate(pp, 1):
        lines = [l.strip() for l in p.split('\n') if re.search(r'[^\W\d]', l)]
        for k in range(0, max(1, len(lines) - size + step), step):
            if sum(bool(re.match(r'\d+\.\d', l)) for l in lines[k:k + size]) >= size / 3: continue      # table of contents
            if lines[k:k + size]: yield f'{name} p.{n}', '\n'.join(lines[k:k + size])

def problems(todo, V, text):
    """(what is wrong with the verdicts, counts)"""
    bad, c = [], collections.Counter()
    for uid, key in todo:
        v = V.get(uid) or {}; c[v.get('verdict') or 'not filled in'] += 1
        if v.get('verdict') not in ('supports', 'contradicts', 'not found'): bad.append(f'{uid}: no verdict'); continue
        if v.get('key') != key: bad.append(f'{uid}: judged for the key “{v.get("key")}”, which is now “{key}”: judge it again'); continue
        if v['verdict'] == 'not found': continue
        if len(squash(v.get('quote') or '')) < 12: bad.append(f'{uid}: "{v["verdict"]}" needs the trans\'s words in "quote"'); continue
        if squash(v['quote']) not in text.get(v.get('where'), ''): bad.append(f'{uid}: these words are not on {v.get("where")}: “{v["quote"][:80]}”')
        if v['verdict'] == 'contradicts' and not v.get('says'): bad.append(f'{uid}: say what the trans gives as the answer ("says")')
    return bad, c

def to_judge(cfg, units):
    """([(uid, key)] most repeated first, topics with repeated questions but no trans)"""
    have = {t for t, fs in cfg.get('trans', {}).items() if fs}
    units = sorted((u for u in units if u['n'] >= cfg.get('trans_check_min', 2)), key=lambda u: -u['n'])
    return [(u['uid'], u['anstext']) for u in units if str(u['topic']) in have], sorted({str(u['topic']) for u in units} - have)

def result(cfg, units, V, text):
    """(checks["trans"] of the bank, what is left to settle)"""
    todo, skipped = to_judge(cfg, units); bad, c = problems(todo, V, text)
    names = ', '.join(cfg.get('topics', {}).get(t, {}).get('name', t) for t in skipped)
    why = ('no "trans" in config.json: the keys were not checked against any trans' if not cfg.get('trans')
           else f'partly: no trans for {names}; {len(todo)} questions of the other topics were checked' if skipped and todo
           else f'no trans for {names}' if skipped else '' if todo else f'no question was asked {cfg.get("trans_check_min", 2)}+ times')
    return {'status': 'problems' if bad else 'not done' if why else 'ok', 'why': f'{len(bad)} to settle' if bad else why, 'counts': dict(c)}, bad

def read_trans(cfg):
    return {t: [(os.path.basename(f), pages(f if os.path.isabs(f) else os.path.join(cfg['_base'], f))) for f in ([fs] if isinstance(fs, str) else fs)] for t, fs in cfg.get('trans', {}).items() if fs}

def page_text(docs): return {f'{f} p.{n}': squash(p) for fs in docs.values() for f, pp in fs for n, p in enumerate(pp, 1)}

if __name__ == '__main__':
    cfg = load_config()
    if not cfg.get('trans'):
        dump_json(result(cfg, [], {}, {})[0], wpath(cfg, 'trans_result.json'))
        raise SystemExit('TRANS CHECK: not done. No "trans" in config.json: tell the user the keys were not checked against any trans')
    items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}; least = cfg.get('trans_check_min', 2)
    units = [{**u, 'anstext': items[u['uid']]['anstext']} for u in load_json(wpath(cfg, 'units.json'))]; docs = read_trans(cfg)
    for t, fs in docs.items():
        for f, pp in fs:
            if sum(len(p) for p in pp) < 200 * len(pp): print(f'CHECK {f}: hardly any text (scanned?), read it by eye')
    path = wpath(cfg, 'trans_check.json'); V = load_json(path, {})
    todo, skipped = to_judge(cfg, units); topic = {u['uid']: (str(u['topic']), u['n']) for u in units}
    if skipped: print('no trans for topic', ', '.join(skipped), '— tell the user these were not checked')
    if '--check' in sys.argv:
        R, bad = result(cfg, units, V, page_text(docs)); dump_json({**R, 'problems': bad}, wpath(cfg, 'trans_result.json'))
        print(f'{len(todo)} questions asked {least}+ times: ' + ', '.join(f'{n} {k}' for k, n in sorted(R['counts'].items(), key=lambda x: -x[1])))
        for uid, _ in todo:
            if V.get(uid, {}).get('verdict') == 'contradicts': print(f"  ⚠ {uid}: key “{V[uid].get('key')}”, trans “{V[uid].get('says')}” ({V[uid].get('where')})")
        for b in bad: print('  ✗', b)
        print('TRANS CHECK OK' if not bad else f'TRANS CHECK: {len(bad)} to settle'); raise SystemExit(1 if bad else 0)
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import linear_kernel
    out = []
    for t, fs in docs.items():
        P = [x for f, pp in fs for x in passages(f, pp)]
        vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english'); M = vec.fit_transform(p for _, p in P)
        for uid in (k for k, _ in todo if topic[k][0] == t):
            c = items[uid]
            sim = linear_kernel(vec.transform([f"{c['stem']} {c['stem']} {' '.join(c['ch'])}"] + [f"{x} {x} {x} {c['stem']}" for x in c['ch']]), M)
            best, s = [], sim.max(axis=0)
            def take(row, n):      # the n best pages not listed yet
                for k in row.argsort()[::-1]:
                    if n and row[k] > 0 and P[k][0] not in {P[b][0] for b in best}: best.append(k); n -= 1
            take(sim[0], 3)
            for row in sim[1:]: take(row, 1)      # every choice on its own: the trans may explain another one than the key
            out.append(f"[{uid}] ×{topic[uid][1]} {c['stem']}\n   " + ' | '.join(f"{'ABCDE'[n]}. {x}" for n, x in enumerate(c['ch'])) + f"\n   KEY {c['ans']}. {c['anstext']}\n"
                       + ''.join(f'   --- {P[k][0]} ({s[k]:.2f})\n' + ''.join(f'       {l}\n' for l in P[k][1].split('\n')) for k in best))
    old = {k: v for k, v in V.items() if any(k == a and v.get('key') == b for a, b in todo)}
    dump_json({uid: old.get(uid, {'key': key, 'verdict': '', 'where': '', 'quote': '', 'says': ''}) for uid, key in todo}, path)
    open(wpath(cfg, 'trans_review.txt'), 'w').write('\n'.join(out))
    print(f'{len(todo)} questions to judge ({sum(bool(v.get("verdict")) for v in old.values())} judged already) -> trans_review.txt; fill in trans_check.json, then --check')
