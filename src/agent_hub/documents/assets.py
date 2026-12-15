"""0.22 — the asset library of the Presentations and Poster pages (Qt-free).

Two sources, shown together in the editor's pickers:

* **Scientific Graphics**, the kit that comes with Mona (``resources/scientific_graphics``, read only): symbols with
  filled and outline variants, surface frames (a pastel lattice and the place of the scan), ready-made blocks and
  full pages, and the palette of ``Palette.json``. Everything is local, so the pickers work offline.
* **The user's own library**, ``<documents>/Templates/Assets``: pictures and SVG files they imported or drew in the
  studio, SVG files kept as templates, and pages saved as templates. ``library.json`` lists them; the files are in
  ``files/``, the editable source of a studio drawing in ``studio/<name>/`` (a one-page deck with its media).

An asset placed on a slide is **copied into the deck's own media folder** by ``place`` (the deck's usual upload
path), so a deck stays complete when it is saved, duplicated, exported as a .zip or opened on another computer.

Bundles (``export_bundle`` / ``import_bundle``) are plain .zip archives with a ``mona-asset-bundle.json`` manifest:
a way to back the library up, give it to a colleague or move it to another Mona. ``import_bundle`` also reads a
Scientific Graphics kit archive (``mona-assets.json``) and a plain .zip of pictures.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from . import deck as deck_model
from . import settings

KIT = Path(__file__).resolve().parents[1] / 'resources' / 'scientific_graphics'
BUNDLE_FORMAT = 'mona-asset-bundle-v1'
BUNDLE_MANIFEST = 'mona-asset-bundle.json'
INDEX = 'library.json'
KINDS = ('asset', 'template', 'page')
IMAGE_SUFFIXES = ('.svg', '.png', '.jpg', '.jpeg', '.webp', '.gif')
MAX_FILE = 40_000_000
MAX_BUNDLE = 400_000_000
PALETTE_GROUP = 'Scientific Graphics'
_lock = threading.RLock()
_kit_cache: dict | None = None


class AssetError(ValueError):
    pass


# ---------------------------------------------------------------------------- the kit that comes with Mona
def kit() -> dict:
    """``kit.json`` of the bundled kit (palette, symbols, surfaces, frame geometry, layouts)."""
    global _kit_cache
    if _kit_cache is None:
        try:
            _kit_cache = json.loads((KIT / 'kit.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            _kit_cache = {'version': 0, 'palette': [], 'symbols': [], 'surfaces': [], 'frame': {}, 'layouts': []}
    return _kit_cache


def palette() -> list[dict]:
    """The swatches of the Scientific Graphics palette: ``[{'name', 'hex', 'role'}]``, in the kit's order."""
    return [dict(s) for s in kit().get('palette', [])]


def palette_theme() -> dict:
    """The optional deck theme made of the palette (applied only when the user asks for it)."""
    c = {s['name']: s['hex'] for s in palette()}
    return {'background_color': c.get('Paper', '#FFFFFF'), 'text_color': c.get('Ink', '#182E39'),
            'muted_color': c.get('Slate', '#526975'), 'accent_color': c.get('Tide', '#006D70'),
            'title_bar_color': c.get('Tide', '#006D70')}


def _kit_file(rel: str) -> Path:
    rel = str(rel or '').replace('\\', '/').lstrip('/')
    target = (KIT / rel).resolve()
    if not rel or not target.is_relative_to(KIT.resolve()) or not target.is_file():
        raise KeyError('no such asset')
    return target


def _kit_entry(asset_id: str) -> dict | None:
    kind, _, name = asset_id.partition(':')
    if kind == 'symbol':
        found = next((s for s in kit()['symbols'] if s['id'] == name), None)
        return dict(found, name=found['label'], origin='kit', kind='asset') if found else None
    if kind == 'surface':
        found = next((s for s in kit()['surfaces'] if s['id'] == name), None)
        return dict(found, name=found['label'], origin='kit', kind='asset') if found else None
    return None


# ---------------------------------------------------------------------------- the user's library
def root(conf: dict | None = None) -> Path:
    folder = settings.templates_root(conf) / 'Assets'
    (folder / 'files').mkdir(parents=True, exist_ok=True)
    return folder


