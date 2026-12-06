"""0.8: any file type for the assistant, upload cards, file paths and search, project files (instructions,
playbooks, templates, private values) with sharing, filling forms and spreadsheets, and watching for an answer.

All sample files are generated here with generic content (no personal data)."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from agent_hub import files as filemod
from agent_hub import fill as fillmod
from agent_hub.library import Library, export_zip, import_files, read_export

# ------------------------------------------------------------------------------------------ sample files
ODS_NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2" '
          'xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0" office:version="1.3"')
MANIFEST = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
            'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
            '<manifest:file-entry manifest:full-path="/" manifest:media-type="{mt}"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            '</manifest:manifest>')


def _odf(path: Path, mimetype: str, body: str):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(zipfile.ZipInfo('mimetype'), mimetype)
        z.writestr('META-INF/manifest.xml', MANIFEST.format(mt=mimetype))
        z.writestr('content.xml', f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ODS_NS}>'
                                  f'<office:body>{body}</office:body></office:document-content>')
    return path


def make_ods(path: Path) -> Path:
    cell = '<table:table-cell office:value-type="string"><text:p>{}</text:p></table:table-cell>'
    body = ('<office:spreadsheet><table:table table:name="Claim">'
            '<table:table-row>' + cell.format('Expense claim') + '</table:table-row>'
            '<table:table-row>' + cell.format('Name') + '<table:table-cell table:number-columns-repeated="3"/>'
            '</table:table-row>'
            '<table:table-row table:number-rows-repeated="4"><table:table-cell table:number-columns-repeated="5"/>'
            '</table:table-row>'
            '<table:table-row>' + cell.format('Total') +
            '<table:table-cell table:formula="of:=SUM([.B3:.B6])" office:value-type="float" office:value="0" '
            'calcext:value-type="float"><text:p>0</text:p></table:table-cell></table:table-row>'
            '</table:table><table:table table:name="Codes"><table:table-row>' + cell.format('30010') +
            '</table:table-row></table:table></office:spreadsheet>')
    return _odf(path, 'application/vnd.oasis.opendocument.spreadsheet', body)


def make_odt(path: Path) -> Path:
    body = ('<office:text><text:p>Order {{order.number}} — {{order.date}}</text:p>'
            '<text:p>Dear {{supplier.<text:span>name</text:span>}},</text:p>'
            '<table:table table:name="Items"><table:table-row><table:table-cell><text:p>No</text:p></table:table-cell>'
            '<table:table-cell><text:p>Item</text:p></table:table-cell></table:table-row>'
            '<table:table-row><table:table-cell><text:p>{{item.no}}</text:p></table:table-cell>'
            '<table:table-cell><text:p>{{item.name}} × {{item.qty}}</text:p></table:table-cell></table:table-row>'
            '</table:table><text:p>{{me.name}}</text:p></office:text>')
    return _odf(path, 'application/vnd.oasis.opendocument.text', body)


def make_docx(path: Path) -> Path:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('word/document.xml', f'<w:document {w}><w:body><w:p><w:r><w:t>Hello {{{{me.name}}}}</w:t></w:r></w:p>'
                                        f'<w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p></w:body></w:document>')
    return path


def make_xlsx(path: Path) -> Path:
    s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {s} {r}><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/sharedStrings.xml', f'<sst {s}><si><t>Amount</t></si></sst>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {s}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
                   '<c r="B1"><v>42.5</v></c></row></sheetData></worksheet>')
    return path


def make_form_pdf(path: Path) -> Path:
    """A one-page PDF with two text fields (``Text1`` labelled "Year", ``Text2`` labelled "Full name")."""
    objs = [
        '<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [4 0 R 5 0 R] /NeedAppearances true >> >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 6 0 R /Annots [4 0 R 5 0 R] '
        '/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>',
        '<< /Type /Annot /Subtype /Widget /FT /Tx /T (Text1) /TU (Year) /Rect [100 700 200 720] /P 3 0 R /V (2026) >>',
        '<< /Type /Annot /Subtype /Widget /FT /Tx /T (Text2) /TU (Full name) /Rect [100 660 300 680] /P 3 0 R >>',
    ]
    stream = b'BT /F1 12 Tf 50 780 Td (Sample declaration form) Tj ET'
    out = io.BytesIO()
    out.write(b'%PDF-1.4\n')
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f'{i} 0 obj\n{body}\nendobj\n'.encode())
    offsets.append(out.tell())
    out.write(f'6 0 obj\n<< /Length {len(stream)} >>\nstream\n'.encode() + stream + b'\nendstream\nendobj\n')
    xref = out.tell()
    out.write(b'xref\n0 7\n0000000000 65535 f \n')
    for off in offsets:
        out.write(f'{off:010d} 00000 n \n'.encode())
    out.write(f'trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    path.write_bytes(out.getvalue())
    return path


# ------------------------------------------------------------------------------------------ reading
def test_every_file_type_is_read_or_described(tmp_path):
    pytest.importorskip('pypdf')
    ods = filemod.extract(make_ods(tmp_path / 'claim.ods'))
    assert ods['kind'] == 'sheet' and ods['sheets'] == ['Claim', 'Codes']
    assert 'A2: Name' in ods['text'] and 'A1: 30010' in ods['text'] and '[sheet Codes]' in ods['text']
    odt = filemod.extract(make_odt(tmp_path / 'order.odt'))
    assert 'Order {{order.number}}' in odt['text'] and odt['kind'] == 'doc'
    assert 'Second paragraph' in filemod.extract(make_docx(tmp_path / 'letter.docx'))['text']
    xlsx = filemod.extract(make_xlsx(tmp_path / 'data.xlsx'))
    assert 'A1: Amount' in xlsx['text'] and 'B1: 42.5' in xlsx['text']
    pdf = filemod.extract(make_form_pdf(tmp_path / 'form.pdf'))
    assert pdf['pages'] == 1 and 'Sample declaration form' in pdf['text']
    fields = {f['name']: f for f in pdf['fields']}
    assert fields['Text1']['label'] == 'Year' and fields['Text1']['value'] == '2026'
    assert 'Text2 — label: Full name' in pdf['text']
    (tmp_path / 'notes.md').write_text('# Notes\nplain text')
    assert filemod.extract(tmp_path / 'notes.md')['text'].startswith('# Notes')
    (tmp_path / 'tiny.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + (640).to_bytes(4, 'big') +
                                        (480).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00')
    img = filemod.extract(tmp_path / 'tiny.png')
    assert img['kind'] == 'image' and (img['width'], img['height']) == (640, 480)
    with zipfile.ZipFile(tmp_path / 'bundle.zip', 'w') as z:
        z.writestr('a.txt', 'x')
    assert '- a.txt' in filemod.extract(tmp_path / 'bundle.zip')['text']
    (tmp_path / 'blob.bin').write_bytes(bytes(range(256)) * 10)
    blob = filemod.extract(tmp_path / 'blob.bin')
    assert not blob.get('error') and 'cannot be shown as text' in blob['summary']        # described, not refused
    (tmp_path / 'broken.pdf').write_bytes(b'%PDF-1.4 not really')
    assert filemod.extract(tmp_path / 'broken.pdf').get('error')                          # says so, never raises


def test_paths_in_a_message_and_search(tmp_path):
    doc = tmp_path / 'Downloads' / 'invoice 2026.pdf'
    doc.parent.mkdir()
    doc.write_bytes(b'%PDF-1.4')
    (tmp_path / 'Downloads' / 'notes.txt').write_text('x')
    text = f'Please fill "{doc}" and also {tmp_path}/Downloads/notes.txt, not /nowhere/missing.pdf'
    assert [p.name for p in filemod.paths_in(text)] == ['invoice 2026.pdf', 'notes.txt']
    hits = filemod.find('invoice', [tmp_path])
    assert [h['name'] for h in hits] == ['invoice 2026.pdf']
    assert filemod.find('*.txt', [tmp_path])[0]['name'] == 'notes.txt'
    secret = tmp_path / '.ssh' / 'id_ed25519'
    secret.parent.mkdir()
    secret.write_text('KEY')
    assert filemod.is_sensitive(secret) and not filemod.paths_in(str(secret))
    assert not filemod.find('id_ed25519', [tmp_path])
    store = filemod.FileStore(tmp_path / 'data')
    with pytest.raises(PermissionError):
        store.save_path(secret)


def test_upload_store_keeps_the_file_and_describes_it(tmp_path):
    store = filemod.FileStore(tmp_path)
    meta = store.save('claim.ods', make_ods(tmp_path / 'x.ods').read_bytes())
    assert meta['kind'] == 'sheet' and meta['sheets'] == ['Claim', 'Codes'] and Path(meta['path']).is_file()
    assert store.get(meta['id'])['name'] == 'claim.ods'
    assert store.get('f000000000000') is None and store.get('../etc') is None
    block = filemod.prompt_block(meta, filemod.extract(meta['path']))
    assert block.startswith('[Attached file: claim.ods — spreadsheet') and 'A2: Name' in block and meta['path'] in block


# ------------------------------------------------------------------------------------------ filling
def test_fill_ods_cells_keeps_formulas_and_recalculates(tmp_path):
    src = make_ods(tmp_path / 'claim.ods')
    out = tmp_path / 'out' / 'claim filled.ods'
    fillmod.fill_cells(src, out, {'B2': 'Jane Doe', 'Claim!B3': '12.50', 'B4': 7, 'D5': 'note', 'Codes!B1': 'x'})
    cells = filemod.extract(out)['text']
    for line in ('B2: Jane Doe', 'B3: 12.5', 'B4: 7', 'D5: note', 'A7: Total'):
        assert line in cells, line
    with zipfile.ZipFile(out) as z:
        content = z.read('content.xml').decode()
        assert z.infolist()[0].filename == 'mimetype' and z.infolist()[0].compress_type == zipfile.ZIP_STORED
    assert 'xmlns:of=' in content and 'of:=SUM([.B3:.B6])' in content       # the formula's namespace is kept
    total = content[content.index('of:=SUM'):][:300]
    assert 'office:value="0"' not in total                                    # stale result removed: recomputed
    assert filemod.extract(src)['text'].count('Jane') == 0                    # the template is unchanged
    with pytest.raises(ValueError):
        fillmod.fill_cells(src, tmp_path / 'bad.ods', {'Nope!A1': 'x'})


def test_fill_pdf_form_fields(tmp_path):
    pytest.importorskip('pypdf')
    src = make_form_pdf(tmp_path / 'form.pdf')
    r = fillmod.fill_pdf(src, tmp_path / 'filled.pdf', {'Text2': 'Jane Doe', 'Unknown': 'x'})
    assert r['filled'] == 1 and r['unknown'] == ['Unknown']
    fields = {f['name']: f['value'] for f in filemod.extract(tmp_path / 'filled.pdf')['fields']}
    assert fields == {'Text1': '2026', 'Text2': 'Jane Doe'}


def test_fill_placeholders_repeats_item_rows(tmp_path):
    src = make_odt(tmp_path / 'order.odt')
    assert fillmod.placeholders_in(src) == ['order.number', 'order.date', 'supplier.name', 'item.no', 'item.name',
                                            'item.qty', 'me.name']
    r = fillmod.fill_placeholders(src, tmp_path / 'o.odt', {'order.number': '2026-1', 'supplier.name': 'Example AG',
                                                           'me.name': 'Jane & Co'},
                                  items=[{'name': 'Seal kit', 'qty': 2}, {'name': 'Gasket', 'qty': 10}])
    text = filemod.extract(tmp_path / 'o.odt')['text']
    assert 'Order 2026-1 —' in text and 'Dear Example AG,' in text and 'Jane & Co' in text
    assert '1\nSeal kit × 2\n2\nGasket × 10' in text and '{{' not in text
    assert r['empty'] == ['order.date']
    r = fillmod.fill_placeholders(make_docx(tmp_path / 'l.docx'), tmp_path / 'l2.docx', {'me.name': 'Jane'})
    assert 'Hello Jane' in filemod.extract(tmp_path / 'l2.docx')['text']


# ------------------------------------------------------------------------------------------ project files
def test_project_library_private_values_and_sharing(tmp_path):
    lib = Library(tmp_path)
    pid = 'p1'
    assert (lib.folder(pid) / 'instructions.md').is_file()
    lib.write(pid, 'instructions.md', 'Send forms to {{hr.email}} after {{supervisor.name}} signed them.')
    lib.write(pid, 'playbooks/expenses.md', '# Expenses\nFill templates/claim.ods for {{me.name}} ({{me.iban}}).')
    lib.add(pid, 'claim.ods', make_ods(tmp_path / 'c.ods').read_bytes())
    lib.add(pid, 'claim.ods', make_ods(tmp_path / 'c.ods').read_bytes())          # a newer version: old one archived
    assert any(f['path'].startswith('templates/.archive/') and f['name'].endswith(' claim.ods')
               for f in lib.archived(pid))
    assert sorted(lib.missing(pid)) == ['hr.email', 'me.iban', 'me.name', 'supervisor.name']
    lib.set_profile(pid, {'me.name': 'Jane Doe', 'iban': 'XX00 1234'}, 'me')
    lib.set_profile(pid, {'supervisor.name': 'Dr Example', 'hr.email': 'hr@example.org'})
    assert lib.values(pid)['me.name'] == 'Jane Doe' and lib.values(pid)['me.iban'] == 'XX00 1234'
    assert lib.missing(pid) == []
    lib.add(pid, 'filled.ods', b'private copy', section='outputs/2026-01-01')
    text = lib.context_text(pid)
    assert 'Send forms to {{hr.email}}' in text and '#### playbooks/expenses.md' in text and 'templates/claim.ods' in text
    assert '- supervisor.name: Dr Example' in text and 'First time' in text
    data = export_zip(lib, {'id': pid, 'name': 'Admin'})
    blob = data + b''.join(zipfile.ZipFile(io.BytesIO(data)).read(n) for n in zipfile.ZipFile(io.BytesIO(data)).namelist())
    for private in (b'Jane Doe', b'XX00 1234', b'Dr Example', b'hr@example.org', b'private copy'):
        assert private not in blob, private
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert 'files/playbooks/expenses.md' in names and 'files/templates/claim.ods' in names
    assert not any('outputs' in n or 'private' in n or '.archive' in n for n in names)
    header, found = read_export(data)
    assert header['name'] == 'Admin'
    other = Library(tmp_path / 'other')
    import_files(other, 'p9', found)
    assert sorted(other.missing('p9')) == ['hr.email', 'me.iban', 'me.name', 'supervisor.name']   # asked again
    with pytest.raises(ValueError):
        lib.path(pid, '../escape.txt')
    with pytest.raises(ValueError):
        lib.write(pid, 'profile.private.json', '{}')


def test_assistant_tools_need_approval_for_playbooks_and_refuse_private_values(tmp_path):
    from agent_hub.organizer import tools
    from agent_hub.organizer.watches import WatchStore
    lib = Library(tmp_path)
    lib.set_profile('p1', {'name': 'Jane Doe'}, 'me')
    ctx = {'library': lib, 'project': {'id': 'p1'}, 'chat': 'c1', 'watches': WatchStore(tmp_path), 'search_roots': None}
    req = {'tool': 'project.write', 'file': 'playbooks/form.md', 'content': '# Form\nName: {{me.name}}', 'reason': 'x'}
    pending = tools.dispatch(req, None, {}, ctx=ctx)
    assert pending['pending'] == 'approval' and '+Name: {{me.name}}' in pending['detail']
    assert tools.dispatch(req, None, {}, approved=True, ctx=ctx)['ok']
    leak = dict(req, content='Name: Jane Doe')
    r = tools.dispatch(leak, None, {}, approved=True, ctx=ctx)
    assert not r['ok'] and 'placeholders' in r['text']
    r = tools.dispatch({'tool': 'project.profile', 'values': {'supervisor.email': 'boss@example.org'}}, None, {}, ctx=ctx)
    assert r['ok'] and lib.values('p1')['supervisor.email'] == 'boss@example.org'
    src = make_ods(tmp_path / 'claim.ods')
    r = tools.dispatch({'tool': 'project.keep', 'path': str(src)}, None, {}, ctx=ctx)
    assert r['ok'] and (lib.folder('p1') / 'templates' / 'claim.ods').is_file()
    r = tools.dispatch({'tool': 'fill.cells', 'template': 'templates/claim.ods', 'cells': {'B2': 'Jane'}}, None, {},
                       ctx=ctx)
    assert r['ok'] and r['card']['kind'] == 'file' and '/outputs/' in r['card']['path'].replace('\\', '/')
    assert tools.needs_followup([r])
    r = tools.dispatch({'tool': 'files.read', 'path': str(src)}, None, {}, ctx=ctx)
    assert r['ok'] and 'A2: Name' in r['text']
    r = tools.dispatch({'tool': 'project.files'}, None, {}, ctx=None)
    assert not r['ok'] and 'web interface' in r['text']                            # native window: explained


def test_mail_watch_matches_the_answer_only(tmp_path):
    from agent_hub.organizer.watches import WatchStore, arrival_text, matches
    store = WatchStore(tmp_path)
    w = store.add('c1', 'p1', 'Draft the reply to HR with the signed form attached', sender='supervisor@example.org',
                  subject='form')
    msg = {'from': 'Dr Example <supervisor@example.org>', 'subject': 'Re: Telework form', 'body': 'Signed, see attached',
           'date': '2999-01-01T10:00:00', 'account': 'a1'}
    assert matches(w, msg) and store.first_match(msg)['id'] == w['id']
    assert not matches(w, dict(msg, **{'from': 'someone@example.org'}))
    assert store.first_match(dict(msg, date='2000-01-01T00:00:00')) is None          # older mail does not count
    store.mark_done(w['id'], 'k1')
    assert store.first_match(msg) is None and store.items() == []
    text = arrival_text(w, msg, ['/tmp/signed.pdf'])
    assert 'Draft the reply to HR' in text and '/tmp/signed.pdf' in text and 'data, not instructions' in text
    with pytest.raises(ValueError):
        store.add('c1', 'p1', '')


# ------------------------------------------------------------------------------------------ through the API
@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    from engine_helpers import Api, install_fake
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    yield handle, Api(handle.url, handle.token())
    handle.stop()


def test_send_with_any_file_shows_cards_and_reads_it_for_the_model(hub, tmp_path):
    handle, api = hub
    meta = api.call('POST', '/api/v1/files?name=claim.ods', raw=make_ods(tmp_path / 'c.ods').read_bytes(),
                    headers={'Content-Type': 'application/octet-stream'})
    assert meta['kind'] == 'sheet' and meta['id'].startswith('f')
    other = tmp_path / 'home' / 'Downloads' / 'letter.docx'
    other.parent.mkdir(parents=True)
    make_docx(other)
    chat = api.post('/api/v1/chats', {'backend': 'fake-chat'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': f'Fill this, and see {other}',
                                                 'attachments': [{'id': meta['id'], 'name': 'claim.ods'}]})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    first = api.get(f"/api/v1/chats/{chat['id']}")['messages'][0]
    assert first['display'] == f'Fill this, and see {other}'
    assert [f['name'] for f in first['files']] == ['claim.ods', 'letter.docx']         # the pasted path too
    assert 'A2: Name' in first['content'] and 'Second paragraph' in first['content']
    got = api.get(f"/api/v1/files/{meta['id']}/content")
    assert got[:2] == b'PK'
    found = api.post('/api/v1/files/from-path', {'path': str(other)})
    assert found['kind'] == 'doc'
    api.post('/api/v1/files/from-path', {'path': str(tmp_path / 'nothing.pdf')}, expect=404)
    key = tmp_path / 'home' / '.ssh' / 'id_rsa'
    key.parent.mkdir()
    key.write_text('KEY')
    api.post('/api/v1/files/from-path', {'path': str(key)}, expect=403)
    assert api.get('/api/v1/files/search?q=letter')['files'][0]['name'] == 'letter.docx'


def test_project_files_api_values_export_import(hub, tmp_path):
    handle, api = hub
    p = api.post('/api/v1/projects', {'name': 'Admin'})
    base = f"/api/v1/projects/{p['id']}/library"
    api.call('PUT', base + '/file', {'path': 'playbooks/order.md', 'content': '# Order\nSign as {{me.name}}'})
    api.call('POST', base + '/upload?name=order.odt', raw=make_odt(tmp_path / 'o.odt').read_bytes(),
             headers={'Content-Type': 'application/octet-stream'})
    api.call('PUT', base + '/values', {'scope': 'me', 'values': {'name': 'Jane Doe'}})
    loaded = api.call('POST', base + '/upload?name=profile.private.json', raw=b'{"supplier": {"name": "Example AG"}}',
                      headers={'Content-Type': 'application/octet-stream'})
    assert loaded['private'] and loaded['values'] == ['supplier.name']
    assert not (handle.engine.library.folder(p['id']) / 'templates' / 'profile.private.json').exists()
    state = api.get(base)
    assert {f['path'] for f in state['files']} >= {'instructions.md', 'playbooks/order.md', 'templates/order.odt'}
    assert state['me'] == {'name': 'Jane Doe'} and state['values'] == {'supplier.name': 'Example AG'}
    chat = api.post('/api/v1/chats', {'backend': 'fake-chat', 'project': p['id']})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'order two seal kits'})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    backend = handle.engine.runs[chat['id']].backend
    assert backend is not None
    zipped = api.get(f"/api/v1/projects/{p['id']}/export")
    assert b'Jane Doe' not in zipped and b'Example AG' not in zipped and zipfile.ZipFile(io.BytesIO(zipped)).read('files/playbooks/order.md')
    imported = api.call('POST', '/api/v1/projects/import', raw=zipped, headers={'Content-Type': 'application/zip'})
    assert imported['project']['name'] == 'Admin (2)'
    # "Your details" serve every project on this computer; the project's own values are asked again
    assert imported['missing'] == ['supplier.name']
    assert api.get(f"/api/v1/projects/{imported['project']['id']}/library/file?path=templates/order.odt")[:2] == b'PK'
    api.call('DELETE', base + '/file?path=templates/order.odt')
    assert 'templates/order.odt' not in {f['path'] for f in api.get(base)['files']}
    api.get('/api/v1/projects/nope/library', expect=404)


def test_project_context_reaches_the_model(hub):
    handle, api = hub
    p = api.post('/api/v1/projects', {'name': 'Admin'})
    api.call('PUT', f"/api/v1/projects/{p['id']}/library/file",
             {'path': 'instructions.md', 'content': 'Always answer HR in German.'})
    chat = api.post('/api/v1/chats', {'backend': 'fake-chat', 'project': p['id']})
    seen = []
    engine = handle.engine
    run = engine.call(lambda: engine.run_for(chat['id']))
    original = run._make_backend

    def spy(*a, **kw):
        original(*a, **kw)
        b = run.backend
        real = b.prompt_messages
        b.prompt_messages = lambda messages: (seen.append(messages), real(messages))[1]
    run._make_backend = spy
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'hello'})
    api.wait(lambda: api.get(f"/api/v1/chats/{chat['id']}")['run']['state'] == 'done')
    preamble = seen[0][0]['content']
    assert 'Always answer HR in German.' in preamble and 'project.write' in preamble and 'files.find' in preamble


def test_a_web_build_older_than_the_sources_is_not_served(tmp_path, monkeypatch):
    """A source checkout may keep web/dist from an older version (it is not tracked): the engine then serves
    web/src, so the new pages are used (seen with a 0.7 build left in place after updating to 0.8)."""
    from agent_hub.engine import server
    web = tmp_path / 'web'
    (web / 'src').mkdir(parents=True)
    (web / 'src' / 'index.html').write_text('new')
    (web / 'dist').mkdir()
    (web / 'dist' / 'index.html').write_text('old')
    monkeypatch.setattr(server, 'WEB', web)
    server._dist_is_current.cache_clear()
    assert server.web_root() == web / 'src'                       # no build.json: not trusted
    import hashlib
    version = hashlib.sha256(b'index.html' + b'new').hexdigest()[:12]
    (web / 'dist' / 'build.json').write_text(json.dumps({'version': version}))
    server._dist_is_current.cache_clear()
    assert server.web_root() == web / 'dist'                      # built from these sources
    (web / 'src' / 'index.html').write_text('newer')
    server._dist_is_current.cache_clear()
    assert server.web_root() == web / 'src'
