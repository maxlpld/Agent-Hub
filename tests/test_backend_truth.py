"""Section 1 of the UX patch: replies are never duplicated, text from external tools is shown without emoji,
the assistant knows its own setup (without secrets), and ``@claude`` / "ask Codex …" hand a message to another
backend, which the router never replaces."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine_helpers import FAKE_BACKENDS, Api, FakeAgent

# what an agent sent for the reply that was shown twice ("Shall I check?I can check whether …"): one assistant message
# with a commentary block and a final_answer block (OpenAI phased output), both streamed as text deltas
COMMENTARY = ('I can’t directly message another assistant from this chat. I can check whether a Claude CLI is '
              'installed and signed in, without sending it a prompt. Shall I check?')
FINAL = ('I can check whether Claude Code is available and authenticated, but I can’t send it a message from '
         'this chat. Would you like me to check?')
AGENT_EVENTS = [
    {'type': 'agent_start'},
    {'type': 'message_start', 'message': {'role': 'assistant'}},
    *[{'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': piece}}
      for piece in (COMMENTARY[:40], COMMENTARY[40:], FINAL[:30], FINAL[30:])],
    {'type': 'message_end', 'message': {'role': 'assistant', 'stopReason': 'stop', 'content': [
        {'type': 'text', 'text': COMMENTARY, 'textSignature': json.dumps({'v': 1, 'id': 'a', 'phase': 'commentary'})},
        {'type': 'text', 'text': FINAL, 'textSignature': json.dumps({'v': 1, 'id': 'b', 'phase': 'final_answer'})}]}},
    {'type': 'agent_end'}, {'type': 'agent_settled'},
]
EMOJI_STATUS = ['⚡ Fast · gpt-6-luna', '\U0001F9E0 Smart → claude-sonnet-5 ✅',
                '\U0001F50D Running tool: grep \U0001F680', '⭐️ judge: qwen3.5 \U0001F1EB\U0001F1F7']


# ------------------------------------------------------------------ duplicated text (regression)
def test_streamed_commentary_and_final_answer_are_not_glued_together():
    """0.24: the Pi stream reducer is gone; the final text still replaces what was streamed, never appended."""
    from agent_hub.textsafe import merge_final
    shown = merge_final(COMMENTARY + FINAL, COMMENTARY + FINAL, FINAL)
    assert shown == FINAL
    assert 'Shall I check?I can' not in shown and shown.count('Would you like me to check?') == 1


def test_final_message_replaces_the_partial_and_messages_are_separated():
    from agent_hub.textsafe import merge_final
    # a message whose final text differs from what was streamed replaces it, never appends
    assert merge_final('Hello wor', 'Hello wor', 'Hello world.') == 'Hello world.'
    assert merge_final('First. Hello wor', 'Hello wor', 'Hello world.') == 'First. Hello world.'


class ReplacingAgent(FakeAgent):
    """Streams the commentary and the final answer, then replaces them with the final answer (like Pi)."""

    def prompt(self, message):                  # an agent backend (like Pi) gets the message text
        self.prompt_messages([{'role': 'user', 'content': message}])

    def prompt_messages(self, messages):
        self.pending = True
        self.prompts.append(messages[-1]['content'])
        self.loop.call_later(10, lambda: self.status.emit(EMOJI_STATUS[0]), owner=self)
        self.loop.call_later(20, lambda: self.activity.emit(EMOJI_STATUS[2]), owner=self)
        self.loop.call_later(30, lambda: self.text.emit(COMMENTARY), owner=self)
        self.loop.call_later(40, lambda: self.text.emit(FINAL), owner=self)
        self.loop.call_later(50, lambda: self.retext.emit(COMMENTARY + FINAL, FINAL), owner=self)
        self.loop.call_later(60, lambda: self.model.emit(EMOJI_STATUS[1]), owner=self)
        self.loop.call_later(80, self._end, owner=self)

    def _end(self):
        self.pending = False
        self.settled.emit()


@pytest.fixture
def engine_api(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub import setup_info
    setup_info.reset_cache()
    monkeypatch.setattr(setup_info, 'claude_status', lambda exe='': {'installed': True, 'signed_in': True,
                                                                    'method': 'subscription', 'plan': 'pro'})
    monkeypatch.setattr(setup_info, 'codex_status', lambda exe='': {'installed': False, 'signed_in': False,
                                                                   'method': ''})
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    handle.engine.backend_factories['fake'] = FakeAgent
    handle.engine.backend_factories['replacing'] = ReplacingAgent
    backends = [dict(b) for b in FAKE_BACKENDS] + [
        {'key': 'agent', 'kind': 'replacing', 'label': 'An agent', 'group': 'anthropic', 'tools': True},
        {'key': 'claude-code', 'kind': 'fake', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True},
        {'key': 'codex', 'kind': 'fake', 'label': 'Codex (ChatGPT)', 'group': 'openai', 'tools': True}]
    handle.engine.call(lambda: setattr(handle.engine, 'backends', backends))
    yield handle, Api(handle.url, handle.token())
    handle.stop()
    setup_info.reset_cache()


def _finish(api, chat):
    api.wait(lambda: (api.get(f"/api/v1/chats/{chat['id']}").get('run') or {}).get('state') in ('done', 'error'))
    return api.get(f"/api/v1/chats/{chat['id']}")


def test_engine_keeps_only_the_final_answer_and_strips_emoji(engine_api):
    handle, api = engine_api
    events = []
    handle.engine.events.subscribe(events.append) if hasattr(handle.engine.events, 'subscribe') else None
    chat = api.post('/api/v1/chats', {'title': 'dup', 'backend': 'agent'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'test'})
    full = _finish(api, chat)
    reply = [m for m in full['messages'] if m['role'] == 'assistant'][-1]
    assert reply['content'] == FINAL
    from agent_hub.textsafe import has_pictographs
    shown = json.dumps({k: reply.get(k) for k in ('model', 'actual_model', 'route', 'activity')}) + \
        json.dumps(full.get('run') or {})
    assert not has_pictographs(json.loads(json.dumps(shown))), shown
    assert reply['actual_model'] == 'Smart → claude-sonnet-5'
    assert any('Running tool: grep' in a for a in reply['activity'])


def test_no_emoji_reaches_the_screen_from_backend_fixtures():
    """Runtime text from backends (status, activity, tool names, model labels) is sanitised."""
    from agent_hub.textsafe import has_pictographs, plain
    from agent_hub import scheduler
    for text in EMOJI_STATUS:
        assert has_pictographs(text) and not has_pictographs(plain(text)) and plain(text)
    assert plain('small request → Claude Code · 2 h – done') == 'small request → Claude Code · 2 h – done'
    assert plain('\U0001F916') == ''
    assert scheduler.describe({'key': 'x', 'kind': 'api', 'label': plain('\U0001F916 Mine'), 'group': 'api'})['label'] == 'Mine'


def test_native_run_sanitises_and_replaces():
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from agent_hub.core import ChatRun, HubCore
    core = HubCore()
    try:
        chat = core.store.new_chat(backend='claude-code', title='native')
        run = ChatRun(core, chat['id'])
        run.backend_info = {'label': 'Claude Code', 'key': 'claude-code'}
        run.turn = {'route': []}
        infos = []
        run.info.connect(infos.append)
        run._text(COMMENTARY)
        run._text(FINAL)
        run._retext(COMMENTARY + FINAL, FINAL)
        assert run.partial == FINAL
        run._model('⚡ gpt-6-luna')
        run._activity('\U0001F50D Running tool: grep')
        run._route_event('\U0001F9E0 Smart tier')
        assert run.turn['model'] == 'gpt-6-luna' and run.turn['activity'] == ['Running tool: grep']
        assert run.turn['route'] == ['Smart tier']
    finally:
        core.shutdown()


# ------------------------------------------------------------------ the assistant knows its own setup
def test_setup_context_is_specific_and_has_no_secrets(tmp_path, monkeypatch):
    from agent_hub import setup_info
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.setattr(setup_info, '_run', lambda args, timeout=6.0: (0, json.dumps({
        'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty', 'email': 'person@example.org',
        'orgId': 'org-SECRET', 'orgName': "person@example.org's Organization", 'subscriptionType': 'pro',
        'planTier': 'pro'})) if 'auth' in args else (0, 'Logged in using ChatGPT'))
    monkeypatch.setattr(setup_info.shutil, 'which', lambda name: '/usr/bin/' + name)
    setup_info.reset_cache()
    backends = [{'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic',
                 'executable': 'claude'},
                {'key': 'api:x', 'kind': 'api', 'label': 'Mistral (API key) · mistral-small', 'group': 'api',
                 'provider': 'mistral', 'model': 'mistral-small',
                 'connection': {'id': 'x', 'provider': 'mistral', 'api_key': 'msk-SECRET'}},
                {'key': 'ollama:qwen3.5:0.8b', 'kind': 'ollama', 'label': 'Local · qwen3.5:0.8b', 'group': 'local',
                 'model': 'qwen3.5:0.8b'}]
    active = dict(backends[0], chosen_model='opus', effort='high', route_args='--model opus')
    text = setup_info.context_text(backends, {'full_access': False}, active, ['pdf-tools'])
    assert 'Claude Code: installed and signed in with a Claude subscription (Pro plan)' in text
    assert 'Codex: installed and signed in with a ChatGPT subscription' in text
    assert 'You are answering through: Claude Code' in text
    assert 'the user picked this agent in the message box' in text and 'model opus' in text and 'effort high' in text
    assert 'Mistral (API key) · mistral-small' in text and 'qwen3.5:0.8b' in text
    assert 'approvals' in text and 'pdf-tools' in text and 'Pi' not in text and 'Routing' not in text
    for secret in ('SECRET', 'sk-ant', 'eyJ', 'person@example.org', 'org-', 'acct-'):
        assert secret not in text, secret
    setup_info.reset_cache()


def test_every_backend_gets_the_setup_context(engine_api):
    handle, api = engine_api
    seen = []

    class Capturing(FakeAgent):
        def prompt_messages(self, messages):
            seen.append(messages[0]['content'])
            super().prompt_messages(messages)
    handle.engine.backend_factories['fake'] = Capturing
    chat = api.post('/api/v1/chats', {'title': 'who', 'backend': 'fake-chat'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'Are you connected to my Claude subscription?'})
    _finish(api, chat)
    assert seen and 'Claude Code: installed and signed in with a Claude subscription (Pro plan)' in seen[0]
    assert 'You are answering through: Fake chat model' in seen[0]
    # agents (one process per turn or Pi) get it in their context file
    chat = api.post('/api/v1/chats', {'title': 'agent', 'backend': 'claude-code'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': 'hello'})
    _finish(api, chat)
    context = (handle.engine.root / 'context' / f"{chat['id']}.md").read_text(encoding='utf8')
    assert '## Mona setup' in context   # 0.12: the agents are told they run in Mona and 'You are answering through: Claude Code' in context


# ------------------------------------------------------------------ @mentions and an explicit choice
def test_mentions_are_parsed():
    from agent_hub import mentions
    backends = [{'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code'},
                {'key': 'ollama:a', 'kind': 'ollama', 'label': 'Local · a', 'size': 1},
                {'key': 'ollama:b', 'kind': 'ollama', 'label': 'Local · b', 'size': 3}]
    m = mentions.parse('@claude are you connected?', backends)
    assert m == {'target': 'claude', 'key': 'claude-code', 'label': 'Claude Code', 'text': 'are you connected?',
                 'available': True}
    assert mentions.parse('Hey @Codex, look at this', backends)['key'] == 'codex'
    assert not mentions.parse('Hey @Codex, look at this', backends)['available']
    assert mentions.parse('ask Claude whether the tests pass', backends)['key'] == 'claude-code'
    assert mentions.parse('Please ask codex to review the patch', backends)['target'] == 'codex'
    assert mentions.parse('demande à Claude de relire', backends)['target'] == 'claude'
    assert mentions.parse('@local summarise this', backends)['key'] == 'ollama:b'      # not the Judge-size one
    assert mentions.parse('@pi hello', backends) is None                       # 0.24: Pi was removed
    for text in ('I asked Claude yesterday', 'the codex said', 'email@pi', 'see docs @ claude'):
        assert mentions.parse(text, backends) is None, text


def test_router_respects_an_explicit_choice():
    from agent_hub import scheduler
    B = [{'key': 'codex', 'kind': 'codex', 'label': 'Codex', 'group': 'openai', 'tools': True},
         {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True},
         {'key': 'ollama:q', 'kind': 'ollama', 'label': 'Local', 'group': 'local', 'tools': False, 'size': 2}]
    limits = {'anthropic': 1, 'openai': 1, 'local': 1, 'api': 3}
    conf = {'limits': limits, 'when_busy': 'auto'}
    d = scheduler.plan('claude-code', B, {}, conf, explicit=True)
    assert d['action'] == 'run' and d['backend'] == 'claude-code'
    busy = scheduler.plan('claude-code', B, {'anthropic': 1}, conf, explicit=True)
    assert busy['action'] == 'queue' and busy['backend'] == 'claude-code' and 'waits' in busy['reason']
    # without @, a busy model may give way to a free one when the user allowed it (Settings › Parallel work)
    assert scheduler.plan('claude-code', B, {'anthropic': 1}, conf)['backend'] == 'codex'
    gone = scheduler.plan('gemini', B, {}, {'limits': limits}, explicit=True)
    assert gone['action'] == 'queue' and gone['backend'] == '' and 'not available' in gone['reason']


def test_mention_goes_to_the_named_backend_in_the_same_chat(engine_api):
    handle, api = engine_api
    chat = api.post('/api/v1/chats', {'title': 'mention', 'backend': 'fake'})
    api.post(f"/api/v1/chats/{chat['id']}/send", {'text': '@claude are you connected to my subscription?'})
    full = _finish(api, chat)
    user, reply = [m for m in full['messages'] if m['role'] in ('user', 'assistant')][-2:]
    assert user['to'] == 'claude-code' and reply['backend'] == 'claude-code' and reply['model'] == 'Claude Code'
    assert full['backend'] == 'fake'             # the chat keeps its own model for the next message
    assert any('as you asked' in r for r in reply['route'])
    # an unavailable target is a clear error, not a silent re-route
    chat2 = api.post('/api/v1/chats', {'title': 'gone', 'backend': 'fake'})
    handle.engine.call(lambda: setattr(handle.engine, 'backends',
                                       [b for b in handle.engine.backends if b['key'] != 'codex']))
    api.post(f"/api/v1/chats/{chat2['id']}/send", {'text': 'ask Codex to review this'})
    full = _finish(api, chat2)
    assert full['messages'][-1]['role'] == 'note' and 'not available' in full['messages'][-1]['content']
