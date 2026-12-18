"""Which model answers, and when (Qt-free).

* ``detect_backends()`` lists what is usable on this computer: Claude Code, Codex, local Ollama models, direct API
  connections.
* Each backend belongs to an *account group* (Claude subscription, ChatGPT subscription, local, API …). A
  Pro / Plus subscription handles one long agent run at a time comfortably, so by default each group runs
  one request at a time (Settings › Parallel work).
* ``plan()`` decides for a new request on the model the user chose: run it now, offer another free model (ask),
  switch when the user allowed it, or wait in the queue. 0.24: there is no automatic model choice any more (no Auto,
  no routing profiles, no Pi): the user picks the model and its effort in the message box.
"""
from __future__ import annotations


LABELS = {'claude-code': 'Claude Code', 'codex': 'Codex (ChatGPT)', 'ollama': 'Local',
          'api': 'API'}
GROUP_LABELS = {'anthropic': 'Claude subscription', 'openai': 'ChatGPT subscription',
                'local': 'this computer', 'api': 'API keys'}


def detect_backends(conf=None, ollama_timeout: float = 1.5, host=None) -> list[dict]:
    """Every backend usable here. Never raises; missing parts are simply absent."""
    from .host import current
    host = host or current()
    out = []
    try:
        conf = conf if conf is not None else host.ai_config()
    except Exception:
        conf = {}
    # --- Claude Code / Codex (their own sign-in)
    try:
        from .agents.cli_events import detect
        for key, group in (('claude-code', 'anthropic'), ('codex', 'openai')):
            exe = (conf.get('agent_executable') if conf.get('backend') == key else '') or detect(key)
            if exe:
                out.append({'key': key, 'kind': key, 'label': LABELS[key], 'group': group, 'tools': True,
                            'executable': exe, 'note': 'uses its own sign-in'})
    except Exception:
        pass
    # --- local models (Ollama), chat only
    try:
        from .agents import ollama
        base = conf.get('judge_url') or ollama.OLLAMA_URL
        if ollama.running(base, timeout=ollama_timeout):
            for m in ollama.installed(base):
                name = m.get('name', '')
                if not name or 'embed' in name:
                    continue
                out.append({'key': 'ollama:' + name, 'kind': 'ollama', 'label': 'Local · ' + name,
                            'group': 'local', 'tools': False, 'model': name, 'base': base,
                            'size': int(m.get('size') or 0), 'note': 'free, runs on this computer'})
    except Exception:
        pass
    # --- direct connections (API keys, LM Studio, llama.cpp, custom endpoints), chat only
    try:
        from . import settings_store as ss
        for c in conf.get('connections') or []:
            meta = ss.PROVIDERS.get(c.get('provider'), {})
            if not meta or not c.get('model') or c.get('provider') == 'ollama':
                continue
            local = meta['kind'] == 'local' or str(c.get('base', '')).startswith(('http://127.', 'http://localhost'))
            if meta['kind'] == 'api' and not ss.api_key(c):
                continue
            out.append({'key': f"api:{c['id']}", 'kind': 'api', 'label': f"{c.get('label') or meta['label']} · {c['model']}",
                        'group': 'local' if local else 'api', 'tools': False, 'provider': c['provider'],
                        'wire': meta['wire'], 'model': c['model'], 'base': c.get('base', ''), 'connection': c,
                        'account': c.get('label', ''), 'note': 'runs on this computer' if local else 'billed per token'})
            # 0.22: the other models chosen for this account, each a choice of its own in every model picker
            for extra in c.get('enabled') or []:
                if not isinstance(extra, str) or not extra or extra == c['model']:
                    continue
                out.append(dict(out[-1], key=f"api:{c['id']}:{extra}", model=extra,
                                label=f"{c.get('label') or meta['label']} · {extra}"))
        # a host's single legacy connection (e.g. SPM Studio's "Direct API" provider + model)
        if conf.get('provider') and conf.get('model') and conf.get('provider') != 'ollama':
            from .agents.security import CredentialStore
            if CredentialStore().get(conf['provider']):
                provider = conf['provider']
                out.append({'key': f"api:{provider}/{conf['model']}", 'kind': 'api',
                            'label': f"API · {provider}/{conf['model']}", 'group': 'api', 'tools': False,
                            'provider': provider, 'wire': ss.wire(provider) if provider in ss.PROVIDERS else 'openai',
                            'model': conf['model'], 'base': conf.get('api_base', ''),
                            'connection': {'id': '', 'provider': provider}, 'account': provider,
                            'note': 'billed per token'})
    except Exception:
        pass
    for b in out:                                # 0.10: is it signed in?
        b.setdefault('ready', True)
        if b['kind'] in ('claude-code', 'codex') and not b.get('managed'):
            ready, why = signed_in(b['kind'])
            b['ready'] = ready
            if not ready:
                b['ready_note'] = why
    from .textsafe import plain
    for b in out:                                # labels may come from a host, Ollama or a user's connection
        b['label'] = plain(b['label'], 80) or LABELS.get(b['kind'], b['kind'])
        describe(b)
    return out


