"""0.14 — export the settings to a file and import it (no personal data, no secrets, no permissions)."""
from __future__ import annotations

import json

import pytest

from engine_helpers import Api, install_fake
from test_web_ui import _browser


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


PERSONAL = {'remote_url': 'https://myserver.example.org', 'serve_hosts': ['myserver.example.org'],
            'extra_folders': ['/srv/example/private'], 'zotero_library_id': '12345', 'repos_root': '/srv/example/github'}
PERMISSIONS = {'full_access': True, 'always_rules': [{'tool': 'Bash', 'pattern': 'rm -rf *'}], 'code_remote': False}


def test_export_leaves_out_personal_data_secrets_and_permissions(hub):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', dict(PERSONAL, routing_profile='eco', code_tab_size=2, theme_name='mona-night',
                                             full_access=True))
    api.call('PUT', '/api/v1/newspaper/settings', {'papers': 5, 'contact_email': 'me@example.org', 'keywords': ['secret topic'],
                                                   'library_proxy': 'https://proxy.example.org/login?url=', 'printer': 'EPSON',
                                                   'print_color': False})
    data = api.get('/api/v1/settings/export')
    assert data['format'] == 'mona-settings' and data['settings']['routing_profile'] == 'eco'
    assert data['settings']['code_tab_size'] == 2 and data['settings']['theme_name'] == 'mona-night'
    for key in list(PERSONAL) + ['full_access', 'always_rules', 'code_remote', 'mode', 'first_run_done']:
        assert key not in data['settings'], key
    paper = data['newspaper']
    assert paper['papers'] == 5 and paper['print_color'] is False
    for key in ('contact_email', 'library_proxy', 'printer', 'keywords'):
        assert key not in paper, key
    text = json.dumps(data)
    assert 'example.org' not in text and 'secret topic' not in text and 'EPSON' not in text
    with_interests = api.get('/api/v1/settings/export?interests=1')
    assert with_interests['newspaper']['keywords'] == ['secret topic'] and 'contact_email' not in with_interests['newspaper']


def test_import_shows_the_changes_then_applies_them_and_never_permissions(hub):
    handle, api = hub
    data = {'format': 'mona-settings', 'version': 1, 'settings': dict(PERSONAL, **PERMISSIONS, routing_profile='performance',
                                                                      code_font_size=16, no_such_key=1),
            'newspaper': {'papers': 5, 'print_color': False, 'contact_email': 'other@example.org'}}
    preview = api.post('/api/v1/settings/import', {'data': data})
    assert preview['applied'] is False
    assert sorted(preview['settings']) == ['code_font_size', 'routing_profile']
    assert sorted(preview['newspaper']) == ['papers', 'print_color']
    assert api.get('/api/v1/settings')['routing_profile'] != 'performance'                 # nothing changed yet
    assert api.post('/api/v1/settings/import', {'data': data, 'apply': True})['applied'] is True
    conf = api.get('/api/v1/settings')
    assert conf['routing_profile'] == 'performance' and conf['code_font_size'] == 16
    assert conf['full_access'] is False and conf['always_rules'] == [] and conf['code_remote'] is True
    assert conf['remote_url'] == '' and conf['extra_folders'] == []
    paper = api.get('/api/v1/newspaper/settings')
    assert paper['papers'] == 5 and paper['print_color'] is False and not paper.get('contact_email')
    api.call('POST', '/api/v1/settings/import', {'data': {'some': 'file'}}, expect=400)


def test_export_and_import_in_the_browser(hub, tmp_path):
    handle, api = hub
    api.call('PUT', '/api/v1/settings', {'routing_profile': 'eco'})
    pw, browser = _browser()
    try:
        ctx = browser.new_context(accept_downloads=True, viewport={'width': 1280, 'height': 860})
        ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(handle.url + '/#/settings/general')
        page.wait_for_selector('.settings-page .fold-all', timeout=30000)                  # 0.19: sections fold
        page.click('.settings-page .fold-all')
        page.wait_for_selector('button:has-text("Export settings")', timeout=30000)
        with page.expect_download() as dl:
            page.click('button:has-text("Export settings")')
        saved = tmp_path / 'mona-settings.json'
        dl.value.save_as(saved)
        data = json.loads(saved.read_text())
        assert data['settings']['routing_profile'] == 'eco'
        data['settings']['routing_profile'] = 'performance'
        saved.write_text(json.dumps(data))
        page.set_input_files('.settings-page input[type=file][accept*=json]', str(saved))
        page.wait_for_selector('.overlay :text("Import 1 setting")', timeout=15000)
        assert 'routing_profile' not in page.inner_text('.overlay')                # the names Settings shows
        page.click('.overlay button:has-text("Import")')
        page.wait_for_selector('text=Settings imported', timeout=15000)
        assert api.get('/api/v1/settings')['routing_profile'] == 'performance'
        assert not errors, errors
    finally:
        browser.close()
        pw.stop()


def test_the_printing_page_shows_the_check_colour_and_buttons(hub):
    handle, api = hub
    pw, browser = _browser()
    try:
        page = browser.new_context(viewport={'width': 1280, 'height': 900}).new_page()
        page.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(handle.url + '/#/settings/newspaper')
        page.wait_for_selector('.settings-page .fold-all', timeout=30000)
        page.click('.settings-page .fold-all')
        page.wait_for_selector('.print-check h4:has-text("Printing check")', timeout=30000)
        text = page.inner_text('.print-check')
        for label in ('PDF', 'Printers found', 'Printer used', 'Refresh printers', 'Check again', 'Print a test page',
                      'Generate a test PDF', 'Print the latest edition now'):
            assert label in text, label
        assert 'Errno' not in text
        colour = page.locator('label.toggle:has-text("Colour")')
        colour.locator('.switch').click()
        api.wait(lambda: api.get('/api/v1/newspaper/settings')['print_color'] is False, timeout=15)   # saved
        page.click('button:has-text("Refresh printers")')
        page.wait_for_selector('.print-check h4', timeout=15000)
        assert not errors, errors
    finally:
        browser.close()
        pw.stop()
