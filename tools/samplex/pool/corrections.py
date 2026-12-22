"""Corrections made on the site, brought back into the bank, so the PDF and the next load say the same as the site.
extract.py and pool.py call this themselves when config.json has

    "site_group": "patho-sx-2ndshifting",      the exam group's folder id on the site (samplex-fixes/<id>.json)
    "site_repo": "path/to/med-reviewer"        optional: default is the repository these scripts are in

Only what changes the question is taken: answers, choices, whole corrected questions, reworded stems. Polished
rationales stay on the site. A correction is used only when the question with that source tag is the same question as the
site's; the answer is found by its text, never by its letter. The samplex's own key and choices are kept in "printed",
and the bank shows what was corrected. What could not be applied is listed: settle it by hand.
"""
import html, json, os, re, subprocess
from common import same_question, squash

HERE = os.path.dirname(os.path.abspath(__file__))
FOOT = re.compile(r'Asked in \d+ sets?: (.*?)</span>')
norm = lambda s: re.sub(r'[^a-z0-9<>=≤≥+\-]', '', html.unescape(re.sub(r'<[^>]+>', '', str(s))).lower().translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉₊₋⁺⁻', '0123456789+-+-')))
L = 'ABCDEFGH'

def site_rows(repo, group):
    reg = lambda *x: json.loads(subprocess.check_output(['node', os.path.join(HERE, '..', 'site', 'site_registry.js'), repo, *x]))
    R = reg()
    if group not in R['categories']: raise SystemExit(f'site_group {group!r} is not a folder on the site')
    names = [e['raw'] for e in R['exams'].values() if e['raw'] and group in (e['category'], R['categories'].get(e['category'], {}).get('parent'))]
    return [r for b in (reg('--banks', ','.join(names))['banks'].values() if names else []) for r in b]

def correct(items, fixes, rows):
    """changes items in place; (applied, not applied, older entries the site no longer uses)"""
    of_row = {}
    for r in rows:
        m = FOOT.search(r[4]); tags = [html.unescape(t).strip() for t in m.group(1).split(' · ')] if m else []
        for t in tags: of_row[t] = (r, tags)
    byid = {i['id']: i for i in items}
    done, left, older = [], [], []
    for tag, fx in fixes.items():
        if not {'ans', 'choices', 'row', 'stem', 'skip'} & {k for k, v in fx.items() if v}: continue
        row, tags = of_row.get(tag, (None, [tag]))
        mine = [byid[t] for t in [tag] + tags if t in byid]
        if not mine or any(i.get('printed') for i in mine): continue                # not in this bank, or done already
        if row and tag != tags[0] and tags[0] in fixes: older.append(tag); continue      # pooled since: the site uses the entry of the first tag
        if fx.get('skip'): left.append(f'{tag}: left out on the site ("skip"), still in the bank'); continue
        if not row: left.append(f'{tag}: corrected on the site, but no question there has this tag'); continue
        # stored under the pooled question's newest tag, written for the version whose wording the site shows
        there = re.sub(r'\s*\(T/F\)\s*$', '', row[1].replace('\u200b', ''))
        for it in mine:
            stem = it['stem']
            for a, b in fx.get('stem') or []:
                if b and stem.count(a) == 1: stem = stem.replace(a, b)
            if any(same_question(s, there) or len(squash(s)) > 20 and squash(there).endswith(squash(s)) for s in (stem, it['stem'])): break
        else: left.append(f'{tag}: the site’s question reads differently from every version here ({there[:70]!r} / {mine[0]["stem"][:70]!r})'); continue
        old = {'stem': it['stem'], 'ch': list(it['ch']), 'ans': it['ans'], 'anstext': it['anstext']}
        ch, want = list(it['ch']), row[2][row[3]]
        if fx.get('row'): ch, stem = [html.unescape(c) for c in row[2]], there
        elif fx.get('choices'):
            cf, src = fx['choices'], fx.get('choices_src') or {}
            if not ch: ch = [cf[k] for k in sorted(cf)]
            else:
                for k, v in cf.items():
                    at = [i for i, c in enumerate(ch) if norm(c) == norm(src[k])] if k in src else [L.index(k)]
                    if len(at) != 1 or at[0] >= len(ch): at = [i for i, c in enumerate(ch) if norm(c) == norm(v)]
                    if len(at) == 1: ch[at[0]] = v
                    else: left.append(f'{it["id"]}: choice {k} “{v}” could not be placed among {ch}')
        if (fx.get('choices') or fx.get('row')) and (len(ch) != len(row[2]) or sum(norm(a) == norm(b) for a, b in zip(ch, row[2])) < len(ch) - 1):      # one may differ: AOTA spelled out
            left.append(f'{it["id"]}: with its stored choices it reads {ch}, but the site shows {row[2]}'); continue
        tf = [c.lower() for c in ch] == ['true', 'false']
        if it['ans'] in ('TRUE', 'FALSE'): ans = want.upper()
        else:
            hit = [i for i, c in enumerate(ch) if norm(c) == norm(want)]
            if len(hit) != 1 and len(ch) == len(row[2]) and sum(norm(a) == norm(b) for a, b in zip(ch, row[2])) >= len(ch) - 1: hit = [row[3]]      # the site spells out "Both B and C", AOTA …
            if len(hit) != 1: left.append(f'{it["id"]}: the site’s answer “{want}” is not one of {ch}'); continue
            ans = L[hit[0]]
        new = {'stem': stem, 'ch': ch, 'ans': ans, 'anstext': want if it['ans'] in ('TRUE', 'FALSE') else ch[L.index(ans)]}
        if all(new[k] == old[k] or k != 'ans' and k != 'ch' and norm(new[k]) == norm(old[k]) for k in new): continue
        it.update(new, printed=old); what = []
        moved = norm(new['anstext']) != norm(old['anstext']) and not (fx.get('choices') and ans == old['ans'])      # the keyed choice itself reworded: same key
        if [norm(c) for c in ch] != [norm(c) for c in old['ch']]:
            what.append('choices were ' + (' / '.join(old['ch']) or 'not printed'))
        if moved: what.append(f'key was {old["ans"] or "not printed"}{" (" + old["anstext"] + ")" if old["anstext"] and old["ans"] else ""}')
        elif not what: what.append('wording of the question')
        it['corrected'] = html.escape(fx.get('note') or 'Corrected on the site. In the samplex: ' + '; '.join(what) + '.', quote=False)
        if moved and old['ans'] and not (tf and it['ans'] == old['ans']):      # its rationale argued for the old key: keep it, but as the samplex's
            for b in it['blocks']:
                if b['k'] in ('star', 'why'): b['t'] = f'<b>Samplex’s rationale for its own key ({html.escape(old["anstext"] or old["ans"], quote=False)}):</b> {b["t"]}'; b['k'] = 'para'
            it['blocks'].insert(0, {'k': 'star', 't': f'<b>{html.escape(new["anstext"].rstrip("."), quote=False)}.</b> Corrected on the site; the samplex’s own rationale below argues for another answer.'})
            it['star'], it['why'] = it['blocks'][0]['t'], ''
            it.pop('why_letters', None)
        done.append(f'{it["id"]}: ' + '; '.join(what) + (f' -> {new["anstext"]}' if moved else ''))
    return done, left, older

def apply(cfg, items):
    g = cfg.get('site_group')
    if not g: print('CORRECTIONS: not read. If this exam is already on the site, set "site_group" in config.json'); return
    repo = os.path.join(cfg['_base'], cfg.get('site_repo') or os.path.join(HERE, '..', '..', '..'))
    f = os.path.join(repo, 'samplex-fixes', g + '.json')
    rows = site_rows(repo, g)
    done, left, older = correct(items, json.load(open(f)) if os.path.exists(f) else {}, rows)
    print(f'CORRECTIONS from the site ({g}): {len(done)} applied, {len(left)} not applied')
    for x in done: print('  applied', x)
    for x in left: print('  NOT APPLIED', x)
    if older: print('  not used on the site either (its question goes by a newer version):', ', '.join(older))
