"""0.9.1: the app opens the web interface by default and the server when "My server" is chosen; install-desktop puts
a menu entry, app icons and a desktop shortcut in place; the release's Docker Compose file builds as published."""
from __future__ import annotations

import os
import re
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _args(**kw):
    return types.SimpleNamespace(connect=kw.get('connect'), native=kw.get('native', False), web=kw.get('web', False))


def test_web_interface_is_the_default(tmp_path):
    import json
    from agent_hub import settings
    from agent_hub.app import choose_interface
    assert settings.DEFAULTS['interface'] == 'web' and settings.load(tmp_path)['interface'] == 'web'
    (tmp_path / 'settings.json').write_text(json.dumps({'interface': 'something else'}), encoding='utf8')
    assert settings.load(tmp_path)['interface'] == 'web'
    (tmp_path / 'settings.json').write_text(json.dumps({'interface': 'native'}), encoding='utf8')
    assert settings.load(tmp_path)['interface'] == 'native'                     # a stored choice is kept
    assert choose_interface({}, _args()) == (True, None)
    assert choose_interface({'interface': 'web', 'mode': 'local'}, _args()) == (True, None)


def test_my_server_always_opens_the_server():
    from agent_hub.app import choose_interface
    conf = {'mode': 'remote', 'remote_url': 'https://myserver.tail1234.ts.net', 'interface': 'native'}
    # a stored "native" choice cannot reach a server: the server's interface opens
    assert choose_interface(conf, _args()) == (True, 'https://myserver.tail1234.ts.net')
    # an address alone (mode not remote) changes nothing, and an empty address is not a server
    assert choose_interface(dict(conf, mode='local'), _args()) == (False, None)
    assert choose_interface(dict(conf, remote_url=' '), _args()) == (False, None)


def test_explicit_flags_still_win():
    from agent_hub.app import choose_interface
    remote = {'mode': 'remote', 'remote_url': 'https://myserver.tail1234.ts.net'}
    assert choose_interface(remote, _args(native=True)) == (False, None)            # the native interface stays
    assert choose_interface({}, _args(connect='https://other.tail1234.ts.net')) == (True, 'https://other.tail1234.ts.net')
    assert choose_interface({'interface': 'native'}, _args()) == (False, None)
    assert choose_interface({'interface': 'native'}, _args(web=True)) == (True, None)


def test_install_desktop_entry_icons_and_shortcut(tmp_path, monkeypatch):
    from agent_hub import app
    home = tmp_path / 'home'
    (home / 'Desktop').mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))            # Path.home() on Windows
    monkeypatch.setattr(app, 'desktop_dir', lambda: home / 'Desktop')
    import shutil
    real_which = shutil.which
    monkeypatch.setattr(shutil, 'which', lambda name: None if name in (
        'gio', 'gtk-update-icon-cache', 'update-desktop-database') else real_which(name))
    assert app.install_desktop([]) == 0
    entry = home / '.local/share/applications/agent-hub.desktop'
    text = entry.read_text(encoding='utf8')
    assert 'Icon=agent-hub' in text and 'StartupWMClass=agent-hub' in text and '--native' not in text
    assert (home / '.local/share/icons/hicolor/scalable/apps/agent-hub.svg').is_file()
    for size in app.ICON_SIZES:
        png = home / f'.local/share/icons/hicolor/{size}x{size}/apps/agent-hub.png'
        assert png.is_file() and png.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', size
    shortcut = home / 'Desktop/agent-hub.desktop'
    assert shortcut.read_text(encoding='utf8') == text
    if os.name != 'nt':                                  # Windows has no executable bit
        assert shortcut.stat().st_mode & 0o111
    # without the shortcut
    shortcut.unlink()
    assert app.install_desktop(['--no-desktop-shortcut']) == 0
    assert not shortcut.exists()


