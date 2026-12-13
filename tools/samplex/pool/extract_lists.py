"""Extract items from plain-list samplexes (no table), as listed in config "list_sources".

    python3 extract_lists.py config.json

Two kinds:
  {"sec": "28SE2", "pdf": "src/a.pdf", "kind": "questions", "strip": ["Page \\\\d+ of \\\\d+"]}
      "N. stem" followed by "A. choice" lines; no key. Keys must then come from somewhere else
      (another printing, or keys written for the bank in work/claude_keys.json — always flagged).
  {"sec": "29CE3", "pdf": "src/b.pdf", "kind": "stem_answer", "answer": "letter"}
  {"sec": "29CE4", "pdf": "src/c.pdf", "kind": "stem_answer", "answer": "after_question"}
      Answer keys that print the question and the correct answer only, no choices.
      "letter": the answer starts at the last " X. " ("... is: B. Lactic acid").
      "after_question": the answer is everything after the last "?".
      "item_regex" (optional) marks where each item starts; default '_{3,}\\s*(\\d{1,3})\\.' (blank line + number).
  {"sec": "28FI", "pdf": "src/d.pdf", "kind": "keyed_list", "skip": ["UST-FMS", "Prepared by"]}
      Department answer keys that print the key letter in the blank before each number
      ("__B___1. stem" + "A. choice" lines). Also reads a "True or false" block (choices True/False)
      and "Matching type" blocks ("Match the …" + a Column B of "A. option" lines at the right),
      and case vignettes printed between questions and closed by "For numbers 48-52".
      Options: "key_regex" (default '^\\s*_+([A-E])_+\\s*(\\d{1,3})\\.\\s*(.*)$'), "skip" (regexes of
      header/footer/signature lines to ignore). Tables printed inside the paper (an agents table
      for a True/False block) are NOT read: add them as config "item_groups" with "table".
Writes <work>/raw_<sec>.json in the same shape as extract_tables.py.
"""
import subprocess, re, json, os
from common import load_config
cfg = load_config()

def keyed_list(src, path):
    t = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, text=True).stdout
    lines = [l.rstrip() for l in t.split('\n')]
    QN = re.compile(src.get('key_regex', r'^\s*_+([A-E])_+\s*(\d{1,3})\.\s*(.*)$'))
    CH = re.compile(r'^\s*([A-E])[.,]\s+(.*)$')
    SKIP = [re.compile(x) for x in src.get('skip', [])] + [re.compile(r'^\s*_{5,}\s*$')]
    items, cur, mode, opts, tf_text, block_case, cases, vign, page = [], None, 'mcq', [], '', '', [], [], 1
    for i, l in enumerate(lines):
        if '\f' in l: page += l.count('\f')
        s = l.replace('\f', '')
        if any(x.search(s) for x in SKIP): continue
        if re.match(r'^\s*True or false', s, re.I): mode, tf_text, cur = 'tf', s.strip(), None; continue
        if re.match(r'^\s*Matching type', s, re.I): mode, cur = 'match', None; continue
        if mode == 'match' and re.match(r'^\s*Match the ', s):
            opts, block_case = [], s.strip()
            for l2 in lines[i + 1:]:
                if re.match(r'^\s*Match the ', l2) or any(x.search(l2) for x in SKIP): break
                m = re.search(r'\s{3,}([A-E])\.\s+(\S.*)$', l2) or re.match(r'^\s{20,}([A-E])\.\s+(\S.*)$', l2)
                if m: opts.append(m.group(2).strip())
            cur = None; continue
        if mode == 'match' and re.match(r'^\s*Column', s): continue
        m = QN.match(s)
        if m:
            stem = re.split(r'\s{3,}[A-E]\.\s', m.group(3))[0] if mode == 'match' else m.group(3)
            cur = {'n': int(m.group(2)), 'key': m.group(1), 'stem': [stem.strip()], 'ch': [], 'mode': mode, 'page': page,
                   'case': block_case if mode == 'match' else '', 'opts': list(opts)}
            items.append(cur); continue
        if not s.strip() and mode == 'tf': cur = None              # a blank line ends a True/False statement
        if not s.strip() and mode == 'mcq' and cur is not None and cur['ch']: cur, vign = None, []; continue
        if mode == 'mcq' and cur is None and s.strip():           # text between questions = a vignette
            m2 = re.match(r'^\s*For numbers (\d+)\s*[-–]\s*(\d+)', s)
            if m2: cases.append((int(m2.group(1)), int(m2.group(2)), ' '.join(vign))); vign = []
            else: vign.append(s.strip())
            continue
        if cur is None or not s.strip(): continue
        if mode == 'mcq':
            m = CH.match(s)
            if m: cur['ch'].append(m.group(2).strip())
            elif cur['ch']: cur['ch'][-1] += ' ' + s.strip()
            else: cur['stem'].append(s.strip())
        elif mode == 'tf': cur['stem'].append(s.strip())
        else:
            part = re.split(r'\s{3,}[A-E]\.\s', s)[0].strip()
            if part and not re.match(r'^[A-E]\.\s', part): cur['stem'].append(part)
    out = []
    for it in items:
        ch = it['ch'] if it['mode'] == 'mcq' else ['True', 'False'] if it['mode'] == 'tf' else it['opts']
        idx = 'ABCDE'.index(it['key'])
        case = next((t for lo, hi, t in cases if lo <= it['n'] <= hi), None)
        case = case if case is not None else (it['case'] if it['mode'] == 'match' else tf_text if it['mode'] == 'tf' else None)
        out.append({'sec': src['sec'], 'n': it['n'], 'heading': '', 'stem': ' '.join(it['stem']).strip(), 'ch': ch, 'ans': it['key'],
                    'anstext': ch[idx] if idx < len(ch) else '', 'a_raw': it['key'], 'at_raw': '', 'blocks': [], 'refs': [], 'images': [],
                    'pages': [it['page']], 'qtype': {'mcq': 'mcq', 'tf': 'tf', 'match': 'match'}[it['mode']],
                    'case': {'text': case, 'tables': [], 'images': []} if case else None})
    return out
