"""0.14 — "Mona (automatic)" is Mona by day and Mona Night by night in Mona's own desktop app too.

The desktop app connects to the page like SPM Studio does, so the page believed it was inside a host app and used
the host's colours; Mona's own app gives none, and the page fell back to its Classic colours (warm paper by day,
brown and orange at night). Now only a host that gives colours counts, and the app tells the page whether the
system is light or dark."""
from __future__ import annotations

import json

import pytest

from engine_helpers import Api, install_fake
from test_web_ui import _browser

MONA_NIGHT_WINDOW = '#0E0E0E'
MONA_WINDOW = '#FFFFFF'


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


def _app_page(browser, url, token, theme: dict, scheme='light'):
    """The page as an app shows it: a fake Qt bridge answering token() and theme()."""
    ctx = browser.new_context(viewport={'width': 1100, 'height': 700}, color_scheme=scheme)
    ctx.add_init_script(f"""
      window.qt = {{ webChannelTransport: {{}} }};
      window.QWebChannel = function (transport, ready) {{
        ready({{ objects: {{ host: {{
          token: (cb) => cb({json.dumps(token)}),
          theme: (cb) => cb({json.dumps(json.dumps(theme))}),
        }} }} }});
      }};""")
    page = ctx.new_page()
    page.goto(url + '/#/chat')
    page.wait_for_selector('.sidebar .brand', timeout=30000)
    page.wait_for_timeout(400)
    return ctx, page


def _look(page):
    return page.evaluate("""() => ({ theme: document.documentElement.dataset.monaTheme,
      window: getComputedStyle(document.documentElement).getPropertyValue('--window').trim().toUpperCase() })""")


def test_mona_automatic_is_mona_night_at_night_in_monas_own_app(hub):
    handle, api = hub
    assert api.get('/api/v1/settings')['theme_name'] == ''                  # "Mona (automatic)" by default
    pw, browser = _browser()
    try:
        # the browser engine says light, the system (through the app) says dark: the app wins
        ctx, page = _app_page(browser, handle.url, api.token, {'system_dark': True}, scheme='light')
        assert _look(page) == {'theme': 'mona-night', 'window': MONA_NIGHT_WINDOW}
        ctx.close()
        ctx, page = _app_page(browser, handle.url, api.token, {'system_dark': False}, scheme='dark')
        assert _look(page) == {'theme': 'mona', 'window': MONA_WINDOW}
        ctx.close()
        ctx, page = _app_page(browser, handle.url, api.token, {}, scheme='dark')   # Qt cannot tell: the browser
        assert _look(page) == {'theme': 'mona-night', 'window': MONA_NIGHT_WINDOW}
        # Settings › Personalisation: no "follow the host" switch in Mona's own app
        page.goto(handle.url + '/#/settings/personalization')
        page.wait_for_selector('.theme-grid', timeout=30000)
        assert page.locator('text=Follow').count() == 0
        ctx.close()
    finally:
        browser.close()
        pw.stop()


def test_inside_spm_studio_automatic_still_follows_its_colours(hub):
    handle, api = hub
    pw, browser = _browser()
    try:
        host = {'window': '#123456', 'surface': '#123456', 'text': '#EEEEEE', 'dark': True}
        ctx, page = _app_page(browser, handle.url, api.token, host, scheme='light')
        look = _look(page)
        assert look['theme'] == 'host' and look['window'] == '#123456'
        ctx.close()
    finally:
        browser.close()
        pw.stop()


def test_a_browser_and_the_iphone_unchanged(hub):
    handle, api = hub
    pw, browser = _browser()
    try:
        for scheme, want in (('dark', MONA_NIGHT_WINDOW), ('light', MONA_WINDOW)):
            ctx = browser.new_context(color_scheme=scheme)
            ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
            page = ctx.new_page()
            page.goto(handle.url + '/#/chat')
            page.wait_for_selector('.sidebar .brand', timeout=30000)
            assert _look(page)['window'] == want
            ctx.close()
    finally:
        browser.close()
        pw.stop()


def test_the_app_reports_the_systems_light_or_dark():
    shell = (__import__('pathlib').Path(__file__).resolve().parents[1] / 'src' / 'agent_hub' / 'shell.py').read_text()
    assert "return {'system_dark': dark}" in shell and 'colorSchemeChanged.connect' in shell
