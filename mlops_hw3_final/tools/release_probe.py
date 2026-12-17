"""Probe the server default configuration, not a per-request override."""
import json
import os
import sys
import uuid
from pathlib import Path
import httpx

stage, expected = sys.argv[1:3]
out = Path('/work/results/final_checks')
out.mkdir(parents=True, exist_ok=True)
headers = {'Authorization': 'Bearer ' + os.getenv('TOKEN_ALICE', 'local-alice')}
base = 'http://127.0.0.1:8000'
if stage == 'baseline_before':
    session = 'release-' + uuid.uuid4().hex
    previous = []
else:
    prev_stage = 'baseline_before' if stage == 'candidate' else 'candidate'
    old = json.loads((out / f'release_{prev_stage}.json').read_text(encoding='utf-8'))
    session, previous = old['session'], old['history_after']
with httpx.Client(timeout=120, headers=headers) as client:
    before = client.get(base + '/history/' + session)
    before.raise_for_status()
    assert before.json() == previous, 'History was changed across recreation'
    response = client.post(base + '/chat', json={'session': session,
        'text': 'Какой лимит файла на Team?', 'idempotency_key': uuid.uuid4().hex})
    response.raise_for_status()
    events = []
    event = ''
    for line in response.text.splitlines():
        if line.startswith('event: '):
            event = line[7:]
        if line.startswith('data: '):
            events.append({'event': event, **json.loads(line[6:])})
    start = next(e for e in events if e['event'] == 'start')
    assert start['config'] == expected, start
    assert any(e['event'] == 'done' for e in events), events
    after = client.get(base + '/history/' + session)
    after.raise_for_status()
    history = after.json()
    assert history[:len(previous)] == previous and len(history) == len(previous) + 2
    result = {'stage': stage, 'session': session, 'config': start['config'],
        'request_id': start['request_id'], 'answer': ''.join(e['text'] for e in events if e['event'] == 'text'),
        'history_before': previous, 'history_after': history, 'history_preserved': True}
    (out / f'release_{stage}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(stage, expected, 'PASS; history messages:', len(history), flush=True)
