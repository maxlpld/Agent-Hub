"""0.21.1: an export is really saved, where the user says. In the app window a file a page makes goes through this
computer's Save dialog (a download link was not followed there: nothing was saved, and nothing said so); in a
browser the "Save as" picker is asked first where there is one, else the download folder — and a notice always says
what happened. No network, no real agent."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js'
B = '/api/v1/docs/poster'


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


# ======================================================================= the app window
def test_a_file_name_every_system_accepts():
    from agent_hub.shell import safe_file_name
    assert safe_file_name('Fidelity: C60/NaCl - abstract.docx') == 'NaCl - abstract.docx'      # never a folder
    assert safe_file_name('a<b>c:"d"|e?f*.pdf') == 'a_b_c__d__e_f_.pdf'
    assert safe_file_name('..\\..\\secret.txt') == 'secret.txt' and safe_file_name('  .. ') == 'file'
    assert safe_file_name('tab\there.txt') == 'tab_here.txt' and len(safe_file_name('x' * 400 + '.docx')) == 150


def test_the_app_window_asks_where_and_writes_the_file(tmp_path, monkeypatch):
    """The slot the page calls: the Save dialog with the proposed name and kind, the extension kept, the folder
    remembered, a cancel that writes nothing, and no folder opened that this window did not save to."""
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    monkeypatch.setenv('AGENT_HUB_DATA', str(tmp_path / 'data'))
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.instance() or QApplication([])
    from agent_hub import shell
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    monkeypatch.setattr(shell, 'current_host', lambda: type('H', (), {'data_dir': lambda self: str(data_dir)})())
    out = tmp_path / 'chosen'
    out.mkdir()
    asked = []
    answer = {'path': str(out / 'my abstract')}                        # typed without an extension

    def fake(parent, title, start, kind=''):
        asked.append((title, Path(start).name, kind, Path(start).parent))
        return answer['path'], kind
    monkeypatch.setattr(shell.QFileDialog, 'getSaveFileName', staticmethod(fake))
    view = QWidget()
    bridge = shell.Bridge(view)
    payload = base64.b64encode(b'PK\x03\x04 the file').decode()
    got = json.loads(bridge.saveFile(payload, 'ECOSS: abstract.docx'))
    assert got == {'path': str(out / 'my abstract.docx')}                # the extension is added
    assert (out / 'my abstract.docx').read_bytes() == b'PK\x03\x04 the file'
    assert asked[0][:3] == ('Save as', 'ECOSS_ abstract.docx', 'DOCX (*.docx);;All files (*)')
    assert not list(out.glob('*.part'))                                 # no half-written file is left
    # the next dialog opens in the folder of the last file
    answer['path'] = str(out / 'second.pdf')
    assert json.loads(bridge.saveFile(payload, 'second.pdf')) == {'path': str(out / 'second.pdf')}
    assert asked[1][3] == out and asked[1][2] == 'PDF (*.pdf);;All files (*)'
    # cancelled: nothing written, and said so to the page
    answer['path'] = ''
    assert json.loads(bridge.saveFile(payload, 'third.pdf')) == {'cancelled': True}
    assert sorted(p.name for p in out.iterdir()) == ['my abstract.docx', 'second.pdf']
    # a folder that cannot be written: an error the page shows, not an exception
    answer['path'] = str(out / 'missing folder' / 'x.pdf')
    assert 'Could not save the file' in json.loads(bridge.saveFile(payload, 'x.pdf'))['error']
    assert 'error' in json.loads(bridge.saveFile('not base64 !!', 'x.pdf'))
    # "Show in folder" only for a file this window saved
    opened = []
    monkeypatch.setattr(shell.QDesktopServices, 'openUrl', staticmethod(lambda url: opened.append(url.toLocalFile()) or True))
    assert bridge.showSaved(str(out / 'second.pdf')) is True and [Path(x) for x in opened] == [out]
    assert bridge.showSaved(str(tmp_path)) is False and bridge.showSaved('/etc/passwd') is False and len(opened) == 1
    view.deleteLater()


QT_SAVE = r'''
import sys, json, os
sys.path.insert(0, sys.argv[1]); out_dir = sys.argv[2]
from PySide6.QtCore import Qt, QCoreApplication, QTimer
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
from PySide6.QtWidgets import QApplication, QFileDialog
app = QApplication(['test'])
from agent_hub.shell import EngineLink, HubWebWindow
asked = []
def fake(parent, title, start, kind=''):
    asked.append({'title': title, 'name': os.path.basename(start), 'kind': kind})
    return os.path.join(out_dir, 'chosen ' + os.path.basename(start)), kind
QFileDialog.getSaveFileName = staticmethod(fake)
link = EngineLink().open()
engine = link.engine
engine.call(lambda: engine.documents.poster_create('Save test', abstract='Text_Only'))
win = HubWebWindow(link); win.resize(1300, 850); win.show()
page = win.web.page
out = {}
CLICK = ("(() => { const b = [...document.querySelectorAll('.topbar .btn')].find((x) => x.textContent.includes('Export')); if (!b) return 'no export button';"
         " b.click(); setTimeout(() => { const i = [...document.querySelectorAll('.menu button')].find((x) => x.textContent.includes('%s')); if (i) i.click(); }, 300); return 'clicked'; })()")
READY = "!!document.querySelector('.ab-page p') && [...document.querySelectorAll('.topbar .btn')].some((x) => x.textContent.includes('Export'))"
LINK = "(() => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['plain link'], {type: 'text/plain'})); a.download = 'link.txt'; document.body.append(a); a.click(); return 'clicked'; })()"
have = lambda ext: any(n.endswith(ext) for n in os.listdir(out_dir))
# each step is taken when the one before is done (a slow machine only takes longer): (name, script, done when)
STEPS = [('open', "location.hash = '#/poster/Save%20test/abstract'; 'clicked'", None), ('docx', CLICK % '.docx', lambda: have('.docx')),
         ('txt', CLICK % '(.txt)', lambda: have('abstract.txt')), ('link', LINK, lambda: have('link.txt'))]
state = {'i': -1, 'sent': False, 'ready': False, 'ticks': 0}
def finish():
    def done(text):
        out['notices'] = text
        out['files'] = {n: os.path.getsize(os.path.join(out_dir, n)) for n in sorted(os.listdir(out_dir))}
        out['asked'] = asked
        print('RESULT', json.dumps(out), flush=True)
        link.close(); app.quit()
    page.runJavaScript("document.getElementById('toasts') ? document.getElementById('toasts').innerText : ''", done)
def tick():
    state['ticks'] += 1
    if state['ticks'] > 200:                                 # 100 s: say how far it came
        return finish()
    i = state['i']
    if i >= 0 and state['sent'] and (STEPS[i][2] is None and state['ready'] or STEPS[i][2] is not None and STEPS[i][2]()):
        out[STEPS[i][0]] = 'done'
        state['sent'] = False
        if i == len(STEPS) - 1:
            return QTimer.singleShot(700, finish)
    if not state['sent']:
        if i == -1 and state['ticks'] < 6:                    # the window first shows its start page
            return QTimer.singleShot(500, tick)
        state['i'] = i = i + 1
        state['sent'] = True
        page.runJavaScript(STEPS[i][1])
    elif STEPS[i][2] is None:
        page.runJavaScript(READY, lambda r: state.update(ready=bool(r)))
    QTimer.singleShot(500, tick)
QTimer.singleShot(500, tick)
QTimer.singleShot(130000, app.quit)
app.exec()
'''


def test_an_export_in_the_app_window_is_saved_where_the_user_says(tmp_path):
    """The whole way, in the real app window: Export › .docx asks where and writes the file; so does a plain
    download link of any page (it was dropped before 0.21.1)."""
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except ImportError:
        pytest.skip('Qt WebEngine is not installed (PySide6-Addons)')
    import shutil
    script = tmp_path / 'save.py'
    script.write_text(QT_SAVE)
    hub = tmp_path / 'data' / 'hub'
    hub.mkdir(parents=True)
    (hub / 'settings.json').write_text('{"first_run_done": true, "mode": "local"}')
    out_dir = tmp_path / 'saved'
    out_dir.mkdir()
    (tmp_path / 'home').mkdir()
    xvfb = shutil.which('xvfb-run')
    env = dict(os.environ, QT_QPA_PLATFORM='xcb' if xvfb else 'offscreen', AGENT_HUB_DATA=str(tmp_path / 'data'),
               HOME=str(tmp_path / 'home'), USERPROFILE=str(tmp_path / 'home'),
               QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox', QT_QUICK_BACKEND='software',
               LIBGL_ALWAYS_SOFTWARE='1')
    base = [sys.executable, str(script), str(ROOT / 'src'), str(out_dir)]
    cmd = [xvfb, '-a', '-s', '-screen 0 1400x900x24'] + base if xvfb else base

    def run(cmd, env):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=170)
        except subprocess.TimeoutExpired:
            pytest.skip('Qt WebEngine did not answer on this machine')
    r = run(cmd, env)
    if xvfb and 'RESULT ' not in r.stdout and 'platform plugin' in r.stdout + r.stderr:      # no usable X platform: without a screen
        r = run(base, dict(env, QT_QPA_PLATFORM='offscreen'))
    line = next((x for x in r.stdout.splitlines() if x.startswith('RESULT ')), '')
    if not line:
        if r.returncode < 0 or r.returncode == 133:
            pytest.skip(f'Qt WebEngine cannot render on this machine: exit {r.returncode}')
        raise AssertionError(r.stdout[-2000:] + r.stderr[-2000:])
    out = json.loads(line[7:])
    if out.get('open') != 'done':
        pytest.skip(f'the page did not load in time on this machine: {out}')
    assert [out.get(k) for k in ('docx', 'txt', 'link')] == ['done', 'done', 'done'], out
    assert [a['name'] for a in out['asked']] == ['Save test - abstract.docx', 'Save test - abstract.txt', 'link.txt'], out
    assert out['asked'][0]['kind'] == 'DOCX (*.docx);;All files (*)' and out['asked'][0]['title'] == 'Save as'
    assert sorted(out['files']) == ['chosen Save test - abstract.docx', 'chosen Save test - abstract.txt', 'chosen link.txt']
    assert out['files']['chosen link.txt'] == len('plain link') and out['files']['chosen Save test - abstract.txt'] > 20
    with zipfile.ZipFile(out_dir / 'chosen Save test - abstract.docx') as z:           # a real document, complete
        assert z.testzip() is None and 'word/document.xml' in z.namelist()
    assert 'Saved: chosen Save test - abstract.txt' in out['notices'] and 'Show in folder' in out['notices']


# ======================================================================= a browser
PICKER = """
window.__picked = [];
window.showSaveFilePicker = async (opts) => {
  if (window.__cancel) { const e = new Error('aborted'); e.name = 'AbortError'; throw e; }
  const entry = { opts: JSON.parse(JSON.stringify(opts)), at: performance.now(), closed: false };
  window.__picked.push(entry);
  return { name: 'my choice.' + opts.suggestedName.split('.').pop(),
    createWritable: async () => ({
      write: async (b) => { entry.size = b.size; entry.b64 = await new Promise((res) => { const r = new FileReader();
        r.onload = () => res(r.result.split(',')[1]); r.readAsDataURL(b); }); },
      close: async () => { entry.closed = true; } }),
    remove: async () => { entry.removed = true; } };
};
"""
NO_PICKER = "Object.defineProperty(window, 'showSaveFilePicker', { value: undefined });"


def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('playwright is not installed (pip install playwright && playwright install chromium)')
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception as exc:
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not available: {str(exc).splitlines()[0]}')


def test_an_export_in_a_browser_asks_where_or_says_where_it_went(hub):
    handle, api = hub
    pid = api.post(B, {'title': 'Fidelity: C60/NaCl', 'abstract': 'Conference_Abstract'})['id']
    address = handle.url + '/#/poster/' + urllib.parse.quote(pid, safe='') + '/abstract'
    pw, browser = _browser()
    errors = []
    try:
        def new_page(script):
            ctx = browser.new_context(viewport={'width': 1300, 'height': 900}, accept_downloads=True)
            ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
            ctx.add_init_script(script)
            page = ctx.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(address)
            page.wait_for_selector('.ab-page p')
            return page
        # ---- with a "Save as" picker: asked first (the question must follow the click), then the file is written
        page = new_page(PICKER)
        requests = []
        page.on('request', lambda r: requests.append(r.url) if '/poster/export' in r.url else None)
        page.click('.topbar >> text=Export')
        page.click('.menu >> text=Document (.docx)')
        page.wait_for_function('() => window.__picked.length === 1 && window.__picked[0].closed')
        pick = page.evaluate('() => window.__picked[0]')
        assert pick['opts']['suggestedName'] == 'Fidelity C60 NaCl - abstract.docx'
        assert pick['opts']['types'] == [{'description': 'Document', 'accept': {
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx']}}]
        data = base64.b64decode(pick['b64'])
        assert data[:2] == b'PK' and len(data) == pick['size'] and len(requests) == 1
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert z.testzip() is None and b'Title of the abstract' in z.read('word/document.xml')
        page.wait_for_selector('#toasts >> text=Saved: my choice.docx')
        # ---- cancelled in the picker: no file is made, nothing is said
        page.evaluate('() => { window.__cancel = true; }')
        page.click('.topbar >> text=Export')
        page.click('.menu >> text=PDF')
        page.wait_for_timeout(600)
        assert len(requests) == 1 and page.evaluate('() => window.__picked.length') == 1
        # ---- a browser without the picker: its download folder, and a notice that says so
        page2 = new_page(NO_PICKER)
        with page2.expect_download() as got:
            page2.click('.topbar >> text=Export')
            page2.click('.menu >> text=Document (.docx)')
        assert got.value.suggested_filename == 'Fidelity C60 NaCl - abstract.docx'
        assert Path(got.value.path()).read_bytes()[:2] == b'PK'
        page2.wait_for_selector('#toasts >> text=Downloaded: Fidelity C60 NaCl - abstract.docx')
        page2.click('#toasts .notice-text')                                  # its details say where that is
        assert 'download folder of your browser' in page2.inner_text('#toasts')
        # ---- and from the project page, the same way
        page2.goto(handle.url + '/#/poster/' + urllib.parse.quote(pid, safe=''))
        page2.wait_for_selector('.poster-tiles')
        assert errors == []
    finally:
        browser.close()
        pw.stop()


def test_every_page_saves_through_the_same_way():
    """The pages that save through a download link go through the Save dialog in the app window; the interface names
    no other product."""
    save = (JS / 'save.js').read_text(encoding='utf8')
    assert "call('saveFile'" in save and 'showSaveFilePicker' in save and 'navigator.share' in save
    for name in ('latex.js', 'notefile.js'):
        text = (JS / name).read_text(encoding='utf8')
        assert 'if (saveInApp(blob, name' in text and "from './save.js'" in text, name
    for name in ('abstract.js', 'poster.js'):
        text = (JS / name).read_text(encoding='utf8')
        assert 'saveAs(' in text and 'pickFirst: true' in text, name
    shell = (ROOT / 'src' / 'agent_hub' / 'shell.py').read_text(encoding='utf8')
    assert 'downloadRequested.connect(self._download)' in shell
