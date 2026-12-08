"""0.11 — one Update button for everything (with progress), several notes with projects and links, mail accounts
from any device with replies from the address written to, no price for subscriptions, fresher agent context."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'src' / 'agent_hub' / 'web' / 'src'

from engine_helpers import Api  # noqa: E402


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    yield handle, Api(handle.url, handle.token())
    handle.stop()


# ------------------------------------------------------------------ updates with progress
def test_update_runs_in_the_background_with_progress(monkeypatch, tmp_path):
    from agent_hub.engine import selfupdate
    monkeypatch.setattr(selfupdate, 'PROGRESS', {'state': 'idle', 'percent': 0, 'message': '', 'version': '', 'error': ''})
    seen = []

    def fake_apply(engine, release, folder, report=None):
        for pct, msg in ((10, 'Downloading'), (70, 'Installing'), (92, 'Installed')):
            report(pct, msg)
            seen.append(selfupdate.progress()['percent'])
        return {'ok': True, 'restarting': True, 'version': release['version']}
    monkeypatch.setattr(selfupdate, 'apply', fake_apply)
    r = selfupdate.start(SimpleNamespace(), {'version': '9.9.9'}, tmp_path)
    assert r['ok'] and r['started']
    for _ in range(100):
        if selfupdate.progress()['state'] != 'running':
            break
        time.sleep(0.02)
    assert selfupdate.progress()['state'] == 'restarting' and seen == [10, 70, 92]
    # one at a time
    monkeypatch.setattr(selfupdate, 'PROGRESS', dict(selfupdate.PROGRESS, state='running'))
    assert not selfupdate.start(SimpleNamespace(), {'version': '9.9.9'}, tmp_path)['ok']


def test_a_failed_update_is_reported_not_left_running(monkeypatch, tmp_path):
    from agent_hub.engine import selfupdate
    monkeypatch.setattr(selfupdate, 'PROGRESS', {'state': 'idle', 'percent': 0, 'message': '', 'version': '', 'error': ''})
    monkeypatch.setattr(selfupdate, 'apply', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('disk full')))
    selfupdate.start(SimpleNamespace(), {'version': '9.9.9'}, tmp_path)
    for _ in range(100):
        if selfupdate.progress()['state'] != 'running':
            break
        time.sleep(0.02)
    assert selfupdate.progress()['state'] == 'failed' and 'disk full' in selfupdate.progress()['error']


def test_progress_route_and_download_in_pieces(hub, monkeypatch, tmp_path):
    handle, api = hub
    p = api.get('/api/v1/updates/progress')
    assert {'state', 'percent', 'message', 'current'} <= set(p)
    import hashlib
    import io
    from agent_hub import updates
    data = b'x' * 300_000
    name = 'agent_hub-9.9.9-py3-none-any.whl'

    class Resp(io.BytesIO):
        headers = {'Content-Length': str(len(data))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(updates, '_get', lambda url, timeout=20.0: f'{hashlib.sha256(data).hexdigest()}  {name}\n'.encode())
    monkeypatch.setattr(updates.urllib.request, 'urlopen', lambda req, timeout=0: Resp(data))
    steps = []
    out = updates.download({'wheel': 'https://example.org/w', 'sums': 'https://example.org/s', 'wheel_name': name},
                           tmp_path, progress=steps.append)
    assert out.read_bytes() == data and steps[0] == 10 and steps[-1] == 70 and len(steps) > 3
    assert steps == sorted(steps)


def test_web_has_one_update_button_with_progress_bars():
    js = (WEB / 'js' / 'settings.js').read_text(encoding='utf8')
    assert "'Update Mona'" in js and "'/api/v1/updates/progress'" in js and "call('updateApp')" in js
    assert 'update-track' in js and "bar('This app')" in js


def test_the_old_name_in_the_menu_entry_is_refreshed(tmp_path, monkeypatch):
    import sys
    from agent_hub import app
    if not sys.platform.startswith('linux'):
        assert app.refresh_desktop_entry() is False
        return
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(app, 'desktop_dir', lambda: None)
    entry = tmp_path / '.local' / 'share' / 'applications' / 'agent-hub.desktop'
    entry.parent.mkdir(parents=True)
    entry.write_text('[Desktop Entry]\nType=Application\nName=Agent Hub\nIcon=agent-hub\n')
    assert app.refresh_desktop_entry() is True
    assert 'Name=Mona' in entry.read_text()
    assert app.refresh_desktop_entry() is False                         # already current: nothing to do


# ------------------------------------------------------------------ notes
def test_several_notes_with_projects_tags_links_and_conflicts(hub):
    handle, api = hub
    api.call('PUT', '/api/v1/todo/notes', {'notes': 'old single notes page'})
    notes = api.get('/api/v1/notes')['notes']
    assert notes[0]['title'] == 'Notes' and notes[0]['pinned']               # the old page became the first note
    a = api.post('/api/v1/notes', {'title': '', 'body': '# Outline\nIntro', 'project': 'p1', 'tags': ['#Article', 'draft']})
    assert a['title'] == 'Outline' and a['tags'] == ['article', 'draft']
    api.post('/api/v1/notes', {'title': 'Group meeting', 'body': 'calibration', 'event': 'ev1'})
    assert [n['title'] for n in api.get('/api/v1/notes?project=p1')['notes']] == ['Outline']
    assert [n['title'] for n in api.get('/api/v1/notes?q=calibration')['notes']] == ['Group meeting']
    assert [n['title'] for n in api.get('/api/v1/notes?event=ev1')['notes']] == ['Group meeting']
    assert api.get('/api/v1/notes?tag=draft')['notes'][0]['id'] == a['id']
    assert 'article' in api.get('/api/v1/notes')['tags']
    # two devices: the second one, still on the old version, is refused with the current note
    phone = api.call('PUT', f"/api/v1/notes/{a['id']}", {'body': 'from the phone', 'base': a['version']})
    err = api.call('PUT', f"/api/v1/notes/{a['id']}", {'body': 'from the PC', 'base': a['version']}, expect=409)
    assert 'from the phone' in json.dumps(err)
    assert api.call('PUT', f"/api/v1/notes/{a['id']}", {'body': 'from the PC'})['body'] == 'from the PC'
    assert phone['version'] != a['version']
    # the migrated note keeps the to-do window's Notes page in step
    first = api.get('/api/v1/notes')['notes'][-1] if False else next(n for n in api.get('/api/v1/notes')['notes'] if n['title'] == 'Notes')
    api.call('PUT', f"/api/v1/notes/{first['id']}", {'body': 'edited in the new notes'})
    assert api.get('/api/v1/todo/notes')['notes'] == 'edited in the new notes'
    # archive and delete
    api.call('PUT', f"/api/v1/notes/{a['id']}", {'archived': True})
    assert a['id'] not in [n['id'] for n in api.get('/api/v1/notes')['notes']]
    assert a['id'] in [n['id'] for n in api.get('/api/v1/notes?archived=1')['notes']]
    api.call('DELETE', f"/api/v1/notes/{a['id']}")
    api.get(f"/api/v1/notes/{a['id']}", expect=404)


def test_notes_page_tasks_and_events_open_their_note():
    notes = (WEB / 'js' / 'notes.js').read_text(encoding='utf8')
    assert 'export async function openLinkedNote' in notes and 'notes-tabs' in notes
    assert "openLinkedNote('task'" in (WEB / 'js' / 'todo.js').read_text(encoding='utf8')
    assert "openLinkedNote('event'" in (WEB / 'js' / 'calendar.js').read_text(encoding='utf8')


# ------------------------------------------------------------------ mail
def test_mail_accounts_from_the_web_and_replies_from_the_address_written_to(hub, monkeypatch):
    handle, api = hub
    presets = api.get('/api/v1/mail/presets')
    assert any(p['key'] == 'gmail' for p in presets['presets'])
    a = api.post('/api/v1/mail/accounts', {'address': 'me@example.org', 'preset': 'fastmail', 'password': 'app-pass',
                                           'aliases': 'info@example.org, me@example.org, bad', 'display_name': 'Me'})
    assert a['account']['aliases'] == ['info@example.org'] and 'password' not in json.dumps(a)
    b = api.post('/api/v1/mail/accounts', {'address': 'work@example.org', 'preset': 'custom',
                                           'imap': {'host': 'imap.example.org', 'port': 993, 'security': 'ssl'},
                                           'smtp': {'host': 'smtp.example.org', 'port': 587, 'security': 'starttls'}})
    assert len(api.get('/api/v1/mail/accounts')['accounts']) == 2                       # several accounts
    api.call('PATCH', f"/api/v1/mail/accounts/{b['account']['id']}", {'aliases': ['lab@example.org'], 'password': 'x'})
    assert api.get('/api/v1/mail/accounts')['accounts'][1]['aliases'] == ['lab@example.org']
    api.call('POST', '/api/v1/mail/accounts', {'address': 'x@example.org', 'kind': 'gmail'}, expect=400)
    # the connection test reports, never raises
    r = api.post('/api/v1/mail/accounts/test', {'address': 'me@example.org', 'preset': 'custom',
                                                'imap': {'host': '127.0.0.1', 'port': 9, 'security': 'none'},
                                                'password': 'app-pass'})
    assert r['ok'] is False and 'app-pass' not in r['error']
    api.call('DELETE', f"/api/v1/mail/accounts/{b['account']['id']}")
    assert len(api.get('/api/v1/mail/accounts')['accounts']) == 1
    # a reply goes out from the address the message was written to
    from agent_hub.organizer.mail import build_mime, reply_draft
    acc = api.get('/api/v1/mail/accounts')['accounts'][0]
    msg = {'from': 'Prof <prof@example.org>', 'to': 'Info <info@example.org>', 'cc': '', 'subject': 'Question',
           'body': 'Hello', 'message_id': '<1@x>', 'references': '', 'date': ''}
    d = reply_draft(msg, 'Thanks', acc)
    assert d['from'] == 'info@example.org'
    mime = build_mime(acc, {'draft': dict(d, to=['prof@example.org'], attachments=[])})
    assert 'info@example.org' in mime['From'] and 'Me' in mime['From']
    # a forwarded copy (Delivered-To) counts too; a stranger's address never becomes the sender
    d2 = reply_draft(dict(msg, to='list@example.net', delivered_to='info@example.org'), 'x', acc)
    assert d2['from'] == 'info@example.org'
    assert 'me@example.org' in build_mime(acc, {'draft': {'to': ['a@example.net'], 'from': 'evil@example.net',
                                                          'attachments': []}})['From']
    assert reply_draft(dict(msg, to='someone@example.net'), 'x', acc)['from'] == 'me@example.org'


# ------------------------------------------------------------------ chat details
def test_no_price_for_subscriptions_and_icons_instead_of_dots():
    chat = (WEB / 'js' / 'chat.js').read_text(encoding='utf8')
    assert 'function subscription(m)' in chat and 'included in your plan' in chat
    assert 'providerIcon(' in chat
    usage = (WEB / 'js' / 'usage.js').read_text(encoding='utf8')
    assert 'export function providerIcon' in usage


def test_agents_read_their_context_fresh_each_turn(tmp_path):
    from agent_hub.engine.backends import CliBackend
    ctx = tmp_path / 'ctx.md'
    ctx.write_text('Routing profile: Manual')
    loop = SimpleNamespace()
    b = CliBackend(loop, 'claude-code', 'claude', tmp_path, tmp_path / 's.json', roots=[], full=False,
                   read_only=True, system_append=ctx)
    assert 'Manual' in ' '.join(b.build())
    ctx.write_text('Routing profile: Balanced')
    args = b.build()
    assert 'Balanced' in ' '.join(args) and 'Manual' not in ' '.join(args)
    b.tier_args = ['--model', 'sonnet']
    assert b.build()[-2:] == ['--model', 'sonnet']
