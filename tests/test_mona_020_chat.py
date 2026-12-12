"""Mona 0.20: a message sent while the agent works joins the running task (nothing is cancelled, nothing is
refused); "Send now" interrupts the step and gives it at once; chats run side by side without touching each other."""
from __future__ import annotations

import pytest

from engine_helpers import Api, install_fake


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


def _texts(api, cid, role):
    return [m.get('display') or m['content'] for m in api.get(f'/api/v1/chats/{cid}')['messages'] if m['role'] == role]


def test_a_message_sent_during_a_task_joins_it(served):
    _handle, api = served
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    cid = chat['id']
    api.post(f'/api/v1/chats/{cid}/send', {'text': 'slow task please'})
    api.wait(lambda: api.get(f'/api/v1/chats/{cid}')['run']['state'] == 'running')
    snap = api.post(f'/api/v1/chats/{cid}/send', {'text': 'also keep the old option'})      # no 409
    assert [a['text'] for a in snap['added']] == ['also keep the old option'] and snap['state'] == 'running'
    snap = api.post(f'/api/v1/chats/{cid}/send', {'text': 'and write a test'})
    assert len(snap['added']) == 2
    assert _texts(api, cid, 'user') == ['slow task please']                    # not in the chat before its turn
    # the first task finishes (not cancelled), then both additions go to the agent as one request
    api.wait(lambda: len(_texts(api, cid, 'assistant')) == 2 and api.get(f'/api/v1/chats/{cid}')['run']['state']
             in ('done', 'idle'), timeout=20)
    messages = api.get(f'/api/v1/chats/{cid}')['messages']
    users = [m for m in messages if m['role'] == 'user']
    assert users[1]['display'] == 'also keep the old option\n\nand write a test' and users[1]['added'] is True
    assert users[1]['prompt'].startswith('(The user added this while you were working')
    assert [m['role'] for m in messages if m['role'] in ('user', 'assistant')] == ['user', 'assistant', 'user', 'assistant']
    assert 'Part 20 of the answer' in _texts(api, cid, 'assistant')[0]          # the first reply is whole
    assert api.get(f'/api/v1/chats/{cid}')['run']['added'] == []


def test_send_now_interrupts_the_step_and_remove_takes_it_back(served):
    _handle, api = served
    cid = api.post('/api/v1/chats', {'backend': 'fake'})['id']
    api.post(f'/api/v1/chats/{cid}/send', {'text': 'slow one'})
    api.wait(lambda: api.get(f'/api/v1/chats/{cid}')['run']['state'] == 'running')
    one = api.post(f'/api/v1/chats/{cid}/send', {'text': 'never mind this'})['added'][0]
    assert api.post(f'/api/v1/chats/{cid}/added', {'drop': one['id']})['added'] == []
    api.post(f'/api/v1/chats/{cid}/send', {'text': 'change of plan', 'now': True})
    api.wait(lambda: 'change of plan' in _texts(api, cid, 'user'), timeout=10)
    api.wait(lambda: api.get(f'/api/v1/chats/{cid}')['run']['state'] in ('done', 'idle'), timeout=20)
    replies = _texts(api, cid, 'assistant')
    assert 'Part 20 of the answer' not in replies[0] and 'Part 3 of the answer' in replies[-1]


def test_stop_also_drops_what_was_added(served):
    _handle, api = served
    cid = api.post('/api/v1/chats', {'backend': 'fake'})['id']
    api.post(f'/api/v1/chats/{cid}/send', {'text': 'slow one'})
    api.wait(lambda: api.get(f'/api/v1/chats/{cid}')['run']['state'] == 'running')
    api.post(f'/api/v1/chats/{cid}/send', {'text': 'later'})
    api.post(f'/api/v1/chats/{cid}/stop')
    api.wait(lambda: api.get(f'/api/v1/chats/{cid}')['run']['state'] not in ('running', 'approval'))
    import time
    time.sleep(0.5)
    assert _texts(api, cid, 'user') == ['slow one'] and api.get(f'/api/v1/chats/{cid}')['run']['added'] == []


def test_chats_work_side_by_side(served):
    _handle, api = served
    a = api.post('/api/v1/chats', {'backend': 'fake'})['id']
    b = api.post('/api/v1/chats', {'backend': 'fake-chat'})['id']
    api.post(f'/api/v1/chats/{a}/send', {'text': 'slow first'})
    api.post(f'/api/v1/chats/{b}/send', {'text': 'slow second'})
    api.wait(lambda: api.get(f'/api/v1/chats/{a}')['run']['state'] == 'running'
             and api.get(f'/api/v1/chats/{b}')['run']['state'] == 'running')
    api.post(f'/api/v1/chats/{a}/send', {'text': 'only for the first'})
    api.wait(lambda: all(api.get(f'/api/v1/chats/{c}')['run']['state'] in ('done', 'idle') for c in (a, b))
             and len(_texts(api, a, 'assistant')) == 2, timeout=25)
    assert _texts(api, a, 'user') == ['slow first', 'only for the first'] and _texts(api, b, 'user') == ['slow second']
    assert len(_texts(api, b, 'assistant')) == 1
