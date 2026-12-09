"""Engine test helpers: a fake agent backend, an API client and sample data (no network, no real agent)."""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request

from agent_hub.engine.backends import _Base

FAKE_BACKENDS = [{'key': 'fake', 'kind': 'fake', 'label': 'Fake agent', 'group': 'anthropic', 'tools': True,
                  'model': 'fake-1', 'note': 'test double'},
                 {'key': 'fake-chat', 'kind': 'fake', 'label': 'Fake chat model', 'group': 'local', 'tools': False,
                  'model': 'fake-chat', 'note': 'test double'}]


class FakeAgent(_Base):
    """Streams a reply in a few pieces. A message containing "push" first asks to run ``git push`` (an outbound
    action: always asks); "slow" streams for about two seconds; "write <path>" asks to write a file;
    "make file <rel> with <text>" writes that file in its working folder itself (0.13: like a coding agent)."""

    def __init__(self, run, info, workspace):
        self.run, self.loop, self.info, self.workspace = run, run.loop, info, workspace
        self.pending = False
        self.running = True
        self.prompts = []

    def start(self):
        self.ready.emit()

    def prompt_messages(self, messages):
        self.pending = True
        text = messages[-1]['content']
        self.prompts.append(text)
        if 'push' in text:
            self.loop.call_later(30, lambda: self.run.ask('bash', {'command': 'git push origin main'}, self._decided),
                                 owner=self)
        elif text.startswith('write '):
            path = text.split(' ', 1)[1].strip()
            self.loop.call_later(30, lambda: self.run.ask('write', {'file_path': path, 'content': 'x'}, self._decided),
                                 owner=self)
        else:
            import re
            made = re.search(r'make file (\S+)(?: with (.+))?', text)
            if made:
                target = self.workspace / made.group(1)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((made.group(2) or 'hello').replace('\\n', '\n'), encoding='utf8')
            pieces = 20 if 'slow' in text else 3
            delay = 100 if 'slow' in text else 20
            for i in range(pieces):
                self.loop.call_later(delay * (i + 1), self._piece, i, pieces, owner=self)

    def _piece(self, i, n):
        if not self.pending:
            return
        self.text.emit(f'Part {i + 1} of the answer. ')
        if i == n - 1:
            self.usage.emit({'input_tokens': 12, 'output_tokens': 8, 'source': 'reported by the fake agent'})
            self.pending = False
            self.settled.emit()

    def _decided(self, decision):
        def go():
            if not self.pending:
                return
            self.text.emit('Pushed.' if decision.get('behavior') == 'allow' else 'Not pushed: ' +
                           decision.get('message', 'denied'))
            self.pending = False
            self.settled.emit()
        self.loop.call_soon(go)

    def abort(self):
        if self.pending:
            self.pending = False
            self.settled.emit()

    def shutdown(self):
        self.pending = False
        self.close()


def install_fake(engine):
    engine.backend_factories['fake'] = FakeAgent
    engine.call(lambda: setattr(engine, 'backends', [dict(b) for b in FAKE_BACKENDS]))


class Api:
    def __init__(self, base: str, token: str = ''):
        self.base, self.token = base, token

    def call(self, method, path, body=None, raw=None, headers=None, expect=200):
        h = {'Content-Type': 'application/json'}
        if self.token:
            h['Authorization'] = 'Bearer ' + self.token
        h.update(headers or {})
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                status, payload, ctype = resp.status, resp.read(), resp.headers.get('Content-Type', '')
        except urllib.error.HTTPError as exc:
            status, payload, ctype = exc.code, exc.read(), exc.headers.get('Content-Type', '')
        if expect is not None and status != expect:
            raise AssertionError(f'{method} {path}: {status} {payload[:300]!r}')
        return json.loads(payload) if 'json' in ctype and payload else payload

    def get(self, path, **kw):
        return self.call('GET', path, **kw)

    def post(self, path, body=None, **kw):
        return self.call('POST', path, body if body is not None else {}, **kw)

    def wait(self, predicate, timeout=10.0, step=0.05):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            last = predicate()
            if last:
                return last
            time.sleep(step)
        raise AssertionError(f'timed out waiting (last: {last!r})')


def seed(engine, api: Api):
    """A few projects, chats, events and tasks, generic (no personal data) — for interface tests and screenshots."""
    p1 = api.post('/api/v1/projects', {'name': 'Thesis', 'instructions': 'Academic tone.'})
    api.post('/api/v1/projects', {'name': 'Home lab'})
    c1 = api.post('/api/v1/chats', {'project': p1['id'], 'title': 'Literature summary', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{c1['id']}/send", {'text': 'Summarise the three papers on graphene growth'})
    api.wait(lambda: api.get(f"/api/v1/chats/{c1['id']}")['run']['state'] == 'done')
    c2 = api.post('/api/v1/chats', {'title': 'Plan the week', 'backend': 'fake'})
    api.post('/api/v1/chats', {'title': 'Ideas for the poster', 'backend': 'fake', 'mode': 'brainstorm'})
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    for d, hour, title in ((0, 9, 'Group meeting'), (1, 14, 'Lab: AFM session'), (2, 11, 'Seminar'),
                           (3, 16, 'Write chapter 2'), (today.weekday(), 13, 'Lunch with the team')):
        day = monday + dt.timedelta(days=d)
        api.post('/api/v1/calendar/events', {'title': title, 'start': f'{day}T{hour:02d}:00:00',
                                             'end': f'{day}T{hour + 1:02d}:00:00'})
    for text in ('Send the draft to the supervisor tomorrow 10am #thesis !high', 'Order sample holders friday #lab',
                 'Renew the library loan today'):
        api.post('/api/v1/todo/quick', {'text': text})
    return {'project': p1, 'chats': [c1, c2]}
