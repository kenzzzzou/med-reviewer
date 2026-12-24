"""Verify the bank against the source. Run after build.py; read every line it prints.

    python3 verify.py config.json

1. Second extraction: re-parses the PDF with `pdftotext -layout` and diffs every key and
   choice against items.json.
2. Key vs rationale: the ★ line should name the keyed option, not another one. (Short
   answers like "Neck" or "Both" can be flagged falsely — read each flag.)
3. Coverage and render: every item is in exactly one row; each row's key, ×N badge, tint,
   choices and source tags match the data; every source table appears verbatim in the
   bank; every source bullet is shown verbatim in its row or was dropped as redundant with
   all its key facts present in that row; every diagram is rendered or referenced; every row has its
   ★ line, and (mixed sources / manual route) its Why not the others and Takeaway.
4. PDF checks: page count, page fill, topic bookmarks, leftover text (headers,
   hyphenation splits).
The result is recorded in <work>/verify.json for this exact build; receipt.py asks for it. Fix every ✗. For one that is
really a false alarm, copy its line into config "verify_accepted": {"the line after the ✗": "why it is a false alarm"}.
Ends with 20 sample dropped bullets — read them; if one carried a real fact, tighten the
rule in build.py (key_facts / variant_extras) and rebuild.
"""
import re, html, json, subprocess, random, collections
from difflib import SequenceMatcher
import pypdf
from common import load_config, wpath, load_json, dump_json, bank_stamp, plain, squash, table_text, load_structure, structure_needs, signs, has_fact, trans_note

cfg = load_config()
items = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
units = load_json(wpath(cfg, 'units.json'))
rep = load_json(wpath(cfg, 'build_report.json'))
H = open(wpath(cfg, 'bank.html')).read()
TOPICS = {int(k): v for k, v in cfg['topics'].items()}
ORDER = {s: i for i, s in enumerate(cfg['_set_order'])}
TRANS = load_json(wpath(cfg, 'trans_check.json'), {})
fails = []
STAR, WHY, TAKE = load_structure(cfg, load_json(wpath(cfg, 'notes.json'), {}))
def check(ok, msg):
    if not ok: fails.append(msg)
def miss(*x):      # each one by name: a reason in "verify_accepted" must not cover another question later
    fails.append(' '.join(map(str, x))); print('  ', fails[-1])

# ---- 1. second extraction (typed three-column samplexes only)
TYPED = cfg.get('typed_three_column', 'sections' not in cfg and 'list_sources' not in cfg)
import os
srcs = (cfg.get('sources') or [{'pdf': cfg['pdf']}]) if TYPED else []
lines_all = []
for src in (srcs if TYPED else []):
    path = src['pdf'] if os.path.isabs(src['pdf']) else os.path.join(cfg['_base'], src['pdf'])
    lines_all.append(('#SOURCE', src.get('set_header_regex', cfg['set_header_regex'])))
    lines_all += [(l, None) for l in subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, text=True).stdout.split('\n')]
batch = None; cur = None; rec = {}; set_re = re.compile(cfg['set_header_regex']) if TYPED else None
for line, rx in lines_all:
    if line == '#SOURCE': set_re = re.compile(rx); batch = None; cur = None; continue
    if cur and cur in rec and rec[cur].get('frozen'): cur = None   # a set already read from an earlier PDF
    m = set_re.match(line.strip())
    if m: batch = m.group(1); continue
    m = re.match(r'^ ?(\d{1,3})\.\s+\S', line)
    if m and batch and len(line) - len(line.lstrip()) < 3:
        _n = int(m.group(1)); _b = next((k for lo, hi, k in cfg.get('set_ranges', {}).get(batch, []) if lo <= _n <= hi), batch)
        cur = f"{cfg['_tag'][_b]}-{_n}"
        if cur in rec: rec[cur]['frozen'] = True; cur = None; continue   # first PDF wins, as in extract.py
        rec[cur] = {'ans': None, 'ch': [], 'k': 0}
    if not cur: continue
    rec[cur]['k'] += 1
    m = re.search(r'\s{3,}([A-E]|T|F|TRUE|FALSE)\s*$', line)
    if m and rec[cur]['ans'] is None and rec[cur]['k'] <= 4: rec[cur]['ans'] = m.group(1)
    m = re.match(r'^\s{1,4}([A-E])\.\s(.+?)(\s{2,}|$)', line)
    if m and len(rec[cur]['ch']) < 5: rec[cur]['ch'].append(m.group(2).strip())
