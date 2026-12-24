#!/usr/bin/env python3
"""Work out where a parsed pooled bank goes on the site → plan.json (edit it before building if the user renames things).

Usage: python3 -I plan.py items.json REPO plan.json [--numbers "01=07,02=08,…,07=13a"] [--subject para]
                          [--group "Pre-Finals"] [--source-name FILE.pdf] [--same-exam]

--numbers maps the PDF's own topic numbers to the numbers the user's lectures use (the order the topics were
taught: 07, 08 … 13a, 13b, 14). The PDF usually numbers its sections 01, 02, … and that is NOT the site's number.
Without --numbers the PDF's numbers are used and the plan prints a warning: confirm the numbering with the user first.

Decides, per topic in the PDF:
  * subject (from --subject, else the one whose name or known short name IS the bank's title; anything else stops and
    asks) and its semester (SUBJECTS "sem", else 1): a bank of another semester stops, even with --subject; exam group folder under <subject>-samplex
    (from --group, else from the PDF subtitle, e.g. "PRE-FINALS · TOPICS 07–12" → "Pre-Finals"), existing or new;
  * topic folder: existing one with the same number in that group (update) or a new one named like the subject's
    Lecture Exams folder with that number ("07_Intestinal Cestodes"), else "NN_<PDF topic name>";
  * ids: folder, exams <folder>-hy / <folder>-once, bank consts <P>_SXNN_HY_RAW / _ONCE_RAW (kept if they exist; a new
    one gets the exam's name in it when the plain one is taken);
  * data file (the subject's existing file, else data/<subject>.js), short names, descriptions and tags
    (kept from existing exams; new ones get the Lecture Exams short name and "TODO" text to fill in).
Prints the plan in plain words for the confirmation message."""
import json, re, sys, subprocess, os, collections, itertools

HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default
items_path, repo, out = args[0], args[1], args[2]
if os.path.exists(out): os.replace(out, out + '.old')      # when this run stops, the next step must not find the plan of the last bank
def site_num(x):
    x = x.strip()
    m = re.fullmatch(r'(\d+)((?:\.\d+)?)([A-Za-z]?)', x)
    if not m: sys.exit(f'--numbers: {x!r} is not a topic number like 07, 13a or 10.1')
    return m.group(1).zfill(2) + m.group(2) + m.group(3).lower()
NUM_RX = r'\d+(?:\.\d+)?[a-z]?'          # site topic numbers: 07, 13a, 10.1 (index.html uses the same pattern)
def id_num(nn): return nn.replace('.', '-')        # folder/exam ids: pharma-sx10-1
def const_num(nn): return nn.replace('.', '_').upper()   # bank constants: PHARMA_SX10_1_HY_RAW
NUMS = {}
if opt('--numbers'):
    for pair in re.split(r'\s*,\s*', opt('--numbers').strip()):
        if not pair: continue
        k, _, v = pair.partition('=')
        if not v: sys.exit(f'--numbers: {pair!r} should look like 01=07')
        NUMS[site_num(k)] = site_num(v)
D = json.load(open(items_path)); meta, items = D['meta'], D['items']
reg = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo]))
S, C, E = reg['subjects'], reg['categories'], reg['exams']

def sem_of(k): return S[k].get('sem') or 1
def nth(n): return '1st sem' if n == 1 else '2nd sem'
ALIASES = {'para': ['PARA'], 'micro': ['MICRO', 'MIC'], 'patho': ['PATHO', 'PTL'], 'pharma': ['PHARMA', 'PHA'],
           'surg': ['SURGERY 1', 'SURG', 'SURG 1', 'SUR'], 'ane': ['ANESTHESIA', 'ANES', 'ANE'],
           'epi': ['CLINICAL EPIDEMIOLOGY 2', 'CLIN EPI', 'CLIN EPI 2', 'EPIDEMIOLOGY', 'EPI', 'CE2']}
# what a real title carries besides the subject. Semester words stay in, so "ANESTHESIOLOGY 2ND SEM" is asked about
DECOR = re.compile(r'\b(?:POOLED|QUESTION BANK|COMPILED|SAMPLEX|REVIEWER|PRO MAX|PDF|(?:CE|LE|SE) ?\d|'
                   r'(?:(?:\d(?:ST|ND|RD|TH)|FIRST|SECOND|THIRD|FOURTH) )?(?:SHIFTING|CLUSTER|PRE ?FINALS?|FINALS?|MIDTERMS?|PRELIMS?|LONG(?= EXAM))'
                   r'(?: EXAM(?:INATION)?)?(?: \d+)?|EXAM(?:INATION)?)\b')
