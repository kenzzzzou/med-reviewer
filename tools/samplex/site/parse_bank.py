#!/usr/bin/env python3
"""Parse a pooled question bank PDF (made by the pooled-question-bank skill) into items.json.

Usage:  python3 -I parse_bank.py BANK.pdf OUT.json [--glyphs MAP.json] [--dump-page N] [--legacy]

Two layouts are read:
  * full-rationale layout (Dec 2026 onwards; header "QUESTION & CHOICES | RATIONALIZATION | ANS" with a
    "TOPIC 01 · NAME · N items" sub-row) → parse_v2.py. Rationales come out as ordered blocks with bold/italic
    kept: ★ line, paragraphs, every bullet, "Why not the others", tables (rebuilt cell by cell), diagrams (cropped
    to JPEG next to OUT.json, in imgs/), note/⚠ boxes, the italic takeaway, and each "Also asked as" version with
    its own ★ line, bullets, tables and diagrams. "Same as under TAG above" references are replaced by a copy of
    that table/diagram, because on the site every question stands alone.
  * the older layout (short rationale paragraphs) → parse_v1.py.
Ends with PARSE OK or PARSE NEEDS ATTENTION. A PDF carries no check results: emit.py will ask for --unchecked "reason".
"""
import json, re, sys, os, collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def is_v2(path):
    import pdfplumber, logging
    logging.disable(logging.WARNING)
    import parse_v2
    with pdfplumber.open(path) as pdf:
        for p in pdf.pages[1:4]:
            L = parse_v2.page_layout(p)
            if not L or not L['sub']: continue
            parse_v2.fix_chars(p)
            t = p.crop((0, L['sub']['top'], p.width, L['sub']['bottom'] + 1)).extract_text() or ''
            if parse_v2.TOPIC_RE.match(t.strip()): return True
    return False


