"""The files an agent created or changed during a turn, shown as cards under its reply (0.13).

Two sources: files in the agent's working folder modified since the turn started, and existing files the reply
names by path (inside the folders the agent may use). Sensitive files (keys, wallets, .env) are never listed."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import files as cfiles

MAX_FILES = 12
_QUOTED = re.compile(r'[`"\']([^`"\'\n]{2,260}\.[A-Za-z0-9]{1,8})[`"\']')
_BARE = re.compile(r'(?<![\w/\\.])((?:~|/|[A-Za-z]:[\\/]|\.{1,2}/)?[\w.\-~]+(?:[\\/][\w.\-~]+)*\.[A-Za-z0-9]{1,8})(?![\w/\\])')
SKIP_NAMES = re.compile(r'^(?:\.DS_Store|Thumbs\.db|desktop\.ini|.*\.(?:pyc|pyo|o|obj|class|swp|tmp|lock)|'
                        r'\.?mona-.*|\..*\.mona-tmp)$', re.I)


def _sensitive(path: str) -> bool:
    try:
        from ..files import is_sensitive
        return is_sensitive(path)
    except Exception:
        return False


def _inside(path: Path, roots) -> bool:
    for r in roots:
        try:
            r = Path(r).resolve()
        except OSError:
            continue
        if path == r or r in path.parents:
            return True
    return False


def describe(p: Path, workspace: Path | None = None) -> dict:
    st = p.stat()
    try:
        from ..files import kind_of
        kind = kind_of(p.name)
    except Exception:
        kind = 'binary'
    rel = ''
    if workspace is not None:
        try:
            rel = p.relative_to(workspace).as_posix()
        except ValueError:
            rel = ''
    return {'path': str(p), 'rel': rel, 'name': p.name, 'size': st.st_size, 'kind': kind,
            'mtime': round(st.st_mtime, 3)}


def mentioned(text: str, workspace: Path, roots) -> list[Path]:
    found = []
    text = str(text or '')
    for raw in [m.group(1) for m in _QUOTED.finditer(text)] + [m.group(1) for m in _BARE.finditer(text)]:
        raw = raw.strip().rstrip('.,;:')
        if not raw or '://' in raw or len(raw) < 3:
            continue
        candidate = Path(os.path.expanduser(raw))
        if not candidate.is_absolute():
            candidate = workspace / candidate
        try:
            candidate = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        if candidate.is_file() and _inside(candidate, roots) and candidate not in found:
            found.append(candidate)
        if len(found) >= MAX_FILES:
            break
    return found


def stamps(workspace, limit: int = 30000, max_seconds: float = 1.0) -> dict[str, tuple[float, int]] | None:
    """The modification time and size of every file under ``workspace`` when a turn starts (``None``: too big to
    finish in time; then the turn's start time is used instead)."""
    try:
        ws = Path(workspace).resolve()
    except OSError:
        return None
    if not ws.is_dir():
        return {}
    start = time.monotonic()
    out = {rel: (st.st_mtime, st.st_size) for rel, st in cfiles.walk(ws, limit=limit, max_seconds=max_seconds)}
    if len(out) >= limit or time.monotonic() - start >= max_seconds:
        return None
    return out


def produced(workspace, since: float, text: str = '', roots=(), before: dict | None = None) -> list[dict]:
    """Files created or changed under ``workspace`` during the turn (compared with ``before``, the stamps taken when
    it started; without them, changed since ``since``), plus files the reply names."""
    if not workspace:
        return []
    ws = Path(workspace)
    try:
        ws = ws.resolve()
    except OSError:
        return []
    roots = [ws] + [Path(r) for r in roots or []]
    changed: list[tuple[float, Path]] = []
    if ws.is_dir() and (since or before is not None):
        for rel, st in cfiles.walk(ws, limit=30000, max_seconds=1.5):
            new = (rel not in before or before[rel] != (st.st_mtime, st.st_size)) if before is not None \
                else st.st_mtime >= since
            if new:
                name = rel.rsplit('/', 1)[-1]
                if not SKIP_NAMES.match(name) and not rel.startswith('.mona-build/'):
                    changed.append((st.st_mtime, ws / rel))
    changed.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for p in [p for _, p in changed] + mentioned(text, ws, roots):
        key = str(p)
        if key in seen or _sensitive(key):
            continue
        seen.add(key)
        try:
            out.append(describe(p, ws))
        except OSError:
            continue
        if len(out) >= MAX_FILES:
            break
    return out
