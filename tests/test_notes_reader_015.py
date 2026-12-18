"""0.15: the Notes page with files, in a real browser (Playwright + Chromium): import a PDF, the reader draws the
pages with selectable text, a selection becomes a highlight that is saved on the engine and shown again after a
reload, Ask Mona opens the note's chat next to the file, tools change the file with Undo, pictures and plain-text
notes open, formulas show in a chat-like preview, and the phone layout docks the selection menu. Skipped, with the
reason, only when Chromium for Playwright cannot run here (as the other web tests)."""
from __future__ import annotations

import io

import pytest

from engine_helpers import Api, install_fake
from test_web_ui import _browser
from test_notes_files_015 import sample_pdf, photo

pytest.importorskip('pypdf')


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local', 'default_backend': 'fake'})
    yield handle, api
    handle.stop()


def _page(browser, handle, api, width=1280, height=860, mobile=False):
    ctx = browser.new_context(viewport={'width': width, 'height': height}, has_touch=mobile, is_mobile=mobile)
    ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    return ctx, page, errors


def upload(api, name, data):
    return api.call('POST', f'/api/v1/notes/import?name={name}', raw=data, headers={'Content-Type': 'application/octet-stream'})


def select_text(page, selector):
    page.evaluate("""(sel) => {
      const spans = [...document.querySelectorAll(sel)].filter((s) => s.textContent.trim().length > 3);
      const r = document.createRange();
      r.selectNodeContents(spans[0]);
      const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
      spans[0].dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
    }""", selector)


def test_pdf_reader_highlight_ask_and_tools(served, tmp_path):
    handle, api = served
    note = upload(api, 'Paper.pdf', sample_pdf(3))
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api)
        page.goto(handle.url + f"/#/notes/{note['id']}")
        page.wait_for_selector('.pdf-page[data-page="1"] canvas', timeout=30000)
        page.wait_for_selector('.pdf-page[data-page="1"] .textLayer span', timeout=30000)
        assert page.locator('.pdf-page').count() == 3
        assert '/ 3' in page.inner_text('.pdf-bar')
        text = page.inner_text('.pdf-page[data-page="1"] .textLayer')
        assert 'Carbon capture' in text
        # the drawn page is not blank
        blank = page.evaluate("""() => { const c = document.querySelector('.pdf-page[data-page="1"] canvas');
          const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
          for (let i = 0; i < d.length; i += 4) if (d[i] < 128) return false; return true; }""")
        assert not blank
        # select a line, highlight it in green
        select_text(page, '.pdf-page[data-page="1"] .textLayer span')
        page.wait_for_selector('.pdf-sel-menu')
        page.click('.pdf-sel-menu .hl-dot.green')
        page.wait_for_selector('.pdf-page[data-page="1"] .pdf-hl.green')
        saved = api.wait(lambda: api.get(f"/api/v1/notes/{note['id']}").get('highlights'))
        assert saved[0]['color'] == 'green' and saved[0]['page'] == 1 and saved[0]['rects']
        x1, y1, x2, y2 = saved[0]['rects'][0]
        assert 0 < x1 < x2 < 600 and 0 < y1 < y2 < 850                     # PDF coordinates, not pixels
        page.screenshot(path=str(tmp_path / 'reader.png'))
        # zoom keeps the highlight on the words; a reload shows it again
        page.click('.pdf-zoom-tools button[aria-label="Zoom in"]')
        page.wait_for_function("() => document.querySelector('.pdf-zoom').textContent !== ''")
        page.reload()
        page.wait_for_selector('.pdf-page[data-page="1"] .pdf-hl.green', timeout=30000)
        # Ask Mona about a selection: the panel opens with the answer from the note's chat
        page.wait_for_selector('.pdf-page[data-page="1"] .textLayer span')
        select_text(page, '.pdf-page[data-page="1"] .textLayer span')
        page.wait_for_selector('.pdf-sel-menu')
        page.click('.pdf-sel-menu >> text=Explain')
        page.wait_for_selector('.ask-panel .ask-msg.user')
        page.wait_for_selector('.ask-panel .ask-msg.assistant >> text=Part 3 of the answer', timeout=20000)
        assert 'Explain this passage' in page.inner_text('.ask-panel .ask-msg.user')
        # a tool: delete page 2, then undo
        page.click('.note-toolbar >> text=Tools')
        page.click('.menu >> text=Delete pages…')
        page.fill('.tool-form input', '2')
        page.click('.dialog-actions >> text=Delete')
        page.wait_for_function("() => document.querySelectorAll('.pdf-page').length === 2", timeout=20000)
        page.click('.note-toolbar >> text=Tools')
        page.click('.menu >> text=Undo the last change')
        page.wait_for_function("() => document.querySelectorAll('.pdf-page').length === 3", timeout=20000)
        # find
        page.fill('.pdf-find', 'page 3')
        page.press('.pdf-find', 'Enter')
        page.wait_for_function("() => /1 of/.test(document.querySelector('.pdf-find-info').textContent)")
        # the reading position is kept for the next device
        assert api.wait(lambda: (api.get(f"/api/v1/notes/{note['id']}").get('position') or {}).get('page'), timeout=8)
        assert not [e for e in errors if 'favicon' not in e], errors
    finally:
        browser.close()
        pw.stop()


