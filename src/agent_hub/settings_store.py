"""Standalone AI connections (Qt-free): direct API accounts and local endpoints, without Pi.

``ai.json`` next to the hub data holds only non-secret fields. API keys go to the OS keyring through
``agents.security.CredentialStore`` under ``<provider>#<connection id>`` (never in this file, logs or
exports).

Connection: ``{'id', 'provider', 'label', 'model', 'base', 'models': [...]}``. Providers:
``openai``, ``anthropic``, ``gemini``, ``openrouter``, ``mistral``, ``deepseek`` (API key) and
``ollama``, ``lmstudio``, ``llamacpp``, ``custom`` (local or self-hosted OpenAI-compatible endpoints).

0.22: ``xai``, ``groq``, ``together``, ``fireworks``, ``cerebras`` and ``perplexity`` (API key, the same wire as
OpenAI). A connection can offer several of its account's models: ``model`` is the main one and ``enabled`` lists
the others; each is a choice of its own in every model picker (``scheduler.detect_backends``). ``discover_models``
lists what an account offers before the connection is saved.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

PROVIDERS = {
    'openai': {'label': 'OpenAI (API key)', 'base': 'https://api.openai.com/v1', 'kind': 'api', 'wire': 'openai'},
    'anthropic': {'label': 'Anthropic (API key)', 'base': 'https://api.anthropic.com/v1', 'kind': 'api',
                  'wire': 'anthropic'},
    'gemini': {'label': 'Google Gemini (API key)', 'base': 'https://generativelanguage.googleapis.com/v1beta',
               'kind': 'api', 'wire': 'gemini'},
    'openrouter': {'label': 'OpenRouter (API key)', 'base': 'https://openrouter.ai/api/v1', 'kind': 'api',
                   'wire': 'openai'},
    'mistral': {'label': 'Mistral (API key)', 'base': 'https://api.mistral.ai/v1', 'kind': 'api', 'wire': 'openai'},
    'deepseek': {'label': 'DeepSeek (API key)', 'base': 'https://api.deepseek.com/v1', 'kind': 'api',
                 'wire': 'openai'},
    'xai': {'label': 'xAI (API key)', 'base': 'https://api.x.ai/v1', 'kind': 'api', 'wire': 'openai'},
    'groq': {'label': 'Groq (API key)', 'base': 'https://api.groq.com/openai/v1', 'kind': 'api', 'wire': 'openai'},
    'together': {'label': 'Together (API key)', 'base': 'https://api.together.xyz/v1', 'kind': 'api',
                 'wire': 'openai'},
    'fireworks': {'label': 'Fireworks (API key)', 'base': 'https://api.fireworks.ai/inference/v1', 'kind': 'api',
                  'wire': 'openai'},
    'cerebras': {'label': 'Cerebras (API key)', 'base': 'https://api.cerebras.ai/v1', 'kind': 'api',
                 'wire': 'openai'},
    'perplexity': {'label': 'Perplexity (API key)', 'base': 'https://api.perplexity.ai', 'kind': 'api',
                   'wire': 'openai'},
    'ollama': {'label': 'Ollama (local)', 'base': 'http://127.0.0.1:11434', 'kind': 'local', 'wire': 'ollama'},
    'lmstudio': {'label': 'LM Studio (local server)', 'base': 'http://127.0.0.1:1234/v1', 'kind': 'local',
                 'wire': 'openai'},
    'llamacpp': {'label': 'llama.cpp server (local)', 'base': 'http://127.0.0.1:8080/v1', 'kind': 'local',
                 'wire': 'openai'},
    'custom': {'label': 'Other OpenAI-compatible endpoint', 'base': '', 'kind': 'custom', 'wire': 'openai'},
}

DEFAULT = {'connections': [], 'judge': 'none', 'judge_model': '', 'judge_url': 'http://127.0.0.1:11434'}


def _file() -> Path:
    from .paths import data_dir
    return data_dir() / 'ai.json'


def load_ai() -> dict:
    try:
        found = json.loads(_file().read_text(encoding='utf8'))
        if not isinstance(found, dict):
            found = {}
    except (OSError, ValueError):
        found = {}
    out = dict(DEFAULT)
    out.update({k: v for k, v in found.items() if k in DEFAULT})
    out['connections'] = [c for c in out.get('connections') or [] if isinstance(c, dict) and
                          c.get('provider') in PROVIDERS and c.get('id')]
    return out


def save_ai(conf: dict) -> dict:
    from .store import _atomic
    clean = load_ai()
    clean.update({k: conf[k] for k in DEFAULT if k in conf})
    for c in clean['connections']:
        for secret in ('api_key', 'key', 'token', 'password'):
            c.pop(secret, None)                       # never on disk
    _atomic(_file(), clean)
    return load_ai()


def secret_name(connection: dict) -> str:
    return f"{connection['provider']}#{connection['id']}"


def add_connection(provider: str, label: str = '', model: str = '', base: str = '', api_key: str = '') -> dict:
    if provider not in PROVIDERS:
        raise ValueError('Unknown provider')
    base = (base or PROVIDERS[provider]['base']).strip()
    if not base:
        raise ValueError('This provider needs an endpoint address')
    from .agents.providers import endpoint
    endpoint('openai' if provider not in ('ollama',) else 'ollama', base)        # validates the URL
    conn = {'id': uuid.uuid4().hex[:8], 'provider': provider, 'label': (label or PROVIDERS[provider]['label'])[:60],
            'model': _model_id(provider, model), 'base': base, 'models': [], 'enabled': []}
    conf = load_ai()
    conf['connections'].append(conn)
    save_ai(conf)
    if api_key:
        from .agents.security import CredentialStore
        CredentialStore().put(secret_name(conn), api_key.strip())
    return conn


def update_connection(conn_id: str, **fields) -> dict:
    conf = load_ai()
    for c in conf['connections']:
        if c['id'] == conn_id:
            for key in ('label', 'model', 'base', 'models'):
                if key in fields:
                    c[key] = fields[key]
            if 'model' in fields:
                c['model'] = _model_id(c['provider'], str(fields['model']))
            if 'enabled' in fields:                       # 0.22: the other models of this account to offer
                seen, extra = {c.get('model', '')}, []
                for name in fields['enabled'] or []:
                    name = _model_id(c['provider'], str(name))
                    if name and name not in seen and MODEL_ID.fullmatch(name):
                        seen.add(name)
                        extra.append(name)
                c['enabled'] = extra[:40]
            save_ai(conf)
            return c
    raise KeyError(conn_id)


MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/@\-]{0,119}')


def _model_id(provider: str, model: str) -> str:
    """A model id as the provider's address needs it (Gemini's list shows ``models/<id>``: the id alone is kept)."""
    model = str(model or '').strip()
    if wire(provider) == 'gemini' and model.startswith('models/'):
        model = model[len('models/'):]
    return model


def remove_connection(conn_id: str):
    conf = load_ai()
    gone = [c for c in conf['connections'] if c['id'] == conn_id]
    conf['connections'] = [c for c in conf['connections'] if c['id'] != conn_id]
    save_ai(conf)
    from .agents.security import CredentialStore
    for c in gone:
        CredentialStore().clear(secret_name(c))


def api_key(connection: dict) -> str:
    from .agents.security import CredentialStore
    store = CredentialStore()
    return store.get(secret_name(connection)) or (store.get(connection['provider'])
                                                   if PROVIDERS.get(connection['provider'], {}).get('kind') == 'api'
                                                   else '')


def wire(provider: str) -> str:
    return PROVIDERS.get(provider, {}).get('wire', 'openai')


def list_models(connection: dict, timeout: float = 8, key: str | None = None) -> list[str]:
    """Model ids the endpoint reports (GET /models or /api/tags). Raises with a readable message. ``key``: a key
    to use instead of the stored one (an account being added)."""
    from urllib.request import Request, urlopen
    from .agents.providers import endpoint
    provider = connection['provider']
    w = wire(provider)
    base = endpoint('ollama' if w == 'ollama' else 'openai', connection.get('base') or PROVIDERS[provider]['base'])
    key = api_key(connection) if key is None else key
    if w == 'ollama':
        url, headers = base + '/api/tags', {}
    elif w == 'anthropic':
        url, headers = base + '/models', {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    elif w == 'gemini':
        url, headers = base + '/models', {'x-goog-api-key': key}
    else:
        url, headers = base + '/models', ({'Authorization': 'Bearer ' + key} if key else {})
    with urlopen(Request(url, headers=headers), timeout=timeout) as r:
        data = json.load(r)
    if w == 'ollama':
        names = [m.get('name', '') for m in data.get('models', [])]
    elif w == 'gemini':
        # 0.22: only the models that answer in a chat (the list also holds embedding and picture models)
        names = [re.sub(r'^models/', '', m.get('name', '')) for m in data.get('models', [])
                 if 'supportedGenerationMethods' not in m or 'generateContent' in m['supportedGenerationMethods']]
    else:
        names = [m.get('id', '') for m in data.get('data', [])]
    return sorted(n for n in names if n)


def discover_models(provider: str, base: str = '', key: str = '', conn_id: str = '', timeout: float = 10) -> list[str]:
    """0.22: the models an account offers — of a saved connection (``conn_id``: its stored key is used) or of one
    being typed in (``provider``, ``base``, ``key``), so the model is chosen from a list instead of typed by heart.
    Raises ``ValueError`` with a readable message."""
    from urllib.error import HTTPError, URLError
    if conn_id:
        conn = next((c for c in load_ai()['connections'] if c['id'] == conn_id), None)
        if conn is None:
            raise KeyError(conn_id)
        probe = dict(conn)
    else:
        if provider not in PROVIDERS:
            raise ValueError('Unknown provider')
        probe = {'id': '', 'provider': provider, 'base': (base or PROVIDERS[provider]['base']).strip()}
        if not probe['base']:
            raise ValueError('This provider needs an endpoint address')
    try:
        return list_models(probe, timeout, None if conn_id else key.strip())
    except HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise ValueError('The provider refused the key (HTTP %d): check the key and its access.' % exc.code) from None
        raise ValueError('The provider answered HTTP %d: its list of models is not available.' % exc.code) from None
    except (URLError, OSError, ValueError) as exc:
        raise ValueError('The list of models could not be read: ' + str(getattr(exc, 'reason', exc))[:200]) from None
