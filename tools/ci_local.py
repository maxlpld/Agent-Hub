"""Run this repository's CI on this computer (GitHub Actions minutes are not used for private repositories).

    python tools/ci_local.py            # same steps as .github/workflows/ci.yml, in a private virtual environment

Steps: install the package with its test extra (``pip install -e ".[test]" numpy``) in
``~/.cache/agent-hub-ci/venv``, then ``pytest -q -rfE`` with ``QT_QPA_PLATFORM=offscreen``. The tests run with a
temporary HOME and XDG folders, like a fresh CI runner, so they never touch your own data. Exit code 0 = green.
``tools/install_hooks.py`` makes ``git push`` run this first and refuse to push when it is red.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = Path.home() / '.cache' / 'agent-hub-ci' / 'venv'


def python() -> Path:
    return VENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def step(title: str, cmd: list, **kw) -> None:
    print(f'\n== {title}', flush=True)
    result = subprocess.run([str(c) for c in cmd], cwd=ROOT, **kw)
    if result.returncode != 0:
        print(f'\nCI RED: "{title}" failed (exit {result.returncode})', flush=True)
        sys.exit(result.returncode)


def main() -> int:
    if not python().exists():
        print(f'Creating the CI environment in {VENV} …', flush=True)
        venv.EnvBuilder(with_pip=True).create(VENV)
    step('Install', [python(), '-m', 'pip', 'install', '-q', '-e', '.[test]', 'numpy'])
    with tempfile.TemporaryDirectory(prefix='agent-hub-ci-') as home:
        env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'HOME': home, 'USERPROFILE': home,
               'XDG_CONFIG_HOME': f'{home}/config', 'XDG_DATA_HOME': f'{home}/data',
               'XDG_CACHE_HOME': f'{home}/cache', 'APPDATA': f'{home}/appdata', 'PYTHONDONTWRITEBYTECODE': '1'}
        step('Tests', [python(), '-m', 'pytest', '-q', '-rfE', '-p', 'no:cacheprovider'], env=env)
    print('\nCI GREEN', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