def report(meta, items, expected, v2):
    print('title:', meta['title'], '|', meta['subtitle'])
    print('layout:', 'full-rationale (v2)' if v2 else 'older (v1)')
    got = collections.Counter(i['topic'] for i in items)
    ok = True
    for t, (name, n) in expected.items():
        flag = '' if got[t] == n else '   <-- MISMATCH'
        ok &= got[t] == n
        hy = sum(1 for i in items if i['topic'] == t and i['n'] >= 2)
        print(f'  {t} · {name}: {got[t]}/{n} parsed (repeated {hy}, once {got[t]-hy}){flag}')
    print('  total', len(items), '| repeat profile', sorted(collections.Counter(i['n'] for i in items).items(), reverse=True))
    probs, notes = [], []
    for i in items:
        ks = [c[0] for c in i['choices']]
        tf = i['ans'].upper() in ('TRUE', 'FALSE', 'T', 'F')
        at = f"p{i['page']} {(i['src'] or ['?'])[0]}: "
        if not i['q']: probs.append(at + 'empty stem')
        if not tf and i['ans'] not in ks: probs.append(at + f"answer {i['ans']!r} not among choices {ks}")
        if not tf and ks != list('ABCDEFGH'[:len(ks)]): probs.append(at + f'choice letters {ks}')
        if not i['src']: probs.append(at + 'no source tags')
        if v2:
            kinds = [b['k'] for b in i['blocks']]
            if 'star' not in kinds: probs.append(at + 'no ★ line')
            if not i['blocks']: probs.append(at + 'empty rationale')
            for v in i['also']:
                if not v['tag']: probs.append(at + f"'Also asked as' version without a tag: {v['q'][:60]}")
                elif not v['same'] and not (v['q'] and v['a']): probs.append(at + f"version {v['tag']}: stem/answer not split ({v['q'][:50]})")
                for b in v['blocks']:
                    if b['k'] not in ('ul', 'star', 'table', 'img'):
                        probs.append(at + f"version {v['tag']}: unexpected {b['k']} block “{b.get('h', '')[:60]}” (text lost its version?)")
            if tf:
                star = next((b['h'] for b in i['blocks'] if b['k'] == 'star'), '')
                lead = re.match(r'★\s*(?:<b>)?\s*(TRUE|FALSE)\b', star)
                if lead and lead.group(1) != i['ans'].upper():
                    probs.append(at + f"T/F answer {i['ans']} but ★ line says {lead.group(1)}")
            if i.get('case'): notes.append(at + 'case box: ' + i['case'][:70])
    fixed = [i for i in items if i.get('badge', i['n']) != i['n']]
    if fixed:
        print(f'  repeat count taken from the source tags for {len(fixed)} item(s) (×N badge missing or lower):')
        for i in fixed: print(f"    p{i['page']} {(i['src'] or ['?'])[0]}: badge ×{i['badge']} → asked in {i['n']} sets")
    if v2:
        K = collections.Counter(b['k'] for i in items for b in i['blocks'])
        V = collections.Counter(b['k'] for i in items for v in i['also'] for b in v['blocks'])
        nimg = len({b['f'] for i in items for o in [i] + i['also'] for b in o['blocks'] if b['k'] == 'img'})
        refs = sum(1 for i in items for o in [i] + i['also'] for b in o['blocks'] if b.get('ref'))
        print(f"  rationale blocks: ★ {K['star']} · bullet lists {K['ul']} · why-not {K['why']} · tables {K['table']} · "
              f"diagrams {K['img']} · notes {K['note']} · ⚠ boxes {K['warn']} · takeaways {K['pearl']} · other paragraphs {K['p']}")
        print(f"  'Also asked as' additions: ★ {V['star']} · bullet lists {V['ul']} · tables {V['table']} · diagrams {V['img']}")
        print(f"  {nimg} diagram image(s) cropped; {refs} 'same as under … above' reference(s) replaced by a copy")
        import parse_v2
        for u in getattr(parse_v2.resolve_refs, 'unresolved', []): probs.append('unresolved reference ' + u)
        if notes:
            print(f'  {len(notes)} item(s) with a shared case box (its text is put before the stem):')
            for n_ in notes[:12]: print('    ' + n_)
    for p in probs[:40]: print('  PROBLEM', p)
    if len(probs) > 40: print(f'  … {len(probs) - 40} more problems')
    um = {}
    if v2:
        import parse_v2; um = parse_v2.unmapped
    else:
        import parse_v1; um = parse_v1.unmapped
    if um: print('  UNMAPPED GLYPHS (add to --glyphs):', {hex(ord(k)): v for k, v in um.items()})
    print('PARSE OK' if ok and not probs and not um else 'PARSE NEEDS ATTENTION')


if __name__ == '__main__':
    a = sys.argv[1:]
    pdf, out = a[0], a[1]
    glyphs = json.load(open(a[a.index('--glyphs') + 1])) if '--glyphs' in a else {}
    dump = int(a[a.index('--dump-page') + 1]) if '--dump-page' in a else None
    v2 = '--legacy' not in a and is_v2(pdf)
    if v2:
        import parse_v2
        parse_v2.GLYPHS.update(glyphs)
        if dump:
            import pdfplumber
            p = pdfplumber.open(pdf).pages[dump - 1]; parse_v2.fix_chars(p)
            for w in p.extract_words(extra_attrs=['fontname', 'size', 'non_stroking_color']):
                print(round(w['top'], 1), round(w['x0']), w['fontname'].split('+')[-1], round(w['size'], 1), parse_v2.col(w), w['text'])
            sys.exit(0)
        imgdir = os.path.join(os.path.dirname(os.path.abspath(out)), 'imgs')
        meta, items, expected = parse_v2.parse(pdf, imgdir)
        for i in items: i.pop('qimgs_raw', None)
    else:
        import parse_v1
        parse_v1.GLYPHS.update(glyphs)
        meta, items, expected = parse_v1.parse(pdf, dump)
    meta['expected'] = {t: {'name': n, 'count': c} for t, (n, c) in expected.items()}
    json.dump({'meta': meta, 'items': items}, open(out, 'w'), indent=1, ensure_ascii=False)
    print('NOT CHECKED: a PDF carries no receipt. Load its .site.json if there is one; otherwise emit.py needs --unchecked "reason"')
    report(meta, items, expected, v2)
