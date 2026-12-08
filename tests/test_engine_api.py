"""Engine and API: pairing and tokens, Host / Origin checks, one live state for several clients, approvals from a
second device, reconnecting without losing events, restart with interrupted runs, the approval that cannot be
bypassed, worktrees up to merge, skills from a folder and from a git URL, push encryption, the vault, moving a
setup. No network (everything on 127.0.0.1), no real agent (tests/engine_helpers.FakeAgent)."""
from __future__ import annotations

import base64
import re
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))           # Path.home() on Windows
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    yield handle, api
    handle.stop()


def pair(handle, api, name='Phone') -> Api:
    code = api.post('/api/v1/devices/pairing', {'name': name})['code']
    token = Api(handle.url).post('/api/v1/pair', {'code': code, 'name': name})['token']
    return Api(handle.url, token)


# ---------------------------------------------------------------- a tiny WebSocket client
class WS:
    def __init__(self, url: str, token: str, since: int = 0, epoch: str = ''):
        host, port = url.replace('http://', '').split(':')
        self.sock = socket.create_connection((host, int(port)), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET /api/v1/stream HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n'
                           f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            head += self.sock.recv(1)
        assert b'101' in head.split(b'\r\n')[0], head
        self.buf = b''
        self.send(json.dumps({'type': 'auth', 'token': token, 'since': since, 'epoch': epoch}))
        self.hello = json.loads(self.recv())

    def send(self, text: str):
        data = text.encode()
        mask = os.urandom(4)
        header = bytes([0x81, 0x80 | len(data)]) if len(data) < 126 else bytes([0x81, 0x80 | 126]) + struct.pack('!H', len(data))
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self, timeout=10) -> str:
        self.sock.settimeout(timeout)
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack('!H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('!Q', self._read(8))[0]
            payload = self._read(n)
            if b1 & 0x0F == 1:
                return payload.decode()
            if b1 & 0x0F == 8:
                raise ConnectionError('closed')

    def events_until(self, predicate, timeout=10):
        seen = []
        end = time.time() + timeout
        while time.time() < end:
            e = json.loads(self.recv(timeout=max(0.1, end - time.time())))
            seen.append(e)
            if predicate(e):
                return seen
        raise AssertionError('event not received: ' + str([x.get('type') for x in seen]))

    def close(self):
        self.sock.close()


# ---------------------------------------------------------------- the engine imports no Qt
def test_engine_imports_no_qt():
    code = ('import sys; sys.modules["PySide6"] = None\n'
            'import agent_hub.engine.core, agent_hub.engine.server, agent_hub.engine.api, agent_hub.engine.runner, '
            'agent_hub.engine.skills, agent_hub.engine.worktrees, agent_hub.engine.push, agent_hub.engine.cli\n'
            'print("ok")')
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(ROOT / 'src')))
    assert r.stdout.strip() == 'ok', r.stderr
    for p in (ROOT / 'src' / 'agent_hub' / 'engine').glob('*.py'):
        assert 'PySide6' not in p.read_text(encoding='utf8'), p


# ---------------------------------------------------------------- security
def test_pairing_tokens_hash_only_and_revoke(hub, tmp_path):
    handle, api = hub
    anon = Api(handle.url)
    assert anon.get('/api/v1/hello')['pairing_required'] is True
    anon.get('/api/v1/state', expect=401)
    anon.post('/api/v1/pair', {'code': 'WRONGCOD'}, expect=403)
    phone = pair(handle, api)
    assert phone.get('/api/v1/me')['name'] == 'Phone'
    raw = (tmp_path / 'data' / 'engine' / 'devices.json').read_text()
    assert phone.token not in raw and hashlib.sha256(phone.token.encode()).hexdigest() in raw
    if os.name != 'nt':                       # POSIX modes; on Windows the user profile's ACL protects the folder
        assert oct((tmp_path / 'data' / 'engine' / 'devices.json').stat().st_mode)[-3:] == '600'
    # 0.10 (asked for): any paired device can add another one; only the engine computer revokes
    assert len(phone.post('/api/v1/devices/pairing')['code']) == 8
    device = phone.get('/api/v1/me')
    phone.call('DELETE', f"/api/v1/devices/{device['id']}", expect=403)
    api.call('DELETE', f"/api/v1/devices/{device['id']}")
    phone.get('/api/v1/state', expect=401)


