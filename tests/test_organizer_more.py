"""Administrative e-mails, calendar sync / subscriptions, provider-reported limits, mail parsing."""
import datetime as dt
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent_hub import limits
from agent_hub.organizer import admin, sync
from agent_hub.organizer.links import Organizer
from agent_hub.organizer.mail import parse_message, reply_draft


MAIL = {'account': 'm1', 'folder': 'INBOX', 'uid': '42', 'message_id': '<hr-1@example.org>',
        'from': 'HR <hr@example.org>', 'to': 'me@example.org', 'subject': 'Home office days November',
        'body': 'Hello,\nplease report the number of home office days you worked in November by 5 December 2026.\n'
                'Thank you', 'snippet': 'please report…', 'attachments': []}


def test_admin_detect_deadline_period():
    found = admin.detect(MAIL, dt.date(2026, 11, 28))
    assert found and found['deadline'] == '2026-12-05' and found['quantities'] == ['home_office_days']
    assert found['period']['label'] == 'November 2026'
    fr = dict(MAIL, subject='Télétravail', body='Bonjour, merci de nous indiquer vos jours de télétravail '
                                                'avant le 3 décembre. Cordialement')
    assert admin.detect(fr, dt.date(2026, 11, 28))['deadline'] == '2026-12-03'
    assert admin.detect(dict(MAIL, subject='Lunch?', body='Shall we have lunch on Friday?')) is None


def test_admin_todo_once_and_gathered_from_calendar(tmp_path):
    org = Organizer(tmp_path)
    for day in (3, 4, 10, 17, 18):                         # five weekdays "Home office" in November
        org.create_event({'title': 'Home office', 'start': f'2026-11-{day:02d}', 'all_day': True})
    org.create_event({'title': 'Home office', 'start': '2026-11-14', 'all_day': True})   # a Saturday: not counted
    found = admin.detect(MAIL, dt.date(2026, 11, 28))
    task, created = admin.start(org, MAIL, found)
    again, created2 = admin.start(org, MAIL, found)
    assert created and not created2 and task['id'] == again['id'] and task['due'] == '2026-12-05'
    values = admin.gather(org, found)
    assert values[0]['key'] == 'home_office_days' and values[0]['value'] == '5' and not values[0]['missing']
    assert 'calendar' in values[0]['source']
    admin.remember_answers(org.root, {'employee_id': '1234'})
    fields = admin.gather(org, found, [{'name': 'employee_id', 'label': 'Employee ID'}, {'name': 'signature'}])
    by = {f['key']: f for f in fields}
    assert by['employee_id']['value'] == '1234' and by['signature']['missing']
    reply = admin.reply_text(MAIL, values, attached=False)
    assert 'Home-office days' in reply and '5' in reply and reply.startswith('Hello')


def test_fill_pdf_form_fields(tmp_path):
    pypdf = pytest.importorskip('pypdf')
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
    src = tmp_path / 'form.pdf'
    w = PdfWriter()
    page = w.add_blank_page(300, 300)
    field = DictionaryObject({NameObject('/FT'): NameObject('/Tx'), NameObject('/T'): TextStringObject('days'),
                              NameObject('/Type'): NameObject('/Annot'), NameObject('/Subtype'): NameObject('/Widget'),
                              NameObject('/Rect'): ArrayObject([NumberObject(50), NumberObject(50), NumberObject(200),
                                                                NumberObject(80)])})
    ref = w._add_object(field)
    page[NameObject('/Annots')] = ArrayObject([ref])
    w._root_object[NameObject('/AcroForm')] = DictionaryObject({NameObject('/Fields'): ArrayObject([ref])})
    with open(src, 'wb') as f:
        w.write(f)
    assert [f['name'] for f in admin.pdf_fields(src)] == ['days']
    out = tmp_path / 'filled.pdf'
    result = admin.fill_pdf(src, out, {'days': '5'})
    assert result == {'method': 'form fields', 'filled': 1}
    assert pypdf.PdfReader(str(out)).get_fields()['days'].get('/V') == '5'
    assert src.read_bytes() != out.read_bytes()


class FakeRemote(sync.RemoteCalendar):
    def __init__(self):
        self.items = {}
        self.n = 0

    def list(self):
        return {k: (v[0], dict(v[1])) for k, v in self.items.items()}

    def put(self, event, remote_id='', etag=''):
        self.n += 1
        rid = remote_id or f'/cal/{event["uid"]}.ics'
        self.items[rid] = (f'e{self.n}', {k: event[k] for k in ('uid', 'title', 'start', 'end', 'all_day', 'tz')})
        return rid, f'e{self.n}'

    def delete(self, remote_id, etag=''):
        self.items.pop(remote_id, None)


