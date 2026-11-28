"""Calendar, to-do and their links (Qt-free)."""
import datetime as dt
import json

import pytest

from agent_hub.organizer import ics, rrule
from agent_hub.organizer.links import Organizer
from agent_hub.organizer import reminders
from agent_hub.organizer.todo import parse_quick


D = dt.datetime


# ------------------------------------------------------------------ RRULE
def test_rrule_weekly_byday_count():
    out = rrule.expand('FREQ=WEEKLY;BYDAY=MO,WE;COUNT=5', D(2026, 11, 2, 9))
    assert out == [D(2026, 11, 2, 9), D(2026, 11, 4, 9), D(2026, 11, 9, 9), D(2026, 11, 11, 9), D(2026, 11, 16, 9)]


def test_rrule_dtstart_counts_when_not_matching():
    out = rrule.expand('FREQ=MONTHLY;BYDAY=-1FR;COUNT=3', D(2026, 11, 2, 9))
    assert out == [D(2026, 11, 2, 9), D(2026, 11, 27, 9), D(2026, 12, 25, 9)]


def test_rrule_monthly_last_workday_and_interval_until():
    out = rrule.expand('FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=3', D(2026, 11, 30, 17))
    assert out == [D(2026, 11, 30, 17), D(2026, 12, 31, 17), D(2027, 1, 29, 17)]
    out = rrule.expand('FREQ=DAILY;INTERVAL=3;UNTIL=20261110T235959', D(2026, 11, 1, 8))
    assert out == [D(2026, 11, 1, 8), D(2026, 11, 4, 8), D(2026, 11, 7, 8), D(2026, 11, 10, 8)]


def test_rrule_yearly_leap_day_and_month_skip():
    assert rrule.expand('FREQ=YEARLY;COUNT=3', dt.date(2024, 2, 29)) == \
        [dt.date(2024, 2, 29), dt.date(2028, 2, 29), dt.date(2032, 2, 29)]
    assert rrule.expand('FREQ=MONTHLY;COUNT=3', dt.date(2026, 1, 31)) == \
        [dt.date(2026, 1, 31), dt.date(2026, 3, 31), dt.date(2026, 5, 31)]
    assert rrule.expand('FREQ=YEARLY;BYMONTH=11;BYDAY=4TH;COUNT=2', dt.date(2026, 11, 26)) == \
        [dt.date(2026, 11, 26), dt.date(2027, 11, 25)]


def test_rrule_window_exceptions_and_overrides(tmp_path):
    org = Organizer(tmp_path)
    ev = org.create_event({'title': 'Group meeting', 'start': '2026-11-02T10:00:00', 'end': '2026-11-02T11:00:00',
                           'rrule': 'FREQ=WEEKLY;BYDAY=MO'})
    org.calendar.delete_occurrence(ev['uid'], '2026-11-09T10:00:00')
    org.calendar.update_occurrence(ev['uid'], '2026-11-16T10:00:00', start='2026-11-16T14:00:00',
                                   end='2026-11-16T15:00:00', title='Group meeting (moved)')
    occ = org.calendar.occurrences(D(2026, 11, 1), D(2026, 11, 24))
    starts = [(o['start'], o['title']) for o in occ]
    assert starts == [(D(2026, 11, 2, 10), 'Group meeting'), (D(2026, 11, 16, 14), 'Group meeting (moved)'),
                      (D(2026, 11, 23, 10), 'Group meeting')]


def test_rrule_rejects_garbage():
    with pytest.raises(rrule.RRuleError):
        rrule.parse('FREQ=SECONDLY')
    with pytest.raises(rrule.RRuleError):
        rrule.parse('INTERVAL=2')
    assert rrule.to_text(rrule.parse('RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,-1FR;COUNT=4')) == \
        'FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=MO,-1FR'


