"""Section 1 of the UX patch: replies are never duplicated, text from external tools is shown without emoji,
the assistant knows its own setup (without secrets), and ``@claude`` / "ask Codex …" hand a message to another
backend, which the router never replaces."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine_helpers import FAKE_BACKENDS, Api, FakeAgent

# what Pi sent for the reply that was shown twice ("Shall I check?I can check whether …"): one assistant message
# with a commentary block and a final_answer block (OpenAI phased output), both streamed as text deltas
COMMENTARY = ('I can’t directly message another assistant from this chat. I can check whether a Claude CLI is '
              'installed and signed in, without sending it a prompt. Shall I check?')
FINAL = ('I can check whether Claude Code is available and authenticated, but I can’t send it a message from '
         'this chat. Would you like me to check?')
PI_EVENTS = [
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


def replay(events):
    from agent_hub.agents.rpc_events import RpcEvents
    from agent_hub.textsafe import merge_final
    reducer, partial = RpcEvents(), ''
    for e in events:
        out = reducer.interpret(e)
        if out and out[0] == 'text':
            partial += out[1]
        elif out and out[0] == 'replace':
            partial = merge_final(partial, *out[1])
    return partial


# ------------------------------------------------------------------ duplicated text (regression)
def test_streamed_commentary_and_final_answer_are_not_glued_together():
    shown = replay(PI_EVENTS)
    assert shown == FINAL
    assert 'Shall I check?I can' not in shown and shown.count('Would you like me to check?') == 1


def test_final_message_replaces_the_partial_and_messages_are_separated():
    from agent_hub.agents.rpc_events import RpcEvents
    from agent_hub.textsafe import final_text, merge_final
    # a message whose final text differs from what was streamed replaces it, never appends
    events = [{'type': 'agent_start'}, {'type': 'message_start', 'message': {'role': 'assistant'}},
              {'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': 'Hello wor'}},
              {'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text',
                                                                                    'text': 'Hello world.'}]}},
              {'type': 'message_start', 'message': {'role': 'assistant'}},
              {'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text',
                                                                                    'text': 'Second part.'}]}},
              {'type': 'agent_settled'}]
    assert replay(events) == 'Hello world.\n\nSecond part.'
    # identical stream and final: nothing changes
    same = [{'type': 'message_start', 'message': {'role': 'assistant'}},
            {'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': 'Done.'}},
            {'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'Done.'}]}}]
    reducer = RpcEvents()
    assert [reducer.interpret(e) for e in same][-1] is None
    assert merge_final('Intro. Partial', 'Partial', 'Final') == 'Intro. Final'
    assert merge_final('Already Final', '', 'Final') == 'Already Final'
    assert final_text({'content': [{'type': 'text', 'text': 'a'}, {'type': 'thinking', 'thinking': 'x'},
                                   {'type': 'text', 'text': 'b'}]}) == 'a\n\nb'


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
        {'key': 'pi', 'kind': 'replacing', 'label': 'Pi (your own setup)', 'group': 'pi', 'tools': True},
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
    chat = api.post('/api/v1/chats', {'title': 'dup', 'backend': 'pi'})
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
    assert plain('small request → Pi · 2 h – done') == 'small request → Pi · 2 h – done'   # sentences untouched
    assert plain('\U0001F916') == ''

    class Host:                                 # a host label with an emoji (as a router could pass)
        label = 'Agent Hub'

        def managed_pi(self):
            return {'label': '\U0001F916 Pi (managed)', 'executable': '/bin/true'}

        def ai_config(self):
            return {}
    found = scheduler.detect_backends({}, host=Host(), ollama_timeout=0.01)
    assert found[0]['label'] == 'Pi (managed)'


def test_native_run_sanitises_and_replaces():
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from agent_hub.core import ChatRun, HubCore
    core = HubCore()
    try:
        chat = core.store.new_chat(backend='pi', title='native')
        run = ChatRun(core, chat['id'])
        run.backend_info = {'label': 'Pi (your own setup)', 'key': 'pi'}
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
    (home / '.pi' / 'agent').mkdir(parents=True)
    (home / '.pi' / 'agent' / 'auth.json').write_text(json.dumps({
        'anthropic': {'type': 'oauth', 'access': 'sk-ant-oat01-SECRET', 'refresh': 'r-SECRET'},
        'openai-codex': {'type': 'oauth', 'access': 'eyJSECRET', 'accountId': 'acct-SECRET'}}))
    (home / '.pi' / 'agent' / 'settings.json').write_text(json.dumps({
        'defaultProvider': 'openai-codex', 'defaultModel': 'gpt-6-luna', 'packages': ['npm:pi-shift-router']}))
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.setattr(setup_info, '_run', lambda args, timeout=6.0: (0, json.dumps({
        'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty', 'email': 'person@example.org',
        'orgId': 'org-SECRET', 'orgName': "person@example.org's Organization", 'subscriptionType': 'pro',
        'planTier': 'pro'})) if 'auth' in args else (0, 'Logged in using ChatGPT'))
    monkeypatch.setattr(setup_info.shutil, 'which', lambda name: '/usr/bin/' + name)
    setup_info.reset_cache()
    backends = [{'key': 'pi', 'kind': 'pi', 'label': 'Pi (your own setup)', 'group': 'pi', 'executable': 'pi'},
                {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic',
                 'executable': 'claude'},
                {'key': 'api:x', 'kind': 'api', 'label': 'Mistral (API key) · mistral-small', 'group': 'api',
                 'provider': 'mistral', 'model': 'mistral-small',
                 'connection': {'id': 'x', 'provider': 'mistral', 'api_key': 'msk-SECRET'}},
                {'key': 'ollama:qwen3.5:0.8b', 'kind': 'ollama', 'label': 'Local · qwen3.5:0.8b', 'group': 'local',
                 'model': 'qwen3.5:0.8b'}]
    text = setup_info.context_text(backends, {'routing_profile': 'eco', 'full_access': False}, backends[0],
                                   ['pdf-tools'])
    assert 'Claude Code: installed and signed in with a Claude subscription (Pro plan)' in text
    assert 'Codex: installed and signed in with a ChatGPT subscription' in text
    assert "Pi's own sign-ins: Claude subscription (Anthropic), ChatGPT subscription (Codex)" in text
    assert 'You are answering through: Pi (your own setup)' in text
    assert 'Mistral (API key) · mistral-small' in text and 'qwen3.5:0.8b' in text
    assert 'Routing profile: eco' in text and 'approvals' in text and 'pdf-tools' in text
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
    backends = [{'key': 'pi', 'kind': 'pi', 'label': 'Pi'}, {'key': 'claude-code', 'kind': 'claude-code',
                                                              'label': 'Claude Code'},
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
    assert mentions.parse('@pi hello', backends)['key'] == 'pi'
    for text in ('I asked Claude yesterday', 'the codex said', 'email@pi', 'see docs @ claude'):
        assert mentions.parse(text, backends) is None, text


def test_router_respects_an_explicit_choice():
    from agent_hub import scheduler
    B = [{'key': 'pi', 'kind': 'pi', 'label': 'Pi', 'group': 'pi', 'tools': True},
         {'key': 'claude-code', 'kind': 'claude-code', 'label': 'Claude Code', 'group': 'anthropic', 'tools': True},
         {'key': 'ollama:q', 'kind': 'ollama', 'label': 'Local', 'group': 'local', 'tools': False, 'size': 2}]
    limits = {'anthropic': 1, 'openai': 1, 'pi': 1, 'local': 1, 'api': 3}
    for profile in ('eco', 'balanced', 'performance', 'manual'):
        conf = {'routing_profile': profile, 'limits': limits, 'when_busy': 'auto', 'full_access': True}
        d = scheduler.plan('claude-code', B, {}, conf, size='small', need_tools=False, explicit=True)
        assert d['action'] == 'run' and d['backend'] == 'claude-code', profile
        busy = scheduler.plan('claude-code', B, {'anthropic': 1}, conf, explicit=True)
        assert busy['action'] == 'queue' and busy['backend'] == 'claude-code' and 'waits' in busy['reason']
        # without an explicit choice, eco / balanced may pick the model
        assert scheduler.plan('auto', B, {}, conf, size='small', need_tools=False)['backend'] in \
            ('ollama:q', 'claude-code', 'pi')
    gone = scheduler.plan('codex', B, {}, {'limits': limits}, explicit=True)
    assert gone['action'] == 'queue' and gone['backend'] == '' and 'not available' in gone['reason']


def test_mention_goes_to_the_named_backend_in_the_same_chat(engine_api):
    handle, api = engine_api
    chat = api.post('/api/v1/chats', {'title': 'mention', 'backend': 'fake'})
    handle.engine.call(lambda: handle.engine.save_settings({**handle.engine.conf, 'routing_profile': 'eco'}))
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
