"""0.9.2: the research crew practises on Purrview and becomes skills for every agent; the Notes page is on
every device (with conflict protection); a server pairing is shared by every window on the computer."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]

from engine_helpers import Api  # noqa: E402


def edition(eid='e1', checks=None, glossary=None, access='open-access'):
    return {'id': eid, 'date': '2026-01-05', 'status': 'ready', 'articles': [
        {'id': 'arxiv:2601.00001', 'title': 'Charge order in graphene', 'authors': ['A. Author', 'B. Author'],
         'venue': 'Example Letters', 'date': '2026-01-04', 'doi': '10.1234/example.1', 'access': access,
         'concepts': ['graphene', 'charge order'], 'sources': ['arxiv'],
         'checks': checks if checks is not None else [
             {'check': 'number', 'field': 'results[1]', 'removed': 'The gap is 42 meV.', 'numbers': ['42']},
             {'check': 'source_ref', 'field': 'results[0]', 'removed': 'p. 99'}],
         'text': {'tldr': {'long': 'Charge order appears below 10 K.', 'short': 'Charge order below 10 K.'},
                  'glossary': glossary if glossary is not None else
                  [{'term': 'Charge order', 'long': 'A periodic modulation of charge.', 'short': 'Periodic charge.'}]}}]}


class FakeFeedback:
    def __init__(self, weights=None, ratings=None, tags=None, notes='', comments=None):
        self._w, self._r, self._t, self._n, self._c = weights or {}, ratings or [], tags or {}, notes, comments or []

    def weights(self):
        return self._w

    def ratings(self):
        return self._r

    def style_tags(self):
        return self._t

    def notes(self):
        return self._n

    def comments(self):
        return self._c


def test_crew_learns_each_edition_once_and_writes_lessons(tmp_path):
    from agent_hub.newspaper.crew import Crew, ROLES
    crew = Crew(tmp_path)
    assert crew.learn(edition()) is True
    assert crew.learn(edition()) is False                       # the same edition is practice only once
    s = crew.state()
    assert s['papers'] == 1 and s['editions'] == 1 and s['checks'] == {'number': 1, 'source_ref': 1}
    fb = FakeFeedback(weights={'source': {'arxiv': 0.4}, 'venue': {'example letters': -0.3}},
                      ratings=[{'quality': 4}, {'quality': 2}], tags={'Too long': 2}, notes='- Shorter tldr.')
    reader = '\n'.join(crew.lessons('research-reader', fb))
    assert 'Copy numbers with their units exactly' in reader and 'The gap is 42 meV' in reader
    scout = '\n'.join(crew.lessons('research-scout', fb))
    assert 'arxiv' in scout and 'example letters' in scout and 'open-access 100 %' in scout
    explainer = '\n'.join(crew.lessons('research-explainer', fb))
    assert '3.0 / 5' in explainer and '(2x)' in explainer and 'Shorter tldr' in explainer
    skills = crew.skills(fb)
    assert set(skills) == set(ROLES)
    syn = skills['research-synthesist']['files']
    assert 'Charge order in graphene' in syn['references/notebook.md'] and '10.1234/example.1' in syn['references/notebook.md']
    assert '**Charge order**' in syn['references/glossary.md']
    for name, spec in skills.items():
        md = spec['files']['SKILL.md']
        assert md.startswith(f'---\nname: {name}\n') and 'What practice has taught' in md
    # Purrview's own writing gets the checker's lessons
    assert 'Copy numbers' in crew.writer_notes()


def test_crew_reflection_is_weekly_and_editable(tmp_path):
    from agent_hub.newspaper.crew import Crew
    crew = Crew(tmp_path)
    for i in range(3):
        a = edition(f'e{i}')
        a['articles'][0]['id'] = f'p{i}'
        crew.learn(a)
    conf = {'crew_reflection': True, 'crew_reflect_days': 7}
    assert crew.reflection_due(conf)
    prompts = []
    notes = crew.reflect(lambda p: (prompts.append(p) or ('Reader: keep units.\nExplainer: start with the finding.', {})),
                         FakeFeedback(comments=[{'text': 'nice figure explanation'}]))
    assert 'keep units' in notes and 'nice figure explanation' in prompts[0] and 'number' in prompts[0]
    assert not crew.reflection_due(conf)                         # done for this week
    assert not crew.reflection_due({'crew_reflection': False})
    assert 'keep units' in '\n'.join(crew.lessons('research-reader'))
    crew.set_practice_notes('Edited by hand.')
    assert crew.practice_notes().strip() == 'Edited by hand.'
    crew.forget()
    assert crew.state()['papers'] == 0 and crew.notebook()['papers'] == [] and crew.practice_notes() == ''


def test_builtin_skills_never_replace_foreign_skills_and_keep_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home' / '.claude').mkdir(parents=True)
    from agent_hub.engine.skills import Library
    events = []
    eng = SimpleNamespace(root=tmp_path / 'data', events=SimpleNamespace(publish=lambda *a, **k: events.append(a)),
                          conf={})
    lib = Library(eng)
    spec = {'research-reader': {'description': 'Reader', 'files': {'SKILL.md': '---\nname: research-reader\n---\nv1',
                                                                   '../escape.md': 'no'}}}
    assert lib.install_builtin(spec) == ['research-reader']
    assert not (tmp_path / 'data' / 'escape.md').exists()
    meta = lib.index()['research-reader']
    assert meta['origin'] == 'built-in' and meta['enabled'] is True
    link = tmp_path / 'home' / '.claude' / 'skills' / 'research-reader'
    assert (link / 'SKILL.md').read_text(encoding='utf8').endswith('v1')
    assert lib.install_builtin(spec) == []                       # unchanged: nothing written
    lib.set_enabled('research-reader', False)
    spec['research-reader']['files']['SKILL.md'] += ' v2'
    assert lib.install_builtin(spec) == ['research-reader']
    assert lib.index()['research-reader']['enabled'] is False    # the user's choice stays
    assert (lib.root / 'research-reader' / 'SKILL.md').read_text(encoding='utf8').endswith('v2')
    # a skill of the same name from elsewhere is never replaced
    index = lib.index()
    index['research-scout'] = {'origin': 'https://github.com/example/skills', 'enabled': True, 'hash': 'x'}
    lib._save_index(index)
    assert lib.install_builtin({'research-scout': {'description': '', 'files': {'SKILL.md': 'mine'}}}) == []
    assert lib.index()['research-scout']['origin'] == 'https://github.com/example/skills'


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from newspaper_helpers import API_BACKEND, FakeNet, fake_generated_pages
    fake_generated_pages(monkeypatch)
    fake = FakeNet()
    from agent_hub.engine import paper as paper_mod
    from agent_hub.newspaper import net
    monkeypatch.setattr(paper_mod.EngineHooks, 'client',
                        lambda self, contact: net.Client(contact, transport=fake, sleep=lambda s: None))
    monkeypatch.setattr(paper_mod.EngineHooks, 'api_key', lambda self, backend: 'test-key')
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    handle.engine.call(lambda: setattr(handle.engine, 'backends', [dict(API_BACKEND)]))
    api = Api(handle.url, handle.token())
    yield handle, api
    handle.stop()


def test_an_edition_trains_the_crew_and_installs_its_skills(served):
    from newspaper_helpers import SETTINGS
    handle, api = served
    api.call('PUT', '/api/v1/newspaper/settings', dict(SETTINGS))
    eid = api.post('/api/v1/newspaper/run')['edition']
    api.wait(lambda: api.get(f'/api/v1/newspaper/editions/{eid}')['status'] in ('ready', 'failed'), timeout=20)
    assert api.get(f'/api/v1/newspaper/editions/{eid}')['status'] == 'ready'
    api.wait(lambda: api.get('/api/v1/newspaper/crew')['editions'] == 1, timeout=10)
    crew = api.get('/api/v1/newspaper/crew')
    assert crew['enabled'] and crew['papers'] >= 1 and crew['notebook'] >= 1
    assert [r['title'] for r in crew['roles']] == ['Searcher', 'Reader', 'Writer', 'Synthesist', 'Reviewer']   # 0.24 names
    # the skills are written right after the practice is counted: wait for them too
    api.wait(lambda: len([s for s in api.get('/api/v1/skills')['skills'] if s.get('origin') == 'built-in']) == 5,
             timeout=10)
    skills = {s['name']: s for s in api.get('/api/v1/skills')['skills']}
    for name in ('research-scout', 'research-reader', 'research-explainer', 'research-synthesist', 'research-critic'):
        assert skills[name]['origin'] == 'built-in', name
    notebook = Path(skills['research-synthesist']['path']) / 'references' / 'notebook.md'
    assert notebook.is_file()
    # learning again from stored editions adds nothing new; editing and forgetting work
    assert api.post('/api/v1/newspaper/crew/learn')['learned'] == 0
    assert api.call('PUT', '/api/v1/newspaper/crew/notes', {'notes': 'Keep units.'})['practice_notes'].strip() == 'Keep units.'
    api.call('POST', '/api/v1/newspaper/crew/forget', {}, expect=400)
    assert api.post('/api/v1/newspaper/crew/forget', {'confirm': True})['ok']
    assert api.get('/api/v1/newspaper/crew')['papers'] == 0
    assert api.post('/api/v1/newspaper/crew/learn')['learned'] == 1          # practice again on the stored edition
    # turned off: no learning
    api.call('PUT', '/api/v1/newspaper/settings', {'crew_enabled': False})
    assert api.get('/api/v1/newspaper/crew')['enabled'] is False


def test_notes_on_every_device_never_overwrite_each_other(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    try:
        api = Api(handle.url, handle.token())
        first = api.get('/api/v1/todo/notes')
        assert first['notes'] == ''
        phone = api.call('PUT', '/api/v1/todo/notes', {'notes': 'from the phone', 'base': first['version']})
        assert phone['notes'] == 'from the phone' and phone['version'] != first['version']
        # the PC still edits from the old version: refused, with the current notes to merge
        err = api.call('PUT', '/api/v1/todo/notes', {'notes': 'from the PC', 'base': first['version']}, expect=409)
        assert 'from the phone' in json.dumps(err)
        # keeping one's own version on purpose (no base) works, and the to-do file holds it
        assert api.call('PUT', '/api/v1/todo/notes', {'notes': 'from the PC'})['notes'] == 'from the PC'
        assert api.get('/api/v1/todo/notes')['notes'] == 'from the PC'
    finally:
        handle.stop()


def test_server_pairing_is_shared_through_the_keyring(monkeypatch):
    pytest.importorskip('PySide6')
    from agent_hub import shell
    from agent_hub.agents.security import CredentialStore
    monkeypatch.setattr(CredentialStore, '_volatile', {})
    assert shell.server_token('https://host.example.org/') == ''
    assert shell.remember_server_token('https://host.example.org', 'tok-1')
    assert shell.server_token('https://HOST.example.org/path') == 'tok-1'      # same server, any path
    assert shell.EngineLink('https://host.example.org').open().token == 'tok-1'
    shell.remember_server_token('https://host.example.org', '')
    assert shell.server_token('https://host.example.org') == ''


def test_interface_choice_for_hosts():
    from agent_hub.settings import interface_choice
    assert interface_choice({'mode': 'remote', 'remote_url': 'https://host.example.org'}) == (True, 'https://host.example.org')
    assert interface_choice({'mode': 'remote', 'remote_url': ''}) == (True, '')
    assert interface_choice({}) == (True, '')
    assert interface_choice({'interface': 'native'}) == (False, '')
    assert interface_choice({'interface': 'native', 'mode': 'remote', 'remote_url': 'https://h.example.org'})[0]


def test_web_has_notes_page_crew_settings_and_shared_pairing():
    js = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js'
    app = (js / 'app.js').read_text(encoding='utf8')
    assert "item('notes', 'Notes'" in app and "'notes'" in app and 'rememberToken' in app
    assert 'np_crew' in (js / 'settings.js').read_text(encoding='utf8')
    notes = (js / 'notes.js').read_text(encoding='utf8')
    assert 'base: this.current.version' in notes and '409' in notes          # 0.11: several notes, same safety
    from agent_hub import settings_layout
    assert 'crew_enabled' in settings_layout.NEWSPAPER_SETTINGS


def test_notes_page_in_the_browser(tmp_path, monkeypatch):
    pytest.importorskip('playwright')
    browsers = os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or str(Path.home() / '.cache' / 'ms-playwright')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', browsers)
    (tmp_path / 'home').mkdir()
    from engine_helpers import install_fake
    from agent_hub.engine.runner import start
    from playwright.sync_api import sync_playwright
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except Exception as exc:
        pw.stop()
        handle.stop()
        pytest.skip(f'Chromium for Playwright is not installed: {exc}')
    try:
        page = browser.new_page(viewport={'width': 390, 'height': 760})               # a phone
        page.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page.goto(handle.url + '/#/notes')
        page.wait_for_selector('.notes-side')
        page.click('.home-choice >> text=New note')                                   # 0.24: the Notes home
        page.wait_for_selector('.note-body')
        page.fill('.note-title', 'Article idea')
        page.fill('.note-body', 'Idea for the article: compare the two samples.')
        api.wait(lambda: any(n['title'] == 'Article idea' and 'compare the two samples' in n.get('preview', '')
                             for n in api.get('/api/v1/notes')['notes']), timeout=10)
        note = next(n for n in api.get('/api/v1/notes')['notes'] if n['title'] == 'Article idea')
        # another device saves: the page shows it (nothing typed here meanwhile)
        cur = api.get(f"/api/v1/notes/{note['id']}")
        api.call('PUT', f"/api/v1/notes/{note['id']}", {'body': 'Changed on the PC.', 'base': cur['version']})
        import time
        end = time.time() + 10
        while page.input_value('.note-body') != 'Changed on the PC.' and time.time() < end:
            page.wait_for_timeout(100)
        assert page.input_value('.note-body') == 'Changed on the PC.'
    finally:
        browser.close()
        pw.stop()
        handle.stop()


def test_the_one_command_desktop_app_is_found_by_host_apps(tmp_path, monkeypatch):
    from agent_hub import versions
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'data-home'))
    monkeypatch.delenv('PIPX_HOME', raising=False)
    tag = f'python{sys.version_info.major}.{sys.version_info.minor}'
    pkg = tmp_path / 'data-home' / 'agent-hub-app' / 'venv' / 'lib' / tag / 'site-packages' / 'agent_hub'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text("__version__ = '9.9.1'\n")
    (pkg / 'host.py').write_text('CONTRACT = (1, 4)\n')
    found = versions.standalone_candidates()
    assert [f['version'] for f in found] == ['9.9.1'] and found[0]['source'] == 'standalone'
