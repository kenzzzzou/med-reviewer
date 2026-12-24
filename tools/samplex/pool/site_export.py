"""The site data file: the pooled bank as data, for the load-samplex-to-site skill.

build.py writes it next to the PDF, as "<PDF name>.site.json". It holds the same rows as the PDF, in the same
order, with the same selection of repeat-version additions, but as structured fields instead of a page layout:

  {"format": "pooled-bank-site/1", "subject", "exam", "title", "subtitle", "source_pdf",
   "sets":   [{"tag", "label", "year"}],
   "topics": [{"key": 1, "num": "09", "name", "short", "count"}],      num = the user's lecture number
   "units":  [{"uid", "topic": 1, "n", "tags": [...], "case", "stem", "qimgs": [img id], "choices": [...],
               "ans": "A" | "TRUE" | "FALSE", "anstext", "qtype", "flags": [...],
               "note":  {"kind": "warn" | "note", "html"} | null,
               "star":  {"answer", "html", "reason", "written"},          html = the ★ line as the samplex printed it
               "body":  [{"k": "bul", "html", "lvl"} | {"k": "para", "html"} | {"k": "warn", "html"} |
                         {"k": "table", "rows": [[cell html]]} | {"k": "diag", "img": id} |
                         {"k": "why", "raw": html | null, "items": [{"letters": ["B"], "html", "echo", "written"}] | null}],
               "takeaway": {"html", "written"} | null,
               "also": [{"tag", "stem", "case", "ans", "anstext", "same", "warn", "flags", "nochoices",
                         "star": html | null, "bullets": [{"html", "lvl"}], "tables": [{"rows"}], "diags": [id]}]}],
   "images": {id: "data:image/jpeg;base64,…"}}

Nothing is reworded here. A main row's tables and diagrams are never replaced by "same as under TAG above": on the
site every question stands alone. A repeat version's additions are the ones the PDF prints. "written": true marks text written for the bank (✎ in the PDF).
"""
import base64, io, json, os, re, html
from common import split_why, vis, squash

FORMAT = 'pooled-bank-site/1'


