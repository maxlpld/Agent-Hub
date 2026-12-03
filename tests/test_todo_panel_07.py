"""0.7 to-do: the detail panel appears only when asked for (and closes again), empty dates read "No date", the
title has its placeholder, tags show with counts or a hint, and nothing is clipped at 1280 and 1920 px."""
import datetime as dt

import pytest

pytest.importorskip('PySide6')
from test_qt import pump, qt  # noqa: F401,E402  (shared fixtures)


@pytest.fixture
def win(qt, tmp_path):
    from agent_hub.organizer.links import Organizer
    from agent_hub.ui.organizer.todo_view import TodoWindow
    org = Organizer(tmp_path / 'o')
    org.add_task({'title': 'Write the report', 'tags': ['lab']})
    org.add_task({'title': 'Call Bob', 'due': f'{dt.date.today()}T10:00', 'tags': ['admin', 'lab']})
    w = TodoWindow(org)
    w.resize(1280, 800)
    w.show()
    w.select_view('all')
    pump(qt, 0.1)
    yield w
    w.close()


def row_of(w, title):
    return next(i for i in range(w.tasks.count()) if w.tasks.item(i).data(0x0100)['title'] == title)


def list_takes_full_width(w):
    center = w.split.widget(1)
    return not w.details.isVisible() and center.width() >= w.split.width() - w.side.width() - 12


def test_hidden_by_default_even_with_a_selection(qt, win):
    assert not win.details.isVisible() and list_takes_full_width(win)
    win.tasks.setCurrentRow(0)
    pump(qt, 0.05)
    assert not win.details.isVisible()
    assert win.details.isEnabled() and win.details.title.text()            # loaded, ready when opened