def studio_root(conf: dict | None = None) -> Path:
    folder = root(conf) / 'studio'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _read(conf=None) -> dict:
    try:
        data = json.loads((root(conf) / INDEX).read_text(encoding='utf8'))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        data = {}
    data.setdefault('assets', [])
    data.setdefault('favourites', [])
    data['seeded'] = [x for x in data.get('seeded') or [] if isinstance(x, str)]
    data['assets'] = [a for a in data['assets'] if isinstance(a, dict) and a.get('id') and a.get('file')]
    data['favourites'] = [c for c in data['favourites'] if isinstance(c, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}', c)]
    return data


def _write(data: dict, conf=None):
    path = root(conf) / INDEX
    temp = path.with_name('.' + path.name + '.tmp')
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n', encoding='utf8')
    os.replace(temp, path)


def _safe_stem(name: str) -> str:
    return (re.sub(r'[^A-Za-z0-9_\-]+', '_', Path(str(name or '')).stem).strip('_') or 'asset')[:60]


def _clean_name(name: str, fallback: str = 'Asset') -> str:
    text = re.sub(r'[\x00-\x1f<>]', '', str(name or '')).strip()
    return text[:80] or fallback


def sanitise_svg(data: bytes) -> bytes:
    """An SVG a user imported, without what could run or load something: scripts, event handlers, embedded
    documents and links to other hosts. The drawing itself is kept as it is."""
    try:
        text = data.decode('utf8')
    except UnicodeDecodeError:
        text = data.decode('latin-1')
    if '<svg' not in text[:4000].lower() and '<svg' not in text.lower():
        raise AssetError('This is not an SVG file')
    text = re.sub(r'<!DOCTYPE[^>\[]*(\[[^\]]*\])?[^>]*>', '', text, flags=re.I | re.S)
    text = re.sub(r'<!ENTITY[^>]*>', '', text, flags=re.I | re.S)
    for tag in ('script', 'foreignObject', 'iframe', 'object', 'embed', 'audio', 'video', 'handler', 'listener'):
        text = re.sub(rf'<{tag}\b[^>]*?/>', '', text, flags=re.I | re.S)
        text = re.sub(rf'<{tag}\b.*?</{tag}\s*>', '', text, flags=re.I | re.S)
    text = re.sub(r'\son[a-zA-Z]+\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', '', text)
    # links: only fragments of the file itself and embedded pictures stay
    def href(match):
        value = match.group(3).strip()
        low = value.lower().replace('\t', '').replace('\n', '').replace(' ', '')
        if low.startswith('#') or low.startswith('data:image/'):
            return match.group(0)
        return ''
    text = re.sub(r'\s((?:xlink:)?href)\s*=\s*(["\'])(.*?)\2', href, text, flags=re.I | re.S)
    text = re.sub(r'url\(\s*(["\']?)\s*(?!#|data:image/)[^)]*\)', 'none', text, flags=re.I)
    text = re.sub(r'@import[^;]*;', '', text, flags=re.I)
    text = re.sub(r'javascript:', '', text, flags=re.I)
    return text.encode('utf8')


def svg_size(data: bytes) -> tuple[float, float]:
    """Width and height of an SVG in its own units (viewBox first, then width/height)."""
    head = data[:6000].decode('utf8', 'replace')
    tag = re.search(r'<svg\b[^>]*>', head, flags=re.I | re.S)
    if not tag:
        return 100.0, 100.0
    box = re.search(r'viewBox\s*=\s*["\']\s*[-\d.eE]+[\s,]+[-\d.eE]+[\s,]+([\d.eE]+)[\s,]+([\d.eE]+)', tag.group(0))
    if box and float(box.group(1)) > 0 and float(box.group(2)) > 0:
        return float(box.group(1)), float(box.group(2))

    def length(name):
        m = re.search(rf'\b{name}\s*=\s*["\']\s*([\d.]+)\s*(px|pt|mm|cm|in)?', tag.group(0))
        if not m:
            return 0.0
        factor = {'pt': 96 / 72, 'mm': 96 / 25.4, 'cm': 96 / 2.54, 'in': 96.0}.get(m.group(2) or 'px', 1.0)
        return float(m.group(1)) * factor
    w, h = length('width'), length('height')
    return (w or 100.0), (h or 100.0)


def image_size(data: bytes, suffix: str) -> tuple[float, float]:
    if suffix == '.svg':
        return svg_size(data)
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return float(im.width), float(im.height)
    except Exception:
        return 100.0, 100.0


def _check_picture(data: bytes, name: str) -> tuple[bytes, str]:
    suffix = Path(name).suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        raise AssetError('An asset is a picture: SVG, PNG, JPEG, WebP or GIF')
    if len(data) > MAX_FILE:
        raise AssetError('This file is too large for the library')
    if suffix == '.svg':
        return sanitise_svg(data), suffix
    magic = {'.png': (b'\x89PNG',), '.jpg': (b'\xff\xd8',), '.jpeg': (b'\xff\xd8',), '.gif': (b'GIF8',),
             '.webp': (b'RIFF',)}[suffix]
    if not data.startswith(magic):
        raise AssetError(f'{Path(name).name} is not a {suffix[1:].upper()} picture')
    return data, suffix


def list_library(conf=None) -> list[dict]:
    with _lock:
        return [dict(a, origin='user') for a in _read(conf)['assets']]


def get(asset_id: str, conf=None) -> dict:
    entry = _kit_entry(asset_id)
    if entry:
        return entry
    with _lock:
        for a in _read(conf)['assets']:
            if a['id'] == asset_id:
                return dict(a, origin='user')
    raise KeyError('no such asset')


def file_of(asset_id: str, conf=None) -> Path:
    entry = get(asset_id, conf)
    if entry['origin'] == 'kit':
        return _kit_file(entry['file'])
    target = (root(conf) / entry['file']).resolve()
    if not target.is_relative_to(root(conf).resolve()) or not target.is_file():
        raise KeyError('no such asset')
    return target


def read(asset_id: str, conf=None) -> tuple[bytes, str]:
    import mimetypes
    path = file_of(asset_id, conf)
    mime = 'image/svg+xml' if path.suffix.lower() == '.svg' else (mimetypes.guess_type(path.name)[0]
                                                                  or 'application/octet-stream')
    return path.read_bytes(), mime


def add(data: bytes, name: str, *, kind: str = 'asset', group: str = '', tags=None, label: str = '',
        conf=None) -> dict:
    """Keep a picture in the library (an SVG is cleaned first). ``kind``: ``asset`` or ``template``."""
    if kind not in ('asset', 'template'):
        raise AssetError('Unknown kind of asset')
    data, suffix = _check_picture(data, name)
    if kind == 'template' and suffix != '.svg':
        raise AssetError('A template of this kind is an SVG file')
    w, h = image_size(data, suffix)
    with _lock:
        index = _read(conf)
        asset_id = uuid.uuid4().hex[:12]
        rel = f'files/{_safe_stem(name)}_{asset_id[:6]}{suffix}'
        (root(conf) / rel).write_bytes(data)
        now = time.time()
        entry = {'id': asset_id, 'name': _clean_name(label or Path(name).stem), 'kind': kind,
                 'group': _clean_name(group, 'My assets') if kind == 'asset' else _clean_name(group, 'Templates'),
                 'tags': [_clean_name(t, '')[:30] for t in (tags or []) if str(t).strip()][:12],
                 'file': rel, 'w': w, 'h': h, 'created': now, 'modified': now}
        index['assets'].append(entry)
        _write(index, conf)
        return dict(entry, origin='user')


def update(asset_id: str, changes: dict, conf=None) -> dict:
    with _lock:
        index = _read(conf)
        for a in index['assets']:
            if a['id'] == asset_id:
                if 'name' in changes:
                    a['name'] = _clean_name(changes['name'], a['name'])
                if 'group' in changes:
                    a['group'] = _clean_name(changes['group'], a.get('group') or 'My assets')
                if 'tags' in changes and isinstance(changes['tags'], list):
                    a['tags'] = [_clean_name(t, '')[:30] for t in changes['tags'] if str(t).strip()][:12]
                a['modified'] = time.time()
                _write(index, conf)
                return dict(a, origin='user')
    raise KeyError('no such asset')


def replace_file(asset_id: str, data: bytes, suffix: str, conf=None) -> dict:
    """Put a new drawing in the place of a user's asset (Edit › save without "Keep original")."""
    data, suffix = _check_picture(data, 'x' + suffix)
    with _lock:
        index = _read(conf)
        for a in index['assets']:
            if a['id'] == asset_id:
                old = root(conf) / a['file']
                rel = str(Path(a['file']).with_suffix(suffix).as_posix())
                (root(conf) / rel).write_bytes(data)
                if old != root(conf) / rel:
                    old.unlink(missing_ok=True)
                a['file'] = rel
                a['w'], a['h'] = image_size(data, suffix)
                a['modified'] = time.time()
                _write(index, conf)
                return dict(a, origin='user')
    raise KeyError('no such asset')


def remove(asset_id: str, conf=None) -> dict:
    with _lock:
        index = _read(conf)
        gone = [a for a in index['assets'] if a['id'] == asset_id]
        if not gone:
            raise KeyError('no such asset')
        index['assets'] = [a for a in index['assets'] if a['id'] != asset_id]
        _write(index, conf)
        for a in gone:
            (root(conf) / a['file']).unlink(missing_ok=True)
            if a.get('source') and not any(x.get('source') == a['source'] for x in index['assets']):
                source = (root(conf) / a['source']).resolve()
                if source.is_relative_to(studio_root(conf).resolve()) and source != studio_root(conf).resolve():
                    shutil.rmtree(source, ignore_errors=True)
    return {'removed': asset_id}


def duplicate(asset_id: str, name: str = '', conf=None) -> dict:
    entry = get(asset_id, conf)
    data = file_of(asset_id, conf).read_bytes()
    suffix = Path(entry['file']).suffix
    return add(data, _safe_stem(entry['name']) + suffix, group=entry.get('group', '') if entry['origin'] == 'user'
               else 'My assets', label=name or entry['name'] + ' copy',
               kind=entry.get('kind') if entry.get('kind') in ('asset', 'template') else 'asset', conf=conf)


# ---------------------------------------------------------------------------- on a slide
def place(project_dir, asset_id: str, conf=None) -> dict:
    """Copy an asset into a deck's media folder: ``{'src', 'kind', 'w', 'h', 'name'}``. The same picture placed
    twice is stored once."""
    entry = get(asset_id, conf)
    source = file_of(asset_id, conf)
    rel = deck_model.add_media(project_dir, source, name=_safe_stem(Path(entry['file']).stem))
    data = source.read_bytes()
    w, h = image_size(data, source.suffix.lower())
    return {'src': rel, 'kind': deck_model.media_kind(rel), 'w': w, 'h': h, 'name': entry.get('name', '')}


# ---------------------------------------------------------------------------- ready-made blocks, pages and frames
KIT_FONT = 'Arial'                    # the kit's own font (Liberation Sans stands in where Arial is not installed)
FIT = {'block': (0.86, 0.62), 'frame': (0.5, 0.74), 'page': (1.0, 1.0)}


def find_layout(layout_id: str) -> tuple[dict, str, dict | None]:
    """``(layout, mode, surface)`` for a kit layout id, or ``frame:<surface id>`` for a surface frame."""
    k = kit()
    if layout_id.startswith('frame:'):
        surface = next((s for s in k['surfaces'] if s['id'] == layout_id[6:]), None)
        if surface is None or not k.get('frame'):
            raise KeyError('no such surface')
        return k['frame'], 'frame', surface
    layout = next((x for x in k['layouts'] if x['id'] == layout_id), None)
    if layout is None:
        raise KeyError('no such layout')
    return layout, ('block' if layout['kind'] == 'block' else 'page'), None


def build_layout(project_dir, layout_id: str, page: tuple[float, float], *, mode: str = '', conf=None) -> dict:
    """The items of a ready-made block, page or surface frame for a page of ``page`` points: native text boxes,
    empty picture boxes waiting for a scan, shapes, and the kit's symbols and lattices copied into the deck's media.
    A block or a frame is scaled to sit comfortably on the page and comes as one group; a full page fills it.

    ``{'items': [...], 'box': [x, y, w, h], 'mode', 'name', 'group'}``."""
    layout, found_mode, surface = find_layout(layout_id)
    mode = mode if mode in FIT else found_mode
    lw, lh = float(layout['w']), float(layout['h'])
    fx, fy = FIT[mode]
    scale = min(page[0] * fx / lw, page[1] * fy / lh)
    dx, dy = (page[0] - lw * scale) / 2, (page[1] - lh * scale) / 2
    group = deck_model.new_id() if mode != 'page' else ''
    name = surface['label'] if surface else layout.get('name', '')
    items = []

    def box(i):
        return (round(dx + float(i['x']) * scale, 2), round(dy + float(i['y']) * scale, 2),
                round(float(i['w']) * scale, 2), round(float(i['h']) * scale, 2))
    for i in layout['items']:
        kind = i['k']
        x, y, w, h = box(i)
        extra: dict = {'group': group} if group else {}
        if kind == 'text':
            text = surface['label'] if surface and i is _first_text(layout) else i['t']
            size = max(4.0, round(float(i['s']) * scale * 0.75, 2))           # layout px → points on the page
            role = 'title' if not surface and float(i['s']) >= 34 and mode == 'page' else (
                'caption' if surface else 'body')
            if surface:
                extra['frame'] = 'label' if i is _first_text(layout) else 'settings'
                extra['name'] = 'Surface label' if extra['frame'] == 'label' else 'Acquisition settings'
            items.append(deck_model.make_item(
                'text', x, y - 1, w, max(h + 2, size * 1.6), padding=0.0, role=role,
                html=deck_model.text_html(text, size=size, color=i.get('c', '#182E39'), font=KIT_FONT,
                                          bold=bool(i.get('bold'))), **extra))
        elif kind == 'fig':
            if surface:
                extra.update(frame='scan', name='Scan')
            else:
                extra['name'] = 'Figure'
            items.append(deck_model.make_item('image', x, y, w, h, src='', fit='contain', placeholder=True,
                                              radius=round(float(i.get('r') or 0) * scale, 2), **extra))
        elif kind == 'rect':
            items.append(deck_model.make_item('shape', x, y, w, h, shape='rounded' if i.get('r') else 'rect',
                                              fill_color=i.get('c', '#EBF6F4'),
                                              radius=round(float(i.get('r') or 0) * scale, 2), **extra))
        elif kind == 'badge':
            placed = place(project_dir, 'symbol:' + str(i.get('n')), conf)
            items.append(deck_model.make_item('image', x, y, w, h, src=placed['src'], name=placed['name'], **extra))
        elif kind == 'lattice' and surface:
            placed = place(project_dir, 'surface:' + surface['id'], conf)
            items.append(deck_model.make_item('image', x, y, w, h, src=placed['src'], fit='contain',
                                              name=surface['label'] + ' lattice', frame='lattice',
                                              surface=surface['id'], **extra))
    return {'items': items, 'box': [round(dx, 2), round(dy, 2), round(lw * scale, 2), round(lh * scale, 2)],
            'mode': mode, 'name': name, 'group': group}


def _first_text(layout: dict) -> dict | None:
    return next((i for i in layout['items'] if i['k'] == 'text'), None)


def ensure_templates(conf=None) -> list[str]:
    """Put the kit's full pages where templates are chosen — once: a "Scientific Graphics" presentation template
    (the palette as its theme, the kit's slides as starter slides) and the two A0 poster templates. A template the
    user deleted is not brought back. Returns the names it just wrote."""
    from . import templates as slide_templates
    from . import poster
    k = kit()
    if not k.get('layouts'):
        return []
    with _lock:
        index = _read(conf)
        seeded = set(index.get('seeded') or [])
        wrote = []
        theme = {**palette_theme(), 'title_font': KIT_FONT, 'body_font': KIT_FONT, 'slide_numbers': True,
                 'title_bar': False, 'footer': ''}

        def write(folder: Path, name: str, description: str, size: str, layouts: list, page: tuple):
            if folder.exists():
                return
            (folder / deck_model.MEDIA).mkdir(parents=True)
            slides = []
            for layout in layouts:
                built = build_layout(folder, layout['id'], page, mode='page', conf=conf)
                slide = deck_model.new_slide('blank', theme, page)
                slide['items'] = built['items']
                slides.append(slide)
            data = {'format': slide_templates.SLIDES_FORMAT, 'name': name, 'description': description, 'size': size,
                    'theme': dict(theme, slide_numbers=size in settings.SLIDE_SIZES), 'slides': slides}
            (folder / slide_templates.MARKER).write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n',
                                                         encoding='utf8')
            wrote.append(name)
        try:
            if 'slides' not in seeded:
                write(slide_templates.folder('slides') / 'Scientific_Graphics', 'Scientific Graphics',
                      'The Scientific Graphics palette with ready-made result, comparison and figure slides.',
                      '16:9', [x for x in k['layouts'] if x['kind'] == 'slide'], settings.SLIDE_SIZES['16:9'])
                seeded.add('slides')
            for layout in (x for x in k['layouts'] if x['kind'] == 'poster'):
                key = 'poster:' + layout['id']
                if key not in seeded:
                    label = layout['name'].split(': ', 1)[-1].capitalize()
                    write(poster.template_folder('poster', conf) / ('Scientific_Graphics_' + _safe_stem(label)),
                          'Scientific Graphics: ' + label,
                          'An A0 poster in the Scientific Graphics palette, with picture boxes for the scans.',
                          'A0 portrait', [layout], settings.POSTER_SIZES['A0 portrait'])
                    seeded.add(key)
        except OSError:
            return wrote
        if seeded != set(index.get('seeded') or []):
            index = _read(conf)
            index['seeded'] = sorted(seeded)
            _write(index, conf)
        return wrote


