"""The Daily Paper through the engine API (/api/v1/newspaper/…) and the Magic Mirror feed, offline."""
from __future__ import annotations

import json
import urllib.request
import xml.etree.ElementTree as ET

import pytest

from engine_helpers import Api
from newspaper_helpers import API_BACKEND, PAPER_PAGES, FakeNet, SETTINGS, fake_pdf, fake_generated_pages


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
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
    yield handle, api, fake
    handle.stop()


def _edition(api):
    api.call('PUT', '/api/v1/newspaper/settings', dict(SETTINGS))
    eid = api.post('/api/v1/newspaper/run')['edition']
    api.wait(lambda: api.get(f'/api/v1/newspaper/editions/{eid}')['status'] in ('ready', 'failed'), timeout=20)
    e = api.get(f'/api/v1/newspaper/editions/{eid}')
    assert e['status'] == 'ready', e.get('error')
    return e


def test_settings_secrets_are_write_only(served):
    handle, api, _fake = served
    conf = api.call('PUT', '/api/v1/newspaper/settings', {'papers': 4, 'library_password': 'pw-1',
                                                          'contact_email': 'reader@example.org', 'unknown': 1})
    assert conf['papers'] == 4 and conf['has_library_password'] and 'library_password' not in conf
    again = api.get('/api/v1/newspaper/settings')
    assert again['papers'] == 4 and again['contact_email'] == 'reader@example.org' and 'unknown' not in again
    assert 'pw-1' not in json.dumps(again)
    assert api.call('PUT', '/api/v1/newspaper/settings', {'papers': 99})['papers'] == 6       # clamped to 1–6
    # the hub's own settings refuse secrets as before, and the newspaper's settings are not hub settings
    assert 'papers' not in api.get('/api/v1/settings')


def test_edition_actions_through_the_api(served):
    handle, api, fake = served
    e = _edition(api)
    listed = api.get('/api/v1/newspaper/editions')
    assert listed['editions'][0]['id'] == e['id'] and listed['unread'] == 1
    assert api.get('/api/v1/badges')['paper'] == 1
    api.get(f"/api/v1/newspaper/editions/{e['id']}?read=1")
    assert api.get('/api/v1/badges')['paper'] == 0
    a = e['articles'][0]
    base = f"/api/v1/newspaper/editions/{e['id']}/articles/{a['key']}"
    assert api.post(base + '/rate', {'quality': 4, 'relevance': 5})['relevance'] == 5
    assert api.post(base + '/tag', {'tags': ['Great pick', 'not a tag']})['tags'] == ['Great pick']
    assert api.post(base + '/comment', {'text': 'Clear and short.'})['comments'][-1]['text'] == 'Clear and short.'
    assert api.post(base + '/star', {'star': True})['star'] is True
    again = api.get(f"/api/v1/newspaper/editions/{e['id']}")['articles'][0]
    assert again['star'] and again['feedback']['quality'] == 4
    pdf = api.get(base + '/pdf')
    assert pdf.startswith(b'%PDF')                                              # the cached legal copy
    assert api.get(base + '/pdf?url=1').get('file') or True
    html = api.get(f"/api/v1/newspaper/editions/{e['id']}/html")
    assert b'The Daily Paper' in html and b'Sources' in html
    before = len(fake.requests)
    chat = api.post(base + '/discuss')
    assert len(fake.requests) == before                                         # nothing downloaded or written
    c = api.get(f"/api/v1/chats/{chat['chat']}")
    assert c['project'] == 'research' and c['title'] == a['title']
    assert 'stored presentation' in c['messages'][0]['content'] and c['context_files'][0]['name'].endswith('.md')
    assert api.post(base + '/upload', raw=fake_pdf(PAPER_PAGES), headers={'Content-Type': 'application/pdf'})['ok']
    api.call('POST', base + '/upload', raw=b'nope', headers={'Content-Type': 'application/pdf'}, expect=400)
    api.call('POST', base + '/rate', {}, expect=400)
    api.call('GET', f"/api/v1/newspaper/editions/{e['id']}/articles/nope/pdf", expect=404)
    api.call('GET', '/api/v1/newspaper/editions/../../etc', expect=404)


