"""0.15: files in Notes — import Markdown, text, PDFs and pictures; read them back on any device; highlights and
the reading position (merged on the engine); the PDF and image tools with Undo; Ask Mona about a passage; the
agents' mona-notes tools; and the vendored PDF reader is served by the engine itself."""
from __future__ import annotations

import io
import json

import pytest

from engine_helpers import Api, install_fake

pypdf = pytest.importorskip('pypdf')
PIL = pytest.importorskip('PIL')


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


def sample_pdf(pages=3, text='Carbon capture with CO2') -> bytes:
    from agent_hub import doctools
    body = '\n'.join(f'# Page {i}\n\n{text} on page {i}.\n' + '\n' * 60 for i in range(1, pages + 1))
    data = doctools._simple_pdf(body, 'Sample')
    assert len(pypdf.PdfReader(io.BytesIO(data)).pages) >= pages
    return doctools.keep(data, list(range(1, pages + 1)))


def photo(size=(1600, 1200)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise(size, 50).convert('RGB').save(buf, 'PNG')
    return buf.getvalue()


def upload(api, name, data, extra=''):
    return api.call('POST', f'/api/v1/notes/import?name={name}{extra}', raw=data,
                    headers={'Content-Type': 'application/octet-stream'})


def test_import_markdown_text_pdf_and_pictures(hub):
    _, api = hub
    md = upload(api, 'Plan.md', '# Plan\n\nMeasure $T_c$.'.encode())
    assert md['kind'] == 'md' and md['body'].startswith('# Plan') and md['title'] == 'Plan'
    txt = upload(api, 'log.txt', 'line one\nline two'.encode())
    assert txt['kind'] == 'txt'
    kept = upload(api, 'raw.md', b'# keep me as a file', '&as=file')
    assert kept['kind'] == 'file'
    pdf = upload(api, 'Paper.pdf', sample_pdf())
    assert pdf['kind'] == 'file' and pdf['file']['mime'] == 'application/pdf' and pdf['title'] == 'Paper'
    png = upload(api, 'Photo.png', photo())
    assert png['file']['mime'] == 'image/png'
    data = api.get(f"/api/v1/notes/{pdf['id']}/file")
    assert data.startswith(b'%PDF')
    assert 'Carbon capture' in api.get(f"/api/v1/notes/{pdf['id']}/text")['text']
    assert api.get(f"/api/v1/notes/{md['id']}/file") == '# Plan\n\nMeasure $T_c$.'.encode()
    # search finds words inside the PDF; the list shows the file name and size
    hits = api.get('/api/v1/notes?q=capture')['notes']
    assert [n['id'] for n in hits] == [pdf['id']]
    assert 'Paper.pdf' in hits[0]['preview']
    # a new text note can be plain text
    plain = api.post('/api/v1/notes', {'title': 'Raw', 'body': 'no *markdown* here', 'kind': 'txt'})
    assert plain['kind'] == 'txt'


def test_highlights_and_reading_position_from_two_devices(hub):
    _, api = hub
    note = upload(api, 'Paper.pdf', sample_pdf())
    nid = note['id']
    one = api.post(f'/api/v1/notes/{nid}/highlights', {'add': {'page': 1, 'rects': [[56, 770, 300, 785]],
                                                               'text': 'Carbon capture', 'color': 'green'}})
    two = api.post(f'/api/v1/notes/{nid}/highlights', {'add': {'page': 2, 'rects': [[56, 700, 200, 712]],
                                                               'text': 'page 2', 'note': 'check this'}})
    assert len(two['highlights']) == 2 and one['highlights'][0]['color'] == 'green'
    hid = two['highlights'][1]['id']
    changed = api.post(f'/api/v1/notes/{nid}/highlights', {'change': {'id': hid, 'color': 'pink', 'note': 'done'}})
    assert changed['highlights'][1]['color'] == 'pink' and changed['highlights'][1]['note'] == 'done'
    # editing the note's own text meanwhile does not conflict with highlights
    full = api.get(f'/api/v1/notes/{nid}')
    api.call('PUT', f'/api/v1/notes/{nid}', {'body': 'my notes about it', 'base': full['version']})
    assert len(api.get(f'/api/v1/notes/{nid}')['highlights']) == 2
    pos = api.call('PUT', f'/api/v1/notes/{nid}/position', {'page': 2, 'zoom': 1.5, 'top': 0.4})
    assert pos['page'] == 2 and api.get(f'/api/v1/notes/{nid}')['position']['zoom'] == 1.5
    assert api.get('/api/v1/notes?q=done')['notes'][0]['id'] == nid            # comments are searchable
    left = api.post(f'/api/v1/notes/{nid}/highlights', {'remove': hid})
    assert len(left['highlights']) == 1


def test_pdf_tools_change_in_place_with_undo_or_make_new_notes(hub):
    _, api = hub
    note = upload(api, 'Paper.pdf', sample_pdf(4))
    nid = note['id']
    pages = lambda: len(pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{nid}/file'))).pages)
    out = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.delete', 'args': {'pages': '2-3'}})
    assert out['note']['versions'] == 1 and pages() == 2
    api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.rotate', 'args': {'angle': 90, 'pages': '1'}})
    assert pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{nid}/file'))).pages[0].rotation == 90
    api.post(f'/api/v1/notes/{nid}/undo')
    assert pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{nid}/file'))).pages[0].rotation == 0
    api.post(f'/api/v1/notes/{nid}/undo')
    assert pages() == 4
    api.call('POST', f'/api/v1/notes/{nid}/undo', {}, expect=400)                     # nothing older
    split = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.split', 'args': {'every': 2}})
    assert len(split['created']) == 2 and split['created'][0]['title'].endswith('(pages 1-2)')
    ext = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.extract', 'args': {'pages': '4,1'}})
    assert ext['created'][0]['kind'] == 'file'
    merged = api.post('/api/v1/notes/tools/merge', {'ids': [nid, ext['created'][0]['id']]})
    mid = merged['created'][0]['id']
    assert len(pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{mid}/file'))).pages) == 6
    text = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.text'})
    assert text['created'][0]['kind'] == 'txt' and 'page 3' in text['created'][0]['body']
    bad = api.call('POST', f'/api/v1/notes/{nid}/tool', {'op': 'pdf.delete', 'args': {'pages': '9'}}, expect=400)
    assert 'does not exist' in bad['error']
    locked = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.protect', 'args': {'password': 'pw'}})
    assert pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{nid}/file'))).is_encrypted
    assert locked['note']
    api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.unlock', 'args': {'password': 'pw'}})
    assert not pypdf.PdfReader(io.BytesIO(api.get(f'/api/v1/notes/{nid}/file'))).is_encrypted
    # highlights written into a copy as real PDF annotations
    api.post(f'/api/v1/notes/{nid}/highlights', {'add': {'page': 1, 'rects': [[56, 770, 300, 785]], 'note': 'key'}})
    ann = api.post(f'/api/v1/notes/{nid}/tool', {'op': 'pdf.annotate'})['created'][0]
    page = pypdf.PdfReader(io.BytesIO(api.get(f"/api/v1/notes/{ann['id']}/file"))).pages[0]
    assert [a.get_object()['/Subtype'] for a in page['/Annots']] == ['/Highlight']


def test_compress_pdf_and_image_tools(hub):
    _, api = hub
    from agent_hub import doctools
    big = upload(api, 'Scan.pdf', doctools.images_to_pdf([photo((2400, 1800)), photo((2400, 1800))]))
    before = big['file']['size']
    out = api.post(f"/api/v1/notes/{big['id']}/tool", {'op': 'pdf.compress', 'args': {'level': 'strong'}})
    assert out['note']['file']['size'] < before / 2 and 'smaller' in out['text']
    img = upload(api, 'Photo.png', photo())
    turned = api.post(f"/api/v1/notes/{img['id']}/tool", {'op': 'image.edit', 'args': {'rotate': 90, 'percent': 50}})
    info = doctools.image_info(api.get(f"/api/v1/notes/{img['id']}/file"))
    assert (info['width'], info['height']) == (600, 800) and turned['note']['versions'] == 1
    jpg = api.post(f"/api/v1/notes/{img['id']}/tool", {'op': 'image.convert', 'args': {'format': 'jpeg'}})
    assert jpg['created'][0]['file']['mime'] == 'image/jpeg'
    small = api.post(f"/api/v1/notes/{img['id']}/tool", {'op': 'image.compress', 'args': {'level': 'medium'}})
    assert small['note']['file']['name'] == 'Photo.jpg'
    pdf = api.post('/api/v1/notes/tools/merge', {'ids': [img['id'], jpg['created'][0]['id']]})
    assert pdf['created'][0]['file']['mime'] == 'application/pdf'
    md = api.post('/api/v1/notes', {'title': 'Report', 'body': '# Report\n\nCO2 levels rose.'})
    made = api.post(f"/api/v1/notes/{md['id']}/tool", {'op': 'text.pdf'})
    assert api.get(f"/api/v1/notes/{made['created'][0]['id']}/file").startswith(b'%PDF')
    tools = api.get('/api/v1/notes/tools')
    assert {'pdf.compress', 'image.convert', 'text.pdf'} <= {t['op'] for t in tools['tools']}
    assert tools['available']['pypdf']


def test_ask_mona_about_a_passage_uses_the_notes_chat(hub):
    handle, api = hub
    note = upload(api, 'Paper.pdf', sample_pdf())
    api.call('PUT', '/api/v1/settings', dict(api.get('/api/v1/settings'), default_backend='fake'))
    r = api.post(f"/api/v1/notes/{note['id']}/ask", {'question': 'Explain this', 'selection': 'Carbon capture with CO2',
                                                     'page': 1})
    chat = r['chat']
    api.wait(lambda: (api.get(f'/api/v1/chats/{chat}').get('run') or {}).get('state') in ('done', 'idle'), timeout=20)
    c = api.get(f'/api/v1/chats/{chat}')
    user = [m for m in c['messages'] if m['role'] == 'user'][0]
    assert user['content'] == 'Explain this'                           # the chat shows the question only …
    prompt = user.get('prompt') or ''
    assert 'Carbon capture with CO2' in prompt and note['id'] in prompt and 'page 1' in prompt   # … Mona gets the rest
    assert api.get(f"/api/v1/notes/{note['id']}")['chat'] == chat
    again = api.post(f"/api/v1/notes/{note['id']}/ask", {'question': 'Summarise the whole PDF'})
    assert again['chat'] == chat                                       # one chat per note


def test_agents_get_the_mona_notes_tools(hub, monkeypatch):
    handle, api = hub
    from agent_hub import notes_tools
    from agent_hub.engine import runner
    monkeypatch.setattr(runner, 'connect_local', lambda: {'url': handle.url, 'token': handle.token()})
    note = upload(api, 'Paper.pdf', sample_pdf())
    listed = notes_tools.handle_mcp({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})['result']['tools']
    assert {'note_read', 'note_tool', 'note_create', 'note_merge'} <= {t['name'] for t in listed}

    def tool(name, **args):
        res = notes_tools.handle_mcp({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                      'params': {'name': name, 'arguments': args}})['result']
        return res['isError'], res['content'][0]['text']
    err, text = tool('note_read', id=note['id'])
    assert not err and 'Carbon capture' in text
    err, text = tool('note_tool', id=note['id'], op='pdf.delete', args={'pages': '1'})
    assert not err and json.loads(text)['changed']['id'] == note['id']
    err, text = tool('note_create', title='Summary', body='CO2 capture works.')
    assert not err and api.get('/api/v1/notes?q=Summary')['notes']
    err, text = tool('note_tool', id=note['id'], op='pdf.delete', args={'pages': '99'})
    assert err and 'does not exist' in text
    setup = handle.engine.notes_setup()
    assert setup['name'] == 'mona-notes' and 'mcp__mona-notes' in setup['allowed']
    assert 'mona-notes' in json.loads(open(handle.engine.mcp_config('c1'), encoding='utf8').read())['mcpServers']


def test_pdf_reader_is_served_locally_with_the_right_types(hub):
    handle, api = hub
    import urllib.request
    for path, kind in (('/vendor/pdfjs/pdf.min.js', 'text/javascript'),
                       ('/vendor/pdfjs/pdf.worker.min.js', 'text/javascript'),
                       ('/vendor/pdfjs/wasm/openjpeg.wasm', 'application/wasm'),
                       ('/js/formula.js', 'text/javascript')):
        with urllib.request.urlopen(handle.url + path) as resp:
            assert resp.headers['Content-Type'].startswith(kind), path
    with urllib.request.urlopen(handle.url + '/') as resp:
        csp = resp.headers['Content-Security-Policy']
    assert "'wasm-unsafe-eval'" in csp and "worker-src 'self' blob:" in csp and 'http' not in csp.replace('https:', '')


def test_office_document_to_pdf_with_libreoffice(hub):
    import shutil
    if not (shutil.which('soffice') or shutil.which('libreoffice')):
        pytest.skip('LibreOffice is not installed here (the tool says so to the user instead)')
    _, api = hub
    doc = upload(api, 'Report.html', b'<h1>Report</h1><p>CO2 levels</p>')
    made = api.post(f"/api/v1/notes/{doc['id']}/tool", {'op': 'doc.pdf'})['created'][0]
    assert made['file']['name'] == 'Report.pdf'
    assert 'CO2 levels' in api.get(f"/api/v1/notes/{made['id']}/text")['text']


def test_office_to_pdf_without_libreoffice_says_what_to_install(monkeypatch):
    import shutil
    from agent_hub import doctools
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    monkeypatch.setattr(doctools.Path, 'is_file', lambda self: False)
    with pytest.raises(doctools.ToolError, match='LibreOffice'):
        doctools.office_to_pdf(b'x', 'a.docx')