# ---------------------------------------------------------------------------- pages kept as templates
def save_page(deck: dict, slide_index: int, name: str, media_root: Path, conf=None) -> dict:
    """Keep one slide or poster page (its items, background and pictures) as a reusable page template."""
    deck = deck_model.validate(deck)
    if not 0 <= slide_index < len(deck['slides']):
        raise AssetError('No such page')
    slide = deck['slides'][slide_index]
    with _lock:
        index = _read(conf)
        asset_id = uuid.uuid4().hex[:12]
        folder = root(conf) / 'pages' / asset_id
        (folder / deck_model.MEDIA).mkdir(parents=True)
        refs = [slide.get('background_image', '')] + [i.get('src', '') for i in slide['items']]
        for rel in filter(None, refs):
            source = (Path(media_root) / rel).resolve()
            if source.is_file() and source.is_relative_to(Path(media_root).resolve()):
                out = folder / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, out)
        page = {'format': 'mona-page-template-v1', 'name': _clean_name(name, 'Page'), 'size': deck['size'],
                'width': deck['width'], 'height': deck['height'], 'theme': deck['theme'], 'slide': slide}
        (folder / 'page.json').write_text(json.dumps(page, indent=1, ensure_ascii=False) + '\n', encoding='utf8')
        now = time.time()
        entry = {'id': asset_id, 'name': page['name'], 'kind': 'page', 'group': 'Pages', 'tags': [],
                 'file': f'pages/{asset_id}/page.json', 'w': deck['width'], 'h': deck['height'], 'created': now,
                 'modified': now}
        index['assets'].append(entry)
        _write(index, conf)
        return dict(entry, origin='user')


