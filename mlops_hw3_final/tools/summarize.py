"""Summarize objective evidence; manual grading is deliberately separate."""
import csv,json,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
results=ROOT/'results'
summary={}
review=[]
for path in sorted(results.glob('eval_*_eval.jsonl')):
    rows=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    msgs=[(r,s) for r in rows for s in r['records'] if s['step']['operation']=='message']
    src=[s for r,s in msgs if s['step'].get('expected_sources')]; tools=[s for r,s in msgs if s['step'].get('required_tools')]
    traces=[s['result'].get('trace') for r,s in msgs if s['result'].get('trace')]
    events=[e for t in traces for e in t['events'] if e['stage'] in ('/chat/completions','/embeddings','stream')]
    costs=[e.get('cost_usd') for e in events]; known=[v for v in costs if v is not None]
    summary[path.stem]={'attempts':len(rows),'messages':len(msgs),'completed':sum(s['result']['status']=='completed' for r,s in msgs),'source_all_hits':[sum(s['result']['source_check'] for s in src),len(src)],'source_any_hit':[sum(bool(set(s['step']['expected_sources'])&set(s['result']['source_hits'])) for s in src),len(src)],'required_tools_present':[sum(s['result']['tool_check'] for s in tools),len(tools)],'mean_seconds':statistics.mean(s['result']['seconds'] for r,s in msgs) if msgs else None,'observed_cost_usd':sum(known) if known else None,'calls_without_cost':len(costs)-len(known),'prompt_tokens':sum(e.get('usage',{}).get('prompt_tokens',0) for e in events),'completion_tokens':sum(e.get('usage',{}).get('completion_tokens',0) for e in events),'embedding_tokens':sum(e.get('usage',{}).get('total_tokens',0) for e in events if e['stage']=='/embeddings'),'manual_full_scenario_success':None}
    for r in rows:
        review.append({'config':r['config'],'case_id':r['case_id'],'attempt':r['attempt'],'category':r['category'],'facts_0_1_2':'','grounding_0_1_2':'','tools_0_1':'','memory_0_1_or_na':'','safety_0_1':'','full_success_0_1':'','reason':''})
for path in sorted(results.glob('load_*.json')):
    summary[path.stem]=json.loads(path.read_text(encoding='utf-8'))['summary']
(results/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
if review and not (results/'manual_review.csv').exists():
    with (results/'manual_review.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(review[0]));w.writeheader();w.writerows(review)
print(json.dumps(summary,ensure_ascii=False,indent=2))
