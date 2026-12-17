import asyncio
import httpx
import pytest
from app import llm
from app.common import config

def test_retry_429_and_503(monkeypatch):
    real=httpx.AsyncClient
    for code in (429,503):
        calls=[]
        def handler(req):
            calls.append(req)
            if len(calls)==1:return httpx.Response(code,json={'error':'simulated'})
            return httpx.Response(200,json={'usage':{'total_tokens':1},'data':[{'index':0,'embedding':[1]}]})
        monkeypatch.setattr(llm.httpx,'AsyncClient',lambda **kw:real(transport=httpx.MockTransport(handler),**kw))
        log=[]; assert asyncio.run(llm.embed(['test'],config('baseline'),log))==[[1]]
        assert len(calls)==2 and log[0]['status']==code

def test_timeout_is_bounded(monkeypatch):
    real=httpx.AsyncClient; calls=[]
    def handler(req):
        calls.append(req); raise httpx.ReadTimeout('simulated',request=req)
    monkeypatch.setattr(llm.httpx,'AsyncClient',lambda **kw:real(transport=httpx.MockTransport(handler),**kw))
    with pytest.raises(httpx.ReadTimeout):asyncio.run(llm.embed(['test'],config('baseline'),[]))
    assert len(calls)==2
