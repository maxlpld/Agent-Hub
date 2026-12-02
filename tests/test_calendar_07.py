"""0.7 calendar: every way of creating an event (it was broken: the editor crashed on open), the whole editor
(save, cancel, edit, move / resize, all-day, recurring scopes, delete with undo, colours and calendars,
persistence), event types and meeting links in the native window."""
import datetime as dt
import json

import pytest

pytest.importorskip('PySide6')
from test_qt import pump, qt  # noqa: F401,E402  (shared fixtures)


@pytest.fixture
def win(qt, tmp_path):
    from agent_hub.organizer.links import Organizer
    from agent_hub.ui.organizer.calendar_view import CalendarWindow
    org = Organizer(tmp_path / 'o')
    w = CalendarWindow(org)
    w.resize(1280, 860)
    w.show()
    pump(qt, 0.15)
    yield w
    try:
        if w._editor is not None:
            w._editor.reject()
    except RuntimeError:
        pass
    w.close()


def editor_of(qt, w):
    assert pump(qt, 2, until=lambda: w._editor is not None and w._editor.isVisible()), 'the editor did not open'
    return w._editor


def save(qt, w, title='Planning', **set_fields):
    from PySide6.QtWidgets import QDialogButtonBox
    d = editor_of(qt, w)
    d.title.setText(title)
    for name, value in set_fields.items():
        getattr(d, name).setText(value)
    d.buttons.button(QDialogButtonBox.StandardButton.Save).click()
    pump(qt, 0.1)
    return d


def titles(w):
    return sorted(e['title'] for e in w.org.calendar.events())


def grid_point(w, day_index: int, hour: float):
    from PySide6.QtCore import QPoint
    from agent_hub.ui.organizer.calendar_view import GUTTER, HOUR
    g = w.grid
    x = GUTTER + day_index * g.col_width() + g.col_width() / 2
    y = g.header_height() + hour * HOUR - g.verticalScrollBar().value() + 4
    return QPoint(int(x), int(y))


# ---------------------------------------------------------------------------------------------- creation
def test_editor_opens_at_all(qt, tmp_path):
    """The regression itself: EventEditor kept the event in ``self.event`` and so hid QWidget.event()."""
    from agent_hub.organizer.links import Organizer
    from agent_hub.ui.organizer.event_editor import EventEditor
    org = Organizer(tmp_path / 'o')
    new = EventEditor(org, None)
    new.show()
    pump(qt, 0.05)
    ev = org.create_event({'title': 'x', 'start': '2026-12-03T10:00:00'})
    old = EventEditor(org, ev)
    old.show()
    pump(qt, 0.05)
    assert old.source['uid'] == ev['uid'] and callable(old.event)
    new.close()
    old.close()


def test_create_button(qt, win):
    from PySide6.QtWidgets import QPushButton
    button = win.findChild(QPushButton, 'calCreate')
    button.click()
    save(qt, win, 'From the button')
    assert titles(win) == ['From the button']


