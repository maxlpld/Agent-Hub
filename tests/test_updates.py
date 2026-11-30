"""Section 6 of the UX patch: the Updates page of the standalone Agent Hub, with a mocked GitHub release (a local
HTTP server): version check, changelog, download with SHA-256 verification (a tampered wheel is refused), the pip /
pipx command; inside a host app the page shows the host's update action instead."""
from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

WHEEL = b'PK\x03\x04 fake wheel bytes for the update test'


@pytest.fixture
def release_server():
    files = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = files.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    base = f'http://127.0.0.1:{httpd.server_address[1]}'
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def publish(version='9.9.9', wheel=WHEEL, sums_for=WHEEL, notes='- Plain-language change\n- Another one'):
        name = f'agent_hub-{version}-py3-none-any.whl'
        files['/wheel/' + name] = wheel
        files['/SHA256SUMS.txt'] = f'{hashlib.sha256(sums_for).hexdigest()}  {name}\n'.encode()
        files['/latest'] = json.dumps({'tag_name': f'v{version}', 'body': notes, 'html_url': base + '/release',
                                       'assets': [{'name': name, 'browser_download_url': base + '/wheel/' + name},
                                                  {'name': 'SHA256SUMS.txt',
                                                   'browser_download_url': base + '/SHA256SUMS.txt'}]}).encode()
        return base + '/latest'
    yield publish
    httpd.shutdown()


def test_check_reports_a_newer_release_with_its_changelog(release_server):
    from agent_hub import updates
    url = release_server('9.9.9')
    r = updates.check(url)
    assert r['newer'] and r['version'] == '9.9.9' and 'Plain-language change' in r['notes'] and not r['error']
    assert r['wheel_name'] == 'agent_hub-9.9.9-py3-none-any.whl'
    assert not updates.check(release_server('0.0.1'))['newer']
    assert updates.check('http://127.0.0.1:9/nothing')['error'].startswith('Could not reach GitHub')
    assert updates.newer('0.10.0', '0.9.9') and not updates.newer('0.5.0', '0.5.0')


def test_download_verifies_the_checksum(release_server, tmp_path):
    from agent_hub import updates
    good = updates.check(release_server('9.9.9'))
    path = updates.download(good, tmp_path)
    assert path.read_bytes() == WHEEL and updates.sha256(path) == hashlib.sha256(WHEEL).hexdigest()
    bad = updates.check(release_server('9.9.8', wheel=WHEEL + b'tampered', sums_for=WHEEL))
    with pytest.raises(ValueError, match='Checksum mismatch'):
        updates.download(bad, tmp_path / 'bad')
    assert not list((tmp_path / 'bad').glob('*.whl'))                     # nothing kept, nothing installed


def test_install_command_uses_pipx_or_pip(monkeypatch, tmp_path):
    import sys
    from agent_hub import updates
    wheel = tmp_path / 'agent_hub-9.9.9-py3-none-any.whl'
    monkeypatch.setattr(sys, 'prefix', str(tmp_path / 'venv'))
    assert updates.install_command(wheel)[:4] == [sys.executable, '-m', 'pip', 'install']
    monkeypatch.setattr(sys, 'prefix', str(tmp_path / 'pipx' / 'venvs' / 'agent-hub'))
    monkeypatch.setattr(updates.shutil, 'which', lambda name: '/usr/bin/pipx' if name == 'pipx' else None)
    assert updates.install_command(wheel) == ['/usr/bin/pipx', 'install', '--force', str(wheel)]
    cmd = updates.restart_later()
    assert cmd[1:4] == ['-m', 'agent_hub.updates', '--wait-pid']
    assert cmd[cmd.index('--') + 1:][1:3] == ['-m', 'agent_hub']        # the new version starts after we exit


def test_native_updates_page_standalone_and_inside_a_host(release_server, monkeypatch):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from agent_hub import host, updates
    from agent_hub.core import HubCore
    from agent_hub.ui.updates_page import UpdatesPage
    url = release_server('9.9.9')
    monkeypatch.setattr(updates, 'API', url)
    core = HubCore()
    try:
        page = UpdatesPage(core, {'update_check_at_start': True})
        assert page.auto.isChecked() and page.check_btn is not None
        page._checked(updates.check(url))
        assert '9.9.9 is available' in page.status.text() and page.install_btn.isEnabled()
        assert 'Plain-language change' in page.notes.toPlainText()

        opened = []

        class Inside(host.Host):
            name, label, contract = 'host-app', 'Host App', (1, 2)

            def update_action(self):
                return {'label': 'Check for Host App updates', 'open': lambda parent: opened.append(1)}
        host.set_host(Inside())
        inside = UpdatesPage(core, {})
        assert 'comes with Host App' in inside.status.text() and inside.check_btn is None
        from PySide6.QtWidgets import QPushButton
        b = inside.findChild(QPushButton, 'hubHostUpdate')
        assert b.text() == 'Check for Host App updates'
        b.click()
        assert opened == [1]
    finally:
        core.shutdown()


def test_updates_api(release_server, tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from engine_helpers import Api
    from agent_hub import updates
    from agent_hub.engine.runner import start
    monkeypatch.setattr(updates, 'API', release_server('9.9.9'))
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    try:
        api = Api(handle.url, handle.token())
        r = api.get('/api/v1/updates/check')
        assert r['newer'] and r['current'] == updates.current_version()
        monkeypatch.setattr(updates, 'install', lambda wheel: (True, 'installed'))
        r = api.post('/api/v1/updates/install')
        assert r == {'ok': True, 'error': '', 'version': '9.9.9'}
        assert (handle.engine.root / 'updates' / 'agent_hub-9.9.9-py3-none-any.whl').exists()
    finally:
        handle.stop()