def test_import_pictures_text_and_phone_layout(served, tmp_path):
    handle, api = served
    img = upload(api, 'Photo.png', photo((800, 600)))
    txt = upload(api, 'log.txt', b'line one\nline two')
    pdf = upload(api, 'Paper.pdf', sample_pdf(2))
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api)
        page.goto(handle.url + '/#/notes')
        page.wait_for_selector('.proj-card >> text=Photo')                   # 0.24: Notes opens on its cards
        assert page.locator('.proj-card').count() >= 3
        # import through the start screen (file chooser)
        md = tmp_path / 'Ideas.md'
        md.write_text('# Ideas\n\nMeasure $T_c$ and CO2.', encoding='utf8')
        with page.expect_file_chooser() as fc:
            page.click('.home-choice:has-text("Import a file")')
        fc.value.set_files(str(md))
        page.wait_for_selector('.note-item >> text=Ideas')                    # the imported note opens
        assert page.locator('.note-item .note-kind').count() >= 3              # the list: an icon for files and text
        page.click('.note-item >> text=Ideas')
        page.click('.note-toolbar >> text=Preview')
        page.wait_for_selector('.note-rendered .math sub')                    # T_c with a subscript
        assert '<sub>2</sub>' in page.inner_html('.note-rendered')            # CO2
        # a picture opens and turns
        page.click('.note-item >> text=Photo')
        page.wait_for_selector('.note-image img')
        page.click('.note-image-view >> text=Rotate right')
        api.wait(lambda: api.get(f"/api/v1/notes/{img['id']}")['file']['rev'] == 2)
        # plain text
        page.click('.note-item >> text=log')
        page.wait_for_selector('.note-body.plain')
        assert page.input_value('.note-body.plain') == 'line one\nline two'
        ctx.close()
        # phone: the selection menu is docked at the bottom
        ctx, page, errors = _page(browser, handle, api, 390, 800, mobile=True)
        page.goto(handle.url + f"/#/notes/{pdf['id']}")
        page.wait_for_selector('.pdf-page[data-page="1"] .textLayer span', timeout=30000)
        width = page.evaluate("() => document.querySelector('.pdf-page').getBoundingClientRect().width")
        assert 300 < width <= 390                                             # fits the phone's width
        select_text(page, '.pdf-page[data-page="1"] .textLayer span')
        page.wait_for_selector('.pdf-sel-menu.docked')
        page.screenshot(path=str(tmp_path / 'phone.png'))
        assert not [e for e in errors if 'favicon' not in e], errors
    finally:
        browser.close()
        pw.stop()
