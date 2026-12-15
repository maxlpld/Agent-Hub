"""The Poster page, engine side (0.21, Qt-free): conference projects that keep an abstract and its poster together.

A project is a folder ``<documents>/Posters/<Project>/``:

* ``project.json`` — title, conference, deadline, status;
* ``abstract.json`` — the abstract (format ``mona-abstract-v1``: page setup, page limit, the text as HTML in the
  dialect of :mod:`.richdoc`);
* ``poster.spmdeck`` — the poster: a one-page deck of a poster size, edited with the presentation editor;
* ``media/`` — the figures, shared by the abstract and the poster.

This module lists and creates projects, loads and saves abstracts, imports documents and templates (``.docx``,
``.html``, ``.md``, ``.txt``; ``.pptx``, ``.zip`` and ``.json`` for posters), exports the abstract (PDF, ``.docx``,
``.odt``, ``.rtf``, HTML, Markdown, LaTeX, text) and places an abstract's title, authors, text and figures on a
poster.
"""
from __future__ import annotations

import base64
import io
import json
import math
import mimetypes
import os
import re
import shutil
import tempfile
import time
import zipfile
from html import escape
from pathlib import Path

from . import deck as deck_model
from . import docx_io, odt_io, richdoc, settings
from .latex_project import safe_folder_name, unique_folder

