"""The web interface in a headless browser (Playwright + Chromium) and in Qt WebEngine (the app window / SPM
Studio panel). Skipped, with the reason, only when the browser or Qt WebEngine cannot run on this machine."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]


def _default_browsers() -> str:
    """Playwright's own browser folder for this OS, fixed now — the fixtures change HOME afterwards."""
    if sys.platform == 'win32':
        return str(Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'ms-playwright')
    if sys.platform == 'darwin':
        return str(Path.home() / 'Library' / 'Caches' / 'ms-playwright')
    return str(Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'ms-playwright')


os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', _default_browsers())


def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('playwright is not installed (pip install playwright && playwright install chromium)')
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except Exception as exc:                                  # no Chromium downloaded on this machine
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not available: {str(exc).splitlines()[0]}')
    return pw, browser


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


def test_chat_send_reply_and_approval_in_the_browser(served):
    handle, api = served
    pw, browser = _browser()
    try:
        ctx = browser.new_context(viewport={'width': 1280, 'height': 800})
        ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(handle.url + '/')
        page.wait_for_selector('.sidebar .brand')
        page.keyboard.press('Control+n')
        page.wait_for_selector('.composer textarea')
        page.wait_for_selector('.chat .topbar h1 >> text=New chat')      # the new chat is open (not still loading)
        page.click('.composer .model-pill')                              # 0.5: the model picker is a pill + list
        page.click('.picker-row[data-key="fake"]')
        page.fill('.composer textarea', 'hello from the browser')
        page.keyboard.press('Enter')
        page.wait_for_selector('.msg.assistant .body >> text=Part 3 of the answer')
        page.fill('.composer textarea', 'now push it')
        page.keyboard.press('Enter')
        page.wait_for_selector('.approval-card')
        assert 'always asks' in page.inner_text('.approval-card')
        assert page.locator('.approval-card button:has-text("Always allow")').count() == 0   # outbound: no "always"
        page.click('.approval-card button:has-text("Allow")')
        page.wait_for_selector('.msg.assistant .body >> text=Pushed.')
        page.keyboard.press('Control+2')
        page.wait_for_selector('.cal-body > *')
        page.keyboard.press('Control+3')
        page.fill('input[aria-label="Quick add"]', 'Buy sample holders today #lab')
        page.keyboard.press('Enter')
        page.wait_for_selector('.task >> text=Buy sample holders')
        page.keyboard.press('Control+,')
        page.wait_for_selector('.settings-nav')
        page.click('.settings-nav >> text=Mode & server')                # 0.5: paired devices are in Mode & server
        page.click('text=Pair a new device')
        page.wait_for_selector('.code-big')
        assert not errors, errors
    finally:
        browser.close()
        pw.stop()


def test_phone_layout_pairing_and_drawer(served):
    handle, api = served
    pw, browser = _browser()
    try:
        code = api.post('/api/v1/devices/pairing', {'name': 'iPhone'})['code']
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.goto(f'{handle.url}/#pair={code}')                 # the QR code's link
        page.wait_for_selector('.sidebar .brand', state='attached', timeout=15000)
        assert page.locator('.sidebar').bounding_box()['x'] < 0          # the drawer is closed on a phone
        page.click('.menu-toggle')
        page.wait_for_timeout(400)
        assert page.locator('.sidebar').bounding_box()['x'] >= 0
        devices = api.get('/api/v1/devices')['devices']
        assert any(d['kind'] == 'paired' for d in devices)                # paired through the QR link
        manifest = page.evaluate("fetch('/manifest.webmanifest').then(r => r.json())")
        assert manifest['display'] == 'standalone' and any(i['sizes'] == '512x512' for i in manifest['icons'])
    finally:
        browser.close()
        pw.stop()


QT_EMBED = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import Qt, QCoreApplication, QTimer
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
from PySide6.QtWidgets import QApplication, QMainWindow
app = QApplication(['test'])
from agent_hub import host
class SPMLike(host.Host):
    name, label = 'spm', 'SPM-like host'
    def colors(self):
        return {'window': '#101418', 'surface': '#1b2026', 'text': '#e8eaed', 'accent': '#3b82f6'}
    def scientific_context(self):
        return 'scan: test.sxm 512x512'
