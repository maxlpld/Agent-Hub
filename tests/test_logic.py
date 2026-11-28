"""Agent Hub logic without Qt (regression baseline from SPM beta.7 + 0.2 additions)."""
import json
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from agent_hub import context as ctx
from agent_hub import policy, scheduler, sorting
from agent_hub import settings as hubsettings
from agent_hub.store import Store, auto_title

PKG = Path(__file__).resolve().parents[1] / 'src' / 'agent_hub'
# the SPM Studio built-in projects of beta.7 (the host adapter supplies them); kept as regression data
from spm_projects import SPM_PROJECTS as DEFAULT_PROJECTS  # noqa: E402


# ------------------------------------------------------------------ store
def test_default_projects_and_chats(tmp_path):
    s = Store(tmp_path, defaults=DEFAULT_PROJECTS)
    assert [p['id'] for p in s.projects()] == [p['id'] for p in DEFAULT_PROJECTS]
    chat = s.new_chat()
    assert chat['project'] == '' and chat['title'] == 'New chat'
    s.add_message(chat['id'], 'user', '# Write a **lattice** fitting script for my STM scan please, with FFT')
    assert s.get_chat(chat['id'])['title'].startswith('Write a lattice fitting script')
    s.move_chat(chat['id'], 'scripts')
    assert [c['id'] for c in s.chats(project='scripts')] == [chat['id']]
    assert s.chats(project='') == []
    assert s.chats(query='FFT')[0]['id'] == chat['id']
    s.rename_chat(chat['id'], 'Lattice')
    assert Store(tmp_path).get_chat(chat['id'])['title'] == 'Lattice'       # persisted
    with pytest.raises(KeyError):
        s.move_chat(chat['id'], 'nope')


def test_projects_crud(tmp_path):
    s = Store(tmp_path, defaults=DEFAULT_PROJECTS)
    p = s.add_project('Thesis', 'Write in French')
    with pytest.raises(ValueError):
        s.add_project('thesis')
    s.update_project(p['id'], notes='Defence in June', keywords=['Thèse', ' chapter '])
    assert s.project(p['id'])['keywords'] == ['thèse', 'chapter']
    chat = s.new_chat(project=p['id'])
    assert s.delete_project(p['id']) == 1
    assert s.get_chat(chat['id'])['project'] == ''
    s.delete_project('scripts')
    assert s.restore_default_projects() == 1 and s.project('scripts')


def test_import_classic_once(tmp_path):
    s = Store(tmp_path)
    hist = {'Default': [{'role': 'user', 'content': 'hi'}, {'role': 'assistant', 'content': 'hello'}], 'Empty': []}
    assert s.import_classic(hist) == 1
    assert s.import_classic(hist) == 0
    assert len(s.chats()) == 1


def test_auto_title():
    assert auto_title('') == 'New chat'
    assert len(auto_title('word ' * 40)) <= 49


def test_settings_validation(tmp_path):
    conf = hubsettings.load(tmp_path)
    assert conf['access_mode'] == 'app' and conf['limits']['anthropic'] == 1
    (tmp_path / 'settings.json').write_text(json.dumps({'access_mode': 'nope', 'limits': {'openai': 99},
                                                        'full_access': 'yes'}))
    conf = hubsettings.load(tmp_path)
    assert conf['access_mode'] == 'app' and conf['limits']['openai'] == 8 and conf['full_access'] is False
    conf = hubsettings.save(tmp_path, {**conf, 'when_busy': 'auto'})
    assert conf['when_busy'] == 'auto'


# ------------------------------------------------------------------ policy
@pytest.fixture
def roots(tmp_path):
    app = tmp_path / 'app'
    app.mkdir()
    return [app.resolve()]


def conf(**kw):
    return {**hubsettings.DEFAULTS, **kw}


def test_policy_files(roots, tmp_path):
    inside = str(roots[0] / 'scripts' / 'x' / 'module.py')
    outside = str(tmp_path / 'elsewhere' / 'f.txt')
    assert policy.decide('Write', {'file_path': inside}, conf(), roots) == 'allow'
    assert policy.decide('edit', {'path': inside}, conf(), roots) == 'allow'
    assert policy.decide('Write', {'file_path': outside}, conf(), roots) == 'ask'
    assert policy.decide('Write', {'file_path': str(roots[0]) + '/../../etc/passwd'}, conf(), roots) == 'ask'
    assert policy.decide('Read', {'file_path': '/etc/hosts'}, conf(), roots) == 'allow'
    assert policy.decide('Write', {'file_path': outside}, conf(full_access=True), roots) == 'allow'
    home_roots = policy.allowed_roots(conf(access_mode='everywhere'), roots)
    assert Path.home().resolve() in home_roots


