"""The site half of the receipt: is every question of the bank on the site, with the same answer? Run after emit.py;
it reads the site's own files, not the build's, and must end in SITE RECEIPT OK.

    python3 -I site_receipt.py BANK.site.json plan.json REPO [--unchecked "reason"]

Fails when a question is missing or there twice, another question stands in its place, its answer differs, it sits in the wrong exam (Exam 1 = asked 2+ times),
its "Asked in" line is wrong, or a ⚠ of the bank is gone. Corrections stored in samplex-fixes/ and rows the site kept are listed as explained.
Also fails when the bank carries no check results (receipt.py), unless --unchecked gives the reason.
"""
import html, json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import textfix as TF, house_style as HS

norm = lambda s: TF.bare(TF.lock_choices([str(s)])[0][0])
FOOT = re.compile(r'Asked in (\d+) sets?: (.*?)</span>')
SPELL = {'AOTA': 'All of the above', 'NOTA': 'None of the above'}
ALL = {norm(v) for v in SPELL.values()}

def wordings(u, fx):
    """the bank's question as it can read on the site: with its case, with the stem fixes, as one of its versions"""
    qs = TF.stems(TF.plain_stem(u.get('case') or ''), u['stem'])
    return [TF.with_pairs(q, p) for q in qs + [v['stem'] for v in u.get('also', [])] for p in ((), fx.get('stem'))]

def compare(D, plan, banks, fixes):
    """(problems, explained)"""
    bad, why, rows = [], [], []
    for t in plan['topics']:
        for kind, const in (('Exam 1', t['const_hy']), ('Exam 2', t['const_once'])):
            for r in banks.get(const, []):
                m = FOOT.search(r[4]); rows.append((kind, t['num'], r, int(m.group(1)) if m else 0, [html.unescape(x).strip() for x in m.group(2).split(' · ')] if m else []))
    num = {t['key']: t['num'] for t in D['topics']}; used = set()
    folder = {t.get('pdf_num', t['num']): t['num'] for t in plan['topics']}
    for u in D['units']:
        uid, tags = u['uid'], set(u['tags'])
        fx = next((fixes[t] for t in u['tags'] if t in fixes), {}); qs = wordings(u, fx)
        mine = any(TF.same_wording(fx['for'], q) for q in qs) if fx.get('for') else False      # is the stored fix this question's?
        if not mine and (fx.get('for') or fx.get('skip')): fx = {}
        hit = [k for k, x in enumerate(rows) if tags & set(x[4])]
        used |= set(hit)
        if not hit:
            (why if fx.get('skip') else bad).append(f'{uid}: ' + ('left out on purpose (stored "skip")' if fx.get('skip') else f'NOT ON THE SITE: {u["stem"][:80]!r}')); continue
        if len(hit) > 1: bad.append(f'{uid}: on the site {len(hit)} times'); continue
        kind, folder_num, r, n, have = rows[hit[0]]
        if set(have) != tags: bad.append(f'{uid}: "Asked in" lists {have}, the bank {u["tags"]}')
        if n != u['n'] or kind != ('Exam 1' if u['n'] >= 2 else 'Exam 2'): bad.append(f'{uid}: asked {u["n"]}× in the bank, but {n}× in {kind} on the site')
        if folder_num != folder.get(num[u['topic']]): bad.append(f'{uid}: in topic {folder_num} on the site, {num[u["topic"]]} in the bank')
        ch = ['True', 'False'] if u['ans'] in ('TRUE', 'FALSE') else TF.lock_choices([SPELL.get(c.strip(), c) for c in u['choices']])[0]
        at = {'TRUE': 0, 'FALSE': 1}.get(u['ans'], 'ABCDEFGH'.find(u['ans'] or '?'))
        want = ch[at] if 0 <= at < len(ch) else u['anstext']
        same = norm(r[2][r[3]]) == norm(want) and sorted(map(norm, r[2])) == sorted(map(norm, ch)) and len(ch) > 2 and not HS.is_rule(r)
        if not any(TF.same_wording(r[1], q) for q in qs[:len(qs) - 2 * len(u.get('also', []))]):
            seen = mine or same or any(TF.same_wording(r[1], q) for q in qs)
            (why if seen else bad).append(f'{uid}: {"worded differently" if seen else "ANOTHER QUESTION is there"}: site “{r[1]}” / bank “{u["stem"]}”')
            if not seen: continue
        fixed = {'ans', 'choices', 'row'} & set(fx)
        if norm(r[2][r[3]]) != norm(want): (why if fixed else bad).append(f'{uid}: answer on the site “{r[2][r[3]]}”, in the bank “{want}”' + (' (stored correction)' if fixed else ''))
        elif not fixed and 2 * len((set(map(norm, r[2])) & set(map(norm, ch))) - ALL) < max(len(set(map(norm, x)) - ALL) for x in (r[2], ch)): bad.append(f'{uid}: OTHER CHOICES are there: site {r[2]} / bank {ch}')
        elif sorted(map(norm, r[2])) != sorted(map(norm, ch)): why.append(f'{uid}: choices differ, answer the same ({"stored correction" if fixed else "the site’s own row was kept"}): site {r[2]} / bank {ch}')
        warn = (u['note'] or {}).get('kind') == 'warn' or any(b['k'] == 'warn' for b in u['body'])
        if warn and '⚠' not in re.split(r'<div class="rx-also">', r[4])[0]: bad.append(f'{uid}: its ⚠ note is not on the site')
    rest = len(rows) - len(used)
    if rest: why.append(f'{rest} questions were on the site before and are not in this bank: kept')
    return bad, why

if __name__ == '__main__':
    D, plan, repo = json.load(open(sys.argv[1])), json.load(open(sys.argv[2])), sys.argv[3]
    names = ','.join(c for t in plan['topics'] for c in (t['const_hy'], t['const_once']))
    banks = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, '--banks', names]))['banks']
    f = os.path.join(repo, 'samplex-fixes', plan['group']['id'] + '.json')
    bad, why = compare(D, plan, banks, json.load(open(f)) if os.path.exists(f) else {})
    R, V = D.get('receipt'), (D.get('checks') or {}).get('verify'); a = sys.argv
    skip = a[a.index('--unchecked') + 1].strip() if '--unchecked' in a[:-1] else ''; gate = []
    if R:
        print(f"PDFs {R['read']} questions read -> {R['pooled']} pooled -> bank {R['units']} -> site")
        if not R['ok']: gate.append('the bank\'s own receipt has problems: settle them first (receipt.py)')
    else: gate.append('NOT CHECKED: PDFs to bank. This bank has no receipt (run receipt.py in the pooled-question-bank skill)')
    if not V: gate.append('NOT CHECKED: this bank has no verify.py result (run verify.py and then receipt.py in the pooled-question-bank skill)')
    elif not (V['ok'] or V.get('accepted')): gate.append(f'verify.py found {V["problems"]} problems in the bank: settle them first')
    if skip:
        for x in gate: print(f'  unchecked, accepted because “{skip}”: {x}')
    else: bad = gate + bad
    for x in why: print('  explained:', x)
    for x in bad: print('  ✗', x)
    print(f'{len(D["units"])} questions of the bank compared with the site')
    print('SITE RECEIPT OK' if not bad else f'SITE RECEIPT: {len(bad)} PROBLEMS'); sys.exit(1 if bad else 0)
