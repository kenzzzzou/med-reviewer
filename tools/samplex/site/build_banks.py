#!/usr/bin/env python3
"""Build the exam rows for every topic in plan.json, merge with what is already on the site, and report.

Usage: python3 -I build_banks.py items.json plan.json REPO banks.json [--fixes fixes.json]

Rows use the site format ["L"|"H", question, [choices], correctIndex, rationaleHTML].
  * Exam 1 (…_HY_RAW) = items asked in 2+ sets, most repeated first; Exam 2 (…_ONCE_RAW) = asked once. PDF order.
  * T/F items → "<statement> (T/F)" with ["True","False"]. Answers follow the PDF's answer column.
  * Rationale, full-rationale PDFs (parse_v2): the PDF's blocks in order, formatting kept — note/⚠ box, ★ line,
    paragraphs, bullets, "Why not the others", tables (<div class="rx-tbl"><table>), diagrams
    (<figure class="rx-fig"><img src="img/<subject>/<group id>/<tag>.jpg">), italic takeaway — then
    "Also asked as:" (each version: tag, stem → answer, and what its own rationale adds) and the
    "Asked in N sets: tags" footer. Diagram files are listed in banks.json "images" and copied by emit.py.
    Older PDFs (parse_v1): rationalization paragraph + labelled sections + "Also asked as" list + footer.
  * Automatic fixes (textfix.py, after any fixes.json edits): AOTA/NOTA spelled out; "word- word" line-break
    hyphens; "CASE 2 (for numbers 81–82):" headers removed; dropped subscripts restored (H₂S, CO₂, H⁺/K⁺);
    letter-combination choices made position-locked ("Only B and C" → "Both B and C", "All of the statements…" →
    "All of the above"); letter references in rationales rewritten to the choice text when choices shuffle
    ("B (EIEC) invades" → "EIEC invades", "B is wrong" → "“…” is wrong", "B, C and D are" → "The other three
    options are"); letters left alone in True/False and locked items, where they still match the screen;
    identical stems in one exam are kept apart invisibly (a zero-width space is added to the later ones — never a
    visible "(TAG version)"); a shared case box is put before the stem; mnemonic initials split by the PDF
    ("<b>E</b> nterobacter") are joined.
    Everything else that needs judgement is FLAGGED for fixes.json (letter references the rewrite could not place;
    matching-type stems; stems that lean on the previous item; possible lost subscripts; duplicate choices;
    T/F keys that disagree with the rationale).
fixes.json: {"<first source tag>": {"stem": [[old,new]], "rat": [[old,new]], "choices": {"D": "new text"},
             "ans": "C", "note": "sentence appended to the rationale"}}  — each [old,new] must match exactly once
             ("rat" pairs match the rationale HTML for full-rationale PDFs: copy `old` from the built row).
             "ans" overrides the keyed answer; "row" replaces the whole built row with a site row — use "ans" or
             "row" when a reported error is fixed on the site, so a later update of the samplex does not undo it.
             "rx" (main rationale HTML) and "also_rx" ({version tag: additions HTML, "" = none}) hold the house-style
             polish (polish_apply.py writes them); "rx" replaces the PDF's layout, so "rat" pairs are not applied then.

Update mode (topic folder already on the site): old rows are matched to new items by wording, else by shared source
tags. Items whose keyed answer is unchanged keep the OLD row (earlier hand fixes, later site edits and study progress stay;
different distractors are reported, not applied); new sources only refresh the "Also asked as"/"Asked in" footer;
from a full-rationale PDF the kept row's rationale is replaced by the new full one ("rationale refreshed", progress
kept, because progress follows the question wording);
a changed keyed answer takes the new row; an item whose repeat count
reached 2 moves from Exam 2 to Exam 1 (progress for it resets); old items missing from the new PDF are kept.
"""
import json, re, sys, os, html, difflib, collections, subprocess, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import textfix as TF
import house_style as HS
a = sys.argv[1:]
items = json.load(open(a[0]))['items']; plan = json.load(open(a[1])); repo = a[2]; out = a[3]
# fixes: the ones stored with the site for this exam group (earlier loads), then --fixes on top
stored = os.path.join(repo, 'samplex-fixes', plan['group']['id'] + '.json')
fixes = json.load(open(stored)) if os.path.exists(stored) else {}
if '--fixes' in a:
    for k, v in json.load(open(a[a.index('--fixes') + 1])).items(): fixes[k] = v