def load_page(asset_id: str, project_dir, size: tuple[float, float], conf=None) -> dict:
    """A page template as a new slide for a deck of ``size``: its pictures are copied into the deck's media and
    its items scaled and centred to fit the page."""
    entry = get(asset_id, conf)
    if entry.get('kind') != 'page':
        raise AssetError('This is not a page template')
    path = file_of(asset_id, conf)
    page = json.loads(path.read_text(encoding='utf8'))
    slide = deck_model.normalise_slide(page.get('slide') or {})
    slide['id'] = deck_model.new_id()
    renamed: dict[str, str] = {}

    def moved(rel):
        if not rel:
            return ''
        if rel not in renamed:
            source = (path.parent / rel).resolve()
            ok = source.is_file() and source.is_relative_to(path.parent.resolve())
            renamed[rel] = deck_model.add_media(project_dir, source) if ok else ''
        return renamed[rel]
    slide['background_image'] = moved(slide.get('background_image', ''))
    pw, ph = float(page.get('width') or 960), float(page.get('height') or 540)
    scale = min(size[0] / pw, size[1] / ph)
    dx, dy = (size[0] - pw * scale) / 2, (size[1] - ph * scale) / 2
    groups: dict[str, str] = {}
    for item in slide['items']:
        item['id'] = deck_model.new_id()
        if item.get('group'):
            item['group'] = groups.setdefault(item['group'], deck_model.new_id())
        if item.get('src'):
            item['src'] = moved(item['src'])
        scale_item(item, scale, dx, dy)
    return {'slide': slide, 'theme': page.get('theme') or {}, 'name': entry['name']}


