#!/usr/bin/env python3
"""Open the site locally in Chrome and check the folders/exams from plan.json.

Usage: python3 ui_check.py plan.json REPO OUTDIR
Serves REPO/public on a free port, then: BANK_ISSUES / MISSING_BANKS must be empty; every exam in the plan must be
registered with the expected item count; the group folder, each topic folder and each exam open without page
errors; one question is answered and its rationale shown; for full-rationale PDFs every diagram file is served and
one question with a table + diagram renders them (image loaded, no block wider than the screen). Screenshots
(desktop 1280 px + phone 390 px, incl. rationale_*.png) go to OUTDIR.
Prints PASS/FAIL lines and exits 1 on any failure."""
import json, os, re, sys, socket, subprocess, time
from playwright.sync_api import sync_playwright

plan = json.load(open(sys.argv[1])); repo = sys.argv[2]; outdir = sys.argv[3]
os.makedirs(outdir, exist_ok=True)
built = json.load(open(sys.argv[4])) if len(sys.argv) > 4 else None
def kinds(t):
    """the topic's exams; one with no questions is not on the site (emit.py leaves it out)"""
    return [k for k in ('hy', 'once') if not built or built['banks'][t['const_' + k]] or t['exam_' + k] in t.get('exams_exist', [])]
s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
srv = subprocess.Popen([sys.executable, '-m', 'http.server', str(port), '--bind', '127.0.0.1'],
                       cwd=os.path.join(repo, 'public'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
base = f'http://127.0.0.1:{port}/index.html'
fails = []
def check(ok, msg):
    print(('PASS ' if ok else 'FAIL ') + msg)
    if not ok: fails.append(msg)
CHROME = next((p for p in [os.environ.get('CHROME', ''), '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
                           '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'] if os.path.exists(p)), None)
try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox']) if CHROME else p.chromium.launch()
        for vw, tag in ((1280, 'desktop'), (390, 'phone')):
            pg = b.new_page(viewport={'width': vw, 'height': 1100})
            errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(base + '#/'); pg.wait_for_timeout(1200)
            if tag == 'desktop' and built and built.get('images'):
                bad = [k for k in built['images'] if pg.request.get(f'http://127.0.0.1:{port}/{k}').status != 200]
                check(not bad, f"all {len(built['images'])} rationale diagram(s) are served {bad[:3]}")
            if tag == 'desktop':
                st = pg.evaluate('({issues:BANK_ISSUES.slice(0,20), missing:MISSING_BANKS.slice()})')
                check(not st['issues'], f"no question-bank issues {st['issues'][:5]}")
                check(not st['missing'], f"no missing banks {st['missing']}")
                for t in plan['topics']:
                    for kind in kinds(t):
                        eid = t['exam_' + kind]
                        n = pg.evaluate(f'EXAMS[{json.dumps(eid)}]?EXAMS[{json.dumps(eid)}].data.length:-1')
                        want = len(built['banks'][t['const_' + kind]]) if built else None
                        check(n > 0 and (want is None or n == want), f'{eid} registered with {n} items' + (f' (expected {want})' if want is not None else ''))
                        cat = pg.evaluate(f'EXAMS[{json.dumps(eid)}]?EXAMS[{json.dumps(eid)}].category:null')
                        check(cat == t['folder_id'], f'{eid} is in folder {cat}')
            g = plan['group']['id']
            pg.goto(base + f"#/s/{plan['subject']}/{g}"); pg.wait_for_timeout(700)
            pg.screenshot(path=os.path.join(outdir, f'group_{tag}.png'), full_page=True)
            txt = pg.inner_text('body')
            for t in plan['topics']:
                shown = re.sub(r'^(\d+(?:\.\d+)?[a-z]?)_\s*', r'\1 · ', t['title'], flags=re.I)
                name = shown.split(' · ', 1)[-1]
                check(name in txt, f'[{tag}] group page lists “{name}”')
            # numbered folders show their number in the tile (incl. letter suffixes like 13a)
            tiles = pg.evaluate("[...document.querySelectorAll('.scard .sicon.snum, .tl-num')].map(e=>e.textContent.trim())")   # folder cards, or the topic table's number tiles
            for t in plan['topics']:
                m = re.match(r'^(\d+(?:\.\d+)?[a-z]?)_', t['title'], re.I)
                if m: check(m.group(1) in tiles, f"[{tag}] folder {m.group(1)} shows its number in the tile (tiles: {tiles})")
            t0 = plan['topics'][0]
            pg.goto(base + f"#/s/{plan['subject']}/{t0['folder_id']}"); pg.wait_for_timeout(700)
            pg.screenshot(path=os.path.join(outdir, f'topic_{tag}.png'), full_page=True)
            for t in plan['topics']:
                for kind in kinds(t):
                    pg.goto(base + f"#/exam/{t['exam_' + kind]}"); pg.wait_for_timeout(500)
                    try:
                        pg.keyboard.press('1'); pg.wait_for_timeout(300)
                    except Exception: pass
                    has = 'RATIONALIZATION' in pg.inner_text('body').upper()
                    check(has, f"[{tag}] {t['exam_' + kind]} opens and shows a rationalization after answering")
                    if t is t0 and kind == 'hy':
                        pg.screenshot(path=os.path.join(outdir, f'question_{tag}.png'), full_page=True)
            # a full rationale with a table and a diagram: rendered, image loaded, nothing wider than the screen
            if built:
                hit = next(((t, kind, r) for t in plan['topics'] for kind in ('hy', 'once')
                            for r in built['banks'][t['const_' + kind]] if 'rx-fig' in r[4] and 'rx-tbl' in r[4]), None)
                if hit:
                    t, kind, r = hit
                    pg.goto(base + f"#/exam/{t['exam_' + kind]}"); pg.wait_for_timeout(600)
                    idx = pg.evaluate(f"E.items.findIndex(q=>q.q==={json.dumps(r[1])})")
                    if idx >= 0:
                        pg.evaluate(f"E.cur={idx};renderExam()"); pg.wait_for_timeout(300)
                        pg.locator('.opt').first.click(); pg.wait_for_timeout(800)
                        st = pg.evaluate("({imgs:[...document.querySelectorAll('.ex-body .rx-fig img')].map(i=>i.complete&&i.naturalWidth>0),"
                                         "tbls:document.querySelectorAll('.ex-body .rx-tbl table').length,"
                                         "wide:[...document.querySelectorAll('.ex-body>*')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).length})")
                        check(st['imgs'] and all(st['imgs']) and st['tbls'] > 0, f"[{tag}] rationale shows its table(s) and diagram(s) {st}")
                        check(st['wide'] == 0, f"[{tag}] rationale blocks fit the screen (wide tables scroll inside their box)")
                        pg.locator('.explain').first.screenshot(path=os.path.join(outdir, f'rationale_{tag}.png'))
            check(not errs, f'[{tag}] no page errors {errs[:3]}')
            sw = pg.evaluate('document.documentElement.scrollWidth')
            check(sw <= vw + 1, f'[{tag}] no sideways scroll ({sw}px)')
            pg.close()
        b.close()
finally:
    srv.terminate()
print('UI CHECK', 'OK' if not fails else f'FAILED ({len(fails)})')
sys.exit(1 if fails else 0)
