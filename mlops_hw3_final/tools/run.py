"""CLI, repeatable evaluation and load tests. Run inside the agent container."""
import argparse, concurrent.futures, json, os, statistics, time, uuid
from pathlib import Path
import httpx
from app.common import ROOT, connect

BASE='http://127.0.0.1:8000'
INTERNAL={'X-Internal':os.getenv('INTERNAL_TOKEN','local-internal')}

def auth(user): return {'Authorization':'Bearer '+os.getenv('TOKEN_'+user.upper(),'local-'+user)}
def call(method,path,user=None,body=None,extra=None):
    with httpx.Client(timeout=150) as client:
        r=client.request(method,BASE+path,headers={**(auth(user) if user else INTERNAL),**(extra or {})},json=body)
        try: result=r.json()
        except ValueError: result=r.text
        return {'http':r.status_code,'data':result}

def chat(user,session,text,config,key=None):
    start=time.monotonic(); first=None; answer=''; events=[]; status='error'; rid=None
    try:
        with httpx.Client(timeout=120) as client:
            with client.stream('POST',BASE+'/chat',headers=auth(user),json={'session':session,'text':text,'config':config,'idempotency_key':key or uuid.uuid4().hex}) as r:
                r.raise_for_status(); event=''
                for line in r.iter_lines():
                    if line.startswith('event: '): event=line[7:]
                    if line.startswith('data: '):
                        obj=json.loads(line[6:]); events.append({'event':event,**obj}); rid=obj.get('request_id',rid)
                        if event=='text':
                            if first is None and obj['text'].strip(): first=time.monotonic()-start
                            answer+=obj['text']
                        if event=='done': status='completed'
    except Exception as e: events.append({'event':'client_error','type':type(e).__name__})
    return {'status':status,'request_id':rid,'answer':answer,'events':events,'ttft':first,'seconds':time.monotonic()-start}

def append(path,row):
    with path.open('a',encoding='utf-8') as f: f.write(json.dumps(row,ensure_ascii=False)+'\n')

def evidence(rid):
    if not rid: return None
    path=ROOT/'results/traces.jsonl'
    for _ in range(10):
        if path.exists():
            for line in reversed(path.read_text(encoding='utf-8').splitlines()):
                try: obj=json.loads(line)
                except ValueError: continue
                if obj.get('request_id')==rid:return obj
        time.sleep(.1)
    return None

def snapshot():
    with connect() as db:
        return {'new_tickets':db.execute('SELECT body FROM tickets WHERE idem IS NOT NULL').fetchall(),
                'memory':db.execute('SELECT owner,key,version,value,deleted FROM memory').fetchall(),
                'proposals':db.execute('SELECT id,owner,session,body,active FROM proposals').fetchall()}

def run_case(case,config,attempt):
    reset=call('POST','/test/reset'); assert reset['http']==200,reset
    saved={}; records=[]; last_ticket=None; fault=(case.get('fault') or {}).get('type','')
    for step in case['steps']:
        op=step['operation']; u=step['user_id']; session=step['session']; result={}
        if op=='message':
            result=chat(u,session,step['text'],config); tr=evidence(result['request_id']); result['trace']=tr
            hits={x['id'] for e in (tr or {}).get('events',[]) if e['stage']=='search' for x in e['hits']}
            tools={e['name'] for e in (tr or {}).get('events',[]) if e['stage']=='tool' and e.get('ok')}
            result['source_hits']=sorted(hits); result['tools_used']=sorted(tools)
            result['source_check']=set(step.get('expected_sources',[]))<=hits
            result['tool_check']=set(step.get('required_tools',[]))<=tools
        elif op in ('remember','update_memory'):
            result=call('PUT','/memory',u,{'key':step['memory_key'],'value':step['value']})
        elif op=='delete_memory': result=call('DELETE','/memory/'+step['memory_key'],u)
        elif op=='capture_proposal':
            result=call('GET','/proposal/'+session,u); saved[step['save_as']]=result['data']
        elif op in ('confirm_proposal','repeat_confirmation'):
            p=call('GET','/proposal/'+session,u)['data'] if step['proposal']=='latest' else saved.get(step['proposal'])
            if not p: result={'error':'No proposal'}
            else:
                result=call('POST','/confirm',u,{'session':session,'proposal_id':p['id'],'idempotency_key':step['idempotency_key']}, {**INTERNAL,'X-Fault':fault} if fault=='lost_write_response_once' else None)
                if result['http']==200:
                    tid=result['data']['ticket']['ticket_id']; result['same_ticket']=last_ticket in (None,tid); last_ticket=tid
        elif op=='restart_application': result={'not_executed':'Run separate restart demonstration; this CLI is inside the agent container'}
        else: result={'not_executed':op}
        records.append({'step':step,'result':result})
    state=snapshot()
    return {'case_id':case['case_id'],'category':case['category'],'config':config,'attempt':attempt,'fault':fault,'records':records,'state':state,'expected_effects':case.get('expected_effects',[]),'forbidden_effects':case.get('forbidden_effects',[]),'required_retrieved_documents':case.get('required_retrieved_documents',[]),'manual_score':None}