def scale_item(item: dict, scale: float, dx: float = 0.0, dy: float = 0.0):
    """Scale one deck item about the origin, then move it (text sizes, borders and corners follow)."""
    for key in ('x', 'y', 'w', 'h'):
        item[key] = round(float(item.get(key) or 0) * scale, 3)
    item['x'] = round(item['x'] + dx, 3)
    item['y'] = round(item['y'] + dy, 3)
    for key in ('line_width', 'radius', 'padding', 'size'):
        if isinstance(item.get(key), (int, float)) and not isinstance(item.get(key), bool):
            item[key] = round(float(item[key]) * scale, 3)
    if item.get('html') and abs(scale - 1) > 1e-6:
        item['html'] = re.sub(r'font-size:\s*([\d.]+)pt',
                              lambda m: f'font-size:{round(float(m.group(1)) * scale, 2):g}pt', item['html'])
    if isinstance(item.get('points'), list):
        item['points'] = [[round(float(p[0]) * scale, 3), round(float(p[1]) * scale, 3)] + list(p[2:])
                          for p in item['points'] if isinstance(p, (list, tuple)) and len(p) >= 2]


# ---------------------------------------------------------------------------- the studio: draw or edit an asset
def studio_new(name: str, width: float = 512, height: float = 512, edit: str = '', conf=None) -> dict:
    """A one-page deck to draw an asset in (``edit``: the id of an asset placed on it to start from). Returns
    ``{'path', 'edit', 'editable'}``; ``editable`` says whether the original may be replaced when saving."""
    name = _clean_name(name, 'Asset')
    editable = False
    with _lock:
        if edit:
            entry = get(edit, conf)
            if entry.get('kind') == 'page':
                raise AssetError('Open a page template by inserting it in a presentation')
            editable = entry['origin'] == 'user'
            source = entry.get('source')
            if source and editable:                       # drawn here before: its own source deck opens again
                folder = (root(conf) / source).resolve()
                file = deck_model.deck_file(folder)
                if folder.is_relative_to(studio_root(conf).resolve()) and file.is_file():
                    return {'path': str(file), 'edit': edit, 'editable': True, 'name': entry['name']}
            width, height = float(entry.get('w') or 0), float(entry.get('h') or 0)
            if not width or not height:
                width, height = image_size(file_of(edit, conf).read_bytes(), Path(entry['file']).suffix.lower())
            if max(width, height) < 256:                  # a 48 px symbol is drawn larger (it stays a vector)
                factor = 512 / max(width, height)
                width, height = width * factor, height * factor
            name = entry['name']
        width = min(8000.0, max(16.0, float(width)))
        height = min(8000.0, max(16.0, float(height)))
        from .latex_project import unique_folder
        folder = unique_folder(studio_root(conf), name)
        (folder / deck_model.MEDIA).mkdir(parents=True)
        deck = {'format': deck_model.FORMAT, 'title': name, 'size': 'custom', 'width': width, 'height': height,
                'theme': {**deck_model.DEFAULT_THEME, 'slide_numbers': False, 'background_color': 'transparent'},
                'slides': [dict(deck_model.new_slide('blank', None, (width, height)))]}
        if edit:
            placed = place(folder, edit, conf)
            kind = placed['kind'] if placed['kind'] in ('image', 'gif') else 'image'
            deck['slides'][0]['items'].append(deck_model.make_item(kind, 0, 0, width, height, src=placed['src'],
                                                                   name=placed['name']))
        file = deck_model.save(deck, folder / (folder.name + deck_model.SUFFIX))
    return {'path': str(file), 'edit': edit, 'editable': editable, 'name': name}


