import pytest
from pydantic import ValidationError
from app.common import allowed,ticket_allowed,IDENTITIES,STATE,identity,config,lexical
from app.main import Proposal,Service,Empty,Chat,TOOLS,sse
from fastapi import HTTPException

@pytest.mark.parametrize('user,scope,tenant,expected', [('alice','public',None,True),('alice','tenant','borealis',False),('alice','operator','aurora',False),('olga','operator','aurora',True),('olga','tenant','borealis',False)])
def test_scope(user,scope,tenant,expected):
    assert allowed({'scope':scope,'tenant_id':tenant},IDENTITIES[user]) is expected

@pytest.mark.parametrize('user,tid,expected',[('alice','T100',True),('alice','T101',False),('olga','T101',True),('olga','T200',False),('boris','T200',True)])
def test_ticket_access(user,tid,expected):
    assert ticket_allowed(next(t for t in STATE['tickets'] if t['ticket_id']==tid),IDENTITIES[user]) is expected

def test_unknown_token():
    with pytest.raises(HTTPException):identity('Bearer unknown')

def test_no_write_tool():assert 'create_ticket' not in TOOLS

def test_reject_extra_arguments():
    with pytest.raises(ValidationError):Empty.model_validate({'tenant_id':'borealis'})
    with pytest.raises(ValidationError):Service(service_id='http://localhost')
    with pytest.raises(ValidationError):Proposal(subject='a',description='b',service_id='upload',user_id='boris')

def test_configs():
    a,b=config('baseline'),config('candidate'); assert {k for k in a if a[k]!=b[k]}=={'version','lexical_weight'}
    assert lexical('NOTE-997','NOTE-997 заметка')==1

def test_sse():assert sse('text',{'text':'привет'}).endswith('\n\n')