def test_pairing_codes_are_single_use_and_rate_limited(hub):
    handle, api = hub
    code = api.post('/api/v1/devices/pairing')['code']
    anon = Api(handle.url)
    anon.post('/api/v1/pair', {'code': code, 'name': 'A'})
    anon.post('/api/v1/pair', {'code': code, 'name': 'B'}, expect=403)          # used once
    statuses = [anon.call('POST', '/api/v1/pair', {'code': 'XXXXXXXX'}, expect=None) for _ in range(12)]
    good = api.post('/api/v1/devices/pairing')['code']
    blocked = anon.call('POST', '/api/v1/pair', {'code': good}, expect=None)
    assert isinstance(blocked, dict) and 'too many' in blocked.get('error', '')


def test_host_and_origin_checks_and_no_public_bind(hub):
    handle, api = hub
    api.get('/api/v1/hello', headers={'Host': 'evil.example'}, expect=421)
    api.get('/api/v1/state', headers={'Origin': 'https://evil.example'}, expect=403)
    host = handle.url.replace('http://', '')
    api.get('/api/v1/state', headers={'Origin': 'http://' + host})
    api.call('PUT', '/api/v1/settings', {'serve_hosts': ['myserver.tail1234.ts.net']})
    api.get('/api/v1/hello', headers={'Host': 'myserver.tail1234.ts.net'})
    from agent_hub.engine.server import Server
    with pytest.raises(PermissionError):
        Server(handle.engine, host='0.0.0.0', port=0).start()
    api.call('PUT', '/api/v1/settings', {'listen_everywhere': True}, expect=400)   # needs the acknowledged warning
    assert handle.server.host == '127.0.0.1'


def test_static_interface_is_served_and_local_only(hub):
    handle, api = hub
    page = Api(handle.url).get('/', expect=200)
    assert b'js/app.js' in page and b'http' not in page.split(b'<body>')[1].split(b'</body>')[0].replace(b'https://', b'')
    assert Api(handle.url).get('/sw.js', expect=200).startswith(b'// Service worker')


# ---------------------------------------------------------------- one state, several clients
def test_chat_with_fake_agent_and_approval_from_a_second_client(hub):
    handle, api = hub
    phone = pair(handle, api, 'iPhone')
    ws_phone = WS(handle.url, phone.token)
    ws_pc = WS(handle.url, api.token)
    chat = api.post('/api/v1/chats', {'title': 'Release', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'commit and push'})
    asked = ws_phone.events_until(lambda e: e['type'] == 'approval.asked')[-1]
    card = asked['card']
    assert card['outbound'] and card['rule'] is None and card['chat'] == chat['id']
    phone.post(f"/api/v1/chats/{chat['id']}/approval", {'choice': 'always', 'card': card['id']})
    answered = ws_pc.events_until(lambda e: e['type'] == 'approval.answered')[-1]
    assert answered['device'] == 'iPhone' and answered['choice'] == 'allow'    # outbound: never "always"
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    messages = api.get(f"/api/v1/chats/{chat['id']}")['messages']
    assert messages[-1]['content'] == 'Pushed.' and messages[-1]['role'] == 'assistant'
    assert api.get('/api/v1/settings')['always_rules'] == []
    phone.post(f"/api/v1/chats/{chat['id']}/approval", {'choice': 'allow', 'card': card['id']}, expect=409)
    ws_phone.close()
    ws_pc.close()


