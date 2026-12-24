"""Tests for the samplex scripts: python3 tools/samplex/test_samplex.py   (needs only Python and node)

Loads small made-up banks into a throwaway copy of the site and checks what must never go wrong again: corrections
lost on an update, medical terms rewritten as choice letters, conflicting facts dropped as repeats."""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); S = os.path.join(HERE, 'site')
sys.dont_write_bytecode = True
sys.path[:0] = [S, os.path.join(HERE, 'pool')]
import textfix as TF, house_style as HS
from common import split_why, signs, has_fact, exact_repeat, same_papers, squash, bank_stamp, verify_state
import receipt, corrections, trans_check, site_receipt, second_read

C = ['Alpha worm', 'Beta worm', 'Gamma worm', 'Delta worm']
def unit(tags, stem, ch=C, ans='A', **k):
    text = ch['ABCDE'.index(ans)] if ch else 'Gout'
    return {'uid': tags[0], 'topic': 1, 'n': len({t.split('-')[0] for t in tags}), 'tags': tags, 'case': '', 'stem': stem, 'qimgs': [],
            'choices': ch, 'ans': ans, 'anstext': text, 'qtype': 'mcq', 'flags': [], 'note': None,
            'star': {'answer': text, 'html': '', 'reason': 'Because the <b>key fact</b> says so.', 'written': True},
            'body': [{'k': 'bul', 'html': 'A <b>plain</b> fact.', 'lvl': 0}], 'takeaway': None, 'also': [], **k}


