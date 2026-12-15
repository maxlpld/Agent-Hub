"""0.22 — one source of fonts for the document editors and their exports (Qt-free, no extra package).

The problem this solves: a document names a font (``Calibri``, ``Garamond``, ``Inter`` …). The editor used to show
whatever the *device* had under that name, and a PDF made by the engine used whatever the *engine's computer* had —
on a server or in Docker usually something else, chosen silently. The page on screen and the exported file then
showed different fonts, with different line breaks.

Now the computer where Mona runs is the single source:

* ``catalogue()`` lists the font families installed there (read from the font files themselves) plus the fonts the
  user added to Mona (``<data>/fonts``);
* ``resolve(family)`` says which real font stands for a name: the font itself (``exact``), a font drawn to the same
  widths (``substitute``, e.g. Liberation Serif for Times New Roman, Carlito for Calibri), or an explicit
  ``fallback`` when neither is there — never a silent one;
* the editor loads these very files (``face_file`` through the API) under the document's font names, and the
  exports refer to the same files (``face_css``). Preview and export therefore use the same glyphs and the same
  widths in the app window, a browser, the phone and Docker, and a PDF embeds the font that was shown;
* ``report`` tells which fonts of a document are missing and how to resolve that (add the font file to Mona).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import struct
import sys
import threading
from pathlib import Path

from . import settings

SUFFIXES = ('.ttf', '.otf', '.ttc', '.otc')
STYLES = ('regular', 'bold', 'italic', 'bolditalic')
MAX_FONT = 40_000_000
# fonts drawn to the same widths as a well-known one (same line breaks), best first
METRIC = {
    'times new roman': ('Liberation Serif', 'Tinos', 'Nimbus Roman', 'TeX Gyre Termes'),
    'times': ('Liberation Serif', 'Tinos', 'Nimbus Roman', 'TeX Gyre Termes', 'Times New Roman'),
    'arial': ('Liberation Sans', 'Arimo', 'Nimbus Sans', 'TeX Gyre Heros'),
    'helvetica': ('Liberation Sans', 'Arimo', 'Nimbus Sans', 'TeX Gyre Heros', 'Arial', 'Helvetica Neue'),
    'courier new': ('Liberation Mono', 'Cousine', 'Nimbus Mono PS', 'TeX Gyre Cursor'),
    'courier': ('Liberation Mono', 'Cousine', 'Nimbus Mono PS', 'Courier New'),
    'calibri': ('Carlito',), 'cambria': ('Caladea',), 'georgia': ('Gelasio',),
    'palatino': ('TeX Gyre Pagella', 'Palatino Linotype', 'P052', 'Book Antiqua'),
    'palatino linotype': ('TeX Gyre Pagella', 'Palatino', 'P052'),
    'book antiqua': ('TeX Gyre Pagella', 'Palatino Linotype', 'Palatino', 'P052'),
    'bookman': ('TeX Gyre Bonum', 'URW Bookman'), 'bookman old style': ('TeX Gyre Bonum', 'URW Bookman'),
    'itc bookman': ('TeX Gyre Bonum', 'URW Bookman'),
    'century schoolbook': ('TeX Gyre Schola', 'C059'), 'new century schoolbook': ('TeX Gyre Schola', 'C059'),
    'avant garde': ('TeX Gyre Adventor', 'URW Gothic'), 'itc avant garde gothic': ('TeX Gyre Adventor', 'URW Gothic'),
    'helvetica neue': ('TeX Gyre Heros', 'Liberation Sans', 'Arimo'),
    'computer modern': ('Latin Modern Roman', 'CMU Serif'), 'cmu serif': ('Latin Modern Roman',),
    'latin modern': ('Latin Modern Roman',), 'lmodern': ('Latin Modern Roman',),
    'computer modern sans': ('Latin Modern Sans', 'CMU Sans Serif'), 'cmu sans serif': ('Latin Modern Sans',),
    'computer modern typewriter': ('Latin Modern Mono', 'CMU Typewriter Text'), 'cmu typewriter text': ('Latin Modern Mono',),
    'times new roman ps': ('Liberation Serif', 'Tinos', 'TeX Gyre Termes'), 'timesnewroman': ('Liberation Serif', 'Tinos'),
    'arialmt': ('Liberation Sans', 'Arimo'), 'arial narrow': ('Liberation Sans Narrow', 'TeX Gyre Heros Cn'),
    'liberation serif': ('Times New Roman', 'Tinos'), 'liberation sans': ('Arial', 'Arimo'),
    'liberation mono': ('Courier New', 'Cousine'),
}
# fonts of a similar look (other widths): named in the report as a fallback, never as "the same"
LOOKALIKE = {
    'garamond': ('EB Garamond', 'Cormorant Garamond', 'Crimson Text', 'Gelasio'),
    'adobe garamond pro': ('EB Garamond',), 'minion pro': ('Crimson Pro', 'EB Garamond', 'Source Serif 4'),
    'minion': ('Crimson Pro', 'EB Garamond'), 'charter': ('Charis SIL', 'XCharter'), 'bitstream charter': ('Charis SIL',),
    'baskerville': ('Libre Baskerville',), 'baskerville old face': ('Libre Baskerville',),
    'stix': ('STIX Two Text',), 'stix two': ('STIX Two Text',), 'stixgeneral': ('STIX Two Text',),
    'myriad pro': ('Source Sans 3', 'PT Sans'), 'myriad': ('Source Sans 3',), 'frutiger': ('Source Sans 3', 'Fira Sans'),
    'gill sans': ('Lato', 'Source Sans 3'), 'futura': ('Outfit', 'Montserrat'), 'franklin gothic': ('Libre Franklin',),
    'consolas': ('Source Code Pro', 'JetBrains Mono', 'DejaVu Sans Mono'), 'menlo': ('DejaVu Sans Mono', 'JetBrains Mono'),
    'monaco': ('DejaVu Sans Mono', 'Source Code Pro'), 'sf pro': ('Inter',), 'sf pro text': ('Inter',),
    'san francisco': ('Inter',), '-apple-system': ('Inter',), 'system-ui': ('Inter',), 'segoe ui': ('Open Sans', 'Noto Sans'),
    'aptos': ('Inter', 'Open Sans'), 'calibri light': ('Carlito',), 'century gothic': ('TeX Gyre Adventor', 'Montserrat'),
    'verdana': ('DejaVu Sans',), 'tahoma': ('DejaVu Sans', 'Liberation Sans'),
    'trebuchet ms': ('Fira Sans', 'DejaVu Sans'), 'segoe ui': ('Inter', 'Noto Sans', 'Liberation Sans'),
    'inter': ('Inter Display', 'Liberation Sans', 'Arimo', 'Arial', 'Helvetica'),
    'roboto': ('Inter', 'Liberation Sans'), 'open sans': ('Noto Sans', 'DejaVu Sans'),
    'lato': ('Carlito', 'Liberation Sans'), 'source sans pro': ('Source Sans 3', 'Fira Sans', 'Liberation Sans'),
    'fira code': ('Fira Mono', 'DejaVu Sans Mono', 'Liberation Mono'),
    'jetbrains mono': ('DejaVu Sans Mono', 'Liberation Mono'), 'cambria math': ('Caladea', 'Liberation Serif'),
    'georgia': ('DejaVu Serif', 'Liberation Serif'), 'calibri': ('Liberation Sans', 'Arial'),
    'cambria': ('Liberation Serif', 'Times New Roman'),
}
GENERIC = {
    'serif': ('Liberation Serif', 'Times New Roman', 'Tinos', 'DejaVu Serif', 'Noto Serif', 'Times', 'FreeSerif'),
    'sans': ('Liberation Sans', 'Arial', 'Arimo', 'DejaVu Sans', 'Helvetica', 'Noto Sans', 'FreeSans', 'Verdana'),
    'mono': ('Liberation Mono', 'Courier New', 'Cousine', 'DejaVu Sans Mono', 'Menlo', 'Consolas', 'FreeMono'),
}
SERIF_WORDS = ('times', 'serif', 'garamond', 'georgia', 'cambria', 'palatino', 'baskerville', 'bodoni', 'caslon',
               'minion', 'book', 'roman', 'crimson', 'charter', 'pagella', 'termes', 'gelasio', 'caladea', 'didot')
MONO_WORDS = ('mono', 'courier', 'code', 'consolas', 'menlo', 'typewriter', 'cousine', 'cursor')
_lock = threading.RLock()
_cache: dict = {'key': None, 'families': {}}
_extra_dirs: list[Path] = []          # tests and hosts can add folders; ``only`` replaces the system folders
_only_dirs: list[Path] | None = None


class FontError(ValueError):
    pass


# ---------------------------------------------------------------------------- where fonts are
def user_dir() -> Path:
    folder = settings.data_root() / 'fonts'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def bundled_dir() -> Path:
    """0.23.2: the document fonts that come with Mona (tools/fetch_fonts.py): about 60 families, common and academic."""
    return Path(__file__).resolve().parents[1] / 'resources' / 'fonts'


def system_dirs() -> list[Path]:
    if _only_dirs is not None:
        return list(_only_dirs)
    home = Path.home()
    if sys.platform.startswith('win'):
        dirs = [Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts',
                Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData' / 'Local'))) / 'Microsoft' / 'Windows' / 'Fonts']
    elif sys.platform == 'darwin':
        dirs = [Path('/System/Library/Fonts'), Path('/Library/Fonts'), home / 'Library' / 'Fonts']
    else:
        dirs = [Path('/usr/share/fonts'), Path('/usr/local/share/fonts'), home / '.fonts',
                home / '.local' / 'share' / 'fonts']
        extra = os.environ.get('MONA_FONT_DIRS', '')
        dirs += [Path(p) for p in extra.split(os.pathsep) if p]
    return dirs + list(_extra_dirs) + [bundled_dir()]      # Mona's own fonts last: an installed font wins


def use_dirs(only=None, extra=None):
    """Tests and hosts: the folders read instead of (``only``) or besides (``extra``) the system's font folders."""
    global _only_dirs, _extra_dirs
    with _lock:
        _only_dirs = [Path(p) for p in only] if only is not None else None
        _extra_dirs = [Path(p) for p in extra or []]
        _cache['key'] = None