def test_create_shortcut_c(qt, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.grid.setFocus()
    QTest.keyClick(win.grid, Qt.Key.Key_C)
    save(qt, win, 'From c')
    assert titles(win) == ['From c']


@pytest.mark.parametrize('view', ['week', 'day'])
def test_click_empty_slot_week_and_day(qt, win, view):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.set_view(view)
    win.grid.scroll_to_hour(8)
    pump(qt, 0.05)
    QTest.mouseClick(win.grid.viewport(), Qt.MouseButton.LeftButton, pos=grid_point(win, 0, 10))
    save(qt, win, f'Slot {view}')
    ev = win.org.calendar.events()[0]
    assert ev['title'] == f'Slot {view}' and ev['start'].endswith('T10:00:00') and ev['end'].endswith('T11:00:00')
    assert ev['start'][:10] == str(win.grid.start)


def test_click_all_day_strip(qt, win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from agent_hub.ui.organizer.calendar_view import GUTTER
    win.set_view('week')
    QTest.mouseClick(win.grid.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(int(GUTTER + win.grid.col_width() * 1.5), 60))
    save(qt, win, 'All-day strip')
    ev = win.org.calendar.events()[0]
    assert ev['all_day'] and ev['start'] == str(win.grid.start + dt.timedelta(days=1))


def test_drag_over_a_time_range(qt, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.set_view('week')
    win.grid.scroll_to_hour(8)
    pump(qt, 0.05)
    vp = win.grid.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=grid_point(win, 2, 13))
    QTest.mouseMove(vp, grid_point(win, 2, 14.5))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=grid_point(win, 2, 14.5))
    save(qt, win, 'Dragged')
    ev = win.org.calendar.events()[0]
    assert ev['start'].endswith('T13:00:00') and ev['end'].endswith('T14:45:00')
    assert ev['start'][:10] == str(win.grid.start + dt.timedelta(days=2))


def test_click_and_double_click_month_day(qt, win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    win.set_view('month')
    pump(qt, 0.05)
    m = win.month
    cw, ch, head = m._geom()
    cell = QPoint(int(3 * cw + cw / 2), int(head + 2 * ch + ch - 8))      # 3rd row, Thursday, empty lower part
    QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=cell)
    save(qt, win, 'Month click')
    day = m.cells()[2 * 7 + 3]
    QTest.mouseDClick(m, Qt.MouseButton.LeftButton, pos=QPoint(int(4 * cw + cw / 2), int(head + 2 * ch + ch - 8)))
    d = editor_of(qt, win)
    assert d.all_day.isChecked()
    save(qt, win, 'Month double-click')
    evs = {e['title']: e for e in win.org.calendar.events()}
    assert evs['Month click']['all_day'] and evs['Month click']['start'] == str(day)
    assert evs['Month double-click']['start'] == str(day + dt.timedelta(days=1))
    assert len(evs) == 2                                         # a double click opens one editor, not two


def test_assistant_adds_a_meeting_tomorrow_at_10(qt, tmp_path):
    """"add a meeting tomorrow at 10": the assistant's reply carries a calendar.create request."""
    from agent_hub.organizer import tools
    from agent_hub.organizer.links import Organizer
    org = Organizer(tmp_path / 'o')
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    reply = 'Done.\n<hub-tool>' + json.dumps({'tool': 'calendar.create', 'title': 'Meeting', 'kind': 'meeting',
                                              'start': f'{tomorrow}T10:00',
                                              'video': 'https://meet.google.com/abc-defg-hij'}) + '</hub-tool>'
    assert 'add a meeting tomorrow at' in tools.instructions(org)
    (request,) = tools.parse(reply)
    result = tools.dispatch(request, org)
    assert result['ok'] and result['card']['kind'] == 'created_event'
    (ev,) = org.calendar.events()
    assert ev['start'] == f'{tomorrow}T10:00:00' and ev['end'] == f'{tomorrow}T11:00:00'
    assert ev['kind'] == 'meeting' and ev['created_by'] == 'assistant'
    assert ev['conference'] == 'https://meet.google.com/abc-defg-hij'


# ---------------------------------------------------------------------------------------------- the editor
def test_cancel_creates_nothing(qt, win):
    win.create()
    editor_of(qt, win).reject()
    pump(qt, 0.05)
    assert titles(win) == [] and win._editor is None


def test_edit_existing_and_persist_after_restart(qt, win, tmp_path):
    from PySide6.QtWidgets import QDialogButtonBox
    org = win.org
    ev = org.create_event({'title': 'Old', 'start': f'{dt.date.today()}T09:00:00', 'location': 'Room 1'})
    occ = org.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))[0]
    win.edit(occ)
    d = editor_of(qt, win)
    assert d.title.text() == 'Old' and d.location.text() == 'Room 1'
    d.title.setText('New')
    d.color.setCurrentIndex(d.color.findData('#D50000'))
    work = next(c for c in org.calendar.calendars() if c['name'] == 'Work')
    d.calendar.setCurrentIndex(d.calendar.findData(work['id']))
    d.buttons.button(QDialogButtonBox.StandardButton.Save).click()
    pump(qt, 0.1)
    got = org.calendar.get(ev['uid'])
    assert got['title'] == 'New' and got['color'] == '#D50000' and got['calendar'] == work['id']
    from agent_hub.organizer.links import Organizer
    again = Organizer(tmp_path / 'o')                            # "restart": a fresh store on the same folder
    assert again.calendar.get(ev['uid'])['title'] == 'New'
    assert again.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))[0]['color'] == '#D50000'


def test_all_day_event_from_the_editor(qt, win):
    win.create(dt.datetime.combine(dt.date.today(), dt.time(10)))
    d = editor_of(qt, win)
    d.all_day.setChecked(True)
    save(qt, win, 'Holiday')
    ev = win.org.calendar.events()[0]
    assert ev['all_day'] and ev['start'] == str(dt.date.today())
    assert ev['end'] == str(dt.date.today() + dt.timedelta(days=1))


