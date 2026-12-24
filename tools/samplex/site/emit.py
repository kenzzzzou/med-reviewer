#!/usr/bin/env python3
"""Write the built banks into the site and register folders/exams. Run only after the user confirmed the plan.

Usage: python3 -I emit.py plan.json banks.json REPO [--date 2026-12-07] [--unchecked "reason"]

Nothing is written unless load_bank.py found the bank's receipt and checks in order, or a reason was given there or here
with --unchecked. Banks read from the PDF (parse_bank.py) have no such results, so they always need the reason.

* data file (public/data/<file>): an existing const's array is replaced in place (from "const NAME=[" to the
  first line "];" after it); new consts are appended at the end under a header comment. A new data file gets
  its own <script> tag after the last data tag.
* index.html: new group folder + topic folders go after the subject's last samplex folder (or after
  <subject>-samplex); new exams after the subject's last exam. Existing entries are left alone, except the
  group folder's "Topics 07–14" description, which is recomputed.
* copies the rationale diagrams listed in banks.json "images" to public/img/<subject>/<group id>/;
* bumps the data file's ?v= (YYYYMMDDa, b, …), sets the footer "Last updated" date,
  and stores the fixes used at samplex-fixes/<group id>.json (repo root, not deployed) for the next update.
"""
import json, re, sys, os, datetime
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, '..', 'pool'), HERE]      # in the skill, common.py lies beside this script
from common import unchecked
a, reason = unchecked(sys.argv[1:])
plan = json.load(open(a[0])); built = json.load(open(a[1])); repo = a[2]
today = datetime.date.fromisoformat(a[a.index('--date') + 1]) if '--date' in a else datetime.date.today()
banks = built['banks']
if built.get('blocked'): sys.exit('banks.json has BLOCKING problems (see build_banks.py) — nothing written:\n  ' + '\n  '.join(built['blocked']))
gate = built.get('gate') or {'why': ['banks.json has no check results: it comes from an older load (run load_bank.py and build_banks.py again) or from the PDF alone (parse_bank.py)']}
reason = reason or str(gate.get('unchecked') or '').strip()
if gate.get('ok') is not True:
    if not reason: sys.exit('This bank was not checked — nothing written:\n  ' + '\n  '.join(gate.get('why') or ['no reason recorded']) + '\nRun what is named, load and build again; or, if the user agrees, add --unchecked "reason"')
    print(f'UNCHECKED BANK, let through: {reason}')
for t in plan['topics']:
    for k in ('folder_desc', 'desc_hy', 'desc_once', 'tags', 'short', 'title'):
        if t.get(k) == 'TODO' or (k != 'tags' and not t.get(k) and t['status'] == 'new'):
            sys.exit(f"plan.json topic {t['num']}: fill in {k} first")
J = lambda x: json.dumps(x, ensure_ascii=False)
subj = plan['subject']

# ---------------- data file
dpath = os.path.join(repo, 'public/data', plan['data_file'])
src = open(dpath).read() if os.path.exists(dpath) else ''
src0 = src
def body(rows): return ',\n'.join(J(r) for r in rows)
appended = []
for t in plan['topics']:
    for kind, const in (('hy', t['const_hy']), ('once', t['const_once'])):
        rows = banks[const]
        if not rows and t['exam_' + kind] not in t.get('exams_exist', []): continue      # nothing asked in 2+ sets (or once): no empty exam
        m = re.search(r'^const ' + re.escape(const) + r'\s*=\s*\[\n', src, re.M)
        if m:
            end = src.index('\n];', m.end() - 1); tags = lambda s: {x for f in re.findall(r'Asked in \d+ sets?: (.*?)</span>', s) for x in f.split(' · ')}
            if t['status'] == 'new' and rows and tags(src[m.end():end]) and not tags(src[m.end():end]) & tags(body(rows)): sys.exit(f'{const} was added by another load after this plan was made: run plan.py again. Nothing written.')
            src = src[:m.end()] + body(rows) + src[end:]
        else:
            label = 'asked in 2+ sets' if kind == 'hy' else 'asked once'
            appended.append(f"/* ---------- {t['title']} · {label} ({len(rows)} items) ---------- */\nconst {const}=[\n{body(rows)}\n];")