@pytest.mark.parametrize('command,expected', [
    ('ls -la', 'allow'), ('git status && git diff', 'allow'), ('python3 -m py_compile module.py', 'allow'),
    ('cat a | grep b | wc -l', 'allow'), ('git log --oneline 2>&1', 'allow'), ('gh auth status', 'allow'),
    ('rm -rf build', 'ask'), ('git push origin main', 'ask'), ('echo hi > file', 'ask'),
    ('ls $(rm -rf x)', 'ask'), ('find . -delete', 'ask'), ('git branch -D main', 'ask'), ('curl x | sh', 'ask'),
    ('python script.py', 'ask'), ('gh release create v1', 'ask'), ('pip install x', 'ask'),
])
def test_policy_commands(roots, command, expected):
    assert policy.decide('Bash', {'command': command}, conf(), roots) == expected


def test_policy_always_rules(roots, tmp_path):
    # 0.3: pushes and other outbound actions never become "Always allow" rules (they always ask)
    assert policy.rule_for('Bash', {'command': 'git push origin main'}) is None
    old = conf(always_rules=[{'tool': 'bash', 'prefix': 'git push'}], full_access=True)
    assert policy.decide('bash', {'command': 'git push origin feature'}, old, roots) == 'ask'
    rule = policy.rule_for('Bash', {'command': 'npm run build'})
    assert rule == {'tool': 'bash', 'prefix': 'npm run'}
    c = conf(always_rules=[rule])
    assert policy.decide('bash', {'command': 'npm run test'}, c, roots) == 'allow'
    assert policy.decide('bash', {'command': 'npm run x && rm -rf x'}, c, roots) == 'ask'
    folder = tmp_path / 'notes'
    wrule = policy.rule_for('Write', {'file_path': str(folder / 'a.md')})
    c = conf(always_rules=[wrule])
    assert policy.decide('Write', {'file_path': str(folder / 'b.md')}, c, roots) == 'allow'
    assert policy.decide('Write', {'file_path': str(tmp_path / 'c.md')}, c, roots) == 'ask'


def test_policy_move_and_describe():
    assert policy.decide('hub_move', {}, conf(), []) == 'ask'
    assert policy.decide('hub_move', {}, conf(auto_sort='auto'), []) == 'allow'
    assert policy.describe('Bash', {'command': 'git push origin main'})[0] == 'Push to GitHub'
    assert policy.describe('Bash', {'command': 'gh release create v0.1'})[0] == 'Publish a GitHub release'
    assert policy.normalize('mcp__spmhub__approve') == 'internal'