def words(s): return re.sub(r'[^A-Z0-9]+', ' ', s.upper()).strip()
def skey(s):
    """"Medicine I", "MEDICINE 1" → MEDICINE1"""
    return re.sub(r' (I{1,3}|IV)$', lambda m: {'I': '1', 'II': '2', 'III': '3', 'IV': '4'}[m.group(1)], words(s)).replace(' ', '')
def names(sid):
    """every way a title may name this subject; a second entry with the same name (ane2) shares the first one's short names"""
    twins = [k for k in S if skey(S[k]['name']) == skey(S[sid]['name'])]
    return {skey(n) for n in [sid, S[sid]['name'], re.sub(r'\s*\d+$', '', S[sid]['name'])] + [a for k in twins for a in ALIASES.get(k, [])]}
def subject_list(ids): return '\n'.join(f'  {k} · {S[k]["name"]} ({nth(sem_of(k))})' for k in ids)
def how_to_add(sid, sem):
    """what index.html needs before a bank can go to subject `sid`"""
    like = S.get(sid) or next((S[k] for k in S if re.sub(r'\d+$', '', k) == re.sub(r'\d+$', '', sid)), {})
    q = lambda x: json.dumps(x, ensure_ascii=False)
    name = re.sub(r'\d+$', str(sem), like.get('name', 'NAME'))
    out = []
    if sid not in S:
        out.append('in const SUBJECTS={, above the last entry:\n'
                   f'  {sid}:{{name:{q(name)}, icon:{q(like.get("icon", "📘"))}, color:{q(like.get("color", "#1266d4"))}, desc:""'
                   + (f', sem:{sem}' if sem != 1 else '') + '},')
    if f'{sid}-samplex' not in C:
        out.append('in const CATEGORIES={, as the first entry:\n'
                   f'  "{sid}-samplex":{{subject:"{sid}",fixed:true,icon:"🗂️",color:"#b45309",cls:"sec-amber",title:"Samplex",\n    desc:"Past-exam samplexes"}},')
    return 'Add to public/index.html (ask the user first):\n' + '\n'.join(out) + f'\nThen run again with --subject {sid}.'
def other_entry(sem):
    """(id, on the site?) of this subject's entry for another semester: ane → ane2, med1 → med2"""
    base = re.sub(r'\d+$', '', subj)
    k = next((k for k in S if re.sub(r'\d+$', '', k) == base and sem_of(k) == sem), None)
    return (k, True) if k else (f'{base}{sem}', False)

bank_sem = meta.get('semester') or int(opt('--semester', '0')) or None
if bank_sem not in (None, 1, 2): sys.exit(f'the bank says semester {bank_sem!r}: it must be 1 or 2')
subj = opt('--subject')
if not subj:
    title = next((t for t in (meta.get('title') or '', opt('--source-name', '')) if DECOR.sub('', words(t)).strip() or skey(t) in {n for k in S for n in names(k)}), '')
    found = [k for k in S if {skey(title), skey(DECOR.sub('', words(title)))} & names(k)]
    if len(found) > 1: found = [k for k in found if sem_of(k) == bank_sem] or found
    if len(found) != 1:
        sys.exit(f'Could not tell the subject from {title!r}: ' + ('more than one subject has that name.' if found else 'no subject on the site has exactly that name.')
                 + f' Ask the user, then pass --subject with one of:\n{subject_list(found or S)}\n'
                 'A subject that is not on the site yet: pass its new id (e.g. --subject ane2) to see what to add.')
    subj = found[0]
if subj not in S:
    sys.exit(f'{subj!r} is not a subject on the site. The subjects are:\n{subject_list(S)}'
             + (f'\nIf it is a new subject: {how_to_add(subj, bank_sem or 2)}' if re.fullmatch(r'[a-z][a-z0-9]*', subj) else ''))
