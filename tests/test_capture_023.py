"""0.23: photos of paper (handwritten notes, a handwritten to-do list, a sketch) read by a model and deleted at once,
pictures in notes, and sketches redrawn as clean vector drawings (by a model, or traced on this computer).
No network, no real agent: a stand-in for Claude Code in print mode."""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import time
import urllib.parse
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]

STAND_IN = r'''#!/usr/bin/env python3
# stand-in for Claude Code in print mode: checks the photo is there, answers per kind, leaves a "session" file
import json, os, sys
sys.stdin.reconfigure(encoding='utf-8')        # as Claude Code reads it
prompt = sys.stdin.read()
assert os.path.isfile('photo.jpg'), 'no photo'
open(os.environ['CAPTURE_SEEN'], 'a').write(os.getcwd() + '\n')
home = os.path.expanduser('~/.claude/projects/' + ''.join(c if c.isalnum() else '-' for c in os.getcwd()))
os.makedirs(home, exist_ok=True); open(os.path.join(home, 's.jsonl'), 'w').write('{"image":"..."}')
if 'to-do list' in prompt:
    out = '{"list": "Lab", "tasks": [{"title": "Order LHe", "done": false, "due": "2026-12-18", "priority": 2, "subtasks": ["call supplier"]}, {"title": "Clean tip", "done": true}]}'
elif 'handwritten notes' in prompt:
    out = '<title>KCl calibration</title>\n<markdown>\n# Calibration\n- scan 0 deg up\n[[drawing 1]]\n- done\n</markdown>\n<svg viewBox="0 0 100 60"><line x1="0" y1="50" x2="100" y2="50" stroke="#1A1D22"/><script>x</script></svg>'
else:
    out = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" onload="x()"><circle cx="50" cy="50" r="30" fill="none" stroke="#1A1D22"/><text x="100" y="50">tip</text></svg>\n<title>Tip and sample</title>'
print(json.dumps({'result': out, 'is_error': False}))
'''


def jpeg(img, quality=90) -> bytes:
    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'JPEG', quality=quality)
    return buf.getvalue()