print(f'fixes: {len(fixes)} entries' + (f' (incl. stored {os.path.relpath(stored, repo)})' if os.path.exists(stored) else ''))
used_fix = collections.Counter()

def dh(s): return re.sub(r'(\w)- (?!(?:or|to|and|nor)\b)(\w)', r'\1-\2', s)
def esc(s): return html.escape(dh(s), quote=False)
def tier(q):
    return 'H' if re.search(r'\b(year[- ]old|y/o|y\.o\.|CASE|Case|case\b|patient|consult(ed|s)?|admitted|presents|presented|returned|brought)\b', q) else 'L'
FIX_MISSES = []
def apply_pairs(text, pairs, tag, what):
    for old, new in pairs:
        if text.count(old) != 1:
            if text.count(new) == 1 and new not in old: used_fix[tag] += 1; continue      # already in the new text
            FIX_MISSES.append(f'{tag}: fixes.json {what} {old[:70]!r} found {text.count(old)}× — check this fix against the new text')
            continue
        text = text.replace(old, new); used_fix[tag] += 1
    return text

SPELL = {'AOTA': 'All of the above', 'NOTA': 'None of the above'}

def footer_html(it):
    out = ''
    if it['also']:
        lis = ''.join('<li><span style="font-size:12px;color:var(--muted)">%s</span> %s%s</li>' % (
            esc(v['tag']), esc(v['q']), (' → <b>%s</b>' % esc(v['a'])) if v['a'] else '') for v in it['also'])
        out += '<div style="margin-top:6px"><b>Also asked as:</b><ul style="margin:4px 0 0 18px;padding:0">' + lis + '</ul></div>'
    n = it['n']
    out += '<div style="margin-top:6px"><span style="font-size:12px;color:var(--muted)">Asked in %d set%s: %s</span></div>' % (
        n, '' if n == 1 else 's', ' · '.join(esc(t) for t in it['src']))
    return out

def tidy(txt, ctx):
    """letters → choice text (shuffling items only), lost subscripts back"""
    if ctx and not ctx['locked']: txt = TF.rewrite_letters(txt, ctx['choices'], ctx['ans'])
    return TF.fix_subscripts(txt)

def rat_html(it, fx, ctx=None):
    tag = it['src'][0] if it['src'] else '?'
    r = apply_pairs(it['rat'], fx.get('rat', []), tag, 'rat')
    for old, new in (ctx or {}).get('renamed', []):           # the rationale often opens with the old choice text
        if r.startswith(old): r = new + r[len(old):]
    r = tidy(r, ctx)
    paras = [p for p in re.split(r'\s*(?=⚠)', r) if p.strip()]    # a ⚠ key note gets its own paragraph
    h = '<div style="margin-top:0px">' + esc(paras[0]).replace('⚠', '<b>⚠</b>') + '</div>'
    for p in paras[1:]: h += '<div style="margin-top:6px">' + esc(p).replace('⚠', '<b>⚠</b>') + '</div>'
    for label, txt in it.get('sections', []):
        txt = apply_pairs(txt, fx.get('sections', []), tag, 'sections') if fx.get('sections') else txt
        txt = tidy(txt, ctx)
        for k, p in enumerate([p for p in re.split(r'\s*(?=⚠)', txt) if p.strip()]):
            h += ('<div style="margin-top:6px"><b>%s:</b> %s</div>' % (esc(label), esc(p).replace('⚠', '<b>⚠</b>')) if k == 0
                  else '<div style="margin-top:6px">%s</div>' % esc(p).replace('⚠', '<b>⚠</b>'))
    if fx.get('note'):
        h += '<div style="margin-top:6px">%s</div>' % esc(fx['note']); used_fix[tag] += 1
    return h + footer_html(it)