class Exporter:
    def __init__(self, cfg, items, notes, STAR, WHY, TAKE, RAT, TOPICS, tlabel, CK_NOTE):
        self.cfg, self.items, self.notes = cfg, items, notes
        self.STAR, self.WHY, self.TAKE, self.RAT = STAR, WHY, TAKE, RAT
        self.TOPICS, self.tlabel, self.CK_NOTE = TOPICS, tlabel, CK_NOTE
        self.units, self.images, self.paths = [], {}, {}
        self.stats = {'why_split': 0, 'why_raw': 0, 'why_written': 0, 'warn_blocks': 0}

    # ---- images: one id per file, embedded as JPEG so the file travels alone
    def img(self, path, key=None):
        """key: the diagram's text — the same drawing cropped from two pages is one image"""
        if path in self.paths: return self.paths[path]
        if key and ('k', key) in self.paths: self.paths[path] = self.paths[('k', key)]; return self.paths[path]
        from PIL import Image
        im = Image.open(path)
        if im.mode not in ('RGB', 'L'):
            bg = Image.new('RGB', im.size, 'white'); bg.paste(im, mask=im.convert('RGBA').split()[-1]); im = bg
        buf = io.BytesIO(); im.convert('RGB').save(buf, 'JPEG', quality=85, optimize=True)
        k = 'img%03d' % (len(self.images) + 1)
        self.images[k] = 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()
        self.paths[path] = k
        if key: self.paths[('k', key)] = k
        return k

    @staticmethod
    def ans_of(it):
        if it['ch'] == ['True', 'False'] and it['ans'] in ('A', 'B'): return 'TRUE' if it['ans'] == 'A' else 'FALSE'
        return it['ans']

    def version(self, v, c, hidden, conflict, sv):
        sv = sv or {'star': None, 'bullets': [], 'tables': [], 'diags': []}
        return {'tag': v['id'], 'stem': v['stem'], 'case': v.get('case') if v.get('case') and v.get('case') != c.get('case') else '',
                'ans': self.ans_of(v), 'anstext': v['anstext'], 'same': bool(hidden), 'warn': bool(conflict),
                'flags': v.get('flags') or [], 'nochoices': not v['ch'], 'qimgs': [self.img(p) for p in v.get('images', [])],
                'star': sv['star'], 'bullets': sv['bullets'], 'tables': sv['tables'], 'diags': sv['diags']}

    def why_items(self, c, uid, raw):
        written = [{'letters': L.split(','), 'html': t, 'echo': '', 'written': True} for L, t in sorted(self.WHY.get(uid, {}).items())]
        if raw is None:
            if written: self.stats['why_written'] += 1
            return {'k': 'why', 'raw': None, 'items': written}
        parts = split_why(raw, c['ch'], c['ans'])
        if parts is None:
            self.stats['why_raw'] += 1
            return {'k': 'why', 'raw': raw, 'items': None, 'written_items': written}
        self.stats['why_split'] += 1
        for p in parts: p['written'] = False
        return {'k': 'why', 'raw': raw, 'items': sorted(parts + written, key=lambda p: p['letters'][0]) if written else parts}

    def add_unit(self, u, c, tags, also):
        uid = u['uid']; NOTE = self.notes.get('notes', {})
        note = None
        if uid in NOTE: note = {'kind': 'warn' if NOTE[uid].startswith('⚠') else 'note', 'html': NOTE[uid]}
        elif 'claude_key' in c.get('flags', []): note = {'kind': 'warn', 'html': self.notes.get('note_claude_key', self.CK_NOTE)}
        elif 'key_from_rationale' in c.get('flags', []):
            note = {'kind': 'note', 'html': 'No key letter is printed for this item in the samplex; the key shown was read from its own rationale.'}
        sb = next((b for b in c['blocks'] if b['k'] == 'star'), None)
        if sb:
            bare = len(re.sub(r'<b>.*?</b>', '', sb['t'], count=1).strip(' .—–-')) < 15
            r = self.STAR.get(uid, '') if bare else ''
            star = {'answer': c['anstext'], 'html': sb['t'], 'reason': r, 'written': bool(r)}
        else:
            reason = self.STAR.get(uid) or ('' if c['blocks'] else self.RAT.get(uid, ''))
            star = {'answer': c['anstext'], 'html': '', 'reason': reason, 'written': bool(reason)}
        body = []
        for b in c['blocks']:
            k = b['k']
            if k == 'star': continue
            if k == 'bul': body.append({'k': 'bul', 'html': b['t'], 'lvl': b.get('lvl', 0)})
            elif k == 'why': body.append(self.why_items(c, uid, b['t']))
            elif k == 'para':
                if b.get('warn') or vis(b['t']).startswith('⚠'): body.append({'k': 'warn', 'html': b['t']}); self.stats['warn_blocks'] += 1
                else: body.append({'k': 'para', 'html': b['t']})
            elif k == 'table': body.append({'k': 'table', 'rows': b['rows']})
            elif k == 'diag': body.append({'k': 'diag', 'img': self.img(b['f'], squash(b['text']))})
        if uid in self.WHY and not any(b['k'] == 'why' for b in c['blocks']):
            w = self.why_items(c, uid, None)
            at = next((i for i, b in enumerate(body) if b['k'] in ('table', 'diag')), len(body))   # house style: why-not before tables and diagrams
            body.insert(at, w)
        take = None
        if c.get('pearl'): take = {'html': html.escape(c['pearl']), 'written': False}
        elif uid in self.TAKE: take = {'html': self.TAKE[uid], 'written': True}
        self.units.append({'uid': uid, 'topic': u['topic'], 'n': u['n'], 'tags': tags, 'case': c.get('case') or '',
                           'stem': c['stem'], 'qimgs': [self.img(p) for p in c.get('images', [])], 'choices': c['ch'],
                           'ans': self.ans_of(c), 'anstext': c['anstext'], 'qtype': c.get('qtype'), 'flags': c.get('flags') or [],
                           'note': note, 'star': star, 'body': body, 'takeaway': take, 'also': also})

    def write(self):
        cfg = self.cfg
        count = {}
        for u in self.units: count[u['topic']] = count.get(u['topic'], 0) + 1
        out = {'format': FORMAT, 'subject': cfg['subject'], 'exam': cfg['exam'], 'title': cfg['title'], 'subtitle': cfg['subtitle'], 'semester': cfg.get('semester'),
               'source_pdf': os.path.basename(cfg['out_pdf']),
               'sets': [{'tag': s['tag'], 'label': s['label'], 'year': s.get('year', '')} for s in cfg['sets']],
               'topics': [{'key': t, 'num': self.tlabel(t), 'num_confirmed': bool(self.TOPICS[t].get('num')),
                           'name': self.TOPICS[t]['name'], 'short': self.TOPICS[t].get('short', ''), 'count': count[t]}
                          for t in self.TOPICS if t in count],
               'units': self.units, 'images': self.images}
        path = re.sub(r'\.pdf$', '', cfg['out_pdf']) + '.site.json'
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        json.dump(out, open(path, 'w'), ensure_ascii=False)
        return path

    def summary(self):
        s = self.stats
        return (f"{len(self.units)} units, {len(self.images)} images · why-nots split per choice {s['why_split']}, "
                f"kept as a paragraph {s['why_raw']}, written {s['why_written']} · ⚠ notes {s['warn_blocks']}")
