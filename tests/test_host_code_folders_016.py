"""0.16: inside a host (SPM Studio), the Code page lists the host's folders — scripts, personalisation, documents
… — to open in one click, also when the engine runs in another process (the host writes them next to the data)."""
from __future__ import annotations

from pathlib import Path

import pytest

from engine_helpers import Api


@pytest.fixture
def folders(tmp_path):
    out = {}
    for name in ('scripts', 'customization', 'documents'):
        p = tmp_path / 'spm' / name
        p.mkdir(parents=True)
        (p / 'readme.md').write_text('# ' + name)
        out[name] = p
    return out


def make_host(tmp_path, folders, labelled=True):
    from agent_hub import host as ah

    class H(ah.Host):
        name = 'spm'
        label = 'SPM Studio'
        contract = (1, 5)

        def data_dir(self):
            return tmp_path / 'data'

        def app_folders(self):
            return list(folders.values()) + [tmp_path / 'spm' / 'missing']

    if labelled:
        H.code_folders = lambda self: [{'name': 'Scripts', 'path': str(folders['scripts']), 'hint': 'your analysis scripts'},
                                       {'name': 'Personalisation', 'path': str(folders['customization'])},
                                       {'name': 'Documents', 'path': str(folders['documents'])}]
    return H()


def test_default_names_come_from_the_folders(tmp_path, folders):
    from agent_hub import host as ah
    h = make_host(tmp_path, folders, labelled=False)
    names = [f['name'] for f in h.code_folders()]
    assert names[:3] == ['Scripts', 'Customization', 'Documents']
    old = ah.current()
    try:
        ah.set_host(h)
        got = ah.code_folders_of(tmp_path / 'data')
        assert got['host'] == 'SPM Studio' and len(got['folders']) == 3              # the missing one is left out
    finally:
        ah._current = old


def test_the_code_page_lists_the_host_folders_and_opens_them(tmp_path, folders, monkeypatch):
    from agent_hub import host as ah
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    old = ah.current()
    ah.set_host(make_host(tmp_path, folders))
    assert (tmp_path / 'data' / 'engine' / 'host-folders.json').is_file()
    ah._current = old                    # the engine of another process: it reads the file the host wrote
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    try:
        api = Api(handle.url, handle.token())
        api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
        ov = api.get('/api/v1/code')
        assert ov['host'] == 'SPM Studio'
        assert [f['name'] for f in ov['host_folders']] == ['Scripts', 'Personalisation', 'Documents']
        assert ov['host_folders'][0]['hint'] == 'your analysis scripts'
        scripts = ov['host_folders'][0]['path']
        tree = api.get('/api/v1/code/tree?folder=' + scripts)
        assert any(e.get('name') == 'readme.md' for e in tree.get('entries', tree.get('items', [])))
        assert api.get('/api/v1/code/file?folder=' + scripts + '&path=readme.md')['content'] == '# scripts'
        # in the browser: the Code page shows them; one click opens the folder with its files
        from test_web_ui import _browser
        pw, browser = _browser()
        try:
            ctx = browser.new_context(viewport={'width': 1200, 'height': 800})
            ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
            page = ctx.new_page()
            page.goto(handle.url + '/#/code')
            page.wait_for_selector('.host-folder >> text=Personalisation')
            assert 'SPM Studio' in page.inner_text('.code-welcome')
            page.click('.host-folder >> text=Scripts')
            page.wait_for_selector('text=readme.md')
        finally:
            browser.close()
            pw.stop()
    finally:
        handle.stop()