if appended:
    nums = [t['num'] for t in plan['topics']]
    head = (f"/* ==== {plan['subject_name'].upper()} · {plan['group']['title']} Pooled Question Bank (Topics {nums[0]}–{nums[-1]}) ====\n"
            f"   Source: {plan.get('source_name') or plan.get('pdf_title')}. Per topic: *_HY_RAW = asked in 2+ sets (most repeated first),\n"
            f"   *_ONCE_RAW = asked in 1 set. T/F items use True/False choices. Built {today.isoformat()}. */")
    src = src.rstrip('\n') + ('\n\n' if src else '') + head + '\n' + '\n'.join(appended) + '\n'
open(dpath, 'w').write(src)

# ---------------- diagram images used by the rationales (full-rationale PDFs)
import shutil
n_img = 0
for dest, f in (built.get('images') or {}).items():
    to = os.path.join(repo, 'public', dest)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    if not os.path.exists(to) or open(to, 'rb').read() != open(f, 'rb').read():
        shutil.copyfile(f, to); n_img += 1

# ---------------- index.html
ipath = os.path.join(repo, 'public/index.html')
h = open(ipath).read()
def block_span(name):
    i = h.index('const ' + name + '={'); j = h.index('\n};', i); return i, j
def entry_end(start):
    """index just after the line that closes the entry starting at `start` (a line ending in '},')"""
    k = start
    while True:
        e = h.index('\n', k)
        if h[k:e].rstrip().endswith('},'): return e + 1
        k = e + 1
def find_entry(name, key):
    i, j = block_span(name)
    m = re.search(r'^  "' + re.escape(key) + r'":\{', h[i:j], re.M)
    return (i + m.start()) if m else None

# group folder + topic folders
cat_lines = []
g = plan['group']
nums_all = sorted({t['num'] for t in plan['topics']})
if g['status'] == 'new' and not find_entry('CATEGORIES', g['id']):
    cat_lines.append(f'  "{g["id"]}":{{subject:"{subj}",parent:"{plan["samplex_id"]}",icon:"📝",color:"#b45309",cls:"sec-amber",title:{J(g["title"])},\n'
                     f'    desc:{J("Topics " + (nums_all[0] + "–" + nums_all[-1] if len(nums_all) > 1 else nums_all[0]))}}},')
for t in plan['topics']:
    if t['status'] == 'new' and not find_entry('CATEGORIES', t['folder_id']):      # already there: emit was run before with this plan
        cat_lines.append(f'  "{t["folder_id"]}":{{subject:"{subj}",parent:"{g["id"]}",icon:"{t["icon"]}",color:"#b45309",cls:"sec-amber",title:{J(t["title"])},\n'
                         f'    desc:{J(t["folder_desc"])}}},')
if cat_lines:
    i, j = block_span('CATEGORIES')
    tree = {plan['samplex_id']}
    starts = []
    for m in re.finditer(r'^  "([a-z0-9-]+)":\{subject:"' + subj + r'"(?:,fixed:true)?(?:,parent:"([a-z0-9-]+)")?', h[i:j], re.M):
        if m.group(1) in tree or (m.group(2) in tree):
            tree.add(m.group(1)); starts.append(i + m.start())
    at = entry_end(max(starts))
    h = h[:at] + '\n'.join(cat_lines) + '\n' + h[at:]
else:
    # existing group: recompute its "Topics a–b" description if new numbers arrived
    pass
