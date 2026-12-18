"""End-to-end check with the real AI tools installed on this computer (not part of CI: it uses your accounts).

Starts an engine on a throw-away data folder (your own ~/.pi, ~/.claude, ~/.codex sign-ins are used read-only by
the tools themselves), then for every detected backend (Claude Code, Codex, direct API connections, Ollama):
selects it, sends a short question, waits for the answer and checks which backend and model replied. Also checks
an approval with Claude Code, an ``@mention`` hand-off, the setup self-knowledge and the usage rings data.

    python tools/real_backends_check.py [--only pi,claude-code,codex,ollama] [--skip-approval] [--json out.json]

Costs: one or two tiny requests per subscription.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def wait(fn, timeout=240.0, step=0.25):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    ap.add_argument('--skip-approval', action='store_true')
    ap.add_argument('--json', default='')
    ap.add_argument('--native', action='store_true', help='check the native (Qt) engine instead of the web engine')
    args = ap.parse_args(argv)
    if args.native:
        return native(args)
    from agent_hub.engine.runner import start
    sys.path.insert(0, str(ROOT / 'tests'))
    from engine_helpers import Api
    data = Path(tempfile.mkdtemp(prefix='agent-hub-real-'))
    handle = start(data, detect=True, ticker=False)
    api = Api(handle.url, handle.token())
    results = []
    try:
        backends = api.post('/api/v1/backends/refresh')['backends']
        keys = [b['key'] for b in backends]
        print('Detected backends:', ', '.join(keys) or 'none')
        only = [k for k in args.only.split(',') if k]

        def run_state(chat):
            return (api.get(f"/api/v1/chats/{chat['id']}").get('run') or {}).get('state', '')

        def run_chat(backend, text, timeout=240):
            chat = api.post('/api/v1/chats', {'title': 'check ' + backend, 'backend': backend})
            t0 = time.time()
            api.post(f"/api/v1/chats/{chat['id']}/send", {'text': text})
            done = wait(lambda: run_state(chat) in ('done', 'error'), timeout)
            full = api.get(f"/api/v1/chats/{chat['id']}")
            replies = [m for m in full['messages'] if m['role'] in ('assistant', 'note')]
            return chat, full, replies, round(time.time() - t0, 1), done

        for b in backends:
            kind = b['kind']
            if only and not any(b['key'].startswith(o) for o in only):
                continue
            question = 'Reply with exactly the word READY and nothing else.'
            chat, full, replies, secs, done = run_chat(b['key'], question)
            last = replies[-1] if replies else {}
            ok = bool(done) and last.get('role') == 'assistant' and 'READY' in last.get('content', '').upper()
            row = {'backend': b['key'], 'label': b['label'], 'ok': ok, 'seconds': secs,
                   'answered_by': last.get('model', ''), 'actual_model': last.get('actual_model', ''),
                   'reply': last.get('content', '')[:200], 'duplicated': False}
            text = last.get('content', '')
            half = len(text) // 2
            row['duplicated'] = bool(text) and len(text) > 20 and text[:half].strip() == text[half:].strip()
            results.append(row)
            print(f"[{'ok' if ok else 'FAIL'}] {b['label']}: {secs}s, answered by {row['answered_by']} "
                  f"· {row['actual_model'] or 'model not reported'} · {row['reply'][:80]!r}")

        # self-knowledge: the first agent must name the Claude subscription state correctly
        agent = next((b for b in backends if b['kind'] in ('claude-code', 'codex')), None)
        if agent and (not only or any(agent['key'].startswith(o) for o in only)):
            chat, full, replies, secs, done = run_chat(agent['key'], 'Are you connected to my Claude subscription? '
                                                       'Answer in one or two sentences.')
            reply = (replies[-1] if replies else {}).get('content', '')
            results.append({'backend': agent['key'], 'check': 'self-knowledge', 'reply': reply[:400],
                            'ok': 'claude' in reply.lower()})
            print(f"[self-knowledge] {agent['label']}: {reply[:300]!r}")

        # @mention: from a Codex chat, "@claude" must be answered by Claude Code in the same chat
        if 'codex' in keys and 'claude-code' in keys and (not only or 'claude-code' in only):
            chat = api.post('/api/v1/chats', {'title': 'mention check', 'backend': 'codex'})
            api.post(f"/api/v1/chats/{chat['id']}/send", {'text': '@claude Reply with exactly the word HELLO.'})
            wait(lambda: run_state(chat) in ('done', 'error'))
            msgs = api.get(f"/api/v1/chats/{chat['id']}")['messages']
            last = [m for m in msgs if m['role'] == 'assistant'][-1:] or [{}]
            ok = last[0].get('backend') == 'claude-code'
            results.append({'check': '@claude from a Codex chat', 'ok': ok, 'answered_by': last[0].get('model', ''),
                            'reply': last[0].get('content', '')[:120]})
            print(f"[{'ok' if ok else 'FAIL'}] @claude from a Codex chat → {last[0].get('model')} "
                  f"({last[0].get('actual_model', '')}): {last[0].get('content', '')[:60]!r}")

        # approval: Claude Code asked to write outside the allowed folders must ask, and an Allow lets it continue
        if 'claude-code' in keys and not args.skip_approval and (not only or 'claude-code' in only):
            target = Path(tempfile.mkdtemp(prefix='agent-hub-approval-')) / 'approved.txt'
            chat = api.post('/api/v1/chats', {'title': 'approval check', 'backend': 'claude-code'})
            api.post(f"/api/v1/chats/{chat['id']}/send",
                     {'text': f'Use the Write tool to create the file {target} containing the word ok. '
                              'Do not use Bash.'})
            run = wait(lambda: (lambda r: r if r.get('state') == 'approval' and r.get('approvals') else None)(
                api.get(f"/api/v1/chats/{chat['id']}").get('run') or {}), 180)
            asked = bool(run)
            if asked:
                card = run['approvals'][0]
                api.post(f"/api/v1/chats/{chat['id']}/approval", {'choice': 'allow', 'card': card['id']})
            wait(lambda: run_state(chat) in ('done', 'error'), 180)
            ok = asked and target.exists()
            results.append({'check': 'approval (Claude Code write outside the folders)', 'ok': ok, 'asked': asked,
                            'written': target.exists()})
            print(f"[{'ok' if ok else 'FAIL'}] approval asked={asked} file written={target.exists()}")

        # usage rings: provider-reported limits recorded during the turns
        limits = api.get('/api/v1/usage').get('limits') if keys else {}
        results.append({'check': 'usage limits recorded', 'limits': {k: sorted((v or {}).get('windows', {}))
                                                                     for k, v in (limits or {}).items()}})
        print('[usage] limits reported:', {k: sorted((v or {}).get('windows', {})) for k, v in (limits or {}).items()})
    finally:
        handle.stop()
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1), encoding='utf8')
    failed = [r for r in results if r.get('ok') is False]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


def native(args) -> int:
    """The same checks through the native interface's engine (``agent_hub.core.HubCore``)."""
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    app = QCoreApplication.instance() or QCoreApplication([])
    from agent_hub.core import HubCore
    data = Path(tempfile.mkdtemp(prefix='agent-hub-native-'))
    core = HubCore(data)
    results = []
    only = [k for k in args.only.split(',') if k]

    def pump(cond, timeout=240.0):
        end = time.time() + timeout
        while time.time() < end and not cond():
            loop = QEventLoop()
            QTimer.singleShot(100, loop.quit)
            loop.exec()
        return cond()

    def ask(backend, text, approve=False):
        chat = core.store.new_chat(backend=backend, title='native check')
        run = core.run_for(chat['id'])
        if approve:
            run.approvalAsked.connect(lambda _req: QTimer.singleShot(200, lambda: run.answer_approval('allow')))
        t0 = time.time()
        run.send(text, backend)
        pump(lambda: run.state in ('done', 'error'))
        msgs = core.store.get_chat(chat['id'])['messages']
        return [m for m in msgs if m['role'] in ('assistant', 'note')], round(time.time() - t0, 1), run
    print('Detected backends (native):', ', '.join(b['key'] for b in core.backends))
    for b in core.backends:
        if only and not any(b['key'].startswith(o) for o in only):
            continue
        replies, secs, run = ask(b['key'], 'Reply with exactly the word READY and nothing else.')
        last = replies[-1] if replies else {}
        ok = last.get('role') == 'assistant' and 'READY' in last.get('content', '').upper()
        results.append({'engine': 'native', 'backend': b['key'], 'ok': ok, 'seconds': secs,
                        'answered_by': last.get('model', ''), 'actual_model': last.get('actual_model', '')})
        print(f"[{'ok' if ok else 'FAIL'}] native {b['label']}: {secs}s, {last.get('model', '')} · "
              f"{last.get('actual_model', '') or 'model not reported'} · {last.get('content', '')[:60]!r}")
    keys = [b['key'] for b in core.backends]
    if 'codex' in keys and 'claude-code' in keys and (not only or 'claude-code' in only):
        replies, secs, run = ask('codex', '@claude Reply with exactly the word HELLO.')
        last = replies[-1] if replies else {}
        ok = last.get('backend') == 'claude-code'
        results.append({'engine': 'native', 'check': '@claude from a Codex chat', 'ok': ok})
        print(f"[{'ok' if ok else 'FAIL'}] native @claude from a Codex chat → {last.get('model')}")
    if 'claude-code' in keys and not args.skip_approval and (not only or 'claude-code' in only):
        target = Path(tempfile.mkdtemp(prefix='agent-hub-approval-')) / 'approved.txt'
        asked = []
        chat_replies, secs, run = ask('claude-code', f'Use the Write tool to create the file {target} containing '
                                      'the word ok. Do not use Bash.', approve=True)
        ok = target.exists()
        results.append({'engine': 'native', 'check': 'approval', 'ok': ok})
        print(f"[{'ok' if ok else 'FAIL'}] native approval: file written={ok}")
    print('[usage] native limits:', {k: sorted((core.limits.get(k) or {}).get('windows', {}))
                                     for k in ('anthropic', 'openai')})
    core.shutdown()
    pump(lambda: False, 3.0)                     # let the agent processes stop before Qt objects go away
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1), encoding='utf8')
    failed = [r for r in results if r.get('ok') is False]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