# ---------- full-rationale PDFs (parse_v2): blocks → HTML
IMAGES = {}                       # site path (under public/) → cropped file
IMG_DIR = f"img/{plan['subject']}/{plan['group']['id']}"
def img_src(f, tag):
    for k, v in IMAGES.items():
        if v == f: return k
    base = re.sub(r'[^A-Za-z0-9-]', '', tag) or 'diag'
    k, n = f'{IMG_DIR}/{base}.jpg', 2
    while k in IMAGES: k = f'{IMG_DIR}/{base}_{n}.jpg'; n += 1
    IMAGES[k] = f; return k

def tidy_h(h, ctx):
    """letter references → choice text (shuffling items only), lost subscripts, mnemonic initials"""
    h = TF.join_initials(h)
    if ctx and not ctx['locked']:
        h = re.sub(r'<b>([A-H])</b>(?=\s)', r'\1', h)          # "<b>B</b> describes" → plain letter, so it can be rewritten
        h = re.sub(r'(<b>[^<]*?:)\s([A-H])</b>(?=[\s,])', r'\1</b> \2', h)   # "<b>Why not the others: B</b> is" → letter outside
        h = TF.rewrite_letters(h, ctx['choices'], ctx['ans'])
    return TF.fix_subscripts(h)

def table_html(rows):
    out, head = [], rows and rows[0] and all(c['th'] for c in rows[0])
    for n, r in enumerate(rows):
        cells = ''.join('<{t}{s}>{h}</{t}>'.format(t='th' if c['th'] else 'td', s=f' colspan="{c["span"]}"' if c['span'] > 1 else '',
                                                    h=TF.fix_subscripts(TF.join_initials(c['h']))) for c in r)
        out.append(f'<tr>{cells}</tr>')
    body = ''.join(out)
    if head: body = f'<thead>{out[0]}</thead><tbody>{"".join(out[1:])}</tbody>'
    return f'<div class="rx-tbl"><table>{body}</table></div>'

def blocks_html(blocks, ctx, tag, for_version=False):
    h = ''
    for b in blocks:
        k = b['k']
        if k == 'ul': h += '<ul>' + ''.join(f'<li>{tidy_h(x, None if for_version else ctx)}</li>' for x in b['items']) + '</ul>'
        elif k == 'table': h += table_html(b['rows'])
        elif k == 'img': h += f'<figure class="rx-fig"><img src="{img_src(b["f"], tag)}" alt="Diagram" loading="lazy"></figure>'
        else:
            x = tidy_h(b['h'], None if for_version else ctx)
            cls = {'star': 'rx-star', 'why': 'rx-why', 'pearl': 'rx-pearl', 'see': 'rx-see'}.get(k)
            if k in ('warn', 'note'): h += f'<div class="rx-{k}">{x}</div>'
            else: h += f'<p class="{cls}">{x}</p>' if cls else f'<p>{x}</p>'
    return h

def also_html_v2(it, fx=None):
    lis = []
    arx = (fx or {}).get('also_rx', {})
    for v in it['also']:
        tag = f'<span class="rx-tag">{esc(v["tag"])}</span>'
        vb = TF.clean_blocks(v['blocks'])
        extra = '' if TF.only_repeats_answer(vb, re.sub(r'^[A-H]\.\s+', '', v.get('a') or '')) else blocks_html(vb, None, v['tag'], True)
        if v['tag'] in arx: extra = TF.fix_subscripts(arx[v['tag']])       # polished in house style (step 5b)
        extra = f'<div class="rx-vx">{extra}</div>' if extra else ''
        if v['same']:
            lis.append(f'<li>{tag} same question — its rationale adds:{extra}</li>')
        else:
            a = re.sub(r'^[A-H]\.\s+', '', v['a']).strip()
            lis.append(f'<li>{tag} {esc(v["q"])}' + (f' → <b>{esc(a)}</b>' if a else '') + f'{extra}</li>')
    return ('<div class="rx-also"><b>Also asked as:</b><ul>' + ''.join(lis) + '</ul></div>') if lis else ''

