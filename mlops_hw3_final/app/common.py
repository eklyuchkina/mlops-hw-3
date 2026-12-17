import json, os, re, hashlib
from pathlib import Path
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
STATE = json.loads((ROOT / 'data/service_state.json').read_text())
IDENTITIES = {x['user_id']: x for x in STATE['identities']}

def identity(token):
    for user, data in IDENTITIES.items():
        expected = os.getenv('TOKEN_' + user.upper(), 'local-' + user)
        if token and token == 'Bearer ' + expected:
            return data
    raise HTTPException(401, 'Invalid token')

def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def allowed(doc, user):
    return doc['scope'] == 'public' or (doc['tenant_id'] == user['tenant_id'] and (doc['scope'] == 'tenant' or (doc['scope'] == 'operator' and user['role'] == 'operator')))

def ticket_allowed(ticket, user):
    return ticket['tenant_id'] == user['tenant_id'] and (ticket['user_id'] == user['user_id'] or user['role'] == 'operator')

def words(text):
    return set(re.findall(r'\w+', text.lower()))

def lexical(query, text):
    q = words(query)
    return len(q & words(text)) / max(1, len(q))

def config(name):
    if name not in ('baseline', 'candidate'):
        raise ValueError('Unknown config')
    return json.loads((ROOT / 'configs' / (name + '.json')).read_text())

def init():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('schema-init'))")
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        db.execute('''CREATE TABLE IF NOT EXISTS documents (id text, version int, chunk_id text, scope text, tenant text, active boolean, content text, embedding vector(1536), PRIMARY KEY(id,version,chunk_id));
        CREATE TABLE IF NOT EXISTS memory (owner text, key text, version int, value text, deleted boolean, embedding vector(1536), PRIMARY KEY(owner,key));
        CREATE TABLE IF NOT EXISTS messages (seq bigserial PRIMARY KEY, owner text, session text, role text, content text);
        CREATE TABLE IF NOT EXISTS requests (owner text, key text, fingerprint text, status text, result text, request_id text, PRIMARY KEY(owner,key));
        CREATE TABLE IF NOT EXISTS proposals (id text PRIMARY KEY, owner text, session text, body jsonb, active boolean);
        CREATE TABLE IF NOT EXISTS confirmations (owner text, key text, proposal_id text, PRIMARY KEY(owner,key));
        CREATE TABLE IF NOT EXISTS tickets (id text PRIMARY KEY, body jsonb, idem text UNIQUE, fingerprint text);
        ''')
        from psycopg.types.json import Jsonb
        for t in STATE['tickets']:
            db.execute('INSERT INTO tickets(id,body) VALUES(%s,%s) ON CONFLICT DO NOTHING',(t['ticket_id'],Jsonb(t)))
