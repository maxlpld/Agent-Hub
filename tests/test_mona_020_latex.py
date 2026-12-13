"""Mona 0.20: LaTeX lives in the Code page; LaTeX without an administrator (Mona's own engine); packages by name;
one Import for everything; no other product is named on the document pages."""
from __future__ import annotations

import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js'


@pytest.fixture
def docs(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.documents import settings, tex
    monkeypatch.setattr(tex, 'EXTRA_DIRS', [])
    settings.configure(tmp_path / 'data')
    (tmp_path / 'data').mkdir(exist_ok=True)
    return tmp_path


class Reply(io.BytesIO):
    def __init__(self, data=b'', url=''):
        super().__init__(data)
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _archive(name='tectonic'):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        data = b'#!/bin/sh\necho "Tectonic 0.99.0"\n'
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        other = tarfile.TarInfo('../evil')
        other.size = 1
        t.addfile(other, io.BytesIO(b'x'))
    return buf.getvalue()


def test_the_engine_for_each_computer():
    from agent_hub.documents import tex_install as ti
    assert ti.target('linux', 'x86_64') == ('x86_64-unknown-linux-musl', 'tar.gz')
    assert ti.target('linux', 'aarch64') == ('aarch64-unknown-linux-musl', 'tar.gz')
    assert ti.target('darwin', 'arm64') == ('aarch64-apple-darwin', 'tar.gz')
    assert ti.target('win32', 'AMD64') == ('x86_64-pc-windows-msvc', 'zip')
    with pytest.raises(ti.InstallError):
        ti.target('linux', 'riscv64')
    assert ti.asset_url('0.15.0', 'x86_64-unknown-linux-musl', 'tar.gz').endswith(
        '/download/tectonic%400.15.0/tectonic-0.15.0-x86_64-unknown-linux-musl.tar.gz')


def test_one_click_installs_monas_own_engine_into_its_data_folder(docs, monkeypatch):
    from agent_hub.documents import tex, tex_install as ti
    monkeypatch.setattr(ti, 'target', lambda *a: ('x86_64-unknown-linux-musl', 'tar.gz'))
    asked = []

    def opener(url, timeout=0):
        asked.append(url)
        if url.endswith('/latest'):
            return Reply(b'', 'https://example.org/releases/tag/tectonic%400.99.0')
        return Reply(_archive())
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        return type('R', (), {'returncode': 0, 'stdout': 'Tectonic 0.99.0', 'stderr': ''})()
    lines = []
    exe = ti.install_engine(lines.append, opener, run)
    import os
    assert Path(exe) == docs / 'data' / 'tools' / 'tectonic'
    if os.name != 'nt':                                      # (the test installs the Linux build everywhere)
        assert Path(exe).stat().st_mode & 0o111
    assert not (docs / 'data' / 'evil').exists() and not (docs / 'evil').exists()      # only the program is taken
    assert 'tectonic-0.99.0-x86_64-unknown-linux-musl.tar.gz' in asked[1] and ran[0][1] == '--version'
    if os.name != 'nt':
        assert tex.which('tectonic') == exe and 'tectonic' in tex.available_engines()     # found from then on
    # a download that does not start on this computer is removed, and the error says what to do
    (docs / 'data' / 'tools' / 'tectonic').unlink()
    bad = lambda cmd, **kw: type('R', (), {'returncode': 1, 'stdout': '', 'stderr': 'cannot execute'})()   # noqa: E731
    with pytest.raises(ti.InstallError, match='could not be installed'):
        ti.install_engine(lines.append, opener, bad)
    assert not (docs / 'data' / 'tools' / 'tectonic').exists()


def test_packages_are_found_by_name_or_by_what_they_do(docs):
    from agent_hub.documents import tex_install as ti
    rows = [{'key': 'siunitx', 'name': 'siunitx', 'caption': 'A comprehensive (SI) units package'},
            {'key': 'siunitx-doc', 'name': 'siunitx-doc', 'caption': 'More on units'},
            {'key': 'mhchem', 'name': 'mhchem', 'caption': 'Typeset chemical formulas'},
            {'key': 'units', 'name': 'units', 'caption': 'Typeset units'}]
    calls = []

    def opener(url, timeout=0):
        calls.append(url)
        return Reply(json.dumps(rows).encode())
    assert [p['key'] for p in ti.search('siunitx', opener=opener)] == ['siunitx', 'siunitx-doc']
    assert [p['key'] for p in ti.search('chemical formulas', opener=opener)] == ['mhchem']
    assert ti.search('unit', opener=opener)[0]['key'] == 'units' and ti.search('', opener=opener) == []
    assert len(calls) == 1                                   # the catalogue is kept (a week)


def test_a_package_goes_into_the_personal_tex_folder(docs, monkeypatch):
    from agent_hub.documents import tex_install as ti
    home = docs / 'texmf'
    monkeypatch.setattr(ti, 'texmf_home', lambda: home)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('tex/latex/demo/demo.sty', '% demo')
        z.writestr('../outside.txt', 'no')
    asked = []

    def opener(url, timeout=0):
        asked.append(url)
        if '/json/' in url:
            return Reply(json.dumps({'ctan': {'path': '/macros/latex/contrib/demo'}}).encode())
        return Reply(buf.getvalue())
    assert ti.install_from_ctan('demo', lambda *a: None, opener) is True
    assert (home / 'tex' / 'latex' / 'demo' / 'demo.sty').read_text() == '% demo'
    assert not (docs / 'outside.txt').exists()
    assert asked[1].endswith('/install/macros/latex/contrib/demo.tds.zip')


def test_import_adapts_to_what_is_given(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    from engine_helpers import Api
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    try:
        api = Api(handle.url, handle.token())
        tex_file = b'\\documentclass{article}\\begin{document}Hi\\end{document}'
        one = api.call('POST', '/api/v1/docs/latex/import?name=My%20paper.tex', raw=tex_file, headers={'Content-Type': 'application/octet-stream'})
        assert one['name'] == 'My paper' and one['main'] == 'My paper.tex'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('main.tex', tex_file.decode())
            z.writestr('refs.bib', '')
        two = api.call('POST', '/api/v1/docs/latex/import?name=Thesis.zip', raw=buf.getvalue(), headers={'Content-Type': 'application/zip'})
        assert two['name'] == 'Thesis' and two['main'] == 'main.tex'
        assert api.get('/api/v1/docs/latex/packages?search=')['packages'] == []
        assert 'own_engine' in api.get('/api/v1/docs/latex')
    finally:
        handle.stop()


def test_latex_is_part_of_the_code_page():
    app = (JS / 'app.js').read_text(encoding='utf8')
    assert "item('latex'" not in app and "item('slides', 'Presentations', 'slides', 'Ctrl+8')" in app
    assert "view === 'code' && state.view === 'latex'" in app            # Code stays lit in the LaTeX editor
    code = (JS / 'code.js').read_text(encoding='utf8')
    assert 'latex.codeCard()' in code and "kind: 'ghost back-btn'" in code and "store(LAST, '');" in code
    latex = (JS / 'latex.js').read_text(encoding='utf8')
    assert "kind: 'ghost back-btn'" in latex and 'importAny()' in latex and "button('Install LaTeX'" in latex


def test_no_other_product_is_named_on_the_document_pages():
    import re
    for name in ('latex.js', 'slides.js', 'code.js'):
        text = (JS / name).read_text(encoding='utf8')
        strings = re.findall(r"'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`", text)
        shown = [s for s in strings if re.search(r'Overleaf|PowerPoint|Tectonic|MiKTeX|TeX Live', s)
                 and not re.search(r'/api/|overleaf_|^.overleaf.$', s)]
        assert shown == [], (name, shown[:3])
    for f in (ROOT / 'src' / 'agent_hub' / 'resources' / 'document_templates').rglob('*'):
        if f.is_file() and f.suffix in ('.tex', '.md', '.json'):
            assert 'SPM Studio' not in f.read_text(encoding='utf8') and 'Overleaf' not in f.read_text(encoding='utf8'), f


# ------------------------------------------------------------------ 0.20.1
def test_guides_and_templates_of_an_earlier_version_are_brought_up_to_date(docs):
    from agent_hub.documents import settings, store, templates
    roots = store.ensure()
    guide = roots['latex'] / 'README.md'
    guide.write_text('# LaTeX projects of Mona\n\nEach folder here is one LaTeX project, like an Overleaf project: …', encoding='utf8')
    store.ensure()
    assert 'Overleaf' not in guide.read_text(encoding='utf8') and "Mona's Code page" in guide.read_text(encoding='utf8')
    guide.write_text('My own notes')                       # a guide the user wrote stays
    store.ensure()
    assert guide.read_text(encoding='utf8') == 'My own notes'
    folder = templates.folder('latex')
    (folder / 'README.md').write_text('# LaTeX templates — how to build one for SPM Studio', encoding='utf8')
    (folder / 'mine.tex').write_text('my own template')
    templates.folder('latex')
    assert 'SPM Studio' not in (folder / 'README.md').read_text(encoding='utf8') and (folder / 'mine.tex').read_text() == 'my own template'


def test_a_virtual_environment_is_only_asked_for_python_code(tmp_path):
    from agent_hub.code import pyenv
    notes = tmp_path / 'notes'
    notes.mkdir()
    (notes / 'README.md').write_text('# hi')
    assert pyenv.info(notes)['has_python'] is False
    code = tmp_path / 'code'
    (code / 'pkg').mkdir(parents=True)
    (code / 'pkg' / 'mod.py').write_text('x = 1')
    assert pyenv.info(code)['has_python'] is True
    js = (JS / 'code.js').read_text(encoding='utf8')
    assert 'warn-pill' not in js and '!py.venv && py.has_python' in js and "notice('This folder has no virtual environment yet.'" in js


def test_the_code_start_screen_shows_linked_applications_not_monas_own_documents():
    js = (JS / 'code.js').read_text(encoding='utf8')
    assert "if (app === 'Mona') continue;" in js and "class: 'home-card linked-app'" in js
    for name in ('code.js', 'latex.js', 'slides.js'):
        assert "kind: 'ghost back-btn'" in (JS / name).read_text(encoding='utf8'), name