for src in cfg.get('list_sources', []):
    path = src['pdf'] if os.path.isabs(src['pdf']) else os.path.join(cfg['_base'], src['pdf'])
    out, bad = [], []
    if src['kind'] == 'keyed_list':
        out, bad = keyed_list(src, path), []
        bad = [o['n'] for o in out if len(o['ch']) < 2 or not o['anstext']]
    elif src['kind'] == 'questions':
        t = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, text=True).stdout
        for p in src.get('strip', []): t = re.sub(p, '', t)
        for b in re.split(r'\n\s*(?=\d{1,3}\. )', '\n' + t):
            m = re.match(r'\s*(\d{1,3})\. (.*)', b, re.S)
            if not m: continue
            parts = re.split(r'\n\s*([A-E])\. ', '\n' + m.group(2))
            stem = re.sub(r'\s+', ' ', parts[0]).strip()
            ch = [re.sub(r'\s+', ' ', parts[i + 1]).strip() for i in range(1, len(parts) - 1, 2)]
            if len(ch) < 2: bad.append(int(m.group(1)))
            out.append({'sec': src['sec'], 'n': int(m.group(1)), 'heading': '', 'stem': stem, 'ch': ch, 'ans': '', 'anstext': '',
                        'blocks': [], 'refs': [], 'images': []})
    else:
        t = subprocess.run(['pdftotext', path, '-'], capture_output=True, text=True).stdout.replace('\f', '\n')
        rx = src.get('item_regex', r'_{3,}\s*(\d{1,3})\.')
        for m in re.finditer(rx + r'\s*(.*?)(?=' + rx + r'|\Z)', t, re.S):
            n, body = int(m.group(1)), re.sub(r'\s+', ' ', m.group(2)).strip()
            if src.get('answer') == 'letter':
                mm = re.match(r'(.*)\s([A-E])\.\s+(.*)$', body)
                stem, ans = (mm.group(1).strip(), mm.group(3).strip()) if mm else (body, '')
            else:
                k = body.rfind('?')
                stem, ans = (body[:k + 1].strip(), body[k + 1:].strip()) if k > 0 else (body, '')
            if not ans: bad.append(n)
            out.append({'sec': src['sec'], 'n': n, 'heading': '', 'stem': stem, 'ch': [], 'ans': '', 'anstext': ans,
                        'blocks': [], 'refs': [], 'images': []})
    json.dump(out, open(os.path.join(cfg['work_dir'], f"raw_{src['sec']}.json"), 'w'), indent=1, ensure_ascii=False)
    nums = [o['n'] for o in out]
    gaps = [n for n in range(1, max(nums) + 1) if n not in nums] if nums else []
    print(f"{src['sec']}: {len(out)} items, gaps {gaps[:20]}, could not split stem/choices or answer: {bad[:20]}")
