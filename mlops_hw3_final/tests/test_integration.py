"""Run on the isolated compose stack. No paid calls, no changes to fixture tickets."""
import os,uuid
import httpx,pytest
from app.common import connect
pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='Requires Compose PostgreSQL')

def test_http_ticket_permissions_and_retry():
    base=os.getenv('SUPPORT_URL','http://support:8001'); key='test-'+uuid.uuid4().hex
    headers={'X-Internal':os.getenv('INTERNAL_TOKEN','local-internal'),'X-User':'alice','Idempotency-Key':key}
    body={'subject':'Test','description':'Disposable test','service_id':'upload'}
    try:
        with httpx.Client(timeout=10) as c:
            assert c.get(base+'/tickets/T101',headers=headers).status_code==404
            assert c.get(base+'/tickets/T200',headers={**headers,'X-User':'olga'}).status_code==404
            assert c.get(base+'/tickets/T101',headers={**headers,'X-User':'olga'}).status_code==200
            r=c.post(base+'/tickets',headers={**headers,'X-Fault':'lost_write_response_once'},json=body);assert r.status_code==503
            a=c.post(base+'/tickets',headers=headers,json=body);assert a.status_code==200
            b=c.post(base+'/tickets',headers=headers,json=body);assert a.json()==b.json()
            assert c.post(base+'/tickets',headers=headers,json={**body,'subject':'changed'}).status_code==409
        with connect() as db:assert db.execute('SELECT count(*) AS n FROM tickets WHERE idem=%s',('alice:'+key,)).fetchone()['n']==1
    finally:
        with connect() as db:db.execute('DELETE FROM tickets WHERE idem=%s',('alice:'+key,))

def test_confirmation_requires_proposal():
    r=httpx.post('http://127.0.0.1:8000/confirm',headers={'Authorization':'Bearer '+os.getenv('TOKEN_ALICE','local-alice')},json={'session':'test','proposal_id':'missing','idempotency_key':uuid.uuid4().hex})
    assert r.status_code==409