PROVIDER_KEYS = ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY', 'OPENROUTER_API_KEY',
                 'MISTRAL_API_KEY', 'GROQ_API_KEY', 'XAI_API_KEY', 'DEEPSEEK_API_KEY')


def signed_in(kind: str, home=None) -> tuple[bool, str]:
    """Can this agent answer without a sign-in first? (0.10) Looks only at whether its own credential files or
    keys exist — never at their content. Unknown cases count as signed in."""
    import os
    import sys
    from pathlib import Path
    home = Path(home or Path.home())

    def has(*names):
        return any((home / n).is_file() and (home / n).stat().st_size > 2 for n in names)
    if kind == 'claude-code':
        if os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('CLAUDE_CODE_OAUTH_TOKEN') or sys.platform == 'darwin':
            return True, ''                        # macOS keeps the sign-in in the Keychain
        if has('.claude/.credentials.json'):
            return True, ''
        try:
            import json
            data = json.loads((home / '.claude.json').read_text(encoding='utf8'))
            if data.get('oauthAccount') or data.get('primaryApiKey'):
                return True, ''
        except (OSError, ValueError):
            pass
        return False, 'Claude Code is not signed in (run "claude", then /login)'
    if kind == 'codex':
        if os.environ.get('OPENAI_API_KEY') or os.environ.get('CODEX_API_KEY') or has('.codex/auth.json'):
            return True, ''
        return False, 'Codex is not signed in (run "codex login")'
    return True, ''


SECTIONS = (('agents', 'Agents'), ('cloud', 'Cloud models'), ('local', 'Local models'))


def describe(b: dict) -> dict:
    """Adds what the model picker shows: ``short`` (pill text), ``section`` and a one-line ``description``."""
    kind, group = b.get('kind', ''), b.get('group', '')
    if b.get('tools'):
        section = 'agents'
    else:
        section = 'local' if group == 'local' else 'cloud'
    if kind == 'claude-code':
        short, desc = 'Claude Code', 'Agent; uses your Claude sign-in (subscription or key)'
    elif kind == 'codex':
        short, desc = 'Codex', 'Agent; uses your ChatGPT / OpenAI sign-in'
    elif kind == 'ollama':
        short = str(b.get('model') or b['label']).replace(':', ' ')
        desc = 'Runs on this computer, free; chat only'
    elif kind == 'api':
        model = str(b.get('model') or '')
        short = model.split('/')[-1][:28] or b['label']
        desc = ('Runs on this computer; chat only' if group == 'local' else
                f"{(b.get('connection') or {}).get('label') or b.get('provider', 'API')} key, billed per token; "
                'chat only')
    else:
        short, desc = b['label'], b.get('note', '')
    b.setdefault('short', short)
    b.setdefault('section', section)
    b.setdefault('description', desc)
    return b


def find(backends: list[dict], key: str) -> dict | None:
    return next((b for b in backends if b['key'] == key), None)


