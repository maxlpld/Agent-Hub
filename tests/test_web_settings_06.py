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
        page.goto(f'{handle.url}/#/settings/agents')
        page.wait_for_selector('.agent-card')
        assert page.locator('.agent-card').count() == 3
        assert page.locator('.page-intro').inner_text().startswith('Agents are AI programs that use tools')
        assert [x.strip() for x in page.locator('.agent-card h3').all_inner_texts()] == ['Pi', 'Claude Code', 'Codex']
        assert page.locator('.agent-card details.collapsible[open]').count() == 0          # Advanced: collapsed
        assert page.locator('details.collapsible summary', has_text='worktrees').count() == 1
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
    """0.13.1: the sections of a settings page start at once; Pi's router check (slow on a busy computer) used to keep
    the worktree settings below it off the page until it finished."""
    pytest.importorskip('playwright')
    import time as _time
    browsers = os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or str(Path.home() / '.cache' / 'ms-playwright')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', browsers)
    from engine_helpers import Api, install_fake
    from agent_hub.engine.runner import start
    from agent_hub.engine import api as api_mod
    original = api_mod.Api.pi_router

    def slow(self, q):
        _time.sleep(6)
        return original(self, q)
    monkeypatch.setattr(api_mod.Api, 'pi_router', slow)
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    pw, browser = _browser()
    try:
        page = browser.new_context().new_page()
        page.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page.goto(f'{handle.url}/#/settings/agents')
        page.wait_for_selector('.agent-card')
        page.wait_for_selector('details.collapsible summary:has-text("worktrees")', timeout=3000)
        assert page.locator('text=Checking Pi').count() == 1            # the router check is still running
    finally:
        browser.close()
        pw.stop()
        handle.stop()
