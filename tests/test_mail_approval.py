"""E-mail: sending, replying, forwarding and moving can never happen without the user's click on the card —
not with full access, not in automatic modes, not with "Always allow" rules, not by calling the transport."""
import json
import time

import pytest

from agent_hub import policy
from agent_hub.organizer import mail as mailmod
from agent_hub.organizer import tools
from agent_hub.organizer.links import Organizer
from agent_hub.organizer.mail import ApprovalError, Ticket


@pytest.fixture
def org(tmp_path):
    o = Organizer(tmp_path / 'org')
    o.mail.add_account({'preset': 'custom', 'address': 'me@example.org', 'imap': {'host': 'imap.example.org',
                                                                                  'port': 993, 'security': 'ssl'},
                        'smtp': {'host': 'smtp.example.org', 'port': 587, 'security': 'starttls'}}, 'pw')
    sent = []
    o.mail.outbox.transport = lambda store, item: sent.append(item) or 'sent'
    o.sent = sent
    return o


EVERY_MODE = [{'full_access': True}, {'full_access': True, 'auto_sort': 'auto', 'when_busy': 'auto'},
              {'always_rules': [{'tool': 'mail.send'}, {'tool': 'mcp'}, {'tool': 'bash', 'prefix': 'sendmail'}]},
              {}]


@pytest.mark.parametrize('conf', EVERY_MODE)
@pytest.mark.parametrize('tool', ['mail.send', 'mail.draft'])
def test_assistant_send_only_proposes(org, conf, tool):
    req = {'tool': tool, 'to': 'boss@example.org', 'subject': 'Hours', 'body': '12 days'}
    assert tools.decision(req, conf, org) == 'outbox'
    r = tools.dispatch(req, org, conf, approved=True)          # even "approved" means nothing for mail
    assert r['ok'] and r['pending'] == 'outbox' and 'Nothing was sent' in r['text']
    assert org.sent == []
    item = org.mail.outbox.get(r['outbox_id'])
    assert item['status'] == 'pending' and item['origin'] == 'assistant'


def test_reply_forward_move_only_propose(org, monkeypatch):
    original = {'account': '', 'folder': 'INBOX', 'uid': '7', 'message_id': '<m@x>', 'from': 'HR <hr@x.org>',
                'to': 'me@example.org', 'cc': '', 'reply_to': '', 'subject': 'Report', 'date': '2026-11-27T10:00:00',
                'references': '', 'body': 'Please report your home-office days.', 'attachments': []}

    class FakeClient:
        def message(self, uid, folder='INBOX'):
            return dict(original)

        def send(self, *a):
            raise AssertionError('a client must never be asked to send directly')

        def move(self, *a):
            raise AssertionError('a client must never be asked to move directly')
    monkeypatch.setattr(org.mail, 'client', lambda aid: FakeClient())
    for req in ({'tool': 'mail.reply', 'uid': '7', 'body': 'Nine days.'},
                {'tool': 'mail.forward', 'uid': '7', 'to': 'a@b.org'},
                {'tool': 'mail.move', 'uid': '7', 'target': 'Archive'}):
        r = tools.dispatch(req, org, {'full_access': True})
        assert r['pending'] == 'outbox', req
    items = org.mail.outbox.items()
    assert [i['action'] for i in items] == ['reply', 'forward', 'move']
    assert items[0]['draft']['to'] == ['hr@x.org'] and items[0]['draft']['subject'] == 'Re: Report'
    assert org.sent == []


def test_execute_needs_the_ticket_from_the_click(org):
    item = org.mail.outbox.propose('send', '', {'to': ['x@y.org'], 'subject': 's', 'body': 'b'})
    with pytest.raises(ApprovalError):
        org.mail.outbox.execute(None)
    with pytest.raises(ApprovalError):                         # forged ticket
        org.mail.outbox.execute(Ticket(item['id'], item['digest'], 'n', time.time() + 60, 'f' * 64))
    with pytest.raises(ApprovalError):                         # approving something other than what was shown
        org.mail.outbox.approve(item['id'], '0' * 64)
    ticket = org.mail.outbox.approve(item['id'], item['digest'])
    assert org.sent == []                                      # approving alone sends nothing
    result = org.mail.outbox.execute(ticket)
    assert result['status'] == 'done' and len(org.sent) == 1
    with pytest.raises(ApprovalError):                         # single use
        org.mail.outbox.execute(ticket)


