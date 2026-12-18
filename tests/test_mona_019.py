"""Mona 0.19 (0.24: the size guess was removed):
every agent and model gets the same working method; a reply that arrived during a reload stays on the page."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_the_size_guess_is_gone_the_user_chooses():
    """0.24: the router that guessed a strong or quick setting from the words was removed: the user picks the
    model and the effort in the message box."""
    from agent_hub import scheduler
    assert not hasattr(scheduler, 'task_size')
    text = (ROOT / 'src' / 'agent_hub' / 'engine' / 'core.py').read_text(encoding='utf8')
    assert 'task_size' not in text and 'choice_args' in text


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
