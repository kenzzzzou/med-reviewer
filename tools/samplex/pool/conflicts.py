"""List every unit whose members' answers differ in wording or meaning — wider than units.py's
AUTO-CONFLICT, which only catches members with identical choice lists.

    python3 conflicts.py config.json > work/conflicts.txt

For each listed unit, decide which kind it is (genuine key disagreement / different choices on offer /
changed guideline / just reworded) and write notes.json accordingly. Members with no choices and
members whose key was written for the bank are marked.
Rule-type units (True/False, quantitative comparison, variation) are listed last: their keys usually
differ only because each version has its own table or asks "time" instead of "rapidity" — check that
the rule is the same, then write one plain note for the unit rather than a ⚠.
"""
import re
from difflib import SequenceMatcher
from common import load_config, wpath, load_json, qtype
cfg = load_config()
I = {i['id']: i for i in load_json(wpath(cfg, 'items.json'))}
def n(s): return re.sub(r'\W+', ' ', s.lower()).strip()
k = 0
U = load_json(wpath(cfg, 'units.json'))
RULE = ('tf', 'qc', 'var')
U = sorted(U, key=lambda u: qtype(I[u['uid']]) in RULE)
shown_rule = False
for u in U:
    if u['n'] < 2: continue
    base = n(I[u['uid']]['anstext'])
    def same(a): a = n(a); return a == base or a in base or base in a or SequenceMatcher(None, a, base).ratio() > 0.7
    if all(same(I[m]['anstext']) for m in u['members']): continue
    k += 1
    if qtype(I[u['uid']]) in RULE and not shown_rule:
        print('\n######## rule-type units (T/F, comparison, variation): keys depend on each version\'s table or wording\n'); shown_rule = True
    own = len({I[m].get('case', '') for m in u['members']}) > 1
    print(f"## {u['uid']} (×{u['n']}) {I[u['uid']]['stem'][:110]}{'  [versions have their own table/instruction]' if own else ''}")
    for m in u['members']:
        i = I[m]; tag = ' [no choices]' if not i['ch'] else ''
        tag += ' [key written for bank]' if 'claude_key' in i.get('flags', []) else ''
        print(f"   {m:10} {i['ans'] or '-'} | {i['anstext'][:70]}{tag} | choices: {' / '.join(c[:26] for c in i['ch'])}")
print(f'\n{k} units to judge')
