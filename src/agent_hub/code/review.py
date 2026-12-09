"""What an agent changed in an opened folder, hunk by hunk, until you accept or reject it.

The *baseline* is the folder as you last approved it. It is taken when an agent starts a turn in the folder
(files with changes still waiting keep their older baseline) and updated when you save a file yourself, accept a
hunk or reject one. A change is any text file whose content differs from its baseline; a hunk is one block of
changed lines. Accepting a hunk moves it into the baseline; rejecting it puts the old lines back in the file.

Only text files up to 1 MB are followed (binary files show in the chat's file cards instead)."""
from __future__ import annotations

import difflib
import hashlib
import json
import threading
from pathlib import Path

from . import files as cfiles

MAX_FILE = 1_000_000
MAX_TOTAL = 40_000_000
MAX_FILES = 6000


def _key(folder) -> str:
    return hashlib.sha1(str(Path(folder).resolve()).encode('utf8')).hexdigest()[:16]


def _read_text(p: Path) -> str | None:
    try:
        data = p.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_FILE or cfiles.looks_binary(data):
        return None
    return data.decode('utf8', 'replace').replace('\r\n', '\n')


def snapshot(folder) -> dict[str, str]:
    out, total = {}, 0
    for rel, st in cfiles.walk(folder, limit=MAX_FILES, max_seconds=6.0):
        if st.st_size > MAX_FILE or total + st.st_size > MAX_TOTAL:
            continue
        text = _read_text(Path(folder) / rel)
        if text is not None:
            out[rel] = text
            total += len(text)
    return out


def hunks(old: str | None, new: str | None) -> list[dict]:
    a = (old or '').split('\n') if old is not None else []
    b = (new or '').split('\n') if new is not None else []
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        digest = hashlib.sha1(('\n'.join(a[i1:i2]) + '\0' + '\n'.join(b[j1:j2])).encode('utf8')).hexdigest()[:10]
        out.append({'id': f'{i1}-{i2}-{j1}-{j2}-{digest}', 'old_start': i1, 'old_lines': a[i1:i2],
                    'new_start': j1, 'new_lines': b[j1:j2]})
    return out