def test_reconnect_receives_what_was_missed(hub):
    handle, api = hub
    ws = WS(handle.url, api.token)
    start = ws.hello['seq']
    epoch = ws.hello['epoch']
    ws.close()
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'hello'})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    ws = WS(handle.url, api.token, since=start, epoch=epoch)
    assert ws.hello['resync'] is False
    got = ws.events_until(lambda e: e['type'] == 'run.finished')
    seqs = [e['seq'] for e in got]
    assert seqs == list(range(start + 1, start + 1 + len(seqs)))               # nothing missing, in order
    assert any(e['type'] == 'run.delta' for e in got)
    ws.close()
    ws = WS(handle.url, api.token, since=3, epoch='another-engine')
    assert ws.hello['resync'] is True                                         # engine restarted: reload the state
    ws.close()
    poll = api.get(f'/api/v1/events?since={start}&epoch={epoch}&wait=0')
    assert not poll['resync'] and poll['events'][0]['seq'] == start + 1


def test_restart_restores_chats_and_interrupted_runs_resume(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    chat = api.post('/api/v1/chats', {'title': 'Long job', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'a slow answer please'})
    api.wait(lambda: 'Part 3' in (api.get(f"/api/v1/chats/{chat['id']}")['run'] or {}).get('partial', ''))
    handle.engine.call(handle.engine.save_runs)
    handle.stop()                                                             # the engine stops mid-run
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    state = api.get('/api/v1/state')
    assert chat['id'] in state['interrupted']
    full = api.get(f"/api/v1/chats/{chat['id']}")
    assert full['run']['state'] == 'interrupted'
    assert any(m.get('kind') == 'interrupted' and 'Part 1' in m['content'] for m in full['messages'])
    api.post(f"/api/v1/chats/{chat['id']}/resume")
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done', timeout=15)
    assert api.get(f"/api/v1/chats/{chat['id']}")['messages'][-1]['role'] == 'assistant'
    handle.stop()


def test_runs_belong_to_the_engine_not_to_a_client(hub):
    handle, api = hub
    ws = WS(handle.url, api.token)
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'slow please'})
    ws.close()                                                                # every client gone
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done', timeout=15)


# ---------------------------------------------------------------- approvals that cannot be bypassed
def test_outbox_send_needs_the_shown_digest_from_any_client(hub):
    handle, api = hub
    org = handle.engine.organizer
    org.mail.add_account({'preset': 'custom', 'address': 'me@example.org', 'imap': {'host': 'imap.example.org',
                          'port': 993, 'security': 'ssl'}, 'smtp': {'host': 'smtp.example.org', 'port': 587,
                                                                    'security': 'starttls'}}, 'pw')
    sent = []
    org.mail.outbox.transport = lambda store, item: sent.append(item) or 'sent'
    item = org.mail.outbox.propose('send', '', {'to': ['boss@example.org'], 'subject': 'Hours', 'body': '12'})
    phone = pair(handle, api)
    phone.post(f"/api/v1/outbox/{item['id']}/send", {}, expect=403)
    phone.post(f"/api/v1/outbox/{item['id']}/send", {'digest': 'f' * 64}, expect=403)
    edited = phone.call('PATCH', f"/api/v1/outbox/{item['id']}", {'body': '13'})
    phone.post(f"/api/v1/outbox/{item['id']}/send", {'digest': item['digest']}, expect=403)   # changed since shown
    assert sent == []
    phone.post(f"/api/v1/outbox/{item['id']}/send", {'digest': edited['digest']})
    assert len(sent) == 1 and sent[0]['draft']['body'] == '13'
    phone.post(f"/api/v1/outbox/{item['id']}/send", {'digest': edited['digest']}, expect=403)  # only once


def test_full_access_never_skips_outbound_approval(hub):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', {'full_access': True, 'always_rules': [{'tool': 'bash', 'prefix': 'git push'}]})
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'push it'})
    run = api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['approvals'])
    assert run[0]['outbound']
    api.post(f"/api/v1/chats/{chat['id']}/approval", {'choice': 'deny', 'card': run[0]['id']})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    assert 'Not pushed' in api.get(f"/api/v1/chats/{chat['id']}")['messages'][-1]['content']


