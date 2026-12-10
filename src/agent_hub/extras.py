"""Optional Python parts that Mona can add by itself (0.14), for example what the Daily Paper needs for its PDF.

They are installed with pip into a folder of Mona's own (``~/.local/share/agent-hub-extras/py3.X``), which Python
then finds. That works where the running installation cannot be written to (the Docker image belongs to root; the
engine runs as its own user) and it survives updates and new containers (the folder is on the data volume).
Only the fixed package sets below can be installed this way — nothing typed in."""
from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

SETS = {
    'newspaper': ['weasyprint>=60', 'pymupdf>=1.23', 'pypdf>=4', 'pillow>=10'],
    'notes': ['pypdf>=4', 'pillow>=10'],                      # 0.15: the PDF and picture tools of Notes
}
MODULES = {'weasyprint': 'weasyprint', 'pymupdf': 'fitz', 'pypdf': 'pypdf', 'pillow': 'PIL'}


def folder() -> Path:
    return Path.home() / '.local' / 'share' / 'agent-hub-extras' / f'py{sys.version_info[0]}.{sys.version_info[1]}'


def activate() -> None:
    """Make the added parts importable (after the installation's own packages, which win)."""
    f = folder()
    if f.is_dir() and str(f) not in sys.path:
        sys.path.append(str(f))
        importlib.invalidate_caches()


def missing(name: str = 'newspaper') -> list[str]:
    out = []
    for spec in SETS[name]:
        pkg = spec.split('>')[0].split('=')[0].split('<')[0]
        try:
            importlib.import_module(MODULES.get(pkg, pkg))
        except ImportError:
            out.append(spec)
        except Exception:
            pass                       # installed, but a system library is missing: pip cannot fix that
    return out


def install(name: str = 'newspaper', run=subprocess.run) -> dict:
    """pip install the set (only what is missing) into Mona's extras folder. {'ok', 'installed', 'log'}"""
    want = missing(name)
    if not want:
        return {'ok': True, 'installed': [], 'log': 'Nothing was missing.'}
    f = folder()
    f.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--upgrade',
           '--target', str(f), *want]
    try:
        done = run(cmd, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return {'ok': False, 'installed': [], 'log': str(exc)[-800:]}
    activate()
    log = ((done.stdout or '') + (done.stderr or '')).strip()[-1500:]
    return {'ok': done.returncode == 0, 'installed': want if done.returncode == 0 else [], 'log': log}
