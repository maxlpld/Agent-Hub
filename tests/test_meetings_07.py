"""0.7 meeting links and meeting reminders: provider detection, .ics extraction, reminder scheduling (snooze,
per-event override, missed at start), the Join address with its fallback, the popup and the phone push."""
import datetime as dt
import json

import pytest

from agent_hub.organizer import meetings, reminders

PROVIDER_LINKS = [
    ('https://us02web.zoom.us/j/81234567890?pwd=abcDEF', 'zoom', 'Zoom'),
    ('https://zoom.us/my/someroom', 'zoom', 'Zoom'),
    ('https://teams.microsoft.com/l/meetup-join/19%3ameeting_NzQ%40thread.v2/0?context=%7b%7d', 'teams',
     'Microsoft Teams'),
    ('https://teams.live.com/meet/9876543210?p=abc', 'teams', 'Microsoft Teams'),
    ('https://meet.google.com/abc-defg-hij', 'meet', 'Google Meet'),
    ('https://acme.webex.com/acme/j.php?MTID=m123', 'webex', 'Webex'),
    ('https://meet.jit.si/OurStandup', 'jitsi', 'Jitsi'),
    ('https://whereby.com/team-room', 'whereby', 'Whereby'),
    ('https://global.gotomeeting.com/join/123456789', 'goto', 'GoTo Meeting'),
    ('https://meet.goto.com/123456789', 'goto', 'GoTo Meeting'),
    ('https://join.skype.com/AbCdEf123', 'skype', 'Skype'),
    ('https://app.slack.com/huddle/T0123ABC/C0456DEF', 'slack', 'Slack huddle'),
    ('https://discord.com/channels/123456789012345678/234567890123456789', 'discord', 'Discord'),
    ('https://discord.gg/abcde', 'discord', 'Discord'),
]


@pytest.mark.parametrize('url,provider,label', PROVIDER_LINKS)
def test_every_provider_is_detected(url, provider, label):
    hit = meetings.detect(url)
    assert hit['provider'] == provider and hit['label'] == label and hit['icon'] == 'video'


def test_other_links_and_non_links():
    assert meetings.detect('https://example.org/call/42')['label'] == 'Meeting link'
    assert meetings.detect('zoom.us/j/123456789')['provider'] == 'zoom'           # pasted without https://
    assert meetings.detect('Room 3.14') is None and meetings.detect('') is None
    assert meetings.detect('msteams:/l/meetup-join/x')['provider'] == 'teams'