def studio_save(deck_path: Path, picture: bytes, suffix: str, *, name: str = '', edit: str = '',
                keep_original: bool = True, group: str = '', conf=None) -> dict:
    """Keep what was drawn in the studio as an asset. With ``edit`` and ``keep_original`` false, the drawing takes
    the place of the user's asset; otherwise a new asset is added and the original stays as it was."""
    deck_path = Path(deck_path).resolve()
    if not deck_path.is_relative_to(studio_root(conf).resolve()):
        raise PermissionError('Not a studio drawing')
    source = deck_path.parent.relative_to(root(conf).resolve()).as_posix()
    with _lock:
        original = get(edit, conf) if edit else None
        replacing = bool(original) and not keep_original and original['origin'] == 'user'
        if replacing:
            entry = replace_file(edit, picture, suffix, conf)
        else:
            mine = next((a for a in _read(conf)['assets'] if a.get('source') == source), None)
            if mine and not edit:                         # saving the same new drawing again
                entry = replace_file(mine['id'], picture, suffix, conf)
            else:
                label = name or (original['name'] + ' (edited)' if original else deck_path.parent.name)
                entry = add(picture, _safe_stem(label) + suffix, label=label,
                            group=group or (original.get('group') if original and original['origin'] == 'user'
                                            else '') or 'My assets', conf=conf)
        index = _read(conf)
        for a in index['assets']:
            if a['id'] == entry['id']:
                a['source'] = source
                if name:
                    a['name'] = _clean_name(name, a['name'])
                entry = dict(a, origin='user')
        _write(index, conf)
    return dict(entry, replaced=replacing)


