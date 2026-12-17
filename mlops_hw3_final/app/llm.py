import os, time, asyncio, json
import httpx

BASE='https://api.openai.com/v1'
def headers(): return {'Authorization':'Bearer '+os.getenv('OPENAI_API_KEY','')}
def model(): return os.getenv('OPENAI_MODEL','gpt-5.4-mini')

def cost(usage, embedding=False):
    try:
        if embedding: return usage.get('total_tokens',0)*float(os.environ['EMBED_PRICE'])/1e6
        return (usage.get('prompt_tokens',0)*float(os.environ['INPUT_PRICE'])+usage.get('completion_tokens',0)*float(os.environ['OUTPUT_PRICE']))/1e6
    except (ValueError, KeyError): return None

async def post(path, body, cfg, log):
    for attempt in range(cfg['retries']+1):
        t=time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=cfg['timeout']) as client:
                r=await client.post(BASE+path,headers=headers(),json=body); r.raise_for_status(); result=r.json()
            usage=result.get('usage',{})
            log.append({'stage':path,'model':body['model'],'seconds':time.monotonic()-t,'attempt':attempt,'usage':usage,'cost_usd':cost(usage,path=='/embeddings'),'status':'ok'})
            return result
        except (httpx.HTTPError, asyncio.TimeoutError) as e:
            status=e.response.status_code if isinstance(e,httpx.HTTPStatusError) else None
            log.append({'stage':path,'seconds':time.monotonic()-t,'attempt':attempt,'status':status or 'timeout/network'})
            if attempt==cfg['retries'] or (status and status!=429 and status<500): raise
            await asyncio.sleep(.5)

async def embed(texts,cfg,log):
    data=await post('/embeddings',{'model':'text-embedding-3-small','input':texts},cfg,log)
    return [x['embedding'] for x in sorted(data['data'],key=lambda x:x['index'])]

async def plan(messages,tools,cfg,log):
    data=await post('/chat/completions',{'model':model(),'messages':messages,'tools':tools,'temperature':cfg['temperature'],'max_completion_tokens':cfg['max_output_tokens']},cfg,log)
    return data['choices'][0]['message']

async def stream(messages,cfg,log):
    t=time.monotonic(); first=None; usage={}; status='error'
    try:
        async with httpx.AsyncClient(timeout=cfg['timeout']) as client:
            async with client.stream('POST',BASE+'/chat/completions',headers=headers(),json={'model':model(),'messages':messages,'temperature':cfg['temperature'],'max_completion_tokens':cfg['max_output_tokens'],'stream':True,'stream_options':{'include_usage':True}}) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith('data: '): continue
                    if line[6:]=='[DONE]': status='ok'; break
                    obj=json.loads(line[6:]); usage=obj.get('usage') or usage
                    for choice in obj.get('choices',[]):
                        text=choice.get('delta',{}).get('content')
                        if text:
                            if first is None: first=time.monotonic()-t
                            yield text
        if status!='ok': raise RuntimeError('Incomplete provider stream')
    finally:
        log.append({'stage':'stream','model':model(),'seconds':time.monotonic()-t,'first_text':first,'usage':usage,'cost_usd':cost(usage),'status':status})
