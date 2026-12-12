"""``agent-hub link`` (0.18): how another application on this computer (SPM Studio) reaches the Mona this user has,
without importing Mona (it lives in its own environment). Prints one JSON object:

* ``mode`` — ``server`` (Settings › Mode & server is "My server") or ``local`` (an engine on this computer);
* ``url``, ``token`` — the engine to talk to (``running`` says whether it answers now). In server mode the token is
  this computer's device token for the server (the one the Mona app uses, from the keyring);
* ``data_root``, ``server_file``, ``token_file`` — where a local engine announces itself, so the application can
  notice cheaply when Mona is opened later;
* ``version``, ``contract``.

``--register FILE`` (``-``: stdin) registers the application described in FILE (see apps.Apps.register) with that
engine: through the API when it runs, else, for a local Mona, straight into its data folder (Mona reads it when it
starts). Nothing here opens a window or starts an engine.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from . import __version__

SERVER_TOKEN_PREFIX = 'agent-hub-server:'          # the same keys as shell.server_token (the app, SPM's panel)


def _server_token(url: str) -> str:
    from urllib.parse import urlsplit
    parts = urlsplit(url.strip())
    try:
        from .agents.security import CredentialStore
        return CredentialStore().get(SERVER_TOKEN_PREFIX + f'{parts.scheme}://{parts.netloc}'.lower()) or ''
    except Exception:
        return ''


def _hello(url: str, timeout: float = 4.0) -> dict | None:
    try:
        with urllib.request.urlopen(url.rstrip('/') + '/api/v1/hello', timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf8') or '{}') if resp.status == 200 else None
    except (OSError, ValueError):
        return None


def info() -> dict:
    from .host import CONTRACT
    from . import settings as hub_settings
    from .engine.runner import connect_local, data_root
    root = data_root()
    conf = hub_settings.load(root)
    out = {'version': __version__, 'contract': list(CONTRACT), 'data_root': str(root),
           'server_file': str(root / 'engine' / 'server.json'), 'token_file': str(root / 'engine' / 'local-token')}
    _web, remote = hub_settings.interface_choice(conf)
    if remote:
        hello = _hello(remote)
        out.update(mode='server', url=remote.rstrip('/'), token=_server_token(remote), running=hello is not None,
                   engine_version=(hello or {}).get('version', ''))
        return out
    found = connect_local(root)
    out.update(mode='local', url=(found or {}).get('url', ''), token=(found or {}).get('token', ''),
               running=found is not None, engine_version=(found or {}).get('version', ''))
    return out


def register(data: dict, where: dict) -> dict:
    app = str(data.get('id') or '')
    if where.get('running') and where.get('url') and where.get('token'):
        req = urllib.request.Request(where['url'] + '/api/v1/apps/' + app, method='PUT',
                                     data=json.dumps(data).encode('utf8'),
                                     headers={'Authorization': 'Bearer ' + where['token'],
                                              'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return {'registered': 'engine', 'app': json.loads(resp.read().decode('utf8') or '{}')}
    if where.get('mode') == 'local':
        from .apps import Apps
        return {'registered': 'folder', 'app': Apps(Path(where['data_root'])).register(app, data)}
    return {'registered': '', 'error': 'Mona\'s server cannot be reached now'}


def main(argv) -> int:
    parser = argparse.ArgumentParser(prog='agent-hub link', description='Where linked applications find this Mona')
    parser.add_argument('--register', help='JSON file describing the application ("-" reads stdin)')
    args = parser.parse_args(argv)
    where = info()
    if args.register:
        text = sys.stdin.read() if args.register == '-' else Path(args.register).read_text(encoding='utf8')
        try:
            where['register'] = register(json.loads(text), where)
        except (OSError, ValueError) as exc:
            where['register'] = {'registered': '', 'error': str(exc)}
    print(json.dumps(where))
    return 0