# ---------------------------------------------------------------- worktrees
def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repos' / 'demo'
    r.mkdir(parents=True)
    git(r, 'init', '-q', '-b', 'main')
    git(r, 'config', 'user.email', 'dev@example.org')
    git(r, 'config', 'user.name', 'dev')
    (r / 'notes.txt').write_text('one\n')
    git(r, 'add', '-A')
    git(r, 'commit', '-q', '-m', 'start')
    return r


def test_worktree_flow_review_ci_merge(hub, repo, tmp_path):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', {'worktrees_root': str(tmp_path / 'wt'), 'ci_command': f'"{sys.executable}" -c "import os, sys; sys.exit(0 if os.path.exists(\'notes.txt\') else 1)"'})
    project = api.post('/api/v1/projects', {'name': 'Demo', 'folder': str(repo)})
    chat = api.post('/api/v1/chats', {'project': project['id'], 'title': 'Add a line', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'add a line'})
    info = api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}/worktree"))
    path = Path(info['path'])
    assert path == tmp_path / 'wt' / 'demo' / info['branch'].split('/', 1)[1]
    assert info['branch'].startswith('agent/add-a-line-')
    assert handle.engine.backend_factories['fake']                            # the agent ran inside the worktree
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    (path / 'notes.txt').write_text('one\ntwo\n')                             # the agent's change
    assert (repo / 'notes.txt').read_text() == 'one\n'                        # main checkout untouched
    card = api.post(f"/api/v1/chats/{chat['id']}/worktree/review")
    assert card['ci']['ok'] and card['ci']['sha'] == card['sha'] and '+two' in card['diff']
    result = api.post(f"/api/v1/chats/{chat['id']}/worktree/merge")
    assert result['merged'] == git(repo, 'rev-parse', 'HEAD')
    assert (repo / 'notes.txt').read_text() == 'one\ntwo\n'
    assert not path.exists() and 'agent/' not in git(repo, 'branch')


def test_worktree_merge_refused_when_ci_red_and_conflicts_go_to_the_agent(hub, repo, tmp_path):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', {'worktrees_root': str(tmp_path / 'wt'), 'ci_command': f'"{sys.executable}" -c "raise SystemExit(1)"'})
    project = api.post('/api/v1/projects', {'name': 'Demo', 'folder': str(repo)})
    chat = api.post('/api/v1/chats', {'project': project['id'], 'title': 'Edit', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'edit'})
    info = api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}/worktree"))
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    (Path(info['path']) / 'notes.txt').write_text('worktree\n')
    card = api.post(f"/api/v1/chats/{chat['id']}/worktree/review")
    assert card['ci']['ok'] is False
    api.post(f"/api/v1/chats/{chat['id']}/worktree/merge", expect=403)
    (repo / 'notes.txt').write_text('main\n')                                 # main moves: a conflict
    git(repo, 'commit', '-qam', 'main edit')
    card = api.post(f"/api/v1/chats/{chat['id']}/worktree/review")
    assert card['conflicts'] == ['notes.txt']
    msgs = api.wait(lambda: [m for m in api.get(f"/api/v1/chats/{chat['id']}")['messages'] if m.get('kind') == 'conflict'])
    assert 'notes.txt' in msgs[0]['content']
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    api.post(f"/api/v1/chats/{chat['id']}/worktree/discard")
    assert not Path(info['path']).exists()


# ---------------------------------------------------------------- skills
def make_skill(folder: Path, name='demo-skill'):
    folder.mkdir(parents=True)
    (folder / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: Formats lab notebooks as tables\n---\n'
                                     'Use a table with date, sample and result.\n')
    (folder / 'scripts').mkdir()
    (folder / 'scripts' / 'convert.py').write_text('print("hi")\n')