# ------------------------------------------------------------------ ICS
SAMPLE = """BEGIN:VCALENDAR\r
VERSION:2.0\r
X-WR-CALNAME:Lab\r
BEGIN:VEVENT\r
UID:abc@example.org\r
DTSTART;TZID=Europe/Zurich:20261103T090000\r
DTEND;TZID=Europe/Zurich:20261103T103000\r
SUMMARY:Seminar\\, room 2\r
DESCRIPTION:Line one\\nLine two with a very long text that has to be folded because it is longer than seventy-five octets\r
LOCATION:Building A\r
RRULE:FREQ=WEEKLY;COUNT=4\r
EXDATE;TZID=Europe/Zurich:20261110T090000\r
BEGIN:VALARM\r
ACTION:DISPLAY\r
TRIGGER:-PT15M\r
END:VALARM\r
BEGIN:VALARM\r
ACTION:DISPLAY\r
TRIGGER:-P1D\r
END:VALARM\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:abc@example.org\r
RECURRENCE-ID;TZID=Europe/Zurich:20261117T090000\r
DTSTART;TZID=Europe/Zurich:20261117T130000\r
DTEND;TZID=Europe/Zurich:20261117T143000\r
SUMMARY:Seminar (afternoon)\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:holiday@example.org\r
DTSTART;VALUE=DATE:20261225\r
DTEND;VALUE=DATE:20261226\r
SUMMARY:Holiday\r
END:VEVENT\r
END:VCALENDAR\r
"""


def test_ics_import_fields():
    parsed = ics.parse_calendar(SAMPLE)
    assert parsed['name'] == 'Lab'
    by = {e['uid']: e for e in parsed['events']}
    sem = by['abc@example.org']
    assert sem['title'] == 'Seminar, room 2' and sem['tz'] == 'Europe/Zurich'
    assert sem['description'].startswith('Line one\nLine two') and sem['description'].endswith('octets')
    assert sem['reminders'] == [15, 1440] and sem['exdates'] == ['2026-11-10T09:00:00']
    assert sem['overrides']['2026-11-17T09:00:00']['title'] == 'Seminar (afternoon)'
    assert by['holiday@example.org']['all_day'] and by['holiday@example.org']['start'] == '2026-12-25'


def test_ics_round_trip(tmp_path):
    org = Organizer(tmp_path / 'a')
    result = org.calendar.import_ics(SAMPLE)
    assert result['added'] == 2
    text = org.calendar.export_ics([result['calendar']])
    assert all(len(line.encode()) <= 75 for line in text.split('\r\n'))
    other = Organizer(tmp_path / 'b')
    again = other.calendar.import_ics(text)
    keys = ('title', 'start', 'end', 'all_day', 'tz', 'rrule', 'exdates', 'location', 'description', 'reminders',
            'overrides')
    for uid in ('abc@example.org', 'holiday@example.org'):
        a, b = org.calendar.get(uid), other.calendar.get(uid)
        assert {k: a[k] for k in keys} == {k: b[k] for k in keys}, uid
    # importing the same file again updates instead of duplicating
    assert other.calendar.import_ics(text, calendar_id=again['calendar'])['added'] == 0
    assert len(other.calendar.events(again['calendar'])) == 2


def test_ics_links_survive_round_trip(tmp_path):
    org = Organizer(tmp_path / 'a')
    task = org.add_task({'title': 'Write report', 'due': '2026-12-01'})
    text = org.calendar.export_ics()
    parsed = ics.parse_calendar(text)
    linked = [e for e in parsed['events'] if e.get('links', {}).get('todo') == task['id']]
    assert len(linked) == 1


# ------------------------------------------------------------------ reminders
def test_reminder_scheduling(tmp_path):
    org = Organizer(tmp_path)
    org.create_event({'title': 'Talk', 'start': '2026-12-01T14:00:00', 'end': '2026-12-01T15:00:00',
                      'reminders': [10, 60]})
    org.create_event({'title': 'Daily', 'start': '2026-12-01T09:00:00', 'end': '2026-12-01T09:15:00',
                      'rrule': 'FREQ=DAILY;COUNT=3', 'reminders': [5]})
    org.add_task({'title': 'Send figures', 'due': '2026-12-01T16:30'})
    due = reminders.due_between(org, D(2026, 12, 1, 0), D(2026, 12, 2, 0))
    assert [(r['title'], r['at']) for r in due] == [
        ('Daily', D(2026, 12, 1, 8, 55)), ('Talk', D(2026, 12, 1, 13, 0)), ('Talk', D(2026, 12, 1, 13, 50)),
        ('Send figures', D(2026, 12, 1, 16, 30))]
    log = reminders.ReminderLog(tmp_path)
    log.set_last_run(D(2026, 12, 1, 12, 0))
    now = D(2026, 12, 1, 13, 55)
    fire = reminders.pending(org, log, now)
    assert [(r['title'], r['minutes']) for r in fire] == [('Talk', 60), ('Talk', 10)]
    log.mark(fire, now)
    assert reminders.pending(org, log, now) == []
    summary = reminders.start_summary(org, reminders.ReminderLog(tmp_path), D(2026, 12, 2, 8, 0))
    assert any(m['title'] == 'Send figures' for m in summary['missed'])
    assert [u['title'] for u in summary['upcoming']][:1] == ['Daily']