def paper_sketch(w=1600, h=1200) -> bytes:
    """A pen sketch on squared paper with a shadow across it, as a phone photographs it."""
    img = Image.new('RGB', (w, h), (236, 232, 222))
    d = ImageDraw.Draw(img)
    for x in range(0, w, 40):
        d.line([(x, 0), (x, h)], fill=(205, 214, 228), width=1)
    for y in range(0, h, 40):
        d.line([(0, y), (w, y)], fill=(205, 214, 228), width=1)
    d.ellipse([400, 300, 800, 700], outline=(30, 30, 40), width=9)
    d.line([(200, 900), (1400, 900)], fill=(30, 30, 40), width=9)
    d.polygon([(1000, 300), (1300, 300), (1150, 600)], outline=(30, 30, 40), width=9)
    shade = Image.new('L', (w, h), 0)
    ImageDraw.Draw(shade).rectangle([0, 0, w // 3, h], fill=70)
    img = Image.composite(Image.new('RGB', (w, h), (0, 0, 0)), img, shade.filter(ImageFilter.GaussianBlur(120)))
    return jpeg(img)


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    seen = tmp_path / 'seen.txt'
    monkeypatch.setenv('CAPTURE_SEEN', str(seen))
    exe = tmp_path / 'bin' / 'claude'
    exe.parent.mkdir()
    exe.write_text(STAND_IN.replace('#!/usr/bin/env python3', '#!' + sys.executable), encoding='utf8')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    if sys.platform == 'win32':                          # Windows runs no script by its first line: a .cmd, as npm makes
        script = exe.with_suffix('.py')
        exe.rename(script)
        exe = exe.with_suffix('.cmd')
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding='utf8')
    return {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude', 'executable': str(exe), 'model': 'sonnet',
            'home': home, 'seen': seen}


@pytest.fixture
def hub(tmp_path, stand_in):
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    backend = {k: v for k, v in stand_in.items() if k not in ('home', 'seen')}
    handle.engine.call(lambda: handle.engine.backends.append(backend))
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api, stand_in
    handle.stop()


def raw(api, method, path, data: bytes, expect=200):
    return api.call(method, path, raw=data, headers={'Content-Type': 'application/octet-stream'}, expect=expect)


def wait(api, job, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        r = api.get('/api/v1/capture/' + job)
        if r['state'] != 'running':
            return r
        time.sleep(0.1)
    raise AssertionError('capture did not finish')


# ======================================================================= the photo itself
def test_photos_are_made_upright_and_small_in_memory():
    from agent_hub import capture
    img = Image.new('RGB', (4000, 3000), 'white')
    exif = img.getexif()
    exif[0x0112] = 6                                     # the phone was held upright: turn 90°
    buf = io.BytesIO()
    img.save(buf, 'JPEG', exif=exif)
    photo, mime, size = capture.prepare(buf.getvalue())
    assert mime == 'image/jpeg' and max(size) <= 2000 and size[1] > size[0]
    assert Image.open(io.BytesIO(photo)).getexif().get(0x0112) in (None, 1)
    with pytest.raises(capture.CaptureError):
        capture.prepare(b'not a picture')


def test_the_answers_are_parsed_and_svg_made_safe():
    from agent_hub import capture
    todo = capture.parse('todo', '```json\n{"list":"Lab","tasks":[{"title":" A ","due":"tomorrow","priority":7},'
                                 '{"title":""},{"title":"B","due":"2026-12-18T10:00","subtasks":["x",""]}]}\n```')
    assert todo['list'] == 'Lab' and [t['title'] for t in todo['tasks']] == ['A', 'B']
    assert todo['tasks'][0]['due'] == '' and todo['tasks'][0]['priority'] == 3
    assert todo['tasks'][1]['due'] == '2026-12-18T10:00' and todo['tasks'][1]['subtasks'] == ['x']
    with pytest.raises(capture.CaptureError):
        capture.parse('todo', 'I cannot see a list')
    notes = capture.parse('notes', '<title>T</title><markdown>\n# H\n[[drawing 1]]\n</markdown>'
                                   '<svg viewBox="0 0 10 10"><path d="M0 0L9 9" stroke="#000"/>'
                                   '<script>alert(1)</script></svg><svg viewBox="0 0 1 1"></svg>')
    assert notes['title'] == 'T' and notes['markdown'].startswith('# H') and len(notes['drawings']) == 1
    assert 'script' not in notes['drawings'][0] and 'xmlns' in notes['drawings'][0]
    sketch = capture.parse('sketch', '<svg width="200" height="100" onclick="x()"><circle cx="5" cy="5" r="3"/></svg>'
                                     '\n<title>Tip</title>')
    assert sketch['title'] == 'Tip' and 'onclick' not in sketch['svg'] and 'viewBox="0 0 200.0 100.0"' in sketch['svg']
    with pytest.raises(capture.CaptureError):
        capture.parse('sketch', 'sorry')


def test_a_sketch_is_traced_cleanly_without_a_model():
    from agent_hub import capture
    t = time.time()
    svg = capture.trace(paper_sketch())
    assert time.time() - t < 10
    from xml.etree import ElementTree as ET
    root = ET.fromstring(svg)
    paths = [e for e in root.iter() if e.tag.endswith('path')]
    assert paths and all(p.get('fill-rule') == 'evenodd' for p in paths)
    d = ' '.join(p.get('d') for p in paths)
    assert len(d) < 20000                                # smoothed curves, not one point per pixel
    vb = [float(v) for v in root.get('viewBox').split()]
    assert vb[2] < 900 and vb[3] < 700                   # cropped to the drawing, the empty paper left out
    with pytest.raises(capture.CaptureError):
        capture.trace(jpeg(Image.new('RGB', (800, 600), (240, 238, 230))))


def test_the_api_account_sends_the_picture_in_the_request(monkeypatch):
    from agent_hub.agents import providers
    sent = []

    class Answer:
        def __init__(self, body): self.body, self.headers, self.status = body, {}, 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.body).encode()

    def fake_urlopen(req, timeout=0):
        sent.append(req.data.decode())
        url = req.full_url
        if 'generateContent' in url:
            return Answer({'candidates': [{'content': {'parts': [{'text': 'ok'}]}}]})
        if url.endswith('/messages'):
            return Answer({'content': [{'type': 'text', 'text': 'ok'}], 'model': 'm'})
        if url.endswith('/api/chat'):
            return Answer({'message': {'content': 'ok'}, 'model': 'm'})
        return Answer({'choices': [{'message': {'content': 'ok'}}], 'model': 'm'})
    monkeypatch.setattr(providers, 'urlopen', fake_urlopen)
    img = (b'\xff\xd8 photo', 'image/jpeg')
    msgs = [{'role': 'user', 'content': 'read it'}]
    for provider in ('anthropic', 'openai', 'gemini', 'ollama'):
        assert providers.request_chat_full(provider, 'm-x', msgs, 'k', '', image=img)['text'] == 'ok'
    anthropic, openai, gemini, ollama = (json.loads(b) for b in sent)
    assert anthropic['messages'][-1]['content'][0]['type'] == 'image'
    assert 'data:image/jpeg;base64,' in json.dumps(openai)
    assert 'inline_data' in json.dumps(gemini) or 'inlineData' in json.dumps(gemini)
    assert ollama['messages'][-1]['images']
    assert msgs == [{'role': 'user', 'content': 'read it'}]   # the caller's messages are left as they were


# ======================================================================= the engine: read, then deleted
def test_photos_of_notes_lists_and_sketches_are_read_then_deleted(hub):
    handle, api, agent = hub
    tmp = handle.engine.root / 'tmp' / 'capture'
    photo = jpeg(Image.new('RGB', (3000, 2000), 'white'))
    results = {}
    for kind in ('notes', 'todo', 'sketch'):
        job = raw(api, 'POST', '/api/v1/capture?kind=' + kind + '&backend=claude-code', photo)
        assert job['state'] == 'running' and job['label'] == 'Claude'
        r = wait(api, job['id'])
        assert r['state'] == 'done', r['error']
        assert r['photo_kept'] is False
        results[kind] = r['result']
        api.call('GET', '/api/v1/capture/' + job['id'], expect=404)   # read once: then forgotten
    assert results['notes']['title'] == 'KCl calibration' and '[[drawing 1]]' in results['notes']['markdown']
    assert len(results['notes']['drawings']) == 1 and 'script' not in results['notes']['drawings'][0]
    assert results['todo']['list'] == 'Lab' and results['todo']['tasks'][0]['subtasks'] == ['call supplier']
    assert results['sketch']['title'] == 'Tip and sample' and 'onload' not in results['sketch']['svg']
    # the agent saw the photo in its own folder; the folder, the photo and the agent's session are gone
    folders = agent['seen'].read_text().split()
    assert len(folders) == 3 and not any(Path(f).exists() for f in folders)
    assert list(tmp.iterdir()) == []
    projects = agent['home'] / '.claude' / 'projects'
    assert not projects.exists() or list(projects.iterdir()) == []
    # nothing of the photos anywhere in the data folder
    big = [p for p in handle.engine.root.rglob('*') if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg', '.png')]
    assert big == []


def test_a_sketch_traced_on_this_computer_and_errors(hub):
    handle, api, agent = hub
    r = wait(api, raw(api, 'POST', '/api/v1/capture?kind=sketch&local=1', paper_sketch())['id'])
    assert r['state'] == 'done' and r['result']['traced'] is True and '<path' in r['result']['svg']
    assert not agent['seen'].exists()                     # no model was asked
    blank = wait(api, raw(api, 'POST', '/api/v1/capture?kind=sketch&local=1', jpeg(Image.new('RGB', (600, 400), 'white')))['id'])
    assert blank['state'] == 'error' and 'drawing' in blank['error']
    raw(api, 'POST', '/api/v1/capture?kind=notes&local=1', paper_sketch(), expect=400)
    raw(api, 'POST', '/api/v1/capture?kind=letters', paper_sketch(), expect=400)
    raw(api, 'POST', '/api/v1/capture?kind=notes&backend=fake', paper_sketch(), expect=400)   # cannot read pictures
    raw(api, 'POST', '/api/v1/capture?kind=notes', b'nonsense', expect=400)
    assert list((handle.engine.root / 'tmp' / 'capture').iterdir()) == []


def test_leftover_photos_are_wiped_when_the_engine_starts(tmp_path, stand_in):
    leftover = tmp_path / 'data' / 'tmp' / 'capture' / 'abc'
    leftover.mkdir(parents=True)
    (leftover / 'photo.jpg').write_bytes(b'x')
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    try:
        assert not leftover.exists()
    finally:
        handle.stop()


def test_a_failing_agent_still_deletes_the_photo(tmp_path):
    from agent_hub import capture
    caps = capture.Captures(tmp_path, lambda: [{'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude'}])
    seen = []

    def boom(backend, kind, folder, name):
        seen.append(folder)
        assert (folder / name).is_file()
        raise RuntimeError('the agent crashed')
    caps.ask_subscription = boom
    job = caps.start('notes', jpeg(Image.new('RGB', (100, 100), 'white')))
    end = time.time() + 10
    while caps.jobs.get(job['id'], {}).get('state') == 'running':
        assert time.time() < end
        time.sleep(0.05)
    r = caps.get(job['id'])
    assert r['state'] == 'error' and 'crashed' in r['error'] and r['photo_kept'] is False
    assert seen and not seen[0].exists()


# ======================================================================= pictures in notes
def test_pictures_are_added_to_notes_small_and_pruned(hub):
    handle, api, _ = hub
    n = api.post('/api/v1/notes', {'title': 'Pics', 'body': '', 'kind': 'md'})
    big = jpeg(Image.new('RGB', (4000, 3000), (120, 160, 200)), quality=98)
    a = raw(api, 'POST', f'/api/v1/notes/{n["id"]}/images?name=' + urllib.parse.quote('My photo.JPG'), big)
    assert a['ref'] == f'![My photo](picture:{a["name"]})' and a['size'] < len(big)
    back = api.call('GET', f'/api/v1/notes/{n["id"]}/images/{a["name"]}')
    assert max(Image.open(io.BytesIO(back)).size) <= 2400
    svg = raw(api, 'POST', f'/api/v1/notes/{n["id"]}/images?name=d.svg',
              b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><script>x</script><path d="M0 0L9 9"/></svg>')
    assert b'script' not in api.call('GET', f'/api/v1/notes/{n["id"]}/images/{svg["name"]}')
    raw(api, 'POST', f'/api/v1/notes/{n["id"]}/images?name=x.exe', b'MZ', expect=400)
    api.call('GET', f'/api/v1/notes/{n["id"]}/images/..%2Fnotes.json', expect=404)
    # a picture taken out of the note is deleted after a day; one still in it stays
    files = [p for p in handle.engine.root.rglob(a['name'])]
    assert len(files) == 1
    old = time.time() - 2 * 86400
    for p in files[0].parent.iterdir():
        os.utime(p, (old, old))
    api.call('PUT', f'/api/v1/notes/{n["id"]}', {'body': a['ref'] + '\n'})
    assert files[0].exists() and not (files[0].parent / svg['name']).exists()
    api.call('DELETE', f'/api/v1/notes/{n["id"]}')
    assert not files[0].parent.exists()


def test_markdown_draws_note_pictures():
    js = (ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js' / 'ui.js').read_text(encoding='utf8')
    assert 'data-note-image' in js


# ======================================================================= on the phone
def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('playwright is not installed')
    if sys.platform.startswith('linux'):
        os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(Path(os.environ.get('XDG_CACHE_HOME') or
                                                                    Path('/root/.cache')) / 'ms-playwright'))
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except Exception as exc:
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not available: {str(exc).splitlines()[0]}')
    return pw, browser


def _phone(handle, api, browser, errors, route):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
    ctx.add_init_script("localStorage.setItem('mona-capture-model', 'claude-code')")
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(handle.url + route)
    return page


def test_on_the_phone_a_photo_becomes_tasks_and_a_note(hub, tmp_path):
    handle, api, agent = hub
    photo = tmp_path / 'IMG_0001.jpg'
    photo.write_bytes(jpeg(Image.new('RGB', (3000, 4000), 'white')))
    pw, browser = _browser()
    errors = []
    try:
        page = _phone(handle, api, browser, errors, '/#/todo')
        page.wait_for_selector('.todo-quick')
        page.click('.todo-quick button[title^="Take a photo"]')
        with page.expect_file_chooser() as fc:
            page.click('.menu-item:has-text("Photo of a handwritten list")')
        assert fc.value.element.get_attribute('capture') == 'environment'
        fc.value.set_files(str(photo))
        page.wait_for_selector('.scan-task', timeout=30000)
        assert page.locator('.scan-task').count() == 2
        page.locator('.scan-task input[type=text]').first.fill('Order liquid helium')
        page.click('button:has-text("Add the tasks")')
        page.wait_for_selector('text=2 tasks added')
        tasks = api.get('/api/v1/todo/tasks?view=all')['tasks'] + api.get('/api/v1/todo/tasks?view=completed')['tasks']
        titles = {t['title']: t for t in tasks}
        assert 'Order liquid helium' in titles and titles['Clean tip']['done'] is True
        lists = {l['id']: l['name'] for l in api.get('/api/v1/todo/lists')['lists']}
        assert lists[titles['Order liquid helium']['list']] == 'Lab'

        page.goto(handle.url + '/#/notes')
        page.wait_for_selector('.notes-filters')
        page.click('.notes-filters button[title^="A photo of handwritten"]')
        with page.expect_file_chooser() as fc:
            page.click('.menu-item:has-text("Photo of handwritten notes")')
        fc.value.set_files(str(photo))
        page.wait_for_selector('.capture-drawing img', timeout=30000)
        page.click('button:has-text("Create the note")')
        page.wait_for_selector('.note-figure img[src^="blob:"]', timeout=15000)
        notes = api.get('/api/v1/notes')
        notes = notes.get('notes', notes) if isinstance(notes, dict) else notes
        made = api.get('/api/v1/notes/' + next(n['id'] for n in notes if n['title'] == 'KCl calibration'))
        assert '![drawing-1](picture:' in made['body'] and '[[drawing' not in made['body']
        assert list((handle.engine.root / 'tmp' / 'capture').iterdir()) == []
        assert errors == []
    finally:
        browser.close()
        pw.stop()