def test_move_and_resize_by_dragging(qt, win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    monday = win.grid.start
    ev = win.org.create_event({'title': 'Drag me', 'start': f'{monday}T10:00:00', 'end': f'{monday}T11:00:00'})
    win.set_view('week')
    win.grid.scroll_to_hour(8)
    pump(qt, 0.05)
    vp = win.grid.viewport()
    rect = win.grid.event_rects()[0][0]
    start = QPoint(int(rect.center().x()), int(rect.top() + 10))
    dest = start + QPoint(int(win.grid.col_width()), 48)          # one day later, one hour later
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(vp, start + QPoint(0, 8))
    QTest.mouseMove(vp, dest)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=dest)
    pump(qt, 0.05)
    got = win.org.calendar.get(ev['uid'])
    assert got['start'] == f'{monday + dt.timedelta(days=1)}T11:00:00' and got['end'].endswith('T12:00:00')
    rect = win.grid.event_rects()[0][0]
    edge = QPoint(int(rect.center().x()), int(rect.bottom() - 2))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=edge)
    QTest.mouseMove(vp, edge + QPoint(0, 8))
    QTest.mouseMove(vp, edge + QPoint(0, 24))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=edge + QPoint(0, 24))
    pump(qt, 0.05)
    got = win.org.calendar.get(ev['uid'])
    assert got['start'].endswith('T11:00:00') and got['end'].endswith('T12:30:00')


@pytest.mark.parametrize('scope', ['one', 'following', 'all'])
def test_recurring_edit_scopes(qt, win, monkeypatch, scope):
    from PySide6.QtWidgets import QDialogButtonBox
    org = win.org
    monday = win.grid.start
    ev = org.create_event({'title': 'Weekly', 'start': f'{monday}T10:00:00', 'end': f'{monday}T11:00:00',
                           'rrule': 'FREQ=WEEKLY'})
    occs = org.calendar.occurrences(monday, monday + dt.timedelta(days=28))
    second = occs[1]
    monkeypatch.setattr(win, '_ask_scope', lambda verb: scope)
    win.edit(second)
    d = editor_of(qt, win)
    d.title.setText('Changed')
    d.buttons.button(QDialogButtonBox.StandardButton.Save).click()
    pump(qt, 0.1)
    names = [o['title'] for o in org.calendar.occurrences(monday, monday + dt.timedelta(days=28))]
    if scope == 'one':
        assert names == ['Weekly', 'Changed', 'Weekly', 'Weekly']
    elif scope == 'following':
        assert names == ['Weekly', 'Changed', 'Changed', 'Changed']
        assert len(org.calendar.events()) == 2
    else:
        assert names == ['Changed'] * 4 and org.calendar.get(ev['uid'])['start'] == f'{monday}T10:00:00'


@pytest.mark.parametrize('scope', ['one', 'following', 'all'])
def test_delete_with_undo(qt, win, monkeypatch, scope):
    org = win.org
    monday = win.grid.start
    ev = org.create_event({'title': 'Weekly', 'start': f'{monday}T10:00:00', 'rrule': 'FREQ=WEEKLY'})
    occs = org.calendar.occurrences(monday, monday + dt.timedelta(days=28))
    monkeypatch.setattr(win, '_ask_scope', lambda verb: scope)
    win.delete(occs[1])
    left = len(org.calendar.occurrences(monday, monday + dt.timedelta(days=28)))
    assert left == {'one': 3, 'following': 1, 'all': 0}[scope]
    assert win.undo_bar.isVisible() and win.undo_label.text()
    win.undo_button.click()
    assert len(org.calendar.occurrences(monday, monday + dt.timedelta(days=28))) == 4
    assert org.calendar.get(ev['uid'])['rrule'] == 'FREQ=WEEKLY' and not win.undo_bar.isVisible()


def test_delete_linked_task_entry_and_undo_restores_the_date(qt, win):
    org = win.org
    task = org.add_task({'title': 'Report', 'due': f'{dt.date.today()}T15:00'})
    uid = org.todo.get(task['id'])['links']['event']
    occ = next(o for o in org.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))
               if o['uid'] == uid)
    assert occ['kind'] == 'task'
    win.delete(occ)
    assert org.todo.get(task['id'])['due'] == ''
    win.undo()
    assert org.todo.get(task['id'])['due'] == f'{dt.date.today()}T15:00' and org.calendar.get(uid) is not None