# ---------------------------------------------------------------------------- reading a font file
def _tables(data, offset: int) -> dict:
    count = struct.unpack_from('>H', data, offset + 4)[0]
    out = {}
    for n in range(count):
        tag, _sum, start, length = struct.unpack_from('>4sLLL', data, offset + 12 + 16 * n)
        out[tag.decode('latin-1')] = (start, length)
    return out


def _names(data, start: int) -> dict:
    _fmt, count, strings = struct.unpack_from('>HHH', data, start)
    found: dict[int, tuple[int, str]] = {}
    for n in range(count):
        platform, _enc, language, name_id, length, offset = struct.unpack_from('>HHHHHH', data, start + 6 + 12 * n)
        if name_id not in (1, 2, 16, 17):
            continue
        raw = bytes(data[start + strings + offset:start + strings + offset + length])
        try:
            text = raw.decode('utf-16-be') if platform in (0, 3) else raw.decode('mac_roman')
        except UnicodeDecodeError:
            continue
        # English (Windows 0x409, Mac 0) first, then anything
        rank = 0 if (platform == 3 and language == 0x409) else 1 if (platform == 1 and language == 0) else 2
        if name_id not in found or rank < found[name_id][0]:
            found[name_id] = (rank, text.strip('\x00 ').strip())
    return {k: v[1] for k, v in found.items()}