def test_two_way_sync_pull_push_delete(tmp_path):
    org = Organizer(tmp_path)
    cal = org.calendar.add_calendar('Work (CalDAV)', kind='caldav', source={'url': 'https://x', 'interval_min': 30})
    remote = FakeRemote()
    remote.items['/cal/a.ics'] = ('r1', {'uid': 'a@server', 'title': 'From server', 'start': '2026-12-01T09:00:00',
                                         'end': '2026-12-01T10:00:00', 'all_day': False, 'tz': ''})
    counts = sync.two_way(org.calendar, cal['id'], remote)
    assert counts['pulled'] == 1 and counts['pushed'] == 0
    assert [e['title'] for e in org.calendar.events(cal['id'])] == ['From server']
    mine = org.create_event({'title': 'Made here', 'start': '2026-12-02T09:00:00', 'calendar': cal['id']})
    time.sleep(0.01)
    counts = sync.two_way(org.calendar, cal['id'], remote)
    assert counts['pushed'] == 1 and any(v[1]['title'] == 'Made here' for v in remote.items.values())
    assert sync.two_way(org.calendar, cal['id'], remote)['pushed'] == 0          # nothing changed: nothing sent
    org.delete_event(mine['uid'])
    counts = sync.two_way(org.calendar, cal['id'], remote)
    assert counts['deleted_there'] == 1 and not any(v[1]['title'] == 'Made here' for v in remote.items.values())
    remote.items.pop('/cal/a.ics')
    assert sync.two_way(org.calendar, cal['id'], remote)['deleted_here'] == 1
    assert org.calendar.events(cal['id']) == []


def test_subscription_read_only_refresh(tmp_path):
    body = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:h1\r\nDTSTART;VALUE=DATE:20261225\r\n'
            'SUMMARY:Holiday\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n').encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header('Content-Type', 'text/calendar')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        org = Organizer(tmp_path)
        cal = sync.subscribe(org.calendar, f'http://127.0.0.1:{server.server_port}/feed.ics', interval_min=60)
        assert cal['readonly'] and sync.due_subscriptions(org.calendar) == [cal['id']]
        assert sync.refresh_subscription(org.calendar, cal['id'])['events'] == 1
        assert sync.refresh_subscription(org.calendar, cal['id'])['events'] == 1       # replaced, not duplicated
        assert len(org.calendar.events(cal['id'])) == 1 and sync.due_subscriptions(org.calendar) == []
        ev = org.calendar.events(cal['id'])[0]
        with pytest.raises(PermissionError):
            org.calendar.update(ev['uid'], title='changed')
        with pytest.raises(ValueError):
            sync.normalize_url('http://example.org/feed.ics')
        assert sync.normalize_url('webcal://example.org/f.ics') == 'https://example.org/f.ics'
    finally:
        server.shutdown()


def test_limits_parsers(tmp_path):
    now = time.time()
    w = limits.from_claude({'status': 'allowed', 'unifiedWindows': {'five_hour': {'utilization': 0.4,
                                                                                    'resetsAt': int(now) + 3600}}})
    assert w['five_hour']['used'] == 0.4
    w = limits.from_claude({'status': 'allowed_warning', 'rateLimitType': 'seven_day', 'utilization': 0.91,
                            'resetsAt': int(now) + 86400})
    assert w['seven_day']['used'] == 0.91 and w['seven_day']['status'] == 'allowed_warning'
    w = limits.from_codex({'primary': {'used_percent': 64.0, 'window_minutes': 300, 'resets_at': now + 100},
                           'secondary': {'used_percent': 26.0, 'window_minutes': 10080, 'resets_at': now + 1000}})
    assert round(w['five_hour']['used'], 2) == 0.64 and round(w['seven_day']['used'], 2) == 0.26
    w = limits.from_headers({'x-ratelimit-limit-tokens': '30000', 'x-ratelimit-remaining-tokens': '27000',
                             'x-ratelimit-reset-tokens': '6m0s'})
    assert round(w['tokens']['used'], 2) == 0.1 and 355 < w['tokens']['resets_at'] - now < 365
    # Codex session log (read-only)
    folder = tmp_path / '.codex' / 'sessions' / '2026' / '11' / '28'
    folder.mkdir(parents=True)
    (folder / 'rollout-x.jsonl').write_text(json.dumps({'type': 'event_msg', 'payload': {
        'type': 'token_count', 'rate_limits': {'primary': {'used_percent': 12.0, 'window_minutes': 300,
                                                           'resets_at': now + 600}}}}) + '\n', encoding='utf8')
    found, _observed = limits.codex_rate_limits(tmp_path)
    assert round(found['five_hour']['used'], 2) == 0.12
    store = limits.Limits(tmp_path / 'hub')
    store.record('anthropic', {'five_hour': {'used': 0.5, 'resets_at': now - 10}}, 'reported by Anthropic')
    assert store.get('anthropic')['windows']['five_hour']['reset'] is True
    assert store.get('pi') is None                                            # nothing invented
    assert limits.human_reset(None) == 'reset time not reported'


def test_parse_message_and_reply_draft():
    raw = (b'From: HR <hr@example.org>\r\nTo: me@example.org\r\nSubject: Form\r\nMessage-ID: <x@y>\r\n'
           b'Date: Fri, 27 Nov 2026 10:00:00 +0100\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; '
           b'boundary="B"\r\n\r\n--B\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nPlease fill in the form.'
           b'\r\n--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="form.pdf"\r\n'
           b'Content-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQ=\r\n--B--\r\n')
    m = parse_message(raw, 'm1', 'INBOX', '9')
    assert m['subject'] == 'Form' and m['body'].startswith('Please fill') and m['attachments'][0]['name'] == 'form.pdf'
    d = reply_draft(m, 'Done.', {'address': 'me@example.org'})
    assert d['to'] == ['hr@example.org'] and d['subject'] == 'Re: Form' and d['in_reply_to'] == '<x@y>'
    assert '> Please fill in the form.' in d['body']