def test_the_icon_files_ship_with_the_package():
    res = ROOT / 'src/agent_hub/resources'
    from agent_hub.app import ICON_SIZES
    assert all((res / f'agent-hub-{s}.png').is_file() for s in ICON_SIZES)
    assert '"resources/*.png"' in (ROOT / 'pyproject.toml').read_text(encoding='utf8')
    assert (res / 'agent-hub.svg').read_bytes() == (ROOT / 'src/agent_hub/web/src/img/agent-hub.svg').read_bytes()


def test_docker_compose_builds_as_published():
    """Compose fills in ${...} from the host's shell before the build, and pip refuses a wheel without its real
    file name: the published file must have neither problem."""
    text = (ROOT / 'packaging/docker-compose.yml').read_text(encoding='utf8').replace('@VERSION@', '1.2.3')
    assert 'AGENT_HUB_VERSION: "1.2.3"' in text                   # the build argument, written in by the release
    inline = text.split('dockerfile_inline: |', 1)[1].split('image:', 1)[0]
    assert not re.search(r'(?<!\$)\$\{?[A-Za-z_]', inline.replace('$$', '')), 'unescaped Compose variable'
    inline = inline.replace('$${AGENT_HUB_VERSION}', '1.2.3').replace('$$', '$')     # what Docker's build sees
    url = re.search(r'"(https://github\.com/[^"]+\.whl)"', inline).group(1)
    assert url.endswith('/v1.2.3/agent_hub-1.2.3-py3-none-any.whl')
    saved = re.search(r'curl -fsSL -o (\S+)', inline).group(1)
    assert Path(saved).name == Path(url).name                     # pip needs name-version-tags.whl
    assert f'pip install --no-deps {saved}' in inline
    assert '127.0.0.1:8765:8765' in text and '0.0.0.0' not in text.replace('serve', '')
    for doc in ('docs/INSTALL.md', 'docs/SERVER_MODE.md'):
        assert 'compose pull &&' not in (ROOT / doc).read_text(encoding='utf8'), doc     # nothing to pull


def test_native_window_offers_to_open_the_server(monkeypatch):
    """Choosing "My server" in the native settings offers to open the server's interface (standalone app only)."""
    import pytest
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.instance() or QApplication([])
    from agent_hub import core as core_mod
    monkeypatch.setattr(core_mod.scheduler, 'detect_backends', lambda *a, **k: [])
    core = core_mod.HubCore()
    try:
        from agent_hub.ui.window import HubWindow
        w = HubWindow(core)
        asked, started, quit_calls = [], [], []
        from agent_hub.ui import window as window_mod

        class FakeBox:
            StandardButton = QMessageBox.StandardButton

            @staticmethod
            def question(parent, title, text, *rest):
                asked.append(text)
                return QMessageBox.StandardButton.Yes
        monkeypatch.setattr(window_mod, 'QMessageBox', FakeBox)
        monkeypatch.setattr(w.hub, '_start_detached', lambda args: started.append(list(args)) or True)
        monkeypatch.setattr(window_mod, 'QApplication', type('FakeApp', (), {
            'instance': staticmethod(lambda: type('A', (), {'quit': staticmethod(lambda: quit_calls.append(1))})())}))
        core.conf['mode'], core.conf['remote_url'] = 'local', ''
        w.hub.offer_server_switch(('local', ''))
        assert asked == []                                                   # nothing changed: nothing asked
        core.conf['mode'], core.conf['remote_url'] = 'remote', 'https://myserver.tail1234.ts.net'
        w.hub.offer_server_switch(('remote', 'https://myserver.tail1234.ts.net'))
        assert asked == []                                                   # already the server before
        w.hub.offer_server_switch(('local', ''))
        assert len(asked) == 1 and 'https://myserver.tail1234.ts.net' in asked[0]
        assert started == [['-m', 'agent_hub', '--connect', 'https://myserver.tail1234.ts.net']] and quit_calls == [1]
        monkeypatch.undo()                                                    # the real Qt classes again
        w.close()
    finally:
        core.shutdown()
