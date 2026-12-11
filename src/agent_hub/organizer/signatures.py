"""Signatures (0.16): drawn on any device or imported from a picture, kept on the engine (``signatures/`` next to the
notes, owner only), so the one drawn on the phone signs a PDF on the PC. Each is a transparent PNG cut to the ink.
"""
from __future__ import annotations

import io
import json
import re
import threading
import time
from pathlib import Path

MAX_SIGNATURES = 30
MAX_INPUT = 15_000_000
MAX_SIDE = 1400


def now_iso() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def clean_signature(data: bytes) -> tuple[bytes, int, int]:
    """Any picture → a transparent PNG of the ink only: a light background (paper, a scan, a photo of a signature)
    becomes transparent, and the empty border is cut off."""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:
        raise ValueError(f'this picture cannot be read ({str(exc)[:80]})') from exc
    im = ImageOps.exif_transpose(im)
    has_alpha = im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info)
    rgba = im.convert('RGBA')
    if not has_alpha or rgba.getextrema()[3][0] == 255:
        # no transparency yet: the darkness of each pixel becomes its opacity, against the (lightest) background
        grey = ImageOps.autocontrast(rgba.convert('L'), cutoff=1)
        alpha = grey.point(lambda v: 0 if v > 205 else min(255, int((205 - v) * 255 / 150)))
        ink = rgba.convert('RGB')
        rgba = ink.copy()
        rgba.putalpha(alpha)
    box = rgba.getchannel('A').point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        raise ValueError('no signature found in this picture (it is empty or too light)')
    pad = 6
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(rgba.width, box[2] + pad), min(rgba.height, box[3] + pad))
    rgba = rgba.crop(box)
    if max(rgba.size) > MAX_SIDE:
        rgba.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    rgba.save(out, 'PNG')
    return out.getvalue(), rgba.width, rgba.height


class SignatureStore:
    def __init__(self, root: Path):
        self.root = Path(root) / 'signatures'
        self._lock = threading.RLock()

    def _index(self) -> list[dict]:
        p = self.root / 'index.json'
        try:
            return json.loads(p.read_text(encoding='utf8')).get('signatures', [])
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict]):
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / 'index.json.part'
        tmp.write_text(json.dumps({'signatures': items}, indent=1), encoding='utf8')
        tmp.replace(self.root / 'index.json')
        try:
            self.root.chmod(0o700)
        except OSError:
            pass

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(s) for s in self._index()]

    def add(self, data: bytes, name: str = '') -> dict:
        if len(data) > MAX_INPUT:
            raise ValueError('the picture is too large')
        png, w, h = clean_signature(data)
        with self._lock:
            items = self._index()
            if len(items) >= MAX_SIGNATURES:
                raise ValueError(f'at most {MAX_SIGNATURES} signatures: delete one first')
            sid = 's' + str(int(time.time() * 1000))[-10:] + str(len(items))
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / f'{sid}.png').write_bytes(png)
            item = {'id': sid, 'name': (str(name or '').strip() or f'Signature {len(items) + 1}')[:60],
                    'width': w, 'height': h, 'created': now_iso()}
            items.append(item)
            self._save(items)
            return dict(item)

    def image(self, sid: str) -> bytes:
        if not re.fullmatch(r'[A-Za-z0-9_\-]{1,40}', str(sid)):
            raise KeyError('no such signature')
        p = self.root / f'{sid}.png'
        if not p.is_file():
            raise KeyError('no such signature')
        return p.read_bytes()

    def rename(self, sid: str, name: str) -> dict:
        with self._lock:
            items = self._index()
            for s in items:
                if s['id'] == sid:
                    s['name'] = (str(name or '').strip() or s['name'])[:60]
                    self._save(items)
                    return dict(s)
        raise KeyError('no such signature')

    def delete(self, sid: str) -> bool:
        with self._lock:
            items = self._index()
            left = [s for s in items if s['id'] != sid]
            if len(left) == len(items):
                return False
            self._save(left)
            (self.root / f'{sid}.png').unlink(missing_ok=True)
            return True