sem = sem_of(subj)
if not bank_sem: sys.exit(f'STOP: this bank does not say its semester, and {subj} ({S[subj]["name"]}) is a {nth(sem)} subject. Ask the user, then add --semester 1 or --semester 2.')
if bank_sem != sem:
    k, there = other_entry(bank_sem)
    sys.exit(f'STOP: this bank is {nth(bank_sem)}, but {subj} ({S[subj]["name"]}) is a {nth(sem)} subject on the site.\n'
             + (f'Use --subject {k} ({S[k]["name"]}, {nth(bank_sem)}).' if there else
                f'{k} is on the site as {nth(sem_of(k))}: if it is the {nth(bank_sem)} entry, set sem:{bank_sem} on it in SUBJECTS.' if k in S else
                f'The site sets the semester per subject, so {S[subj]["name"]} needs a second entry of its own. {how_to_add(k, bank_sem)}'))

def norm(s): return re.sub(r'[^a-z0-9]', '', s.lower())
def guess_group():
    """the exam-period part of the subtitle: "PRE-FINALS · TOPICS 07–12" or "MIC · 2ND SHIFTING EXAM" (skip the
    subject's own name/abbreviation and the "TOPICS …" part)"""
    sub = meta.get('subtitle', '')
    for g in (p.strip() for p in re.split(r'\s*·\s*', sub) if p.strip()):
        if skey(g) in names(subj) or re.match(r'^(TOPICS?|POOLED|QUESTION BANK)\b', g, re.I): continue
        return g.title() if g.isupper() else g
    return None
group = opt('--group') or guess_group() or 'Samplex'
group = re.sub(r'\b(\d+)(St|Nd|Rd|Th)\b', lambda m: m.group(1) + m.group(2).lower(), group)
group = re.sub(r'\bExamination\b', 'Exam', group, flags=re.I)        # "2nd Shifting Examination" → "2nd Shifting Exam" 

samplex_id = f'{subj}-samplex'
if samplex_id not in C: sys.exit(f'{S[subj]["name"]} ({subj}, {nth(sem)}) has no Samplex folder on the site. {how_to_add(subj, sem)}')
def children(pid): return [k for k in reg['catOrder'] if C[k]['parent'] == pid]
def descendants(pid):
    out = []
    for k in children(pid): out += [k] + descendants(k)
    return out

# prefix conventions from existing samplex folders / banks of this subject
sx_ids = [k for k in descendants(samplex_id) if re.match(r'^[a-z0-9]+-sx', k)]
prefix = (re.match(r'^([a-z0-9]+)-sx', sx_ids[0]).group(1) if sx_ids else subj)
raws = [e['raw'] for e in E.values() if e['subject'] == subj and e['raw']]
sx_consts = [r for r in raws if re.match(r'^[A-Z0-9]+_SX', r)]
cprefix = re.match(r'^([A-Z0-9]+)_SX', sx_consts[0]).group(1) if sx_consts else prefix.upper()
# every name in use: anything index.html mentions, the banks, and the ids given out in this plan
used = set(re.findall(r'[\w-]+', open(os.path.join(repo, 'public/index.html'), encoding='utf-8').read())) | set(C) | set(E) | {c for f in reg['dataFiles'].values() for c in f}
def free(make):
    """the first names from make(tag) that nobody uses, all of them together; tag = '', the exam's slug, then slug + x, xx, …"""
    for i in itertools.count():
        new = make('' if i == 0 else gslug + 'x' * (i - 1))
        if not used & set(new): used.update(new); return new
# data file = the file holding most of this subject's banks
cnt = collections.Counter(f for f, cs in reg['dataFiles'].items() for r in raws if r in cs)
data_file = cnt.most_common(1)[0][0] if cnt else f'{subj}.js'

gslug = re.sub(r'[^a-z0-9]+', '', group.lower().replace('exam', ''))[:12] or 'sx'
grp = next((k for k in children(samplex_id) if norm(C[k]['title']) == norm(group)), None)
group_new = grp is None
if group_new:
    grp = f'{prefix}-sx-{gslug}'
    while grp in used or os.path.exists(os.path.join(repo, 'samplex-fixes', grp + '.json')): grp += 'x'     # old fixes of another exam would be read
    used.add(grp)

def lecture_folder(nn):
    for k in descendants(f'{subj}-practice'):
        m = re.match(r'^(' + NUM_RX + r')[_ ·]', C[k]['title'], re.I)
        if m and site_num(m.group(1)) == nn: return k
    return None

topics = []
existing_in_group = {site_num(re.match(r'^(' + NUM_RX + r')', C[k]['title'], re.I).group(1)): k
                     for k in children(grp) if not group_new and re.match(r'^\d', C[k]['title'])}
