"""Engine-side rendering for the presentation page (0.18): LaTeX boxes as SVG, PDF pages and SVG pictures as PNG.

A LaTeX box is compiled at 10 pt with ``standalone`` + ``varwidth`` (text wraps at the box width, exactly as in SPM
Studio's editor) and converted to SVG (``dvisvgm --pdf``, ``pdftocairo -svg`` or ``pdf2svg``), kept in
``<data>/cache/formulas/<key>.svg`` so a presentation opens instantly the next time. The page scales the SVG with
the box's size. Without TeX the page falls back to its own formula rendering (formula.js) and says so.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from . import settings, tex

BASE_SIZE = 10.0
DEFAULT_PREAMBLE = '\\usepackage{amsmath,amssymb,bm}'
TIMEOUT = 60
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _cache_dir() -> Path:
    d = settings.cache_dir() / 'formulas'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _color(value: str) -> str:
    value = (value or '#000000').lstrip('#')
    if len(value) == 8:              # #AARRGGBB → RRGGBB
        value = value[2:]
    return value.upper() if re.fullmatch(r'[0-9A-Fa-f]{6}', value) else '000000'


def tex_source(source: str, color: str, width_pt: float, align: str, preamble: str) -> str:
    alignment = {'center': '\\centering', 'right': '\\raggedleft'}.get(align, '\\raggedright')
    width = max(20.0, min(2000.0, float(width_pt)))
    return ('\\documentclass[10pt,border=1pt,varwidth=%.1fpt]{standalone}\n' % width +
            '\\usepackage[T1]{fontenc}\n\\usepackage{xcolor}\n' + (preamble or DEFAULT_PREAMBLE) + '\n'
            '\\begin{document}\n\\color[HTML]{' + _color(color) + '}' + alignment + '\n' +
            str(source or '').strip() + '\n\\end{document}\n')


def make_key(source, color, width_pt, align, preamble) -> str:
    blob = json.dumps([source, _color(color), round(float(width_pt), 1), align, preamble or DEFAULT_PREAMBLE, 2])
    return hashlib.sha1(blob.encode('utf8')).hexdigest()[:20]


def _pdf_size(pdf: Path) -> tuple[float, float]:
    try:
        from pypdf import PdfReader
        box = PdfReader(str(pdf)).pages[0].mediabox
        return abs(float(box.width)), abs(float(box.height))
    except Exception:
        pass
    data = pdf.read_bytes()
    m = re.search(rb'/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]', data)
    if not m:
        return 0.0, 0.0
    x0, y0, x1, y1 = (float(v) for v in m.groups())
    return abs(x1 - x0), abs(y1 - y0)


def _to_svg(pdf: Path, out: Path) -> bool:
    env = {'PATH': tex.search_path()}
    import os
    env = dict(os.environ, **env)
    for command in (['dvisvgm', '--pdf', '--no-fonts', '--exact-bbox', '-o', str(out), str(pdf)],
                    ['pdftocairo', '-svg', str(pdf), str(out)],
                    ['pdf2svg', str(pdf), str(out)]):
        exe = shutil.which(command[0], path=env['PATH'])
        if not exe:
            continue
        try:
            subprocess.run([exe] + command[1:], cwd=str(pdf.parent), capture_output=True, timeout=TIMEOUT, env=env)
        except (OSError, subprocess.SubprocessError):
            continue
        if out.is_file() and out.stat().st_size > 0:
            return True
    try:                                                   # 0.20: no converter program: PyMuPDF draws the page
        import fitz
        doc = fitz.open(str(pdf))
        out.write_text(doc[0].get_svg_image(text_as_path=True), encoding='utf8')
        return out.is_file() and out.stat().st_size > 0
    except Exception:
        return False


def formula(source: str, color: str = '#000000', width_pt: float = 400.0, align: str = 'center',
            preamble: str = '') -> dict:
    """``{'key', 'svg', 'w', 'h'}`` (size of the 10 pt rendering in points) or ``{'key', 'error'}``."""
    key = make_key(source, color, width_pt, align, preamble)
    svg_file, meta_file = _cache_dir() / f'{key}.svg', _cache_dir() / f'{key}.json'
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if svg_file.is_file() and meta_file.is_file():
            try:
                w, h = json.loads(meta_file.read_text(encoding='utf8'))
                return {'key': key, 'svg': svg_file.read_text(encoding='utf8'), 'w': w, 'h': h}
            except (OSError, ValueError):
                pass
        engine = tex.which('pdflatex') or tex.which('lualatex') or tex.which('xelatex')
        own = None if engine else tex.which('tectonic')    # 0.20: Mona's own engine draws formulas too
        if engine is None and own is None:
            return {'key': key, 'error': 'No LaTeX installation on the computer where Mona runs', 'no_tex': True}
        with tempfile.TemporaryDirectory(dir=str(_cache_dir())) as tmp:
            folder = Path(tmp)
            (folder / 'f.tex').write_text(tex_source(source, color, width_pt, align, preamble), encoding='utf8')
            import os
            env = dict(os.environ, PATH=tex.search_path())
            try:
                command = [own, '--keep-logs', 'f.tex'] if own else \
                    [engine, '-interaction=nonstopmode', '-halt-on-error', 'f.tex']
                subprocess.run(command, cwd=str(folder), capture_output=True, timeout=TIMEOUT * (4 if own else 1),
                               env=env)
            except (OSError, subprocess.SubprocessError) as exc:
                return {'key': key, 'error': f'LaTeX could not be started ({exc})'}
            pdf = folder / 'f.pdf'
            if not pdf.is_file():
                message = 'LaTeX error'
                try:
                    log = (folder / 'f.log').read_text(encoding='utf8', errors='replace')
                    m = re.search(r'^! (.+)$', log, re.M)
                    ctx = re.search(r'^l\.\d+ (.*)$', log, re.M)
                    if m:
                        message = m.group(1).strip() + (f' — {ctx.group(1).strip()}' if ctx else '')
                except OSError:
                    pass
                return {'key': key, 'error': message}
            w, h = _pdf_size(pdf)
            out = folder / 'f.svg'
            if not _to_svg(pdf, out):
                return {'key': key, 'error': 'Rendered, but no PDF → SVG converter was found (install poppler-utils '
                                             'or dvisvgm)', 'no_tex': True}
            svg = out.read_text(encoding='utf8', errors='replace')
            svg_file.write_text(svg, encoding='utf8')
            meta_file.write_text(json.dumps([w, h]), encoding='utf8')
            return {'key': key, 'svg': svg, 'w': w, 'h': h}


def pdf_to_png(pdf: Path, out: Path, width_px: int = 2400) -> bool:
    """First page of a PDF as PNG (pictures added to slides)."""
    try:
        import fitz                                   # PyMuPDF, when installed (Purrview's extra)
        doc = fitz.open(str(pdf))
        page = doc[0]
        zoom = width_px / max(1.0, page.rect.width)
        page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(str(out))
        return out.is_file()
    except Exception:
        pass
    exe = shutil.which('pdftoppm', path=tex.search_path())
    if exe:
        try:
            subprocess.run([exe, '-png', '-singlefile', '-f', '1', '-l', '1', '-scale-to-x', str(width_px),
                            '-scale-to-y', '-1', str(pdf), str(out.with_suffix(''))], capture_output=True,
                           timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return False
    return out.is_file()


def svg_to_pdf(svg: Path, out: Path) -> bool:
    """An SVG figure for ``\\includegraphics`` (LaTeX does not read SVG)."""
    for command in (['rsvg-convert', '-f', 'pdf', '-o', str(out), str(svg)],
                    ['inkscape', str(svg), '--export-type=pdf', f'--export-filename={out}']):
        exe = shutil.which(command[0])
        if not exe:
            continue
        try:
            subprocess.run([exe] + command[1:], capture_output=True, timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            continue
        if out.is_file() and out.stat().st_size > 0:
            return True
    try:
        import cairosvg                               # noqa: F401
        cairosvg.svg2pdf(url=str(svg), write_to=str(out))
        return out.is_file()
    except Exception:
        return False


def images_to_pdf(pngs: list[bytes], out: Path, width_pt: float, height_pt: float, title: str = '') -> Path:
    """Slides drawn by the page (one PNG each) as a PDF with pages of the slide's size."""
    import io
    from PIL import Image
    images = [Image.open(io.BytesIO(data)).convert('RGB') for data in pngs]
    if not images:
        raise ValueError('no slide to export')
    dpi = images[0].width / (width_pt / 72.0)
    images[0].save(str(out), 'PDF', save_all=True, append_images=images[1:], resolution=dpi, title=title or '',
                   creator='Mona')
    return out