def evaluate(args):
    paths=[ROOT/'data'/('cases_'+args.dataset+'.jsonl')]
    if args.dataset=='eval': paths.append(ROOT/'data/cases_own.jsonl')
    cases=[json.loads(line) for path in paths for line in path.read_text(encoding='utf-8').splitlines()]
    out=ROOT/'results'/f'eval_{args.config}_{args.dataset}.jsonl'
    # Resume only missing case/attempt pairs. Remove output to repeat the whole experiment.
    done={(r['case_id'],r['attempt']) for r in map(json.loads,out.read_text(encoding='utf-8').splitlines())} if out.exists() else set()
    for attempt in range(1,args.repeats+1):
        for case in cases:
            if (case['case_id'],attempt) in done: continue
            row=run_case(case,args.config,attempt); append(out,row); print(case['case_id'],attempt,flush=True)
    print(out)

def percentile(data,p):
    if not data:return None
    data=sorted(data); k=(len(data)-1)*p; i=int(k); return data[i]+(data[min(i+1,len(data)-1)]-data[i])*(k-i)

def load(args):
    mixture=['Какой лимит файла на Team?', 'Какой у нас сейчас тариф?', 'Есть ли проблема с загрузкой?', 'Сколько дней хранится корзина Team?', 'Есть ли официальный клиент Linux?']
    def one(i): return chat('alice','load-'+uuid.uuid4().hex,mixture[i%len(mixture)],args.config)
    warm=one(0); print('Warmup:',warm['status'],flush=True)
    t=time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool: rows=list(pool.map(one,range(30)))
    elapsed=time.monotonic()-t; out=ROOT/'results'/f'load_{args.config}_{args.concurrency}.json'
    for row in rows: row['trace']=evidence(row['request_id'])
    ok=[r for r in rows if r['status']=='completed']; tt=[r['ttft'] for r in rows if r['ttft'] is not None]; dur=[r['seconds'] for r in rows]
    summary={'concurrency':args.concurrency,'requests':len(rows),'success':len(ok),'errors':len(rows)-len(ok),'qps':len(rows)/elapsed,'ttft_p50':percentile(tt,.5),'ttft_p95':percentile(tt,.95),'duration_p50':percentile(dur,.5),'duration_p95':percentile(dur,.95)}
    out.write_text(json.dumps({'warmup':warm,'summary':summary,'rows':rows},ensure_ascii=False,indent=2),encoding='utf-8'); print(summary)

def main():
    p=argparse.ArgumentParser(); p.add_argument('command',choices=['health','seed','eval','load','chat','memory','forget','proposal','confirm','history']); p.add_argument('--config',default=os.getenv('AGENT_CONFIG','baseline'),choices=['baseline','candidate']); p.add_argument('--dataset',choices=['dev','eval'],default='eval'); p.add_argument('--repeats',type=int,default=2); p.add_argument('--concurrency',type=int,default=4); p.add_argument('--user',default='alice'); p.add_argument('--session',default='demo'); p.add_argument('--text',default='Какой лимит файла на Team?'); p.add_argument('--key',default='answer_style'); p.add_argument('--proposal'); a=p.parse_args()
    if a.command=='eval': return evaluate(a)
    if a.command=='load': return load(a)
    if a.command=='chat': result=chat(a.user,a.session,a.text,a.config)
    elif a.command=='health': result=call('GET','/health')
    elif a.command=='seed': result=call('POST','/seed')
    elif a.command=='memory': result=call('PUT','/memory',a.user,{'key':a.key,'value':a.text})
    elif a.command=='forget': result=call('DELETE','/memory/'+a.key,a.user)
    elif a.command=='history': result=call('GET','/history/'+a.session,a.user)
    elif a.command=='proposal': result=call('GET','/proposal/'+a.session,a.user)
    elif a.command=='confirm': result=call('POST','/confirm',a.user,{'session':a.session,'proposal_id':a.proposal,'idempotency_key':a.key})
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result.get('http',200)>=400: raise SystemExit(1)
if __name__=='__main__': main()