# ---------------------------------------------------------------------------------------------- types and links
def test_type_chosen_at_the_top(qt, win):
    from agent_hub.organizer.calendar import KINDS
    win.create()
    d = editor_of(qt, win)
    assert list(d.kind_buttons) == list(KINDS)
    lay = d.layout()
    assert lay.itemAt(0).layout() is not None                         # the type row comes first
    d.kind_buttons['ooo'].click()
    assert d.kind == 'ooo' and d.all_day.isChecked() and not d.form.isRowVisible(d.conference_row)
    d.kind_buttons['meeting'].click()
    assert d.form.isRowVisible(d.conference_row) and d.form.isRowVisible(d.meeting_reminder)
    d.kind_buttons['task'].click()
    assert not d.form.isRowVisible(d.calendar) and d.form.labelForField(d.description).text() == 'Notes'
    d.reject()


def test_task_type_creates_a_linked_todo(qt, win):
    win.create(dt.datetime.combine(dt.date.today(), dt.time(14)))
    d = editor_of(qt, win)
    d.kind_buttons['task'].click()
    save(qt, win, 'Send slides')
    (task,) = win.org.todo.tasks()
    assert task['title'] == 'Send slides' and task['due'] == f'{dt.date.today()}T14:00'
    entry = win.org.calendar.get(task['links']['event'])
    assert entry['links']['todo'] == task['id'] and entry['kind'] == 'task'
    win.org.complete_task(task['id'])                                 # two-way: done shows on the calendar
    assert win.org.calendar.get(entry['uid'])['status'] == 'DONE'


def test_meeting_with_video_call_and_own_popup_time(qt, win):
    win.create()
    d = editor_of(qt, win)
    d.kind_buttons['meeting'].click()
    d.conference.setText('https://us02web.zoom.us/j/81234567890?pwd=xyz')
    assert d.conf_label.text() == 'Zoom' and not d.conf_icon.pixmap().isNull()
    d.meeting_reminder.setCurrentIndex(d.meeting_reminder.findData(10))
    d._meeting_reminder_chosen(0)
    save(qt, win, 'Weekly sync')
    ev = win.org.calendar.events()[0]
    assert ev['kind'] == 'meeting' and ev['conference'].startswith('https://us02web.zoom.us/j/')
    assert ev['meeting_reminder'] == 10


def test_link_found_in_location_is_shown(qt, win):
    win.create()
    d = editor_of(qt, win)
    d.location.setText('Online: https://teams.microsoft.com/l/meetup-join/19%3a123')
    assert d.conf_label.text() == 'Microsoft Teams (found in the location)'
    d.location.setText('https://maps.example.com/room-3')
    assert 'recognised' in d.conf_label.text()                    # a map link is not a meeting
    d.reject()


def test_popup_join_opens_the_link(qt, win, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QPushButton
    from agent_hub.ui.organizer import meeting
    opened = []
    monkeypatch.setattr(meeting.meetings, 'app_installed', lambda scheme: False)
    monkeypatch.setattr(meeting, 'QDesktopServices', type('D', (), {'openUrl': staticmethod(
        lambda url: opened.append(url.toString()) or True)}))
    win.org.create_event({'title': 'Call', 'start': f'{dt.date.today()}T10:00:00',
                          'conference': 'https://meet.google.com/abc-defg-hij'})
    occ = win.org.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))[0]
    win.show_popup(occ, QPoint(100, 100))
    pump(qt, 0.05)
    join = next(b for b in win._popup.findChildren(QPushButton) if b.text() == 'Join')
    join.click()
    assert opened == ['https://meet.google.com/abc-defg-hij']


def test_colours_and_calendars_shown_and_hidden(qt, win):
    org = win.org
    work = next(c for c in org.calendar.calendars() if c['name'] == 'Work')
    org.create_event({'title': 'W', 'start': f'{dt.date.today()}T10:00:00', 'calendar': work['id']})
    org.create_event({'title': 'Red', 'start': f'{dt.date.today()}T12:00:00', 'color': '#D50000'})
    win.set_date(dt.date.today())
    occ = {o['title']: o for o in org.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))}
    assert occ['W']['color'] == work['color'] and occ['Red']['color'] == '#D50000'
    item = next(win.cal_list.item(i) for i in range(win.cal_list.count())
                if win.cal_list.item(i).data(0x0100) == work['id'])
    from PySide6.QtCore import Qt
    item.setCheckState(Qt.CheckState.Unchecked)
    assert [o['title'] for o in org.calendar.occurrences(dt.date.today(), dt.date.today() + dt.timedelta(days=1))] \
        == ['Red']
