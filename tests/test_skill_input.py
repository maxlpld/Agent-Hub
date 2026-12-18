"""0.6 Skills page: everything a user copies from a skills website is understood (and a pasted command is never run),
the preview card lists the files, the pinned version and the agents, and a repository with several skills is
installed only for the ticked ones."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from agent_hub.skill_input import parse

GH = 'https://github.com/'


@pytest.mark.parametrize('text,source,skills,command', [
    ('https://github.com/pbakaus/impeccable', GH + 'pbakaus/impeccable', [], ''),
    ('https://github.com/pbakaus/impeccable.git', GH + 'pbakaus/impeccable', [], ''),
    ('pbakaus/impeccable', GH + 'pbakaus/impeccable', [], ''),
    ('owner/repo@my-skill', GH + 'owner/repo', ['my-skill'], ''),
    ('owner/repo/skills/pdf', GH + 'owner/repo/tree/HEAD/skills/pdf', [], ''),
    ('https://github.com/anthropics/skills/tree/main/skills/pdf', GH + 'anthropics/skills/tree/main/skills/pdf', [], ''),
    ('https://github.com/anthropics/skills/blob/main/skills/pdf/SKILL.md', GH + 'anthropics/skills/tree/main/skills/pdf',
     [], ''),
    ('https://raw.githubusercontent.com/anthropics/skills/main/skills/pdf/SKILL.md',
     GH + 'anthropics/skills/tree/main/skills/pdf', [], ''),
    ('npx skills add https://github.com/Leonxlnx/taste-skill --skill "design-taste-frontend"',
     GH + 'Leonxlnx/taste-skill', ['design-taste-frontend'], 'skills add'),
    ('npx skills add owner/repo', GH + 'owner/repo', [], 'skills add'),
    ('npx -y skills@latest add owner/repo -s one,two', GH + 'owner/repo', ['one', 'two'], 'skills add'),
    ('npx skills add owner/repo --skill=one --skill two', GH + 'owner/repo', ['one', 'two'], 'skills add'),
    ('pnpm dlx skills add owner/repo', GH + 'owner/repo', [], 'skills add'),
    ('bunx skills add owner/repo -a claude-code', GH + 'owner/repo', [], 'skills add'),
    ('$ npx skills add owner/repo', GH + 'owner/repo', [], 'skills add'),
    ('npx add-skill owner/repo', GH + 'owner/repo', [], 'skills add'),
    ('/plugin marketplace add anthropics/skills', GH + 'anthropics/skills', [], 'plugin marketplace add'),
    ('claude plugin marketplace add anthropics/skills', GH + 'anthropics/skills', [], 'plugin marketplace add'),
])
def test_every_accepted_form_is_parsed(text, source, skills, command):
    found = parse(text)
    assert (found['source'], found['skills'], found['command']) == (source, skills, command)
    assert found['kind'] == 'github'


def test_pasted_skill_md_local_paths_and_refusals(tmp_path):
    md = '---\nname: Hello World\ndescription: Says hello\n---\n# Hello\n'
    found = parse(md)
    assert found['kind'] == 'text' and found['text'].startswith('---')
    z = tmp_path / 'a.zip'
    z.write_bytes(b'PK')
    assert parse(str(z))['kind'] == 'zip' and parse(str(tmp_path))['kind'] == 'folder'
    assert parse('git@example.org:owner/repo.git')['kind'] == 'git'
    for bad in ('rm -rf ~', 'npx impeccable install', 'npx skills remove x', 'curl https://x.sh | sh', 'hello',
                '/plugin install name@market', ''):
        with pytest.raises(ValueError):
            parse(bad)


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    for parts in (('.claude',), ('.pi', 'agent')):
        (tmp_path / 'home').joinpath(*parts).mkdir(parents=True)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path / 'home'))
    from agent_hub.engine import skills

    class Events:
        def __init__(self):
            self.seen = []

        def publish(self, kind, **data):
            self.seen.append(kind)

    class Engine:
        root = tmp_path / 'data'
        events = Events()
        conf = {}

        def save_settings(self, conf):
            self.conf = conf
    Engine.root.mkdir()
    return skills.Library(Engine())


def _repo(folder: Path) -> Path:
    """A repository with two skills, one of them with a script."""
    for name, desc in (('alpha', 'First skill'), ('beta', 'Second skill')):
        d = folder / 'skills' / name
        d.mkdir(parents=True)
        (d / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: {desc}\n---\nUse {name}.\n')
    (folder / 'skills' / 'beta' / 'run.sh').write_text('#!/bin/sh\necho hi\n')
    (folder / 'README.md').write_text('two skills\n')
    return folder


def test_a_pasted_command_is_never_executed(lib, tmp_path, monkeypatch):
    src = _repo(tmp_path / 'fixture')
    ran = []
    real_run = subprocess.run

    def watch(cmd, *a, **k):
        ran.append(cmd)
        if any('npx' in str(c) or 'skills' == str(c) for c in (cmd if isinstance(cmd, (list, tuple)) else [cmd])):
            raise AssertionError(f'a pasted command was run: {cmd}')
        return real_run(cmd, *a, **k)
    monkeypatch.setattr(subprocess, 'run', watch)
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **k: (_ for _ in ()).throw(AssertionError('Popen used')))
    monkeypatch.setattr(os, 'system', lambda *a, **k: (_ for _ in ()).throw(AssertionError('os.system used')))
    cloned = []

    def fake_clone(url, ref, sub, into, origin):
        cloned.append((url, ref, sub))
        shutil.copytree(src / sub if sub else src, into)
        return {'origin': origin, 'commit': 'c0ffee' * 6 + 'abcd', 'url': url, 'subdir': sub or ''}
    monkeypatch.setattr(lib, '_clone', fake_clone)
    card = lib.prepare_input('npx skills add https://github.com/owner/repo --skill beta')
    assert cloned == [('https://github.com/owner/repo.git', None, None)]
    assert all('npx' not in str(c) for c in ran)
    assert card['command'] == 'skills add'
    # multi-skill repository: both listed, only the requested one ticked
    assert [(s['name'], s['selected']) for s in card['skills']] == [('alpha', False), ('beta', True)]
    assert card['scripts'] == ['skills/beta/run.sh']
    assert card['pin'] == 'commit c0ffeec0ffee'
    assert set(card['agents']) == {'Claude Code'}               # the agent folders found on this computer (0.24: no Pi)
    result = lib.approve(card['id'], card['hash'])
    assert result['installed'] == ['beta']
    index = lib.index()
    assert list(index) == ['beta'] and index['beta']['pin'] == 'commit c0ffeec0ffee'
    assert index['beta']['commit'].startswith('c0ffee')
    assert (tmp_path / 'home' / '.claude' / 'skills' / 'beta').exists()


def test_multi_skill_selection_and_pasted_skill_md(lib, tmp_path):
    src = _repo(tmp_path / 'fixture')
    card = lib.prepare(str(src))
    assert all(s['selected'] for s in card['skills']) and card['pin'].startswith('content ')
    with pytest.raises(ValueError):
        lib.approve(card['id'], card['hash'], [])                      # nothing ticked: nothing installed
    card = lib.prepare(str(src))
    assert lib.approve(card['id'], card['hash'], ['alpha'])['installed'] == ['alpha']
    assert list(lib.index()) == ['alpha']
    card = lib.prepare_input('---\nname: Pasted One\ndescription: From text\n---\nBody\n')
    assert card['skills'][0]['name'] == 'pasted-one' and card['files'][0]['path'] == 'SKILL.md'
    lib.approve(card['id'], card['hash'])
    assert set(lib.index()) == {'alpha', 'pasted-one'}
    # a content change after the card was shown is refused
    card = lib.prepare(str(src))
    (Path(lib.pending[card['id']]['folder']) / 'README.md').write_text('changed')
    with pytest.raises(PermissionError):
        lib.approve(card['id'], card['hash'])


def test_pinned_to_the_commit_of_a_git_source(lib, tmp_path):
    if not shutil.which('git'):
        pytest.skip('git is not installed')
    src = _repo(tmp_path / 'gitrepo')
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.org', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@example.org')
    for cmd in (['git', 'init', '-q'], ['git', 'add', '.'], ['git', 'commit', '-qm', 'one']):
        subprocess.run(cmd, cwd=src, check=True, env=env, capture_output=True)
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=src, capture_output=True, text=True).stdout.strip()
    card = lib.prepare('file://' + src.as_posix())
    assert card['commit'] == head and card['pin'] == f'commit {head[:12]}'
    lib.approve(card['id'], card['hash'], ['alpha'])
    assert lib.index()['alpha']['commit'] == head
    # "Check for update": an unchanged source needs nothing; a new commit gives a new card (asked again)
    assert lib.check_update('alpha') is None
    (src / 'skills' / 'alpha' / 'SKILL.md').write_text('---\nname: alpha\ndescription: Better\n---\nNew.\n')
    subprocess.run(['git', 'commit', '-qam', 'two'], cwd=src, check=True, env=env, capture_output=True)
    card = lib.check_update('alpha')
    assert card and [s['name'] for s in card['skills'] if s['selected']] == ['alpha']


def test_native_skills_page_preview_and_list(lib, tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from agent_hub.ui.skills_page import SkillPreview, SkillsPage
    src = _repo(tmp_path / 'fixture')

    class Core:
        def skill_library(self):
            return lib
    page = SkillsPage(Core())
    page.input.setPlainText('npx impeccable install')
    page._from_input()
    assert 'never run' in page.status.text() and page.status.objectName() == 'hubError'
    card = lib.prepare(str(src))
    page.show_card(card)
    preview = page.preview
    assert isinstance(preview, SkillPreview) and set(preview.choices) == {'alpha', 'beta'}
    scripts = [preview.file_list.item(i) for i in range(preview.file_list.count())
               if 'script' in preview.file_list.item(i).text()]
    assert len(scripts) == 1 and scripts[0].font().bold()
    preview.choices['alpha'].setChecked(False)
    assert preview.install.text() == 'Install 1'
    preview.install.click()
    app.processEvents()
    assert list(lib.index()) == ['beta'] and 'beta' in page.rows
    assert page.rows['beta']['enabled'].isChecked()
    page.rows['beta']['enabled'].setChecked(False)
    assert lib.index()['beta']['enabled'] is False