unknown = [k for k in NUMS if k not in meta['expected']]
if unknown: sys.exit(f'--numbers names PDF topics that are not in the PDF: {unknown} (PDF has {list(meta["expected"])})')
missing = [k for k in meta['expected'] if NUMS and k not in NUMS]
if missing: sys.exit(f'--numbers leaves out PDF topic(s) {missing}: give a number for every topic')
if len(set(NUMS.values())) != len(NUMS): sys.exit('--numbers gives two topics the same number')
if len({NUMS.get(k) or site_num(k) for k in meta['expected']}) != len(meta['expected']): sys.exit(f'two topics of the bank have the same number: {list(meta["expected"])}')
for pn, info in meta['expected'].items():
    nn = NUMS.get(pn) or site_num(pn)          # "7" in the bank is folder 07
    t = {'num': site_num(nn), 'pdf_num': pn, 'pdf_name': info['name'], 'count': info['count'],
         'hy_count': sum(1 for i in items if i['topic'] == pn and i['n'] >= 2),
         'once_count': sum(1 for i in items if i['topic'] == pn and i['n'] < 2)}
    lec = lecture_folder(nn)
    if nn in existing_in_group:
        fid = existing_in_group[nn]
        exs = [k for k in reg['examOrder'] if E[k]['category'] == fid]
        have = {kind: next((k for k in exs if k.endswith('-' + kind)), None) for kind in ('hy', 'once')}
        raw = next((E[k]['raw'] for k in have.values() if k and E[k]['raw']), None)
        base = re.sub(r'_(HY|ONCE)_RAW$', '', raw) if raw else f'{cprefix}_SX{const_num(nn)}'
        miss = [kind for kind in have if not have[kind]]
        new = free(lambda tag: [f'{fid}{"-" + tag if tag else ""}-{kind}' for kind in miss] + [f'{base}{tag.upper()}_{kind.upper()}_RAW' for kind in miss]) if miss else []
        ids, consts = dict(zip(miss, new)), dict(zip(miss, new[len(miss):]))
        hy, on = have['hy'] or ids['hy'], have['once'] or ids['once']
        t.update(status='existing', folder_id=fid, title=C[fid]['title'], icon=C[fid]['icon'], folder_desc=C[fid]['desc'],
                 exam_hy=hy, exam_once=on, const_hy=E[hy]['raw'] if hy in E else consts['hy'], const_once=E[on]['raw'] if on in E else consts['once'],
                 short=next((re.sub(r'\s*Samplex · Exam \d\s*$', '', E[k]['short']) for k in (hy, on) if k in E), None),
                 desc_hy=E[hy]['desc'] if hy in E else 'TODO', desc_once=E[on]['desc'] if on in E else 'TODO',
                 tags=None, exams_exist=[k for k in (hy, on) if k in E])
    else:
        def fresh(tag):
            f, c = f'{prefix}-sx{tag}{"-" if tag else ""}{id_num(nn)}', f'{cprefix}_SX{tag.upper()}{const_num(nn)}'
            return [f, f'{f}-hy', f'{f}-once', f'{c}_HY_RAW', f'{c}_ONCE_RAW']
        fid, ex_hy, ex_once, ch, co = free(fresh)
        short = None
        if lec:
            lex = [E[k] for k in reg['examOrder'] if E[k]['category'] == lec and E[k].get('short')]
            if lex: short = re.sub(r'\s*·\s*Exam \d.*$', '', lex[0]['short'])
        t.update(status='new', folder_id=fid, title=C[lec]['title'] if lec else f"{nn}_{info['name']}",
                 icon=C[lec]['icon'] if lec else '📝', folder_desc='TODO',
                 exam_hy=ex_hy, exam_once=ex_once, const_hy=ch, const_once=co,
                 short=short or re.sub(r'\s*\(.*?\)|\s+—.*$', '', info['name']).strip(),
                 desc_hy='TODO', desc_once='TODO', tags='TODO', exams_exist=[])
    t['lecture_folder'] = lec
    topics.append(t)

