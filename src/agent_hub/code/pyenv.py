"""The opened folder's Python: its virtual environment (found and used automatically), and its packages."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

VENV_NAMES = ('.venv', 'venv', 'env', '.env')
_SPEC = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._\-\[\],<>=!~*+@:/]*$')
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def venv_python(venv: Path) -> Path:
    return venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def venv_bin(venv: Path) -> Path:
    return venv / ('Scripts' if os.name == 'nt' else 'bin')


def find_venv(folder) -> Path | None:
    """The folder's virtual environment: .venv, venv, env or .env holding a pyvenv.cfg and a python."""
    base = Path(folder)
    for name in VENV_NAMES:
        v = base / name
        if (v / 'pyvenv.cfg').is_file() and venv_python(v).exists():
            return v
    return None


def venv_version(venv: Path) -> str:
    try:
        for line in (venv / 'pyvenv.cfg').read_text(encoding='utf8', errors='replace').splitlines():
            key, _, value = line.partition('=')
            if key.strip() in ('version', 'version_info'):
                return value.strip()
    except OSError:
        pass
    return ''


def base_python(conf: dict | None = None) -> list[str]:
    """The Python used to create a venv (and to run code when the folder has none).

    Settings › Code › Python interpreter first; then this Python when it is a real interpreter (not the packaged
    app); then python3 / python / the Windows launcher on PATH."""
    chosen = str((conf or {}).get('code_python') or '').strip()
    if chosen:
        return [chosen]
    if not getattr(sys, 'frozen', False) and sys.executable and 'python' in Path(sys.executable).name.lower():
        return [sys.executable]
    for name in ('python3', 'python'):
        found = shutil.which(name)
        if found:
            return [found]
    if os.name == 'nt' and shutil.which('py'):
        return ['py', '-3']
    return []


def python_for(folder, conf: dict | None = None) -> list[str]:
    venv = find_venv(folder)
    return [str(venv_python(venv))] if venv else base_python(conf)


def env_for(folder, extra: dict | None = None) -> dict:
    """The environment of a program run in the folder: its venv activated, unbuffered UTF-8 output."""
    env = dict(os.environ)
    for k in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'QT_PLUGIN_PATH', 'QTWEBENGINE_CHROMIUM_FLAGS'):
        env.pop(k, None)
    venv = find_venv(folder)
    if venv:
        env['VIRTUAL_ENV'] = str(venv)
        env['PATH'] = str(venv_bin(venv)) + os.pathsep + env.get('PATH', '')
    env['PYTHONUNBUFFERED'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env.setdefault('TERM', 'dumb')
    env.update(extra or {})
    return env


def info(folder, conf: dict | None = None) -> dict:
    venv = find_venv(folder)
    base = base_python(conf)
    out = {'venv': '', 'python': '', 'version': '', 'base_python': ' '.join(base), 'has_requirements':
           (Path(folder) / 'requirements.txt').is_file(), 'has_pyproject': (Path(folder) / 'pyproject.toml').is_file()}
    if venv:
        out.update(venv=venv.name, python=str(venv_python(venv)), version=venv_version(venv))
    out['has_python'] = out['has_requirements'] or out['has_pyproject'] or has_python_files(folder)
    return out


def has_python_files(folder, depth: int = 2, limit: int = 400) -> bool:
    """0.20.1: is this a folder of Python code (a .py file in it or one or two levels down)? A folder of notes,
    LaTeX or data is not asked for a virtual environment."""
    seen = 0
    todo = [(Path(folder), 0)]
    while todo:
        here, level = todo.pop()
        try:
            entries = list(here.iterdir())
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen > limit:
                return False
            name = entry.name
            if name.startswith('.') or name in ('node_modules', '__pycache__', 'venv', 'env', 'build', 'dist'):
                continue
            if name.endswith('.py') and entry.is_file():
                return True
            if level < depth and entry.is_dir():
                todo.append((entry, level + 1))
    return False


def create_command(folder, conf: dict | None = None, name: str = '.venv') -> list[str]:
    if name not in VENV_NAMES:
        raise ValueError('name the environment .venv, venv or env')
    if find_venv(folder):
        raise FileExistsError('this folder already has a virtual environment')
    base = base_python(conf)
    if not base:
        raise RuntimeError('no Python found: install Python, or choose one in Settings › Code')
    return base + ['-m', 'venv', name]


def check_specs(specs) -> list[str]:
    """Package names for pip install, checked: names and versions only, or ``-r <file>`` and ``-U``."""
    words = specs.split() if isinstance(specs, str) else [str(s) for s in specs or []]
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in ('-U', '--upgrade', '--pre'):
            out.append(w)
        elif w in ('-r', '-e') and i + 1 < len(words):
            target = words[i + 1]
            if target.startswith(('-', '/', '\\', '~')) or Path(target).is_absolute() or Path(target).drive or \
                    '..' in Path(target.replace('\\', '/')).parts:
                raise ValueError(f'{w} needs a path inside the folder')
            out += [w, target]
            i += 1
        elif _SPEC.match(w):
            out.append(w)
        else:
            raise ValueError(f'not a package name: {w}')
        i += 1
    if not any(not w.startswith('-') for w in out):
        raise ValueError('name at least one package')
    return out


def install_command(folder, specs, conf: dict | None = None) -> list[str]:
    py = python_for(folder, conf)
    if not py:
        raise RuntimeError('no Python found: create a virtual environment first')
    return py + ['-m', 'pip', 'install', '--disable-pip-version-check'] + check_specs(specs)


def uninstall_command(folder, name: str, conf: dict | None = None) -> list[str]:
    if not _SPEC.match(str(name or '')):
        raise ValueError('not a package name')
    py = python_for(folder, conf)
    if not py:
        raise RuntimeError('no Python found')
    return py + ['-m', 'pip', 'uninstall', '-y', '--disable-pip-version-check', name]


def packages(folder, conf: dict | None = None) -> dict:
    py = python_for(folder, conf)
    if not py:
        return {'packages': [], 'error': 'No Python found.'}
    try:
        done = subprocess.run(py + ['-m', 'pip', 'list', '--format=json', '--disable-pip-version-check'],
                              cwd=str(folder), env=env_for(folder), capture_output=True, text=True, timeout=60,
                              creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'packages': [], 'error': str(exc)[:300]}
    if done.returncode != 0:
        return {'packages': [], 'error': (done.stderr or done.stdout or 'pip failed').strip()[-400:]}
    try:
        items = json.loads(done.stdout or '[]')
    except ValueError:
        items = []
    return {'packages': [{'name': i.get('name', ''), 'version': i.get('version', '')} for i in items],
            'venv': bool(find_venv(folder))}
