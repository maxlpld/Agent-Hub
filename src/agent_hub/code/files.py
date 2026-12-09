"""Files inside an opened folder: every path is relative to the folder and checked to stay inside it."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

# Folders shown in the explorer but never walked when the whole folder is scanned (search, review, snapshots)
HEAVY_DIRS = {'.git', 'node_modules', '__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache', '.tox',
              '.venv', 'venv', 'env', '.eggs', 'build', 'dist', '.next', 'target', '.gradle', '.idea', '.cache',
              'site-packages', '.ipynb_checkpoints', '.worktrees'}
MAX_EDIT = 5_000_000          # larger files open read-only in the editor (or not at all when binary)
MAX_LIST = 5000               # entries shown for one folder


def inside(folder, rel: str = '') -> Path:
    """The absolute path of ``rel`` inside ``folder``; refuses anything that leaves the folder."""
    base = Path(folder).expanduser().resolve()
    rel = str(rel or '').replace('\\', '/').strip()
    if rel.startswith('/') or (len(rel) > 1 and rel[1] == ':'):
        raise PermissionError('give a path inside the opened folder')
    target = (base / rel).resolve() if rel else base
    if target != base and base not in target.parents:
        raise PermissionError('that path is outside the opened folder')
    return target


def rel_of(folder, path) -> str:
    return Path(path).resolve().relative_to(Path(folder).resolve()).as_posix()


def is_venv(path: Path) -> bool:
    return (path / 'pyvenv.cfg').is_file()


def list_dir(folder, rel: str = '') -> dict:
    target = inside(folder, rel)
    if not target.is_dir():
        raise FileNotFoundError('no such folder')
    entries = []
    try:
        items = list(os.scandir(target))
    except OSError as exc:
        raise PermissionError(f'cannot read this folder: {exc.strerror or exc}')
    for e in items[:MAX_LIST]:
        try:
            is_dir = e.is_dir()
            st = e.stat()
        except OSError:
            continue
        path = (Path(rel) / e.name).as_posix() if rel else e.name
        item = {'name': e.name, 'path': path, 'dir': is_dir, 'size': 0 if is_dir else st.st_size,
                'mtime': round(st.st_mtime, 3)}
        if is_dir and (e.name in HEAVY_DIRS or is_venv(Path(e.path))):
            item['heavy'] = True
        if is_dir and is_venv(Path(e.path)):
            item['venv'] = True
        entries.append(item)
    entries.sort(key=lambda x: (not x['dir'], x['name'].lower()))
    return {'path': rel or '', 'entries': entries, 'truncated': len(items) > MAX_LIST}


def looks_binary(data: bytes) -> bool:
    if b'\0' in data[:8192]:
        return True
    try:
        data[:65536].decode('utf8')
        return False
    except UnicodeDecodeError as exc:
        return exc.start < len(data[:65536]) - 4      # a cut multi-byte character at the end is fine


def read(folder, rel: str) -> dict:
    p = inside(folder, rel)
    if not p.is_file():
        raise FileNotFoundError('no such file')
    st = p.stat()
    out = {'path': rel_of(folder, p), 'name': p.name, 'size': st.st_size, 'mtime': round(st.st_mtime, 6)}
    if st.st_size > MAX_EDIT:
        return dict(out, binary=looks_binary(p.read_bytes()[:65536]), too_large=True, content='')
    data = p.read_bytes()
    if looks_binary(data):
        return dict(out, binary=True, content='')
    try:
        text, encoding = data.decode('utf8'), 'utf-8'
    except UnicodeDecodeError:
        text, encoding = data.decode('latin-1'), 'latin-1'
    if text.startswith('﻿'):
        text, encoding = text[1:], 'utf-8-sig'
    eol = '\r\n' if '\r\n' in text else '\n'
    return dict(out, binary=False, content=text.replace('\r\n', '\n'), encoding=encoding, eol=eol)


def write_text(p: Path, content: str, eol: str = '\n', encoding: str = 'utf-8'):
    text = str(content).replace('\r\n', '\n')
    if eol == '\r\n':
        text = text.replace('\n', '\r\n')
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name('.' + p.name + '.mona-tmp')
    tmp.write_bytes(text.encode(encoding if encoding in ('utf-8', 'utf-8-sig', 'latin-1') else 'utf-8',
                                errors='replace'))
    try:
        shutil.copymode(p, tmp)
    except OSError:
        pass
    for attempt in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if os.name != 'nt' or attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02 * (attempt + 1))


def write(folder, rel: str, content: str, base_mtime: float | None = None, force: bool = False) -> dict:
    p = inside(folder, rel)
    eol, encoding = '\n', 'utf-8'
    if p.is_file():
        if base_mtime is not None and not force and abs(p.stat().st_mtime - float(base_mtime)) > 0.0005:
            raise RuntimeError('changed on disk since you opened it')
        current = read(folder, rel)
        if current.get('binary'):
            raise ValueError('a binary file cannot be saved from the editor')
        eol, encoding = current.get('eol', '\n'), current.get('encoding', 'utf-8')
    elif p.exists():
        raise FileExistsError('a folder has this name')
    write_text(p, content, eol, encoding)
    st = p.stat()
    return {'path': rel_of(folder, p), 'size': st.st_size, 'mtime': round(st.st_mtime, 6)}


def create(folder, rel: str, is_dir: bool = False) -> dict:
    p = inside(folder, rel)
    if p.exists():
        raise FileExistsError(f'{p.name} already exists')
    if is_dir:
        p.mkdir(parents=True)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'')
    return {'path': rel_of(folder, p), 'dir': is_dir}


def rename(folder, rel: str, new_rel: str) -> dict:
    src, dst = inside(folder, rel), inside(folder, new_rel)
    if src == Path(folder).resolve():
        raise PermissionError('the opened folder itself cannot be renamed here')
    if not src.exists():
        raise FileNotFoundError('no such file')
    if dst.exists():
        raise FileExistsError(f'{dst.name} already exists')
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)
    return {'path': rel_of(folder, dst)}


def delete(folder, rel: str) -> dict:
    p = inside(folder, rel)
    if p == Path(folder).resolve():
        raise PermissionError('the opened folder itself cannot be deleted here')
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()
    else:
        raise FileNotFoundError('no such file')
    return {'removed': rel}


def walk(folder, limit: int = 20000, max_seconds: float = 2.0):
    """Every file under ``folder`` (relative POSIX paths, os.stat results), skipping the heavy folders."""
    base = Path(folder).resolve()
    start = time.monotonic()
    count = 0
    stack = [base]
    while stack:
        d = stack.pop()
        try:
            items = list(os.scandir(d))
        except OSError:
            continue
        for e in items:
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in HEAVY_DIRS and not is_venv(Path(e.path)):
                        stack.append(Path(e.path))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                st = e.stat()
            except OSError:
                continue
            yield Path(e.path).relative_to(base).as_posix(), st
            count += 1
            if count >= limit or time.monotonic() - start > max_seconds:
                return


def search(folder, text: str, limit: int = 200) -> list[dict]:
    """Lines containing ``text`` (case-insensitive) in the text files of the folder; file names too."""
    needle = str(text or '').lower()
    if not needle:
        return []
    hits = []
    for rel, st in walk(folder, max_seconds=4.0):
        if needle in rel.lower():
            hits.append({'path': rel, 'line': 0, 'text': ''})
        if st.st_size > 1_000_000:
            continue
        try:
            data = (Path(folder) / rel).read_bytes()
        except OSError:
            continue
        if looks_binary(data):
            continue
        for n, line in enumerate(data.decode('utf8', 'replace').splitlines(), 1):
            if needle in line.lower():
                hits.append({'path': rel, 'line': n, 'text': line.strip()[:200]})
                if len(hits) >= limit:
                    return hits
    return hits