def read_faces(path: Path) -> list[dict]:
    """The faces of a font file: ``[{'family', 'style', 'weight', 'italic', 'width', 'variable', 'index'}]``.
    Reads only the tables it needs; a file that is not a font gives an empty list."""
    faces = []
    try:
        with open(path, 'rb') as f:
            head = f.read(12)
            if len(head) < 12:
                return []
            if head[:4] == b'ttcf':
                count = struct.unpack_from('>L', head, 8)[0]
                offsets = struct.unpack('>%dL' % min(count, 64), f.read(4 * min(count, 64)))
            elif head[:4] in (b'\x00\x01\x00\x00', b'OTTO', b'true', b'typ1'):
                offsets = (0,)
            else:
                return []
            for index, offset in enumerate(offsets):
                f.seek(offset)
                directory = f.read(12)
                count = struct.unpack_from('>H', directory, 4)[0]
                records = f.read(16 * count)
                tables = {}
                for n in range(count):
                    tag, _sum, start, length = struct.unpack_from('>4sLLL', records, 16 * n)
                    tables[tag.decode('latin-1')] = (start, length)
                if 'name' not in tables:
                    continue
                f.seek(tables['name'][0])
                names = _names(f.read(min(tables['name'][1], 2_000_000)), 0)
                family = names.get(16) or names.get(1) or ''
                if not family or family.startswith('.'):
                    continue
                weight, width, italic = 400, 5, False
                if 'OS/2' in tables and tables['OS/2'][1] >= 64:
                    f.seek(tables['OS/2'][0])
                    os2 = f.read(64)
                    weight, width = struct.unpack_from('>HH', os2, 4)
                    italic = bool(struct.unpack_from('>H', os2, 62)[0] & 0x201)       # italic or oblique
                elif 'head' in tables:
                    f.seek(tables['head'][0] + 44)
                    mac = struct.unpack('>H', f.read(2))[0]
                    weight, italic = (700 if mac & 1 else 400), bool(mac & 2)
                # how thick the font wants its underline (a fraction of the font size): browsers draw underlines
                # and strike-through lines this thick, so an export does too
                line = 0.0
                if 'post' in tables and 'head' in tables and tables['post'][1] >= 12:
                    f.seek(tables['head'][0] + 18)
                    em = struct.unpack('>H', f.read(2))[0] or 1000
                    f.seek(tables['post'][0] + 10)
                    line = max(0.0, struct.unpack('>h', f.read(2))[0] / em)
                style = names.get(17) or names.get(2) or ''
                if re.search(r'italic|oblique', style, re.I):
                    italic = True
                faces.append({'family': family, 'style': style, 'weight': int(weight) or 400, 'italic': italic,
                              'width': int(width) or 5, 'variable': 'fvar' in tables, 'index': index,
                              'collection': len(offsets) > 1, 'line': round(line, 4)})
    except (OSError, struct.error, ValueError):
        return []
    return faces