def rat_html_v2(it, fx, ctx):
    tag = it['src'][0] if it['src'] else '?'
    h = blocks_html(TF.clean_blocks(it['blocks'], (ctx or {}).get('choices')), ctx, tag)
    for old, new in (ctx or {}).get('renamed', []):       # the ★ line often opens with the old choice text
        h = h.replace(esc(old), esc(new), 1) if h.count(esc(old)) else h
    if fx.get('rx'):                                       # polished in house style (step 5b): replaces the PDF's layout
        if fx.get('rx_src'):                               # a newer PDF added facts the polish never saw → re-polish
            new = [w for w in HS.tokens(h, (ctx or {}).get('q', '') + ' ' + ' '.join((ctx or {}).get('choices', []))) if w not in fx['rx_src']]
            if new: FIX_MISSES.append(f'{tag}: polished rationale is older than this PDF\'s (new: {", ".join(new[:12])}) — re-polish it (step 5b)')
        h = TF.fix_subscripts(fx['rx']); used_fix[tag] += 1
    elif fx.get('rat'): h = apply_pairs(h, fx['rat'], tag, 'rat')
    if fx.get('note'): h += '<div class="rx-note">%s</div>' % esc(fx['note']); used_fix[tag] += 1
    n = it['n']
    foot = '<div style="margin-top:6px"><span style="font-size:12px;color:var(--muted)">Asked in %d set%s: %s</span></div>' % (
        n, '' if n == 1 else 's', ' · '.join(esc(t) for t in it['src']))
    return h + also_html_v2(it, fx) + foot

def to_row(it):
    tag = it['src'][0] if it['src'] else '?'
    fx = fixes.get(tag, {})
    if fx.get('row'):                        # a question corrected on the site later (e.g. a GitHub report): that row wins
        used_fix[tag] += 1
        r = json.loads(json.dumps(fx['row']))
        it['_ctx'] = {'choices': r[2], 'ans': 'ABCDEFGH'[r[3]], 'locked': True, 'renamed': []}
        return r
    q = it['q']
    if it.get('case'):                       # shared case box ("CASE 1 (for numbers 16–19): …") goes before the stem
        q = TF.clean_stem(it['case']).strip() + ' ' + q
    q = apply_pairs(q, fx.get('stem', []), tag, 'stem')
    q = TF.fix_subscripts(TF.clean_stem(q))
    ans = (fx.get('ans') or it['ans']).strip().upper()
    if fx.get('ans'): used_fix[tag] += 1
    renamed = []
    if ans in ('TRUE', 'FALSE', 'T', 'F') and not it['choices']:
        q = re.sub(r'\s*(True or False|T or F|TRUE OR FALSE)\s*[:.?]?\s*$', '', q).strip()
        q = re.sub(r'^\s*(True or False|T or F)\s*[:.-]\s*', '', q).strip() + ' (T/F)'
        ch, idx = ['True', 'False'], 0 if ans in ('TRUE', 'T') else 1
    else:
        cf = fx.get('choices', {})
        if cf: used_fix[tag] += 1
        ch = [cf.get(k, SPELL.get(v.strip(), v)) for k, v in it['choices']]
        ch, renamed = TF.lock_choices(ch)
        ch = [TF.fix_subscripts(c) for c in ch]
        idx = [k for k, _ in it['choices']].index(ans)
    ctx = {'q': q, 'choices': [dh(c) for c in ch], 'ans': 'ABCDEFGH'[idx], 'locked': TF.is_locked(ch), 'renamed': renamed}
    it['_ctx'] = ctx
    rat = rat_html_v2(it, fx, ctx) if it.get('fmt') == 'v2' else rat_html(it, fx, ctx)
    row = [tier(q), dh(q), [dh(c) for c in ch], idx, rat]
    if it.get('qimgs'):                      # photo on the question, normal multiple choice
        row += ['', {'pics': [img_src(f, tag + '-q') for f in it['qimgs']], 'mc': True}]
    return row

