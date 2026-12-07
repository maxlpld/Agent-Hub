"""The Daily Paper in the native interface (offscreen Qt): the sidebar entry, the window showing an edition with its
article actions, and the settings page saving into the data folder."""
from __future__ import annotations

import time

import pytest

pytest.importorskip('PySide6')

from newspaper_helpers import FakeNet, SETTINGS, fake_generated_pages, make_hooks  # noqa: E402


@pytest.fixture
def qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def pump(app, seconds=0.3, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until is not None else True


@pytest.fixture
def core(qt, monkeypatch):
    from agent_hub import core as core_mod
    monkeypatch.setattr(core_mod.scheduler, 'detect_backends', lambda *a, **k: [])
    c = core_mod.HubCore()
    yield c
    c.shutdown()


def _edition(core, monkeypatch):
    """An edition prepared offline into the core's data folder."""
    from agent_hub.newspaper import job, settings
    fake_generated_pages(monkeypatch)
    settings.save(core.root, dict(SETTINGS))
    paper = job.Newspaper(core.root, make_hooks(FakeNet()))
    eid = paper.start(wait=True)
    assert paper.edition(eid)['status'] == 'ready'
    settings.save(core.root, {'enabled': False})          # the window's own schedule never starts another one
    return eid


def test_sidebar_entry_and_window_open(qt, core, monkeypatch):
    eid = _edition(core, monkeypatch)
    from agent_hub.ui.window import HubWindow
    w = HubWindow(core)
    w.resize(1100, 760)
    w.show()
    links = w.hub.organizer_links
    assert 'paper' in links.buttons and links.buttons['paper'].text() == 'Daily Paper'
    assert pump(qt, 2, until=lambda: links.badges['paper'].isVisible())        # a dot while unread
    links.buttons['paper'].click()
    from agent_hub.ui import newspaper_view
    win = newspaper_view._WINDOWS[id(core)]
    assert pump(qt, 1, until=lambda: win.isVisible() and win.list.count() == 1)
    assert win.current == eid
    text = win.view.toPlainText()
    assert 'The Daily Paper' in text and 'Coherent control of Topic A in System B' in text
    assert 'Commentary' in text and 'Open PDF' in text and 'Discuss in chat' in text
    links.refresh()
    assert not links.badges['paper'].isVisible()                                 # read now
    # article actions through the paper: links (rating, star, discuss)
    from PySide6.QtCore import QUrl
    art = win.svc.paper.edition(eid)['articles'][0]
    win._link(QUrl(f"paper:rate-quality-4/{art['key']}"))
    win._link(QUrl(f"paper:star/{art['key']}"))
    win._link(QUrl(f"paper:tag-3/{art['key']}"))
    after = win.svc.paper.edition(eid)['articles'][0]
    assert after['feedback']['quality'] == 4 and after['star'] and after['feedback']['tags'] == ['Great pick']
    opened = []
    win.svc.openChat.connect(opened.append)
    win._link(QUrl(f"paper:discuss/{art['key']}"))
    assert opened and core.store.get_chat(opened[0])['project'] == 'research'
    win.close()
    w.close()


def test_native_settings_page_saves_the_newspaper_settings(qt, core):
    from agent_hub.newspaper import settings
    from agent_hub.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(core)
    assert d.select('Daily Paper') and d.pages[d.nav.currentRow()] == 'Daily Paper'
    page = next(p for t, p, _s in d.extra_pages if t == 'Daily Paper')
    page.fields['papers'].setValue(5)
    page.fields['keywords'].setPlainText('Topic A\nSystem B')
    page.fields['enabled'].setChecked(True)
    page.password.setText('pw-native-1')
    d.search.setText('magic mirror')
    assert not d.results.isHidden() and 'Daily Paper' in d.results.item(0).text()
    d.search.clear()
    d._save()
    conf = settings.load(core.root)
    assert conf['papers'] == 5 and conf['keywords'] == ['Topic A', 'System B'] and conf['enabled']
    assert settings.secret_get('library_password') == 'pw-native-1'
    assert b'pw-native-1' not in (core.root / 'newspaper' / 'settings.json').read_bytes()