PROJECT_FORMAT = 'mona-poster-project-v1'
TEMPLATE_FORMAT = 'mona-abstract-template-v1'
PROJECT_FILE = 'project.json'
ABSTRACT_FILE = 'abstract.json'
POSTER_FILE = 'poster' + deck_model.SUFFIX
STATUSES = ('draft', 'submitted', 'accepted', 'presented')
EXPORTS = {'pdf': ('PDF', 'application/pdf'),
           'docx': ('Document (.docx)', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
           'odt': ('Document (.odt)', 'application/vnd.oasis.opendocument.text'),
           'rtf': ('Rich text (.rtf)', 'application/rtf'),
           'html': ('Web page (.html)', 'text/html'),
           'md': ('Markdown (.md)', 'text/markdown'),
           'tex': ('LaTeX (.tex)', 'application/x-tex'),
           'txt': ('Plain text (.txt)', 'text/plain')}
ABSTRACT_IMPORTS = ('.docx', '.html', '.htm', '.md', '.markdown', '.txt')
POSTER_IMPORTS = ('.pptx', '.zip', deck_model.SUFFIX)
BUNDLED = Path(__file__).resolve().parents[1] / 'resources' / 'document_templates'
MAX_MEDIA = 60_000_000

GUIDE = """# Posters of Mona

Each folder here is one conference project, made on Mona's Poster page (computer or phone):

- `project.json`: `{"format": "mona-poster-project-v1", "title", "event", "deadline" (YYYY-MM-DD), "status":
  "draft" | "submitted" | "accepted" | "presented", "notes"}`.
- `abstract.json`: `{"format": "mona-abstract-v1", "title", "page": {"size": "A4" | "Letter" | "A5" | "A3",
  "orientation": "portrait" | "landscape", "margins_mm": [top, right, bottom, left]}, "page_limit": 1,
  "styles": {...}, "html": "..."}`.
- `poster.spmdeck`: the poster, a presentation with one page of a poster size (see the README of Presentations
  for the format; items copied from the abstract carry `"from_abstract"`).
- `media/`: figures, used by both.

The abstract's `html` is a list of blocks, nothing else:

- paragraphs `<p data-role="title | authors | affiliation | heading | body | caption | references | note">`; the
  role gives the look (title 14 pt bold centred, body 11 pt justified, caption 9 pt, references 10 pt …); inline
  `style` only for what differs (`font-size: 12pt`, `text-align: center`, `line-height`, `margin-top` …);
- inline: `<b> <i> <u> <s> <sub> <sup> <a href> <span style="color | background-color | font-family | font-size">`
  and `<br>`;
- lists `<ul> <ol> <li>`, tables `<table><tr><td>`, `<hr>`, a page break `<div class="ab-pagebreak"></div>`;
- a figure: `<figure class="ab-fig" data-wrap="left | right | center | none" style="width: 45%"><img
  data-media="media/name.png" alt=""><figcaption>Figure 1. …</figcaption></figure>` (left and right: the text
  flows around it); without a picture yet: `class="ab-fig placeholder"` and `<div class="ab-ph">…</div>`;
- a formula: `<span class="ab-math" data-latex="E = mc^2">…</span>` (the page draws it).

Rules for agents: read `abstract.json` first and change only what was asked; keep the user's wording, numbers,
names and references exactly, never invent results or citations; respect `page_limit` (say so when a change makes
the abstract longer than the limit); write valid JSON (the page reloads the file as soon as it changes); copy
pictures into `media/` and refer to them by their relative path.
"""


class PosterError(ValueError):
    pass


# ============================================================================ folders
def root(conf: dict | None = None) -> Path:
    return settings.posters_root(conf)


def template_folder(kind: str, conf: dict | None = None) -> Path:
    """The user's templates (``<documents>/Templates/Abstracts`` or ``…/Posters``), seeded once with Mona's own."""
    folder = settings.templates_root(conf) / ('Abstracts' if kind == 'abstract' else 'Posters')
    if not folder.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
        source = BUNDLED / ('abstract_templates' if kind == 'abstract' else 'poster_templates')
        if source.is_dir():
            for entry in source.iterdir():
                if entry.is_dir():
                    shutil.copytree(entry, folder / entry.name, dirs_exist_ok=True)
                else:
                    shutil.copy2(entry, folder / entry.name)
    return folder


def ensure(conf: dict | None = None) -> Path:
    folder = root(conf)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        guide = folder / 'README.md'
        if not guide.exists():
            guide.write_text(GUIDE, encoding='utf8')
        template_folder('abstract', conf)
        template_folder('poster', conf)
    except OSError:
        pass
    return folder


def project_dir(project: str, conf: dict | None = None) -> Path:
    """The folder of a project given by its name (or its path), always inside the posters folder."""
    base = root(conf).resolve()
    text = str(project or '').strip()
    if not text:
        raise KeyError('no such project')
    candidate = Path(text)
    folder = (candidate if candidate.is_absolute() else base / text).resolve()
    if folder == base or not folder.is_relative_to(base) or folder.parent != base or folder.name.startswith('.'):
        raise PermissionError('This is not one of your poster projects')
    if not folder.is_dir():
        raise KeyError('no such project')
    return folder


def _inside(folder: Path, rel: str) -> Path:
    rel = str(rel or '').replace('\\', '/').lstrip('/')
    target = (folder / rel).resolve()
    if not rel or not target.is_relative_to(folder.resolve()):
        raise PermissionError('The path must stay inside the project')
    return target


def _read_json(file: Path) -> dict:
    try:
        data = json.loads(file.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(file: Path, data: dict):
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name('.' + file.name + '.tmp')
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n', encoding='utf8')
    os.replace(temp, file)


# ============================================================================ projects
def poster_file(folder: Path) -> Path:
    named = folder / POSTER_FILE
    if named.is_file():
        return named
    found = sorted(folder.glob('*' + deck_model.SUFFIX))
    return found[0] if found else named


def export_stem(folder: Path, meta: dict | None = None) -> str:
    """The file name (without extension) an exported abstract is proposed under."""
    meta = meta if meta is not None else _read_json(folder / PROJECT_FILE)
    return safe_folder_name(str(meta.get('title') or folder.name))[:80] + ' - abstract'


def project_info(folder: Path) -> dict:
    meta = _read_json(folder / PROJECT_FILE)
    abstract = folder / ABSTRACT_FILE
    poster = poster_file(folder)
    times = [p.stat().st_mtime for p in (folder / PROJECT_FILE, abstract, poster) if p.is_file()]
    out = {'id': folder.name, 'path': str(folder), 'title': str(meta.get('title') or folder.name),
           'event': str(meta.get('event') or ''), 'deadline': str(meta.get('deadline') or ''),
           'status': meta.get('status') if meta.get('status') in STATUSES else 'draft',
           'notes': str(meta.get('notes') or ''), 'created': float(meta.get('created') or 0) or (min(times) if times else 0),
           'modified': max(times) if times else folder.stat().st_mtime, 'abstract': None, 'poster': None,
           'export_stem': export_stem(folder, meta)}
    if abstract.is_file():
        doc = _read_json(abstract)
        text = ' '.join(richdoc.run_text(b['runs']) for b in richdoc.parse(doc.get('html', ''), doc)
                        if b['type'] == 'para' and b.get('role') != 'note')
        out['abstract'] = {'modified': abstract.stat().st_mtime, 'words': len(text.split()),
                           'page_limit': int(doc.get('page_limit') or 0), 'title': str(doc.get('title') or ''),
                           'has_figures': 'data-media="' in str(doc.get('html') or '')}
    if poster.is_file():
        deck = _read_json(poster)
        out['poster'] = {'path': str(poster), 'modified': poster.stat().st_mtime, 'size': str(deck.get('size') or '')}
    media = folder / deck_model.MEDIA
    out['figures'] = sum(1 for f in media.iterdir() if f.is_file()) if media.is_dir() else 0
    return out


def list_projects(conf: dict | None = None) -> list[dict]:
    folder = ensure(conf)
    out = []
    for entry in folder.iterdir():
        if entry.is_dir() and not entry.name.startswith('.'):
            if (entry / PROJECT_FILE).is_file() or (entry / ABSTRACT_FILE).is_file() or poster_file(entry).is_file():
                out.append(project_info(entry))
    return sorted(out, key=lambda p: -p['modified'])


def create_project(title: str, event: str = '', deadline: str = '', conf: dict | None = None) -> Path:
    base = ensure(conf)
    title = re.sub(r'\s+', ' ', str(title or '')).strip()[:200] or 'Untitled'
    folder = unique_folder(base, title)
    (folder / deck_model.MEDIA).mkdir(parents=True)
    _write_json(folder / PROJECT_FILE, {'format': PROJECT_FORMAT, 'title': title, 'event': str(event or '')[:200],
                                        'deadline': _date(deadline), 'status': 'draft', 'notes': '',
                                        'created': time.time()})
    return folder


def _date(value) -> str:
    text = str(value or '').strip()
    return text if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text) else ''


def update_project(folder: Path, changes: dict) -> dict:
    meta = _read_json(folder / PROJECT_FILE) or {'format': PROJECT_FORMAT, 'created': time.time()}
    if 'title' in changes:
        meta['title'] = re.sub(r'\s+', ' ', str(changes['title'] or '')).strip()[:200] or meta.get('title') or folder.name
    if 'event' in changes:
        meta['event'] = str(changes['event'] or '')[:200]
    if 'deadline' in changes:
        meta['deadline'] = _date(changes['deadline'])
    if 'status' in changes and changes['status'] in STATUSES:
        meta['status'] = changes['status']
    if 'notes' in changes:
        meta['notes'] = str(changes['notes'] or '')[:20000]
    _write_json(folder / PROJECT_FILE, meta)
    return project_info(folder)


def delete_project(folder: Path) -> Path:
    """Projects are not destroyed: the folder moves to ``.trash`` beside the others (empty it by hand)."""
    trash = folder.parent / '.trash'
    trash.mkdir(exist_ok=True)
    target = trash / f'{folder.name} {time.strftime("%Y-%m-%d %H%M%S")}'
    shutil.move(str(folder), str(target))
    return target


def duplicate_project(folder: Path, title: str) -> Path:
    meta = _read_json(folder / PROJECT_FILE)
    title = re.sub(r'\s+', ' ', str(title or '')).strip()[:200] or (str(meta.get('title') or folder.name) + ' (copy)')
    target = unique_folder(folder.parent, title)
    shutil.copytree(folder, target, ignore=shutil.ignore_patterns('.*.tmp', '.spm_render'))
    meta.update(format=PROJECT_FORMAT, title=title, status='draft', created=time.time())
    _write_json(target / PROJECT_FILE, meta)
    return target


def project_zip(folder: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        for file in sorted(folder.rglob('*')):
            if file.is_file() and not file.name.startswith('.'):
                z.write(file, f'{folder.name}/{file.relative_to(folder).as_posix()}')
    return buffer.getvalue()


# ============================================================================ media
def add_media(folder: Path, name: str, data: bytes) -> dict:
    if len(data) > MAX_MEDIA:
        raise PosterError('This file is too large for a figure')
    name = Path(name or 'figure.png').name
    suffix = Path(name).suffix.lower()
    if suffix not in ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.bmp', '.pdf'):
        raise PosterError('A figure is a picture (PNG, JPG, SVG, GIF, WebP) or a PDF')
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / name
        source.write_bytes(data)
        if suffix == '.pdf':
            from . import render
            png = source.with_suffix('.png')
            if not render.pdf_to_png(source, png):
                raise PosterError('This PDF cannot be turned into a picture here (install poppler-utils or '
                                  'PyMuPDF on the computer where Mona runs)')
            source = png
        rel = deck_model.add_media(folder, source)
    width, height = picture_size(folder / rel)
    return {'src': rel, 'width': width, 'height': height}


def media(folder: Path, rel: str) -> tuple[bytes, str]:
    target = _inside(folder, rel)
    if not target.is_file() or target.parent.name != deck_model.MEDIA:
        raise KeyError('no such file')
    return target.read_bytes(), mimetypes.guess_type(target.name)[0] or 'application/octet-stream'


def picture_size(file: Path) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(file) as im:
            return im.size
    except Exception:
        pass
    try:                                                   # an SVG: its viewBox or width and height
        head = file.read_text(encoding='utf8', errors='replace')[:4000]
        box = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"', head)
        if box:
            return round(float(box.group(1))), round(float(box.group(2)))
        w, h = re.search(r'\bwidth="([\d.]+)', head), re.search(r'\bheight="([\d.]+)', head)
        if w and h:
            return round(float(w.group(1))), round(float(h.group(1)))
    except (OSError, ValueError):
        pass
    return 0, 0


def image_resolver(folder: Path | None):
    """``resolve(src, data) -> (bytes, width_px, height_px, 'png' | 'jpeg') | None`` for the exports: a file of
    ``media/`` or a picture carried in the HTML, as PNG or JPEG (other kinds are converted when that is possible)."""
    cache: dict = {}

    def convert(raw: bytes, hint: str):
        try:
            from PIL import Image
            with Image.open(io.BytesIO(raw)) as im:
                kind = (im.format or '').lower()
                if kind in ('png', 'jpeg'):
                    return raw, im.width, im.height, kind
                out = io.BytesIO()
                im.convert('RGBA').save(out, 'PNG')
                return out.getvalue(), im.width, im.height, 'png'
        except Exception:
            pass
        if hint == 'svg' or raw.lstrip()[:5] in (b'<?xml', b'<svg '):
            try:
                import pymupdf
                doc = pymupdf.open(stream=raw, filetype='svg')
                pix = doc[0].get_pixmap(dpi=300, alpha=True)
                return pix.tobytes('png'), pix.width, pix.height, 'png'
            except Exception:
                return None
        return None

    def resolve(src, data):
        key = src or data
        if not key:
            return None
        if key not in cache:
            got = None
            try:
                if src and folder is not None:
                    file = _inside(folder, src)
                    if file.is_file() and file.stat().st_size <= MAX_MEDIA:
                        got = convert(file.read_bytes(), file.suffix.lower().lstrip('.'))
                elif data and data.startswith('data:image/'):
                    head, _, body = data.partition(',')
                    got = convert(base64.b64decode(body), 'svg' if 'svg' in head else '')
            except (OSError, ValueError, PermissionError):
                got = None
            cache[key] = got
        return cache[key]
    return resolve


# ============================================================================ abstracts
def blank_abstract(title: str = '') -> dict:
    return {'format': richdoc.FORMAT, 'title': title, 'page': dict(richdoc.DEFAULT_PAGE), 'page_limit': 1,
            'styles': {}, 'html': f'<p data-role="title">{escape(title or "Title")}</p><p data-role="body"><br></p>'}


def normalise_abstract(doc: dict) -> dict:
    if not isinstance(doc, dict):
        raise PosterError('Not an abstract')
    box = richdoc.page_box(doc.get('page'))
    page = doc.get('page') if isinstance(doc.get('page'), dict) else {}
    try:
        limit = max(0, min(50, int(doc.get('page_limit') or 0)))
    except (TypeError, ValueError):
        limit = 1
    styles = {}
    for role, props in (doc.get('styles') or {}).items() if isinstance(doc.get('styles'), dict) else ():
        if role in richdoc.ROLE_STYLES and isinstance(props, dict):
            kept = {k: str(v) for k, v in props.items() if k in richdoc.ALLOWED_STYLE and isinstance(v, (str, int, float))
                    and not richdoc.BAD_VALUE.search(str(v))}
            if kept:
                styles[role] = kept
    return {'format': richdoc.FORMAT, 'title': str(doc.get('title') or '')[:300],
            'page': {'size': page.get('size') if page.get('size') in richdoc.PAGE_SIZES else 'A4',
                     'orientation': 'landscape' if page.get('orientation') == 'landscape' else 'portrait',
                     'margins_mm': box['margins']},
            'page_limit': limit, 'styles': styles, 'html': richdoc.sanitize(doc.get('html', ''))}


def load_abstract(folder: Path) -> dict:
    file = folder / ABSTRACT_FILE
    if not file.is_file():
        raise KeyError('This project has no abstract yet')
    return normalise_abstract(_read_json(file))


def save_abstract(folder: Path, doc: dict, base_mtime=None) -> dict:
    file = folder / ABSTRACT_FILE
    clean = normalise_abstract(doc)
    if base_mtime and file.is_file() and abs(file.stat().st_mtime - float(base_mtime)) > 0.001:
        current = load_abstract(folder)
        if json.dumps(current, sort_keys=True) != json.dumps(clean, sort_keys=True):
            return {'conflict': True, 'abstract': current, 'mtime': file.stat().st_mtime}
    clean['title'] = abstract_title(clean) or str(_read_json(folder / PROJECT_FILE).get('title') or folder.name)
    _write_json(file, clean)
    return {'mtime': file.stat().st_mtime}


def abstract_title(doc: dict) -> str:
    got = richdoc.parts(doc.get('html', ''), doc)['title']
    return richdoc.run_text(got['runs']).strip()[:300] if got else ''


def create_abstract(folder: Path, template: str = '', conf: dict | None = None, title: str = '') -> dict:
    """The abstract of a project from a template (its pictures copied into the project's ``media/``)."""
    doc = None
    if template and template != '(none)':
        found = find_template('abstract', template, conf)
        if found is not None:
            data = load_abstract_template(found['path'])
            doc = {'title': '', 'page': data.get('page'), 'page_limit': data.get('page_limit', 1),
                   'styles': data.get('styles') or {}, 'html': data.get('html', '')}
            base = Path(found['path'])
            source = (base if base.is_dir() else base.parent) / deck_model.MEDIA
            if base.is_dir() and source.is_dir():
                for file in source.iterdir():
                    if file.is_file():
                        (folder / deck_model.MEDIA).mkdir(exist_ok=True)
                        shutil.copy2(file, folder / deck_model.MEDIA / file.name)
    if doc is None:
        doc = blank_abstract(title)
    save_abstract(folder, doc)
    return load_abstract(folder)


# ============================================================================ templates
def _template_entry(kind: str, path: Path) -> dict | None:
    try:
        if kind == 'abstract':
            data = load_abstract_template(path)
            extra = {'page': data.get('page', {}).get('size', 'A4'), 'page_limit': data.get('page_limit', 0)}
        else:
            from . import templates
            data = templates.validate_slides(path)
            extra = {'size': data.get('size', ''), 'layout': bool(data.get('slides'))}
    except (ValueError, OSError):
        return None
    return {'kind': kind, 'name': path.name, 'label': str(data.get('name') or path.stem.replace('_', ' ')),
            'description': str(data.get('description') or ''), 'path': str(path), **extra}


def list_templates(kind: str, conf: dict | None = None) -> list[dict]:
    out = []
    for entry in sorted(template_folder(kind, conf).iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith('.') or entry.name.lower() == 'readme.md':
            continue
        if entry.is_dir() or entry.suffix.lower() == '.json':
            info = _template_entry(kind, entry)
            if info:
                out.append(info)
    return out


def find_template(kind: str, name: str, conf: dict | None = None) -> dict | None:
    wanted = str(name or '').lower()
    for item in list_templates(kind, conf):
        if wanted in (item['name'].lower(), item['label'].lower(), Path(item['name']).stem.lower()):
            return item
    return None


def load_abstract_template(path) -> dict:
    path = Path(path)
    file = path / 'template.json' if path.is_dir() else path
    data = _read_json(file)
    if data.get('format') != TEMPLATE_FORMAT or not isinstance(data.get('html'), str):
        raise PosterError(f'{path.name} is not an abstract template (format {TEMPLATE_FORMAT})')
    return data


def _template_target(kind: str, name: str, conf: dict | None, folder: bool) -> Path:
    stem = re.sub(r'[^A-Za-z0-9_\- ]+', '', str(name or '')).strip().replace(' ', '_')[:80] or 'Template'
    base = template_folder(kind, conf)
    target = base / (stem if folder else stem + '.json')
    n = 2
    while target.exists():
        target = base / (f'{stem}_{n}' if folder else f'{stem}_{n}.json')
        n += 1
    return target


def save_abstract_template(doc: dict, name: str, description: str = '', media_root: Path | None = None,
                           conf: dict | None = None) -> Path:
    clean = normalise_abstract(doc)
    data = {'format': TEMPLATE_FORMAT, 'name': str(name or 'Template')[:120], 'description': str(description or '')[:400],
            'page': clean['page'], 'page_limit': clean['page_limit'], 'styles': clean['styles'], 'html': clean['html']}
    used = sorted(set(re.findall(r'data-media="(media/[^"]+)"', clean['html'])))
    files = [(rel, (media_root / rel)) for rel in used] if media_root is not None else []
    files = [(rel, f) for rel, f in files if f.is_file()]
    if files:
        target = _template_target('abstract', name, conf, True)
        (target / deck_model.MEDIA).mkdir(parents=True)
        for rel, file in files:
            shutil.copy2(file, target / rel)
        _write_json(target / 'template.json', data)
        return target
    target = _template_target('abstract', name, conf, False)
    _write_json(target, data)
    return target


def save_poster_template(deck: dict, name: str, description: str = '', media_root: Path | None = None,
                         include_layout: bool = True, conf: dict | None = None) -> Path:
    from . import templates
    deck = deck_model.validate(deck)
    data = {'format': templates.SLIDES_FORMAT, 'name': str(name or 'Template')[:120],
            'description': str(description or '')[:400], 'size': deck['size'], 'theme': dict(deck['theme']),
            'slides': deck['slides'][:1] if include_layout else []}
    refs = {data['theme'].get('background_image', '')}
    for slide in data['slides']:
        refs.add(slide.get('background_image', ''))
        refs |= {i.get('src', '') for i in slide['items']}
    files = [(rel, media_root / rel) for rel in sorted(filter(None, refs))] if media_root is not None else []
    files = [(rel, f) for rel, f in files if f.is_file()]
    if files:
        target = _template_target('poster', name, conf, True)
        target.mkdir(parents=True)
        for rel, file in files:
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target / rel)
        _write_json(target / 'template.json', data)
        return target
    target = _template_target('poster', name, conf, False)
    _write_json(target, data)
    return target


def delete_template(kind: str, name: str, conf: dict | None = None):
    base = template_folder(kind, conf).resolve()
    target = (base / Path(str(name)).name).resolve()
    if target.parent != base or not target.exists():
        raise KeyError('no such template')
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


# ============================================================================ import
def _html_body(text: str) -> str:
    m = re.search(r'<body[^>]*>(.*)</body>', text, re.S | re.I)
    return m.group(1) if m else text


def _inline_md(text: str) -> str:
    text = escape(text, quote=False)
    text = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'(?<![*\w])\*([^*\s][^*]*)\*', r'<i>\1</i>', text)
    text = re.sub(r'(?<![_\w])_([^_\s][^_]*)_(?!\w)', r'<i>\1</i>', text)
    text = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', r'<a href="\2">\1</a>', text)
    return text


def text_to_html(text: str, markdown: bool = False) -> str:
    """Plain text or Markdown as an abstract: the first line is the title, blank lines separate paragraphs."""
    out, para, items, kind = [], [], [], ''
    seen_title = False
    inline = _inline_md if markdown else (lambda t: escape(t, quote=False))

    def flush():
        nonlocal para, items, kind, seen_title
        if para:
            role = 'body' if seen_title else 'title'
            seen_title = True
            out.append(f'<p data-role="{role}">' + '<br>'.join(inline(line) for line in para) + '</p>')
            para = []
        if items:
            out.append(f'<{kind}>' + ''.join(f'<li>{inline(i)}</li>' for i in items) + f'</{kind}>')
            items, kind = [], ''
    for raw in str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = raw.strip()
        if not line:
            flush()
            continue
        heading = re.match(r'^(#{1,4})\s+(.*)$', line) if markdown else None
        bullet = re.match(r'^(?:[-*+]|(\d+)[.)])\s+(.*)$', line) if markdown else None
        if heading:
            flush()
            role = 'title' if len(heading.group(1)) == 1 and not seen_title else 'heading'
            seen_title = True
            out.append(f'<p data-role="{role}">{inline(heading.group(2))}</p>')
        elif bullet:
            wanted = 'ol' if bullet.group(1) else 'ul'
            if para or (items and kind != wanted):
                flush()
            kind = wanted
            items.append(bullet.group(2))
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return ''.join(out)


def _data_pictures(html: str) -> tuple[str, dict]:
    """Pictures carried inside an HTML file become files of ``media/`` (formulas keep theirs)."""
    files: dict[str, bytes] = {}

    def repl(match):
        kind, body = match.group(1), match.group(2)
        try:
            raw = base64.b64decode(body)
        except ValueError:
            return match.group(0)
        name = f'figure{len(files) + 1}.{ {"jpeg": "jpg", "svg+xml": "svg"}.get(kind, kind) }'
        files[name] = raw
        return f'<img data-media="media/{name}"'
    html = re.sub(r'<img src="data:image/(png|jpeg|gif|svg\+xml);base64,([A-Za-z0-9+/=]+)"', repl, html)
    return html, files


def read_document(data: bytes, name: str) -> dict:
    """An abstract from a file: ``{'html', 'page', 'styles', 'media': {name: bytes}, 'title', 'page_limit'}``."""
    suffix = Path(name or '').suffix.lower()
    if suffix == '.docx' or data[:4] == b'PK\x03\x04' and suffix not in ('.zip', '.odt', '.pptx'):
        try:
            got = docx_io.read_docx(data)
        except docx_io.DocxError as exc:
            raise PosterError(str(exc)) from exc
        return {**got, 'page_limit': 0}
    if suffix in ('.doc', '.odt', '.pdf', '.rtf', '.pages'):
        raise PosterError(f'A {suffix} file cannot be read here. Save it as .docx in the program that made it, '
                          'and import that file.')
    if suffix == '.json':
        doc = json.loads(data.decode('utf8', errors='replace'))
        if not isinstance(doc, dict) or doc.get('format') not in (TEMPLATE_FORMAT, richdoc.FORMAT):
            raise PosterError('This .json file is not an abstract or an abstract template of Mona')
        clean = normalise_abstract(doc)
        return {'html': clean['html'], 'page': clean['page'], 'styles': clean['styles'], 'media': {},
                'title': str(doc.get('name') or doc.get('title') or ''), 'page_limit': clean['page_limit']}
    text = data.decode('utf8', errors='replace')
    if suffix in ('.html', '.htm') or re.match(r'\s*<(!doctype|html|p|div|h1)\b', text, re.I):
        clean = richdoc.sanitize(_html_body(text))
        clean, files = _data_pictures(clean)
        if not re.search(r'data-role=', clean):
            clean = _guess_roles(clean)
        title = re.search(r'<title[^>]*>(.*?)</title>', text, re.S | re.I)
        return {'html': clean, 'page': dict(richdoc.DEFAULT_PAGE), 'styles': {}, 'media': files,
                'title': re.sub(r'\s+', ' ', title.group(1)).strip()[:200] if title else '', 'page_limit': 0}
    if suffix in ('.md', '.markdown', '.txt', ''):
        html = text_to_html(text, markdown=suffix != '.txt')
        return {'html': html, 'page': dict(richdoc.DEFAULT_PAGE), 'styles': {}, 'media': {}, 'title': '',
                'page_limit': 0}
    raise PosterError(f'A {suffix} file cannot be imported as an abstract (use .docx, .html, .md or .txt)')


def _guess_roles(html: str) -> str:
    """An HTML file from elsewhere: the first paragraph or heading is the title."""
    return re.sub(r'<(p|h1|h2)(\s[^>]*)?>', lambda m: f'<p data-role="title"{m.group(2) or ""}>', html, count=1) \
        if not re.search(r'<h1\b', html) else re.sub(r'<h1(\s[^>]*)?>(.*?)</h1>',
                                                     lambda m: f'<p data-role="title"{m.group(1) or ""}>{m.group(2)}</p>',
                                                     html, count=1, flags=re.S)


def store_document(folder: Path, got: dict) -> dict:
    """Write an imported document into a project (pictures into ``media/`` under names that are free)."""
    html = got['html']
    media_dir = folder / deck_model.MEDIA
    media_dir.mkdir(parents=True, exist_ok=True)
    for name, raw in (got.get('media') or {}).items():
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / Path(name).name
            source.write_bytes(raw)
            rel = deck_model.add_media(folder, source)
        if rel != 'media/' + name:
            html = html.replace(f'data-media="media/{name}"', f'data-media="{rel}"')
    doc = {'title': got.get('title', ''), 'page': got.get('page'), 'page_limit': got.get('page_limit', 0),
           'styles': got.get('styles') or {}, 'html': html}
    save_abstract(folder, doc)
    return load_abstract(folder)


def import_poster(data: bytes, name: str, target_root: Path) -> Path:
    """A poster from a ``.pptx`` file or an exported deck: a deck project folder in ``target_root``."""
    suffix = Path(name or '').suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / (Path(name or 'poster').name)
        source.write_bytes(data)
        if suffix == '.pptx':
            from .pptx_io import PptxUnavailable, import_pptx
            try:
                file = import_pptx(source, target_root)
                from pptx import Presentation
                prs = Presentation(str(source))
                ratio = prs.slide_height / prs.slide_width
            except PptxUnavailable as exc:
                raise PosterError(str(exc)) from exc
            raw = _read_json(file)
            best = min(settings.ALL_SIZES, key=lambda k: abs(settings.ALL_SIZES[k][1] / 960.0 - ratio))
            raw['size'] = best
            raw['theme'] = {**(raw.get('theme') or {}), 'slide_numbers': False}
            file.write_text(json.dumps(raw, indent=1, ensure_ascii=False) + '\n', encoding='utf8')
        elif suffix == deck_model.SUFFIX:
            folder = unique_folder(target_root, Path(name).stem)
            (folder / deck_model.MEDIA).mkdir(parents=True)
            file = folder / (folder.name + deck_model.SUFFIX)
            shutil.copy2(source, file)
            deck_model.load(file)
        else:
            try:
                file = deck_model.import_zip(source, target_root)
            except (deck_model.DeckError, zipfile.BadZipFile) as exc:
                raise PosterError('This archive holds no poster (a .spmdeck file)') from exc
    return file


# ============================================================================ export
def export_abstract(folder: Path, fmt: str) -> tuple[bytes, str, str, dict]:
    """``(data, file name, mime type, info)`` of the abstract in ``fmt`` (see :data:`EXPORTS`)."""
    if fmt not in EXPORTS:
        raise PosterError('Unknown format: ' + str(fmt))
    doc = load_abstract(folder)
    meta = _read_json(folder / PROJECT_FILE)
    title = doc.get('title') or str(meta.get('title') or folder.name)
    stem = export_stem(folder, meta)
    mime = EXPORTS[fmt][1]
    info: dict = {'page_limit': doc['page_limit']}
    resolve = image_resolver(folder)

    def media_file(rel):
        try:
            return media(folder, rel)
        except (KeyError, PermissionError, OSError):
            return None
    if fmt in ('html', 'pdf'):
        if fmt == 'html':
            page = richdoc.standalone_html(doc['html'], doc, media_file, title)
            return page.encode('utf8'), stem + '.html', mime, info
        from ..newspaper import render as pdf_render
        from . import fonts
        # 0.22: the PDF is typeset with the very font files the editor shows (the fonts of the computer where Mona
        # runs, or the ones added to Mona), embedded in the file; a font that is missing is named, never swapped
        # silently
        families = richdoc.doc_families(doc)
        info['fonts'] = fonts.report(families)
        embed = pdf_render.renderer_name() == 'chromium'
        page = richdoc.standalone_html(doc['html'], doc, media_file, title,
                                       fonts.face_css(families, embed=embed, actual=True))
        page = fonts.rename_families(page, fonts.actual_names(families))
        try:
            pdf = pdf_render.render_pdf(page, doc['page']['size'])
        except RuntimeError as exc:
            raise PosterError('No PDF renderer on the computer where Mona runs (install it with: pip install '
                              'weasyprint). Until then, print from a browser and choose "Save as PDF", or export '
                              'another format.') from exc
        info['pages'] = pdf_render.count_pages(pdf)
        return pdf, stem + '.pdf', mime, info
    blocks = richdoc.parse(doc['html'], doc)
    figures = sorted({b['src'] for b in blocks if b['type'] == 'figure' and b.get('src')})
    if fmt in ('docx', 'odt', 'rtf'):                       # these carry the pictures inside: say what could not go in
        info['warnings'] = _picture_warnings(blocks, resolve)
    if fmt == 'docx':
        return docx_io.write_docx(blocks, {**doc, 'title': title}, resolve), stem + '.docx', mime, info
    if fmt == 'odt':
        return odt_io.write_odt(blocks, {**doc, 'title': title}, resolve), stem + '.odt', mime, info
    if fmt == 'rtf':
        return richdoc.to_rtf(blocks, doc, resolve), stem + '.rtf', mime, info
    if fmt == 'txt':
        return richdoc.to_text(blocks).encode('utf8'), stem + '.txt', mime, info
    text = richdoc.to_markdown(blocks, doc) if fmt == 'md' else richdoc.to_latex(blocks, doc)
    if not figures:
        return text.encode('utf8'), f'{stem}.{fmt}', mime, info
    buffer = io.BytesIO()                                   # with figures: the file and its media/ in one archive
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(f'{stem}/{"abstract" if fmt == "md" else "main"}.{fmt}', text.encode('utf8'))
        for rel in figures:
            got = media_file(rel)
            if got:
                z.writestr(f'{stem}/{rel}', got[0])
    info['archive'] = True
    return buffer.getvalue(), f'{stem} ({fmt}).zip', 'application/zip', info


def _picture_warnings(blocks: list, resolve) -> list[str]:
    missing, formulas = [], 0
    for block in richdoc._walk(blocks):
        if block['type'] == 'figure' and (block.get('src') or block.get('data')):
            if resolve(block.get('src'), block.get('data')) is None:
                missing.append(Path(block.get('src') or 'a pasted picture').name)
        elif block['type'] == 'para':
            for run in block['runs']:
                if run.get('img') and resolve(run['img'], run.get('data')) is None:
                    missing.append(Path(run['img']).name)
                if run.get('math') is not None and (not run.get('data') or resolve(None, run['data']) is None):
                    formulas += 1
    out = []
    if missing:
        out.append('Not in the file (the picture is missing or of a kind that cannot be converted here; use PNG or '
                   'JPG): ' + ', '.join(sorted(set(missing))))
    if formulas:
        out.append(f'{formulas} formula{"s" if formulas > 1 else ""} written as LaTeX text (no picture of '
                   f'{"them" if formulas > 1 else "it"} could be made on the computer where Mona runs).')
    return out


# ============================================================================ abstract → poster
def _is_dark(color: str) -> bool:
    c = richdoc.to_hex(color) or '#FFFFFF'
    r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 140


def _runs_html(paras: list, *, size: float, color: str, font: str, bold: bool = False, italic: bool = False,
               align: str = 'left', gap: float = 0.0) -> str:
    """Paragraphs of the abstract as the rich text of a poster box (bold, italic, sub and superscript kept)."""
    out = []
    for i, para in enumerate(paras):
        inner = []
        for r in para['runs']:
            if r.get('br'):
                inner.append('<br>')
                continue
            if r.get('math') is not None:
                inner.append('<i>' + escape(r['math']) + '</i>')
                continue
            if 'text' not in r:
                continue
            text = escape(r['text'], quote=False)
            if r.get('sup'):
                text = f'<sup>{text}</sup>'
            elif r.get('sub'):
                text = f'<sub>{text}</sub>'
            if r.get('b') and not bold and para.get('role') not in ('title', 'heading'):
                text = f'<b>{text}</b>'
            if r.get('i') and not italic and para.get('role') != 'affiliation':
                text = f'<i>{text}</i>'
            if r.get('u'):
                text = f'<u>{text}</u>'
            inner.append(text)
        info = para.get('list')
        prefix = (f"{info['n']}. " if info['kind'] == 'ol' else '• ') if info else ''
        margin = f'{gap:g}pt 0 0 0' if i and gap else '0'
        out.append(f'<p align="{align}" style="margin:{margin}; font-family:\'{font}\'; font-size:{size:g}pt; '
                   f'font-weight:{600 if bold else 400}; font-style:{"italic" if italic else "normal"}; '
                   f'color:{color};">{prefix}{"".join(inner) or "&nbsp;"}</p>')
    return ''.join(out)


def _plain_html(text: str, *, size: float, color: str, font: str, bold: bool = False, align: str = 'left') -> str:
    return deck_model.text_html(text, size=size, color=color, font=font, bold=bold, align=align)


def _text_height(paras: list, width: float, size: float, gap: float = 0.0) -> float:
    """A guess of the height a text needs in a box ``width`` wide (the editor lets the user adjust it)."""
    per_line = max(8.0, width / (size * 1.333 * 0.47))
    lines = 0
    for para in paras:
        text = richdoc.run_text(para['runs']) if isinstance(para, dict) else str(para)
        lines += sum(max(1, math.ceil(len(part) / per_line)) for part in text.split('\n'))
    return lines * size * 1.333 * 1.22 + gap * 1.333 * max(0, len(paras) - 1) + 14


def poster_items(parts: dict, theme: dict, size: tuple[float, float], folder: Path | None, title: str = '') -> list:
    """The items of a poster made from an abstract: a header (title, authors, affiliations), then columns with the
    abstract's text, its figures with their captions, empty sections to fill in, and the references."""
    t = {**deck_model.DEFAULT_THEME, **(theme or {})}
    w, h = size
    landscape = w > h * 1.05
    m, gutter = 30.0, 24.0
    tf, bf = t['title_font'], t['body_font']
    ts, bs = float(t['title_size']), float(t['body_size'])
    text_color, muted, accent = t['text_color'], t['muted_color'], t['accent_color']
    band = t.get('title_bar_color') or accent
    on_band = '#FFFFFF' if _is_dark(band) else '#111111'
    items = []

    def add(kind, x, y, width, height, tag='', **props):
        item = deck_model.make_item(kind, x, y, width, height, **props)
        if tag:
            item['from_abstract'] = tag
        items.append(item)
        return item

    # ---- header
    title_para = parts.get('title') or {'runs': [{'text': title or 'Poster title'}], 'role': 'title'}
    inner = w - 2 * m
    title_h = _text_height([title_para], inner, ts) + 4
    authors = parts.get('authors') or [{'runs': [{'text': 'Authors'}], 'role': 'authors'}]
    affiliations = parts.get('affiliations') or [{'runs': [{'text': 'Affiliation'}], 'role': 'affiliation'}]
    authors_h = _text_height(authors, inner, bs * 1.35)
    aff_h = _text_height(affiliations, inner, bs * 1.1)
    head_h = 22 + title_h + authors_h + aff_h + 14
    add('shape', 0, 0, w, head_h, shape='rect', fill_color=band, radius=0, locked=True)
    add('text', m, 22, inner, title_h, 'title', role='title',
        html=_runs_html([title_para], size=ts, color=on_band, font=tf, bold=True, align='center'))
    add('text', m, 22 + title_h, inner, authors_h, 'authors', role='subtitle',
        html=_runs_html(authors, size=bs * 1.35, color=on_band, font=bf, align='center'))
    add('text', m, 22 + title_h + authors_h, inner, aff_h, 'affiliations', role='subtitle',
        html=_runs_html(affiliations, size=bs * 1.1, color=on_band, font=bf, italic=True, align='center'))

    # ---- columns
    columns = 3 if landscape else 2
    col_w = (w - 2 * m - (columns - 1) * gutter) / columns
    top = head_h + 22
    bottom = h - 46
    ys = [top] * columns

    def heading(col, text):
        x = m + col * (col_w + gutter)
        add('text', x, ys[col], col_w, bs * 1.55 * 1.333 + 12, role='caption',
            html=_plain_html(text, size=bs * 1.55, color=accent, font=tf, bold=True))
        ys[col] += bs * 1.55 * 1.333 + 12
        add('shape', x, ys[col], col_w, 2, shape='rect', fill_color=accent, radius=1)
        ys[col] += 10

    def body(col, paras, tag='', size_=None, height=None, placeholder=''):
        x = m + col * (col_w + gutter)
        size_ = size_ or bs
        if placeholder:
            html = _plain_html(placeholder, size=size_, color=muted, font=bf)
            hgt = height or 120
        else:
            html = _runs_html(paras, size=size_, color=text_color, font=bf, align='justify', gap=size_ * 0.5)
            hgt = height or _text_height(paras, col_w - 12, size_, size_ * 0.5)
        add('text', x, ys[col], col_w, hgt, tag, role='body', html=html)
        ys[col] += hgt + 18

    text_paras = [b for b in parts.get('body', []) if b['type'] == 'para']
    heading(0, 'Abstract')
    if text_paras:
        body(0, text_paras, 'text')
    else:
        body(0, [], 'text', placeholder='The text of the abstract')
    figure_col = 1
    figures = parts.get('figures') or []
    if figures:
        heading(figure_col, 'Results')
    for n, figure in enumerate(figures, 1):
        x = m + figure_col * (col_w + gutter)
        fw, fh = (0, 0)
        if figure.get('src') and folder is not None:
            fw, fh = picture_size(folder / figure['src'])
        ratio = (fh / fw) if fw and fh else 0.75
        height = min(col_w * ratio, max(120.0, (bottom - top) * 0.42))
        width = height / ratio
        add('image', x + (col_w - width) / 2, ys[figure_col], width, height, f'figure:{n}', src=figure.get('src', ''))
        ys[figure_col] += height + 6
        if figure.get('caption'):
            cap_h = _text_height([figure['caption']], col_w, bs * 0.82)
            add('text', x, ys[figure_col], col_w, cap_h, f'caption:{n}', role='caption',
                html=_runs_html([figure['caption']], size=bs * 0.82, color=muted, font=bf, align='left'))
            ys[figure_col] += cap_h
        ys[figure_col] += 14
    refs = parts.get('references') or []
    refs_h = (_text_height(refs, col_w, bs * 0.72) + bs * 1.55 * 1.333 + 30) if refs else 0.0
    last = columns - 1
    # the sections still to write share what is left of their column
    plan = [(0, 'Introduction'), (0, 'Methods')] if not landscape else [(0, 'Methods')]
    plan += [(1, 'Results')] if not figures else []
    plan += ([(1, 'Discussion'), (2, 'Conclusions'), (2, 'Outlook')] if landscape else [(1, 'Conclusions')])
    for col in range(columns):
        mine = [name for c, name in plan if c == col]
        if not mine:
            continue
        free = bottom - ys[col] - (refs_h if col == last else 0)
        each = max(90.0, free / len(mine) - (bs * 1.55 * 1.333 + 40))
        for name in mine:
            heading(col, name)
            body(col, [], placeholder='Click twice to write this section', height=each)
    if refs:
        ys[last] = max(ys[last], bottom - refs_h)
        heading(last, 'References')
        body(last, refs, 'references', size_=bs * 0.72)
    add('text', m, h - 38, inner, 26, role='caption',
        html=_plain_html('Contact: name@example.org', size=bs * 0.8, color=muted, font=bf, align='center'))
    return items


def _fit_template(slide: dict, parts: dict, theme: dict, title: str):
    """A poster template that brings its own layout: its title, subtitle and body boxes take the abstract."""
    t = {**deck_model.DEFAULT_THEME, **(theme or {})}

    def restyle(item, paras, tag, **kw):
        html = item.get('html', '')
        size = re.search(r'font-size:\s*([\d.]+)pt', html)
        color = re.search(r'(?<!-)color:\s*(#[0-9A-Fa-f]{6})', html)
        font = re.search(r"font-family:\s*'([^']+)'", html)
        align = re.search(r'align="(\w+)"', html)
        item['html'] = _runs_html(paras, size=float(size.group(1)) if size else t['body_size'],
                                  color=color.group(1) if color else t['text_color'],
                                  font=font.group(1) if font else t['body_font'],
                                  align=align.group(1) if align else 'left', **kw)
        item['from_abstract'] = tag
    subtitles = [i for i in slide['items'] if i.get('type') == 'text' and i.get('role') == 'subtitle']
    bodies = [i for i in slide['items'] if i.get('type') == 'text' and i.get('role') == 'body']
    for item in slide['items']:
        if item.get('type') == 'text' and item.get('role') == 'title':
            restyle(item, [parts.get('title') or {'runs': [{'text': title or 'Poster title'}], 'role': 'title'}],
                    'title', bold=True)
            break
    if subtitles and parts.get('authors'):
        restyle(subtitles[0], parts['authors'], 'authors')
    if len(subtitles) > 1 and parts.get('affiliations'):
        restyle(subtitles[1], parts['affiliations'], 'affiliations', italic=True)
    text_paras = [b for b in parts.get('body', []) if b['type'] == 'para']
    if bodies and text_paras:
        restyle(bodies[0], text_paras, 'text', gap=4.0)
    figures = parts.get('figures') or []
    holders = [i for i in slide['items'] if i.get('type') == 'shape' and i.get('placeholder')]
    for n, (figure, holder) in enumerate(zip(figures, holders), 1):
        index = slide['items'].index(holder)
        slide['items'][index] = {**deck_model.make_item('image', holder['x'], holder['y'], holder['w'], holder['h'],
                                                        src=figure.get('src', '')), 'from_abstract': f'figure:{n}'}


def make_poster(folder: Path, size: str = '', template: str = '', from_abstract: bool = True,
                conf: dict | None = None) -> Path:
    """Create the project's poster (one page of a poster size), with the abstract placed on it when there is one."""
    conf = conf or settings.load()
    file = folder / POSTER_FILE
    if poster_file(folder).is_file():
        raise PosterError('This project already has a poster (update it from the abstract instead)')
    data = None
    wanted = template or conf.get('poster_default_template', '')
    if wanted and wanted != '(none)':
        found = find_template('poster', wanted, conf)
        if found is not None:
            from . import templates
            data = templates.validate_slides(found['path'])
            data['_base'] = str(Path(found['path']) if Path(found['path']).is_dir() else Path(found['path']).parent)
    size = size if size in settings.POSTER_SIZES else (data or {}).get('size') if (data or {}).get('size') in \
        settings.POSTER_SIZES else conf.get('poster_size', 'A0 portrait')
    meta = _read_json(folder / PROJECT_FILE)
    title = str(meta.get('title') or folder.name)
    parts = {'title': None, 'authors': [], 'affiliations': [], 'body': [], 'figures': [], 'references': []}
    if from_abstract and (folder / ABSTRACT_FILE).is_file():
        doc = load_abstract(folder)
        parts = richdoc.parts(doc['html'], doc)
    theme = {**deck_model.DEFAULT_THEME, 'title_size': 30, 'body_size': 11, 'slide_numbers': False,
             **((data or {}).get('theme') or {})}
    theme['slide_numbers'] = False
    dims = settings.POSTER_SIZES[size]
    deck = {'format': deck_model.FORMAT, 'title': title, 'size': size, 'width': dims[0], 'height': dims[1],
            'theme': theme, 'formula_preamble': (data or {}).get('formula_preamble', ''), 'slides': []}
    if data and data.get('slides'):
        import copy
        slide = copy.deepcopy(data['slides'][0])
        slide['id'] = deck_model.new_id()
        for item in slide.get('items', []):
            item['id'] = deck_model.new_id()
        slide = deck_model.normalise_slide(slide)
        _fit_template(slide, parts, theme, title)
        deck['slides'].append(slide)
        deck_model._copy_template_media(deck, Path(data['_base']), folder)
    else:
        slide = deck_model.new_slide('blank', theme, dims)
        slide['items'] = poster_items(parts, theme, dims, folder, title)
        deck['slides'].append(slide)
    (folder / deck_model.MEDIA).mkdir(exist_ok=True)
    deck_model.save(deck, file)
    return file


def update_poster(folder: Path) -> dict:
    """Bring the poster's title, authors, affiliations, text, captions and references up to date with the
    abstract (the boxes keep their place, size and look); figures the poster does not have yet are added."""
    file = poster_file(folder)
    if not file.is_file():
        raise KeyError('This project has no poster yet')
    doc = load_abstract(folder)
    parts = richdoc.parts(doc['html'], doc)
    deck = deck_model.load(file)
    theme = deck['theme']
    changed = added = 0
    figures = parts.get('figures') or []
    wanted = {'title': [parts['title']] if parts.get('title') else None, 'authors': parts.get('authors') or None,
              'affiliations': parts.get('affiliations') or None,
              'text': [b for b in parts.get('body', []) if b['type'] == 'para'] or None,
              'references': parts.get('references') or None}
    for n, figure in enumerate(figures, 1):
        wanted[f'caption:{n}'] = [figure['caption']] if figure.get('caption') else None
    seen = set()
    for slide in deck['slides']:
        for item in slide['items']:
            tag = item.get('from_abstract')
            if not tag:
                continue
            seen.add(tag)
            if tag.startswith('figure:'):
                index = int(tag.split(':')[1]) - 1 if tag.split(':')[1].isdigit() else -1
                if 0 <= index < len(figures) and figures[index].get('src') and item.get('src') != figures[index]['src']:
                    item['src'] = figures[index]['src']
                    changed += 1
                continue
            paras = wanted.get(tag)
            if not paras:
                continue
            html = item.get('html', '')
            size = re.search(r'font-size:\s*([\d.]+)pt', html)
            color = re.search(r'(?<!-)color:\s*(#[0-9A-Fa-f]{6})', html)
            font = re.search(r"font-family:\s*'([^']+)'", html)
            align = re.search(r'align="(\w+)"', html)
            new = _runs_html(paras, size=float(size.group(1)) if size else float(theme['body_size']),
                             color=color.group(1) if color else theme['text_color'],
                             font=font.group(1) if font else theme['body_font'],
                             bold=tag == 'title', italic=tag == 'affiliations',
                             align=align.group(1) if align else 'left',
                             gap=(float(size.group(1)) if size else 11.0) * 0.5 if tag in ('text', 'references') else 0.0)
            if new != html:
                item['html'] = new
                changed += 1
    slide = deck['slides'][0]
    w, h = deck['width'], deck['height']
    for n, figure in enumerate(figures, 1):                     # new figures land at the bottom left, to be placed
        if f'figure:{n}' in seen or not figure.get('src'):
            continue
        fw, fh = picture_size(folder / figure['src'])
        ratio = (fh / fw) if fw and fh else 0.75
        width = w * 0.3
        item = deck_model.make_item('image', 30 + 16 * added, h - width * ratio - 60 - 16 * added, width, width * ratio,
                                    src=figure['src'])
        item['from_abstract'] = f'figure:{n}'
        slide['items'].append(item)
        added += 1
    if changed or added:
        deck_model.save(deck, file)
    return {'changed': changed, 'added': added, 'path': str(file)}
