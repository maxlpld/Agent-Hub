"""Section 4 of the UX patch: Agent Hub and a host app (SPM Studio) use one shared data folder and one engine, in
both install orders; never two engines on the same data; the newer engine serves both; a native window hands the
folder over when nothing runs there."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]


class SPMLikeHost:
    """A host app like SPM Studio: its own label and a legacy folder of an older version, but the shared data
    folder (it does not override ``data_dir``)."""

    def __new__(cls, legacy=None):
        from agent_hub import host

        class _Host(host.Host):
            name = 'spm-like'
            label = 'Host App'
            contract = (1, 2)

            def legacy_data_dirs(self):
                return [legacy] if legacy else []
        return _Host()


def _chat(api, title):
    chat = api.post('/api/v1/chats', {'title': title, 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'hello'})
    api.wait(lambda: (api.get(f"/api/v1/chats/{chat['id']}").get('run') or {}).get('state') == 'done')
    return chat


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    return tmp_path


def test_one_engine_per_data_folder(home):
    from agent_hub.engine.lock import owner
    from agent_hub.engine.runner import start
    root = home / 'shared'
    first = start(root, detect=False, ticker=False)
    try:
        assert owner(root) == os.getpid()
        with pytest.raises(RuntimeError, match='already running'):
            start(root, detect=False, ticker=False)
    finally:
        first.stop()
    assert owner(root) == 0
    again = start(root, detect=False, ticker=False)                  # free again after the first stopped
    again.stop()


def test_agent_hub_first_then_the_host_app_finds_the_same_data_and_engine(home):
    from agent_hub import host
    from agent_hub.engine.runner import open_shared, start
    from agent_hub.paths import hub_dir
    shared = Path(hub_dir())
    # 1) Agent Hub installed alone: chats, a setting, a skill
    standalone = start(shared, detect=False, ticker=False)
    install_fake(standalone.engine)
    api = Api(standalone.url, standalone.token())
    chat = _chat(api, 'Made in the standalone app')
    api.call('PUT', '/api/v1/settings', {'routing_profile': 'eco'})
    (shared / 'skills').mkdir(exist_ok=True)
    (shared / 'skills' / 'skills.json').write_text(json.dumps({'notes': {'enabled': True}}))
    # 2) the host app is installed later and opens its panel while the standalone engine runs: it connects
    host.set_host(SPMLikeHost())
    assert Path(host.current().data_dir()) == shared                       # same folder, no second setup
    decision = open_shared()
    assert decision['mode'] == 'connect' and decision['url'] == standalone.url
    other = Api(decision['url'], decision['token'])
    assert any(c['id'] == chat['id'] for c in other.get('/api/v1/chats')['chats'])
    assert other.get('/api/v1/settings')['routing_profile'] == 'eco'
    standalone.stop()
    # 3) the standalone app is closed: the host app starts the engine itself, on the same data
    assert open_shared()['mode'] == 'start'
    mine = start(None, detect=False, ticker=False)
    try:
        api2 = Api(mine.url, mine.token())
        assert any(c['id'] == chat['id'] for c in api2.get('/api/v1/chats')['chats'])
        assert api2.get('/api/v1/settings')['routing_profile'] == 'eco'
        assert 'notes' in json.loads((Path(mine.engine.root) / 'skills' / 'skills.json').read_text())
    finally:
        mine.stop()


def test_host_app_first_then_agent_hub_and_the_older_location_is_copied_once(home):
    from agent_hub import host
    from agent_hub.engine.runner import open_shared, start
    from agent_hub.paths import hub_dir
    legacy = home / 'old-host-data' / 'agent_hub'
    (legacy / 'chats').mkdir(parents=True)
    (legacy / 'chats' / 'c0a1b2c3d4e5f6a7b.json').write_text(json.dumps({
        'id': 'c0a1b2c3d4e5f6a7b', 'title': 'From the older version', 'messages': [], 'project': '', 'updated': 1.0}))
    (legacy / 'projects.json').write_text('[]')
    before = sorted(p.name for p in legacy.rglob('*'))
    # 1) the host app is set up first: the older location is copied into the shared folder (never moved)
    host.set_host(SPMLikeHost(legacy))
    first = start(None, detect=False, ticker=False)
    try:
        api = Api(first.url, first.token())
        assert any(c['title'] == 'From the older version' for c in api.get('/api/v1/chats')['chats'])
        api.call('PUT', '/api/v1/settings', {'usage_rings': False})
    finally:
        first.stop()
    assert sorted(p.name for p in legacy.rglob('*')) == before            # the original is untouched
    # 2) the standalone Agent Hub is installed later: same folder, same chats and settings; no copy again
    host.set_host(host.Host())
    assert open_shared()['mode'] == 'start'
    second = start(None, detect=False, ticker=False)
    try:
        api = Api(second.url, second.token())
        titles = [c['title'] for c in api.get('/api/v1/chats')['chats']]
        assert titles.count('From the older version') == 1
        assert api.get('/api/v1/settings')['usage_rings'] is False
        assert Path(second.engine.root) == Path(hub_dir())
    finally:
        second.stop()


def test_the_newer_engine_serves_both(home, monkeypatch):
    import agent_hub
    from agent_hub.engine.lock import owner
    from agent_hub.engine.runner import open_shared, start
    root = home / 'shared'
    old = start(root, detect=False, ticker=False)
    install_fake(old.engine)
    handed = []
    old.on_handoff.append(lambda: handed.append(1))
    # a busy older engine keeps serving (it is never stopped under a running agent)
    api = Api(old.url, old.token())
    busy = api.post('/api/v1/chats', {'title': 'long', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{busy['id']}/send", {'text': 'slow analysis'})
    monkeypatch.setattr(agent_hub, '__version__', '99.0.0')               # this app is newer
    decision = open_shared(root)
    assert decision['mode'] == 'connect' and 'working' in decision.get('note', '')
    api.wait(lambda: (api.get(f"/api/v1/chats/{busy['id']}").get('run') or {}).get('state') == 'done', timeout=15)
    # idle: the older engine hands the folder over and the newer one starts on the same data
    decision = open_shared(root)
    assert decision['mode'] == 'start' and owner(root) == 0
    end = time.time() + 5
    while not handed and time.time() < end:
        time.sleep(0.05)
    assert handed and old.stopped
    new = start(root, detect=False, ticker=False)
    try:
        assert any(c['id'] == busy['id'] for c in Api(new.url, new.token()).get('/api/v1/chats')['chats'])
    finally:
        new.stop()
    # the same version, or an older app: connect to what runs
    monkeypatch.setattr(agent_hub, '__version__', '0.0.1')
    again = start(root, detect=False, ticker=False)
    try:
        assert open_shared(root)['mode'] == 'connect'
    finally:
        again.stop()


def test_an_incompatible_running_engine_gives_the_contract_message(home, monkeypatch):
    from agent_hub import host
    from agent_hub.engine import runner
    root = home / 'shared'
    handle = runner.start(root, detect=False, ticker=False)
    try:
        real = runner.connect_local
        monkeypatch.setattr(runner, 'connect_local', lambda r=None, timeout=2.0: dict(real(r), contract=[1, 2]))
        monkeypatch.setattr(host, 'CONTRACT', (2, 0))                    # this app: another major contract
        decision = runner.open_shared(root)
        assert decision['mode'] == 'incompatible' and 'host contract' in decision['message']
    finally:
        handle.stop()


OWNER = textwrap.dedent('''
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from PySide6.QtCore import QCoreApplication, QTimer
    app = QCoreApplication([])
    from agent_hub.instance import InstanceGuard
    guard = InstanceGuard(sys.argv[2])
    assert guard.acquire()
    busy = sys.argv[3] == 'busy'
    def hand_over(reply):
        if busy:
            reply(False); return
        guard.release(); reply(True)
        QTimer.singleShot(200, app.quit)
    guard.handoffRequested.connect(hand_over)
    print('ready', flush=True)
    QTimer.singleShot(20000, app.quit)
    app.exec()
''')


@pytest.mark.parametrize('busy', [False, True])
def test_a_native_window_hands_the_folder_over_when_idle(home, busy):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from agent_hub.instance import acquire_shared
    root = home / 'shared'
    root.mkdir()
    script = home / 'owner.py'
    script.write_text(OWNER, encoding='utf8')
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    proc = subprocess.Popen([sys.executable, str(script), str(ROOT / 'src'), str(root), 'busy' if busy else 'idle'],
                            stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert proc.stdout.readline().strip() == 'ready'
        mode, guard = acquire_shared(root)
        if busy:
            assert mode == 'busy'                     # agents work there: it keeps the folder (brought to front)
        else:
            assert mode == 'native'                   # handed over: this app owns the same data now
            guard.release()
    finally:
        proc.kill()
        proc.wait(5)


ENGINE = textwrap.dedent('''
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from agent_hub.engine.runner import start
    handle = start(sys.argv[2], detect=False, ticker=False)
    print(handle.url, flush=True)
    time.sleep(20)
''')


def test_a_native_app_connects_to_a_running_engine(home):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from agent_hub.instance import acquire_shared
    root = home / 'shared'
    root.mkdir()
    script = home / 'engine.py'
    script.write_text(ENGINE, encoding='utf8')
    proc = subprocess.Popen([sys.executable, str(script), str(ROOT / 'src'), str(root)], stdout=subprocess.PIPE,
                            text=True, env=dict(os.environ))
    try:
        url = proc.stdout.readline().strip()
        mode, info = acquire_shared(root)              # the background service / the other app's engine runs
        assert mode == 'connect' and info['url'] == url
    finally:
        proc.kill()
        proc.wait(5)
