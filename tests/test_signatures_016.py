"""0.16: signing PDFs in Notes — signatures drawn or imported (a photo of one on paper becomes transparent), several
kept on the engine for every device, chosen from the Sign button as in Apple's Preview, placed on the page, written
into the PDF (upright on a turned page), with Undo; the agents can sign through mona-notes when asked."""
from __future__ import annotations

import io

import pytest

from engine_helpers import Api, install_fake
from test_notes_files_015 import sample_pdf, upload

pypdf = pytest.importorskip('pypdf')
from PIL import Image, ImageDraw  # noqa: E402


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


def scan_of_a_signature() -> bytes:
    im = Image.new('RGB', (800, 300), (246, 244, 240))                     # paper, not pure white
    ImageDraw.Draw(im).line([(60, 220), (250, 70), (420, 230), (700, 80)], fill=(20, 30, 90), width=10)
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=90)
    return buf.getvalue()


def images_on(pdf: bytes, page=0) -> int:
    return len(pypdf.PdfReader(io.BytesIO(pdf)).pages[page].images)


def test_signatures_are_kept_cleaned_and_shared(hub):
    _, api = hub
    s1 = api.call('POST', '/api/v1/signatures?name=Full', raw=scan_of_a_signature(), headers={'Content-Type': 'image/jpeg'})
    s2 = api.call('POST', '/api/v1/signatures?name=Initials', raw=scan_of_a_signature(), headers={'Content-Type': 'image/jpeg'})
    assert [s['name'] for s in api.get('/api/v1/signatures')['signatures']] == ['Full', 'Initials']
    png = Image.open(io.BytesIO(api.get(f"/api/v1/signatures/{s1['id']}/image")))
    assert png.mode == 'RGBA' and png.getpixel((0, 0))[3] == 0                    # the paper became transparent
    assert png.width < 800 and png.height < 300                                   # cut to the ink
    assert png.getchannel('A').getextrema()[1] == 255
    api.call('PUT', f"/api/v1/signatures/{s2['id']}", {'name': 'Short'})
    api.call('DELETE', f"/api/v1/signatures/{s2['id']}")
    assert [s['name'] for s in api.get('/api/v1/signatures')['signatures']] == ['Full']
    empty = io.BytesIO()
    Image.new('RGB', (200, 100), 'white').save(empty, 'PNG')
    bad = api.call('POST', '/api/v1/signatures', raw=empty.getvalue(), headers={'Content-Type': 'image/png'}, expect=400)
    assert 'no signature' in bad['error']


def test_signing_writes_the_signature_into_the_pdf_with_undo(hub):
    _, api = hub
    sig = api.call('POST', '/api/v1/signatures?name=Me', raw=scan_of_a_signature(), headers={'Content-Type': 'image/jpeg'})
    note = upload(api, 'Contract.pdf', sample_pdf(2))
    before = api.get(f"/api/v1/notes/{note['id']}/file")
    assert images_on(before) == 0
    out = api.post(f"/api/v1/notes/{note['id']}/tool", {'op': 'pdf.sign', 'args': {'placements': [
        {'page': 2, 'rect': [300, 80, 500, 150], 'signature': sig['id']}]}})
    signed = api.get(f"/api/v1/notes/{note['id']}/file")
    assert out['note']['versions'] == 1 and images_on(signed, 1) == 1 and images_on(signed, 0) == 0
    assert 'Carbon capture' in pypdf.PdfReader(io.BytesIO(signed)).pages[1].extract_text()   # the text is kept
    api.post(f"/api/v1/notes/{note['id']}/undo")
    assert images_on(api.get(f"/api/v1/notes/{note['id']}/file"), 1) == 0
    bad = api.call('POST', f"/api/v1/notes/{note['id']}/tool", {'op': 'pdf.sign', 'args': {'placements': [
        {'page': 1, 'rect': [1, 1, 50, 50], 'signature': 'nope'}]}}, expect=400)
    assert 'signature' in bad['error']


