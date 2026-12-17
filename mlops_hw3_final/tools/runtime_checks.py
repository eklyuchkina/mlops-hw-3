"""Controlled agent checks against the local teaching DB. No paid model calls.
Run from the host with: docker compose exec -T agent python - < tools/runtime_checks.py
The existing evaluation files are not changed.
"""
import json
import os
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from app import main, llm
from app.common import connect

OUT = Path('/work/results/final_checks')
OUT.mkdir(parents=True, exist_ok=True)
os.environ.pop('OTEL_EXPORTER_OTLP_ENDPOINT', None)
trace.set_tracer_provider(TracerProvider())
traces = []
checks = []

async def fake_embed(texts, cfg, log):
    log.append({'stage': 'controlled_embedding', 'status': 'ok', 'provider': 'stub'})
    return [[1.0] + [0.0] * 1535 for _ in texts]

async def repeat_tool(messages, tools, cfg, log):
    log.append({'stage': 'controlled_plan', 'status': 'ok', 'provider': 'stub'})
    return {'content': None, 'tool_calls': [{'id': uuid.uuid4().hex, 'type': 'function',
        'function': {'name': 'get_account', 'arguments': '{}'}}]}

async def unavailable(*args, **kwargs):
    raise RuntimeError('Controlled vector search failure')

async def forbidden_stream(*args, **kwargs):
    raise AssertionError('The request must stop before streaming')
    yield ''

headers = {'Authorization': 'Bearer ' + os.getenv('TOKEN_ALICE', 'local-alice')}

def check(client, name, expected_error):
    session = 'runtime-' + uuid.uuid4().hex
    key = uuid.uuid4().hex
    response = client.post('/chat', headers=headers, json={
        'session': session, 'text': 'Проверка управляемого сбоя',
        'idempotency_key': key, 'config': 'baseline'})
    assert response.status_code == 200, response.status_code
    assert 'event: error' in response.text, response.text
    assert 'event: done' not in response.text, response.text
    t = traces[-1]
    assert t['session'] == session and t['status'] == 'error', t
    assert expected_error in t['error'], t['error']
    with connect() as db:
        row = db.execute('SELECT status FROM requests WHERE owner=%s AND key=%s', ('alice', key)).fetchone()
        messages = db.execute('SELECT count(*) AS n FROM messages WHERE owner=%s AND session=%s', ('alice', session)).fetchone()['n']
        assert row['status'] == 'error' and messages == 0
        db.execute('DELETE FROM requests WHERE owner=%s AND key=%s', ('alice', key))
    checks.append({'name': name, 'status': 'passed', 'request_id': t['request_id'],
        'trace_id': t['trace_id'], 'error': t['error'], 'stored_status': row['status'],
        'completed_history_messages': messages, 'provider': 'stub'})
    print(name, 'PASS', flush=True)

try:
    with patch.object(main, 'save_trace', side_effect=traces.append), \
         patch.object(llm, 'embed', fake_embed), \
         patch.object(llm, 'plan', repeat_tool), \
         patch.object(llm, 'stream', forbidden_stream), TestClient(main.app) as client:
        check(client, 'repeated_tool_budget', 'Tool budget or repeated call limit')
        with patch.object(main, 'retrieve', unavailable):
            check(client, 'vector_search_failure', 'Controlled vector search failure')
finally:
    (OUT / 'controlled_traces.json').write_text(json.dumps(traces, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'runtime_checks.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')
