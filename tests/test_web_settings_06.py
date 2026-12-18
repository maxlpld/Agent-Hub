"""0.6 web settings: the Agents page has one card per agent with a collapsed Advanced part, the Skills page takes
anything pasted into "Add a skill" and shows the preview card (checklist for several skills) before installing."""
from __future__ import annotations

import os
from pathlib import Path

import pytest


def _browser():
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(Path.home() / '.cache' / 'ms-playwright'))
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception as exc:
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not installed: {exc}')


def test_web_agents_cards_and_skill_preview(tmp_path, monkeypatch):
    pytest.importorskip('playwright')
    browsers = os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or str(Path.home() / '.cache' / 'ms-playwright')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', browsers)
    (tmp_path / 'home' / '.claude').mkdir(parents=True)
    fx = tmp_path / 'fixture'
    for name in ('alpha', 'beta'):
        (fx / 'skills' / name).mkdir(parents=True)
        (fx / 'skills' / name / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: The {name} skill\n---\nx\n')
    (fx / 'skills' / 'beta' / 'run.sh').write_text('echo hi\n')
    from engine_helpers import Api, install_fake
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    pw, browser = _browser()
    try:
        ctx = browser.new_context(viewport={'width': 1200, 'height': 900})
        ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page = ctx.new_page()
        page.goto(f'{handle.url}/#/settings/accounts')                 # 0.24: the agent programs are accounts
        page.wait_for_selector('.agent-card')
        assert page.locator('.agent-card').count() == 2
        assert page.locator('.page-intro').inner_text().startswith('Your Claude and ChatGPT subscriptions')
        assert [x.strip() for x in page.locator('.agent-card h3').all_inner_texts()] == ['Claude Code', 'Codex']
        assert page.locator('.agent-card details.collapsible[open]').count() == 0          # Advanced: collapsed
        page.goto(f'{handle.url}/#/settings/code')
        page.wait_for_selector('details.collapsible summary:has-text("worktrees")', state='attached')
        statuses = page.locator('.agent-status').all_inner_texts()
        assert all(s in ('Not installed', 'Installed, not signed in', 'Installed and signed in') for s in statuses)
        page.goto(f'{handle.url}/#/settings/skills')
        page.wait_for_selector('textarea.skill-input')
        page.fill('textarea.skill-input', 'npx impeccable install')
        page.click('button:has-text("Preview")')
        page.wait_for_selector('.skill-add [role=status]:has-text("never run")')
        page.fill('textarea.skill-input', str(fx))
        page.click('button:has-text("Preview")')
        page.wait_for_selector('.skill-card')
        assert page.locator('.skill-choices input[type=checkbox]').count() == 2
        assert page.locator('.skill-card .files .script').count() == 1
        assert 'Pinned to' in page.locator('.skill-card').inner_text()
        page.locator('.skill-choices input[type=checkbox]').nth(1).uncheck()
        page.click('.skill-card button:has-text("Install")')
        page.wait_for_selector('.skill-row')
        assert [s['name'] for s in api.get('/api/v1/skills')['skills']] == ['alpha']
        ctx.close()
    finally:
        browser.close()
        pw.stop()
        handle.stop()


def test_a_slow_section_does_not_hold_back_the_ones_below(tmp_path, monkeypatch):
    """0.13.1: the sections of a settings page start at once; a slow check (Pi's router then, the accounts check now)
    never keeps the sections below it off the page until it finished."""
    pytest.importorskip('playwright')
    import time as _time
    browsers = os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or str(Path.home() / '.cache' / 'ms-playwright')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', browsers)
    from engine_helpers import Api, install_fake
    from agent_hub.engine.runner import start
    from agent_hub.engine import api as api_mod
    original = api_mod.Api.accounts

    def slow(self, q):
        _time.sleep(6)
        return original(self, q)
    monkeypatch.setattr(api_mod.Api, 'accounts', slow)
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    pw, browser = _browser()
    try:
        page = browser.new_context().new_page()
        page.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page.goto(f'{handle.url}/#/settings/accounts')
        page.wait_for_selector('h3:has-text("Available now")', timeout=4000, state='attached')
        assert page.locator('.agent-card').count() == 0                  # the accounts check is still running
    finally:
        browser.close()
        pw.stop()
        handle.stop()