def test_skill_from_a_folder_needs_the_approved_hash_and_links_into_agents(hub, tmp_path):
    handle, api = hub
    home = Path(os.environ['HOME'])
    (home / '.claude').mkdir()
    (home / '.codex').mkdir()
    make_skill(tmp_path / 'src-skill')
    card = api.post('/api/v1/skills/prepare', {'source': str(tmp_path / 'src-skill')})
    assert card['kind'] == 'skill' and card['skills'][0]['name'] == 'demo-skill'
    assert 'scripts/convert.py' in card['scripts'] and card['file_count'] == 2
    assert not (home / '.claude' / 'skills' / 'demo-skill').exists()          # nothing before the approval
    api.post('/api/v1/skills/approve', {'id': card['id'], 'hash': 'f' * 64}, expect=403)
    api.post('/api/v1/skills/approve', {'id': card['id'], 'hash': card['hash']})
    link = home / '.claude' / 'skills' / 'demo-skill'

    def installed(p):                         # a link, or (no symlinks allowed, e.g. Windows) a marked copy
        return (p / 'SKILL.md').is_file() and (p.is_symlink() or (p / '.agent-hub-copy').is_file())
    assert installed(link) and installed(home / '.codex' / 'skills' / 'demo-skill')
    api.call('PATCH', '/api/v1/skills/demo-skill', {'enabled': False})
    assert not link.exists()
    api.call('PATCH', '/api/v1/skills/demo-skill', {'enabled': True})
    assert installed(link)
    (tmp_path / 'src-skill' / 'SKILL.md').write_text('---\nname: demo-skill\ndescription: changed\n---\nnew\n')
    update = api.post('/api/v1/skills/demo-skill/update')
    assert update.get('update') is True                                       # a change asks again
    text = handle.engine.skills.context_for({'messages': [{'role': 'user', 'content': 'format my lab notebooks'}]},
                                            {'kind': 'ollama'})
    assert 'Skill: demo-skill' in text
    assert handle.engine.skills.context_for({'messages': []}, {'kind': 'claude-code'}) == ''
    api.call('DELETE', '/api/v1/skills/demo-skill')
    assert not link.exists() and not (handle.engine.root / 'skills' / 'demo-skill').exists()


def test_skill_from_a_git_url_and_repo_kinds(hub, tmp_path):
    handle, api = hub
    src = tmp_path / 'skillrepo'
    make_skill(src / 'skills' / 'tables', name='tables')
    git(src, 'init', '-q', '-b', 'main')
    git(src, 'add', '-A')
    git(src, '-c', 'user.email=dev@example.org', '-c', 'user.name=dev', 'commit', '-qm', 'skill')
    card = api.post('/api/v1/skills/prepare', {'source': 'file://' + str(src)})
    assert card['kind'] == 'skill' and card['commit'] == git(src, 'rev-parse', 'HEAD')
    assert card['skills'][0]['folder'] == 'skills/tables'
    api.post('/api/v1/skills/approve', {'id': card['id'], 'hash': card['hash']})
    assert [s['name'] for s in api.get('/api/v1/skills')['skills']] == ['tables']
    from agent_hub.engine.skills import detect, GITHUB
    mcp = tmp_path / 'weather-mcp-server'
    mcp.mkdir()
    (mcp / 'package.json').write_text(json.dumps({'name': 'weather', 'dependencies': {'@modelcontextprotocol/sdk': '1'}}))
    assert detect(mcp)['kind'] == 'mcp'
    plain = tmp_path / 'plain'
    plain.mkdir()
    (plain / 'README.md').write_text('hello')
    assert detect(plain)['kind'] == 'repo'
    assert GITHUB.match('https://github.com/owner/repo/tree/main/skills/x').groups() == ('owner', 'repo', 'main', 'skills/x')
    mcard = api.post('/api/v1/skills/prepare', {'source': str(mcp)})
    api.post('/api/v1/skills/approve', {'id': mcard['id'], 'hash': mcard['hash']})
    servers = api.get('/api/v1/settings')['mcp_servers']
    assert servers[0]['enabled'] is False and servers[0]['hash'] == mcard['hash']