host.set_host(SPMLike())
from agent_hub.shell import EngineLink, HubWebDock
main = QMainWindow(); main.resize(1400, 860)
from PySide6.QtWidgets import QLabel
central = QLabel('SPM Studio (scan view)'); central.setAlignment(Qt.AlignmentFlag.AlignCenter); main.setCentralWidget(central)
link = EngineLink().open()
dock = HubWebDock(link, main)
main.show()
out = {}
dock.ask('Explain this scan', send=False)               # asked before the page has loaded: queued, not lost
def probe():
    js = ("JSON.stringify({ui: !!document.querySelector('.sidebar, .panel'), host: document.documentElement.classList.contains('in-host'),"
          "accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),"
          "asked: (document.querySelector('.composer textarea') || {}).value || ''})")
    dock.web.page.runJavaScript(js, lambda r: out.update(json.loads(r or '{}')))
def finish():
    try:
        out['floating_before'] = dock.isFloating(); dock.detach(show=False); out['floating'] = dock.isFloating()
        dock.redock(); out['docked_again'] = not dock.isFloating()
        dock.toggle(); out['hidden'] = not dock.is_open(); dock.toggle(); out['shown'] = dock.is_open()
        main.screen().grabWindow(main.winId()).save(sys.argv[2])
        print('RESULT', json.dumps(out), flush=True)
    finally:
        link.close(); app.quit()
QTimer.singleShot(9000, probe); QTimer.singleShot(11000, finish)
app.exec()
'''


def test_embedded_in_a_host_window_with_qt_webengine(tmp_path):
    """SPM Studio embedding: the docked panel shows the same interface with the host theme, detach / re-dock."""
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except ImportError:
        pytest.skip('Qt WebEngine is not installed (PySide6-Addons)')
    import shutil
    script = tmp_path / 'embed.py'
    script.write_text(QT_EMBED)
    hub = tmp_path / 'data' / 'hub'
    hub.mkdir(parents=True)
    (hub / 'settings.json').write_text('{"first_run_done": true, "mode": "local"}')
    from agent_hub.store import Store                      # existing chats: the page first opens one of them
    store = Store(hub)
    for i in range(3):
        c = store.new_chat(title=f'Earlier chat {i}')
        store.add_message(c['id'], 'user', 'hello')
    xvfb = shutil.which('xvfb-run')                     # a virtual X server renders WebEngine like a desktop
    env = dict(os.environ, QT_QPA_PLATFORM='xcb' if xvfb else 'offscreen', AGENT_HUB_DATA=str(tmp_path / 'data'),
               QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox', QT_QUICK_BACKEND='software',
               LIBGL_ALWAYS_SOFTWARE='1')
    shot = ROOT / 'docs' / 'screenshots' / 'spm-embedded-panel.png' if os.environ.get('AGENT_HUB_SHOTS') else tmp_path / 'p.png'
    cmd = [sys.executable, str(script), str(ROOT / 'src'), str(shot)]
    if xvfb:
        cmd = [xvfb, '-a', '-s', '-screen 0 1400x900x24'] + cmd
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
    line = next((x for x in r.stdout.splitlines() if x.startswith('RESULT ')), '')
    if not line:
        if r.returncode < 0 or r.returncode == 133:
            pytest.skip('Qt WebEngine cannot render on this machine (no usable OpenGL in the offscreen platform): '
                        f'exit {r.returncode}')
        raise AssertionError(r.stdout[-2000:] + r.stderr[-2000:])
    import json
    out = json.loads(line[7:])
    assert out['ui'] and out['host'], out
    assert out['accent'] == '#3b82f6'                       # the host theme reached the page through the bridge
    assert out['floating'] and out['docked_again'] and not out['floating_before']
    assert out['hidden'] and out['shown']                   # the native dock's interface (toggle / is_open)
    assert out['asked'] == 'Explain this scan'               # a host's question reaches a new chat