p1 = 0
# ---- grouped rows (one row, several numbered items, combined "★ 7 – X · 8 – Y" line, stacked keys): checked from
#      pdftotext independently: the ★ answer text must be the keyed choice, and the stacked ANS letters must be the keys in order.
gtxt, grx = [], []       # each line with its own PDF's set heading pattern
for l, rx in lines_all:
    if l == '#SOURCE': set_re = re.compile(rx)
    else: gtxt.append(l); grx.append(set_re)
gchk = {}
batch = None
for li, line in enumerate(gtxt):
    set_re = grx[li]; m = set_re.match(line.strip())
    if m: batch = m.group(1); continue
    m = re.search(r'★\s*(\d+)\s*–\s*(.*)$', line)
    if not (m and batch): continue
    st = re.sub(r'\s{3,}[A-E]\s*$', '', m.group(0)[1:]).strip()
    si = line.index('★')
    for l2 in gtxt[li + 1:li + 4]:      # the combined ★ line can wrap
        seg = re.sub(r'\s{3,}[A-E]\s*$', '', l2[max(0, si - 3):]).strip()
        if not seg or seg.startswith('#') or seg.startswith('★') or l2[max(0, si - 5):si - 2].strip(): break
        st += ' ' + seg
    pairs = re.findall(r'(\d+)\s*–\s*(.*?)(?=\s*·\s*\d+\s*–|\s*·?\s*$)', st)
    nums = [int(a) for a, _ in pairs]
    if len(nums) < 2: continue
    letters = []; started = False
    for l2 in gtxt[li:li + 400]:
        if l2 is not line and (set_re.match(l2.strip()) or re.match(r'^\s*TOPIC:', l2)): break
        mm = re.match(r'^ ?(\d{1,3})\.\s+\S', l2)
        if mm and len(l2) - len(l2.lstrip()) < 3:
            n = int(mm.group(1))
            if n in nums: started = True
            elif n > max(nums): break
        if l2 is not line and re.search(r'★\s*\d+\s*–', l2): break
        mk = re.search(r'\s{3,}([A-E])\s*$', l2)
        if mk: letters.append(mk.group(1))
    for k, (a, t) in enumerate(pairs):
        gchk[f"{cfg['_tag'][batch]}-{a}"] = {'text': t.strip(), 'ans': letters[k] if k < len(letters) else None, 'nlet': len(letters), 'n': len(nums)}
gp = 0
for k, i in (items.items() if TYPED else []):
    if not i.get('group_ids'): continue
    g = gchk.get(k)
    if not g: gp += 1; miss('group MISSING ★ line in pdftotext', k); continue
    if g['nlet'] != g['n'] or g['ans'] != i['ans']: gp += 1; miss('group KEY', k, 'pdftotext', g['ans'], f"({g['nlet']} letters for {g['n']} items)", 'items', i['ans']); continue
    ct = i['ch']['ABCDE'.index(i['ans'])] if i['ans'] in list('ABCDE') and len(i['ch']) > 'ABCDE'.index(i['ans']) else ''
    a2 = re.sub(r'\W', '', g['text']).lower(); b2 = re.sub(r'\W', '', ct).lower()
    if a2 and not (a2[:12] in b2 or b2[:12] in a2 or a2 == i['ans'].lower()): gp += 1; miss('group ★ TEXT', k, '|', g['text'], '| keyed choice:', ct)