class Review:
    """The baselines of every opened folder (kept on disk, so a restart keeps what waits for review)."""

    def __init__(self, root: Path):
        self.dir = Path(root) / 'code' / 'review'
        self._lock = threading.RLock()
        self._cache: dict[str, dict] = {}

    # ---- storage
    def _path(self, folder) -> Path:
        return self.dir / (_key(folder) + '.json')

    def _load(self, folder) -> dict | None:
        k = _key(folder)
        if k in self._cache:
            return self._cache[k]
        try:
            data = json.loads(self._path(folder).read_text(encoding='utf8'))
            base = data.get('baseline') if isinstance(data, dict) else None
        except (OSError, ValueError):
            base = None
        self._cache[k] = {'folder': str(Path(folder).resolve()), 'baseline': base} if isinstance(base, dict) else None
        return self._cache[k]

    def _save(self, folder, entry: dict | None):
        self._cache[_key(folder)] = entry
        p = self._path(folder)
        if entry is None:
            p.unlink(missing_ok=True)
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        from ..agents.security import atomic_json
        atomic_json(p, entry)

    def active(self, folder) -> bool:
        with self._lock:
            return self._load(folder) is not None

    # ---- the baseline
    def begin(self, folder):
        """An agent starts working in the folder: take the baseline (keeping the older one of waiting files)."""
        with self._lock:
            entry = self._load(folder)
            now = snapshot(folder)
            if entry is None:
                self._save(folder, {'folder': str(Path(folder).resolve()), 'baseline': now})
                return
            old = entry['baseline']
            waiting = {c['path'] for c in self._changes(folder, old, now)}
            base = {k: v for k, v in now.items() if k not in waiting}
            for path in waiting:
                if old.get(path) is not None:
                    base[path] = old[path]
                else:
                    base[path] = None           # created by an agent and not accepted yet
            self._save(folder, dict(entry, baseline=base))

    def saved_by_user(self, folder, rel: str, text: str):
        """You saved a file yourself: what you wrote is approved (it never shows as an agent change)."""
        with self._lock:
            entry = self._load(folder)
            if entry is None:
                return
            entry['baseline'][rel] = text.replace('\r\n', '\n')
            self._save(folder, entry)

    def forget_path(self, folder, rel: str, new_rel: str | None = None):
        """You renamed or deleted a file from the explorer: that is approved too."""
        with self._lock:
            entry = self._load(folder)
            if entry is None:
                return
            base = entry['baseline']
            prefix = rel.rstrip('/') + '/'
            for k in [k for k in base if k == rel or k.startswith(prefix)]:
                value = base.pop(k)
                if new_rel is not None:
                    base[new_rel + k[len(rel):]] = value
            self._save(folder, entry)

    # ---- changes
    def _current(self, folder, paths) -> dict[str, str | None]:
        return {p: _read_text(Path(folder) / p) if (Path(folder) / p).is_file() else None for p in paths}

    def _changes(self, folder, base: dict, now: dict | None = None) -> list[dict]:
        if now is None:
            now = snapshot(folder)
            # a followed file that became too large or binary is not "deleted"
            for path in base:
                if path not in now and (Path(folder) / path).is_file() and base[path] is not None:
                    now[path] = base[path]
        out = []
        for path in sorted(set(base) | set(now)):
            old, new = base.get(path), now.get(path)
            if path not in base and new is not None:
                old = None                       # a new file
            if old == new:
                continue
            if old is None and new is None:
                continue
            status = 'added' if old is None else 'deleted' if new is None else 'modified'
            out.append({'path': path, 'status': status, 'hunks': hunks(old, new)})
        return out

    def changes(self, folder) -> list[dict]:
        with self._lock:
            entry = self._load(folder)
            if entry is None:
                return []
            found = self._changes(folder, entry['baseline'])
            for c in found:
                c['added'] = sum(len(h['new_lines']) for h in c['hunks'])
                c['removed'] = sum(len(h['old_lines']) for h in c['hunks'])
            return found

    def file_changes(self, folder, rel: str) -> dict | None:
        with self._lock:
            entry = self._load(folder)
            if entry is None:
                return None
            base = entry['baseline']
            if rel not in base and not (Path(folder) / rel).is_file():
                return None
            old = base.get(rel)
            new = self._current(folder, [rel])[rel]
            if rel not in base:
                old = None
            if old == new:
                return None
            return {'path': rel, 'status': 'added' if old is None else 'deleted' if new is None else 'modified',
                    'old': old, 'hunks': hunks(old, new)}

    # ---- answering
    def _hunk(self, folder, rel: str, hunk_id: str):
        entry = self._load(folder)
        if entry is None:
            raise KeyError('nothing to review in this folder')
        base = entry['baseline']
        old = base.get(rel) if rel in base else None
        new = self._current(folder, [rel])[rel]
        if hunk_id:
            found = next((h for h in hunks(old, new) if h['id'] == hunk_id), None)
            if found is None:
                raise RuntimeError('this change moved meanwhile: look again')
        else:
            found = None
        return entry, old, new, found

    def accept(self, folder, rel: str, hunk_id: str = '') -> dict:
        rel = cfiles.rel_of(folder, cfiles.inside(folder, rel)) if rel else rel
        with self._lock:
            entry, old, new, h = self._hunk(folder, rel, hunk_id)
            base = entry['baseline']
            if h is None:
                if new is None:
                    base.pop(rel, None)
                else:
                    base[rel] = new
            else:
                a = (old or '').split('\n') if old is not None else []
                i1, i2 = h['old_start'], h['old_start'] + len(h['old_lines'])
                merged = a[:i1] + h['new_lines'] + a[i2:]
                base[rel] = '\n'.join(merged)
                if new is None and not merged:
                    base.pop(rel, None)
            self._save(folder, entry)
            return {'path': rel, 'left': self.file_changes(folder, rel)}

    def reject(self, folder, rel: str, hunk_id: str = '') -> dict:
        rel = cfiles.rel_of(folder, cfiles.inside(folder, rel)) if rel else rel
        with self._lock:
            entry, old, new, h = self._hunk(folder, rel, hunk_id)
            p = cfiles.inside(folder, rel)
            eol = '\n'
            if p.is_file():
                try:
                    eol = '\r\n' if b'\r\n' in p.read_bytes()[:65536] else '\n'
                except OSError:
                    pass
            if h is None:                        # the whole file goes back to its baseline
                restored = None if old is None else old
            else:
                b = new.split('\n') if new is not None else []
                j1, j2 = h['new_start'], h['new_start'] + len(h['new_lines'])
                lines = b[:j1] + h['old_lines'] + b[j2:]
                restored = None if (old is None and not lines) else '\n'.join(lines)
            if restored is None:                 # a file the agent created: removed again
                p.unlink(missing_ok=True)
                entry['baseline'].pop(rel, None)
                self._save(folder, entry)
            else:
                cfiles.write_text(p, restored, eol)
            return {'path': rel, 'left': self.file_changes(folder, rel)}

    def accept_all(self, folder) -> int:
        with self._lock:
            n = len(self.changes(folder))
            if self._load(folder) is not None:
                self._save(folder, None)          # everything approved: the next turn takes a new baseline
            return n

    def reject_all(self, folder) -> int:
        with self._lock:
            found = self.changes(folder)
            for c in found:
                self.reject(folder, c['path'])
            return len(found)
