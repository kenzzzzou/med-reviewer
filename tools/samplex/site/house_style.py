"""House style for samplex rationales on the site — the look of the Microbiology and Medicine 1 samplexes.

A rationale in house style (main part, before "Also asked as"):
  [rx-note / rx-warn box]                      ⚠ key problems, source remarks ("not in the transes …")
  <p class="rx-star">★ <b>Answer</b> — one-sentence reason with the key term bold.</p>
  <ul><li>full sentences, ending in a period, with the testable words bold</li> … (2–4 bullets)</ul>
  <p class="rx-why"><b>Why not the others: Choice text</b> is … <b>Choice text</b> is …</p>
  <div class="rx-tbl"><table>…</table></div>   when the item contrasts 3+ things on shared features
  <figure class="rx-fig">…</figure>            diagrams, unchanged
  <p class="rx-pearl"><i>One-line takeaway</i></p>
Versions ("Also asked as") show only what each one adds; nothing when it adds nothing.

check(row) returns the list of house-style problems of one site row (empty = in house style).
"""
import re, html as H

TAGS = re.compile(r'<[^>]+>')
BLOCK = re.compile(r'</?(p|li|ul|ol|div|td|th|tr|table|thead|tbody|figure|br)\b[^>]*>')
def text(h): return H.unescape(TAGS.sub('', BLOCK.sub(' ', h)))

def split(rat):
    """(main html, versions html, footer html)"""
    i = rat.find('<div class="rx-also">')
    f = rat.find('<div style="margin-top:6px"><span style="font-size:12px;color:var(--muted)">Asked in')
    if f < 0: f = len(rat)
    if i < 0: return rat[:f], '', rat[f:]
    return rat[:i], rat[i:f], rat[f:]

LI = re.compile(r'<li>(.*?)</li>', re.S)
def fragments(h):
    """bullets that are note fragments: no end punctuation, start lowercase, or a pasted 'A. choice' line"""
    out = []
    for m in LI.finditer(h):
        if '<div class="rx-vx">' in m.group(1) or 'class="rx-tag"' in m.group(1): continue
        t = text(m.group(1)).strip()
        if not t: continue
        if re.match(r'^[A-E][.)]\s+[A-Z0-9“"(]', t) and len(t) < 120: out.append(('choice line', t))
        elif re.match(r'^[a-z]', t) and not re.match(r'^(e\.g\.|i\.e\.|vs\b|pH|mg|mL|cm|mm|n-|p-|c-|x-ray)', t): out.append(('starts lowercase', t))
        elif not re.search(r'[.!?:)\]”"…;]$', t) and len(t) > 0: out.append(('no end punctuation', t))
    return out

def is_tf(row): return [str(c).strip().lower() for c in row[2]] == ['true', 'false']
QC = re.compile(r'^(If )?(1\s*[><=≥≤]\s*2|2\s*[><=≥≤]\s*1|A\s*[><=]\s*B|B\s*[><=]\s*A|Not related|No relationship|Relationship cannot be determined|1\) (is|and)\b.*|They cannot be compared|Cannot be determined)\.?$', re.I)
def is_rule(row):
    """True/False and quantitative-comparison items: the rule is the explanation, no why-not
    (the same rule as the pooled-question-bank skill)"""
    return is_tf(row) or (len(row[2]) > 1 and all(QC.match(str(c).strip()) for c in row[2]))

def check(row):
    main, also, _ = split(row[4])
    p = []
    star = re.search(r'<p class="rx-star">(.*?)</p>', main, re.S)
    if not star: p.append('no ★ line')
    else:
        st = star.group(1)
        if not re.match(r'\s*★\s*<b>', st): p.append('★ line does not open with the bold answer')
        bold = re.match(r'\s*★\s*<b>(.*?)</b>', st, re.S)
        reason = text(re.sub(r'<b>.*?</b>', '', st, count=1)).strip(' .—–-★')
        if len(reason) < 15 and not (bold and len(text(bold.group(1))) >= 45): p.append('★ line has no reason')
        if re.search(r'\((Check|Note|Source)\b', text(st)): p.append('source/check remark inside the ★ line (belongs in an rx-note)')
    nb = len(re.findall(r'<b>', main))
    if nb < 5: p.append(f'only {nb} bold terms')
    if not is_rule(row) and len(row[2]) > 2 and 'rx-why' not in main: p.append('no "Why not the others"')
    elif 'rx-why' in main and not is_rule(row):
        w = re.search(r'<p class="rx-why">(.*?)</p>', main, re.S).group(1)
        w = re.sub(r'^<b>Why not the others:\s*</b>|^<b>Why not the others:\s*', '<b>', w)
        if not re.search(r'<b>[^<]{2,}</b>|“', w): p.append('why-not does not pick out the wrong choices (bold or quoted)')
    fr = fragments(main)
    if fr: p.append(f'{len(fr)} fragment bullet(s), e.g. {fr[0][0]}: “{fr[0][1][:60]}”')
    if re.search(r'\w\s+[.,;:](\s|<|$)', text(main)): p.append('space before punctuation')
    if re.search(r'</i></p><p><i>', row[4]): p.append('a line split into two paragraphs')
    vf = fragments(also)
    if vf: p.append(f'{len(vf)} fragment bullet(s) in "Also asked as", e.g. “{vf[0][1][:60]}”')
    bare = len(re.findall(r'<div class="rx-vx"><p class="rx-star">★ [^<]{0,80}</p></div>', also))
    if bare: p.append(f'{bare} version(s) that only repeat their answer')
    return p

def minor(row):
    """added while polishing, but not a reason by itself to polish an item"""
    return [] if 'rx-pearl' in split(row[4])[0] else ['no takeaway line']


def tokens(h, exclude=''):
    """the facts a rewrite must not lose: numbers and long words (9+ letters), minus those in the stem/choices"""
    t = text(h).lower()
    ex = set(re.findall(r'\d+(?:\.\d+)?|[a-z][a-z-]{8,}', text(exclude).lower()))
    return sorted(set(re.findall(r'\d+(?:\.\d+)?|[a-z][a-z-]{8,}', t)) - ex)

def figures(h): return re.findall(r'<img src="([^"]+)"', h)

def versions(also):
    """{version tag: additions html} from an "Also asked as" block"""
    out = {}
    for seg in re.split(r'(?=<li><span class="rx-tag">)', also)[1:]:
        tag = re.match(r'<li><span class="rx-tag">(.*?)</span>', seg).group(1)
        i = seg.find('<div class="rx-vx">')
        if i < 0: out[H.unescape(tag)] = ''; continue
        end = seg.rfind('</div></li>')
        out[H.unescape(tag)] = seg[i + len('<div class="rx-vx">'):end]
    return out

def set_versions(also, new):
    """replace the additions of the versions named in `new` ("" removes them)"""
    parts = re.split(r'(?=<li><span class="rx-tag">)', also)
    for k in range(1, len(parts)):
        seg = parts[k]
        tag = H.unescape(re.match(r'<li><span class="rx-tag">(.*?)</span>', seg).group(1))
        if tag not in new: continue
        i = seg.find('<div class="rx-vx">')
        tail_i = seg.rfind('</li>')
        head = seg[:i] if i >= 0 else seg[:tail_i]
        add = new[tag]
        parts[k] = head + (f'<div class="rx-vx">{add}</div>' if add else '') + seg[tail_i:]
    return ''.join(parts)

FOOT = re.compile(r'Asked in \d+ sets?: (.*?)</span>')
def first_tag(row):
    m = FOOT.search(row[4])
    return H.unescape(m.group(1).split(' · ')[0]).strip() if m else None
