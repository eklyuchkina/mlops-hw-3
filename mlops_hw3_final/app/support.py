import os, uuid
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict
from app.common import STATE, IDENTITIES, connect, init, ticket_allowed, digest

app = FastAPI(title='NimbusDesk support API')
@app.on_event('startup')
def startup():
    init()

def auth(token, user):
    if token != os.getenv('INTERNAL_TOKEN','local-internal') or user not in IDENTITIES:
        raise HTTPException(403)
    return IDENTITIES[user]

@app.get('/health')
def health():
    with connect() as db: db.execute('SELECT 1')
    return {'ok': True}

@app.get('/account')
def account(x_internal: str=Header(), x_user: str=Header()):
    u=auth(x_internal,x_user)
    return next(a for a in STATE['accounts'] if a['tenant_id']==u['tenant_id'])

@app.get('/status/{service}')
def status(service: str,x_internal: str=Header(),x_user: str=Header()):
    a=account(x_internal,x_user)
    for s in STATE['service_statuses']:
        if s['service_id']==service and s['region']==a['region']: return s
    raise HTTPException(404,'Unknown service')

@app.get('/tickets/{ticket_id}')
def ticket(ticket_id: str,x_internal: str=Header(),x_user: str=Header()):
    u=auth(x_internal,x_user)
    with connect() as db:
        row=db.execute('SELECT body FROM tickets WHERE id=%s',(ticket_id,)).fetchone()
    if not row or not ticket_allowed(row['body'],u): raise HTTPException(404,'Ticket unavailable')
    return row['body']

class Ticket(BaseModel):
    model_config=ConfigDict(extra='forbid')
    subject: str
    description: str
    service_id: str

@app.post('/tickets')
def create(body:Ticket,x_internal:str=Header(),x_user:str=Header(),idempotency_key:str=Header(),x_fault:str=Header(default='')):
    from psycopg.types.json import Jsonb
    u=auth(x_internal,x_user)
    if body.service_id not in ('upload','auth','search') or not body.subject.strip() or not body.description.strip(): raise HTTPException(422,'Invalid ticket')
    key=u['user_id']+':'+idempotency_key
    fp=digest(body.model_dump()); new=False
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(key,))
        row=db.execute('SELECT body,fingerprint FROM tickets WHERE idem=%s',(key,)).fetchone()
        if row:
            if row['fingerprint']!=fp: raise HTTPException(409,'Key conflict')
            result=row['body']
        else:
            result={**body.model_dump(),**{k:u[k] for k in ('user_id','tenant_id')},'ticket_id':'T-'+uuid.uuid4().hex[:12],'status':'open','priority':'P3'}
            db.execute('INSERT INTO tickets VALUES(%s,%s,%s,%s)',(result['ticket_id'],Jsonb(result),key,fp)); new=True
    if new and x_fault=='lost_write_response_once': raise HTTPException(503,'Simulated lost response after commit')
    return result