def test_double_click_opens_and_esc_closes(qt, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    r = win.tasks.visualItemRect(win.tasks.item(row_of(win, 'Call Bob')))
    QTest.mouseDClick(win.tasks.viewport(), Qt.MouseButton.LeftButton, pos=r.center())
    pump(qt, 0.05)
    assert win.details.isVisible() and win.details.title.text() == 'Call Bob'
    QTest.keyClick(win.tasks, Qt.Key.Key_Escape)
    pump(qt, 0.05)
    assert list_takes_full_width(win)


@pytest.mark.parametrize('key', ['enter', 'ctrl+e'])
def test_enter_and_ctrl_e_open(qt, win, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.tasks.setFocus()
    win.tasks.setCurrentRow(row_of(win, 'Write the report'))
    if key == 'enter':
        QTest.keyClick(win.tasks, Qt.Key.Key_Return)
    else:
        QTest.keyClick(win.tasks, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    pump(qt, 0.05)
    assert win.details.isVisible() and win.details.title.text() == 'Write the report'


def test_context_menu_edit_and_close_icon(qt, win):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMenu
    chosen = []

    def pick():
        menu = QApplication.activePopupWidget()
        if not isinstance(menu, QMenu):
            QTimer.singleShot(20, pick)
            return
        chosen.append([x.text() for x in menu.actions()])
        edit = next(x for x in menu.actions() if x.text() == 'Edit')
        menu.close()
        edit.trigger()
    QTimer.singleShot(20, pick)
    r = win.tasks.visualItemRect(win.tasks.item(0))
    win._task_menu(r.center())
    pump(qt, 0.05)
    assert chosen and chosen[0][0] == 'Edit' and win.details.isVisible()
    win.details.close_button.click()
    pump(qt, 0.05)
    assert list_takes_full_width(win)


def test_click_on_empty_space_closes(qt, win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    win.open_details(win.org.todo.tasks()[0]['id'])
    assert win.details.isVisible()
    QTest.mouseClick(win.tasks.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(20, win.tasks.viewport().height() - 10))
    pump(qt, 0.05)
    assert list_takes_full_width(win)


def test_new_task_with_details_and_quick_add_then_shortcut(qt, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.quick.setText('plain quick add')
    QTest.keyClick(win.quick, Qt.Key.Key_Return)
    pump(qt, 0.05)
    assert not win.details.isVisible()                                      # quick add stays quick
    QTest.keyClick(win.tasks, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    pump(qt, 0.05)
    assert win.details.isVisible() and win.details.title.text() == 'plain quick add'
    win.close_details()
    win.quick.setText('with details friday')
    QTest.keyClick(win.quick, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    pump(qt, 0.05)
    assert win.details.isVisible() and win.details.title.text() == 'with details'
    win.close_details()
    win.add_details.click()                                                 # the button on an empty field
    pump(qt, 0.05)
    assert win.details.isVisible() and win.details.title.hasFocus()


def test_panel_width_is_remembered(qt, win, tmp_path):
    from agent_hub import settings as hubsettings
    from agent_hub.host import current
    from agent_hub.ui.organizer.todo_view import TodoWindow
    from PySide6.QtWidgets import QApplication
    room = QApplication.primaryScreen().availableGeometry().width() - 40
    win.resize(min(1280, room), 800)             # a window that fits the screen, so its size is really applied
    pump(qt, 0.1)
    win.open_details(win.org.todo.tasks()[0]['id'])
    pump(qt, 0.05)
    sizes = win.split.sizes()
    win.split.setSizes([sizes[0], sum(sizes) - sizes[0] - 430, 430])
    pump(qt, 0.05)
    if win.split.sizes()[2] < win.details.minimumWidth() + 20:
        pytest.skip('screen too small to widen the panel (Windows CI screens are 1024 px)')
    win._panel_moved(0, 2)
    win._save_width.timeout.emit()
    assert hubsettings.load(current().data_dir())['todo_panel_width'] == win.split.sizes()[2]
    again = TodoWindow(win.org)
    again.resize(win.size())                     # the same size as the first window (CI screens can be smaller)
    again.show()
    again.select_view('all')
    pump(qt, 0.1)                                # the window is laid out before the user opens a task
    again.open_details(win.org.todo.tasks()[0]['id'])
    pump(qt, 0.05)
    assert abs(again.split.sizes()[2] - win.split.sizes()[2]) <= 2
    again.close()


def test_empty_dates_read_no_date(qt, win):
    from PySide6.QtWidgets import QAbstractSpinBox, QLabel, QLineEdit
    win.open_details(next(t for t in win.org.todo.tasks() if t['title'] == 'Write the report')['id'])
    d = win.details
    assert d.due.text() == '' and d.due.placeholderText() == 'No date' and d.due.date() is None
    assert d.start.text() == '' and d.start.placeholderText() == 'No date'
    assert d.time.text() == '' and d.time.placeholderText() == 'No time' and not d.time.isEnabled()
    shown = [w.text() for w in d.findChildren(QLineEdit)] + [w.text() for w in d.findChildren(QLabel)] + \
        [w.text() for w in d.findChildren(QAbstractSpinBox)]
    assert not any('2000' in text for text in shown)
    win.details.show_task('')                                               # nothing selected: still no fake date
    assert d.due.text() == '' and d.start.text() == ''
    # a set deadline shows, and clearing it saves "no date"
    win.open_details(next(t for t in win.org.todo.tasks() if t['title'] == 'Call Bob')['id'])
    assert d.due.text() == f'{dt.date.today():%a} {dt.date.today().day} {dt.date.today():%b %Y}'
    assert d.time.text() == '10:00'
    d.due.clear()
    pump(qt, 0.05)
    assert win.org.todo.get(d.task_id)['due'] == ''


def test_typing_dates_and_times(qt, win):
    from agent_hub.ui.organizer.todo_view import parse_date_text
    today = dt.date(2026, 12, 2)
    assert parse_date_text('Thu 3 Dec 2026', today) == dt.date(2026, 12, 3)
    assert parse_date_text('2026-12-24', today) == dt.date(2026, 12, 24)
    assert parse_date_text('tomorrow', today) == dt.date(2026, 12, 3)
    assert parse_date_text('nonsense', today) is None and parse_date_text('', today) is None
    win.open_details(win.org.todo.tasks()[0]['id'])
    d = win.details
    d.due.setText('2026-12-24')
    d.due.editingFinished.emit()
    d.time.setText('0:00')                                                  # midnight is a real time
    d.time.editingFinished.emit()
    assert win.org.todo.get(d.task_id)['due'] == '2026-12-24T00:00'


def test_title_placeholder(qt, win):
    assert win.details.title.placeholderText() == 'Task name'


def test_tags_listed_with_counts_or_a_hint(qt, win, tmp_path):
    texts = [win.tags.item(i).text().split() for i in range(win.tags.count())]
    assert texts == [['#admin', '1'], ['#lab', '2']] and not win.tags_hint.isVisible()
    gap = win.tags.geometry().top() - win.lists.geometry().bottom()
    assert gap < 80                                                         # right under the lists, not far below
    from agent_hub.organizer.links import Organizer
    from agent_hub.ui.organizer.todo_view import TodoWindow
    empty = TodoWindow(Organizer(tmp_path / 'empty'))
    empty.show()
    pump(qt, 0.05)
    assert empty.tags_hint.isVisible() and empty.tags_hint.text() == 'Tags appear here when you add #tag to a task'
    empty.close()


def clipped_widgets(panel):
    """Visible widgets of the panel that stick out of its viewport or are narrower than their text needs."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit
    view = panel.viewport()
    bad = []
    for w in panel.widget().findChildren(QWidgetType()):
        if not w.isVisibleTo(panel) or w.width() <= 0:
            continue
        left = w.mapTo(view, QPoint(0, 0)).x()
        if left < -1 or left + w.width() > view.width() + 1:
            bad.append(('outside', type(w).__name__, getattr(w, 'text', lambda: '')(), left, w.width(), view.width()))
        if isinstance(w, QAbstractButton) and w.text():
            if w.width() < w.minimumSizeHint().width() - 1:
                bad.append(('cut', w.text(), w.width(), w.minimumSizeHint().width()))
        if isinstance(w, QLabel) and w.text() and not w.wordWrap():
            if w.width() < w.minimumSizeHint().width() - 1:
                bad.append(('cut', w.text(), w.width()))
        if isinstance(w, (QLineEdit, QComboBox)) and w.width() < 60:
            bad.append(('narrow', type(w).__name__, w.width()))
    return bad


def QWidgetType():
    from PySide6.QtWidgets import QWidget
    return QWidget


@pytest.mark.parametrize('width', [1280, 1920])
def test_no_clipped_widgets(qt, win, width):
    win.resize(width, 900)
    pump(qt, 0.05)
    tid = next(t for t in win.org.todo.tasks() if t['title'] == 'Call Bob')['id']
    win.open_details(tid)
    pump(qt, 0.1)
    assert win.details.width() >= 300
    assert clipped_widgets(win.details) == []
    win.split.setSizes([220, width - 220 - 300, 300])                       # the narrowest panel
    pump(qt, 0.1)
    assert clipped_widgets(win.details) == []
    labels = {b.text() for b in win.details.findChildren(__import__('PySide6.QtWidgets', fromlist=['QPushButton'])
                                                         .QPushButton)}
    assert 'Delete' in labels