# group desc range (existing groups too)
st = find_entry('CATEGORIES', g['id'])
if st is not None:
    en = entry_end(st)
    i, j = block_span('CATEGORIES')
    kids = re.findall(r'parent:"' + re.escape(g['id']) + r'"[^\n]*title:"(\d+(?:\.\d+)?)[a-z]?[_ ]', h[i:j])
    if kids:
        ks = sorted(set(kids), key=lambda x: [int(p) for p in x.split('.')]); rng = ks[0] + '–' + ks[-1] if len(ks) > 1 else ks[0]
        seg = h[st:en]
        seg2 = re.sub(r'desc:"Topics [^"]*"', 'desc:' + J('Topics ' + rng), seg)
        h = h[:st] + seg2 + h[en:]

# exams
ex_lines = []
for t in plan['topics']:
    tags = t['tags'] if isinstance(t['tags'], list) else [x.strip() for x in re.split(r'[,·]', t['tags'] or '') if x.strip()]
    for kind in ('hy', 'once'):
        eid = t['exam_' + kind]
        if eid in t.get('exams_exist', []) or find_entry('EXAMS', eid) or not banks[t['const_' + kind]]: continue
        if kind == 'hy':
            ex_lines.append(f'  "{eid}":{{subject:"{subj}",category:"{t["folder_id"]}",icon:"⭐",cls:"sec-amber",title:"Exam 1 — Repeated Questions (High-Yield)",short:{J(t["short"] + " Samplex · Exam 1")},\n'
                            f'    desc:{J(t["desc_hy"])},\n    tags:{J(tags + ["samplex", plan["group"]["title"].lower(), "high-yield", "repeated"])},\n'
                            f'    data:rawBank("{t["const_hy"]}").map(toQ)}},')
        else:
            ex_lines.append(f'  "{eid}":{{subject:"{subj}",category:"{t["folder_id"]}",icon:"📝",cls:"sec-teal",title:"Exam 2 — Asked Once",short:{J(t["short"] + " Samplex · Exam 2")},\n'
                            f'    desc:{J(t["desc_once"])},\n    tags:{J(tags + ["samplex", plan["group"]["title"].lower(), "asked once"])},\n'
                            f'    data:rawBank("{t["const_once"]}").map(toQ)}},')
if ex_lines:
    i, j = block_span('EXAMS')
    starts = [i + m.start() for m in re.finditer(r'^  "[a-z0-9-]+":\{subject:"' + subj + r'"', h[i:j], re.M)]
    at = entry_end(max(starts)) if starts else j + 1
    h = h[:at] + '\n'.join(ex_lines) + '\n' + h[at:]

# script tag / version
f = plan['data_file']
stamp = today.strftime('%Y%m%d')
m = re.search(r'data/' + re.escape(f) + r'\?v=(\w+)', h)
nv = m.group(1) if m else None
if m and src == src0:
    pass                                   # data unchanged → keep the cache version
elif m:
    old = m.group(1)
    nv = stamp + (chr(ord(old[-1]) + 1) if old.startswith(stamp) and old[-1].isalpha() else 'a')
    h = h.replace(m.group(0), f'data/{f}?v={nv}')
else:
    last = list(re.finditer(r'<script src="data/[\w.-]+\.js\?v=\w+"></script>', h))[-1]
    nv = stamp + 'a'
    h = h[:last.end()] + f'\n<script src="data/{f}?v={nv}"></script>' + h[last.end():]
h = re.sub(r'Last updated: [A-Z][a-z]{2} \d{1,2}, \d{4}', 'Last updated: ' + today.strftime('%b ') + str(today.day) + today.strftime(', %Y'), h)
open(ipath, 'w').write(h)

# fixes kept for the next update of this group
fx = built.get('fixes') or {}
if fx:
    os.makedirs(os.path.join(repo, 'samplex-fixes'), exist_ok=True)
    json.dump(fx, open(os.path.join(repo, 'samplex-fixes', g['id'] + '.json'), 'w'), indent=1, ensure_ascii=False)
print(f"wrote {plan['data_file']} (?v={nv}), {len(cat_lines)} folder(s), {len(ex_lines)} exam(s); "
      f"{n_img} diagram image(s) copied; fixes stored: {len(fx)}")
