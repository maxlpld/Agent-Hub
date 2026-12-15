"""Notes (0.11): as many notes as you like, each with a title, its text (Markdown), an optional project, tags and a
pin, kept in ``notes.json`` of the organizer folder (Qt-free). Every device edits the same notes on the engine; a
save carries the version the editor started from, so a change made meanwhile elsewhere is never overwritten.

The to-do list's single Notes page (before 0.11) stays as it was; the first time the notes are opened its text
becomes a note of its own ("Notes"), so nothing is lost and nothing is shown twice.

0.15: a note is Markdown (``kind`` "md", the default), plain text ("txt") or a file ("file": a PDF, an image or any
other file, kept by :class:`~.notefiles.NoteFiles`, with its highlights and the place where reading stopped, so the
reading goes on from another device). Highlights and the reading position have their own calls: they never
conflict with an edit of the note.

0.23: pictures inside a note's text. ``add_image`` keeps a picture in ``note-images/<note id>/`` (a photo made
smaller first: at most 2400 px), and the text shows it with ``![caption](picture:<name>)``. A picture the text no
longer shows for a day is deleted when the note is saved, and all of them with the note.
"""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import threading
import time
from pathlib import Path

from .base import atomic_write, new_id, now_iso, read_json

MAX_NOTES = 5000
MAX_BODY = 1_000_000
MAX_HIGHLIGHTS = 3000
COLORS = ('yellow', 'green', 'blue', 'pink', 'orange', 'purple')
IMAGE_SUFFIXES = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')
IMAGE_SIDE = 2400
MAX_IMAGE = 30_000_000
PICTURE_REF = re.compile(r'\(picture:([A-Za-z0-9_.\-]+)\)')
UNUSED_GRACE = 86400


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
                if 'body' in clean:
                    self.prune_images(note_id, n.get('body', ''))      # 0.23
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
            shutil.rmtree(self._image_dir(note_id, create=False), ignore_errors=True)   # 0.23
        return gone

    # ---- 0.23: pictures in a note's text
    def _image_dir(self, note_id: str, create: bool = True) -> Path:
        if not re.fullmatch(r'[A-Za-z0-9_\-]{1,64}', str(note_id)):
            raise KeyError(note_id)
        folder = self.path.parent / 'note-images' / note_id
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        return folder

    def add_image(self, note_id: str, name: str, data: bytes) -> dict:
        """Keep a picture for a note's text; a large photo is made smaller (upright, at most 2400 px, JPEG).
        Returns ``{name, ref}``; ``ref`` is the Markdown that shows it."""
        self.raw(note_id)
        if not data or len(data) > MAX_IMAGE:
            raise ValueError('a picture of at most 30 MB')
        suffix = Path(str(name or '')).suffix.lower()
        if suffix == '.svg':
            from ..documents.assets import sanitise_svg
            data = sanitise_svg(data)
        else:
            try:
                from PIL import Image, ImageOps
                with Image.open(io.BytesIO(data)) as im:
                    im.load()
                    transparent = im.mode in ('RGBA', 'LA', 'P') and suffix in ('.png', '.webp', '.gif')
                    big = max(im.size) > IMAGE_SIDE or len(data) > 2_500_000
                    if big or suffix not in IMAGE_SUFFIXES or im.getexif().get(0x0112, 1) != 1:
                        im = ImageOps.exif_transpose(im)
                        im.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
                        out = io.BytesIO()
                        if transparent:
                            im.save(out, 'PNG', optimize=False)
                            suffix = '.png'
                        else:
                            im.convert('RGB').save(out, 'JPEG', quality=86)
                            suffix = '.jpg'
                        data = out.getvalue()
            except Exception as exc:
                raise ValueError('this is not a picture Mona can read') from exc
        stem = re.sub(r'[^A-Za-z0-9_\-]+', '_', Path(str(name or 'picture')).stem).strip('_')[:40] or 'picture'
        folder = self._image_dir(note_id)
        target = folder / f'{stem}{suffix}'
        n = 2
        while target.exists():
            target = folder / f'{stem}_{n}{suffix}'
            n += 1
        target.write_bytes(data)
        caption = stem.replace('_', ' ')
        return {'name': target.name, 'ref': f'![{caption}](picture:{target.name})', 'size': len(data)}

    def image(self, note_id: str, name: str) -> tuple[bytes, str]:
        if not re.fullmatch(r'[A-Za-z0-9_.\-]{1,80}', str(name)) or name.startswith('.'):
            raise KeyError(name)
        path = self._image_dir(note_id, create=False) / name
        if not path.is_file():
            raise KeyError(name)
        from .notefiles import mime_of
        return path.read_bytes(), mime_of(path.name)

    def prune_images(self, note_id: str, body: str, grace: float = UNUSED_GRACE) -> list[str]:
        """Delete the pictures of a note its text has not shown for ``grace`` seconds (kept a day: Undo)."""
        try:
            folder = self._image_dir(note_id, create=False)
        except KeyError:
            return []
        if not folder.is_dir():
            return []
        used = set(PICTURE_REF.findall(body or ''))
        gone = []
        for path in folder.iterdir():
            if path.name in used or not path.is_file():
                continue
            try:
                if time.time() - path.stat().st_mtime >= grace:
                    path.unlink()
                    gone.append(path.name)
            except OSError:
                continue
        try:
            folder.rmdir()                                     # only when empty
        except OSError:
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