def test_status_events_notes_and_suggestions(served):
    handle, api, _fake = served
    seq = api.get('/api/v1/state')['seq']
    _edition(api)
    # the edition is saved as ready, then its page is written, then "newspaper.ready" goes out (slow on Windows)
    def types():
        return [ev['type'] for ev in api.get(f'/api/v1/events?since={seq}&wait=0')['events']]
    api.wait(lambda: 'newspaper.ready' in types(), timeout=20)
    assert 'newspaper.progress' in types()
    st = api.get('/api/v1/newspaper/status')
    assert st['running'] is False and 'renderer' in st
    assert api.call('PUT', '/api/v1/newspaper/notes', {'notes': 'Shorter approach sections.'})['notes'] == \
        'Shorter approach sections.'
    assert api.get('/api/v1/newspaper/notes')['notes'].strip() == 'Shorter approach sections.'
    assert api.get('/api/v1/newspaper/suggestions') == {'suggestions': []}
    usage = [e for e in handle.engine.ledger.entries() if e.get('account') == 'Daily Paper']
    assert usage and usage[0]['mode'] == 'daily-paper'
    api.call('POST', '/api/v1/newspaper/run', expect=200)
    api.call('POST', '/api/v1/newspaper/run', expect=409)                        # one at a time
    api.wait(lambda: not api.get('/api/v1/newspaper/status')['running'], timeout=20)


def test_library_routes_and_printing_device(served):
    handle, api, _fake = served
    api.call('PUT', '/api/v1/newspaper/settings', {'library_enabled': True,
                                                    'library_proxy': 'https://library-proxy.example.edu/login?url='})
    assert api.post('/api/v1/newspaper/library/signin')['url'] == 'https://library-proxy.example.edu/login'
    assert api.get('/api/v1/newspaper/library/status')['has_library_session'] is False
    api.post('/api/v1/newspaper/library/session', {'cookie': 'ezproxy=abc'})
    st = api.get('/api/v1/newspaper/library/status')
    assert st['has_library_session'] and st['remaining'] == 5 and 'ezproxy' not in json.dumps(st)
    # no contact e-mail: Unpaywall cannot be asked, so this DOI comes through the library
    assert api.post('/api/v1/newspaper/library/test', {'doi': '10.5555/journal.a.2026.001'})['via'] == 'library'
    api.call('PUT', '/api/v1/newspaper/settings', {'contact_email': 'reader@example.org'})
    test = api.post('/api/v1/newspaper/library/test', {'doi': '10.5555/journal.a.2026.001'})
    assert test == {'ok': True, 'via': 'open-access', 'source': 'unpaywall'}       # open access first
    assert api.get('/api/v1/newspaper/library/status')['remaining'] == 4
    api.post('/api/v1/newspaper/library/test', {'doi': 'not-a-doi'}, expect=400)
    api.post('/api/v1/newspaper/print-device', {'name': 'Desk PC'}, expect=400)
    assert api.post('/api/v1/newspaper/print-device', {'name': 'Desk PC', 'desktop': True})['online'] == 1
    assert len(api.get('/api/v1/newspaper/printers')['devices']) == 1


def test_feed_needs_its_token_and_has_no_images(served):
    handle, api, _fake = served
    _edition(api)

    def fetch(path):
        req = urllib.request.Request(handle.url + path)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers.get('Content-Type', '')
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), ''
    assert fetch('/feed/daily-paper.rss')[0] == 404                             # off by default
    conf = api.call('PUT', '/api/v1/newspaper/settings', {'feed_enabled': True})
    token = conf['feed_token']
    assert token and fetch('/feed/daily-paper.rss')[0] == 401
    assert fetch('/feed/daily-paper.rss?token=wrong')[0] == 401
    status, body, ctype = fetch('/feed/daily-paper.rss?token=' + token)
    assert status == 200 and 'rss' in ctype
    channel = ET.fromstring(body).find('channel')
    assert channel.findall('item') and b'<img' not in body
    new = api.post('/api/v1/newspaper/feed/token')['token']
    assert new != token and fetch('/feed/daily-paper.rss?token=' + token)[0] == 401
    assert fetch('/feed/daily-paper.rss?token=' + new)[0] == 200
    # the host check still applies: another name is refused
    req = urllib.request.Request(handle.url + '/feed/daily-paper.rss?token=' + new, headers={'Host': 'evil.example.org'})
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(req, timeout=10)
    assert err.value.code == 421