# ------------------------------------------------------------------ capacity
def capacity(backend: dict, running: dict, conf: dict) -> int:
    """Free slots in the backend's account group (``running``: {group: count})."""
    group = backend.get('group', 'api')
    limit = int((conf.get('limits') or {}).get(group, 1))
    return limit - int(running.get(group, 0))


def default_key(backends: list[dict], conf: dict) -> str:
    """0.24: the model a chat uses when the user has not picked one (a chat from before 0.24 on "Auto" or "Pi"): the
    default chosen in Settings, else the first signed-in agent (Claude Code, then Codex), else the first model."""
    wanted = str((conf or {}).get('default_backend') or '')
    if wanted and find(backends, wanted):
        return wanted
    usable = [b for b in backends if b.get('ready', True)] or list(backends)
    for kind in ('claude-code', 'codex'):
        hit = next((b for b in usable if b['kind'] == kind), None)
        if hit:
            return hit['key']
    return usable[0]['key'] if usable else ''


def _others(backends: list[dict], chosen: dict) -> list[dict]:
    """Other models that could take a request when the chosen one is busy: another agent for an agent (the work
    needs tools), any model for a chat model."""
    agents = [b for b in backends if b['tools']]
    rest = [b for b in backends if not b['tools']]
    return agents if chosen.get('tools') else rest + agents


def plan(requested: str, backends: list[dict], running: dict, conf: dict, busy_names: dict | None = None,
         explicit: bool = False, **_ignored) -> dict:
    """Decide how to run a request on the model the user chose.

    Returns ``{'action': 'run' | 'ask' | 'queue', 'backend': key or '', 'alternative': key or '',
    'reason': text}``. ``requested`` is a backend key (``'auto'``, ``'pi'`` or an unknown key from before 0.24 means
    the default model). ``explicit``: the user named the backend for this message (``@claude`` …): when busy the
    message waits for it. Otherwise Settings › Parallel work says what happens when the chosen model is busy: ask
    (a card offers another free model), queue, or switch.
    """
    busy_names = busy_names or {}
    if not backends:
        return {'action': 'queue', 'backend': '', 'alternative': '',
                'reason': 'No model is set up yet: open Settings › AI accounts first.'}
    chosen = find(backends, requested)
    if chosen is None:
        if explicit:
            return {'action': 'queue', 'backend': '', 'alternative': '', 'reason': f'{requested} is not available here.'}
        chosen = find(backends, default_key(backends, conf))
    if capacity(chosen, running, conf) > 0:
        return {'action': 'run', 'backend': chosen['key'], 'alternative': '', 'reason': ''}
    busy = busy_names.get(chosen['group'], '')
    if explicit:
        return {'action': 'queue', 'backend': chosen['key'], 'alternative': '',
                'reason': f"{chosen['label']} is already working" + (f' on “{busy}”' if busy else '') +
                '; your message waits for it.'}
    others = [b for b in _others(backends, chosen)
              if b['key'] != chosen['key'] and b['group'] != chosen['group'] and b.get('ready', True)
              and capacity(b, running, conf) > 0]
    reason = (f"{chosen['label']} is already working" + (f' on “{busy}”' if busy else '') +
              f" ({GROUP_LABELS.get(chosen['group'], chosen['group'])}: "
              f"{(conf.get('limits') or {}).get(chosen['group'], 1)} at a time).")
    if not others:
        return {'action': 'queue', 'backend': chosen['key'], 'alternative': '', 'reason': reason +
                ' No other model is free, so it waits in the queue.'}
    alt = others[0]
    mode = conf.get('when_busy', 'ask')
    if mode == 'auto':
        return {'action': 'run', 'backend': alt['key'], 'alternative': chosen['key'],
                'reason': reason + f" Switched to {alt['label']}."}
    if mode == 'queue':
        return {'action': 'queue', 'backend': chosen['key'], 'alternative': alt['key'], 'reason': reason}
    return {'action': 'ask', 'backend': chosen['key'], 'alternative': alt['key'], 'reason': reason}
