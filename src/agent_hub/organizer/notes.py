"""Notes (0.11): as many notes as you like, each with a title, its text (Markdown), an optional project, tags and a
pin, kept in ``notes.json`` of the organizer folder (Qt-free). Every device edits the same notes on the engine; a
save carries the version the editor started from, so a change made meanwhile elsewhere is never overwritten.

The to-do list's single Notes page (before 0.11) stays as it was; the first time the notes are opened its text
becomes a note of its own ("Notes"), so nothing is lost and nothing is shown twice.

0.15: a note is Markdown (``kind`` "md", the default), plain text ("txt") or a file ("file": a PDF, an image or any
other file, kept by :class:`~.notefiles.NoteFiles`, with its highlights and the place where reading stopped, so the
reading goes on from another device). Highlights and the reading position have their own calls: they never
conflict with an edit of the note.
"""
from __future__ import annotations

import hashlib
import re
import threading

from .base import atomic_write, new_id, now_iso, read_json

MAX_NOTES = 5000
MAX_BODY = 1_000_000
MAX_HIGHLIGHTS = 3000
COLORS = ('yellow', 'green', 'blue', 'pink', 'orange', 'purple')


def version(note: dict) -> str:
    text = '\x1f'.join(str(note.get(k, '')) for k in ('title', 'body', 'project', 'tags', 'pinned', 'archived', 'color'))
    return hashlib.sha256(text.encode('utf8')).hexdigest()[:16]


class Conflict(Exception):
    def __init__(self, note: dict):
        super().__init__('the note changed on another device')
        self.note = note


def title_of(body: str) -> str:
    for line in str(body or '').splitlines():
        line = re.sub(r'^[#>\-*\s]+', '', line).strip()
        if line:
            return line[:80]
    return 'Untitled'


