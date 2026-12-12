"""0.18: linked applications (SPM Studio works with Mona wherever its engine runs: folders by category on the Code
page, synced copies patchable from the phone, live requests) and the LaTeX and Presentations pages moved from SPM
Studio (projects, compiling, exports, the <mona-doc> requests of the agents). No network, no real agent."""
from __future__ import annotations

import base64
import json
import shutil
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
HAS_TEX = bool(shutil.which('pdflatex'))


def q(**kw):
    return '?' + urllib.parse.urlencode(kw)


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    yield handle, api
    handle.stop()


def raw(api, method, path, data: bytes, expect=200):
    return api.call(method, path, raw=data, headers={'Content-Type': 'application/octet-stream'}, expect=expect)


# ======================================================================= linked applications
def register_spm(api, scripts: Path):
    return api.call('PUT', '/api/v1/apps/spm-studio', {
        'name': 'SPM Studio', 'version': '0.0.36', 'tags': ['spm-app'],
        'instructions': 'Ask SPM Studio with <spm-app>{"action": "read"}</spm-app>.',
        'folders': [{'key': 'scripts', 'name': 'My scripts', 'category': 'Scripts', 'guide': 'README.md'},
                    {'key': 'themes', 'name': 'Themes', 'category': 'Personalisation', 'guide': 'README.md'},
                    {'key': 'local', 'name': 'Scripts here', 'category': 'Scripts', 'guide': 'README.md',
                     'mode': 'direct', 'path': str(scripts)}]})


def test_a_linked_application_shows_its_folders_by_category_on_the_code_page(hub, tmp_path):
    handle, api = hub
    scripts = tmp_path / 'spm' / 'scripts'
    scripts.mkdir(parents=True)
    (scripts / 'README.md').write_text('# guide')
    info = register_spm(api, scripts)
    assert [f['key'] for f in info['folders']] == ['scripts', 'themes', 'local']
    raw(api, 'PUT', '/api/v1/apps/spm-studio/sync/scripts/file' + q(path='README.md'), b'# How to build a script')
    folders = api.get('/api/v1/code')['host_folders']
    spm = [f for f in folders if f.get('app') == 'SPM Studio']
    assert [(f['name'], f['category']) for f in spm] == [('My scripts', 'Scripts'), ('Themes', 'Personalisation'),
                                                        ('Scripts here', 'Scripts')]
    assert spm[0]['guide'].endswith('README.md') and spm[0]['synced'] and not spm[2]['synced']
    assert spm[2]['path'] == str(scripts)
    # the agents learn the folders and their guides, and must read the guide first
    text = handle.engine.apps.context_text()
    assert 'Scripts › My scripts' in text and 'read its guide completely' in text
    from agent_hub.host import folder_guide
    assert folder_guide(Path(spm[0]['path']) / 'cpd', handle.engine.root).endswith('README.md')


def test_synced_folders_round_trip_and_stay_inside(hub, tmp_path):
    handle, api = hub
    register_spm(api, tmp_path)
    raw(api, 'PUT', '/api/v1/apps/spm-studio/sync/scripts/file' + q(path='cpd/module.py'), b'print(1)\r\n')
    manifest = api.get('/api/v1/apps/spm-studio/sync/scripts')['files']
    from agent_hub.apps import digest
    assert manifest['cpd/module.py']['sha'] == digest(b'print(1)\n')            # CRLF counted as LF
    assert api.get('/api/v1/apps/spm-studio/sync/scripts/file' + q(path='cpd/module.py')) == b'print(1)\r\n'
    for bad in ('../x', '/etc/passwd', 'a/../../x', '.git/config'):
        raw(api, 'PUT', '/api/v1/apps/spm-studio/sync/scripts/file' + q(path=bad), b'x', expect=400)
    # an agent (or the phone) patches the copy while the application is closed: the change is there to fetch
    copy = handle.engine.root / 'apps' / 'spm-studio' / 'folders' / 'scripts' / 'cpd' / 'module.py'
    copy.write_text('print(2)\n')
    assert api.get('/api/v1/apps/spm-studio/sync/scripts')['files']['cpd/module.py']['sha'] == digest(b'print(2)\n')
    assert api.call('DELETE', '/api/v1/apps/spm-studio/sync/scripts/file' + q(path='cpd/module.py'))['deleted']
    assert not (copy.parent).exists()