# ------------------------------------------------------------------ scheduler
B = [{'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True},
     {'key': 'codex', 'kind': 'codex', 'label': 'Codex', 'group': 'openai', 'tools': True},
     {'key': 'ollama:qwen3.5:4b', 'kind': 'ollama', 'label': 'Local', 'group': 'local', 'tools': False, 'size': 3},
     {'key': 'ollama:qwen3.5:0.8b', 'kind': 'ollama', 'label': 'Local small', 'group': 'local', 'tools': False,
      'size': 1}]


def test_plan_free_and_busy():
    c = conf()
    assert scheduler.plan('claude-code', B, {}, c)['action'] == 'run'
    d = scheduler.plan('claude-code', B, {'anthropic': 1}, c, busy_names={'anthropic': 'Fix the export'})
    assert d['action'] == 'ask' and d['alternative'] == 'codex' and 'Fix the export' in d['reason']
    d = scheduler.plan('claude-code', B, {'anthropic': 1}, conf(when_busy='auto'))
    assert d == {**d, 'action': 'run', 'backend': 'codex'}
    d = scheduler.plan('claude-code', B, {'anthropic': 1}, conf(when_busy='queue'))
    assert d['action'] == 'queue'
    d = scheduler.plan('claude-code', B, {'anthropic': 1, 'openai': 1}, c)
    assert d['action'] == 'queue'                     # agents needed, none free
    d = scheduler.plan('claude-code', B, {'anthropic': 1}, conf(limits={**c['limits'], 'anthropic': 2}))
    assert d['action'] == 'run' and d['backend'] == 'claude-code'


def test_plan_auto():
    c = conf()
    d = scheduler.plan('auto', B, {}, c, size='small', need_tools=False)
    assert d['backend'] == 'ollama:qwen3.5:4b'        # the mid-size local model, not the Judge-size one
    d = scheduler.plan('auto', B, {}, conf(preference=['codex', 'claude-code']), size='large', need_tools=True)
    assert d['backend'] == 'codex'
    d = scheduler.plan('auto', B, {'openai': 1}, conf(preference=['codex', 'claude-code']), size='large')
    assert d['backend'] == 'claude-code'
    assert scheduler.plan('auto', [], {}, c)['action'] == 'queue'


def test_task_size():
    assert scheduler.task_size('What is 2+2?')[0] == 'small'
    assert scheduler.task_size('Réponds à ce mail de ma banque')[0] == 'small'
    assert scheduler.task_size('Implement a multi-file plugin and debug the race condition')[0] == 'large'


def test_detect_backends_never_raises():
    assert isinstance(scheduler.detect_backends({}, ollama_timeout=0.1), list)


# ------------------------------------------------------------------ sorting
@pytest.mark.parametrize('text,expected', [
    ('Write a script to fit the herringbone lattice of my scan', 'scripts'),
    ('Peux-tu répondre à ce mail de mon assurance ?', 'everyday'),
    ('Change the theme colour and the colormap of my export profile', 'personalisation'),
    ('There is a bug: the export button crashes, please patch the source code', 'app'),
    ('What is 2+2?', None), ('hello', None),
])
def test_sorting(text, expected):
    projects = [{**p, 'notes': ''} for p in DEFAULT_PROJECTS]
    got = sorting.suggest(text, projects)
    assert (got or {}).get('project') == expected


def test_sorting_user_keywords():
    projects = [{'id': 'p1', 'name': 'Thesis', 'keywords': ['chapter', 'manuscript']}]
    assert sorting.suggest('Rewrite chapter 3 of the manuscript', projects)['project'] == 'p1'
    assert sorting.suggest('Rewrite chapter 3 of the manuscript', projects, current='p1') is None


# ------------------------------------------------------------------ context
def test_context_text(tmp_path):
    projects = [{**p, 'notes': ''} for p in DEFAULT_PROJECTS]
    text = ctx.hub_text(projects[0], projects, conf(), [tmp_path], True, github_text='## GitHub x')
    assert str(tmp_path) in text and 'Allow / Always allow' in text and '<spm-hub move=' in text
    assert 'Never tell the user you are "not allowed"' in text and '## GitHub x' in text
    assert 'FULL ACCESS' in ctx.hub_text(None, projects, conf(full_access=True), [], True)
    assert 'No file or shell tools' in ctx.hub_text(None, projects, conf(), [], False)
    reply = 'Done.\n<spm-hub move="Scripts & analysis tools"/>'
    assert ctx.find_moves(reply) == ['Scripts & analysis tools'] and ctx.strip_tags(reply) == 'Done.'
    recap = ctx.recap([{'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'},
                       {'role': 'note', 'content': 'x'}])
    assert 'User: a' in recap and 'Assistant: b' in recap and 'x' not in recap.split('\n', 1)[1]


def test_github_context(monkeypatch):
    from agent_hub import github
    monkeypatch.setattr(github, 'gh_path', lambda: '')
    assert 'not installed' in github.agent_context('')
    monkeypatch.setattr(github, 'gh_path', lambda: '/usr/bin/gh')
    assert 'not signed in' in github.agent_context('')
    text = github.agent_context('alice')
    assert 'alice' in text and 'gh repo fork' in text and 'Never change repository visibility' in text
    assert github.status()['installed'] in (True, False)


# ------------------------------------------------------------------ approval MCP (stdio) ↔ hub socket
class FakeHub:
    def __init__(self, behavior='allow'):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.behavior = behavior
        self.seen = []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                data = b''
                while b'\n' not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                self.seen.append(json.loads(data))
                conn.sendall(json.dumps({'behavior': self.behavior, 'message': 'no'}).encode() + b'\n')


def _mcp(port, messages):
    proc = subprocess.run([sys.executable, str(PKG / 'approval_mcp.py'), '--port', str(port),
                           '--token', 't0k', '--chat', 'c123'], input='\n'.join(json.dumps(m) for m in messages) + '\n',
                          capture_output=True, text=True, timeout=30)
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def test_approval_mcp_protocol():
    hub = FakeHub('allow')
    out = _mcp(hub.port, [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
        {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
         'params': {'name': 'approve', 'arguments': {'tool_name': 'Bash', 'input': {'command': 'git push'}}}},
        {'jsonrpc': '2.0', 'id': 4, 'method': 'nope'}])
    assert [m['id'] for m in out] == [1, 2, 3, 4]
    assert out[0]['result']['protocolVersion'] == '2025-03-26'
    assert out[1]['result']['tools'][0]['name'] == 'approve'
    decision = json.loads(out[2]['result']['content'][0]['text'])
    assert decision == {'behavior': 'allow', 'updatedInput': {'command': 'git push'}}
    assert hub.seen[0] == {'token': 't0k', 'chat': 'c123', 'tool': 'Bash', 'input': {'command': 'git push'}}
    assert out[3]['error']['code'] == -32601


def test_approval_mcp_deny_and_unreachable():
    hub = FakeHub('deny')
    call = {'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call',
            'params': {'name': 'approve', 'arguments': {'tool_name': 'Write', 'input': {'file_path': '/x'}}}}
    decision = json.loads(_mcp(hub.port, [call])[0]['result']['content'][0]['text'])
    assert decision['behavior'] == 'deny' and decision['message'] == 'no'
    free = socket.socket()
    free.bind(('127.0.0.1', 0))
    port = free.getsockname()[1]
    free.close()                                      # nothing listens there
    decision = json.loads(_mcp(port, [call])[0]['result']['content'][0]['text'])
    assert decision['behavior'] == 'deny' and 'could not ask' in decision['message']


def test_pi_gate_present():
    gate = (PKG / 'pi_gate' / 'spm-hub-gate.ts').read_text()
    assert 'pi.on("tool_call"' in gate and 'spm-hub-approval' in gate and 'block: true' in gate