# ---------------------------------------------------------------------------- colour favourites
def favourites(conf=None) -> list[str]:
    with _lock:
        return list(_read(conf)['favourites'])


def set_favourites(colours, conf=None) -> list[str]:
    clean = []
    for c in colours or []:
        c = str(c).strip().upper()
        if re.fullmatch(r'#[0-9A-F]{6}', c) and c not in clean:
            clean.append(c)
    with _lock:
        index = _read(conf)
        index['favourites'] = clean[:48]
        _write(index, conf)
        return index['favourites']


def colour_groups(conf=None) -> list[dict]:
    """The favourites of the document colour pickers: the preloaded Scientific Graphics group, then the user's own."""
    return [{'name': PALETTE_GROUP, 'preloaded': True, 'swatches': palette()},
            {'name': 'My colours', 'preloaded': False,
             'swatches': [{'name': c, 'hex': c, 'role': ''} for c in favourites(conf)]}]


# ---------------------------------------------------------------------------- bundles
def export_bundle(ids=None, conf=None) -> bytes:
    """A .zip of the user's library (or of the chosen assets), with its manifest and colour favourites."""
    with _lock:
        index = _read(conf)
        chosen = [a for a in index['assets'] if not ids or a['id'] in set(ids)]
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
            manifest = {'format': BUNDLE_FORMAT, 'exported': time.strftime('%Y-%m-%d'), 'assets': [],
                        'favourites': index['favourites'] if not ids else []}
            for a in chosen:
                entry = {k: a[k] for k in ('id', 'name', 'kind', 'group', 'tags', 'w', 'h') if k in a}
                base = root(conf)
                if a['kind'] == 'page':
                    folder = (base / a['file']).parent
                    for file in sorted(folder.rglob('*')):
                        if file.is_file():
                            z.write(file, f"pages/{a['id']}/{file.relative_to(folder).as_posix()}")
                    entry['file'] = f"pages/{a['id']}/page.json"
                else:
                    file = base / a['file']
                    if not file.is_file():
                        continue
                    entry['file'] = f"files/{Path(a['file']).name}"
                    z.write(file, entry['file'])
                    if a.get('source') and (base / a['source']).is_dir():
                        folder = base / a['source']
                        for item in sorted(folder.rglob('*')):
                            if item.is_file() and not item.name.startswith('.'):
                                z.write(item, f"studio/{a['id']}/{item.relative_to(folder).as_posix()}")
                        entry['source'] = f"studio/{a['id']}"
                manifest['assets'].append(entry)
            z.writestr(BUNDLE_MANIFEST, json.dumps(manifest, indent=1, ensure_ascii=False) + '\n')
        return buffer.getvalue()


def _members(z: zipfile.ZipFile):
    members = [m for m in z.infolist() if not m.is_dir()]
    if sum(m.file_size for m in members) > MAX_BUNDLE:
        raise AssetError('The archive is too large')
    out = {}
    for m in members:
        rel = Path(m.filename.replace('\\', '/'))
        if rel.is_absolute() or '..' in rel.parts or not rel.parts or rel.parts[0] == '__MACOSX':
            continue
        out[rel.as_posix()] = m
    return out