def test_the_open_application_answers_requests_from_agents_and_pages(hub, tmp_path):
    handle, api = hub
    register_spm(api, tmp_path)
    assert not api.get('/api/v1/apps')['apps'][0]['live']
    api.call('PUT', '/api/v1/apps/spm-studio/live', {'state': {'scan': 'KBr_001.sxm', 'channels': ['Z', 'CPD']}})
    app = api.get('/api/v1/apps/spm-studio')
    assert app['live'] and app['state']['scan'] == 'KBr_001.sxm'
    assert 'KBr_001.sxm' in handle.engine.apps.context_text()
    # an agent's reply with the tag goes to the open application; its answer comes back
    assert handle.engine.apps.matching('Done. <spm-app>{"action": "read"}</spm-app>') == ['spm-studio']
    assert handle.engine.apps.matching('nothing for it') == []
    got = {}
    handle.engine.apps.ask('spm-studio', {'kind': 'reply', 'text': 'x'}, lambda m, s='': got.update(m=m, s=s))
    requests = api.get('/api/v1/apps/spm-studio/requests' + q(wait=2))['requests']
    assert requests[0]['kind'] == 'reply'
    api.post('/api/v1/apps/spm-studio/requests/' + requests[0]['id'], {'message': '[SPM Studio results]', 'summary': 'ok'})
    assert got == {'m': '[SPM Studio results]', 's': 'ok'}

    # a page asks (LaTeX › From SPM Studio): waits for the answer
    def answer():
        r = api.get('/api/v1/apps/spm-studio/requests' + q(wait=5))['requests'][0]
        assert r['kind'] == 'action' and r['request']['action'] == 'export_figure'
        api.post('/api/v1/apps/spm-studio/requests/' + r['id'], {'summary': 'figure:figures/scan.pdf'})
    t = threading.Thread(target=answer)
    t.start()
    assert api.post('/api/v1/apps/spm-studio/ask', {'request': {'action': 'export_figure'}})['summary'] == \
        'figure:figures/scan.pdf'
    t.join()
    api.call('DELETE', '/api/v1/apps/spm-studio/live')
    assert not api.get('/api/v1/apps/spm-studio')['live']
    api.post('/api/v1/apps/spm-studio/ask', {'request': {}}, expect=409)       # closed: said at once