def bank_digest(units): return hashlib.sha256(json.dumps(units, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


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


class Reading(unittest.TestCase):
    """table papers typed in unusual ways (MPPRC)"""
    src = open(os.path.join(HERE, 'pool', 'extract_tables.py')).read(); ns = {'re': re}
    exec(src[src.index('NUMQ = '):src.index('CH = re.compile')] + src[src.index('CH = re.compile'):src.index('def blocks_of')], ns)      # the script runs on import, so only its functions
    def q(self, *lines): return [{'text': re.sub('<.*?>', '', x), 'html': x} for x in lines]
    def test_choice_without_its_period(self):
        self.assertEqual(self.ns['split_q'](self.q('Common x-ray finding?', 'A. Normal', 'B Atelectasis', 'C. Pneumonia'), {})[1], ['Normal', 'Atelectasis', 'Pneumonia'])
        self.assertEqual(self.ns['split_q'](self.q('Which?', 'A. Lymphoma of', 'B cells', 'B. Leukemia', 'C. None'), {})[1], ['Lymphoma of B cells', 'Leukemia', 'None'])
    def test_answer_typed_under_a_bold_question(self):
        lines, ans = self.ns['answer_below'](self.q('<b>Which organ is the most</b>', '<b>frequent site?</b>', 'Liver'))
        self.assertEqual((len(lines), ans), (2, 'Liver')); self.assertEqual(self.ns['answer_below'](self.q('Plain question?'))[1], '')
    def test_instruction_row_keeps_its_question(self):
        rows = lambda gap: [{'page': 1, 'lines': {'num': self.q('6'), 'a': self.q('B'), 'q': [dict(l, top=t) for l, t in zip(self.q('For numbers 6 to 10. Answer A if the', 'statement is TRUE.', 'Directness never matters.'), (0, 10, 20 + gap))]},
                             'full': self.q('For numbers 6 to 10. Answer A if the'), 'tables': [], 'images': []}]
        got = self.ns['parse']({'sec': 'A'}, rows(12))[0]
        self.assertEqual((got['n'], [l['text'] for l in got['q']], got['case']['text']), (6, ['Directness never matters.'], 'For numbers 6 to 10. Answer A if the statement is TRUE.'))
        self.assertEqual(len(self.ns['parse']({'sec': 'A'}, rows(0))[0]['q']), 3)            # not separable: nothing is dropped
    def test_not_is_never_grouped_automatically(self):
        it = lambda s, q: {'set': s, 'ch': C, 'anstext': C[0], 'stem': 'Which statement about the treatment of tuberculosis in adults is ' + q}
        self.assertTrue(exact_repeat(it('1', 'true'), it('2', 'true'))); self.assertFalse(exact_repeat(it('1', 'true'), it('2', 'not true')))
    def test_another_drug_or_virus_is_never_grouped_automatically(self):
        for a, b in (('IgM', 'IgA'), ('Hepatitis A', 'Hepatitis B'), ('Aspirin', 'Ibuprofen'), ('HSV', 'VZV')):
            x, y = ({'set': s, 'ch': C, 'anstext': C[0], 'stem': w + ' is the main topic discussed in the lecture on adult patients'} for s, w in (('1', a), ('2', b)))
            self.assertFalse(exact_repeat(x, y), (a, b))
        x, y = ({'set': s, 'ch': C, 'anstext': C[0], 'stem': w + '-year-old, consulted for fever and cough of two weeks'} for s, w in (('1', 'Rosa, a 45'), ('2', 'Maria, a 60')))
        self.assertTrue(exact_repeat(x, y))


class Safeguards(unittest.TestCase):
    """each check must fail when the thing it guards against happens"""
    foot = lambda self, *t: f'Asked in {len(t)} sets: {" · ".join(t)}</span>'
    def it(self, tag, n, stem=None, ans='A'):
        return {'id': f'{tag}-{n}', 'tag': tag, 'set': tag, 'n': n, 'stem': stem or f'Question {n} about organ{n} and disease{n} in adults?', 'ch': [f'{c} {n}' for c in C],
                'ans': ans, 'anstext': f'{C["ABCD".index(ans)]} {n}', 'blocks': [{'k': 'star', 't': '<b>Alpha</b>'}], 'topic': 1}
    def test_one_paper_in_two_files_is_noticed(self):
        a, b, c = ([self.it(t, n) for n in r] for t, r in (('B28', range(1, 21)), ('S28', range(11, 21)), ('B27', range(18, 40))))
        cfg = {'_tag': {x: x for x in ('B28', 'S28', 'B27')}}
        paper, bad, _ = same_papers(cfg, a + b + c); self.assertEqual(len(bad), 1); self.assertIn('B28 and S28', bad[0])      # B27 shares 3: a real repeat
        paper, bad, copies = same_papers({**cfg, 'same_paper': [['S28', 'B28']]}, a + b + c)
        self.assertEqual((bad, paper['S28'], paper['B27'], len(copies)), ([], 'B28', 'B27', 10))
        self.assertEqual(same_papers({**cfg, 'different_papers': [['B28', 'S28']]}, a + b)[1], [])
    def test_receipt_names_every_lost_question(self):
        items = [self.it('B28', n) for n in (1, 2, 3)]; units = [{'members': [i['id']]} for i in items]; site = {'units': [{'tags': [i['id']]} for i in items]}
        cfg = {'sets': [{'key': 'B28'}]}; log = [{**i, 'pdf': 'x.pdf', 'page': 1, 'fate': 'pooled'} for i in items]
        bad = lambda l=log, i=items, u=units, s=site, c=cfg: ' '.join(receipt.receipt(c, l, i, u, s)[1])
        self.assertEqual(bad(), '')
        self.assertIn('numbers [2]', bad([log[0], log[2]], [items[0], items[2]], [units[0], units[2]], {'units': [site['units'][0], site['units'][2]]}))
        self.assertEqual(bad([log[0], log[2]], [items[0], items[2]], [units[0], units[2]], {'units': [site['units'][0], site['units'][2]]}, {**cfg, 'known_gaps': {'B28': [2]}}), '')
        self.assertIn('LOST, no topic: B28-2', bad([log[0], {**log[1], 'fate': 'no topic'}, log[2]]))
        self.assertIn("B28-2: no answer, but the paper prints 'C'", bad([log[0], {**log[1], 'key': 'C'}, log[2]], [items[0], {**items[1], 'ans': '', 'anstext': ''}, items[2]]))
        self.assertIn('LOST, not in items.json: B28-3', bad(i=items[:2])); self.assertIn('B28-3: in 0 questions of the bank', bad(u=units[:2])); self.assertIn('B28-1: in 0 questions of the site file', bad(s={'units': site['units'][1:]}))
    def test_second_reading_finds_wrong_keys_and_lost_lines(self):
        i = [{**self.it('B28', n), 'a_raw': 'A', 'pages': [1], 'case': None} for n in (1, 2)]
        lines = [l for x in i for l in (x['stem'], *(f'{c}. {t}' for c, t in zip('ABCD', x['ch'])))]
        bad = lambda l=lines, k=('A', 'A'), skip=(): second_read.compare('S', {1: (l, list(k))}, i, skip)
        self.assertEqual(bad(), []); self.assertIn('first differ around question 2 (page 1)', bad(k=('A', 'B'))[0]); self.assertEqual(len(bad(k=('A',))), 1)
        self.assertIn('Epsilon worm', bad(lines + ['E. Epsilon worm'])[0]); self.assertEqual(bad(lines + ['SECTION HEADING'], skip=['^SECTION']), [])
        self.assertEqual(bad(lines + ['Match the worm to its host'], skip=[])[0][:20], 'S p.1: not in any qu')
        fixed = second_read.compare('S', {1: (lines + ['Match the worm to its host'], ['A', 'A'])}, i, (), [{**i[0], 'case': '<b>Match the worm</b> to its host.'}]); self.assertEqual(fixed, [])     # repaired by hand
    def test_unread_pages_and_files_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            for f in ('a.pdf', 'b.pdf', 'trans.pdf'): open(f'{d}/{f}', 'w').close()
            cfg = {'_base': d, 'out_pdf': d + '/out/x.pdf', 'sections': [{'pdf': 'a.pdf', 'pages': [2, 5]}], 'trans': {'1': ['trans.pdf']}}
            bad = receipt.unread(cfg, lambda p: 8); self.assertEqual(len(bad), 2); self.assertIn('[1, 6, 7, 8]', bad[0]); self.assertIn('b.pdf', bad[1])
            self.assertEqual(receipt.unread({**cfg, 'skipped_pages': {'a.pdf': [[1, 1], [6, 8]]}, 'skipped_files': ['b.pdf']}, lambda p: 8), [])
    def test_several_answers_in_one_row(self):
        i = {**self.it('B28', 1), 'ch': ['True', 'False', 'True', 'False']}; row = {**i, 'pdf': 'x', 'page': 1, 'fate': 'pooled', 'key': 'A B'}
        bad = lambda r, its=[i]: receipt.receipt({'sets': [{'key': 'B28'}]}, r, its, [{'members': [x['id']]} for x in its], {'units': [{'tags': [x['id']]} for x in its]})[1]
        self.assertIn('2 answers in this row', bad([row])[0]); self.assertEqual(bad([{**row, 'pair': True}]), [])
        j = {**i, 'id': 'B28-1.2', 'n': 1.2}; self.assertEqual(bad([{**row, 'key': 'A'}, {**row, **j, 'key': 'B'}], [i, j]), [])      # the last question, split
    def test_correction_goes_back_into_the_bank(self):
        i = self.it('B27', 1); row = ['L', i['stem'], [i['ch'][2], *i['ch'][:2], i['ch'][3]], 0, self.foot('B27-1')]      # the site has another order
        done, left, _ = corrections.correct([i], {'B27-1': {'ans': 'A', 'ans_text': 'Gamma worm 1'}}, [row])
        self.assertEqual((i['ans'], i['anstext'], i['printed']['ans'], left), ('C', 'Gamma worm 1', 'A', [])); self.assertIn('key was A', i['corrected']); self.assertIn('own key', i['blocks'][1]['t'])
        self.assertEqual(corrections.correct([i], {'B27-1': {'ans': 'A'}}, [row])[0], [])                # a second time changes nothing
        other = self.it('B27', 1, 'A different question that happens to carry the same tag here?')
        self.assertEqual((len(corrections.correct([other], {'B27-1': {'ans': 'A'}}, [row])[1]), other['ans']), (1, 'A'))
        x = self.it('B27', 1); row = ['L', x['stem'], ['Q', 'R', 'S', 'T'], 0, self.foot('B27-1')]
        self.assertEqual(len(corrections.correct([x], {'B27-1': {'choices': {'B': 'R'}}}, [row])[1]), 1); self.assertEqual(x['ch'], self.it('B27', 1)['ch'])
    def test_trans_verdicts_need_words_that_are_there(self):
        text = {'t.pdf p.2': squash('The most common site is the left atrium.')}; v = {'key': 'LV', 'verdict': 'contradicts', 'where': 't.pdf p.2', 'quote': 'common site is the left atrium', 'says': 'left atrium'}
        bad = lambda **k: len(trans_check.problems([('B1-1', 'LV')], {'B1-1': {**v, **k}}, text)[0])
        self.assertEqual([bad(), bad(quote='common site is the right atrium'), bad(where='t.pdf p.3'), bad(quote=''), bad(verdict=''), bad(key='RA'), bad(says='')], [0, 1, 1, 1, 1, 1, 1])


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
    def stamps(self, units):
        """what receipt.py leaves in a bank that passed every check (a bank without it is refused)"""
        return {'receipt': {'ok': True, 'read': len(units), 'pooled': len(units), 'units': len(units), 'papers': []},
                'checks': {'verify': {'ok': True, 'problems': 0, 'accepted': ''}, 'trans': {'status': 'ok', 'why': '', 'counts': {}}, 'digest': bank_digest(units)}}
    def load(self, units, fixes=None, num='77', ok=True, count=None, images=None):
        bank = {'format': 'pooled-bank-site/1', 'title': 'PARASITOLOGY', 'subtitle': 'X', 'semester': 1, 'units': units, 'images': images or {},
                'topics': [{'key': 1, 'num': num, 'num_confirmed': True, 'name': 'Testing', 'count': count or len(units)}]}
        bank.update(self.stamps(units))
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
    def test_choice_fix_already_in_the_bank(self):
        """corrections.py put it there: the load goes on, and the samplex's own choice stays on record"""
        self.load([unit(['B27-1'], 'Which worm?')], {'B27-1': {'choices': {'D': 'Epsilon worm'}}}); self.emit(); f = self.b['fixes']
        rows = self.load([unit(['B27-1'], 'Which worm?', [*C[:3], 'Epsilon worm'])])
        self.assertEqual(rows[0][2][3], 'Epsilon worm'); self.assertEqual(self.b['fixes'], f); self.assertEqual(f['B27-1']['choices_src'], {'D': 'Delta worm'})
    def test_new_warning_shows_on_a_polished_question(self):
        w = {'kind': 'warn', 'html': '⚠ Your trans disagrees with this key: beta worm.'}
        r = self.load([unit(['B27-1'], 'Which worm?', note=w)], {'B27-1': {'rx': '<p>polished</p>'}})[0][4]
        self.assertEqual(r.count('Your trans disagrees'), 1); self.assertIn('polished', r)
        self.assertEqual(self.load([unit(['B27-1'], 'Which worm?', note=w)], {'B27-1': {'rx': f'<p>{w["html"]}</p>'}})[0][4].count('Your trans disagrees'), 1)
    def test_site_receipt_catches_each_fault(self):
        us = [unit(['B28-9', 'B27-1'], 'Which worm?', note={'kind': 'warn', 'html': '⚠ Check it.'}), unit(['B28-2'], 'New one?')]; self.load(us); self.emit()
        D = json.load(open(self.d + '/b.json')); t = self.plan['topics'][0]; banks = {t['const_hy']: self.b['banks'][t['const_hy']], t['const_once']: self.b['banks'][t['const_once']]}
        bad = lambda b, f={}: ' '.join(site_receipt.compare(D, self.plan, b, f)[0])
        def broken(f): b = json.loads(json.dumps(banks)); f(b[t['const_hy']], b[t['const_once']]); return bad(b)
        self.assertEqual(bad(banks), ''); self.run_('site_receipt.py', self.d + '/b.json', self.d + '/plan.json', self.site)
        self.assertIn('NOT ON THE SITE', broken(lambda h, o: o.clear())); self.assertIn('2 times', broken(lambda h, o: o.append(o[0])))
        self.assertIn('answer on the site “Beta worm”', broken(lambda h, o: o[0].__setitem__(3, 1))); self.assertIn('⚠', broken(lambda h, o: h[0].__setitem__(4, h[0][4].replace('⚠', ''))))
        self.assertIn('Exam 2', broken(lambda h, o: o.append(h.pop()))); self.assertIn('lists', broken(lambda h, o: h[0].__setitem__(4, h[0][4].replace(' · B27-1', ''))))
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
    def test_another_semesters_bank_does_not_mix(self):
        many = lambda w: [unit([f'B27-{i}'], f'Which {w} number {i} is it?') for i in range(12)]
        self.load(many('worm')); self.emit(); self.load(many('worm')[:6] + many('drug')[6:])      # a real update still loads
        with self.assertRaisesRegex(AssertionError, 'STOP'): self.load(many('drug'))
        with self.assertRaisesRegex(AssertionError, 'none of them'): self.load(many('drug'), num='78')           # numbering that carries on
    def test_topic_7_is_07(self):
        self.load([unit(['B27-1'], 'Which worm?')], num='07'); self.emit(); self.load([unit(['B27-1'], 'Which worm?')], num='7')
        self.assertEqual(self.plan['topics'][0]['status'], 'existing')
    def test_text_written_by_claude_is_marked(self):
        w = lambda x, y, own: {'letters': [x], 'html': y, 'echo': '', 'written': own}
        def why(b): u = unit(['B27-1'], 'Which worm?'); u['body'].append({'k': 'why', **b}); return re.sub('<.*?>', '', self.load([u])[0][4])
        self.assertIn('says so. ✎ Claude', why({'raw': '', 'items': [w('B', 'is itchy.', True), w('C', 'is rare.', True)]}))
        w3 = [w('B', 'is itchy.', True), w('C', 'is rare.', True), w('D', 'is big.', True)]
        u = unit(['B27-1'], 'Which worm?', takeaway={'html': 'One <b>worm</b> <b>rule</b>.', 'written': True}); u['body'].append({'k': 'why', 'raw': '', 'items': w3})
        r = self.load([u])[0]; self.assertEqual((r[4].count('✎ Claude'), HS.check(r)), (3, []))
        plain = re.sub(r' <span[^>]*>✎ Claude</span>', '', HS.split(r[4])[0])                  # polished before the marks existed: not "older than the PDF"
        self.load([u], {'B27-1': {'rx': plain, 'rx_src': HS.tokens(plain)}}); self.assertNotIn('polished rationale is older', self.out)
        self.assertIn('Beta worm: Itchy. Gamma worm is rare. ✎ Claude', why({'raw': '', 'items': [w('B', 'itchy.', False), w('C', 'is rare.', True)]}))
        self.assertIn('Not itchy. Gamma worm is rare. ✎ Claude', why({'raw': '<b>Why not the others:</b> Not itchy.', 'items': None, 'written_items': [w('C', 'is rare.', True)]}))
    def test_bad_bank_is_refused(self): self.load([unit(['B27-1'], 'Which worm?')], count=5)
    def test_doubtful_versions_keep_their_marks(self):
        v = {'tag': 'B27-2', 'stem': 'Other?', 'case': '', 'ans': 'B', 'anstext': 'Beta worm', 'same': False, 'warn': True, 'flags': ['claude_key'],
             'nochoices': False, 'qimgs': [], 'star': None, 'bullets': [], 'tables': [], 'diags': []}
        h = self.load([unit(['B28-1', 'B27-2'], 'Which worm?', also=[v])])[0][4]
        self.assertIn('⚠ Other?', h); self.assertIn('key written for this bank', h)


class Semesters(unittest.TestCase):
    """plan.py: the right subject, semester, folder and ids"""
    setUp, tearDown, run_, stamps, emit = Site.setUp, Site.tearDown, Site.run_, Site.stamps, Site.emit
    ANE2 = ('  ane2:{name:"Anesthesiology", icon:"A", color:"#1266d4", desc:"", sem:2},', '  "ane2-samplex":{subject:"ane2",fixed:true,icon:"S",color:"#b45309",cls:"sec-amber",title:"Samplex",\n    desc:"Past-exam samplexes"},')
    def add(self, subject, folder=''):
        p = self.site + '/public/index.html'; h = open(p, encoding='utf-8').read()
        h = h.replace('const SUBJECTS={\n', 'const SUBJECTS={\n' + subject + '\n' * bool(subject)).replace('const CATEGORIES={\n', 'const CATEGORIES={\n' + folder + '\n' * bool(folder))
        open(p, 'w', encoding='utf-8').write(h)
    def plan(self, units=None, *a, title='PARASITOLOGY', sem=1, ok=True, num='77', subtitle='2ND SHIFTING EXAM'):
        """bank → load_bank → plan; the topic is number 77 unless told"""
        units = units or [unit(['B27-1'], 'Which worm?')]; p = lambda f: f'{self.d}/{f}'
        bank = {'format': 'pooled-bank-site/1', 'title': title, 'subtitle': subtitle, 'semester': sem, 'units': units, 'images': {},
                'topics': [{'key': 1, 'num': num, 'num_confirmed': True, 'name': 'Testing', 'count': len(units)}], **self.stamps(units)}
        json.dump(bank, open(p('b.json'), 'w')); self.run_('load_bank.py', p('b.json'), p('items.json'))
        self.out = self.run_('plan.py', p('items.json'), self.site, p('plan.json'), *a, ok=ok)
        if not ok: return self.out
        self.p = json.loads(open(p('plan.json')).read().replace('"TODO"', '"one, two"')); json.dump(self.p, open(p('plan.json'), 'w')); return self.p
    def put(self, *a, **k):
        self.plan(*a, **k); json.dump({}, open(self.d + '/fixes.json', 'w'))
        self.run_('build_banks.py', self.d + '/items.json', self.d + '/plan.json', self.site, self.d + '/banks.json', '--fixes', self.d + '/fixes.json'); self.emit(); return self.p
    def ids(self, p): t = p['topics'][0]; return [p['group']['id'], *(t[k] for k in ('folder_id', 'exam_hy', 'exam_once', 'const_hy', 'const_once'))]
    def registry(self, *banks): return json.loads(subprocess.check_output(['node', S + '/site_registry.js', self.site, '--banks', ','.join(banks)]))

    def test_subject_is_the_title_not_a_word_in_it(self):
        for title, subj in (('Medicine I — Pooled Question Bank', 'med1'), ('Surgery 1 — Pooled Question Bank', 'surg'), ('CLIN EPI II 2nd Shifting Pooled Question Bank', 'epi'),
                            ('PTL-2nd-Shifting-Pooled-Question-Bank', 'patho'), ('MPPRC Pre-Finals', 'mpprc'), ('MICROBIOLOGY', 'micro')):
            self.assertEqual(self.plan(title=title, subtitle='Zz Test')['subject'], subj, title)
        self.assertEqual(self.plan(None, '--source-name', 'SURG1_2nd_Shifting_Pooled_Question_Bank_Pro_Max.pdf', title='', subtitle='Zz Test')['subject'], 'surg')
        for title in ('MEDICINE 2', 'FAMILY MEDICINE', 'ANESTHESIOLOGY 2ND SEM'):
            self.assertIn('med1 · Medicine 1 (1st sem)', self.plan(None, '--source-name', 'MED_I_bank.pdf', title=title, ok=False))
    def test_same_name_in_two_semesters_asks_or_uses_the_banks_semester(self):
        self.add(*self.ANE2); out = self.plan(title='ANES', sem=None, ok=False)
        self.assertIn('ane · Anesthesiology (1st sem)', out); self.assertIn('ane2 · Anesthesiology (2nd sem)', out); self.assertNotIn('para', out)
        self.assertEqual([self.plan(title='ANES', sem=n, subtitle='ANES · ZZ TEST')[k] for n in (1, 2) for k in ('subject', 'semester')], ['ane', 1, 'ane2', 2])
        self.assertEqual(self.p['group']['title'], 'Zz Test'); self.assertIn('Anesthesiology (2nd sem) → Samplex → Zz Test', self.out)
    def test_bank_of_another_semester_stops(self):
        out = self.plan(None, '--subject', 'ane', '--same-exam', sem=2, ok=False)
        self.assertIn('STOP: this bank is 2nd sem, but ane (Anesthesiology) is a 1st sem subject', out); self.assertIn('sem:2}', out); self.assertIn('"ane2-samplex":{subject:"ane2",fixed:true', out)
        self.add(*self.ANE2); self.assertIn('Use --subject ane2', self.plan(None, '--subject', 'ane', sem=2, ok=False)); self.plan(None, '--subject', 'ane2', sem=1, ok=False)
    def test_new_subject_goes_all_the_way(self):
        """with exactly the two entries the message asks for, and no practice folder"""
        out = self.plan(None, '--subject', 'med2', sem=2, ok=False); self.assertIn('name:"Medicine 2"', out)
        self.add(re.search(r'^  med2:.*$', out, re.M)[0]); out = self.plan(title='MEDICINE 2', sem=2, ok=False)
        self.assertIn('Medicine 2 (med2, 2nd sem) has no Samplex folder', out); self.assertNotIn('SUBJECTS', out)
        self.add('', re.search(r'^  "med2-samplex".*\n.*$', out, re.M)[0]); before = open(self.site + '/public/data/med1.js', 'rb').read()
        k = dict(title='MEDICINE 2', sem=2, num='10'); a = self.ids(self.plan(**k)); self.assertEqual(a, self.ids(self.plan(**k))); self.put(**k); self.assertEqual(self.p['data_file'], 'med2.js')
        b = self.plan(**k); self.assertEqual((self.ids(b), b['topics'][0]['status'], b['data_file_new']), (a, 'existing', False)); self.assertEqual(a[1], 'med2-sx10')
        r = self.registry(a[5]); self.assertEqual((len(r['banks'][a[5]]), r['exams'][a[3]]['subject'], r['subjects']['med2']['sem']), (1, 'med2', 2))
        self.assertEqual(open(self.site + '/public/data/med1.js', 'rb').read(), before)
    def test_two_exams_never_share_an_id(self):
        first, second = 'Second Semester 1st Shifting Exam', 'Second Semester 2nd Shifting Exam'; seen = []
        for n, g in enumerate((first, second, 'Second Semester 3rd Shifting Exam')):       # 07 is taken by the Pre-Finals
            seen.append(self.ids(self.put([unit([f'B2{n}-1'], f'Question of exam {n}?')], '--group', g, num='07')))
        self.assertEqual(len({x for i in seen for x in i}), 18); self.assertTrue(all(re.fullmatch('[A-Z0-9_]+', c) for i in seen for c in i[4:]))
        banks = self.registry(*(i[5] for i in seen))['banks']; self.assertEqual([banks[i[5]][0][1] for i in seen], [f'Question of exam {n}?' for n in range(3)])
        self.assertEqual(self.ids(self.plan([unit(['B20-1'], 'Question of exam 0?')], '--group', first, num='07')), seen[0])
    def test_small_group_is_guarded_too(self):
        tf = lambda q, tag='B27-1': unit([tag], q, ['True', 'False'], case='Case 1: a farmer.', anstext='True') | {'ans': 'TRUE'}
        self.put([tf('It is a worm.'), tf('It has a hook.', 'B27-2')], '--group', 'Zz Test')
        self.plan([tf('It is a worm.')], '--group', 'Zz Test')                      # a True/False question with a case is still recognised
        out = self.plan([unit(['B27-1'], 'Which drug?')], '--group', 'Zz Test', ok=False)
        self.assertIn('only 0 of their 2 questions', out); self.assertIn('needs its own entry with sem:2 (e.g. para2)', out)
        self.plan([unit(['B27-1'], 'Which drug?')], '--group', 'Zz Test', '--same-exam')
    def test_exam_without_topic_folders_is_never_updated(self):
        self.assertIn('holds its exam directly', self.plan(None, '--same-exam', title='MPPRC', ok=False))


class Gate(unittest.TestCase):
    """no bank reaches the site unless its checks were run on exactly these questions, or a reason was given"""
    setUp, tearDown, run_, stamps, load, emit = Site.setUp, Site.tearDown, Site.run_, Site.stamps, Site.load, Site.emit
    def bank(self, **k):
        us = [unit(['B28-9', 'B27-1'], 'Which worm?')]
        b = {'format': 'pooled-bank-site/1', 'title': 'P', 'subtitle': 'X', 'units': us, 'images': {}, 'topics': [{'key': 1, 'num': '77', 'num_confirmed': True, 'name': 'Testing', 'count': 1}], **self.stamps(us), **k}
        json.dump(b, open(self.d + '/b.json', 'w')); return b
    def try_load(self, *a, ok=False):
        open(self.d + '/items.json', 'w').write('{"items": "of the last load"}')
        t = self.run_('load_bank.py', self.d + '/b.json', self.d + '/items.json', *a, ok=ok)
        self.assertIn('LOAD OK' if ok else 'LOAD NEEDS ATTENTION', t); self.assertEqual(os.path.exists(self.d + '/items.json'), ok)      # a refused bank leaves nothing
        return t
    def gate(self): return json.load(open(self.d + '/items.json'))['meta']['gate']
    def pool_step(self, script, ok=True):
        r = subprocess.run([sys.executable, '-B', f'{HERE}/pool/{script}', self.d + '/config.json'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0 if ok else 1, r.stdout + r.stderr); return r.stdout + r.stderr
    def test_verify_result_missing_stale_failed_accepted(self):
        rec = {'stamp': 's', 'problems': ['B28-9: badge']}; st = lambda r=rec, stamp='s', ok={}: verify_state(r, stamp, ok)
        self.assertIn('has not been verified', st(None)[1][0]); self.assertIn('verify.py again', st(stamp='t')[1][0]); self.assertEqual(st()[1], ['verify.py: B28-9: badge'])
        self.assertEqual(st(ok={'B28-9: badge': ' '})[0], {'ok': False, 'problems': 1, 'accepted': ''})
        self.assertEqual(st(ok={'B28-9: badge': 'read it'})[:2], ({'ok': True, 'problems': 1, 'accepted': 'read it'}, []))
        self.assertEqual(len(st({**rec, 'problems': ['B28-9: badge', 'new']}, ok={'B28-9: badge': 'read it'})[1]), 1)      # a reason never covers another problem
    def test_trans_result(self):
        us = [{'uid': 'B1-1', 'topic': 1, 'n': 2, 'anstext': 'LV'}, {'uid': 'B1-2', 'topic': 2, 'n': 1, 'anstext': 'RA'}]; cfg = {'trans': {'1': ['t.pdf']}}
        v = {'B1-1': {'key': 'LV', 'verdict': 'supports', 'where': 't.pdf p.1', 'quote': 'it is the left ventricle'}}; text = {'t.pdf p.1': squash('It is the left ventricle.')}
        st = lambda c=cfg, u=us, v=v: trans_check.result(c, u, v, text)[0]
        self.assertEqual(st(), {'status': 'ok', 'why': '', 'counts': {'supports': 1}}); self.assertEqual(st(v={})['status'], 'problems')
        self.assertEqual(st({})['status'], 'not done'); self.assertIn('no "trans"', st({})['why'])
        two = [us[0], {**us[1], 'n': 2}]; self.assertEqual(st(u=two)['status'], 'not done'); self.assertIn('no trans for 2; 1 questions', st(u=two)['why'])
        self.assertIn('judge it again', trans_check.result(cfg, [{**us[0], 'anstext': 'RV'}], v, text)[1][0]); self.assertEqual(st(u=[*us, {**us[0], 'uid': 'B1-3'}])['status'], 'problems')      # key or units changed since
    def test_receipt_stamps_what_load_accepts(self):
        os.makedirs(self.d + '/work'); b = self.bank(); del b['receipt'], b['checks']; path = self.d + '/bank.site.json'; w = lambda n, x: json.dump(x, open(f'{self.d}/work/{n}', 'w'))
        its = [{**Safeguards.it(self, t, n), 'id': f'{t}-{n}'} for t, n in (('B28', 9), ('B27', 1))]
        json.dump({'work_dir': 'work', 'out_pdf': 'bank.pdf', 'sets': [{'key': t, 'tag': t} for t in ('B28', 'B27')], 'known_gaps': {'B28': list(range(1, 9))}}, open(self.d + '/config.json', 'w'))
        w('items.json', its); w('units.json', [{'uid': 'B28-9', 'members': ['B28-9', 'B27-1'], 'n': 2, 'topic': 1}]); w('read_log.json', [{**i, 'pdf': 'x.pdf', 'page': 1, 'fate': 'pooled'} for i in its])
        json.dump(b, open(path, 'w')); open(self.d + '/bank.pdf', 'wb').write(b'build 1'); self.assertIn('has not been verified', self.pool_step('receipt.py', ok=False))
        cfg = {'work_dir': self.d + '/work', 'out_pdf': self.d + '/bank.pdf'}; w('verify.json', {'stamp': bank_stamp(cfg, b), 'problems': []})
        self.assertIn('TRANS CHECK NOT DONE', self.pool_step('receipt.py')); self.pool_step('receipt.py')      # its own stamp does not make verify stale
        shutil.copy(path, self.d + '/b.json'); self.assertIn('TRANS CHECK: NOT DONE', self.try_load(ok=True)); self.assertEqual(self.gate(), {'ok': True, 'why': [], 'unchecked': ''})
        open(self.d + '/bank.pdf', 'wb').write(b'build 2'); self.assertIn('verify.py again', self.pool_step('receipt.py', ok=False))
        shutil.copy(path, self.d + '/b.json'); self.assertIn('its receipt has problems', self.try_load())
    def test_load_refuses_unchecked_banks(self):
        s = self.bank(); self.try_load(ok=True); v, t = s['checks']['verify'], s['checks']['trans']
        self.bank(receipt={**s['receipt'], 'ok': False}); self.assertIn('run receipt.py', self.try_load())
        self.bank(checks={**s['checks'], 'verify': {**v, 'ok': False}}); self.assertIn('run verify.py', self.try_load())
        self.bank(checks={**s['checks'], 'trans': {**t, 'status': 'problems', 'why': '2 to settle'}}); self.assertIn('2 to settle', self.try_load())
        self.bank(units=[unit(['B28-9', 'B27-1'], 'Which worm?', ans='B')]); self.assertIn('changed after the receipt', self.try_load())
        self.bank(receipt=None, checks=None); self.assertIn('no receipt', self.try_load())
        self.assertIn('needs the reason', self.run_('load_bank.py', self.d + '/b.json', self.d + '/items.json', '--unchecked', ' ', ok=False))
        self.assertIn('LOAD OK, UNCHECKED: older bank', self.try_load('--unchecked', 'older bank', ok=True)); g = self.gate(); self.assertEqual((g['ok'], g['unchecked'], len(g['why'])), (False, 'older bank', 1))
        self.bank(receipt=None, topics=[{'key': 1, 'num': '77', 'name': 'T', 'count': 5}]); self.assertIn('holds 1', self.try_load('--unchecked', 'older bank'))
    def test_emit_writes_nothing_without_the_gate(self):
        self.load([unit(['B27-1'], 'Which worm?')]); self.assertTrue(self.b['gate']['ok'])
        site = lambda: {f: open(os.path.join(r, f), 'rb').read() for r, _, fs in os.walk(self.site) for f in fs}
        put = lambda g: json.dump({**{k: v for k, v in self.b.items() if k != 'gate'}, **g}, open(self.d + '/banks.json', 'w')); before = site()
        a = (f'{self.d}/plan.json', f'{self.d}/banks.json', self.site)
        for g, says in (({}, 'parse_bank.py'), ({'gate': None}, 'parse_bank.py'), ({'gate': {'ok': False, 'why': ['run verify.py'], 'unchecked': ''}}, 'run verify.py')):
            put(g); self.assertIn(says, self.emit(ok=False)); self.assertEqual(site(), before)
        self.assertIn('needs the reason', self.run_('emit.py', *a, '--unchecked', '--date', '2026-12-07', ok=False)); self.assertEqual(site(), before)
        self.assertIn('let through: PDF only', self.run_('emit.py', *a, '--unchecked', 'PDF only')); self.assertNotEqual(site(), before)
        put({'gate': {'ok': False, 'why': ['x'], 'unchecked': 'older bank'}}); self.assertIn('let through: older bank', self.emit())


class SameQuestion(unittest.TestCase):
    """a tag alone never decides: tags are reused, and a wrong match puts one question's answer under another"""
    setUp, tearDown, run_, stamps, emit, key = (getattr(Site, x) for x in ('setUp', 'tearDown', 'run_', 'stamps', 'emit', 'key'))
    def load(self, units, *a, **k):
        """with one question that stays, so plan.py sees an update of the same exam"""
        rows = Site.load(self, [*units, unit(['B20-1'], 'Which snail carries the liver fluke?')], *a, **k); return [r for r in rows if 'snail' not in r[1]]
    HIV, FIT = 'Which AIDS-defining illness explains the muscle wasting of the patient?', 'Which drug is given first for a prolonged convulsive seizure?'
    DRUGS = ['Lorazepam', 'Phenytoin', 'Valproate', 'Ketamine']
    def tf(self, tags, stem, ans='TRUE'): return {**unit(tags, stem, ['True', 'False']), 'ans': ans, 'anstext': ans.title()}
    def again(self, q, fixes=None, first=None, stored=None, **k):
        """`first` goes on the site with the fixes `stored`, then the bank holds q"""
        if first: self.load([first], stored); self.emit()
        return self.load([q], fixes, **k)
    def test_wording(self):
        for a, b in (('Drug of choice for focal seizures in adults?', 'Drug of choice for absence seizures in adults?'), ('It is Gram positive (T/F)', 'It is Gram negative (T/F)'),
                     ('A 75-year-old man with stage 4 lung cancer who smoked for 40 years. How is his age classified?', 'A 75-year-old man with stage 4 lung cancer who smoked for 40 years. How is his stage classified?'),
                     ('Drug of choice for status epilepticus?', 'Drug of choice for status epilepticus in a pregnant patient?')):
            self.assertFalse(TF.same_wording(a, b), (a, b))
        for a, b in (('Which gas is CO₂ in the exhaled air?\u200b', 'Which gas is CO2 in the exhalled air?'), ('CASE 2 (for numbers 81–82): It makes a potent exotoxin', 'It makes a potent exotoxin (T/F)')):
            self.assertTrue(TF.same_wording(a, b), (a, b))
    def test_stored_fix_of_another_question_blocks(self):
        q = unit(['S3P1-2'], self.FIT, self.DRUGS)
        rows = self.again(q, first=unit(['S3P1-2'], self.HIV), stored={'S3P1-2': {'rx': '<p>muscle wasting</p>'}}, ok=False)
        self.assertNotIn('muscle wasting', next(r[4] for r in rows if r[1] == self.FIT))
        self.assertIn(self.HIV, self.out); self.assertIn('{"S3P1-2": {"for": "' + self.FIT, self.out); self.emit(ok=False)
        self.assertIn('muscle wasting', self.load([q], {'S3P1-2': {'for': self.FIT}})[0][4])                 # confirmed by hand
        self.assertEqual(self.b['fixes']['S3P1-2']['for'], self.FIT)
    def test_short_question_is_compared_with_its_case(self):
        q = lambda case: unit(['B27-1'], 'What is the most likely diagnosis?', case=case)
        self.again({**q('A farmer passes a long flat worm.'), 'ans': 'B', 'anstext': 'Beta worm'}, first=q('A child wheezes after exercise.'), stored={'B27-1': {'rx': '<p>polished</p>'}}, ok=False); self.assertIn('passes a long flat worm', self.out)
    def test_confirming_one_tag_does_not_confirm_another(self):
        self.load([unit(['B27-1'], self.HIV), unit(['B26-4'], 'Name the vector of malaria in the tropics?', self.DRUGS)], {'B27-1': {'rx': '<p>one</p>'}, 'B26-4': {'note': 'Two.'}}); self.emit()
        self.load([unit(['B28-9', 'B27-1', 'B26-4'], self.FIT, ['P', 'Q', 'R', 'S'])], {'B27-1': {'for': self.FIT}}, ok=False)
        self.assertIn('stored fix B26-4', self.out); self.assertNotIn('stored fix B27-1', self.out)
    def test_stored_fix_without_a_question_on_the_site_blocks(self):
        self.load([unit(['B27-1'], 'Which worm?')]); self.emit()
        os.makedirs(self.site + '/samplex-fixes', exist_ok=True); json.dump({'B28-5': {'rx': '<p>lost</p>'}}, open(f'{self.site}/samplex-fixes/{self.plan["group"]["id"]}.json', 'w'))
        self.load([unit(['B28-5'], self.HIV)], ok=False); self.assertIn('no question on the site has this tag', self.out)
    def test_fix_given_now_changes_only_what_it_names(self):
        q = unit(['B27-1'], self.HIV); self.again(q, first=q)
        f = f'{self.site}/public/data/{self.plan["data_file"]}'; s = open(f, encoding='utf-8').read(); open(f, 'w', encoding='utf-8').write(s.replace(self.HIV, self.HIV.replace('the patient', 'a man with HIV')))
        r = self.load([q], {'B27-1': {'choices': {'D': 'Epsilon worm'}}})[0]; self.assertIn('a man with HIV', r[1]); self.assertEqual(r[2][3], 'Epsilon worm')
    def test_fix_follows_the_version_with_its_tag(self):
        v = {'tag': 'B27-1', 'stem': self.HIV, 'case': '', 'ans': 'B', 'anstext': 'Beta worm', 'same': False, 'warn': False, 'flags': [],
             'nochoices': False, 'qimgs': [], 'star': None, 'bullets': [], 'tables': [], 'diags': []}
        rows = self.again(unit(['B28-9', 'B27-1'], self.FIT, self.DRUGS, also=[v]), first=unit(['B27-1'], self.HIV), stored={'B27-1': {'rx': '<p>polished</p>'}})
        self.assertEqual(len(rows), 1); self.assertIn('polished', rows[0][4])
    def test_reused_tag_does_not_hide_a_new_question(self):
        self.again(self.tf(['B27-1'], 'Zinc is a trace element of the skin.'), first=self.tf(['B27-1'], 'Malaria is spread by mosquitoes.'), ok=False)
        self.assertIn('another question under the tag B27-1', self.out); self.assertIn('Malaria', self.out); self.assertIn('Zinc', self.out)
        rows = self.load([self.tf(['B27-1'], 'Zinc is a trace element of the skin.')], {'B27-1': {'for': 'Zinc is a trace element of the skin.'}}); self.assertEqual(len(rows), 1)      # confirmed by hand
    def test_answer_changes_are_listed(self):
        ch = ['1 > 2', '1 < 2', '1 = 2']; rows = self.again(unit(['B27-1'], 'Compare the two worms', ch, 'B'), first=unit(['B27-1'], 'Compare the two worms', ch))
        self.assertEqual(self.key(rows, 'Compare the two worms'), '1 < 2'); self.assertIn('ANSWER CHANGES (1)', self.out); self.assertIn('1 > 2 -> 1 < 2', self.out)
    def test_fix_given_now_reaches_a_kept_row(self):
        rows = self.again(unit(['B27-1'], self.HIV), {'B27-1': {'stem': [['the patient', 'a man with HIV']], 'choices': {'D': 'Epsilon worm'}}}, first=unit(['B27-1'], self.HIV))
        self.assertIn('a man with HIV', rows[0][1]); self.assertEqual(rows[0][2][3], 'Epsilon worm'); self.assertIn('progress resets', self.out)
    def test_later_site_edits_and_old_rationales_are_flagged(self):
        q = unit(['B27-1'], 'Which worm?'); self.again(q, first=q, stored={'B27-1': {'rx': '<p class="rx-star">★ <b>Alpha worm</b> — it <b>bites</b>.</p>'}})
        self.assertNotIn('edited on the site', self.out); self.assertNotIn('★ line names', self.out)
        f = f'{self.site}/public/data/{self.plan["data_file"]}'; s = open(f, encoding='utf-8').read(); open(f, 'w', encoding='utf-8').write(s.replace('it <b>bites</b>', 'it <b>stings</b>'))
        self.load([{**q, 'ans': 'B', 'anstext': 'Beta worm'}]); self.assertIn('edited on the site', self.out); self.assertIn('★ line names “Alpha worm”', self.out)
    def test_whole_question_and_version_fixes(self):
        v = {'tag': 'B27-2', 'stem': 'Other junk?', 'case': '', 'ans': 'B', 'anstext': 'Beta worm', 'same': False, 'warn': False, 'flags': [],
             'nochoices': False, 'qimgs': [], 'star': None, 'bullets': [], 'tables': [], 'diags': []}
        u = [unit(['B28-1', 'B27-2'], 'Which?', also=[v], case='A man has a worm.'), unit(['B28-2'], 'Which one?', case='A dog has a worm.')]
        rows = self.load(u, {'B28-1': {'q_full': 'A man has a worm. Which worm is it?', 'also_q': [['Other junk?', 'Other?']]}, 'B28-2': {'q_only': 'Which worm does it have?'}})
        self.assertEqual({r[1] for r in rows}, {'A man has a worm. Which worm is it?', 'A dog has a worm. Which worm does it have?'}); self.assertIn('Other?', rows[0][4]); self.assertNotIn('junk', rows[0][4])
    def test_question_without_its_picture_or_case_blocks(self):
        for q in ('In the Shift 03 samplex case, what did he have?', 'The auscultogram is as shown. Which is true?', 'Same case: Where does it live?', 'MATCHING TYPE: Match each drug with its mechanism.', 'Which of these will improve his survival?'):
            self.assertTrue(TF.missing_context(q, C, False), q)
        for q in ('Chest x-ray showed a mass in the right lung. What is it?', 'Which diagnosis best fits this clinical picture?', 'Investigators match cases and controls on age. What remains?', 'Same giardiasis case: Where does the parasite excyst?', 'MATCHING TYPE: Match each drug with its mechanism. It blocks sodium channels.'):
            self.assertEqual(TF.missing_context(q, C, False), '', q)
        self.assertEqual(TF.missing_context('The tracing is shown below.', C, True), '')
        q = unit(['B27-1'], 'The tracing is shown below. Which worm?'); self.load([q], ok=False); self.assertIn('students cannot answer', self.out)
        self.load([q], {'B27-1': {'shown_ok': ''}}, ok=False); self.load([q], {'B27-1': {'shown_ok': 'the choices describe it'}}); self.emit()
        f = next(f'{self.site}/samplex-fixes/{x}' for x in os.listdir(self.site + '/samplex-fixes')); os.remove(f)
        self.load([unit(['B28-2'], 'New one?')], num='77'); self.assertIn('B27-1 (kept from the site', self.out)          # an old row never holds up an update
    def test_letters_and_signs_that_change_the_meaning(self):
        for a, b in (('IFN-α', 'IFN-γ'), ('10³', '10⁵'), ('> 0.20 s', '< 0.20 s'), ('-5 mmHg', '5 mmHg'), ('Na ↑', 'Na ↓'), ('HBsAg +', 'HBsAg -'), ('PR < 1 and x > 3', 'PR > 1 and x > 3'),
                     ('2.5 mg', '25 mg'), ('2-4 hours', '24 hours'), ('1:10', '110'), ('½', '12'), ('1/2', '12')): self.assertNotEqual(TF.bare(a), TF.bare(b), (a, b))
        for a, b in (('CO₂', 'CO2'), ('IFN-α', 'IFN alpha'), ('<b>Ménière</b>', 'Meniere'), ('follow-up', 'follow up'), ('1–2 days', '1 - 2 days'), ('1,000 mL.', '1000 mL'), ('½', '1/2')): self.assertEqual(TF.bare(a), TF.bare(b))
        self.assertFalse(TF.same_wording('Which drug selectively blocks α1 receptors in adults?', 'Which drug selectively blocks β1 receptors in adults?')); self.assertTrue(TF.same_wording('Which gas is α-toxin like in adults?', 'Which gas is alpha-toxin like in adults?'))
        q, ch = 'Which cytokine activates macrophages in tuberculosis?', ['IFN-α', 'IFN-γ', 'IL-2', 'TNF']
        rows = self.again(unit(['B27-1'], q, ch, 'B'), first=unit(['B27-1'], q, ch)); self.assertEqual(self.key(rows, q), 'IFN-γ'); self.assertIn('ANSWER CHANGES (1)', self.out)
        q, ch = 'What is the starting dose of the drug in adults?', ['2.5 mg', '25 mg', '2-4 mg', '24 mg']
        rows = self.again(unit(['B27-3'], q, ch, 'B'), first=unit(['B27-3'], q, ch)); self.assertEqual(self.key(rows, q), '25 mg'); self.assertIn('ANSWER CHANGES (1)', self.out)
        self.again(self.tf(['B27-2'], 'A PR interval < 0.20 s is abnormal.', 'FALSE'), first=self.tf(['B27-2'], 'A PR interval > 0.20 s is abnormal.'), ok=False); self.assertIn('another question under the tag', self.out)
    def test_same_words_with_other_choices_are_two_questions(self):
        q = 'Which of the following is true?'; rows = self.again(unit(['B28-7'], q, ['Q1', 'Q2', 'Q3', 'All of the above'], 'D'), first=unit(['B27-1'], q, ['P1', 'P2', 'P3', 'All of the above'], 'D'))
        self.assertEqual(sorted(r[2][0] for r in rows), ['P1', 'Q1'])
        self.assertEqual(len(self.again(unit(['B29-7'], self.FIT, [*self.DRUGS[:3], 'Propofol']), first=unit(['B26-1'], self.FIT, self.DRUGS))), 2)      # P1, and one row for this pair (Q1 was never written)
    def test_left_out_question_that_now_has_choices_blocks(self):
        q = 'Podagra is seen in which disease?'; self.load([unit(['K1-1'], q, [], '')], {'K1-1': {'skip': True}}); self.emit(); u = unit(['B28-3', 'K1-1'], q, self.DRUGS)
        self.load([u], ok=False); self.assertIn('when it had no choices', self.out)
        self.assertEqual(len(self.load([u], {'K1-1': {'skip': None}})), 1); self.assertEqual(self.load([u], {'K1-1': {'skip': True}}), []); self.emit(); self.assertEqual(self.load([u]), [])
    def test_new_fixes_are_added_to_the_stored_ones(self):
        q = unit(['B27-1'], self.HIV); r = self.again(q, {'B27-1': {'choices': {'A': 'Omega worm'}, 'stem': [['muscle wasting', 'weight loss']]}}, first=q, stored={'B27-1': {'choices': {'D': 'Epsilon worm'}, 'stem': [['AIDS-defining', 'HIV-related']]}})[0]
        self.assertEqual((r[2][0], r[2][3]), ('Omega worm', 'Epsilon worm')); self.assertIn('HIV-related illness explains the weight loss', r[1])
        r[3] = 1; self.load([q], {'B27-1': {'row': r}}); self.emit(); self.load([q], {'B27-1': {'ans': 'C'}}, ok=False); self.assertIn('a whole corrected "row" is stored', self.out)
        w = unit(['B27-2'], self.FIT, self.DRUGS); self.again(w, {'B27-2': {'stem': [['first', 'now']]}}, first=w, stored={'B27-2': {'q_full': 'A child convulses. Which drug is given first?'}}, ok=False); self.assertIn('stored as "q_full"', self.out)
    def test_a_stopped_step_leaves_nothing_for_the_next(self):
        self.load([unit(['B27-1'], self.HIV)]); D = json.load(open(self.d + '/items.json')); D['meta']['semester'] = 2; json.dump(D, open(self.d + '/items.json', 'w')); p = self.d + '/plan.json'
        self.run_('plan.py', self.d + '/items.json', self.site, p, '--subject', 'para', ok=False); self.assertFalse(os.path.exists(p)); self.assertTrue(os.path.exists(p + '.old'))
        self.run_('build_banks.py', self.d + '/items.json', p, self.site, self.d + '/banks.json', ok=False); self.assertFalse(os.path.exists(self.d + '/banks.json'))
        D['meta']['semester'] = None; json.dump(D, open(self.d + '/items.json', 'w')); a = (self.d + '/items.json', self.site, p, '--subject', 'para', '--group', 'Zz Test')
        self.assertIn('does not say its semester', self.run_('plan.py', *a, ok=False)); self.run_('plan.py', *a, '--semester', '1')
    def test_two_plans_made_before_loading_do_not_overwrite(self):
        self.load([unit(['B27-1'], self.HIV)]); old = {f: open(f'{self.d}/{f}').read() for f in ('plan.json', 'banks.json')}
        q = {**self.b, 'banks': {k: [json.loads(json.dumps(r).replace('B27-1', 'B29-1').replace('B20-1', 'B29-2')) for r in v] for k, v in self.b['banks'].items()}}; self.emit(); self.emit()
        json.dump(q, open(self.d + '/banks.json', 'w')); self.assertIn('run plan.py again', self.emit(ok=False))
    def test_question_with_its_own_case_or_data_is_only_flagged(self):
        case = 'A 45-year-old man has fever, a new murmur and splinter hemorrhages. '
        for q, ch in ((case + 'What is the most likely diagnosis in the above case?', C), (case + 'Two weeks later the same patient returns. What is the cause?', C), ('Match Column A with Column B: Loiasis', C),
                      ('Sensitivity is 90% and specificity is 80%. Based on the information given, what is the likelihood ratio?', C), ('Two different opioids may be used in the same patient. (T/F)', ['True', 'False'])):
            self.assertEqual((bool(TF.context_gap(q, ch, False)[0]), TF.missing_context(q, ch, False)), (True, ''), q)
        for q in ('What is the diagnosis in the above case?', case + 'BP is 120/80, HR 88. The ECG is shown below. What is the rhythm?'): self.assertTrue(TF.missing_context(q, C, False), q)
    def test_star_line_with_a_reason_is_kept(self):
        star = lambda h: [{'k': 'star', 'h': '★ ' + h}]
        self.assertTrue(TF.only_repeats_answer(star('<b>Beta worm.</b>'), 'Beta worm')); self.assertFalse(TF.only_repeats_answer(star('<b>Beta worm</b> — its eggs survive for years in soil'), 'Beta worm'))
    def test_gate_is_passed_on(self):
        self.load([unit(['B27-1'], 'Which worm?')]); f = self.d + '/items.json'; D = json.load(open(f)); gate = {'ok': False, 'why': ['no receipt'], 'unchecked': 'trial'}
        D['meta']['gate'] = gate; json.dump(D, open(f, 'w')); self.run_('build_banks.py', f, self.d + '/plan.json', self.site, self.d + '/banks.json')
        self.assertEqual(json.load(open(self.d + '/banks.json'))['gate'], gate)
    def test_receipt_compares_the_question(self):
        self.load([unit(['B27-1'], self.HIV)], {'B27-1': {'stem': [['the patient', 'a man']]}}); self.emit()
        f = self.d + '/b.json'; D = json.load(open(f)); a = (f, self.d + '/plan.json', self.site); self.run_('site_receipt.py', *a)
        json.dump({**D, 'units': [{**D['units'][0], 'stem': self.FIT, 'choices': [C[0], 'Q', 'R', 'S']}]}, open(f, 'w')); self.assertIn('ANOTHER QUESTION', self.run_('site_receipt.py', *a, ok=False))
        json.dump({k: v for k, v in D.items() if k not in ('receipt', 'checks')}, open(f, 'w')); self.assertIn('NOT CHECKED', self.run_('site_receipt.py', *a, ok=False))
        self.assertIn('read by hand', self.run_('site_receipt.py', *a, '--unchecked', 'read by hand'))


if __name__ == '__main__': unittest.main(warnings='ignore')