# ------------------------------------------------------------------ to-do ↔ calendar
def test_task_with_due_appears_on_calendar_and_follows(tmp_path):
    org = Organizer(tmp_path)
    t = org.add_task({'title': 'Prepare poster', 'due': '2026-12-03'})
    uid = t['links']['event']
    ev = org.calendar.get(uid)
    assert ev['links']['todo'] == t['id'] and ev['all_day'] and ev['start'] == '2026-12-03'
    # task → event
    org.update_task(t['id'], title='Prepare poster v2', due='2026-12-04T10:00')
    ev = org.calendar.get(uid)
    assert ev['title'] == 'Prepare poster v2' and not ev['all_day'] and ev['start'] == '2026-12-04T10:00:00'
    # event → task (drag on the grid)
    org.move_event(uid, '2026-12-05T11:00:00')
    assert org.todo.get(t['id'])['due'] == '2026-12-05T11:00'
    org.update_event(uid, title='Poster final')
    assert org.todo.get(t['id'])['title'] == 'Poster final'
    # completing either side marks both
    org.set_event_done(uid, True)
    assert org.todo.get(t['id'])['done']
    org.complete_task(t['id'], False)
    assert org.calendar.get(uid)['status'] == ''
    org.complete_task(t['id'], True)
    assert org.calendar.get(uid)['status'] == 'DONE'


def test_no_duplicates_by_stable_links(tmp_path):
    org = Organizer(tmp_path)
    t = org.add_task({'title': 'Same title', 'due': '2026-12-03'})
    org.add_task({'title': 'Same title', 'due': '2026-12-03'})     # same title: a different task, own entry
    for _ in range(3):
        org.sync_task(t['id'])
    linked = [e for e in org.calendar.events() if e.get('links', {}).get('todo') == t['id']]
    assert len(linked) == 1
    assert len([e for e in org.calendar.events() if e['title'] == 'Same title']) == 2
    # the link is found from the event side even when the task lost its pointer
    task = org.todo.get(t['id'])
    org.todo.update(t['id'], links={})
    org.sync_task(t['id'])
    assert len([e for e in org.calendar.events() if e.get('links', {}).get('todo') == t['id']]) == 1
    assert org.todo.get(t['id'])['links']['event'] == task['links']['event']


def test_prep_tasks_once_per_event_and_purpose(tmp_path):
    org = Organizer(tmp_path)
    ev = org.create_event({'title': 'Group meeting', 'start': '2026-12-07T10:00:00', 'end': '2026-12-07T11:00:00'})
    a, created = org.ensure_event_task(ev['uid'], 'prep', 'Prepare slides for group meeting')
    b, again = org.ensure_event_task(ev['uid'], 'prep', 'Prepare the slides (other wording)')
    c, _ = org.ensure_event_task(ev['uid'], 'follow-up', 'Send minutes')
    assert created and not again and a['id'] == b['id'] and c['id'] != a['id']
    assert a['due'] == '2026-12-06' and c['due'] == '2026-12-08'
    org.delete_event(ev['uid'])
    assert 'for_event' not in org.todo.get(a['id'])['links']


def test_removing_due_or_deleting_entry_or_task(tmp_path):
    org = Organizer(tmp_path)
    t = org.add_task({'title': 'A', 'due': '2026-12-03'})
    uid = t['links']['event']
    org.update_task(t['id'], due='')
    assert org.calendar.get(uid) is None and 'event' not in org.todo.get(t['id'])['links']
    org.update_task(t['id'], due='2026-12-09')
    uid = org.todo.get(t['id'])['links']['event']
    org.delete_event(uid)
    assert org.todo.get(t['id'])['due'] == '' and org.todo.get(t['id']) is not None
    t2 = org.add_task({'title': 'B', 'due': '2026-12-10'})
    org.delete_task(t2['id'])
    assert org.calendar.get(t2['links']['event']) is None


