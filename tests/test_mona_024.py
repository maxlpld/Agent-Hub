"""0.24: no Pi and no Auto (the user picks the model, its version and its effort), specialist agents with an easy
import, the PDF page, the Code page's previews, the default folder and the window drawn by the app."""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src' / 'agent_hub'


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    yield handle, api
    handle.stop()


# ---------------------------------------------------------------- Pi and Auto are gone
def test_pi_is_gone_from_the_code_and_the_installers():
    for gone in ('pi_router.py', 'pi_gate', 'agents/pi_rpc.py', 'agents/rpc_events.py'):
        assert not (SRC / gone).exists(), gone
    for f in [*SRC.rglob('*.py'), *(SRC / 'web' / 'src' / 'js').glob('*.js'), *(ROOT / 'packaging').iterdir()]:
        text = f.read_text(encoding='utf8', errors='replace')
        assert 'pi-coding-agent' not in text or 'npm uninstall' in text, f
        assert '/api/v1/pi/' not in text, f
        assert 'PiBackend' not in text and 'pi_router' not in text, f
    picker = (SRC / 'web' / 'src' / 'js' / 'picker.js').read_text(encoding='utf8')
    assert "'@pi'" not in picker and 'PROFILES' not in picker and "'auto'" not in picker


def test_no_routing_profiles_or_auto_settings():
    from agent_hub import settings
    for key in ('routing_profile', 'auto_engine', 'auto_tiers', 'fast_model_claude', 'smart_model_claude',
                'local_for_small', 'preference'):
        assert key not in settings.DEFAULTS
    assert {'default_model', 'default_effort', 'default_agents'} <= set(settings.DEFAULTS)
    assert 'pi' not in settings.DEFAULTS['limits']


def test_an_old_auto_or_pi_chat_runs_on_the_default_model():
    from agent_hub import scheduler
    backends = [{'key': 'codex', 'kind': 'codex', 'label': 'Codex', 'group': 'openai', 'tools': True},
                {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True}]
    assert scheduler.default_key(backends, {}) == 'claude-code'
    assert scheduler.default_key(backends, {'default_backend': 'codex'}) == 'codex'
    for old in ('auto', 'pi', '', 'gone'):
        d = scheduler.plan(old, backends, {}, {'limits': {'anthropic': 1, 'openai': 1}, 'default_backend': 'codex'})
        assert d == {'action': 'run', 'backend': 'codex', 'alternative': '', 'reason': ''}, old
    # a model named with @ is never replaced
    assert scheduler.plan('gone', backends, {}, {}, explicit=True)['backend'] == ''


def test_settings_migrate_auto_and_pi(tmp_path):
    from agent_hub import settings
    (tmp_path / 'settings.json').write_text(json.dumps({'default_backend': 'auto', 'brainstorm_backend': 'pi',
                                                        'routing_profile': 'eco'}), encoding='utf8')
    conf = settings.load(tmp_path)
    assert conf['default_backend'] == '' and conf['brainstorm_backend'] == '' and 'routing_profile' not in conf


def test_model_and_effort_reach_the_agents():
    from agent_hub.engine.backends import choice_args
    assert choice_args('claude-code', 'opus', 'high') == (['--model', 'opus'], {'CLAUDE_CODE_EFFORT_LEVEL': 'high'})
    assert choice_args('claude-code', '', '') == ([], {})
    assert choice_args('codex', 'gpt-5-codex', 'low') == (['-m', 'gpt-5-codex', '-c', 'model_reasoning_effort="low"'], {})
    assert choice_args('codex', 'bad name; rm -rf', 'max') == ([], {})      # never a shell word, never an unknown effort


def test_the_api_effort_is_sent_and_dropped_when_refused(monkeypatch):
    from agent_hub.agents import providers
    sent = []

    def fake(provider, model, messages, api_key, base, timeout, max_tokens, image, effort):
        sent.append(effort)
        if effort:
            raise RuntimeError('Provider returned HTTP 400: unknown field')
        return {'text': 'ok', 'model': model, 'usage': {}}
    monkeypatch.setattr(providers, '_request', fake)
    assert providers.request_chat_full('openai', 'gpt', [{'role': 'user', 'content': 'hi'}], 'k', effort='high')['text'] == 'ok'
    assert sent == ['high', '']


def test_a_chat_keeps_its_model_version_effort_and_agents(hub):
    handle, api = hub
    chat = api.post('/api/v1/chats', {'backend': 'fake', 'model': 'opus', 'effort': 'high', 'agents': ['reviewer']})
    assert (chat['model'], chat['effort'], chat['agents']) == ('opus', 'high', ['reviewer'])
    api.call('PATCH', f"/api/v1/chats/{chat['id']}", {'effort': 'nonsense', 'agents': []})
    got = api.get(f"/api/v1/chats/{chat['id']}")
    assert got['effort'] == '' and got['agents'] == []
    # new chats start with the defaults of Settings
    api.call('PUT', '/api/v1/settings', {'default_model': 'sonnet', 'default_effort': 'low', 'default_agents': ['writer']})
    fresh = api.post('/api/v1/chats', {})
    assert (fresh['model'], fresh['effort'], fresh['agents']) == ('sonnet', 'low', ['writer'])


