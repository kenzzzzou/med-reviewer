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
             New "choices" are added to the stored ones by letter, new "stem"/"rat"/"also_q" pairs to the stored pairs.
             "skip": true leaves an item out (for an answer-only item with no choices; or give it "choices" and "ans").
             --fixes entries go on top of the stored ones field by field; a field set to null is removed.
             An entry is found by ANY of the item's source tags (the first tag changes when a newer exam repeats the
             item) and is then stored under the item's current first tag. "ans_text" / "choices_src" are added by this
             script: they pin an answer or choice fix to the choice's text, because the letters can change order.
             "for" is the samplex wording the fix was written for, added here too. A stored fix is used only on that
             question (without "for": the one the site shows under that tag); otherwise it BLOCKS. "for" given by hand confirms it.
             "q_full" is the whole question as the site shows it, "q_only" the question put after the case,
             "also_q" [[old,new]] pairs for the "Also asked as" HTML; "shown_ok": "reason" lets a question stay that
             seems to need a picture or case it does not have.
BLOCKING problems (an answer, choice or row fix that could not be applied safely; an item with no usable choices)
are listed at the end, the script exits 1 and emit.py refuses the banks until they are settled.

Update mode (topic folder already on the site): old rows are matched to new items by wording, else by shared source
tags when they are shown to be the same question (wording of that tag's version, same choices and answer, or "for"); if
not, it BLOCKS. Stem/choices/row fixes given now with --fixes reach the kept row too. Items whose keyed answer is unchanged keep the OLD row (earlier hand fixes, later site edits and study progress stay;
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
if os.path.exists(a[3]): os.remove(a[3])      # when this run fails, emit.py must not find the banks of the last one
items = json.load(open(a[0]))['items']; plan = json.load(open(a[1])); repo = a[2]; out = a[3]
# fixes: the ones stored with the site for this exam group (earlier loads), then --fixes on top
stored = os.path.join(repo, 'samplex-fixes', plan['group']['id'] + '.json')
fixes = json.load(open(stored)) if os.path.exists(stored) else {}
NEW = json.load(open(a[a.index('--fixes') + 1])) if '--fixes' in a else {}      # laid over the stored ones per item: resolve_fix
STORED = {k for k, v in fixes.items() if 'ans' in v and 'ans_text' not in v}
print(f'fixes: {len(fixes)} entries' + (f' (incl. stored {os.path.relpath(stored, repo)})' if os.path.exists(stored) else ''))
used_fix = collections.Counter()
BLOCK = []                        # problems that must be settled before the banks may be written to the site
used_new, old_letter = set(), set()      # --fixes tags found; items whose stored answer is only a letter
DECIDES = ('ans', 'choices', 'row')      # fix fields that change what is asked or keyed
n_ = TF.bare

PAIRED = {'ans': 'ans_text', 'choices': 'choices_src', 'rx': 'rx_src'}      # a field and the one that says what it was written for

def lay_over(fx, new):
    """fx with the fields of `new` on top; null removes a field. also_rx goes version by version, choices letter by letter,
    and [old, new] pairs are added to the stored ones"""
    fx = dict(fx)
    for x, y in new.items():
        if x == 'choices' and y and fx.get(x):
            src = {k: v for k, v in fx.get('choices_src', {}).items() if k not in y}; y = {**fx[x], **y}
            if src and 'choices_src' not in new: fx['choices_src'] = src
            elif 'choices_src' not in new: fx.pop('choices_src', None)
        elif x in PAIRED and PAIRED[x] not in new: fx.pop(PAIRED[x], None)
        if x in ('stem', 'rat', 'sections', 'also_q') and y and fx.get(x): y = [p for p in fx[x] if p[0] not in [q[0] for q in y]] + y
        if x == 'also_rx' and y is not None: y = {**fx.get(x, {}), **y}
        if y is None: fx.pop(x, None)
        else: fx[x] = y
    return fx

nans = lambda row: akey(row[2][row[3]])
def akey(c): return TF.bare(TF.lock_choices([SPELL.get(str(c).strip(), str(c))])[0][0]) or str(c).strip()      # "1 > 2" is not "1 < 2"
def asks(it, tag, pairs=()):
    """how this bank words the question: its stem and the version that carries the tag, with and without the stem fixes"""
    qs = TF.stems(it.get('case') or '', it['q']) + [v['q'] for v in it['also'] if v['tag'] == tag]
    return qs + [TF.with_pairs(q, pairs) for q in qs if pairs]
def says(row, tag):
    """how the site words it: its question and, under "Also asked as", the version that carries the tag"""
    return [row[1]] + re.findall(r'<li><span (?:class="rx-tag"|style="[^"]*")>' + re.escape(esc(tag)) + r'</span> (?:⚠ )?(.*?)(?: → <b>|<div class="rx-vx">|</li>)', row[4])
def clash(q, choices, key, row):
    """a stem as short as "What is the diagnosis?" with other choices and another answer is another question"""
    ch = {akey(c) for c in choices}
    return len(TF.squash(q)) < 45 and min(len(choices), len(row[2])) > 2 and not ch & {akey(c) for c in row[2]} and akey(key) != nans(row)
def most_choices(choices, row):
    """at least half of the choices are the site's ("All of the above" says nothing)"""
    ch, site = ({akey(c) for c in x} - {akey('AOTA'), akey('NOTA')} for x in (choices, row[2]))
    return 2 * len(ch & site) >= max(len(ch), len(site))
def same_choices(it, e, row):
    """a rewritten stem is still the same question when choices and answer are, apart from what the fix itself changes"""
    ch = {k: akey(v) for k, v in it['choices']}; site = {akey(c) for c in row[2]}
    if len(ch) < 3 or len(ch) != len(row[2]) or HS.is_rule(row) or len(site & set(ch.values())) < max(2, len(ch) - len(e.get('choices') or {})): return False
    key = ch.get(it['ans'].strip().upper())
    return key == nans(row) or (akey(e['ans_text']) == nans(row) if e.get('ans_text') else bool(e.get('ans'))) or key not in site
def fits(it, tag, e):
    """was the stored fix `e` of this tag written for this question?"""
    qs = asks(it, tag, e.get('stem')); rows = ROWS.get(tag, [])
    if tag in it['_sure']: return True
    no = lambda r: clash(it['q'], [v for _, v in it['choices']], dict(it['choices']).get(it['ans'], it['ans']), r)
    if e.get('for') and any(TF.same_wording(f, q) for f in (e['for'], TF.with_pairs(e['for'], e.get('stem')), (e.get('row') or ['', ''])[1]) for q in qs): return not any(map(no, rows))
    rows = rows or [r for r in [e.get('row')] if r]
    if e.get('for'): return bool(rows) and all(same_choices(it, e, r) for r in rows)
    return bool(rows) and all(any(TF.same_wording(x, q) for x in says(r, tag) for q in qs) and not no(r) or same_choices(it, e, r) for r in rows)
def settle(tag, new): return (f'Same question: put {json.dumps({tag: {"for": new}}, ensure_ascii=False)} in fixes.json. Another question: this tag is used twice — '
                              'give the new exam its own "tag" in the bank\'s config.json and build the bank again')

def askable(it): return bool(it['choices']) or it['ans'].strip().upper() in ('TRUE', 'FALSE', 'T', 'F')
def resolve_fix(it):
    """the item's fix, found by any of its source tags and moved to its current first tag: the stored entries first,
    then the new --fixes entries on top. Stored entries that disagree are reported, never dropped silently."""
    keys, mine = [t for t in it['src'] if t in fixes], [t for t in it['src'] if t in NEW]
    old = old_tags(live_row(it) or [''] * 5) if len(keys) > 1 else []
    if old and old[0] in keys:      # pooled on the site before: settled then, the site's own entry counts, and an answer stored since under another tag that the site shows
        live = nans(live_row(it)); keys = [k for k in keys if k == old[0] or k not in old or 'ans' not in fixes[old[0]] and fixes[k].get('ans_text') and akey(fixes[k]['ans_text']) == live]
        for k in set(old[1:]) & set(it['src']) & set(fixes) - set(keys):
            if fixes[k].get('ans') and 'ans' not in {**fixes[old[0]], **NEW.get(it['src'][0], {})}:
                BLOCK.append(f'{it["src"][0]}: the corrected answer stored under {k} ({fixes[k].get("ans_text") or fixes[k]["ans"]}) is not what the site shows — give the right "ans" under {it["src"][0]}')
    if not keys and not mine: return {}
    first, fx, new = it['src'][0], {}, {}
    for k in reversed(mine):
        for x in set(DECIDES) & set(new) & set(NEW[k]):
            if new[x] != NEW[k][x]: BLOCK.append(f'{first}: the new fixes under {" and ".join(mine)} disagree on "{x}" — give it once, under {first}')
        new.update(NEW[k])
    it['_sure'] = {k for k in mine if NEW[k].get('for') and any(TF.same_wording(NEW[k]['for'], q) for q in asks(it, k) + [it['q']])}      # confirmed by hand
    bad = [k for k in keys if set(fixes[k]) - set(new) - {*PAIRED.values(), 'for', 'why'} and not fits(it, k, fixes[k])]
    for k in bad:
        e = fixes[k]; was = e.get('for') or (ROWS.get(k) or [e.get('row') or ['', '(no question on the site has this tag)']])[0][1]
        BLOCK.append(f'{first}: the stored fix {k} ({", ".join(x for x in e if x not in PAIRED.values() and x != "for")}) was written for “{was}”, but this question reads “{it["q"]}”. {settle(k, it["q"])}')
    keys = [k for k in keys if k not in bad]
    if not keys and not mine: return {}
    for k in keys:
        e = fixes[k]
        for x, y in e.items():
            if x in PAIRED.values() or x == 'for': continue
            if x == 'also_rx': fx[x] = {**y, **fx.get(x, {})}; continue
            if x not in fx:
                fx[x] = y
                if x in PAIRED and PAIRED[x] in e: fx[PAIRED[x]] = e[PAIRED[x]]
            elif x not in new:
                p, q = (fx.get('ans_text'), e.get('ans_text')) if x == 'ans' else (None, None)
                if (n_(p) == n_(q)) if p and q else (x != 'ans' and fx[x] == y): continue
                if x in DECIDES: BLOCK.append(f'{first}: the stored fixes of {" and ".join(keys)} disagree on "{x}" ({p or fx[x]!r} / {q or y!r}) — these items are now pooled: store the right one')
                else: FIX_MISSES.append(f'{first}: now pools {" and ".join(keys)}, which both have a stored "{x}"; only the first is used. The one left out ({k}): {json.dumps(y, ensure_ascii=False)}')
    for k in keys: del fixes[k]
    for k in mine: used_new.add(k)
    text = {'stem', 'q_only', 'q_full'} & {x for x in new if new[x]}
    if fx.get('row') and 'row' not in new and (lost := [x for x in new if new[x] and x not in ('for', 'why', 'shown_ok', 'skip')]):
        BLOCK.append(f'{first}: a whole corrected "row" is stored for this question, so the new {lost} would do nothing — change that row, or remove it with "row": null')
    elif (whole := next((x for x in ('q_full', 'q_only') if fx.get(x) and x not in new), '')) and text:
        BLOCK.append(f'{first}: the whole question is stored as "{whole}", so the new {sorted(text)} would do nothing — change "{whole}", or remove it with null')
    if new.get('choices') and it['choices'] and (lost := [k for k in fx.get('choices') or {} if k not in new['choices'] and k not in fx.get('choices_src', {})]):
        BLOCK.append(f'{first}: the stored choice fix for {lost} does not say what it was written for — give those choices again with the new ones')
    if new.get('skip') is True: new['skip'] = 'with choices' if askable(it) else 'no choices'
    if set(keys) & STORED and 'ans' not in new: old_letter.add(first)
    fx = lay_over(fx, new); used_fix[first] += 1
    if fx: fx['for'] = TF.stems(it.get('case') or '', it['q'])[-1]
    if first not in bad: fixes[first] = fx
    it['_fix'] = set(keys)
    return fx

def live_row(it):
    """the site's current row of this item: the one sharing the most source tags"""
    best = max((len(set(it['src']) & set(old_tags(r))), -i) for i, r in enumerate(LIVE)) if LIVE else (0, 0)
    return LIVE[-best[1]] if best[0] else None

def pinned_choices(it, fx, tag):
    """[(letter, text)] with the choice fixes applied to the choices they were written for"""
    cf, chs = fx.get('choices', {}), it['choices']
    if not cf: return chs
    if not chs: return [[k, cf[k]] for k in sorted(cf)]                        # answer-only item: the choices are written here
    src, kept = fx.get('choices_src'), {}
    if src:
        at = {n_(v): k for k, v in chs}
        done = [k for k in cf if k in src and n_(src[k]) not in at and n_(cf[k]) in at]      # the bank already has it (corrections.py)
        lost = [k for k in cf if k in src and n_(src[k]) not in at and k not in done]
        if lost: BLOCK.append(f'{tag}: the choice fix for {lost} was written for choices this version does not have — rewrite it'); return chs
        moved = {k: at[n_(cf[k])] if k in done else at[n_(src[k])] if k in src else k for k in cf}
        kept = {moved[k]: src[k] for k in done}
        cf = {moved[k]: v for k, v in cf.items()}
    elif set(cf) != {k for k, _ in chs} and not any('choices' in NEW.get(t, {}) for t in it['src']):                                       # older fix, letters only: is the order still the same?
        old = live_row(it)
        if old and (len(old[2]) != len(chs) or any(k not in cf and n_(old[2][i]) != n_(TF.lock_choices([v])[0][0]) for i, (k, v) in enumerate(chs))):
            BLOCK.append(f'{tag}: the choices are not in the order this choice fix was written for — check it and store it again'); return chs
    fx['choices_src'] = {k: v for k, v in chs if k in cf and n_(v) != n_(cf[k])} | kept; fx['choices'] = cf
    if not fx['choices_src']: del fx['choices_src']
    return [[k, cf.get(k, v)] for k, v in chs]

def pinned_answer(it, fx, ch, letters, tag):
    """index of a corrected answer, by its text (a letter alone points elsewhere once the choices change order)"""
    want = fx.get('ans_text')
    if want is None:
        # an older stored fix has only the letter: the site's row shows which choice it meant
        old = live_row(it) if tag in old_letter else None
        if old: want = old[2][old[3]]
    if want is not None:
        hit = [i for i, c in enumerate(ch) if n_(c) == n_(want)]
        if len(hit) != 1: BLOCK.append(f'{tag}: the corrected answer “{want}” is not among the choices {ch} — set "ans" again'); return None
        i = hit[0]
    else:
        x = fx['ans'].strip().upper()
        if x not in letters: BLOCK.append(f'{tag}: the corrected answer {x} has no choice'); return None
        i = letters.index(x)
    if TF.is_locked([ch[i]]) and re.search(r'\b[A-H]\b', ch[i]) and not any('ans' in NEW.get(t, {}) for t in it['src']):      # "Both B and C": right only in the order it was written for
        old = live_row(it)
        if not old or list(map(n_, old[2])) != list(map(n_, ch)):
            BLOCK.append(f'{tag}: the corrected answer “{ch[i]}” names letters and the choices changed — set "ans" again'); return None
    fx['ans'], fx['ans_text'] = letters[i], ch[i]
    return i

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

def foot_html(it):
    n = it['n']
    return '<div style="margin-top:6px"><span style="font-size:12px;color:var(--muted)">Asked in %d set%s: %s</span></div>' % (
        n, '' if n == 1 else 's', ' · '.join(esc(t) for t in it['src']))

def footer_html(it):
    out = ''
    if it['also']:
        lis = ''.join('<li><span style="font-size:12px;color:var(--muted)">%s</span> %s%s</li>' % (
            esc(v['tag']), esc(v['q']), (' → <b>%s</b>' % esc(v['a'])) if v['a'] else '') for v in it['also'])
        out += '<div style="margin-top:6px"><b>Also asked as:</b><ul style="margin:4px 0 0 18px;padding:0">' + lis + '</ul></div>'
    return out + foot_html(it)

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
    FLAG = {'claude_key': 'key written for this bank', 'key_from_rationale': 'no key printed; read from its rationale'}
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
            mark = ''.join(f' ({"⚠ " if x == "claude_key" else ""}{FLAG[x]})' for x in v.get('flags', []) if x in FLAG)
            pics = ''.join(f'<figure class="rx-fig"><img src="{img_src(p, v["tag"] + "-q")}" alt="Question picture" loading="lazy"></figure>' for p in v.get('qimgs', []))
            lis.append(f'<li>{tag} {"⚠ " if v.get("warn") else ""}{esc(v["q"])}' + (f' → <b>{esc(a)}</b>' if a else '') + f'{mark}{pics}{extra}</li>')
    h = ('<div class="rx-also"><b>Also asked as:</b><ul>' + ''.join(lis) + '</ul></div>') if lis else ''
    return apply_pairs(h, (fx or {}).get('also_q', []), it['src'][0], 'also_q')

def rat_html_v2(it, fx, ctx):
    tag = it['src'][0] if it['src'] else '?'
    h = blocks_html(TF.clean_blocks(it['blocks'], (ctx or {}).get('choices')), ctx, tag)
    for old, new in (ctx or {}).get('renamed', []):       # the ★ line often opens with the old choice text
        h = h.replace(esc(old), esc(new), 1) if h.count(esc(old)) else h
    if fx.get('rx'):                                       # polished in house style (step 5b): replaces the PDF's layout
        if fx.get('rx_src'):                               # a newer PDF added facts the polish never saw → re-polish
            new = [w for w in HS.tokens(h, (ctx or {}).get('q', '') + ' ' + ' '.join((ctx or {}).get('choices', []))) if w not in fx['rx_src']]
            if new: FIX_MISSES.append(f'{tag}: polished rationale is older than this PDF\'s (new: {", ".join(new[:12])}) — re-polish it (step 5b)')
        words = lambda x: set(re.findall(r'[a-z]{5,}|\d+', html.unescape(re.sub(r'<[^>]+>', ' ', x)).lower()))
        warns = [b['h'] for b in it['blocks'] if b['k'] == 'warn' and len(words(b['h']) & words(fx['rx'])) < .6 * len(words(b['h']))]
        h = blocks_html([{'k': 'warn', 'h': w} for w in warns], ctx, tag) + TF.fix_subscripts(fx['rx']); used_fix[tag] += 1      # a ⚠ added after the polish still shows
    elif fx.get('rat'): h = apply_pairs(h, fx['rat'], tag, 'rat')
    if fx.get('note') and esc(fx['note']) not in h: h += '<div class="rx-note">%s</div>' % esc(fx['note'])
    if fx.get('note'): used_fix[tag] += 1
    return h + also_html_v2(it, fx) + foot_html(it)

def to_row(it):
    tag = it['src'][0] if it['src'] else '?'
    fx = resolve_fix(it)
    if fx.get('skip'):
        if fx['skip'] != 'with choices' and askable(it): BLOCK.append(f'{tag}: left out before, when it had no choices, but this bank has them: “{it["q"]}” — put it in with "skip": null, or keep it out with "skip": true')
        return None
    if fx.get('row'):                        # a question corrected on the site later (e.g. a GitHub report): that row wins
        r = json.loads(json.dumps(fx['row']))
        if old_tags(r) != it['src']:         # asked again since: its "Also asked as" and "Asked in" follow the bank
            r[4] = FOOT_RE.sub('', ALSO_RE.sub('', r[4])) + (also_html_v2(it, fx) + foot_html(it) if it.get('fmt') == 'v2' else footer_html(it))
            fx['row'] = json.loads(json.dumps(r))
        it['_ctx'] = {'choices': r[2], 'ans': 'ABCDEFGH'[r[3]], 'locked': True, 'renamed': []}
        return r
    q = it['q']
    if it.get('case'):                       # shared case box ("CASE 1 (for numbers 16–19): …") goes before the stem
        q = TF.clean_stem(it['case']).strip() + ' ' + q
    if fx.get('q_full'): q = fx['q_full']                      # already with its case
    elif fx.get('q_only'):
        if it.get('case'): q = TF.clean_stem(it['case']).strip() + ' ' + fx['q_only']
        elif not q.endswith(fx['q_only']): FIX_MISSES.append(f'{tag}: its "q_only" goes after a case, but this version has none — check the question')
    else: q = apply_pairs(q, fx.get('stem', []), tag, 'stem')
    q = TF.fix_subscripts(TF.clean_stem(q))
    ans = (fx.get('ans') or it['ans']).strip().upper()
    renamed = []
    if ans in ('TRUE', 'FALSE', 'T', 'F') and not it['choices']:
        q = re.sub(r'\s*(True or False|T or F|TRUE OR FALSE|\(T/F\))\s*[:.?]?\s*$', '', q).strip()
        q = re.sub(r'^\s*(True or False|T or F)\s*[:.-]\s*', '', q).strip() + ' (T/F)'
        ch, idx = ['True', 'False'], 0 if ans in ('TRUE', 'T') else 1
    else:
        new = any('choices' in NEW.get(t, {}) for t in it['src'])
        blind = live_row(it) if fx.get('choices') and not fx.get('choices_src') and not new else None
        pairs = pinned_choices(it, fx, tag)
        letters = [k for k, _ in pairs]
        ch, renamed = TF.lock_choices([SPELL.get(v.strip(), v) for _, v in pairs])
        ch = [TF.fix_subscripts(c) for c in ch]
        if len(ch) < 2:
            BLOCK.append(f'{tag}: no choices to pick from ({q[:70]!r}, answer {it.get("anstext") or ans!r}) — ask the user: give it "choices" and "ans" in fixes.json, or "skip": true')
            return None
        if fx.get('ans'): idx = pinned_answer(it, fx, ch, letters, tag)
        elif ans in letters: idx = letters.index(ans)
        else: BLOCK.append(f'{tag}: the key {ans!r} is not one of the choices {letters}'); idx = None
        if idx is None: return None
        if blind and n_(ch[idx]) != n_(blind[2][blind[3]]):
            BLOCK.append(f'{tag}: its choice fix has no record of the choices it was written for, and the answer would change from “{blind[2][blind[3]]}” to “{ch[idx]}” — check it and store "choices" and "ans" again')
            return None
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
def nq(q): return TF.bare(re.sub(r'\s*\((T/F|[A-Z0-9-]+ version)\)\s*$', '', q.replace('\u200b', '').strip()))
def nset(row): return sorted(akey(c) for c in row[2])
def same_row(it, r, old):
    """is the site's row `old` the question of this item, built as `r`? A shared tag alone does not show it"""
    tags = set(it['src']) & set(old_tags(old))
    if (it.get('_sure', set()) | it.get('_fix', set())) & tags: return True
    if any(TF.same_wording(x, q) for t in tags for x in says(old, t) for q in asks(it, t) + [r[1]]) and not clash(r[1], r[2], r[2][r[3]], old): return True
    return len(r[2]) > 2 and not HS.is_rule(r) and nset(r) == nset(old) and nans(r) == nans(old) or same_choices(it, fixes.get(it['src'][0], {}), old)
def other_star(row):
    """the choice the ★ line names when it is not the keyed one"""
    m = re.search(r'<p class="rx-star">\s*★?\s*<b>(.*?)</b>', HS.split(row[4])[0], re.S); ch = [n_(c) for c in row[2]]
    s, key = n_(m.group(1)) if m else '', ch[row[3]]
    if not s or key and (key in s or key.startswith(s)): return None
    return next((c for c, x in zip(row[2], ch) if x and (x == s or len(x) > 3 and s.startswith(x) or len(s) > 3 and x.startswith(s))), None)
def refresh_footer(old_row, it, new_row=None):
    """keep the site's row; from a full-rationale PDF take its whole new rationale, else only the new footer"""
    r = list(old_row)
    if it.get('fmt') == 'v2' and new_row is not None:
        r[4] = new_row[4]; return r
    h = ALSO_RE.sub('', r[4]); h = FOOT_RE.sub('', h)
    r[4] = h + footer_html(it); return r

def registry(*x): return json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, *x]))
R0 = registry()
in_group = [e['raw'] for e in R0['exams'].values() if e['raw'] and plan['group']['id'] in (e['category'], R0['categories'].get(e['category'], {}).get('parent'))]
existing_consts = [c for t in plan['topics'] for c in (t['const_hy'], t['const_once']) if t['status'] == 'existing']
OLD = registry('--banks', ','.join(dict.fromkeys(existing_consts + in_group)) or 'NONE')['banks']
LIVE = [r for b in OLD.values() for r in b]
ROWS = collections.defaultdict(list)
for r in LIVE:
    for x in old_tags(r): ROWS[x].append(r)
