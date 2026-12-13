"""Every item of one topic on one line, ORDERED BY SIMILARITY so repeats sit next to each other.
Use this instead of reading topic_NN.txt in id order once a topic has more than ~80 items.

    python3 topic_view.py config.json 5 > work/view05.txt

"----" separates neighbours that are not similar. Repeats are usually adjacent; still read
every line, because a reworded repeat can land a few lines away.
"""
import sys
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from scipy.cluster.hierarchy import linkage, leaves_list
from common import load_config, wpath, load_json
cfg = load_config()
t = int(sys.argv[2])
I = [i for i in load_json(wpath(cfg, 'items.json')) if i['topic'] == t]
X = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english').fit_transform([i['stem'] + ' ' + i['anstext'] for i in I]).toarray()
order = leaves_list(linkage(X, 'average', metric='cosine')) if len(I) > 2 else range(len(I))
S = cosine_similarity(X); prev = None
for k in order:
    i = I[k]
    sep = '' if prev is None or S[prev, k] > 0.25 else '----\n'
    print(f"{sep}{i['id']}: {i['stem'][:170]} => {i['ans'] + '. ' if i['ans'] else ''}{i['anstext'][:60]}")
    prev = k