ng = sum(1 for i in items.values() if i.get('group_ids'))
print(f'1b. grouped rows: {ng - gp}/{ng} members agree with the pdftotext ★ line and stacked keys')
for k, i in (items.items() if TYPED else []):
    if i.get('group_ids'): continue
    r = rec.get(k); i = {**i, **i.get('printed', {})}      # corrected on the site: compare what the samplex printed
    if not r: p1 += 1; miss('pass1 MISSING in pdftotext', k); continue
    if i['ch'] == ['True', 'False'] and r['ans'] in ('T', 'F'): r['ans'] = 'AB'['TF'.index(r['ans'])]
    if r['ans'] != i['ans']: p1 += 1; miss('pass1 KEY', k, 'pdftotext', r['ans'], 'items', i['ans'])
    for n, (a, b) in enumerate(zip(r['ch'], i['ch'])):
        a2 = re.sub(r'\W', '', a)[:14].lower(); b2 = re.sub(r'\W', '', b)[:14].lower()
        if not b2.startswith(a2[:min(len(a2), len(b2))]): p1 += 1; miss('pass1 CHOICE', k, 'ABCDE'[n], '|', a, '|', b)
read_ids = {r['id'] for r in load_json(wpath(cfg, 'read_log.json'), [])} or set(items)
if TYPED:       # and the other way round: a question pdftotext sees that extract.py never read
    for k in rec:
        t, n = k.rsplit('-', 1)      # a wrapped line can start with a number ("… age 50. He"): only numbers the paper can have
        if k not in read_ids and rec[k]['k'] > 1 and int(n) <= 1 + max([int(x.rsplit('-', 1)[1]) for x in read_ids if x.rsplit('-', 1)[0] == t] or [0]): p1 += 1; miss('pass1 NOT READ by extract.py:', k)
print(f'1. second extraction: {len(items) - ng - p1}/{len(items) - ng} single items agree on key and choices' if TYPED else '1. second extraction: skipped (not a typed three-column samplex) — compare keys by hand against the source')

# ---- 2. ★ line vs key
flags = []
for i in items.values():
    if not i['star'] or i['ans'] not in list('ABCDE'): continue
    if 'ABCDE'.index(i['ans']) >= len(i['ch']): check(False, f"{i['id']}: key {i['ans']} has no choice"); continue
    st = plain(i['star'])
    sc = sorted([(SequenceMatcher(None, plain(c), st[:len(plain(c)) + 15]).ratio(), 'ABCDE'[n]) for n, c in enumerate(i['ch'])], reverse=True)
    key = [s for s, l in sc if l == i['ans']][0]
    if sc[0][1] != i['ans'] and sc[0][0] - key > 0.08: flags.append((i['id'], i['ans'], sc[0][1], re.sub('<.*?>', '', i['star'])[:80]))
print(f'2. ★ line vs key: {len(flags)} to read (short answers can flag falsely)')
for f in flags: print('  ', f)