class NoteStore:
    def __init__(self, root, legacy_text=None):
        self.path = root / 'notes.json'
        self._lock = threading.RLock()
        self._legacy = legacy_text          # callable → the to-do list's single Notes page (migrated once)
        from .notefiles import NoteFiles
        self.files = NoteFiles(root)
        from .signatures import SignatureStore
        self.signatures = SignatureStore(root)            # 0.16: signatures for PDFs, shared by every device

    def _load(self) -> dict:
        data = read_json(self.path, {})
        if not isinstance(data, dict) or not isinstance(data.get('notes'), list):
            data = {'schema': 1, 'notes': []}
        if not data.get('migrated') and self._legacy is not None:
            try:
                text = str(self._legacy() or '')
            except Exception:
                text = ''
            if text.strip():
                stamp = now_iso()
                data['notes'].insert(0, {'id': new_id('n'), 'title': 'Notes', 'body': text, 'project': '', 'tags': [],
                                         'pinned': True, 'archived': False, 'color': '', 'created': stamp,
                                         'updated': stamp, 'from': 'to-do notes'})
            data['migrated'] = True
            atomic_write(self.path, data)
        return data

    def _save(self, data: dict):
        atomic_write(self.path, data)

    @staticmethod
    def _public(note: dict, body: bool = True) -> dict:
        out = {k: v for k, v in note.items() if body or k not in ('body', 'highlights')}
        out['version'] = version(note)
        out.setdefault('kind', 'md')
        if not body:
            out['preview'] = re.sub(r'\s+', ' ', str(note.get('body', '')))[:160]
            if note.get('kind') == 'file' and not out['preview']:
                f = note.get('file') or {}
                out['preview'] = f"{f.get('name', 'file')} · {human(f.get('size', 0))}"
            out['highlight_count'] = len(note.get('highlights') or [])
        return out

    def list(self, project: str | None = None, query: str = '', archived: bool = False, tag: str = '',
             links: dict | None = None) -> list[dict]:
        words = [w for w in str(query or '').lower().split() if w]
        with self._lock:
            notes = self._load()['notes']
        out = []
        for n in notes:
            if bool(n.get('archived')) != bool(archived):
                continue
            if project is not None and (n.get('project') or '') != project:
                continue
            if tag and tag not in (n.get('tags') or []):
                continue
            if links and any((n.get(k) or '') != v for k, v in links.items()):     # the note of a task or event
                continue
            hay = ' '.join([n.get('title', ''), n.get('body', ''), ' '.join(n.get('tags') or []),
                            (n.get('file') or {}).get('name', ''),
                            ' '.join(h.get('text', '') + ' ' + h.get('note', '') for h in n.get('highlights') or [])]).lower()
            if words and not all(w in hay for w in words) and n.get('kind') == 'file':
                try:
                    hay += ' ' + self.files.text(n['id']).lower()      # the text inside the PDF or document
                except (KeyError, OSError):
                    pass
            if words and not all(w in hay for w in words):
                continue
            out.append(self._public(n, body=False))
        out.sort(key=lambda n: str(n.get('updated', '')), reverse=True)        # newest first …
        out.sort(key=lambda n: not n.get('pinned'))                              # … pinned on top (stable)
        return out

    def get(self, note_id: str) -> dict:
        with self._lock:
            for n in self._load()['notes']:
                if n['id'] == note_id:
                    return self._public(n)
        raise KeyError('no such note')

    @staticmethod
    def _clean(fields: dict) -> dict:
        out = {}
        if 'title' in fields:
            out['title'] = str(fields['title'] or '').replace('\n', ' ').strip()[:200]
        if 'body' in fields:
            out['body'] = str(fields['body'] or '')[:MAX_BODY]
        if 'project' in fields:
            out['project'] = str(fields['project'] or '')[:80]
        if 'tags' in fields:
            tags = fields['tags']
            if isinstance(tags, str):
                tags = re.split(r'[,\s]+', tags)
            out['tags'] = sorted({str(t).strip().lstrip('#').lower()[:40] for t in tags or [] if str(t).strip()})[:20]
        for flag in ('pinned', 'archived'):
            if flag in fields:
                out[flag] = bool(fields[flag])
        if 'color' in fields:
            out['color'] = str(fields['color'] or '') if str(fields['color'] or '') in ('', 'grey', 'warm', 'cool', 'green') else ''
        for link in ('task', 'event', 'chat'):
            if link in fields:
                out[link] = str(fields[link] or '')[:80]
        if 'kind' in fields and fields['kind'] in ('md', 'txt'):
            out['kind'] = fields['kind']
        return out

    def create(self, fields: dict) -> dict:
        clean = self._clean(fields)
        stamp = now_iso()
        note = {'id': new_id('n'), 'title': '', 'body': '', 'project': '', 'tags': [], 'pinned': False,
                'archived': False, 'color': '', 'created': stamp, 'updated': stamp, **clean}
        if not note['title']:
            note['title'] = title_of(note['body']) if note['body'].strip() else 'Untitled'
        with self._lock:
            data = self._load()
            if len(data['notes']) >= MAX_NOTES:
                raise ValueError('too many notes')
            data['notes'].append(note)
            self._save(data)
        return self._public(note)

    def update(self, note_id: str, fields: dict, base: str | None = None) -> dict:
        """Change a note. With ``base`` (the version the editor started from), a change made meanwhile on another
        device raises :class:`Conflict` with the note as it is now."""
        clean = self._clean(fields)
        with self._lock:
            data = self._load()
            for n in data['notes']:
                if n['id'] != note_id:
                    continue
                if base is not None and str(base) != version(n) and any(n.get(k) != v for k, v in clean.items()):
                    raise Conflict(self._public(n))
                n.update(clean)
                n['updated'] = now_iso()
                self._save(data)
                return self._public(n)
        raise KeyError('no such note')

    def delete(self, note_id: str) -> bool:
        with self._lock:
            data = self._load()
            before = len(data['notes'])
            data['notes'] = [n for n in data['notes'] if n['id'] != note_id]
            self._save(data)
            gone = len(data['notes']) < before
        if gone:
            try:
                self.files.remove(note_id)
            except KeyError:
                pass
        return gone

    def tags(self) -> list[str]:
        with self._lock:
            return sorted({t for n in self._load()['notes'] for t in n.get('tags') or []})

    # ---------------------------------------------------------------- 0.15: files, highlights, reading position
    def _edit(self, note_id: str, fn, touch: bool = True) -> dict:
        with self._lock:
            data = self._load()
            for n in data['notes']:
                if n['id'] == note_id:
                    result = fn(n)
                    if touch:
                        n['updated'] = now_iso()
                    self._save(data)
                    return result if result is not None else self._public(n)
        raise KeyError('no such note')

    def raw(self, note_id: str) -> dict:
        with self._lock:
            for n in self._load()['notes']:
                if n['id'] == note_id:
                    return dict(n)
        raise KeyError('no such note')

    def add_file(self, name: str, data: bytes, fields: dict | None = None) -> dict:
        """A new note holding a file (a PDF, an image, anything)."""
        from .notefiles import clean_name
        fields = dict(fields or {})
        fields.setdefault('title', re.sub(r'\.[A-Za-z0-9]{1,5}$', '', clean_name(name)) or 'File')
        note = self.create({k: v for k, v in fields.items() if k != 'kind'})
        try:
            meta = self.files.put(note['id'], name, data)
        except Exception:
            self.delete(note['id'])
            raise

        def attach(n):
            n.update(kind='file', file=meta, highlights=[], position={})
        return self._edit(note['id'], attach)

    def replace_file(self, note_id: str, data: bytes, name: str | None = None, keep_highlights: bool = True) -> dict:
        """A changed file (rotated, compressed, pages removed …): the earlier version stays for Undo."""
        current = self.raw(note_id)
        if current.get('kind') != 'file':
            raise ValueError('this note has no file')
        old = current.get('file') or {}
        meta = self.files.replace(note_id, name or old.get('name', 'file'), data, int(old.get('rev', 1)) + 1)

        def change(n):
            n['file'] = meta
            if not keep_highlights:
                n['highlights'] = []
        out = self._edit(note_id, change)
        out['versions'] = self.files.versions(note_id)
        return out

    def undo_file(self, note_id: str) -> dict:
        current = self.raw(note_id)
        meta = self.files.undo(note_id, int((current.get('file') or {}).get('rev', 1)) + 1)
        out = self._edit(note_id, lambda n: n.__setitem__('file', meta))
        out['versions'] = self.files.versions(note_id)
        return out

    def highlights(self, note_id: str, add: dict | None = None, remove: str | None = None,
                   change: dict | None = None) -> list[dict]:
        """Add, change (colour, comment) or remove one highlight; returns them all. Merged on the engine, so two
        devices highlighting at the same time both keep theirs."""
        def edit(n):
            items = list(n.get('highlights') or [])
            if add:
                if len(items) >= MAX_HIGHLIGHTS:
                    raise ValueError('too many highlights in this note')
                items.append(clean_highlight(add))
            if remove:
                items = [h for h in items if h.get('id') != remove]
            if change and change.get('id'):
                for h in items:
                    if h.get('id') == change['id']:
                        if 'color' in change:
                            h['color'] = change['color'] if change['color'] in COLORS else 'yellow'
                        if 'note' in change:
                            h['note'] = str(change['note'] or '')[:4000]
            n['highlights'] = items
            return items
        return self._edit(note_id, edit, touch=False)

    def set_position(self, note_id: str, position: dict) -> dict:
        """Where reading stopped (page, zoom, scroll): the next device opens the file there."""
        pos = {}
        for key, cast, lo, hi in (('page', int, 1, 100000), ('zoom', float, 0.1, 8.0), ('top', float, 0.0, 1.0)):
            if key in (position or {}):
                try:
                    pos[key] = min(hi, max(lo, cast(position[key])))
                except (TypeError, ValueError):
                    pass
        pos['at'] = now_iso()

        def edit(n):
            n['position'] = pos
            return pos
        return self._edit(note_id, edit, touch=False)


def clean_highlight(h: dict) -> dict:
    rects = []
    for r in (h.get('rects') or [])[:200]:
        try:
            rects.append([round(float(v), 2) for v in list(r)[:4]])
        except (TypeError, ValueError):
            continue
    if not rects and 'page' in h and not h.get('text'):
        raise ValueError('a highlight needs its place')
    return {'id': str(h.get('id') or new_id('h'))[:40], 'page': max(1, int(h.get('page') or 1)), 'rects': rects,
            'text': str(h.get('text') or '')[:4000], 'note': str(h.get('note') or '')[:4000],
            'color': h.get('color') if h.get('color') in COLORS else 'yellow', 'created': now_iso()}


def human(n) -> str:
    n = float(n or 0)
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
        n /= 1024