# ---------- flags that need a human/Claude decision (→ fixes.json)
LETTER_RAT = re.compile(r'(\b(choices?|options?|letters?|answer|key|paper|reads|printed|marked|chose|takes|accepts)\s+\(?[A-E](?!\.\s?[a-z])(\s*(/|or|and|&|–|-)\s*[A-E](?!\.\s?[a-z]))*\)?\b'
                        r'|\b[A-E] is (true|false|wrong|correct|incorrect|the)\b|\bso [A-E]\b|\b[A-E]–[A-E] (are|is)\b|\(choice [A-E]\))')
LETTER_CH = re.compile(r'\b(only\s+[A-E]\s*(&|and|,)\s*[A-E]|[A-E]\s*(&|and)\s*[A-E](\s+only)?|both\s+[A-E]\s+and\s+[A-E]|[A-E],\s*[A-E](,| and))\b', re.I)
def flags_for(it, row):
    f = []
    tag = it['src'][0] if it['src'] else '?'
    txt = re.sub(r'<[^>]+>', ' ', row[4])
    body = re.sub(r'Also asked as:.*', '', txt, flags=re.S)
    body = html.unescape(body)
    locked = it.get('_ctx', {}).get('locked', False)          # letters still match the screen there
    if not locked:
        seen = set()
        for m in LETTER_RAT.finditer(body):
            if TF._NOT_A_CHOICE.search(body[max(0, m.start() - 16):m.start()]): continue   # Serogroup B, lipid A …
            seen.add(m.start()); f.append(f'letter reference in rationale: “…{body[max(0, m.start() - 30):m.end() + 30]}…”')
        for ctxt in TF.leftover_letters(body, len(row[2])):
            if not any(ctxt.strip()[:20] in x for x in f): f.append(f'possible letter reference: “…{ctxt}…”')
        for c in row[2]:
            if LETTER_CH.search(c) and not re.search(r'\b[A-E]\s*(and|&)\s*[A-E]\s+(subunits?|antigens?|toxins?|chains?|regions?)', c): f.append(f'choice refers to other letters: “{c}”')
    f += TF.extra_flags(row[1], body)
    if len({c.strip().lower() for c in row[2]}) != len(row[2]): f.append(f'duplicate choices: {row[2]}')
    if row[2] == ['True', 'False']:
        lead = re.match(r'^(⚠\s*)?(TRUE|FALSE)\b', it['rat'])
        if lead and (lead.group(2) == 'TRUE') != (row[3] == 0): f.append('T/F key disagrees with the rationale’s first word')
    if not row[4].strip(): f.append('empty rationale')
    return [f'{tag}: {x}' for x in f]

def answer_vs_variants(it):
    """an 'Also asked as' answer that matches a different choice better than the keyed one"""
    if not it['choices'] or not it['also']: return []
    nrm = lambda s: re.sub(r'[^a-z0-9 ]', '', s.lower())
    def sim(x, y):
        x, y = nrm(x), nrm(y)
        if not x or not y: return 0
        return 1 if (x in y or y in x) else difflib.SequenceMatcher(None, x, y).ratio()
    ch = dict(it['choices']); out = []
    for v in it['also']:
        av = re.sub(r'⚠.*', '', v['a']).strip()
        if av.lower() in ('true', 'false', ''): continue
        sc = {k: sim(av, t) for k, t in ch.items()}
        k = max(sc, key=sc.get)
        if sc[k] > 0.75 and k != it['ans'] and sc[k] > sc.get(it['ans'], 0) + 0.1:
            out.append(f"{it['src'][0]}: keyed {it['ans']} “{ch.get(it['ans'], '')[:40]}”, variant {v['tag']} answers “{av[:40]}” (≈ choice {k})")
    return out