def test_recurring_task_moves_on(tmp_path):
    org = Organizer(tmp_path)
    t = org.add_task({'title': 'Timesheet', 'due': '2026-11-27', 'rrule': 'FREQ=WEEKLY'})
    org.complete_task(t['id'])
    t = org.todo.get(t['id'])
    assert not t['done'] and t['due'] == '2026-12-04' and len(t['history']) == 1
    assert org.calendar.get(t['links']['event'])['start'] == '2026-12-04'


def test_views_search_sort(tmp_path):
    org = Organizer(tmp_path)
    today = dt.date(2026, 11, 28)
    org.add_task({'title': 'late', 'due': '2026-11-20', 'priority': 1})
    org.add_task({'title': 'now', 'due': '2026-11-28', 'tags': ['admin'], 'priority': 3})
    org.add_task({'title': 'later', 'due': '2026-12-10'})
    done = org.add_task({'title': 'old', 'done': True})
    assert {t['title'] for t in org.todo.view('today', today)} == {'late', 'now'}
    assert [t['title'] for t in org.todo.view('upcoming', today)] == ['later']
    assert [t['title'] for t in org.todo.view('completed', today)] == ['old'] and done['done_at']
    assert [t['title'] for t in org.todo.view('all', today, tag='admin')] == ['now']
    assert [t['title'] for t in org.todo.view('open', today, sort='priority')][:1] == ['now']


def test_two_writers_merge(tmp_path):
    a, b = Organizer(tmp_path), Organizer(tmp_path)
    ta = a.add_task({'title': 'from A'})
    tb = b.add_task({'title': 'from B'})
    titles = {t['title'] for t in Organizer(tmp_path).todo.tasks()}
    assert {'from A', 'from B'} <= titles
    a.delete_task(ta['id'])
    b.update_task(tb['id'], notes='x')
    assert Organizer(tmp_path).todo.get(ta['id']) is None


# ------------------------------------------------------------------ quick add and migration
def test_quick_add():
    sat = dt.date(2026, 11, 28)
    q = parse_quick('call Bob friday 10am #admin !high', sat)
    assert q == {'title': 'call Bob', 'due': '2026-12-04T10:00', 'tags': ['admin'], 'priority': 3, 'rrule': '',
                 'list_name': ''}
    assert parse_quick('report dec 5 !med', sat)['due'] == '2026-12-05'
    assert parse_quick('meeting tomorrow at 3', sat)['due'] == '2026-11-29T15:00'
    assert parse_quick('timesheet every friday', sat)['rrule'] == 'FREQ=WEEKLY;BYDAY=FR'
    assert parse_quick('submit form 5.12. 14:00 @Work', sat)['list_name'] == 'Work'
    assert parse_quick('read 3 papers', sat)['due'] == ''


def test_migrate_first_version_copy_only(tmp_path):
    old = tmp_path / 'spm' / 'todo.json'
    old.parent.mkdir()
    payload = {'schema_version': 1, 'notes': 'my notes', 'tasks': [
        {'id': 't111111', 'text': 'Fit CPD', 'details': 'scan 12', 'done': False, 'category': 'Analysis'},
        {'id': 't222222', 'text': 'Write intro', 'details': '', 'done': True, 'category': 'Writing',
         'done_at': '2026-11-01T10:00:00'},
        {'id': 't333333', 'text': 'Misc', 'details': '', 'done': False, 'category': ''}]}
    old.write_text(json.dumps(payload), encoding='utf8')
    before = old.read_bytes()
    org = Organizer(tmp_path / 'hub')
    assert org.todo.migrate_v1(old)['copied'] == 3
    assert org.todo.migrate_v1(old)['copied'] == 0              # once
    assert old.read_bytes() == before                           # original untouched
    names = {l['name'] for l in org.todo.lists()}
    assert {'Inbox', 'Analysis', 'Writing'} <= names
    fit = org.todo.find('t111111')
    assert fit['title'] == 'Fit CPD' and fit['notes'] == 'scan 12'
    assert org.todo.find('t222222')['done'] and org.todo.notes() == 'my notes'


def test_free_slots(tmp_path):
    org = Organizer(tmp_path)
    org.create_event({'title': 'busy', 'start': '2026-11-30T10:00:00', 'end': '2026-11-30T12:00:00'})
    slots = org.calendar.free_slots(D(2026, 11, 30), D(2026, 12, 1), minutes=60)
    assert slots == [(D(2026, 11, 30, 9), D(2026, 11, 30, 10)), (D(2026, 11, 30, 12), D(2026, 11, 30, 18))]
