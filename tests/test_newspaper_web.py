"""Purrview in the web interface (Playwright + Chromium): the sidebar entry opens the view, an edition renders,
ratings / comments / star work, the phone-width layout fits, and Settings › Purrview saves and reloads.
Skipped, with the reason, only when Chromium for Playwright cannot run on this machine (as the other web tests)."""
from __future__ import annotations

import pytest

from engine_helpers import Api
from newspaper_helpers import API_BACKEND, FakeNet, SETTINGS, fake_generated_pages
from test_web_ui import _browser


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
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
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    api.call('PUT', '/api/v1/newspaper/settings', dict(SETTINGS))
    eid = api.post('/api/v1/newspaper/run')['edition']
    api.wait(lambda: api.get(f'/api/v1/newspaper/editions/{eid}')['status'] == 'ready', timeout=20)
    yield handle, api, eid
    handle.stop()


def _page(browser, handle, api, width=1280, height=860):
    ctx = browser.new_context(viewport={'width': width, 'height': height})
    ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(handle.url + '/')
    page.wait_for_selector('.sidebar .brand')
    return ctx, page, errors


def test_sidebar_entry_opens_the_edition_and_feedback_works(served):
    handle, api, eid = served
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api)
        item = page.locator('.nav-item[data-view="paper"]')
        assert item.count() == 1 and 'Purrview' in item.inner_text()
        assert item.locator('.icon svg').count() == 1                       # the line icon
        item.locator('.unread-dot').wait_for(timeout=10000)                 # the counts arrive after the sidebar
        assert item.locator('.unread-dot').count() == 1                     # an unread edition: a dot
        item.click()
        page.wait_for_selector('.edition .masthead >> text=Purrview')
        first = page.locator('.paper-article').first
        assert 'Coherent control of Topic A in System B' in first.inner_text()
        text = first.text_content()
        assert 'Commentary' in text and 'Main results' in text
        assert page.locator('.edition .sources li').count() >= 1
        key = first.get_attribute('data-article')
        base = f'/api/v1/newspaper/editions/{eid}/articles/{key}'
        first.locator('.rating').nth(0).locator('.star').nth(3).click()     # quality: 4 of 5
        first.locator('.rating').nth(1).locator('.star').nth(4).click()     # relevance: 5 of 5
        first.locator('.chip:has-text("Great pick")').click()
        first.locator('.comment-box textarea').fill('Please explain the setup more simply.')
        first.locator('.comment-box button:has-text("Send comment")').click()
        first.locator('.paper-article-actions button:has-text("Star")').click()

        def feedback():
            e = api.get(f'/api/v1/newspaper/editions/{eid}')
            return next(a for a in e['articles'] if a['key'] == key)
        api.wait(lambda: feedback()['star'] and feedback()['feedback'].get('comments'))
        fb = feedback()['feedback']
        assert fb['quality'] == 4 and fb['relevance'] == 5 and fb['tags'] == ['Great pick']
        assert fb['comments'][0]['text'] == 'Please explain the setup more simply.'
        page.wait_for_function("() => !document.querySelector('.nav-item[data-view=\"paper\"] .unread-dot')")
        assert not errors, errors
        ctx.close()
    finally:
        browser.close()
        pw.stop()


def test_phone_width_layout(served):
    handle, api, eid = served
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api, width=390, height=844)
        page.goto(handle.url + f'/#/paper/{eid}')
        page.wait_for_selector('.edition .masthead')
        overflow = page.evaluate("() => { const m = document.querySelector('.paper-main'); "
                                 "return [document.documentElement.scrollWidth, innerWidth, m.scrollWidth, m.clientWidth]; }")
        assert overflow[0] <= overflow[1] + 1 and overflow[2] <= overflow[3] + 1, overflow
        page.click('.topbar .menu-toggle')                                  # the sidebar is a drawer on a phone
        page.wait_for_selector('#app.drawer .nav-item[data-view="paper"]')
        assert page.locator('.paper-article').first.is_visible()
        assert not errors, errors
        ctx.close()
    finally:
        browser.close()
        pw.stop()


def test_settings_page_saves_and_reloads(served):
    handle, api, _eid = served
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api)
        page.goto(handle.url + '/#/settings/newspaper')
        page.wait_for_selector('.settings-page h2 >> text=Purrview')
        page.wait_for_selector('.settings-page .settings-fold[data-section="Writing notes"]')   # 0.19: sections fold
        page.click('.settings-page .fold-all')                                              # show all of them
        assert page.locator('.settings-page .settings-fold[data-section="Library access"]').count() == 1
        # 0.13.1: the sections load side by side (no longer one after the other), so wait for this one's text
        page.wait_for_selector('.settings-page :text("terms of use")', timeout=15000)
        assert 'terms of use' in page.inner_text('.settings-page')
        papers = page.locator('input[data-np="papers"]')
        papers.fill('4')
        papers.dispatch_event('change')
        api.wait(lambda: api.get('/api/v1/newspaper/settings')['papers'] == 4)
        page.reload()
        page.wait_for_selector('input[data-np="papers"]')
        assert page.input_value('input[data-np="papers"]') == '4'
        page.fill('.settings-search', 'magic mirror')                      # found by the settings search
        page.wait_for_selector('.search-results >> text=Magic Mirror feed')
        assert not errors, errors
        ctx.close()
    finally:
        browser.close()
        pw.stop()
