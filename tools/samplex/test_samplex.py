"""Tests for the samplex scripts: python3 tools/samplex/test_samplex.py   (needs only Python and node)

Loads small made-up banks into a throwaway copy of the site and checks what must never go wrong again: corrections
lost on an update, medical terms rewritten as choice letters, conflicting facts dropped as repeats."""
import json, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); S = os.path.join(HERE, 'site')
sys.dont_write_bytecode = True
sys.path[:0] = [S, os.path.join(HERE, 'pool')]
import textfix as TF
from common import split_why, signs, has_fact

C = ['Alpha worm', 'Beta worm', 'Gamma worm', 'Delta worm']
def unit(tags, stem, ch=C, ans='A', **k):
    text = ch['ABCDE'.index(ans)] if ch else 'Gout'
    return {'uid': tags[0], 'topic': 1, 'n': len({t.split('-')[0] for t in tags}), 'tags': tags, 'case': '', 'stem': stem, 'qimgs': [],
            'choices': ch, 'ans': ans, 'anstext': text, 'qtype': 'mcq', 'flags': [], 'note': None,
            'star': {'answer': text, 'html': '', 'reason': 'Because the <b>key fact</b> says so.', 'written': True},
            'body': [{'k': 'bul', 'html': 'A <b>plain</b> fact.', 'lvl': 0}], 'takeaway': None, 'also': [], **k}


class Letters(unittest.TestCase):
    def rw(self, t): return TF.rewrite_letters(t, C, 'A')
    def test_medical_terms_stay(self):
        for t in ('It makes toxin A (enterotoxin) and toxin B (cytotoxin), which act on Rho.', 'Influenza A has antigenic shift.',
                  'Vitamin D is fat soluble.', 'Hemophilia A is factor VIII deficiency.', 'Hepatitis A and B are viral.',
                  '<b>Influenza</b> A and B are both seasonal.', 'toxin A (x), B (y) act'):
            self.assertEqual(self.rw(t), t)
    def test_choice_letters_are_named(self):
        self.assertEqual(self.rw('Why not: B (beta) is wrong. C is wrong.'), 'Why not: Beta is wrong. “Gamma worm” is wrong.')
        self.assertEqual(self.rw('B, C and D are wrong.'), 'The other three options are wrong.')
        self.assertEqual(self.rw('It is X, but B is wrong'), 'It is X, but “Beta worm” is wrong')
        self.assertEqual(self.rw('the drug is the A, B (beta worms) is the F'), 'the drug is the A, beta worms is the F')
        self.assertEqual(self.rw('B (beta) and C (gamma) are wrong.'), 'Beta and gamma are wrong.')


class Repeats(unittest.TestCase):
    def test_conflicts_are_not_copies(self):
        for a, b in (('dose is 4 mg/kg', 'dose is 7 mg/kg'), ('is contraindicated', 'is not contraindicated'), ('high renin', 'low renin')):
            self.assertNotEqual(signs(a), signs(b))
        self.assertFalse(has_fact('5 min', 'onset is 15 min')); self.assertFalse(has_fact('contraindicated', 'it is not contraindicated'))
        self.assertTrue(has_fact('5 min', 'onset is 5 min.'))
    def test_why_not_in_brackets(self):
        p = split_why('<b>Why not the others: B (Beta worm)</b> causes itch. <b>C (Gamma worm)</b> makes toxin A (x). <b>D (Delta worm)</b> is rare.', C, 'A')
        self.assertEqual([x['letters'] for x in p], [['B'], ['C'], ['D']])
        self.assertEqual(p[0]['html'], 'causes itch.'); self.assertIn('toxin A (x)', p[1]['html'])