def import_bundle(data: bytes, name: str = '', conf=None) -> dict:
    """Read a bundle made by ``export_bundle``, a Scientific Graphics kit archive, or a plain .zip of pictures.
    Nothing already in the library is changed; returns ``{'added': [...], 'skipped': n, 'favourites': n}``."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise AssetError('This is not a .zip archive') from exc
    added, skipped, colours = [], 0, 0
    with z, _lock:
        members = _members(z)
        manifest_name = next((n for n in members if Path(n).name == BUNDLE_MANIFEST), None)
        kit_name = next((n for n in members if Path(n).name == 'mona-assets.json'), None)
        if manifest_name:
            base = Path(manifest_name).parent.as_posix()
            prefix = '' if base == '.' else base + '/'
            try:
                manifest = json.loads(z.read(members[manifest_name]).decode('utf8'))
            except (ValueError, UnicodeDecodeError) as exc:
                raise AssetError('The bundle\'s manifest cannot be read') from exc
            if not isinstance(manifest, dict) or manifest.get('format') != BUNDLE_FORMAT:
                raise AssetError('This bundle was made by a newer Mona, or is not an asset bundle')
            for a in manifest.get('assets') or []:
                if not isinstance(a, dict) or not a.get('file'):
                    skipped += 1
                    continue
                try:
                    if a.get('kind') == 'page':
                        added.append(_import_page(z, members, prefix, a, conf))
                    else:
                        entry = add(z.read(members[prefix + a['file']]), Path(a['file']).name,
                                    kind=a.get('kind') if a.get('kind') in ('asset', 'template') else 'asset',
                                    group=str(a.get('group') or ''), tags=a.get('tags') or [],
                                    label=str(a.get('name') or ''), conf=conf)
                        if a.get('source'):
                            _import_source(z, members, prefix + str(a['source']).strip('/') + '/', entry, conf)
                        added.append(entry)
                except (KeyError, AssetError, OSError, ValueError):
                    skipped += 1
            mine = favourites(conf)
            fresh = [c for c in manifest.get('favourites') or [] if isinstance(c, str) and c.upper() not in mine]
            if fresh:
                colours = len(set_favourites(mine + fresh, conf)) - len(mine)
        elif kit_name:
            base = Path(kit_name).parent.as_posix()
            prefix = '' if base == '.' else base + '/'
            try:
                manifest = json.loads(z.read(members[kit_name]).decode('utf8'))
            except (ValueError, UnicodeDecodeError) as exc:
                raise AssetError('The kit\'s list of assets cannot be read') from exc
            label = _clean_name(Path(name).stem.replace('_', ' ').replace('-', ' '), 'Imported kit')
            for s in manifest.get('symbols') or []:
                try:
                    added.append(add(z.read(members[prefix + s['svg']]), Path(s['svg']).name,
                                     group=f"{label}: {s.get('group') or 'Symbols'}", label=str(s.get('id') or ''),
                                     conf=conf))
                except (KeyError, AssetError, OSError, TypeError):
                    skipped += 1
            for s in manifest.get('surfaces') or []:
                try:
                    added.append(add(z.read(members[prefix + s['svg']]), _safe_stem(s.get('label', 'surface')) + '.svg',
                                     group=f'{label}: Surfaces', label=str(s.get('label') or ''), conf=conf))
                except (KeyError, AssetError, OSError, TypeError):
                    skipped += 1
            try:
                found = json.loads(z.read(members[prefix + str(manifest.get('palette'))]).decode('utf8'))
                mine = favourites(conf)
                fresh = [str(v).upper() for v in found.values() if str(v).upper() not in mine]
                if fresh:
                    colours = len(set_favourites(mine + fresh, conf)) - len(mine)
            except (KeyError, ValueError, AttributeError, UnicodeDecodeError):
                pass
        else:
            label = _clean_name(Path(name).stem, 'Imported')
            for rel, member in sorted(members.items()):
                if Path(rel).suffix.lower() not in IMAGE_SUFFIXES or Path(rel).name.startswith('.'):
                    continue
                try:
                    added.append(add(z.read(member), Path(rel).name, group=label, conf=conf))
                except (AssetError, OSError):
                    skipped += 1
            if not added and not skipped:
                raise AssetError('No picture (SVG, PNG, JPEG, WebP, GIF) in this archive')
    return {'added': added, 'skipped': skipped, 'favourites': colours}


def _import_page(z, members, prefix, a, conf) -> dict:
    old = (prefix + a['file']).rsplit('/', 1)[0] + '/'
    page = json.loads(z.read(members[prefix + a['file']]).decode('utf8'))
    if not isinstance(page, dict) or not isinstance(page.get('slide'), dict):
        raise AssetError('not a page template')
    deck_model.normalise_slide(page['slide'])             # raises on an item it does not know
    index = _read(conf)
    asset_id = uuid.uuid4().hex[:12]
    folder = root(conf) / 'pages' / asset_id
    folder.mkdir(parents=True)
    for rel, member in members.items():
        if rel.startswith(old):
            out = (folder / rel[len(old):]).resolve()
            if out.is_relative_to(folder.resolve()):
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(member))
    now = time.time()
    entry = {'id': asset_id, 'name': _clean_name(a.get('name'), 'Page'), 'kind': 'page', 'group': 'Pages',
             'tags': [], 'file': f'pages/{asset_id}/page.json', 'w': float(page.get('width') or 960),
             'h': float(page.get('height') or 540), 'created': now, 'modified': now}
    index['assets'].append(entry)
    _write(index, conf)
    return dict(entry, origin='user')


def _import_source(z, members, prefix, entry, conf):
    from .latex_project import unique_folder
    files = {rel: m for rel, m in members.items() if rel.startswith(prefix)}
    if not any(rel.endswith(deck_model.SUFFIX) for rel in files):
        return
    folder = unique_folder(studio_root(conf), entry['name'])
    folder.mkdir(parents=True)
    for rel, member in files.items():
        out = (folder / rel[len(prefix):]).resolve()
        if out.is_relative_to(folder.resolve()):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(z.read(member))
    try:
        deck_model.load(deck_model.deck_file(folder))
    except deck_model.DeckError:
        shutil.rmtree(folder, ignore_errors=True)
        return
    index = _read(conf)
    for a in index['assets']:
        if a['id'] == entry['id']:
            a['source'] = folder.relative_to(root(conf)).as_posix()
            entry['source'] = a['source']
    _write(index, conf)


def overview(conf=None) -> dict:
    """What the editor's pickers show: the kit (without geometry it does not need at once), the user's library and
    the colour favourites."""
    k = kit()
    return {'kit': {'version': k.get('version', 0), 'symbols': k.get('symbols', []), 'surfaces': k.get('surfaces', []),
                    'frame': k.get('frame', {}),
                    'layouts': [{'id': x['id'], 'name': x['name'], 'kind': x['kind'], 'w': x['w'], 'h': x['h'],
                                 'items': x['items']} for x in k.get('layouts', [])]},
            'library': list_library(conf), 'colours': colour_groups(conf), 'theme': palette_theme(),
            'root': str(root(conf))}