def test_link_command_registers_into_a_local_mona_that_is_not_running(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('AGENT_HUB_DATA', str(tmp_path / 'data'))
    (tmp_path / 'spm').mkdir()
    spec = tmp_path / 'app.json'
    spec.write_text(json.dumps({'id': 'spm-studio', 'name': 'SPM Studio', 'folders': [
        {'key': 'scripts', 'name': 'My scripts', 'category': 'Scripts', 'mode': 'direct', 'path': str(tmp_path / 'spm')}]}))
    from agent_hub.link import main
    assert main(['--register', str(spec)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['mode'] == 'local' and not out['running'] and out['register']['registered'] == 'folder'
    assert out['server_file'].endswith('server.json')
    from agent_hub.apps import Apps
    assert Apps(Path(out['data_root'])).folders()[0]['path'] == str(tmp_path / 'spm')


# ======================================================================= LaTeX
def test_latex_projects_files_figures_and_compiling(hub):
    handle, api = hub
    ov = api.get('/api/v1/docs/latex')
    assert ov['root'].endswith('LaTeX') and any(t['name'] == 'Article' for t in ov['templates'])
    assert (Path(ov['root']) / 'README.md').is_file()                           # the agents' guide
    info = api.post('/api/v1/docs/latex', {'name': 'Paper', 'template': 'Article'})
    path = info['path']
    assert info['main'] == 'main.tex' and any(f['path'] == 'main.tex' for f in info['files'])
    f = api.get('/api/v1/docs/latex/file' + q(path=path, file='main.tex'))
    saved = api.call('PUT', '/api/v1/docs/latex/file', {'path': path, 'file': 'main.tex',
                                                         'content': f['content'] + '\n', 'base_mtime': f['mtime']})
    stale = api.call('PUT', '/api/v1/docs/latex/file', {'path': path, 'file': 'main.tex', 'content': 'x',
                                                         'base_mtime': f['mtime']})
    assert stale['conflict'] and stale['content'] == f['content'] + '\n' and saved['mtime']
    api.call('PUT', '/api/v1/docs/latex/file', {'path': path, 'file': '../escape.tex', 'content': 'x'}, expect=403)
    fig = raw(api, 'POST', '/api/v1/docs/latex/figure' + q(path=path, name='scan 1.png'), PNG)
    assert fig['path'] == 'figures/scan_1.png'
    text = api.post('/api/v1/docs/latex/figure-text', {'text': f['content'], 'cursor': f['content'].find('\\section'),
                                                       'relative': fig['path']})['text']
    assert '\\includegraphics' in text and 'figures/scan_1.png' in text
    pk = api.post('/api/v1/docs/latex/packages', {'text': '\\documentclass{article}\n\\begin{document}\n\\end{document}',
                                                  'names': ['siunitx']})
    assert pk['added'] == ['siunitx'] and '\\usepackage{siunitx}' in pk['text']
    api.post('/api/v1/docs/latex/packages', {'text': 'x', 'names': ['bad name!']}, expect=400)
    assert api.post('/api/v1/docs/latex/outline', {'text': f['content']})['outline']
    assert api.get('/api/v1/docs/latex/words' + q(path=path))['total'] > 0
    assert api.get('/api/v1/docs/latex/zip' + q(path=path))[:2] == b'PK'
    copy = api.post('/api/v1/docs/latex/copy', {'path': path, 'name': 'Paper v2'})
    assert copy['name'] == 'Paper v2'
    # projects elsewhere are refused (the engine computer opens them explicitly)
    api.get('/api/v1/docs/latex/project' + q(path='/etc'), expect=403)
    if HAS_TEX:
        r = api.post('/api/v1/docs/latex/compile', {'path': path, 'wait': 120})
        assert not r['compiling'] and r['result']['ok'] and r['result']['pdf']
        assert api.get('/api/v1/docs/latex/pdf' + q(path=path))[:4] == b'%PDF'


def test_latex_requests_of_an_agent_change_the_files(hub):
    handle, api = hub
    info = api.post('/api/v1/docs/latex', {'name': 'Thesis', 'template': '(none)'})
    from agent_hub.documents import protocol
    chat = {'id': '', 'doc_project': {'kind': 'latex', 'path': info['path']}}
    text = ('<mona-doc>{"app": "latex", "action": "read"}</mona-doc>\n'
            '<spm-doc>{"app": "latex", "action": "insert", "text": "\\\\section{Results}", "at": "end"}</spm-doc>\n'
            '<mona-doc>{"app": "latex", "action": "replace", "find": "Write here.", "replace": "Hello."}</mona-doc>\n'
            '<mona-doc>{"app": "latex", "action": "write_file", "path": "../out.tex", "text": "x"}</mona-doc>')
    requests = protocol.parse_requests(text)
    results = handle.engine.documents.execute(requests, chat)
    assert results[0][1].startswith('Project folder: ' + info['path'])
    body = (Path(info['path']) / 'main.tex').read_text(encoding='utf8')
    assert '\\section{Results}\n\\end{document}' in body and 'Hello.' in body
    assert results[3][1].startswith('ERROR')
    assert protocol.needs_followup(requests, results)


# ======================================================================= presentations
def test_presentations_media_exports_and_templates(hub):
    handle, api = hub
    ov = api.get('/api/v1/docs/slides')
    assert 'Clean_Light.json' in [t['name'] for t in ov['templates']] and ov['layouts']['title'] == 'Title slide'
    d = api.post('/api/v1/docs/slides', {'name': 'Talk', 'template': 'Clean_Light'})
    path = d['path']
    assert d['deck']['format'] == 'spm-deck-v1' and d['deck']['slides']
    media = raw(api, 'POST', '/api/v1/docs/slides/media' + q(path=path, name='scan.png'), PNG)
    assert media == {'src': 'media/scan.png', 'kind': 'image'}
    assert api.get('/api/v1/docs/slides/media' + q(path=path, file='media/scan.png')) == PNG
    api.get('/api/v1/docs/slides/media' + q(path=path, file='../Talk.spmdeck'), expect=403)
    deck = d['deck']
    deck['slides'][0]['items'].append({'id': 'a1b2c3d4e5', 'type': 'image', 'x': 10, 'y': 10, 'w': 100, 'h': 80,
                                       'src': media['src']})
    saved = api.call('PUT', '/api/v1/docs/slides/deck', {'path': path, 'deck': deck, 'base_mtime': d['mtime']})
    stale = api.call('PUT', '/api/v1/docs/slides/deck', {'path': path, 'deck': d['deck'], 'base_mtime': d['mtime']})
    assert saved['mtime'] and (stale.get('conflict') or stale.get('mtime'))
    page = 'data:image/png;base64,' + base64.b64encode(PNG).decode()
    assert api.post('/api/v1/docs/slides/pdf', {'path': path, 'pages': [page, page]})[:4] == b'%PDF'
    assert api.post('/api/v1/docs/slides/png', {'path': path, 'pages': [page]})[:2] == b'PK'
    assert api.get('/api/v1/docs/slides/zip' + q(path=path))[:2] == b'PK'
    if ov['pptx']:
        assert api.post('/api/v1/docs/slides/pptx', {'path': path, 'rasters': {}})[:2] == b'PK'
    theme = api.get('/api/v1/docs/slides/template' + q(name='Graphite_Dark', path=path))['theme']
    assert theme['background_color'].startswith('#')
    if HAS_TEX:
        formula = api.post('/api/v1/docs/formula', {'source': '$E = mc^2$', 'width_pt': 200})
        assert '<svg' in formula.get('svg', '') or formula.get('no_tex')


def test_slides_requests_of_an_agent(hub):
    handle, api = hub
    d = api.post('/api/v1/docs/slides', {'name': 'Group meeting', 'template': '(none)'})
    from agent_hub.documents import protocol
    chat = {'id': '', 'doc_project': {'kind': 'slides', 'path': str(Path(d['path']).parent)}}
    text = ('<mona-doc>{"app": "slides", "action": "add_slide", "title": "Results", "body": "• one\\n• two"}</mona-doc>'
            '<mona-doc>{"app": "slides", "action": "add_latex", "slide": 2, "source": "$x^2$"}</mona-doc>'
            '<mona-doc>{"app": "slides", "action": "set_theme", "accent_color": "#C8102E"}</mona-doc>'
            '<mona-doc>{"app": "slides", "action": "read"}</mona-doc>')
    results = handle.engine.documents.execute(protocol.parse_requests(text), chat)
    assert [t.split(' ')[0] for _r, t in results[:3]] == ['Added', 'Added', 'Theme']
    read = json.loads(results[3][1])
    assert len(read['slides']) == 2 and read['theme']['accent_color'] == '#C8102E'
    assert any('LaTeX: $x^2$' in t for t in read['slides'][1]['text'])


def test_doc_chats_work_in_the_project_and_projects_from_spm_studio_import(hub, tmp_path):
    handle, api = hub
    info = api.post('/api/v1/docs/latex', {'name': 'Report', 'template': '(none)'})
    chat = api.post('/api/v1/docs/chat', {'kind': 'latex', 'path': info['path']})
    again = api.post('/api/v1/docs/chat', {'kind': 'latex', 'path': info['path']})
    assert chat['created'] and chat['id'] == again['id'] and not again['created']
    stored = handle.engine.store.get_chat(chat['id'])
    assert stored['doc_project'] == {'kind': 'latex', 'path': info['path']}
    assert 'This chat\'s document' in handle.engine.documents.instructions(stored)
    # SPM Studio copies its older projects in (a zip each)
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('Old paper/main.tex', '\\documentclass{article}\\begin{document}Hi\\end{document}')
    got = raw(api, 'POST', '/api/v1/docs/import/latex' + q(name='Old paper'), buf.getvalue())
    assert got['name'] == 'Old paper' and got['main'] == 'main.tex'


def test_web_pages_are_registered(hub):
    root = Path(__file__).resolve().parents[1] / 'src' / 'agent_hub' / 'web' / 'src' / 'js'
    app = (root / 'app.js').read_text(encoding='utf8')
    assert "views.latex = new LatexView" in app and "views.slides = new SlidesView" in app
    assert "item('slides', 'Presentations'" in app            # 0.20: LaTeX opens from the Code page
    for name in ('latex.js', 'slides.js', 'linked.js'):
        assert '\u2028' not in (root / name).read_text(encoding='utf8')