QUESTION, RATIONALE = {'stem', 'choices', 'row', 'q_full', 'q_only'}, {'row', 'rat', 'sections', 'note', 'rx', 'also_rx', 'also_q'}
CHANGED = []                      # (question, old answer, new answer)

result = {'banks': {}, 'report': {}, 'flags': [], 'variant_checks': [], 'fixes': fixes}
result['gate'] = json.load(open(a[0]))['meta'].get('gate')      # what load_bank.py found; emit.py asks for it
for t in plan['topics']:
    nn = t['num']
    tit = [i for i in items if i['topic'] == t.get('pdf_num', nn)]
    new_hy = sorted([i for i in tit if i['n'] >= 2], key=lambda i: -i['n']); new_once = [i for i in tit if i['n'] < 2]
    rows = {}
    for kind, lst in (('hy', new_hy), ('once', new_once)):
        rows[kind] = []
        for it in lst:
            r = to_row(it)
            if r is None: continue               # left out on purpose, or listed under BLOCKING
            rows[kind].append((r, it))
            result['flags'] += flags_for(it, r)
        for _, it in rows[kind]: result['variant_checks'] += answer_vs_variants(it)
    new_rows = {id(r) for k in rows for r, _ in rows[k]}      # rows of this bank; the others are kept from the site
    rep = collections.Counter(); detail = collections.defaultdict(list)
    if t['status'] == 'existing':
        old = [('hy', r) for r in OLD.get(t['const_hy'], [])] + [('once', r) for r in OLD.get(t['const_once'], [])]
        used = set(); final = {'hy': [], 'once': []}
        by_q = collections.defaultdict(list)
        for i, (k, r) in enumerate(old): by_q[nq(r[1])].append(i)
        both = [x for kind in ('hy', 'once') for x in rows[kind]]; pair = {}
        shared = lambda it, i: len(set(it['src']) & set(old_tags(old[i][1])))
        for step in ('text and tags', 'text', 'tags'):       # the surest matches first, so no question takes the row of another
            for r, it in both:
                if id(it) in pair: continue
                if step == 'tags':
                    near = [i for i in range(len(old)) if i not in used and shared(it, i)]
                    cand = [i for i in near if same_row(it, r, old[i][1])]
                    if near and not cand:
                        o = old[max(near, key=lambda i: shared(it, i))][1]; t_ = next(x for x in it['src'] if x in old_tags(o))
                        BLOCK.append(f'{it["src"][0]}: the site has another question under the tag {t_}: “{o[1]}” → {o[2][o[3]]}; this bank: “{r[1]}” → {r[2][r[3]]}. {settle(t_, it["q"])}')
                else: cand = [i for i in by_q.get(nq(r[1]), []) if i not in used and (shared(it, i) or step == 'text' and most_choices(r[2], old[i][1])) and not clash(r[1], r[2], r[2][r[3]], old[i][1])]
                if cand: pair[id(it)] = i = max(cand, key=lambda i: (shared(it, i), len(set(nset(old[i][1])) & set(nset(r))), -i)); used.add(i)
        for kind in ('hy', 'once'):
            for r, it in rows[kind]:
                given = {x for t_ in it['src'] for x in NEW.get(t_, {})}
                if id(it) not in pair:
                    final[kind].append(r); new_rows.add(id(r)); rep['new'] += 1; detail['new'].append(r[1][:90]); continue
                okind, orow = old[pair[id(it)]]
                same_item = nans(orow) == nans(r)    # same keyed answer → the site's row wins (keeps later hand edits)
                fx = fixes.get(it['src'][0], {}); was = HS.split((fx.get('row') or [''] * 5)[4] or fx.get('rx') or '')[0]
                if was and it.get('fmt') == 'v2' and not given & RATIONALE and n_(TF.fix_subscripts(was)) not in n_(HS.split(orow[4])[0]):
                    result['flags'].append(f'{it["src"][0]}: its rationale was edited on the site after the stored "{"row" if fx.get("row") else "rx"}" and this build puts the stored one back — to keep the edit, store the site\'s version')
                if not same_item: CHANGED.append((r[1], orow[2][orow[3]], r[2][r[3]])); detail['answer_changes'].append(CHANGED[-1])
                if same_item and nset(orow) != nset(r) and not given & QUESTION:
                    rep['site edits kept (choices differ from PDF)'] += 1; detail['site_kept'].append(orow[1][:90])
                if same_item:
                    keep = refresh_footer(orow, it, r)
                    if given & RATIONALE: keep[4] = r[4]
                    if given & QUESTION:                     # a fix given now is meant for the site, also when the answer stays
                        x = {**(orow[6] if len(orow) > 6 else {}), **(r[6] if len(r) > 6 else {})}
                        ask, pick = (r if given & s else orow for s in (QUESTION - {'choices'}, {'choices', 'row'}))      # only what the fix names
                        keep = [r[0], ask[1], *pick[2:4], keep[4]] + ([r[5] if len(r) > 5 else orow[5] if len(orow) > 5 else '', x] if x else orow[5:6])
                        if ask[1].rstrip('\u200b') != orow[1].rstrip('\u200b') and not x.get('k'): rep['reworded by a fix (progress resets)'] += 1; detail['replaced'].append(r[1][:90])
                    if okind != kind:
                        rep['moved to Exam 1' if kind == 'hy' else 'moved to Exam 2'] += 1
                        detail['moved'].append(orow[1][:90])
                    elif keep[4] != orow[4] and it.get('fmt') == 'v2': rep['rationale refreshed (progress kept)'] += 1
                    elif old_tags(orow) != it['src']: rep['new sources added'] += 1
                    elif nset(orow) == nset(r): rep['unchanged'] += 1
                    final[kind].append(keep); new_rows.add(id(keep))
                else:
                    if nq(orow[1]) == nq(r[1]) and okind == kind:
                        rep['answer updated'] += 1; detail['updated'].append(r[1][:90])
                        r[1] = orow[1]          # keep the exact old wording → progress kept
                        if len(orow) > 6: r = r[:5] + [r[5] if len(r) > 5 else '', orow[6]]      # a reworded question's progress key
                    else:
                        rep['reworded/replaced (progress resets)'] += 1; detail['replaced'].append(r[1][:90])
                    final[kind].append(r); new_rows.add(id(r))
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
    for r in final['hy'] + final['once']:
        tags = old_tags(r) or ['?']; kept = '' if id(r) in new_rows else ' (kept from the site, not in this bank)'
        why, sure = TF.context_gap(r[1], r[2], len(r) > 6 and bool((r[6] or {}).get('pics')))
        if why and not any(str(fixes.get(x, {}).get('shown_ok') or '').strip() for x in tags):
            (result['flags'] if kept or not sure else BLOCK).append(f'{tags[0]}{kept}: {"students cannot answer this as shown" if sure else "check that students can answer this as shown"}, {why}: “{r[1]}” — add what is missing ("stem", or the picture in the bank), leave it out ("skip"), or give "shown_ok": "reason"')
        if x := other_star(r): result['flags'].append(f'{tags[0]}{kept}: the ★ line names “{x}”, the keyed answer is “{r[2][r[3]]}” — the rationale argues for another choice, rewrite it')
    result['banks'][t['const_hy']] = final['hy']; result['banks'][t['const_once']] = final['once']
    result['report'][nn] = {'hy': len(final['hy']), 'once': len(final['once']), 'changes': dict(rep), 'detail': dict(detail)}

