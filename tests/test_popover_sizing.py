"""Section 5 of the UX patch: popups, popovers and menus never cut text. They wrap long text, keep a sensible
maximum width, size to their content and stay inside the screen, at 100 %, 150 % and 200 % scaling and in small
windows (native Qt, in a subprocess per scale factor; web, in Chromium at each device scale factor)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

NATIVE = textwrap.dedent('''
    import json, sys, time
    sys.path.insert(0, sys.argv[1])
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QApplication, QLabel, QMainWindow
    app = QApplication([])
    from agent_hub.core import HubCore
    from agent_hub.ui.model_picker import PickerPopup, place_on_screen
    from agent_hub.ui.usage_rings import UsagePopover
    core = HubCore(sys.argv[2])
    win = QMainWindow(); win.resize(420, 320); win.show()
    screen = app.primaryScreen().availableGeometry()
    out = {'screen': [screen.x(), screen.y(), screen.width(), screen.height()], 'ratio': app.devicePixelRatio()}
    long = ('A very long description of a model that would be cut in a narrow popover unless it wraps onto '
            'several lines, sized to its content and kept inside the screen at any scaling. ') * 2
    items = [{'label': 'Auto', 'short': 'Auto', 'tip': 'Chosen by task size', 'section': 'auto', 'icon': 'compare'},
             {'label': 'Pi (your own setup) with an unusually long name for this test', 'short': 'Pi', 'tip': long,
              'section': 'agents', 'icon': 'ai', 'color': '#8B6CEF'},
             {'label': 'Local · qwen3.5:0.8b', 'short': 'qwen3.5 0.8b', 'tip': long, 'section': 'local',
              'icon': 'laptop', 'color': '#4C8DF6'}]
    def check(widget, name, anchor):
        place_on_screen(widget, anchor, prefer_above=True)
        widget.show(); app.processEvents(); time.sleep(0.05); app.processEvents()
        g = widget.geometry()
        labels = []
        for lab in widget.findChildren(QLabel):
            if not lab.isVisible() or not lab.text():
                continue
            need = lab.heightForWidth(lab.width()) if lab.wordWrap() else lab.sizeHint().height()
            cut_h = need > lab.height() + 1
            cut_w = (not lab.wordWrap()) and lab.sizeHint().width() > lab.width() + 1
            if cut_h or cut_w:
                labels.append(lab.text()[:60])
        out[name] = {'geo': [g.x(), g.y(), g.width(), g.height()], 'cut': labels}
        widget.close()
    corner = QRect(screen.right() - 30, screen.bottom() - 20, 24, 18)        # an anchor in the bottom-right corner
    check(PickerPopup(items, 1, win), 'picker', corner)
    account = {'key': 'anthropic', 'group': 'anthropic', 'provider': '', 'label': 'Claude',
               'long': 'Claude subscription with a long name to test wrapping in the popover title'}
    pop = UsagePopover(core, account, win)
    pop._last_error = long
    pop.fill()
    check(pop, 'usage', corner)
    check(UsagePopover(core, account, win), 'usage-top-left', QRect(screen.x() + 2, screen.y() + 2, 10, 10))
    print(json.dumps(out))
    core.shutdown()
''')


@pytest.mark.parametrize('scale', ['1', '1.5', '2'])
def test_native_popovers_wrap_and_stay_on_screen(tmp_path, scale):
    pytest.importorskip('PySide6')
    script = tmp_path / 'pop.py'
    script.write_text(NATIVE, encoding='utf8')
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR=scale, AGENT_HUB_DATA=str(tmp_path / 'd'))
    done = subprocess.run([sys.executable, str(script), str(ROOT / 'src'), str(tmp_path / 'hub')],
                          capture_output=True, text=True, env=env, timeout=120)
    line = [l for l in done.stdout.splitlines() if l.startswith('{')]
    assert line, done.stderr[-2000:]
    out = json.loads(line[-1])
    sx, sy, sw, sh = out['screen']
    for name in ('picker', 'usage', 'usage-top-left'):
        x, y, w, h = out[name]['geo']
        assert x >= sx and y >= sy and x + w <= sx + sw and y + h <= sy + sh, (scale, name, out[name], out['screen'])
        assert w <= 440 + 40, (name, w)                        # a sensible maximum width
        assert not out[name]['cut'], (scale, name, out[name]['cut'])


def _browser():
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(Path.home() / '.cache' / 'ms-playwright'))
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception as exc:
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not installed: {exc}')


def test_web_popovers_menus_and_picker_never_cut_text(tmp_path, monkeypatch):
    pytest.importorskip('playwright')
    browsers = os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or str(Path.home() / '.cache' / 'ms-playwright')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', browsers)
    (tmp_path / 'home').mkdir()
    from engine_helpers import Api, install_fake
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    long = 'An unusually long description that must wrap inside the list instead of being cut off at the edge. ' * 2
    handle.engine.call(lambda: setattr(handle.engine, 'backends', [
        dict(b, description=long, section='agents' if b['tools'] else 'local') for b in handle.engine.backends] + [
        {'key': 'claude-code', 'kind': 'fake', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True,
         'description': long, 'section': 'agents', 'short': 'Claude Code'}]))
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    chat = api.post('/api/v1/chats', {'title': 'x', 'backend': 'fake'})
    pw, browser = _browser()
    check = '''(sel) => { const el = document.querySelector(sel); if (!el) return null;
        const r = el.getBoundingClientRect();
        const cut = [...el.querySelectorAll('*')].filter((n) => n.children.length === 0 && n.textContent.trim() &&
          n.scrollWidth > n.clientWidth + 1 && getComputedStyle(n).textOverflow !== 'ellipsis').map((n) => n.textContent.slice(0, 40));
        return { x: r.left, y: r.top, w: r.width, h: r.height, vw: innerWidth, vh: innerHeight,
                 overflowX: el.scrollWidth > el.clientWidth + 1, cut }; }'''
    try:
        for scale, viewport in ((1, (1280, 800)), (1.5, (853, 533)), (2, (640, 400)), (1, (380, 560))):
            ctx = browser.new_context(viewport={'width': viewport[0], 'height': viewport[1]}, device_scale_factor=scale)
            ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
            page = ctx.new_page()
            page.goto(f"{handle.url}/#/chat/{chat['id']}")
            page.wait_for_selector('.composer .model-pill')
            page.click('.composer .model-pill')
            page.wait_for_selector('.picker-row')
            res = page.evaluate(check, '.popover')
            assert res and res['x'] >= 0 and res['y'] >= 0 and res['x'] + res['w'] <= res['vw'] + 0.5 \
                and res['y'] + res['h'] <= res['vh'] + 0.5, (scale, viewport, res)
            assert not res['overflowX'] and not res['cut'], (scale, viewport, res)
            page.keyboard.press('Escape')
            page.click('.chat .topbar button[aria-label="More"]')      # a menu: wraps and stays inside too
            res = page.evaluate(check, '.menu')
            assert res and res['x'] >= 0 and res['x'] + res['w'] <= res['vw'] + 0.5 and not res['overflowX'], res
            ctx.close()
    finally:
        browser.close()
        pw.stop()
        handle.stop()


def test_monitor_sampler_survives_its_window(tmp_path, monkeypatch):
    """A monitoring thread still reading a slow sensor when its window is destroyed must not abort the program
    (seen in SPM Studio's test run: 'QThread: Destroyed while thread is still running')."""
    pytest.importorskip('PySide6')
    import time as _time
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from agent_hub import monitor
    from agent_hub.ui import widgets
    monkeypatch.setattr(monitor, 'sample', lambda base: (_time.sleep(2.0), {})[1])     # slower than the wait

    class Core:
        conf = {'monitor': True, 'monitor_interval_ms': 100}
        ai_conf = {}
        backends = [{'key': 'ollama:x', 'group': 'local'}]
    strip = widgets.MonitorStrip.__new__(widgets.MonitorStrip)
    widgets.QFrame.__init__(strip)
    strip.core, strip.sampler, strip._loaded = Core(), None, False
    sampler = widgets._Sampler(100, 'http://127.0.0.1:9')
    strip.sampler = sampler
    strip.destroyed.connect(lambda *_a, s=sampler: widgets._retire(s))
    sampler.start()
    _time.sleep(0.2)
    strip.deleteLater()
    app.processEvents()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sampler in widgets._RUNNING_SAMPLERS or sampler.isFinished()
    sampler.wait(5000)
    app.processEvents()
    assert sampler.isFinished()