# ---- 3. coverage and render
rows = re.findall(r'<tr class="(r3|r2|)"(?: data-tall="1")?><td class="q">(.*?)</td><td class="r">(.*?)</td><td class="a">(.*?)</td></tr>', H, re.S)
order = [u for t in TOPICS for u in units if u['topic'] == t]
check(len(rows) == len(units), f'{len(rows)} rows rendered for {len(units)} units')
check(sorted(m for u in units for m in u['members']) == sorted(items), 'items missing from or duplicated in units')
bul_total = bul_shown = 0; dropped_ids = collections.Counter((d['item'], plain(d['text'])) for d in rep['dropped_bullets'])
for (cls, q, r, a), u in zip(rows, order):
    c = items[u['uid']]
    check(c['ans'] in a, f"{u['uid']}: ANS column {a!r} != key {c['ans']}")
    b = re.search(r'×(\d+)', q); check((int(b.group(1)) if b else 1) == u['n'], f"{u['uid']}: badge")
    check(cls == ('r3' if u['n'] >= 3 else 'r2' if u['n'] == 2 else ''), f"{u['uid']}: row tint")
    tags = re.search(r'<div class="tags">(.*?)</div>', r).group(1).split(' · ')
    check(sorted(tags) == sorted(u['members']), f"{u['uid']}: source tags")
    if 'claude_key' in c.get('flags', []): check('key not from samplex' in a, f"{u['uid']}: key written for the bank but not flagged in ANS")
    if not c['ch']: check('see ★' in a and '★' in r, f"{u['uid']}: no-choice item without its ★ answer line")
    check('★' in r, f"{u['uid']}: row has no ★ answer line")
    if trans_note(TRANS.get(u['uid'])): check('⚠ Your trans disagrees' in r, f"{u['uid']}: the trans check's ⚠ is not in the bank")
    if c.get('corrected'): check(c['corrected'] in r, f"{u['uid']}: corrected on the site, but the bank does not say so")
    if u['uid'] in WHY: check('Why not the others' in r, f"{u['uid']}: written why-not not rendered")
    if u['uid'] in TAKE and not c.get('pearl'): check('class="pearl"' in r, f"{u['uid']}: written takeaway not rendered")
    for n in structure_needs(cfg, c, STAR, WHY, TAKE): check(False, f"{u['uid']}: missing {n}")
    if c['ch'] != ['True', 'False']:
        for ch in c['ch']: check(html.escape(ch) in q, f"{u['uid']}: choice missing: {ch[:40]}")
    shown = {plain(x) for x in re.findall(r'<li[^>]*>(.*?)</li>', r, re.S)}; rowtext = plain(r)
    for m in u['members']:
        for bl in items[m]['blocks']:
            if bl['k'] != 'bul': continue
            bul_total += 1; t = plain(bl['t'])
            if t in shown: bul_shown += 1; continue
            if dropped_ids[(m, t)]:
                d = next(d for d in rep['dropped_bullets'] if d['item'] == m and plain(d['text']) == t)
                if d['reason'] != 'near-copy':
                    for f in d['facts']: check(has_fact(f, rowtext), f'{m}: dropped bullet fact not in row: {f}')
                else:
                    check(max([SequenceMatcher(None, t, s).ratio() for s in shown if signs(s) == signs(t)] + [0]) > cfg.get('bullet_near_copy', 0.85), f'{m}: near-copy drop has no close shown bullet')
            else: fails.append(f'{m}: bullet neither shown nor recorded as dropped: {t[:60]}')
bank_tables = {squash(t) for t in re.findall(r'<table class="rt">(.*?)</table>', H, re.S)}
src_tables = [(i['id'], squash(table_text(b))) for i in items.values() for b in i['blocks'] if b['k'] == 'table']
miss_t = [k for k, t in src_tables if t not in bank_tables]
bank_d = set(re.findall(r'class="diag" src="file://([^"]+)"', H)); refs = H.count('▣ Diagram')
src_d = [b for i in items.values() for b in i['blocks'] if b['k'] == 'diag']
d_texts = {}
for i in items.values():
    for b in i['blocks']:
        if b['k'] == 'diag': d_texts.setdefault((i['topic'], squash(b['text'])), []).append(b['f'])
miss_d = [k for k, fs in d_texts.items() if not any(__import__('os').path.abspath(f) in bank_d for f in fs)]
print(f'3. coverage: {len(rows)} rows for {len(units)} units, all {len(items)} items placed')
print(f'   structure: ★ line in every row; ✎ ★ reasons for {sum(1 for u in units if u["uid"] in STAR)}, ✎ why-not for {sum(1 for u in units if u["uid"] in WHY)} items, ✎ takeaways for {sum(1 for u in units if u["uid"] in TAKE)}'
      f' ({sum(1 for u in units if items[u["uid"]].get("pearl"))} takeaways from the samplex)')
print(f'   tables: {len(src_tables)} in source, {len(src_tables) - len(miss_t)} found verbatim in the bank '
      f'({len(bank_tables)} distinct printed, {H.count("▦ Table")} same-as references)')