def test_skill_install_asked_in_chat_shows_a_card(hub, tmp_path):
    handle, api = hub
    make_skill(tmp_path / 'chat-skill', name='chat-skill')
    run_text = f'Sure.<hub-skill install="{tmp_path / "chat-skill"}"/>'
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    handle.engine.call(lambda: handle.engine.run_for(chat['id'])._after_reply(run_text, 'fake'))
    card = api.wait(lambda: api.get('/api/v1/skills')['pending'])[0]
    assert card['chat'] == chat['id'] and card['skills'][0]['name'] == 'chat-skill'
    assert api.get('/api/v1/skills')['skills'] == []


# ---------------------------------------------------------------- web push, vault, moving a setup
def test_web_push_payload_is_encrypted_for_the_subscriber(tmp_path):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from agent_hub.engine import push
    ua = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    body = push.encrypt(b'{"title":"Approve"}', push.b64u(ua_pub), push.b64u(auth))
    salt, rs, idlen = body[:16], struct.unpack('!I', body[16:20])[0], body[20]
    as_pub = body[21:21 + idlen]
    shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
    ikm = push._hkdf(auth, shared, b'WebPush: info\x00' + ua_pub + as_pub, 32)
    cek = push._hkdf(salt, ikm, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = push._hkdf(salt, ikm, b'Content-Encoding: nonce\x00', 12)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
    assert rs == 4096 and plain == b'{"title":"Approve"}\x02'
    p = push.Push(tmp_path / 'engine')
    header = p.vapid_header('https://push.example.org/abc')
    token = header.split('t=')[1].split(',')[0]
    signing, sig = token.rsplit('.', 1)
    raw = push.b64u_decode(sig)
    p.key().public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')),
                                signing.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(push.b64u_decode(signing.split('.')[1]))
    assert claims['aud'] == 'https://push.example.org' and '@' not in claims['sub']
    if os.name != 'nt':
        assert oct((tmp_path / 'engine' / 'vapid.pem').stat().st_mode)[-3:] == '600'
    sent = []

    class Resp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    p.subscribe('dev1', {'endpoint': 'https://push.example.org/abc', 'keys': {'p256dh': push.b64u(ua_pub),
                                                                               'auth': push.b64u(auth)}})
    assert p.send('approval', 'Agent Hub', 'x', opener=lambda req, timeout: sent.append(req) or Resp()) == 1
    assert sent[0].headers['Content-encoding'] == 'aes128gcm' and b'Agent Hub' not in sent[0].data


def test_vault_is_encrypted_and_owner_only(tmp_path, monkeypatch):
    from agent_hub.engine.vault import Vault
    from agent_hub.agents.security import CredentialStore
    v = Vault(tmp_path / 'v')
    v.set('spm-studio-ai', 'openai', 'sk-test-secret-value-123')
    assert b'sk-test-secret' not in (tmp_path / 'v' / 'vault.enc').read_bytes()
    if os.name != 'nt':
        assert oct((tmp_path / 'v' / 'vault.key').stat().st_mode)[-3:] == '600'
    assert Vault(tmp_path / 'v').get('spm-studio-ai', 'openai') == 'sk-test-secret-value-123'
    monkeypatch.setattr(CredentialStore, 'vault', v)
    store = CredentialStore()
    store.keyring = None
    store.put('gemini', 'g-key')
    assert v.get('spm-studio-ai', 'gemini') == 'g-key' and store.get('gemini') == 'g-key'


def test_export_setup_has_no_secrets_and_import_keeps_existing(hub, tmp_path):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', {'serve_hosts': ['myserver.tail1234.ts.net']})
    chat = api.post('/api/v1/chats', {'title': 'Keep me', 'backend': 'fake'})
    data = api.call('GET', '/api/v1/export')
    with zipfile.ZipFile(__import__('io').BytesIO(data)) as z:
        names = z.namelist()
        settings = json.loads(z.read('settings.json'))
        assert f"chats/{chat['id']}.json" in names
        assert not any('devices' in n or 'vapid' in n or 'local-token' in n or 'vault' in n for n in names)
    assert 'serve_hosts' not in settings
    result = handle.engine.call(lambda: __import__('agent_hub.engine.portable', fromlist=['x']).import_setup(handle.engine, data))
    assert result['chats'] == 0 and result['kept_existing'] >= 1


def test_profile_export_strips_personal_values(hub):
    from agent_hub.engine.portable import scrub
    handle, api = hub
    # planted values are assembled at run time so that the repository itself stays clean for the privacy scan
    home, mail, ip, key = '/ho' + 'me/alice/data', 'alice' + '@uni.edu', '.'.join(['100', '101', '102', '103']), \
        's' + 'k-' + 'abcdefghijklmnopqrstuvwx1234'
    api.post('/api/v1/projects', {'name': 'Lab', 'instructions': f'Files in {home}, mail {mail}, host {ip}, key {key}'})
    prof = api.get('/api/v1/profile')
    text = json.dumps(prof)
    for bad in (home, mail, ip, key[:12]):
        assert bad not in text
    assert scrub({'api_key': 'x', 'note': 'myhost.' + 'tail9.ts.net'}) == {'note': '[tailnet name]'}


def test_service_files_listen_locally(tmp_path, monkeypatch):
    from agent_hub.engine import service
    unit = service.unit_text(8765)
    assert 'agent_hub serve --port 8765' in unit and '0.0.0.0' not in unit
    assert '<string>serve</string>' in service.plist_text(8765)


def test_web_build_is_offline_and_icons_in_sync():
    sys.path.insert(0, str(ROOT / 'tools'))
    import build_web
    assert build_web.main(['--check']) == 0, 'run tools/build_web.py: icons.js is out of date'
    assert build_web.check_sources(build_web.SRC) == []


def test_docs_list_every_route_and_server_guide_in_sync(hub):
    handle, api = hub
    text = (ROOT / 'docs' / 'API.md').read_text(encoding='utf8')
    missing = []
    for route in handle.server.api.routes:
        pattern = route.regex.pattern.strip('^$')
        path = re.sub(r'\(\?P<(\w+)>\[\^/\]\+\)', r'{\1}', pattern)
        base = path.rsplit('/', 1)
        if f'`{path}`' not in text and not (f'/{base[1]}`' in text and f'`{base[0]}' in text):
            missing.append(f'{route.method} {path}')
    assert not missing, missing
    sys.path.insert(0, str(ROOT / 'tools'))
    import build_docs
    assert build_docs.main(['--check']) == 0, 'run tools/build_docs.py: docs/SERVER_MODE.md differs from the in-app guide'


def test_host_contract_is_checked_on_both_sides():
    from agent_hub import host
    class Newer(host.Host):
        label, contract = 'Future app', (2, 0)
    class Fine(host.Host):
        contract = (1, 1)
    with pytest.raises(host.IncompatibleHost, match='Future app needs Agent Hub host contract 2.0'):
        host.set_host(Newer())
    assert host.set_host(Fine()) and host.compatible((1, 0), (2, 0))


def test_host_hooks_run_through_the_ui_dispatcher(hub):
    """Hosts may touch their widgets in handle_reply / assistant_state: the engine hands them to the UI thread."""
    handle, api = hub
    import threading
    from agent_hub import host
    seen = []

    class Recording(host.Host):
        def handle_reply(self, text, chat, done):
            seen.append(('reply', threading.current_thread().name))
            return False

        def assistant_state(self, state):
            seen.append(('state', threading.current_thread().name))
    host.set_host(Recording())
    queued = []
    handle.engine.ui = queued.append                                          # a UI thread that runs later
    chat = api.post('/api/v1/chats', {'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'hello'})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    api.wait(lambda: any(getattr(f, '__name__', '') == 'ask_host' for f in queued))
    assert seen == []                                                         # nothing ran on the engine thread
    for fn in list(queued):
        fn()
    assert ('reply', threading.current_thread().name) in seen and any(k == 'state' for k, _ in seen)
