"""Mona 0.19: questions that need reasoning and short follow-ups of a demanding task keep the strong setting;
every agent and model gets the same working method; a reply that arrived during a reload stays on the page."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('text', ['why does the KPFM signal drift during a long scan?', 'compare these two fits',
                                  'explain how the lock-in bandwidth limits the scan speed',
                                  'how can I reduce thermal drift', 'analyse the noise in this spectrum',
                                  'plan the measurement campaign for next week', 'review my abstract'])
def test_questions_that_need_reasoning_get_the_strong_setting(text):
    from agent_hub.scheduler import task_size
    assert task_size(text) == ('large', 'rules: needs reasoning')


def test_a_short_follow_up_carries_on_the_demanding_task():
    from agent_hub.scheduler import task_size
    dev = 'refactor the settings module and add tests'
    assert task_size('yes, do it', None, [dev]) == ('large', 'rules: carries on a demanding task')
    assert task_size('continue', None, [dev, 'yes, do it'])[0] == 'large'
    assert task_size('and the second one?', None, ['why does the fit diverge for small bias?'])[0] == 'large'
    # small talk, a new trivial request, or a chat that moved on: the quick setting
    assert task_size('thanks!', None, [dev])[0] == 'small'
    assert task_size('translate this into French', None, [dev])[0] == 'small'
    assert task_size('ok', None, [dev, 'thanks, that is all'])[0] == 'small'
    assert task_size('yes', None, ['what is 2+2?'])[0] == 'small'
    assert task_size('yes')[0] == 'small'


def test_the_engine_gives_the_earlier_messages_to_the_router():
    text = (ROOT / 'src' / 'agent_hub' / 'engine' / 'core.py').read_text(encoding='utf8')
    assert 'scheduler.task_size(text, self.ai_conf, earlier)' in text


def test_every_conversation_carries_the_working_method():
    from agent_hub import context
    with_tools = context.hub_text(None, [], {}, [Path('/tmp/x')], True)
    chat_only = context.hub_text(None, [], {}, [], False)
    assert '## How to work' in with_tools and 'Change only what was asked' in with_tools
    assert 'Check your work before you answer' in with_tools and 'Never invent a citation' in with_tools
    assert '## How to answer' in chat_only and '## How to work' not in chat_only


def test_a_reply_delivered_during_a_reload_stays_on_the_page():
    js = (ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js' / 'chat.js').read_text(encoding='utf8')
    assert 'runEvents(this.state, chatId) !== seen' in js and '(m.ts || 0) > last' in js