class Site(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.site = self.d + '/site'
        os.makedirs(self.site + '/public/data')
        shutil.copy(REPO + '/public/index.html', self.site + '/public')
        for f in os.listdir(REPO + '/public/data'): shutil.copy(f'{REPO}/public/data/{f}', self.site + '/public/data')
    def tearDown(self): shutil.rmtree(self.d)
    def run_(self, script, *a, ok=True):
        r = subprocess.run([sys.executable, '-B', f'{S}/{script}', *a], capture_output=True, text=True)
        if ok: self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        else: self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stdout + r.stderr
    def load(self, units, fixes=None, num='77', ok=True, count=None, images=None):
        bank = {'format': 'pooled-bank-site/1', 'title': 'PARASITOLOGY', 'subtitle': 'X', 'units': units, 'images': images or {},
                'topics': [{'key': 1, 'num': num, 'num_confirmed': True, 'name': 'Testing', 'count': count or len(units)}]}
        p = lambda f: f'{self.d}/{f}'
        json.dump(bank, open(p('b.json'), 'w')); json.dump(fixes or {}, open(p('fixes.json'), 'w'))
        self.run_('load_bank.py', p('b.json'), p('items.json'), ok=count is None)
        if count: return
        self.run_('plan.py', p('items.json'), self.site, p('plan.json'), '--subject', 'para', '--group', 'Zz Test')
        self.plan = json.loads(open(p('plan.json')).read().replace('"TODO"', '"one, two"')); json.dump(self.plan, open(p('plan.json'), 'w'))
        self.out = self.run_('build_banks.py', p('items.json'), p('plan.json'), self.site, p('banks.json'), '--fixes', p('fixes.json'), ok=ok)
        self.b = json.load(open(p('banks.json')))
        return [r for b in self.b['banks'].values() for r in b]
    def emit(self, ok=True): return self.run_('emit.py', f'{self.d}/plan.json', f'{self.d}/banks.json', self.site, ok=ok)
    def key(self, rows, stem='Which worm?'): return next(r[2][r[3]] for r in rows if r[1] == stem)

    def test_correction_survives_a_new_exam(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'ans': 'C', 'note': 'Reported.'}}); self.emit()
        new = [C[2], C[0], C[1], C[3]]                                  # asked again, with the choices in another order
        rows = self.load([unit(['B28-9', 'B27-1'], 'Which worm?', new, 'B')])
        self.assertEqual(self.key(rows), 'Gamma worm'); self.assertIn('Reported.', rows[0][4])
        self.assertEqual(list(self.b['fixes']), ['B28-9'])
    def test_letter_only_fix_uses_the_site_row(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'ans': 'C'}}); self.emit()
        f = next(f'{self.site}/samplex-fixes/{x}' for x in os.listdir(self.site + '/samplex-fixes')); json.dump({'B27-1': {'ans': 'C'}}, open(f, 'w'))
        self.assertEqual(self.key(self.load([unit(['B28-9', 'B27-1'], 'Which worm?', [C[2], C[0], C[1], C[3]], 'B')])), 'Gamma worm')
    def test_polish_keeps_the_correction(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'ans': 'C'}}); self.emit()
        self.assertEqual(self.key(self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'rx': '<p>polished</p>'}})), 'Gamma worm')
    def test_lost_correction_blocks(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'ans': 'C'}}); self.emit()
        self.load([unit(['X28-9'], 'Which worm?')], ok=False); self.assertIn('B27-1', self.out); self.emit(ok=False)
        self.load([unit(['B28-9', 'B27-1'], 'Which worm?', ['Q', 'R', 'S'])], ok=False)          # corrected answer no longer offered
    def test_choice_fix_follows_its_choice(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'choices': {'D': 'Epsilon worm'}}}); self.emit()
        rows = self.load([unit(['B28-9', 'B27-1'], 'Which worm?', [C[3], C[0], C[1], C[2]], 'C')])      # a new key, so the new row is used
        self.assertEqual(rows[0][2], ['Epsilon worm', *C[:3]]); self.assertEqual(self.key(rows), 'Beta worm')
    def test_row_fix_gets_the_new_footer(self):
        rows = self.load([unit(['B27-1'], 'Which worm?')]); row = json.loads(json.dumps(rows[0])); row[3] = 2
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'row': row}}); self.emit()
        rows = self.load([unit(['B28-9', 'B27-1'], 'Which worm?')])
        self.assertEqual(self.key(rows), 'Gamma worm'); self.assertIn('Asked in 2 sets: B28-9 · B27-1', rows[0][4])
    def test_answer_only_item_asks(self):
        q = unit(['K1-1'], 'Podagra?', [], ''); w = unit(['B27-1'], 'Which worm?')
        self.load([q, w], ok=False); self.assertIn('K1-1: no choices', self.out)
        self.assertEqual(len(self.load([q, w], {'K1-1': {'skip': True}})), 1)
        self.assertEqual(self.key(self.load([q, w], {'K1-1': {'choices': {'A': 'Gout', 'B': 'Lupus'}, 'ans': 'A'}}), 'Podagra?'), 'Gout')
    def test_emit_twice_tags_and_empty_exam(self):
        self.load([unit(['B27-1'], 'Which worm?')]); self.emit(); self.emit()
        h = open(self.site + '/public/index.html').read(); t = self.plan['topics'][0]
        self.assertEqual(h.count(f'  "{t["folder_id"]}":'), 1); self.assertEqual(h.count(f'  "{t["exam_once"]}":'), 1)
        self.assertNotIn(f'  "{t["exam_hy"]}":', h); self.assertIn('["one", "two", "samplex"', h)
        self.load([unit(['B28-9', 'B27-1'], 'Which worm?'), unit(['B28-2'], 'New one?')]); self.emit()      # now it has a repeated question
        h = open(self.site + '/public/index.html').read(); self.assertEqual(h.count(f'  "{t["exam_hy"]}":'), 1)
    def two_fixed(self, f1, f2):
        """two questions, each with its own stored fix, that the next exam shows to be one"""
        self.load([unit(['B27-1'], 'Which worm?'), unit(['B26-4'], 'Name the worm?')], {'B27-1': f1, 'B26-4': f2}); self.emit()
        return lambda fx=None, **k: self.load([unit(['B28-9', 'B27-1', 'B26-4'], 'Which worm is it?')], fx, **k)
    def test_pooled_fixes_that_disagree_block(self):
        again = self.two_fixed({'ans': 'C'}, {'ans': 'B'}); again(ok=False); self.assertIn('disagree on "ans"', self.out)
        self.assertEqual(self.key(again({'B26-4': {'ans': 'D'}}), 'Which worm is it?'), 'Delta worm')       # settled, under an older tag
    def test_pooled_fixes_that_agree_pass(self):
        rows = self.two_fixed({'ans': 'C', 'note': 'First note.'}, {'ans': 'C', 'note': 'Second note.'})()
        self.assertEqual({r[2][r[3]] for r in rows}, {'Gamma worm'}); self.assertIn('Second note.', self.out)      # the one not used is reported
    def test_new_fix_under_an_old_tag_wins(self):
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'ans': 'C', 'note': 'Old.'}}); self.emit()
        q = [unit(['B28-9', 'B27-1'], 'Which worm?')]; self.load(q); self.emit()                   # now stored under B28-9
        rows = self.load(q, {'B27-1': {'ans': 'D', 'note': None}})
        self.assertEqual(self.key(rows), 'Delta worm'); self.assertNotIn('note', self.b['fixes']['B28-9'])
    def test_answer_that_names_letters_blocks_when_choices_move(self):
        ch = [*C[:3], 'Both B and C']
        self.load([unit(['B27-1'], 'Which worm?', ch)], {'B27-1': {'ans': 'D'}}); self.emit()
        self.assertEqual(self.key(self.load([unit(['B28-9', 'B27-1'], 'Which worm?', ch)])), 'Both B and C')
        self.load([unit(['B28-9', 'B27-1'], 'Which worm?', [C[1], C[0], C[2], 'Both B and C'])], ok=False)
    def test_version_pictures_reach_the_site(self):
        png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
        v = {'tag': 'B27-2', 'stem': 'Other?', 'case': '', 'ans': 'B', 'anstext': 'Beta worm', 'same': False, 'warn': False, 'flags': [],
             'nochoices': False, 'qimgs': ['p1', 'p2'], 'star': None, 'bullets': [], 'tables': [], 'diags': []}
        h = self.load([unit(['B28-1', 'B27-2'], 'Which worm?', also=[v])], images={'p1': png, 'p2': png})[0][4]; self.emit()
        src = re.findall(r'<img src="([^"]+)"', h); self.assertEqual(len(set(src)), 2)
        for x in src: self.assertTrue(os.path.exists(f'{self.site}/public/{x}'), x)
    def test_why_not_keeps_the_samplex_words(self):
        def why(ch):
            it = split_why('<b>Why not the others: B (M. beta worm)</b> causes itch. <b>C (Gamma worm)</b> is rare. <b>D (delta)</b> is big.', ch, 'A')
            self.assertEqual(len(it), 3); [p.update(written=False) for p in it]
            u = unit(['B27-1'], 'Which worm?', ch); u['body'].append({'k': 'why', 'raw': '', 'items': it}); return self.load([u])[0][4]
        self.assertIn('<b>M. beta worm</b> causes itch. <b>Gamma worm</b> is rare. <b>Delta</b> is big.', why(C))
        self.assertIn('<b>B (M. beta worm)</b> causes itch. <b>C (Gamma worm)</b> is rare.', why([*C[:3], 'All of the above']))      # letters stay where choices do not shuffle
    def test_paired_why_not_has_no_stray_brackets(self):
        it = split_why('<b>Why not the others: B (beta worm) and C (gamma worm)</b> are rare. <b>D (delta worm)</b> is big.', C, 'A')
        self.assertEqual([x['letters'] for x in it], [['B', 'C'], ['D']]); [p.update(written=False) for p in it]
        u = unit(['B27-1'], 'Which worm?'); u['body'].append({'k': 'why', 'raw': '', 'items': it})
        self.assertIn('<b>Beta worm</b> and <b>Gamma worm</b> are rare.', self.load([u])[0][4])
    def test_topic_7_is_07(self):
        self.load([unit(['B27-1'], 'Which worm?')], num='07'); self.emit(); self.load([unit(['B27-1'], 'Which worm?')], num='7')
        self.assertEqual(self.plan['topics'][0]['status'], 'existing')
    def test_bad_bank_is_refused(self): self.load([unit(['B27-1'], 'Which worm?')], count=5)
    def test_doubtful_versions_keep_their_marks(self):
        v = {'tag': 'B27-2', 'stem': 'Other?', 'case': '', 'ans': 'B', 'anstext': 'Beta worm', 'same': False, 'warn': True, 'flags': ['claude_key'],
             'nochoices': False, 'qimgs': [], 'star': None, 'bullets': [], 'tables': [], 'diags': []}
        h = self.load([unit(['B28-1', 'B27-2'], 'Which worm?', also=[v])])[0][4]
        self.assertIn('⚠ Other?', h); self.assertIn('key written for this bank', h)


if __name__ == '__main__': unittest.main(warnings='ignore')