# ---------------------------------------------------------------- specialist agents
def test_built_in_agents_and_how_the_model_is_told(hub):
    handle, api = hub
    agents = api.get('/api/v1/agents')['agents']
    ids = [a['id'] for a in agents]
    assert ids[:7] == ['searcher', 'reader', 'writer', 'synthesist', 'reviewer', 'planner', 'coder']
    assert all(a['builtin'] and a['mark'] and a['description'] for a in agents)
    eng = handle.engine
    everyone = eng.call(lambda: eng.agents.context([], False))
    assert 'left the choice of agents to you' in everyone and '**Reviewer**' in everyone
    picked = eng.call(lambda: eng.agents.context(['reviewer', 'writer'], True))
    assert 'Reviewer, Writer' in picked and '# Reviewer' in picked and '### Searcher' not in picked


def test_an_agent_named_in_a_message_works_on_it(hub):
    handle, api = hub
    chat = api.post('/api/v1/chats', {'backend': 'fake-chat'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': '@reviewer is this right?'})
    msgs = api.wait(lambda: [m for m in api.get(f"/api/v1/chats/{chat['id']}")['messages'] if m['role'] == 'user'])
    assert msgs[0]['agents'] == ['reviewer']


def test_create_change_reset_and_delete_agents(hub):
    handle, api = hub
    mine = api.post('/api/v1/agents', {'name': 'Proofreader', 'mark': 'writer', 'description': 'Spelling and style',
                                       'instructions': '# Proofreader\n\n1. Read.\n2. Correct.'})
    assert mine['id'] == 'proofreader' and not mine['builtin']
    assert api.get('/api/v1/agents/proofreader/file').startswith(b'---\nname: Proofreader')
    changed = api.call('PUT', '/api/v1/agents/reviewer', {'name': 'Reviewer', 'description': 'Mine', 'instructions': 'Check twice.'})
    assert changed['changed'] and changed['instructions'] == 'Check twice.'
    reset = api.call('DELETE', '/api/v1/agents/reviewer')
    assert reset['reset'] and not reset['agent']['changed']
    api.call('DELETE', '/api/v1/agents/proofreader')
    api.call('GET', '/api/v1/agents/proofreader', expect=404)
    api.call('POST', '/api/v1/agents', {'name': 'Empty'}, expect=400)


def test_import_claude_code_agents_a_zip_and_pasted_text(hub):
    handle, api = hub
    md = b'---\nname: code-reviewer\ndescription: Reviews code for bugs\ntools: Read, Grep\nmodel: sonnet\n---\n\nYou review code.\n'
    r = api.call('POST', '/api/v1/agents/import?name=code-reviewer.md', raw=md, headers={'Content-Type': 'application/octet-stream'})
    assert [a['name'] for a in r['imported']] == ['Code reviewer'] and r['imported'][0]['mark'] == 'reviewer'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('agents/translator.md', '# Translator\n\nTranslate faithfully.')
        z.writestr('agents/README.md', '# Not an agent')
        z.writestr('agents/team.json', json.dumps([{'name': 'Data analyst', 'prompt': 'Plot the data.'}]))
    r = api.call('POST', '/api/v1/agents/import?name=pack.zip', raw=buf.getvalue(), headers={'Content-Type': 'application/zip'})
    assert sorted(a['name'] for a in r['imported']) == ['Data analyst', 'Translator']
    r = api.post('/api/v1/agents/import', {'text': '# Tutor\n\nExplain step by step.'})
    assert r['imported'][0]['name'] == 'Tutor'
    assert api.call('POST', '/api/v1/agents/import', {}, expect=400)


def test_github_links_are_read(monkeypatch):
    from agent_hub.engine import agents_api
    calls = []

    def fake_get(url, accept=''):
        calls.append(url)
        if 'api.github.com' in url and url.endswith('/contents/?ref=main') or url.endswith('/contents/'):
            return json.dumps([{'name': '.claude', 'type': 'dir'}, {'name': 'README.md', 'type': 'file'}]).encode()
        if '/contents/.claude' in url and 'agents' not in url:
            return json.dumps([{'name': 'agents', 'type': 'dir'}]).encode()
        if '/contents/.claude/agents' in url:
            return json.dumps([{'name': 'a.md', 'type': 'file', 'size': 20, 'download_url': 'https://raw.githubusercontent.com/o/r/main/a.md'}]).encode()
        return b'# A\n\nDo A.'
    monkeypatch.setattr(agents_api, '_get', fake_get)
    assert agents_api.fetch_agent_files('https://github.com/o/r') == [('a.md', '# A\n\nDo A.')]
    assert agents_api.fetch_agent_files('https://github.com/o/r/blob/main/x/b.md')[0][0] == 'b.md'
    with pytest.raises(ValueError):
        agents_api.fetch_agent_files('http://example.com/a.md')


# ---------------------------------------------------------------- the PDF page
def _pdf(pages=2) -> bytes:
    pypdf = pytest.importorskip('pypdf')
    w = pypdf.PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_pdf_page_merges_without_a_note(hub, tmp_path):
    handle, api = hub
    api.call('PATCH', '/api/v1/docs/settings', {'documents_root': str(tmp_path / 'docs')})
    for name, n in (('a.pdf', 2), ('b.pdf', 3)):
        api.call('POST', f'/api/v1/pdf/import?name={name}', raw=_pdf(n), headers={'Content-Type': 'application/pdf'})
    listing = api.get('/api/v1/pdf')
    assert listing['root'] == str(tmp_path / 'docs' / 'PDF')
    assert {f['name']: f['pages'] for f in listing['files']} == {'a.pdf': 2, 'b.pdf': 3}
    r = api.post('/api/v1/pdf/run', {'op': 'pdf.merge', 'files': ['a.pdf', 'b.pdf'], 'name': 'both.pdf'})
    assert r['created'] == ['both.pdf']
    assert {f['name']: f['pages'] for f in api.get('/api/v1/pdf')['files']}['both.pdf'] == 5
    notes = api.get('/api/v1/notes')['notes']
    assert not notes                                       # no note was made
    r = api.post('/api/v1/pdf/run', {'op': 'pdf.delete', 'files': ['both.pdf'], 'args': {'pages': '1'}, 'replace': True})
    assert r['created'] == ['both.pdf'] and r['in_place']
    assert api.get('/api/v1/pdf/file?name=both.pdf').startswith(b'%PDF')
    api.post('/api/v1/pdf/rename', {'name': 'both.pdf', 'to': 'merged'})
    api.call('DELETE', '/api/v1/pdf/file?name=merged.pdf')
    assert 'merged.pdf' not in [f['name'] for f in api.get('/api/v1/pdf')['files']]
    api.call('GET', '/api/v1/pdf/file?name=../settings.json', expect=404)


# ---------------------------------------------------------------- default folder, Code previews
def test_new_projects_go_where_the_user_says(hub, tmp_path):
    handle, api = hub
    api.call('PATCH', '/api/v1/docs/settings', {'documents_root': str(tmp_path / 'docs')})
    assert api.get('/api/v1/docs/latex')['root'] == str(tmp_path / 'docs' / 'LaTeX')
    elsewhere = tmp_path / 'elsewhere'
    info = api.post('/api/v1/docs/latex', {'name': 'Paper', 'template': '(none)', 'folder': str(elsewhere)})
    assert Path(info['path']).parent == elsewhere
    assert any(p['path'] == info['path'] for p in api.get('/api/v1/docs/latex')['recent'])
    api.call('POST', '/api/v1/docs/latex', {'name': 'X', 'folder': 'relative/path'}, expect=400)


def test_code_folders_have_a_preview(hub, tmp_path):
    handle, api = hub
    eng = handle.engine
    eng.call(lambda: eng.save_settings(dict(eng.conf, code_remote=True)))
    folder = tmp_path / 'proj'
    (folder / 'src').mkdir(parents=True)
    (folder / 'src' / 'main.py').write_text('print(1)\n')
    (folder / 'README.md').write_text('# Proj\nHello')
    (folder / '.git').mkdir()
    (folder / '.git' / 'HEAD').write_text('ref: refs/heads/feature\n')
    api.post('/api/v1/code/open', {'path': str(folder)})
    peek = api.get('/api/v1/code/peek?folder=' + str(folder))
    assert peek['branch'] == 'feature' and 'Python' in peek['languages'] and peek['files'][0] == {'name': 'src', 'dir': True}
    made = api.post('/api/v1/code/mkdir', {'path': str(tmp_path / 'new' / 'thing')})
    assert Path(made['path']).is_dir()


# ---------------------------------------------------------------- the interface
def test_web_pages_are_wired():
    js = SRC / 'web' / 'src' / 'js'
    app = (js / 'app.js').read_text(encoding='utf8')
    for needle in ("'pdf', 'agents'", 'mode-switch', 'switchMode', 'windowButtons', 'renderSync', "item('latex', 'LaTeX'"):
        assert needle in app, needle
    code = (js / 'code.js').read_text(encoding='utf8')
    assert 'latexBox' not in code                     # LaTeX has its own page again
    for page in ('code.js', 'latex.js', 'slides.js', 'notes.js', 'pdf.js', 'agents.js'):
        assert 'new Home(' in (js / page).read_text(encoding='utf8'), page
    api = (js / 'api.js').read_text(encoding='utf8')
    assert 'offline.enqueue' in api and 'offline.read' in api


def test_the_linux_window_draws_its_own_title_bar(monkeypatch):
    from agent_hub import shell
    monkeypatch.setattr('sys.platform', 'linux')
    monkeypatch.delenv('MONA_SYSTEM_FRAMES', raising=False)
    assert shell.frameless_wanted()
    monkeypatch.setenv('MONA_SYSTEM_FRAMES', '1')
    assert not shell.frameless_wanted()
    text = (SRC / 'shell.py').read_text(encoding='utf8')
    for slot in ('def windowAction', 'def windowFrameless', 'def setFrameColor', 'def setSaveFolder', 'startSystemResize'):
        assert slot in text, slot