for k in NEW:                    # for an item that is not in this bank: kept with the stored ones, as before
    if k not in used_new: fixes[k] = lay_over(fixes.get(k, {}), NEW[k])
unused = [k for k in fixes if k not in used_fix]
# fine when the site keeps that row (it is not in this bank, or belongs to another topic); otherwise the correction would be lost
final_tags = {t for c, b in {**OLD, **result['banks']}.items() for r in b for t in old_tags(r)}
BLOCK += [f'{k}: a stored correction ({", ".join(x for x in DECIDES if x in fixes[k])}) matches no question in the new bank — give it the question\'s new source tag'
          for k in unused if any(x in fixes[k] for x in DECIDES) and k not in final_tags]
result['blocked'] = BLOCK
result['flags'] += FIX_MISSES
result['images'] = {k: os.path.abspath(v) for k, v in IMAGES.items()}
json.dump(result, open(out, 'w'), ensure_ascii=False)
if IMAGES: print(f'{len(IMAGES)} diagram image(s) → public/{IMG_DIR}/ (copied by emit.py)')
for nn, r in result['report'].items():
    print(f"{nn}: Exam 1 {r['hy']} · Exam 2 {r['once']} | " + ', '.join(f'{v} {k}' for k, v in r['changes'].items()))
print(f'ANSWER CHANGES ({len(CHANGED)})' + (' — if the old answer was a correction made on the site, store it as "ans" in fixes.json:' if CHANGED else ''))
for q, x, y in CHANGED: print(f'   {q}\n      {x} -> {y}')
L = sum(1 for b in result['banks'].values() for r in b if len(r[2]) > 2 and max(range(len(r[2])), key=lambda i: len(str(r[2][i]))) == r[3])
T = sum(1 for b in result['banks'].values() for r in b if len(r[2]) > 2)
print(f'correct answer is the longest choice in {L}/{T} MCQs (choices shuffle on screen)')
print(f'FLAGS ({len(result["flags"])}) — fix via fixes.json or confirm they are fine:')
for f in result['flags']: print('  ', f)
print(f'VARIANT CHECK ({len(result["variant_checks"])}) — usually a different angle or a ⚠ key conflict; read each:')
for f in result['variant_checks']: print('  ', f)
if unused: print('fixes.json entries never applied (tag not found):', unused)
if BLOCK:
    print(f'BLOCKING ({len(BLOCK)}) — settle each in fixes.json and build again; emit.py will not write these banks:')
    for x in BLOCK: print('  ', x)
    print('BUILD NEEDS ATTENTION'); sys.exit(1)
print('BUILD OK')
