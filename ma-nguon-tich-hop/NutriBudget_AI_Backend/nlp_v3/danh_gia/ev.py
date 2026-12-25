"""Đo NLP: python ev.py <thư mục NLP> [dev|test] [-v]"""
import csv,sys,importlib.util
from pathlib import Path
d=Path(sys.argv[1]).resolve();sp=sys.argv[2] if len(sys.argv)>2 else 'test'
s=importlib.util.spec_from_file_location('p',d/'nlp_pipeline.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
R=[r for r in csv.DictReader(open(Path(__file__).with_name('sentences.csv'),encoding='utf-8'),delimiter='|') if r['split']==sp]
c=dict(intent=0,food=0,meal=0,budget=0,all=0)
for r in R:
    o=m.nlp_pipeline(r['text']);it='other' if 'negated_request' in o['clarification_reasons'] else o['intent']
    g=dict(intent=it,food=o['food_name'] or '',meal=o['meal'] or '',budget=str(o['budget'] or ''))
    ok={k:g[k]==(r[k] or '').strip() for k in g}
    for k in ok:c[k]+=ok[k]
    c['all']+=all(ok.values())
    if '-v' in sys.argv and not all(ok.values()):print(r['text'],{k:(r[k],g[k]) for k in ok if not ok[k]})
print(d.name,sp,len(R),c)