def test_links_in_location_and_description():
    ev = {'conference': '', 'location': 'Building A',
          'description': 'Agenda\nJoin: <https://teams.microsoft.com/l/meetup-join/19%3aabc>.\nThanks'}
    found = meetings.event_link(ev)
    assert found['provider'] == 'teams' and found['source'] == 'description'
    assert found['url'] == 'https://teams.microsoft.com/l/meetup-join/19%3aabc'
    assert meetings.event_link({'location': 'https://maps.example.com/x'}) is None   # not a meeting
    assert meetings.event_link({'conference': 'https://example.org/room'})['label'] == 'Meeting link'
    both = {'conference': 'https://meet.google.com/aaa-bbbb-ccc', 'location': 'https://zoom.us/j/123456789'}
    assert meetings.event_link(both)['provider'] == 'meet'                         # the field wins


ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:google
DTSTART:20261210T100000Z
DTEND:20261210T110000Z
SUMMARY:Google
X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij
END:VEVENT
BEGIN:VEVENT
UID:teams-prop
DTSTART:20261210T120000Z
DTEND:20261210T130000Z
SUMMARY:Teams property
X-MICROSOFT-SKYPETEAMSMEETINGURL:https://teams.microsoft.com/l/meetup-join/19%3aprop
END:VEVENT
BEGIN:VEVENT
UID:teams-desc
DTSTART:20261210T140000Z
DTEND:20261210T150000Z
SUMMARY:Teams in description
DESCRIPTION:Microsoft Teams meeting\\nJoin on your computer\\n<https://teams.microsoft.com/l/meetup-join/19%3adesc>
END:VEVENT
BEGIN:VEVENT
UID:zoom-loc
DTSTART:20261211T090000Z
DTEND:20261211T093000Z
SUMMARY:Zoom in location
LOCATION:https://us06web.zoom.us/j/85550001111?pwd=q
END:VEVENT
BEGIN:VEVENT
UID:url
DTSTART:20261211T100000Z
DTEND:20261211T103000Z
SUMMARY:Webex in URL
URL:https://acme.webex.com/meet/jane
END:VEVENT
BEGIN:VEVENT
UID:plain
DTSTART:20261211T110000Z
DTEND:20261211T113000Z
SUMMARY:Lunch
LOCATION:Cafeteria
URL:https://example.org/menu
END:VEVENT
END:VCALENDAR
"""


def test_ics_extraction(tmp_path):
    from agent_hub.organizer import ics
    from agent_hub.organizer.links import Organizer
    parsed = {e['uid']: e for e in ics.parse_calendar(ICS)['events']}
    assert parsed['google']['conference'] == 'https://meet.google.com/abc-defg-hij'
    assert parsed['teams-prop']['conference'].endswith('19%3aprop')
    assert parsed['teams-desc']['conference'] == 'https://teams.microsoft.com/l/meetup-join/19%3adesc'
    assert parsed['zoom-loc']['conference'].startswith('https://us06web.zoom.us/j/85550001111')
    assert parsed['url']['conference'] == 'https://acme.webex.com/meet/jane'
    assert parsed['plain']['conference'] == '' and parsed['plain'].get('kind') is None
    assert all(parsed[k]['kind'] == 'meeting' for k in ('google', 'teams-prop', 'teams-desc', 'zoom-loc', 'url'))
    org = Organizer(tmp_path / 'o')
    org.calendar.import_ics(ICS, name='Work')
    stored = {e['uid']: e for e in org.calendar.events()}
    assert stored['google']['kind'] == 'meeting' and stored['plain']['kind'] == 'event'
    back = ics.parse_calendar(org.calendar.export_ics())
    assert {e['uid']: e['conference'] for e in back['events']}['google'] == 'https://meet.google.com/abc-defg-hij'


# ---------------------------------------------------------------------------------------------- scheduling
@pytest.fixture
def org(tmp_path):
    from agent_hub.organizer.links import Organizer
    return Organizer(tmp_path / 'o')


def at(day_offset=0, h=10, m=0):
    return dt.datetime.combine(dt.date.today() + dt.timedelta(days=day_offset), dt.time(h, m))


def test_reminder_scheduling_defaults_and_override(org):
    t10 = at(1, 10)
    org.create_event({'title': 'Zoom call', 'start': t10.isoformat(), 'conference': 'https://zoom.us/j/123456789'})
    org.create_event({'title': 'No link', 'start': at(1, 12).isoformat()})
    org.create_event({'title': 'Typed meeting', 'start': at(1, 14).isoformat(), 'kind': 'meeting'})
    org.create_event({'title': 'Own time', 'start': at(1, 16).isoformat(), 'conference': 'https://meet.google.com/x-y-z',
                      'meeting_reminder': 15})
    org.create_event({'title': 'Muted', 'start': at(1, 17).isoformat(), 'conference': 'https://meet.google.com/m-u-t',
                      'meeting_reminder': -1})
    org.create_event({'title': 'All day', 'start': str(dt.date.today() + dt.timedelta(days=1)), 'all_day': True,
                      'conference': 'https://meet.google.com/a-l-l'})
    day = (at(1, 0), at(2, 0))
    due = {r['title']: r for r in reminders.meeting_due(org, {}, *day)}
    assert set(due) == {'Zoom call', 'Typed meeting', 'Own time'}
    assert due['Zoom call']['at'] == t10 - dt.timedelta(minutes=5) and due['Zoom call']['link']['label'] == 'Zoom'
    assert due['Own time']['minutes'] == 15
    conf = {'meeting_reminder_minutes': 10, 'meeting_reminder_all_events': True}
    due = {r['title']: r for r in reminders.meeting_due(org, conf, *day)}
    assert set(due) == {'Zoom call', 'No link', 'Typed meeting', 'Own time'} and due['No link']['minutes'] == 10
    assert due['Own time']['minutes'] == 15                                       # the event's own time wins
    assert reminders.meeting_due(org, {'meeting_reminders': False}, *day)[0]['title'] == 'Own time'
    assert reminders.meeting_minutes({'all_day': False, 'kind': 'event', 'meeting_reminder': 0}, {}) == 0


def test_pending_fires_once_and_snooze_brings_it_back(org, tmp_path):
    now = dt.datetime.now().replace(second=0, microsecond=0)
    start = now + dt.timedelta(minutes=5)
    org.create_event({'title': 'Standup', 'start': start.isoformat(), 'conference': 'https://meet.jit.si/standup'})
    log = reminders.ReminderLog(org.root)
    log.set_last_run(now - dt.timedelta(minutes=1))
    (r,) = reminders.pending_meetings(org, log, {}, now)
    assert r['title'] == 'Standup' and reminders.starts_in(r, now) == 'starts in 5 min'
    log.mark([r], now)
    assert reminders.pending_meetings(org, log, {}, now + dt.timedelta(seconds=30)) == []
    log.snooze(r, 1, now)
    assert reminders.pending_meetings(org, log, {}, now + dt.timedelta(seconds=30)) == []
    (again,) = reminders.pending_meetings(org, log, {}, now + dt.timedelta(minutes=1, seconds=5))
    assert again['title'] == 'Standup' and isinstance(again['start'], dt.datetime)
    assert reminders.starts_in(again, now + dt.timedelta(minutes=4)) == 'starts in 1 min'
    assert reminders.pending_meetings(org, log, {}, now + dt.timedelta(minutes=2)) == []   # once per snooze
    assert reminders.ReminderLog(org.root).data['fired']                                  # kept on disk


def test_missed_while_closed_shown_once(org):
    now = dt.datetime.now().replace(second=0, microsecond=0)
    org.create_event({'title': 'Missed call', 'start': (now - dt.timedelta(minutes=2)).isoformat(),
                      'end': (now + dt.timedelta(minutes=40)).isoformat(),
                      'conference': 'https://whereby.com/room'})
    log = reminders.ReminderLog(org.root)
    log.set_last_run(now - dt.timedelta(hours=2))                                   # the app was closed
    (r,) = reminders.missed_meetings(org, log, {}, now)
    assert r['missed'] and reminders.starts_in(r, now) == 'started 2 min ago'
    log.mark([r], now)
    assert reminders.missed_meetings(org, log, {}, now) == []


def test_desktop_and_phone_each_fire_once(org):
    now = dt.datetime.now().replace(second=0, microsecond=0)
    org.create_event({'title': 'Both', 'start': (now + dt.timedelta(minutes=5)).isoformat(),
                      'conference': 'https://meet.google.com/b-o-t'})
    log = reminders.ReminderLog(org.root)
    log.set_last_run(now - dt.timedelta(minutes=1))
    desk = reminders.pending_meetings(org, log, {}, now)
    log.mark(desk, now)
    phone = reminders.pending_meetings(org, reminders.ReminderLog(org.root), {}, now, kind='meeting-push')
    assert len(desk) == 1 and len(phone) == 1


# ---------------------------------------------------------------------------------------------- joining
@pytest.mark.parametrize('url,app', [
    ('https://us02web.zoom.us/j/81234567890?pwd=abc', 'zoommtg://us02web.zoom.us/join?action=join&confno=81234567890&pwd=abc'),
    ('https://teams.microsoft.com/l/meetup-join/19%3ax/0?context=y', 'msteams:/l/meetup-join/19%3ax/0?context=y'),
    ('https://meet.jit.si/Room', 'jitsi-meet://meet.jit.si/Room'),
    ('https://global.gotomeeting.com/join/123456789', 'gotomeeting://SALaunch?Action=Join&MeetingID=123456789'),
    ('https://app.slack.com/huddle/T0123ABC/C0456DEF', 'slack://channel?team=T0123ABC&id=C0456DEF'),
    ('https://discord.com/channels/1/2', 'discord://-/channels/1/2'),
    ('https://meet.google.com/abc-defg-hij', ''),
    ('https://example.org/x', ''),
])
def test_join_url_choice(url, app):
    assert meetings.app_link(url) == app
    with_app = meetings.join_targets(url, installed=lambda scheme: True)
    without = meetings.join_targets(url, installed=lambda scheme: False)
    assert with_app == ([app, url] if app else [url])
    assert without == [url]


def test_join_falls_back_to_https_when_the_app_fails():
    opened = []
    url = 'https://us02web.zoom.us/j/81234567890'
    got = meetings.open_join(url, lambda target: opened.append(target) or target.startswith('https'),
                             installed=lambda scheme: True)
    assert opened == ['zoommtg://us02web.zoom.us/join?action=join&confno=81234567890', url] and got == url
    assert meetings.web_link('msteams:/l/meetup-join/abc') == 'https://teams.microsoft.com/l/meetup-join/abc'


# ---------------------------------------------------------------------------------------------- Qt and push
def test_popup_buttons_and_notifier(qt_app, org, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from agent_hub.ui.organizer import meeting
    from agent_hub.ui.organizer.notifier import Notifier
    now = dt.datetime.now().replace(second=0, microsecond=0)
    org.create_event({'title': 'Design review', 'start': (now + dt.timedelta(minutes=5)).isoformat(),
                      'conference': 'https://teams.microsoft.com/l/meetup-join/19%3az'})
    shown = []
    n = Notifier(org, lambda: {'meeting_reminder_sound': False}, notify=lambda t, x: True)
    n.meeting.connect(shown.append)
    n.log.set_last_run(now - dt.timedelta(minutes=1))
    n.tick()
    assert [r['title'] for r in shown] == ['Design review']
    (popup,) = meeting.open_popups()
    assert popup.windowFlags() & popup.windowFlags().WindowStaysOnTopHint
    labels = [b.text() for b in popup.findChildren(QPushButton)]
    assert labels[:4] == ['Join', 'Snooze', 'Open event', 'Dismiss']
    assert 'starts in' in popup.when.text() and 'Microsoft Teams' in popup.when.text()
    popup.snooze(5)
    assert meeting.open_popups() == []
    assert reminders.ReminderLog(org.root).data['snoozed']
    n.tick()
    assert len(shown) == 1                                                   # not shown twice
    n.stop()


def test_engine_pushes_meeting_with_join(org, monkeypatch):
    from agent_hub.engine.background import Ticker
    sent = []

    class Engine:
        conf = {}
        organizer = org
        loop = type('L', (), {'call_later': lambda *a, **k: None, 'call_soon': lambda *a, **k: None})()
        events = type('E', (), {'publish': lambda *a, **k: None})()

        def notify(self, kind, title, text, **data):
            sent.append((kind, title, text, data))
    now = dt.datetime.now().replace(second=0, microsecond=0)
    org.create_event({'title': 'Phone meeting', 'start': (now + dt.timedelta(minutes=5)).isoformat(),
                      'conference': 'https://zoom.us/j/123456789'})
    tick = Ticker(Engine())
    tick.log.set_last_run(now - dt.timedelta(minutes=1))
    tick._sync_next = float('inf')
    tick.tick()
    (kind, title, text, data) = [s for s in sent if s[0] == 'meeting'][0]
    assert title == 'Phone meeting' and 'starts in' in text and data['join'] == 'https://zoom.us/j/123456789'
    assert json.dumps(data['reminder'])                                           # serialisable for the push


def test_push_payload_and_old_subscriptions(tmp_path):
    pytest.importorskip('cryptography')
    from agent_hub.engine.push import Push
    push = Push(tmp_path)
    sub = {'endpoint': 'https://push.example/1', 'keys': {'p256dh': 'BKey', 'auth': 'auth'}}
    from agent_hub.engine import push as push_mod
    seen = []
    push.subscribe('d1', dict(sub), ['approval', 'reminder'])                    # subscribed before 0.7
    orig = push_mod.encrypt
    push_mod.encrypt = lambda payload, p, a: seen.append(json.loads(payload)) or b'x'
    try:
        class R:
            status = 201

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        push.send('meeting', 'Call', 'starts in 5 min', {'join': 'https://meet.google.com/a'}, opener=lambda r, timeout: R())
    finally:
        push_mod.encrypt = orig
    assert seen and seen[0]['kind'] == 'meeting' and seen[0]['data']['join'] == 'https://meet.google.com/a'


def test_service_worker_has_join_action():
    from pathlib import Path
    sw = (Path(__file__).resolve().parents[1] / 'src/agent_hub/web/src/sw.js').read_text()
    assert "action: 'join', title: 'Join'" in sw and 'info.join' in sw


@pytest.fixture
def qt_app():
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])