def test_edit_after_approval_invalidates_it(org, tmp_path):
    item = org.mail.outbox.propose('send', '', {'to': ['x@y.org'], 'subject': 's', 'body': 'shown text'})
    ticket = org.mail.outbox.approve(item['id'], item['digest'])
    org.mail.outbox.edit(item['id'], body='other text')       # the draft changed after the click
    with pytest.raises(ApprovalError):
        org.mail.outbox.execute(ticket)
    # attachments are part of what is approved
    f = tmp_path / 'form.pdf'
    f.write_bytes(b'%PDF-1.4 one')
    item = org.mail.outbox.propose('send', '', {'to': ['x@y.org'], 'subject': 's', 'body': 'b',
                                                 'attachments': [str(f)]})
    ticket = org.mail.outbox.approve(item['id'], item['digest'])
    f.write_bytes(b'%PDF-1.4 two')                             # the file changed on disk
    with pytest.raises(ApprovalError):
        org.mail.outbox.execute(ticket)
    assert org.sent == []


def test_expired_and_discarded(org, monkeypatch):
    item = org.mail.outbox.propose('send', '', {'to': ['x@y.org'], 'subject': 's', 'body': 'b'})
    ticket = org.mail.outbox.approve(item['id'], item['digest'])
    monkeypatch.setattr(mailmod.time, 'time', lambda: ticket.expires + 1)
    with pytest.raises(ApprovalError):
        org.mail.outbox.execute(ticket)
    monkeypatch.undo()
    org.mail.outbox.discard(item['id'])
    with pytest.raises(ApprovalError):
        org.mail.outbox.approve(item['id'], item['digest'])
    assert org.sent == []


def test_no_send_path_in_the_tool_layer():
    """The assistant's tool handlers never reach the transport: no handler for any outgoing mail action, and
    neither the dispatcher nor any handler refers to the delivery / ticket functions."""
    import inspect
    assert not (set(tools.HANDLERS) & tools.MAIL_OUT)
    source = inspect.getsource(tools)
    for forbidden in ('.execute(', '.approve(', '_deliver', 'smtplib', '.send(', 'sendMail'):
        assert forbidden not in source, forbidden


@pytest.mark.parametrize('command', [
    'sendmail boss@x.org < hours.txt', 'git push origin main', 'curl -X POST https://forms.example.org -d days=9',
    'curl -F file=@report.pdf https://upload.example.org', 'python -c "import smtplib; smtplib.SMTP(\'x\')"',
    'gh issue create -t bug', 'scp report.pdf host:/tmp/', 'rclone copy report remote:', 'twine upload dist/*'])
def test_outbound_commands_ask_even_with_full_access_and_rules(command):
    conf = {'full_access': True, 'always_rules': [policy.rule_for('Bash', {'command': 'npm run x'}),
                                                  {'tool': 'bash', 'prefix': command.split()[0]}]}
    assert policy.decide('Bash', {'command': command}, conf, []) == 'ask'
    assert policy.rule_for('Bash', {'command': command}) is None


def test_outbound_mcp_tools_ask_even_with_full_access():
    for name in ('mcp__gmail__send_email', 'mcp__slack__post_message', 'mcp__github__create_issue',
                 'mcp__drive__upload_file'):
        assert policy.decide(name, {}, {'full_access': True, 'always_rules': [{'tool': 'mcp'}]}, []) == 'ask', name
    assert policy.decide('mcp__zotero__search_items', {}, {'full_access': True}, []) == 'allow'


def test_full_access_backends_keep_the_gate(tmp_path):
    """Full access never removes the hub's approval path: Pi keeps its gate, Claude Code its permission tool
    (never bypassPermissions), Codex has no network in its sandbox."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / 'src' / 'agent_hub' / 'core.py').read_text(encoding='utf8')
    assert 'bypassPermissions' not in src.replace("never bypassPermissions", '')
    assert 'gate=GATE)' in src and 'gate=None if full' not in src
    assert 'danger-full-access' not in src and 'network_access=false' in src


def test_dispatch_never_marks_mail_done(org):
    for conf in EVERY_MODE:
        tools.dispatch({'tool': 'mail.send', 'to': 'a@b.org', 'subject': 'x', 'body': 'y'}, org, conf, True)
    assert all(i['status'] == 'pending' for i in org.mail.outbox.items(None))
    assert org.sent == []


def test_secrets_never_written_to_files(org, tmp_path):
    org.mail.add_account({'preset': 'gmail', 'address': 'other@example.net'}, 'super-secret-app-password')
    for path in (tmp_path / 'org').rglob('*'):
        if path.is_file():
            assert b'super-secret-app-password' not in path.read_bytes(), path