# ---------- merge helpers
FOOT_RE = re.compile(r'<div style="margin-top:6px"><span style="font-size:12px;color:var\(--muted\)">Asked in (\d+) sets?: (.*?)</span></div>')
ALSO_RE = re.compile(r'<div style="margin-top:6px"><b>Also asked as:</b><ul.*?</ul></div>|<div class="rx-also">.*?(?=<div style="margin-top:6px"><span style="font-size:12px)', re.S)
def old_tags(row):
    m = FOOT_RE.search(row[4])
    return [html.unescape(t).strip() for t in m.group(2).split(' · ')] if m else []
def nq(q): return re.sub(r'[^a-z0-9]', '', re.sub(r'\s*\((T/F|[A-Z0-9-]+ version)\)\s*$', '', q.replace('\u200b', '').strip()).lower())
def nans(row): return re.sub(r'[^a-z0-9]', '', str(row[2][row[3]]).lower())
def nset(row): return sorted(re.sub(r'[^a-z0-9]', '', str(c).lower()) for c in row[2])
def refresh_footer(old_row, it, new_row=None):
    """keep the site's row; from a full-rationale PDF take its whole new rationale, else only the new footer"""
    r = list(old_row)
    if it.get('fmt') == 'v2' and new_row is not None:
        r[4] = new_row[4]; return r
    h = ALSO_RE.sub('', r[4]); h = FOOT_RE.sub('', h)
    r[4] = h + footer_html(it); return r

existing_consts = [c for t in plan['topics'] for c in (t['const_hy'], t['const_once']) if t['status'] == 'existing']
reg = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, '--banks', ','.join(existing_consts) or 'NONE']))
OLD = reg['banks']

