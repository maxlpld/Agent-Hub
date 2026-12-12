"""0.17: a host folder may carry a guide; every agent working there is told to read it first — on the Code page, and
in chats of a Mona that runs on its own (app, background service) while SPM Studio registered its folders."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture
def spm(tmp_path):
    scripts = tmp_path / 'spm' / 'scripts'
    sub = scripts / 'my_tool'
    sub.mkdir(parents=True)
    (scripts / 'README.md').write_text('# How to build a script')
    themes = tmp_path / 'spm' / 'customization' / 'themes'
    themes.mkdir(parents=True)
    (themes / 'README.md').write_text('# Themes')
    data = tmp_path / 'data'
    (data / 'engine').mkdir(parents=True)
    (data / 'engine' / 'host-folders.json').write_text(json.dumps({'host': 'SPM Studio', 'folders': [
        {'name': 'My scripts', 'path': str(scripts), 'hint': 'scripts', 'guide': str(scripts / 'README.md')},
        {'name': 'Themes', 'path': str(themes), 'guide': str(themes / 'README.md')},
        {'name': 'Gone', 'path': str(tmp_path / 'nope'), 'guide': str(tmp_path / 'nope' / 'README.md')}]}))
    return {'scripts': scripts, 'sub': sub, 'themes': themes, 'data': data}


def test_code_folders_keep_existing_guides(spm):
    from agent_hub.host import code_folders_of
    got = code_folders_of(spm['data'])
    assert [f['name'] for f in got['folders']] == ['My scripts', 'Themes']
    assert got['folders'][0]['guide'].endswith('README.md')


def test_the_nearest_guide_applies_to_sub_folders(spm, tmp_path):
    from agent_hub.host import folder_guide
    assert folder_guide(spm['sub'], spm['data']).endswith(str(Path('scripts') / 'README.md'))
    assert folder_guide(spm['themes'], spm['data']).endswith(str(Path('themes') / 'README.md'))
    other = tmp_path / 'project'
    other.mkdir()
    assert folder_guide(other, spm['data']) == ''
    (other / 'AGENTS.md').write_text('rules')
    assert folder_guide(other, spm['data']).endswith('AGENTS.md')


def test_a_standalone_engine_tells_the_agent_about_the_host_folders(spm):
    from agent_hub.host import host_folders_text
    text = host_folders_text(spm['data'])
    assert 'SPM Studio' in text and 'read its' in text and str(spm['scripts'] / 'README.md') in text


def test_context_build_adds_host_folders_only_without_a_host_context(spm, tmp_path):
    from agent_hub import context
    chat = {'id': 'c1'}
    path = context.build(chat, None, [], {}, spm['data'], tmp_path, [tmp_path], True)
    assert 'SPM Studio on this computer' in path.read_text(encoding='utf8')
    path = context.build(chat, None, [], {}, spm['data'], tmp_path, [tmp_path], False)
    assert 'SPM Studio on this computer' not in path.read_text(encoding='utf8')


def test_contract_is_1_7():
    from agent_hub import host
    assert host.CONTRACT == (1, 7) and host.compatible((1, 3)) and host.compatible((1, 6))


def test_web_view_makes_quick_types_known_first():
    """The fix of SPM Studio closing when the panel opened (PySide6 6.12 + an application event filter)."""
    source = (Path(__file__).resolve().parents[1] / 'src/agent_hub/shell.py').read_text(encoding='utf8')
    init = source[source.index('class HubWebView'):]
    init = init[:init.index('def _permission')]
    assert '_known_quick_types()' in init.split('QWebEngineView(self)')[0]
    assert 'import PySide6.QtQuick' in source