print(f'   bullets: {bul_total} in source, {bul_shown} shown verbatim in their row, {bul_total - bul_shown} dropped as redundant')
print(f'   diagrams: {len(src_d)} in source, {len(d_texts)} distinct, {len(d_texts) - len(miss_d)} rendered, {refs} same-as references')
check(not miss_t, f'tables not found in the bank: {miss_t}')
check(not miss_d, f'diagrams not rendered: {miss_d}')

# ---- 4. PDF checks
r = pypdf.PdfReader(cfg['out_pdf'])
outline = [o.title for o in r.outline if hasattr(o, 'title')]
pdftxt = subprocess.run(['pdftotext', '-layout', cfg['out_pdf'], '-'], capture_output=True, text=True).stdout
left = [m.group(0) for m in re.finditer(r'.{0,25}(Repeat of|SHIFTING EXAMINATION|\[MED Trans\]|[a-z]- [a-z]).{0,25}', pdftxt)]
print(f"4. PDF: {len(r.pages)} pages, mean fill {rep['mean_fill']:.0%}, {rep['pages_under_60pct']} pages under 60%, bookmarks {outline}")
links = [a.get_object().get('/Dest') for a in r.pages[0].get('/Annots', [])]
check(links and all(isinstance(l, list) or hasattr(l, '__len__') and not isinstance(l, str) for l in links), 'cover tile links have no page targets')
print(f'   cover tile links with page targets: {sum(1 for l in links if not isinstance(l, str))}/{len(links)}')
check(len(outline) == 1 + len([t for t in TOPICS if any(u['topic'] == t for u in units)]), 'bookmark count')
check(rep['mean_fill'] >= 0.9, f"mean page fill {rep['mean_fill']:.0%} is under 90% — check the row-breaking rules")
for l in left[:10]: print('   leftover?', l.strip())

print('\nSAMPLE OF DROPPED BULLETS — read them:')
random.seed(1)
for d in random.sample(rep['dropped_bullets'], min(20, len(rep['dropped_bullets']))):
    print(f"  [{d['unit']} <- {d['item']}] ({d['reason']}{'; missing words ' + str(d.get('missing_words')) if d.get('missing_words') else ''}) {plain(d['text'])[:220]}")
maybe = sorted((d for d in rep['not_shown'] if len(d['new_words']) >= 4), key=lambda d: -len(d['new_words']))
print(f"\nREPEAT VERSIONS' OWN TEXT NOT PRINTED: {len(rep['not_shown'])} pieces; {len(maybe)} hold 4+ long words or numbers their row does not have. "
      'Read these; if one teaches something new, add it to the unit\'s note in notes.json. Tell the user the count:')
for d in maybe[:25]: print(f"  [{d['unit']} <- {d['item']}] {d['kind']}: {plain(d['text'])[:260]}")
if len(maybe) > 25: print(f'  … {len(maybe) - 25} more in build_report.json "not_shown"')
site = load_json(re.sub(r'\.pdf$', '', cfg['out_pdf']) + '.site.json')
SU = {u['uid']: u for u in (site or {}).get('units', [])}
check(len(SU) == len(units), f'site data file holds {len(SU)} units, the bank {len(units)}')
for u in units:
    c, s = items[u['uid']], SU.get(u['uid'])
    if s: check((s['stem'], s['choices'], s['anstext'], s['n'], sorted(s['tags'])) == (c['stem'], c['ch'], c['anstext'], u['n'], sorted(u['members'])), f"{u['uid']}: site data file differs from the bank")
print(f'site data file: {len(SU)} units compared with the bank')
print('\nRESULT:', 'ALL CHECKS PASSED' if not fails else f'{len(fails)} PROBLEMS')
for f in fails: print('  ✗', f)
dump_json({'stamp': bank_stamp(cfg, site), 'problems': fails}, wpath(cfg, 'verify.json'))
raise SystemExit(1 if fails else 0)