result = {'banks': {}, 'report': {}, 'flags': [], 'variant_checks': [], 'fixes': fixes}
for t in plan['topics']:
    nn = t['num']
    tit = [i for i in items if i['topic'] == t.get('pdf_num', nn)]
    new_hy = sorted([i for i in tit if i['n'] >= 2], key=lambda i: -i['n']); new_once = [i for i in tit if i['n'] < 2]
    rows = {}
    for kind, lst in (('hy', new_hy), ('once', new_once)):
        rows[kind] = []
        for it in lst:
            r = to_row(it); rows[kind].append((r, it))
            result['flags'] += flags_for(it, r)
        for it in lst: result['variant_checks'] += answer_vs_variants(it)
    rep = collections.Counter(); detail = collections.defaultdict(list)
    if t['status'] == 'existing':
        old = [('hy', r) for r in OLD.get(t['const_hy'], [])] + [('once', r) for r in OLD.get(t['const_once'], [])]
        used = set(); final = {'hy': [], 'once': []}
        by_q = collections.defaultdict(list)
        for i, (k, r) in enumerate(old): by_q[nq(r[1])].append(i)
        for kind in ('hy', 'once'):
            for r, it in rows[kind]:
                cand = [i for i in by_q.get(nq(r[1]), []) if i not in used]
                how = 'text'
                if not cand:
                    st = set(it['src'])
                    sc = [(len(st & set(old_tags(old[i][1]))), i) for i in range(len(old)) if i not in used]
                    sc = [x for x in sc if x[0] > 0]
                    if sc: cand = [max(sc)[1]]; how = 'tags'
                if not cand:
                    final[kind].append(r); rep['new'] += 1; detail['new'].append(r[1][:90]); continue
                i = cand[0]; used.add(i); okind, orow = old[i]
                same_item = nans(orow) == nans(r)    # same keyed answer → the site's row wins (keeps later hand edits)
                if same_item and nset(orow) != nset(r):
                    rep['site edits kept (choices differ from PDF)'] += 1; detail['site_kept'].append(orow[1][:90])
                if same_item:
                    keep = refresh_footer(orow, it, r)
                    if okind != kind:
                        rep['moved to Exam 1' if kind == 'hy' else 'moved to Exam 2'] += 1
                        detail['moved'].append(orow[1][:90])
                    elif keep[4] != orow[4] and it.get('fmt') == 'v2': rep['rationale refreshed (progress kept)'] += 1
                    elif old_tags(orow) != it['src']: rep['new sources added'] += 1
                    elif nset(orow) == nset(r): rep['unchanged'] += 1
                    final[kind].append(keep)
                else:
                    if nq(orow[1]) == nq(r[1]) and okind == kind:
                        rep['answer updated'] += 1; detail['updated'].append(r[1][:90])
                        r[1] = orow[1]          # keep the exact old wording → progress kept
                    else:
                        rep['reworded/replaced (progress resets)'] += 1; detail['replaced'].append(r[1][:90])
                    final[kind].append(r)
        for i, (k, r) in enumerate(old):
            if i not in used:
                final[k].append(r); rep['kept (not in new PDF)'] += 1; detail['kept'].append(r[1][:90])
    else:
        final = {k: [r for r, _ in rows[k]] for k in rows}
        rep['new'] = sum(len(v) for v in final.values())
    # unique prompts per exam: identical stems stay apart invisibly — the later ones get one more zero-width space
    # each (progress/Anki hash the wording). Never a visible "(TAG version)" (the user asked for that, 2026-12-07).
    for k in final:
        seen = collections.Counter()
        for r in final[k]:
            base = re.sub(r'\s*\([A-Z]{1,6}\d{0,4}-\d{1,4}[a-z]? version\)$', '', r[1]).rstrip('​')
            if seen[base]: r[1] = base + '​' * seen[base]
            seen[base] += 1
        assert len({r[1] for r in final[k]}) == len(final[k]), f'duplicate prompts remain in {nn} {k}'
    result['banks'][t['const_hy']] = final['hy']; result['banks'][t['const_once']] = final['once']
    result['report'][nn] = {'hy': len(final['hy']), 'once': len(final['once']), 'changes': dict(rep), 'detail': dict(detail)}

unused = [k for k in fixes if k not in used_fix]
result['flags'] += FIX_MISSES
result['images'] = {k: os.path.abspath(v) for k, v in IMAGES.items()}
json.dump(result, open(out, 'w'), ensure_ascii=False)
if IMAGES: print(f'{len(IMAGES)} diagram image(s) → public/{IMG_DIR}/ (copied by emit.py)')
for nn, r in result['report'].items():
    print(f"{nn}: Exam 1 {r['hy']} · Exam 2 {r['once']} | " + ', '.join(f'{v} {k}' for k, v in r['changes'].items()))
L = sum(1 for b in result['banks'].values() for r in b if len(r[2]) > 2 and max(range(len(r[2])), key=lambda i: len(str(r[2][i]))) == r[3])
T = sum(1 for b in result['banks'].values() for r in b if len(r[2]) > 2)
print(f'correct answer is the longest choice in {L}/{T} MCQs (choices shuffle on screen)')
print(f'FLAGS ({len(result["flags"])}) — fix via fixes.json or confirm they are fine:')
for f in result['flags']: print('  ', f)
print(f'VARIANT CHECK ({len(result["variant_checks"])}) — usually a different angle or a ⚠ key conflict; read each:')
for f in result['variant_checks']: print('  ', f)
if unused: print('fixes.json entries never applied (tag not found):', unused)
