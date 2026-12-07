#!/usr/bin/env python3
"""Screenshots of the web interface with sample data and a fake agent (no real account, no personal data).

    python tools/screenshots.py [--out docs/screenshots] [--only daily-paper,chat]

Desktop (1400×900) and iPhone (390×844) viewports, light and dark: chats, an approval card, calendar, to-do,
settings (server guide with the diagrams, devices with the pairing QR), and the Daily Paper (an edition of made-up
papers such as "Coherent control of Topic A in System B", from the recorded test responses: no network). Needs
``playwright`` and its Chromium.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'docs' / 'screenshots'))
    ap.add_argument('--only', default='', help='comma-separated names (e.g. daily-paper); default: every screenshot')
    args = ap.parse_args(argv)
    only = {n.strip() for n in args.only.split(',') if n.strip()}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='hub-shots-'))
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(Path.home() / '.cache' / 'ms-playwright'))
    os.environ['AGENT_HUB_DATA'] = str(tmp / 'data')
    os.environ['HOME'] = str(tmp / 'home')
    for name in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        os.environ[name] = str(tmp / name.lower())
    from agent_hub.engine.runner import start
    from engine_helpers import Api, install_fake, seed
    handle = start(detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local', 'interface': 'web'})
    data = seed(handle.engine, api)
    chat = data['chats'][0]['id']
    approval_chat = data['chats'][1]['id']
    api.post(f'/api/v1/chats/{approval_chat}/send', {'text': 'Commit the notes and push them'})
    api.wait(lambda: api.get(f'/api/v1/chats/{approval_chat}')['run']['approvals'])
    edition = seed_paper(handle, api)
    from playwright.sync_api import sync_playwright
    shots = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for scheme in ('light', 'dark'):
            for device, viewport, mobile in (('desktop', {'width': 1400, 'height': 900}, False),
                                             ('iphone', {'width': 390, 'height': 844}, True)):
                ctx = browser.new_context(viewport=viewport, device_scale_factor=2 if mobile else 1, is_mobile=mobile,
                                          has_touch=mobile, color_scheme=scheme)
                ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
                page = ctx.new_page()
                errors = []
                page.on('pageerror', lambda e, errors=errors: errors.append(str(e)))

                def snap(name, hash_, wait='.topbar', action=None):
                    if only and name not in only:
                        return
                    page.evaluate("document.querySelectorAll('.overlay').forEach((o) => o.remove())")  # an open dialog
                    page.goto(f'{handle.url}/{hash_}')
                    page.wait_for_selector(wait, timeout=15000)
                    page.wait_for_timeout(500)
                    if action:
                        action()
                        page.wait_for_timeout(400)
                    path = out / f'{device}-{scheme}-{name}.png'
                    page.screenshot(path=str(path))
                    shots.append(path)
                snap('chat', f'#/chat/{chat}', '.msg.assistant')
                snap('approval', f'#/chat/{approval_chat}', '.approval-card')
                snap('calendar', '#/calendar', '.cal-body > *')
                snap('todo', '#/todo', '.task')
                snap('settings-server', '#/settings/mode', 'text=Read the full guide',     # 0.7: the guide opens
                     action=lambda: (page.click('text=Read the full guide'), page.wait_for_selector('.guide .tab')))
                snap('settings-devices', '#/settings/devices', '.list-row',
                     action=lambda: (page.click('text=Pair a device'), page.wait_for_selector('.qr')))   # 0.7 label
                snap('daily-paper', f'#/paper/{edition}', '.edition .masthead',          # without earlier toasts
                     action=lambda: page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())"))
                if mobile:
                    snap('sidebar', f'#/chat/{chat}', '.menu-toggle', action=lambda: page.click('.menu-toggle'))
                if errors:
                    print(f'{device}/{scheme} page errors:', *errors, sep='\n  ')
                ctx.close()
        browser.close()
    handle.stop()
    print('\n'.join(str(p.relative_to(ROOT)) if ROOT in p.parents else str(p) for p in shots))
    return 0


def seed_paper(handle, api) -> str:
    """A Daily Paper edition from the recorded, generic test responses (made-up papers; nothing is downloaded)."""
    from agent_hub.engine import paper as paper_mod
    from agent_hub.newspaper import fulltext, net
    from newspaper_helpers import API_BACKEND, SETTINGS, FakeNet, fake_pages
    fake = FakeNet()
    fulltext._pages = fake_pages
    paper_mod.EngineHooks.client = lambda self, contact: net.Client(contact, transport=fake, sleep=lambda s: None)
    paper_mod.EngineHooks.api_key = lambda self, backend: 'sample-key'
    handle.engine.call(lambda: setattr(handle.engine, 'backends', list(handle.engine.backends) + [dict(API_BACKEND)]))
    api.call('PUT', '/api/v1/newspaper/settings', dict(SETTINGS, enabled=False))
    eid = api.post('/api/v1/newspaper/run')['edition']
    api.wait(lambda: api.get(f'/api/v1/newspaper/editions/{eid}')['status'] == 'ready', timeout=30)
    return eid


if __name__ == '__main__':
    sys.exit(main())
