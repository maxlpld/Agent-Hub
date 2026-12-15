"""Reproducible build of the Agent Hub wheel + a tree hash for hosts that vendor the package.

    python tools/build_dist.py            # → dist/agent_hub-<v>-py3-none-any.whl, dist/agent_hub.pin.json

``agent_hub.pin.json`` records the version, the git commit, the wheel's SHA-256 and the SHA-256 of the package
tree (``tree_sha256``): SPM-Studio-Private vendors ``src/agent_hub`` and refuses to build its extension when
the vendored files do not match the pin.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'src' / 'agent_hub'
SKIP = ('__pycache__', '.pyc')
BUILT = ('web/dist', 'resources/fonts')   # built at release time (web/src, tools/fetch_fonts.py): not vendored


def tree_sha256(folder: Path) -> str:
    """Hash of every file's relative path and bytes, in sorted order (independent of timestamps)."""
    h = hashlib.sha256()
    for p in sorted(folder.rglob('*')):
        if p.is_dir() or any(s in str(p) for s in SKIP):
            continue
        rel = p.relative_to(folder).as_posix()
        if rel.startswith(BUILT):
            continue
        data = p.read_bytes()
        if p.suffix in ('.py', '.ts', '.svg', '.json', '.md', '.txt', '.js', '.css', '.html', '.webmanifest', '.toml',
                        '.yml', '.desktop', '.sh'):
            data = data.replace(b'\r\n', b'\n')         # same hash for a Windows (CRLF) checkout
        h.update(rel.encode() + b'\0' + data + b'\0')
    return h.hexdigest()


def main() -> int:
    sys.path.insert(0, str(ROOT / 'src'))
    from agent_hub import __version__
    from agent_hub.host import CONTRACT
    # 0.23.2: the document fonts that come with Mona are part of every wheel
    if os.environ.get('MONA_NO_FONTS') != '1' and subprocess.run([sys.executable, str(ROOT / 'tools' / 'fetch_fonts.py')]).returncode:
        print('the document fonts could not be built (tools/fetch_fonts.py); MONA_NO_FONTS=1 builds without them')
        return 1
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    for old in dist.glob('agent_hub-*.whl'):
        old.unlink()
    env = {**os.environ, 'SOURCE_DATE_EPOCH': '1767225600'}          # fixed timestamps → same bytes
    subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-q', '-w', str(dist),
                    str(ROOT)], check=True, env=env)
    wheel = next(dist.glob('agent_hub-*.whl'))
    try:
        commit = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True,
                                check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ''
    pin = {'package': 'agent-hub', 'version': __version__, 'contract': list(CONTRACT), 'commit': commit,
           'wheel': wheel.name, 'wheel_sha256': hashlib.sha256(wheel.read_bytes()).hexdigest(),
           'tree_sha256': tree_sha256(PKG)}
    (dist / 'agent_hub.pin.json').write_text(json.dumps(pin, indent=1) + '\n', encoding='utf8')
    for name in ('install.sh', 'install-desktop.sh', 'docker-compose.yml'):                 # server files, version filled in
        text = (ROOT / 'packaging' / name).read_text(encoding='utf8').replace('@VERSION@', __version__)
        (dist / name).write_text(text, encoding='utf8')
    (dist / 'install.sh').chmod(0o755)
    (dist / 'install-desktop.sh').chmod(0o755)
    assets = sorted(p for p in dist.iterdir() if p.is_file() and p.name != 'SHA256SUMS.txt')
    (dist / 'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n'
                                                 for p in assets), encoding='utf8')
    print(json.dumps(pin, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