def stem(s): return re.sub(r'[^a-z0-9]', '', re.sub(r'<[^>]+>|\(T/F\)\s*$', '', str(s)).lower())
same = [t for t in topics if t['status'] == 'existing']
def stop(why):
    k, there = other_entry(3 - sem)
    sys.exit(f'STOP: {why}\n      This looks like a different exam, and loading it would mix the two. Ask the user which it is:\n'
             f'      * another semester ({nth(3 - sem)}): --group does not help, because the site sets the semester per subject, not per folder. '
             + (f'Use --subject {k}.\n' if there else f'{S[subj]["name"]} needs its own entry with sem:{3 - sem} (e.g. {k}) and its {k}-samplex folder, then --subject {k} (which also shows what to add).\n')
             + '      * another exam of the same semester: give it its own folder with --group "...".\n'
             '      * really the same exam: add --same-exam.')
if not group_new and not existing_in_group and any(e['category'] in [grp] + descendants(grp) for e in E.values()):
    sys.exit(f'STOP: "{group}" ({grp}) holds its exam directly, without numbered topic folders, so these scripts cannot update it '
             '(--same-exam does not change that): they would add new topic folders next to the old exam and ask its questions twice.\n'
             '      Update that exam by hand, or ask the user whether this bank is another exam that gets its own folder with --group "...".')
if existing_in_group and '--same-exam' not in args:      # a real update repeats what is already there; another semester's bank doesn't
    if not same: stop(f'"{group}" is already on the site with topics {", ".join(sorted(existing_in_group))}, and this bank has none of them.')
    want = [e['raw'] for e in E.values() if e['raw'] and e['category'] in [t['folder_id'] for t in same]]
    rows = json.loads(subprocess.check_output(['node', os.path.join(HERE, 'site_registry.js'), repo, '--banks', ','.join(want)]))['banks'] if want else {}
    live = [q for q in (stem(r[1]) for b in rows.values() for r in b) if q]
    # containment, not common.same_question: that calls "Which worm number 3 is it?" and "Which drug number 3 is it?" one question
    text = '|'.join(stem(q) for i in items for q in [f"{i.get('case') or ''} {i['q']}"] + [v.get('q') or '' for v in i.get('also') or []])
    kept = sum(q in text for q in live)
    if live and (kept < len(live) * 0.2 if len(live) >= 10 else not kept):
        stop(f'"{group}" already has topics {", ".join(t["num"] for t in same)} on the site, but only {kept} of their {len(live)} questions are in this bank.')

plan = {'subject': subj, 'subject_name': S[subj]['name'], 'semester': sem, 'samplex_id': samplex_id,
        'group': {'id': grp, 'title': group, 'status': 'new' if group_new else 'existing',
                  'desc': C[grp]['desc'] if not group_new else None},
        'prefix': prefix, 'const_prefix': cprefix, 'data_file': data_file,
        'data_file_new': data_file not in reg['dataFiles'],
        'numbering': 'given' if NUMS else 'pdf (NOT confirmed)',
        'source_name': opt('--source-name', ''), 'pdf_title': meta.get('title'), 'pdf_subtitle': meta.get('subtitle'),
        'topics': topics}
json.dump(plan, open(out, 'w'), indent=1, ensure_ascii=False)

def disp(t): return re.sub(r'^(' + NUM_RX + r')_\s*', r'\1 · ', t, flags=re.I)
print(f"{S[subj]['name']} ({nth(sem)}) → Samplex → {group}  ({'NEW folder' if group_new else 'existing folder'}, id {grp})")
for t in topics:
    print(f"  {disp(t['title'])}  ({'new' if t['status'] == 'new' else 'existing'}, id {t['folder_id']}) — "
          f"Exam 1: {t['hy_count']} · Exam 2: {t['once_count']}  [PDF: {t['pdf_num']} · {t['pdf_name']}]")
print(f"data file: {data_file}{' (NEW)' if plan['data_file_new'] else ''}")
if meta.get('numbers_from_bank') and not NUMS:
    print('Topic numbers: the lecture numbers saved in the pooled bank (' + ', '.join(meta['expected']) + ').')
elif not NUMS:
    print('WARNING: topic numbers are the PDF\'s own (' + ', '.join(meta['expected']) + '). The site uses the lecture order.\n'
          '         Confirm the number of every topic with the user, then re-run with --numbers "01=07,02=08,…".')
nolec = [t['num'] for t in topics if t['status'] == 'new' and not t['lecture_folder']]
if nolec: print('Names from the PDF headings (no Lecture Exams folder with that number):', ', '.join(nolec))
todo = [f"{t['num']}:{k}" for t in topics for k in ('folder_desc', 'desc_hy', 'desc_once', 'tags') if t.get(k) == 'TODO']
if todo: print('Fill in before building:', ', '.join(todo))