def extract_face(path: Path, index: int) -> bytes:
    """One face of a font collection (.ttc) as a font file of its own (browsers and PDF tools read one face)."""
    data = Path(path).read_bytes()
    if data[:4] != b'ttcf':
        return data
    count = struct.unpack_from('>L', data, 8)[0]
    if not 0 <= index < count:
        raise FontError('No such face in this collection')
    offset = struct.unpack_from('>L', data, 12 + 4 * index)[0]
    version = data[offset:offset + 4]
    tables = _tables(data, offset)
    tags = sorted(tables)
    n = len(tags)
    power = 1
    while power * 2 <= n:
        power *= 2
    header = version + struct.pack('>HHHH', n, power * 16, power.bit_length() - 1, n * 16 - power * 16)
    position = 12 + 16 * n
    records, body = b'', b''
    for tag in tags:
        start, length = tables[tag]
        chunk = data[start:start + length]
        if tag == 'head':
            chunk = chunk[:8] + b'\x00\x00\x00\x00' + chunk[12:]
        padded = chunk + b'\x00' * (-len(chunk) % 4)
        checksum = sum(struct.unpack('>%dL' % (len(padded) // 4), padded)) & 0xFFFFFFFF
        records += struct.pack('>4sLLL', tag.encode('latin-1'), checksum, position + len(body), length)
        body += padded
    font = bytearray(header + records + body)
    whole = bytes(font) + b'\x00' * (-len(font) % 4)
    total = sum(struct.unpack('>%dL' % (len(whole) // 4), whole)) & 0xFFFFFFFF
    if 'head' in tables:
        at = struct.unpack_from('>L', records, 16 * tags.index('head') + 8)[0]
        struct.pack_into('>L', font, at + 8, (0xB1B0AFBA - total) & 0xFFFFFFFF)
    return bytes(font)


# ---------------------------------------------------------------------------- the catalogue
def _scan_key() -> tuple:
    parts = []
    for folder in system_dirs() + [user_dir()]:
        try:
            parts.append((str(folder), folder.stat().st_mtime_ns))
            for sub in folder.iterdir():                 # one level: packages add folders, not files, at the top
                if sub.is_dir():
                    parts.append((str(sub), sub.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(parts)


def _disk_cache() -> Path:
    return settings.cache_dir() / 'fonts-2.json'


def catalogue(refresh: bool = False) -> dict:
    """``{family in lower case: {'family', 'source': 'system' | 'added', 'faces': [face, …]}}``."""
    with _lock:
        key = _scan_key()
        if not refresh and _cache['key'] == key:
            return _cache['families']
        try:
            known = json.loads(_disk_cache().read_text(encoding='utf8'))
            if not isinstance(known, dict):
                known = {}
        except (OSError, ValueError):
            known = {}
        fresh: dict = {}
        families: dict = {}
        mine = user_dir().resolve()
        ours = bundled_dir().resolve()
        for folder in system_dirs() + [user_dir()]:
            if not folder.is_dir():
                continue
            for root, _dirs, files in os.walk(folder, followlinks=True):
                for name in files:
                    if not name.lower().endswith(SUFFIXES):
                        continue
                    path = Path(root) / name
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    stamp = f'{st.st_size}:{st.st_mtime_ns}'
                    entry = known.get(str(path))
                    if not entry or entry.get('stamp') != stamp:
                        entry = {'stamp': stamp, 'faces': read_faces(path)}
                    fresh[str(path)] = entry
                    added = Path(root).resolve().is_relative_to(mine)
                    bundled = Path(root).resolve().is_relative_to(ours)
                    for face in entry['faces']:
                        fam = families.setdefault(face['family'].lower(), {'family': face['family'],
                                                                           'source': 'mona' if bundled else 'system',
                                                                           'faces': []})
                        if added:
                            fam['source'] = 'added'
                        fam['faces'].append(dict(face, file=str(path), added=added))
        try:
            _disk_cache().write_text(json.dumps(fresh), encoding='utf8')
        except OSError:
            pass
        _cache.update(key=key, families=families)
        return families


def _pick(faces: list[dict], bold: bool, italic: bool) -> dict | None:
    """The face of a family for regular / bold / italic / bold italic, or ``None`` (the renderers then make one
    up, which the report says)."""
    normal = [f for f in faces if f['width'] == 5] or faces
    pool = [f for f in normal if f['italic'] == italic]
    if not pool:
        return None
    variable = [f for f in pool if f['variable']]
    if variable:
        return variable[0]
    target = 700 if bold else 400
    if bold:
        heavy = [f for f in pool if f['weight'] >= 600]
        if not heavy:
            return None
        pool = heavy
    else:
        light = [f for f in pool if f['weight'] <= 500]
        pool = light or pool
    added = [f for f in pool if f.get('added')]
    return min(added or pool, key=lambda f: (abs(f['weight'] - target), f['file']))


def _faces_of(entry: dict) -> dict:
    out = {}
    for style in STYLES:
        face = _pick(entry['faces'], 'bold' in style, 'italic' in style)
        if face:
            out[style] = face
    return out


def generic_of(family: str) -> str:
    low = family.lower()
    if any(w in low for w in MONO_WORDS):
        return 'mono'
    if any(w in low for w in SERIF_WORDS) and 'sans' not in low:
        return 'serif'
    return 'sans'


def clean_family(value: str) -> str:
    first = str(value or '').split(',')[0].strip().strip('"\'')
    return re.sub(r'[^A-Za-z0-9 _\-.]', '', first)[:60].strip()


def resolve(family: str) -> dict:
    """Which real font stands for ``family`` on the computer where Mona runs.

    ``{'requested', 'family', 'status', 'styles': [...], 'missing_styles': [...], 'message'}`` with ``status``:
    ``exact`` (the font itself), ``substitute`` (another font drawn to the same widths), ``similar`` (0.23.2: a
    font of the same style, other widths), ``fallback`` (the font is
    missing: the named font is used instead, in the editor and in every export) or ``none`` (no font at all)."""
    requested = clean_family(family)
    fonts = catalogue()
    low = requested.lower()
    status, entry = 'none', None
    if low in fonts:
        status, entry = 'exact', fonts[low]
    else:
        for name in METRIC.get(low, ()):
            if name.lower() in fonts:
                status, entry = 'substitute', fonts[name.lower()]
                break
        if entry is None:                               # 0.23.2: a close look-alike is "similar", not "missing"
            for name in LOOKALIKE.get(low, ()):
                if name.lower() in fonts:
                    status, entry = 'similar', fonts[name.lower()]
                    break
        if entry is None:
            for name in GENERIC[generic_of(requested)]:
                if name.lower() in fonts:
                    status, entry = 'fallback', fonts[name.lower()]
                    break
        if entry is None and fonts:
            status, entry = 'fallback', fonts[sorted(fonts)[0]]
    if entry is None:
        return {'requested': requested, 'family': '', 'status': 'none', 'styles': [], 'missing_styles': list(STYLES),
                'faces': {}, 'message': f'No font was found on the computer where Mona runs, so “{requested}” '
                                        'cannot be shown as it will be exported. Add the font file to Mona.'}
    faces = _faces_of(entry)
    if 'regular' not in faces and faces:                  # a family with bold only: its lightest face is the regular
        faces['regular'] = min(entry['faces'], key=lambda f: (f['italic'], f['weight']))
    missing = [s for s in STYLES if s not in faces]
    actual = entry['family']
    if status == 'exact':
        message = ''
    elif status == 'substitute':
        message = (f'“{actual}”, drawn to the same widths as “{requested}”, is shown and exported (same line breaks).')
    elif status == 'similar':
        message = (f'“{actual}”, a font of the same style as “{requested}”, is shown and exported. Lines may break '
                   f'a little differently from the original; to use “{requested}” itself, add its font file.')
    else:
        message = (f'“{requested}” is not installed where Mona runs: “{actual}” is shown and exported instead. '
                   f'To use “{requested}”, add its font file to Mona (Add a font…).')
    if missing and status == 'exact':
        names = {'bold': 'bold', 'italic': 'italic', 'bolditalic': 'bold italic', 'regular': 'regular'}
        message = (f'“{actual}” has no {", ".join(names[s] for s in missing)} face here: such text is drawn from '
                   'the regular face (thickened or slanted), in the editor and in exports alike.')
    return {'requested': requested, 'family': actual, 'status': status, 'styles': [s for s in STYLES if s in faces],
            'missing_styles': missing, 'faces': faces, 'message': message,
            'variable': any(f.get('variable') for f in faces.values()),
            'line': {style: face.get('line') or 0 for style, face in faces.items()}}


def public(resolved: dict) -> dict:
    """``resolve``'s answer without the file paths of the engine's computer."""
    return {k: v for k, v in resolved.items() if k != 'faces'}


def resolve_many(families) -> list[dict]:
    seen, out = set(), []
    for family in families or []:
        name = clean_family(family)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(resolve(name))
    return out


def report(families) -> dict:
    """What a document's fonts turn into: ``{'fonts': [public resolve…], 'problems': [messages]}``."""
    found = resolve_many(families)
    return {'fonts': [public(r) for r in found], 'problems': [r['message'] for r in found if r['message']]}


def listing() -> list[dict]:
    """Every family available to documents, for the font boxes: ``[{'family', 'source', 'styles'}]``."""
    out = []
    for entry in catalogue().values():
        faces = _faces_of(entry)
        if faces:
            out.append({'family': entry['family'], 'source': entry['source'], 'styles': [s for s in STYLES if s in faces]})
    return sorted(out, key=lambda e: e['family'].lower())


# ---------------------------------------------------------------------------- the files themselves
def _face_bytes(face: dict) -> tuple[bytes, str]:
    path = Path(face['file'])
    if face.get('collection'):
        return extract_face(path, int(face.get('index') or 0)), 'font/ttf'
    data = path.read_bytes()
    return data, 'font/otf' if data[:4] == b'OTTO' else 'font/ttf'


def face_file(family: str, style: str = 'regular') -> tuple[bytes, str]:
    """The font file the editor loads for ``family`` in ``style`` (the resolved font's, see ``resolve``)."""
    if style not in STYLES:
        raise KeyError('no such style')
    resolved = resolve(family)
    face = resolved['faces'].get(style)
    if not face:
        raise KeyError('no such font face')
    return _face_bytes(face)


def _face_path(face: dict) -> Path:
    """A file holding exactly this face (a face of a collection is written once to the cache)."""
    if not face.get('collection'):
        return Path(face['file'])
    source = Path(face['file'])
    st = source.stat()
    tag = hashlib.sha256(f'{source}|{st.st_size}|{st.st_mtime_ns}|{face.get("index")}'.encode()).hexdigest()[:16]
    target = settings.cache_dir() / 'font-faces' / f'{tag}.ttf'
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(extract_face(source, int(face.get('index') or 0)))
    return target


def actual_names(families) -> dict[str, str]:
    """Document font name (lower case) → the family that really stands for it (``resolve``)."""
    return {r['requested'].lower(): r['family'] for r in resolve_many(families) if r['family']}


def rename_families(text: str, names: dict[str, str]) -> str:
    """Rewrite the ``font-family`` declarations of a stylesheet or of rich text so that each one names the font
    really used first (a PDF then lists the font it embeds, not the name the document asked for)."""
    def swap(match):
        stack = match.group(2)
        first = clean_family(stack)
        actual = names.get(first.lower())
        if not actual or actual.lower() == first.lower():
            return match.group(0)
        return f"{match.group(1)}'{actual}', {stack.strip()}"
    return re.sub(r'(font-family\s*:\s*)([^;"}<]+)', swap, text or '')


def face_css(families, embed: bool = False, actual: bool = False) -> str:
    """``@font-face`` rules that give each document font name the resolved font's own files, for a renderer on the
    engine's computer (``embed``: the files inside the page, for a renderer that may not read local files;
    ``actual``: under the name of the font really used, see ``rename_families``)."""
    rules = []
    done = set()
    for resolved in resolve_many(families):
        name = resolved['family'] if actual else resolved['requested']
        if name.lower() in done:
            continue
        done.add(name.lower())
        for style, face in resolved['faces'].items():
            try:
                if embed:
                    data, mime = _face_bytes(face)
                    src = f'url(data:{mime};base64,{base64.b64encode(data).decode()})'
                else:
                    src = f'url("{_face_path(face).resolve().as_uri()}")'
            except (OSError, FontError):
                continue
            weight = '100 900' if face.get('variable') else ('700' if 'bold' in style else '400')
            if face.get('variable') and 'bold' in style:
                continue                                  # the variable file of this slant already covers bold
            rules.append('@font-face { font-family: "%s"; font-style: %s; font-weight: %s; src: %s; }' % (
                name, 'italic' if 'italic' in style else 'normal', weight, src))
    return '\n'.join(rules)


def families_in(html: str, base: str = '') -> list[str]:
    """The font names a piece of rich text uses (``font-family`` declarations and ``<font face>``), ``base`` first."""
    found = [base] if base else []
    for m in re.finditer(r'font-family\s*:\s*([^;"}<]+)', html or ''):
        found.append(m.group(1).replace('&quot;', '').replace('&#39;', ''))
    for m in re.finditer(r'<font\b[^>]*\bface\s*=\s*["\']([^"\']+)', html or '', re.I):
        found.append(m.group(1))
    out, seen = [], set()
    for value in found:
        name = clean_family(value)
        if name and name.lower() not in seen and name.lower() not in ('inherit', 'initial', 'serif', 'sans-serif',
                                                                      'monospace', 'system-ui'):
            seen.add(name.lower())
            out.append(name)
    return out


def deck_families(deck: dict) -> list[str]:
    theme = deck.get('theme') or {}
    names = [theme.get('title_font') or '', theme.get('body_font') or '']
    for slide in deck.get('slides') or []:
        for item in slide.get('items') or []:
            names += families_in(item.get('html') or '')
    out, seen = [], set()
    for name in names:
        name = clean_family(name)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


# ---------------------------------------------------------------------------- fonts the user adds
def add(data: bytes, name: str) -> dict:
    """Keep a font file (.ttf, .otf, .ttc) in Mona's own font folder; every device and every export then has it."""
    suffix = Path(name or '').suffix.lower()
    if suffix not in SUFFIXES:
        raise FontError('A font file ends in .ttf, .otf or .ttc')
    if len(data) > MAX_FONT:
        raise FontError('This font file is too large')
    stem = re.sub(r'[^A-Za-z0-9_\-]+', '_', Path(name).stem).strip('_') or 'font'
    target = user_dir() / f'{stem}{suffix}'
    temp = target.with_name('.' + target.name + '.tmp')
    temp.write_bytes(data)
    faces = read_faces(temp)
    if not faces:
        temp.unlink(missing_ok=True)
        raise FontError('This file is not a font Mona can read')
    os.replace(temp, target)
    with _lock:
        _cache['key'] = None
    return {'file': target.name, 'families': sorted({f['family'] for f in faces})}


def remove(file_name: str) -> dict:
    target = (user_dir() / Path(str(file_name)).name).resolve()
    if not target.is_relative_to(user_dir().resolve()) or not target.is_file():
        raise KeyError('no such font file')
    target.unlink()
    with _lock:
        _cache['key'] = None
    return {'removed': target.name}


def added() -> list[dict]:
    out = []
    for path in sorted(user_dir().iterdir()):
        if path.suffix.lower() in SUFFIXES and not path.name.startswith('.'):
            out.append({'file': path.name, 'families': sorted({f['family'] for f in read_faces(path)})})
    return out