def test_a_turned_page_gets_an_upright_signature():
    from agent_hub import doctools
    from agent_hub.organizer.signatures import clean_signature
    png, w, h = clean_signature(scan_of_a_signature())
    turned = doctools.rotate(doctools.text_to_pdf('Text', markdown=False), 90)
    out = doctools.stamp(turned, [{'page': 1, 'rect': [100, 300, 160, 500], 'png': png}])
    content = pypdf.PdfReader(io.BytesIO(out)).pages[0].get_contents().get_data().decode('latin-1')
    import re
    m = re.search(r'([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) cm\s*/Sig Do', content)
    assert [float(x) for x in m.groups()] == [0, 200, -60, 0, 160, 300]       # turned back by 90 degrees


def test_agents_can_list_signatures_and_sign(hub, monkeypatch):
    handle, api = hub
    from agent_hub import notes_tools
    from agent_hub.engine import runner
    monkeypatch.setattr(runner, 'connect_local', lambda: {'url': handle.url, 'token': handle.token()})
    sig = api.call('POST', '/api/v1/signatures?name=Me', raw=scan_of_a_signature(), headers={'Content-Type': 'image/jpeg'})
    note = upload(api, 'Form.pdf', sample_pdf(1))
    assert notes_tools.call_tool('signatures_list', {})[0]['id'] == sig['id']
    res = notes_tools.call_tool('note_tool', {'id': note['id'], 'op': 'pdf.sign', 'args': {'placements': [
        {'page': 1, 'rect': [350, 60, 520, 120], 'signature': sig['id']}]}})
    assert res['changed']['id'] == note['id']
    assert images_on(api.get(f"/api/v1/notes/{note['id']}/file")) == 1


def test_draw_choose_and_place_a_signature_in_the_browser(hub, tmp_path):
    from test_notes_reader_015 import _page
    from test_web_ui import _browser
    handle, api = hub
    note = upload(api, 'Contract.pdf', sample_pdf(1))
    pw, browser = _browser()
    try:
        ctx, page, errors = _page(browser, handle, api)
        page.goto(handle.url + f"/#/notes/{note['id']}")
        page.wait_for_selector('.pdf-page[data-page="1"] canvas', timeout=30000)
        # no signature yet: Sign › New signature…, draw it with the mouse
        page.click('.pdf-bar >> text=Sign')
        page.click('.menu >> text=New signature…')
        page.wait_for_selector('canvas.sig-pad')
        box = page.locator('canvas.sig-pad').bounding_box()
        page.mouse.move(box['x'] + 30, box['y'] + box['height'] * 0.7)
        page.mouse.down()
        for i in range(1, 12):
            page.mouse.move(box['x'] + 30 + i * 35, box['y'] + box['height'] * (0.7 - 0.4 * (i % 2)), steps=3)
        page.mouse.up()
        page.fill('.sig-dialog input[type=text]', 'Full signature')
        page.click('.dialog-actions >> text=Save')
        # placing mode: the signature appears on the page; move it and sign
        page.wait_for_selector('.sig-ghost img')
        g = page.locator('.sig-ghost').bounding_box()
        page.mouse.move(g['x'] + g['width'] / 2, g['y'] + g['height'] / 2)
        page.mouse.down()
        page.mouse.move(g['x'] + g['width'] / 2 - 120, g['y'] + g['height'] / 2 + 60, steps=5)
        page.mouse.up()
        page.screenshot(path=str(tmp_path / 'placing.png'))
        page.click('.sig-bar >> text=Sign here')
        api.wait(lambda: images_on(api.get(f"/api/v1/notes/{note['id']}/file")) == 1, timeout=20)
        assert [s['name'] for s in api.get('/api/v1/signatures')['signatures']] == ['Full signature']
        # the next time, the menu offers the saved signature with its picture
        page.wait_for_selector('.pdf-page[data-page="1"] canvas', timeout=30000)
        page.click('.pdf-bar >> text=Sign')
        page.wait_for_selector('.menu .menu-item >> text=Full signature')
        page.wait_for_selector('.menu .menu-item img.sig-thumb')
        assert not [e for e in errors if 'favicon' not in e], errors
    finally:
        browser.close()
        pw.stop()
