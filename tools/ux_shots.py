#!/usr/bin/env python3
"""UX screenshots of the native and the web interface, light and dark, standalone and embedded in a host window,
with sample data and fake agents (no real account, no personal data).

    python tools/ux_shots.py --out DIR [--only native|web] [--scale 1,1.5,2]

Native (Qt, offscreen): main window, toolbar, sidebar, message box with the model picker open, usage popover,
every settings page, tab bar with running / waiting / error chats; also docked in a host main window.
Web (Playwright + Chromium): the same views at desktop size, at a narrow panel size (embedded) and on a phone.
Works on older checkouts too (missing parts are skipped), for before / after comparisons.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(os.environ.get('AGENT_HUB_SRC', ROOT / 'src'))
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / 'tests'))

FAKE = [{'key': 'pi', 'kind': 'pi', 'label': 'Pi (your own setup)', 'group': 'pi', 'tools': True,
         'executable': '/bin/false', 'note': 'your own Pi configuration'},
        {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True,
         'executable': '/bin/false', 'note': 'uses its own sign-in'},
        {'key': 'codex', 'kind': 'codex', 'label': 'Codex (ChatGPT)', 'group': 'openai', 'tools': True,
         'executable': '/bin/false', 'note': 'uses its own sign-in'},
        {'key': 'ollama:qwen3.5:0.8b', 'kind': 'ollama', 'label': 'Local · qwen3.5:0.8b', 'group': 'local',
         'tools': False, 'model': 'qwen3.5:0.8b', 'size': 1, 'note': 'free, runs on this computer'}]


KEEP = []


def isolate(tmp: Path):
    os.environ['AGENT_HUB_DATA'] = str(tmp / 'data')
    os.environ['HOME'] = str(tmp / 'home')
    os.environ['AGENT_HUB_NO_AUTO_REFRESH'] = '1'
    os.environ['PYTHON_KEYRING_BACKEND'] = 'keyring.backends.fail.Keyring'
    for name in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        os.environ[name] = str(tmp / name.lower())
    (tmp / 'home').mkdir(parents=True, exist_ok=True)


def sample_limits(root: Path):
    now = time.time()
    (root / 'limits.json').write_text(json.dumps({
        'anthropic': {'windows': {'five_hour': {'used': 0.42, 'resets_at': now + 7300, 'status': 'allowed',
                                                'window_s': 18000, 'observed': now - 180},
                                  'seven_day': {'used': 0.27, 'resets_at': now + 3 * 86400, 'status': 'allowed',
                                                'window_s': 604800, 'observed': now - 180}},
                      'source': 'reported by Anthropic (Claude Code rate-limit event)', 'observed': now - 180}}),
        encoding='utf8')


# ====================================================================== native
def native(out: Path, scales: list[float]):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QEventLoop, QPoint, QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow, QWidget
    app = QApplication.instance() or QApplication([])
    from agent_hub.core import HubCore
    from agent_hub.ui import theme
    shots = []

    def pump(ms=120):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def grab(widget, name):
        pump()
        path = out / f'{name}.png'
        widget.grab().save(str(path))
        shots.append(path)

    for scheme in ('light', 'dark'):
        theme.set_standalone(scheme)
        tmp = Path(tempfile.mkdtemp(prefix=f'hub-native-{scheme}-'))
        core = HubCore(tmp / 'hub')
        core.backends = [dict(b) for b in FAKE]
        core.backendsChanged.emit()
        sample_limits(core.root)
        p = core.store.add_project('Thesis') if hasattr(core.store, 'add_project') else None
        chats = []
        for title, state in (('Literature summary', 'done'), ('Fix the export script', 'running'),
                             ('Push the release', 'approval'), ('Plot the scans', 'error'), ('Plan the week', 'idle')):
            chat = core.store.new_chat(backend='claude-code', title=title)
            core.store.add_message(chat['id'], 'user', 'Summarise the three papers on graphene growth.')
            core.store.add_message(chat['id'], 'assistant', 'Here is a short summary of the three papers:\n\n'
                                   '- **Growth on copper** at low pressure gives large single-layer domains.\n'
                                   '- **Nickel** dissolves carbon and gives multilayer patches.\n'
                                   '- **Silicon carbide** gives wafer-scale films with steps.',
                                   model='Claude Code', backend='claude-code', group='anthropic',
                                   actual_model='claude-sonnet-5', duration_s=6.2)
            chats.append((chat['id'], state))
        from agent_hub.ui.window import HubWindow
        w = HubWindow(core)
        w.resize(1280, 820)
        w.show()
        hub = w.hub
        for cid, state in chats:
            hub.open_chat(cid)
        pump(300)
        for cid, state in chats:
            run = core.run_for(cid)
            if state in ('running', 'approval', 'error', 'done'):
                run.state = state
                run.unread = state == 'done'
                core.stateChanged.emit(cid, state)
        hub.open_chat(chats[0][0])
        pump(400)
        grab(w, f'native-{scheme}-main')
        bar = getattr(hub, 'topbar', None) or hub.findChild(QWidget, 'hubTopBar')
        if bar is not None:
            grab(bar, f'native-{scheme}-toolbar')
        if getattr(hub, 'tabs', None) is not None:
            grab(hub.tabs, f'native-{scheme}-tabs')
        side = getattr(hub, 'sidebar', None)
        if side is not None:
            grab(side, f'native-{scheme}-sidebar')
        panel = hub.panels.get(chats[0][0]) if hasattr(hub, 'panels') else None
        if panel is not None:
            model = panel.composer.model
            model.showPopup() if hasattr(model, 'showPopup') else None
            pump(300)
            popup = getattr(model, 'popup', None)
            grab(panel.composer, f'native-{scheme}-composer')
            if popup is not None and hasattr(popup, 'isVisible') and popup.isVisible():
                grab(popup, f'native-{scheme}-model-picker')
                popup.close()
            elif QApplication.activePopupWidget() is not None:
                grab(QApplication.activePopupWidget(), f'native-{scheme}-model-picker')
                QApplication.activePopupWidget().close()
        rings = getattr(hub, 'usage_rings', None)
        if rings is not None and rings.indicators:
            key = next(iter(rings.indicators))
            rings.open_details(key)
            pump(300)
            if rings.popover is not None:
                grab(rings.popover, f'native-{scheme}-usage-popover')
                rings.popover.close()
        from agent_hub.ui.settings_dialog import SettingsDialog
        d = SettingsDialog(core, w)
        d.resize(1000, 720)
        d.show()
        for i in range(d.nav.count()):
            d.nav.setCurrentRow(i)
            pump(150)
            name = d.nav.item(i).text().lower().replace(' & ', '-').replace(', ', '-').replace(' ', '-')
            grab(d, f'native-{scheme}-settings-{i:02d}-{name}')
        d.close()
        w.resize(760, 560)                    # small window
        pump(200)
        grab(w, f'native-{scheme}-small-window')
        for cid, _state in chats:             # nothing really runs: never ask "keep running?" on close
            core.run_for(cid).state = 'idle'
        w.hide()
        KEEP.append(w)                         # never destroyed before the process ends (worker threads)
        # docked in a host main window (embedded)
        try:
            from agent_hub.ui.window import HubDock
            host = QMainWindow()
            host.resize(1280, 800)
            central = QWidget()
            central.setStyleSheet('background: #808080;' if scheme == 'dark' else 'background: #E8E4DC;')
            host.setCentralWidget(central)
            dock = HubDock(core, host) if 'core' in HubDock.__init__.__code__.co_varnames else None
            if dock is not None:
                from PySide6.QtCore import Qt
                host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
                dock.setMinimumWidth(460)
                host.show()
                pump(500)
                grab(host, f'native-{scheme}-embedded')
                host.hide()
                KEEP.append(host)
        except Exception as exc:
            print('embedded native shot skipped:', exc)
        KEEP.append(core)
    return shots


# ====================================================================== web
def web(out: Path):
    from agent_hub.engine.runner import start
    from engine_helpers import Api, FakeAgent, seed
    handle = start(detect=False, ticker=False)
    engine = handle.engine
    engine.backend_factories['fake'] = FakeAgent
    backends = [dict(b, kind='fake') for b in FAKE]
    for b in backends:
        b['model'] = b.get('model', b['key'])
    try:
        from agent_hub import scheduler
        backends = [scheduler.describe(dict(b, kind=orig['kind'])) | {'kind': 'fake'} if hasattr(scheduler, 'describe')
                    else b for b, orig in zip(backends, FAKE)]
    except Exception:
        pass
    engine.call(lambda: setattr(engine, 'backends', backends))
    sample_limits(engine.root)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local', 'interface': 'web'})
    p1 = api.post('/api/v1/projects', {'name': 'Thesis'})
    c1 = api.post('/api/v1/chats', {'project': p1['id'], 'title': 'Literature summary', 'backend': 'claude-code'})
    api.post(f"/api/v1/chats/{c1['id']}/send", {'text': 'Summarise the three papers on graphene growth'})
    api.wait(lambda: (api.get(f"/api/v1/chats/{c1['id']}").get('run') or {}).get('state') == 'done')
    c2 = api.post('/api/v1/chats', {'title': 'Push the release', 'backend': 'claude-code'})
    api.post(f"/api/v1/chats/{c2['id']}/send", {'text': 'Commit the notes and push them'})
    api.wait(lambda: (api.get(f"/api/v1/chats/{c2['id']}").get('run') or {}).get('approvals'))
    c3 = api.post('/api/v1/chats', {'title': 'Long analysis', 'backend': 'claude-code'})
    api.post(f"/api/v1/chats/{c3['id']}/send", {'text': 'slow analysis please'})
    api.post('/api/v1/chats', {'title': 'Plan the week', 'backend': 'pi'})
    from playwright.sync_api import sync_playwright
    shots = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for scheme in ('light', 'dark'):
            for device, viewport, scale, mobile in (('desktop', {'width': 1400, 'height': 900}, 1, False),
                                                    ('panel', {'width': 460, 'height': 860}, 1, False),
                                                    ('zoom150', {'width': 933, 'height': 600}, 1.5, False),
                                                    ('zoom200', {'width': 700, 'height': 450}, 2, False),
                                                    ('iphone', {'width': 390, 'height': 844}, 2, True)):
                ctx = browser.new_context(viewport=viewport, device_scale_factor=scale, is_mobile=mobile,
                                          has_touch=mobile, color_scheme=scheme)
                ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
                page = ctx.new_page()
                errors = []
                page.on('pageerror', lambda e, errors=errors: errors.append(str(e)))

                def snap(name, hash_, wait='.topbar', action=None):
                    try:
                        page.goto(f'{handle.url}/{hash_}')
                        page.wait_for_selector(wait, timeout=15000)
                        page.wait_for_timeout(400)
                        if action:
                            action()
                            page.wait_for_timeout(400)
                        path = out / f'web-{device}-{scheme}-{name}.png'
                        page.screenshot(path=str(path))
                        shots.append(path)
                    except Exception as exc:
                        print(f'web {device}/{scheme}/{name} skipped: {str(exc)[:160]}')
                snap('chat', f"#/chat/{c1['id']}", '.msg.assistant')
                snap('approval', f"#/chat/{c2['id']}", '.approval-card')

                def open_picker():
                    for sel in ('.model-pill', '.composer select', '.model-select'):
                        if page.query_selector(sel):
                            page.click(sel)
                            return
                snap('model-picker', f"#/chat/{c1['id']}", '.msg.assistant', action=open_picker)

                def open_ring():
                    if page.query_selector('.ring'):
                        toggle = page.query_selector('.menu-toggle')
                        if toggle and toggle.is_visible():
                            toggle.click()
                            page.wait_for_timeout(300)
                        page.click('.ring')
                snap('usage-popover', f"#/chat/{c1['id']}", '.msg.assistant', action=open_ring)
                if device in ('desktop', 'iphone'):
                    for key in ('general', 'accounts', 'agents', 'routing', 'permissions', 'mode', 'skills',
                                'organizer', 'voice', 'updates', 'about', 'models', 'usage'):
                        snap('settings-' + key, f'#/settings/{key}', '.settings-page h2')
                if mobile:
                    snap('sidebar', f"#/chat/{c1['id']}", '.menu-toggle', action=lambda: page.click('.menu-toggle'))
                if errors:
                    print(f'{device}/{scheme} page errors:', *errors, sep='\n  ')
                ctx.close()
        browser.close()
    handle.stop()
    return shots


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--only', default='')
    ap.add_argument('--scale', default='1')
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(Path.home() / '.cache' / 'ms-playwright'))
    tmp = Path(tempfile.mkdtemp(prefix='hub-ux-'))
    isolate(tmp)
    shots = []
    if args.only in ('', 'web'):
        shots += web(out)
    if args.only in ('', 'native'):
        shots += native(out, [float(s) for s in args.scale.split(',')])
    print(f'{len(shots)} screenshots in {out}', flush=True)
    os._exit(0)                                 # Qt objects and worker threads are left to the process exit


if __name__ == '__main__':
    raise SystemExit(main())
