"""PDF, image and text tools (0.15), for the Notes page and for the agents (Qt-free).

Everything a PDF toolbox usually offers, on the engine and without another program: merge, split, keep or delete
pages, rotate, reorder, compress, protect with a password or remove it, change the title and author, write the
highlights into the file, read the text, turn images into a PDF and text or Markdown into a PDF. Images: rotate,
flip, resize, crop, grey, compress and convert (PNG, JPEG, WebP, GIF, BMP, TIFF, PDF).

``pypdf`` and ``Pillow`` do the work (both installed with Mona; Repair in Settings installs them again). Turning PDF
pages into pictures needs a renderer: PyMuPDF when it is installed, otherwise the Notes page draws the pages itself
(PDF.js) and sends the pictures.

Every operation takes bytes and gives bytes (or several files), so the same code serves the web interface, the
command line (``python -m agent_hub.doctools``) and the agents' ``mona-notes`` tools.
"""
from __future__ import annotations

import io
import re
import zlib
from pathlib import Path

IMAGE_FORMATS = {'png': 'PNG', 'jpeg': 'JPEG', 'jpg': 'JPEG', 'webp': 'WEBP', 'gif': 'GIF', 'bmp': 'BMP',
                 'tiff': 'TIFF', 'tif': 'TIFF', 'pdf': 'PDF'}
IMAGE_EXT = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp', 'GIF': '.gif', 'BMP': '.bmp', 'TIFF': '.tif', 'PDF': '.pdf'}
COMPRESS = {'light': (85, 2600), 'medium': (70, 1800), 'strong': (50, 1200)}     # JPEG quality, longest side (px)
HIGHLIGHT_RGB = {'yellow': (1, 0.92, 0.23), 'green': (0.55, 0.9, 0.45), 'blue': (0.45, 0.75, 1),
                 'pink': (1, 0.55, 0.75), 'orange': (1, 0.7, 0.3), 'purple': (0.75, 0.6, 1)}


class ToolError(ValueError):
    """Shown to the user as it is (a plain sentence)."""


def available() -> dict:
    out = {}
    for name, module in (('pypdf', 'pypdf'), ('pillow', 'PIL'), ('pymupdf', 'fitz')):
        try:
            mod = __import__(module)
            out[name] = str(getattr(mod, '__version__', getattr(mod, 'VersionBind', '')) or 'yes')
        except Exception:
            out[name] = ''
    return out


def _pypdf():
    try:
        import pypdf
        return pypdf
    except ImportError as exc:
        raise ToolError('The PDF tools need pypdf. Open Settings › Purrview › Printing and press Repair, '
                        'or install it with: pip install pypdf') from exc


def _pil():
    try:
        from PIL import Image
        return Image
    except ImportError as exc:
        raise ToolError('The image tools need Pillow. Press Repair in Settings, or install it with: '
                        'pip install pillow') from exc


# ---------------------------------------------------------------- page lists
def parse_pages(spec, count: int) -> list[int]:
    """'1-3, 5, 8-' → [1, 2, 3, 5, 8, …count] (1-based, in the order given; 'all' or empty = every page)."""
    if isinstance(spec, (list, tuple)):
        pages = [int(p) for p in spec]
    else:
        text = str(spec or '').strip().lower()
        if text in ('', 'all', '*'):
            return list(range(1, count + 1))
        pages = []
        for part in re.split(r'[,\s;]+', text):
            if not part:
                continue
            if part in ('odd', 'even'):
                pages += [p for p in range(1, count + 1) if p % 2 == (1 if part == 'odd' else 0)]
                continue
            if part == 'last':
                pages.append(count)
                continue
            m = re.fullmatch(r'(\d*)-(\d*|last)', part)
            if m:
                a = int(m.group(1) or 1)
                b = count if m.group(2) in ('', 'last') else int(m.group(2))
                pages += list(range(a, b + 1)) if a <= b else list(range(a, b - 1, -1))
            elif part.isdigit():
                pages.append(int(part))
            else:
                raise ToolError(f'"{part}" is not a page number or a range like 2-5')
    bad = [p for p in pages if p < 1 or p > count]
    if bad:
        raise ToolError(f'page {bad[0]} does not exist (the file has {count} page{"s" if count != 1 else ""})')
    if not pages:
        raise ToolError('no pages chosen')
    return pages


def _reader(data: bytes, password: str = ''):
    pypdf = _pypdf()
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ToolError(f'this is not a readable PDF ({str(exc)[:120]})') from exc
    if reader.is_encrypted:
        try:
            ok = reader.decrypt(password or '')
        except Exception as exc:
            raise ToolError(f'the PDF could not be opened: {str(exc)[:120]}') from exc
        if not ok:
            raise ToolError('this PDF is protected by a password: give the password (Unlock)')
    return reader


def _write(writer, compress: bool = True) -> bytes:
    if compress:
        for page in writer.pages:
            try:
                page.compress_content_streams()
            except Exception:
                pass
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _writer_from(reader, pages: list[int] | None = None):
    pypdf = _pypdf()
    writer = pypdf.PdfWriter()
    for p in pages if pages is not None else range(1, len(reader.pages) + 1):
        writer.add_page(reader.pages[p - 1])
    if reader.metadata:
        try:
            writer.add_metadata({k: str(v) for k, v in reader.metadata.items() if isinstance(k, str)})
        except Exception:
            pass
    return writer


# ---------------------------------------------------------------- PDF
def pdf_info(data: bytes, password: str = '') -> dict:
    pypdf = _pypdf()
    reader = pypdf.PdfReader(io.BytesIO(data))
    info = {'pages': 0, 'encrypted': bool(reader.is_encrypted), 'size': len(data), 'title': '', 'author': ''}
    if reader.is_encrypted and not reader.decrypt(password or ''):
        return info
    info['pages'] = len(reader.pages)
    meta = reader.metadata or {}
    info['title'] = str(meta.get('/Title') or '')
    info['author'] = str(meta.get('/Author') or '')
    sizes = []
    for page in reader.pages[:200]:
        box = page.mediabox
        sizes.append([round(float(box.width) / 72 * 25.4), round(float(box.height) / 72 * 25.4)])
    info['page_size_mm'] = sizes[0] if sizes else None
    info['images'] = sum(len(page.images) for page in reader.pages[:300]) if len(reader.pages) <= 300 else None
    return info


def pdf_text(data: bytes, pages=None, password: str = '') -> str:
    reader = _reader(data, password)
    chosen = parse_pages(pages, len(reader.pages))
    parts = []
    for p in chosen:
        try:
            parts.append(f'--- page {p} ---\n' + (reader.pages[p - 1].extract_text() or '').strip())
        except Exception:
            parts.append(f'--- page {p} ---\n(could not read this page)')
    return '\n\n'.join(parts)


def merge(files: list[bytes]) -> bytes:
    pypdf = _pypdf()
    if len(files) < 2:
        raise ToolError('choose at least two PDFs to merge')
    writer = pypdf.PdfWriter()
    for data in files:
        reader = _reader(data)
        for page in reader.pages:
            writer.add_page(page)
    return _write(writer)


def keep(data: bytes, pages, password: str = '') -> bytes:
    """Only these pages, in this order (extract, reorder, duplicate)."""
    reader = _reader(data, password)
    return _write(_writer_from(reader, parse_pages(pages, len(reader.pages))))


def delete(data: bytes, pages, password: str = '') -> bytes:
    reader = _reader(data, password)
    drop = set(parse_pages(pages, len(reader.pages)))
    rest = [p for p in range(1, len(reader.pages) + 1) if p not in drop]
    if not rest:
        raise ToolError('a PDF needs at least one page: not every page can be deleted')
    return _write(_writer_from(reader, rest))


def reverse(data: bytes) -> bytes:
    reader = _reader(data)
    return _write(_writer_from(reader, list(range(len(reader.pages), 0, -1))))


def rotate(data: bytes, angle=90, pages=None, password: str = '') -> bytes:
    angle = int(angle) % 360
    if angle % 90:
        raise ToolError('pages turn by 90, 180 or 270 degrees')
    reader = _reader(data, password)
    chosen = set(parse_pages(pages, len(reader.pages)))
    writer = _writer_from(reader)
    for i, page in enumerate(writer.pages, start=1):
        if i in chosen and angle:
            page.rotate(angle)
    return _write(writer, compress=False)


def split(data: bytes, ranges=None, every: int = 0) -> list[tuple[str, bytes]]:
    """Several PDFs: by ranges ('1-3, 4-9, 10-') or every N pages (``every=1``: one file per page)."""
    reader = _reader(data)
    count = len(reader.pages)
    groups = []
    if every:
        every = max(1, int(every))
        groups = [list(range(a, min(a + every, count + 1))) for a in range(1, count + 1, every)]
    else:
        for part in re.split(r'[,;]+', str(ranges or '')):
            if part.strip():
                groups.append(parse_pages(part.strip(), count))
    if not groups:
        raise ToolError('say where to split: ranges like 1-3, 4-9 or one file every N pages')
    out = []
    for g in groups:
        label = f'{g[0]}' if len(g) == 1 else f'{g[0]}-{g[-1]}'
        out.append((f'pages {label}', _write(_writer_from(reader, g))))
    return out


def compress(data: bytes, level: str = 'medium', password: str = '') -> bytes:
    """Smaller file: content streams compressed, identical objects merged, photos recompressed and scaled down to
    what the page needs (``light`` keeps more detail, ``strong`` makes the smallest file)."""
    quality, longest = COMPRESS.get(str(level), COMPRESS['medium'])
    try:
        import fitz                                           # PyMuPDF, when installed: the best result
        return _compress_fitz(data, quality, longest, password)
    except ImportError:
        pass
    reader = _reader(data, password)
    pypdf = _pypdf()
    writer = pypdf.PdfWriter(clone_from=reader)
    try:
        Image = _pil()
    except ToolError:
        Image = None
    if Image is not None:
        for page in writer.pages:
            try:
                images = list(page.images)
            except Exception:
                continue
            for img in images:
                try:
                    pil = img.image
                    if pil is None:
                        continue
                    w, h = pil.size
                    if w * h < 40_000:                      # icons and small marks stay as they are
                        continue
                    scale = min(1.0, longest / max(w, h))
                    if scale < 1:
                        pil = pil.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
                    if pil.mode in ('RGBA', 'LA', 'P'):
                        if pil.mode == 'P' or 'A' in pil.mode and pil.getextrema()[-1][0] < 255:
                            continue                         # transparency would be lost in a JPEG
                        pil = pil.convert('RGB')
                    if pil.mode not in ('RGB', 'L', 'CMYK'):
                        pil = pil.convert('RGB')
                    before = len(img.data or b'')
                    buf = io.BytesIO()
                    pil.save(buf, 'JPEG', quality=quality, optimize=True)
                    if before and buf.tell() >= before:
                        continue                             # already smaller than a recompressed one
                    img.replace(pil, quality=quality)
                except Exception:
                    continue
    for page in writer.pages:
        try:
            page.compress_content_streams(level=9)
        except Exception:
            pass
    try:
        try:
            writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        except TypeError:                                     # pypdf before 6
            writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    except Exception:
        pass
    buf = io.BytesIO()
    writer.write(buf)
    out = buf.getvalue()
    return out if len(out) < len(data) else data


def _compress_fitz(data: bytes, quality: int, longest: int, password: str) -> bytes:
    import fitz
    doc = fitz.open(stream=data, filetype='pdf')
    if doc.needs_pass and not doc.authenticate(password or ''):
        raise ToolError('this PDF is protected by a password: give the password (Unlock)')
    try:
        doc.rewrite_images(dpi_threshold=int(longest / 8.5 * 1.1), dpi_target=int(longest / 8.5),
                           quality=quality, lossy=True, lossless=True, bitonal=True, color=True, gray=True)
    except Exception:
        pass
    out = doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    return out if len(out) < len(data) else data


def protect(data: bytes, password: str, owner_password: str = '') -> bytes:
    if not str(password or ''):
        raise ToolError('choose a password')
    reader = _reader(data)
    writer = _writer_from(reader)
    writer.encrypt(user_password=str(password), owner_password=str(owner_password or password), algorithm='AES-256')
    return _write(writer, compress=False)


def unlock(data: bytes, password: str) -> bytes:
    reader = _reader(data, password)
    return _write(_writer_from(reader), compress=False)


def set_metadata(data: bytes, title: str | None = None, author: str | None = None, subject: str | None = None) -> bytes:
    reader = _reader(data)
    writer = _writer_from(reader)
    meta = {}
    for key, value in (('/Title', title), ('/Author', author), ('/Subject', subject)):
        if value is not None:
            meta[key] = str(value)[:300]
    writer.add_metadata(meta)
    return _write(writer, compress=False)


def annotate(data: bytes, highlights: list[dict]) -> bytes:
    """The highlights (from the Notes page: PDF coordinates per page) written into the PDF as real highlight
    annotations, with their comments, so any PDF reader shows them."""
    pypdf = _pypdf()
    from pypdf.annotations import Highlight
    from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject
    reader = _reader(data)
    writer = _writer_from(reader)
    count = len(writer.pages)
    for h in highlights or []:
        page = int(h.get('page') or 1)
        rects = [r for r in h.get('rects') or [] if len(r) == 4]
        if not (1 <= page <= count) or not rects:
            continue
        quads = []
        for x1, y1, x2, y2 in rects:
            left, right, bottom, top = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
            quads += [left, top, right, top, left, bottom, right, bottom]
        xs, ys = quads[0::2], quads[1::2]
        rect = (min(xs), min(ys), max(xs), max(ys))
        annot = Highlight(rect=rect, quad_points=ArrayObject([FloatObject(v) for v in quads]),
                          highlight_color=''.join(f'{int(c * 255):02x}' for c in HIGHLIGHT_RGB.get(h.get('color'), HIGHLIGHT_RGB['yellow'])))
        if h.get('note'):
            annot[NameObject('/Contents')] = TextStringObject(str(h['note']))
        annot[NameObject('/T')] = TextStringObject('Mona')
        writer.add_annotation(page_number=page - 1, annotation=annot)
    del pypdf
    return _write(writer, compress=False)


def stamp(data: bytes, placements: list[dict], password: str = '') -> bytes:
    """0.16: pictures (signatures, stamps) drawn onto pages: ``placements`` = [{page, rect: [x1, y1, x2, y2] in PDF
    points (as the reader gives them), png: bytes}]. The picture stays upright on a turned page."""
    pypdf = _pypdf()
    Image = _pil()
    reader = _reader(data, password)
    writer = _writer_from(reader)
    count = len(writer.pages)
    if not placements:
        raise ToolError('place the signature on a page first')
    for pl in placements:
        page_no = int(pl.get('page') or 1)
        if not 1 <= page_no <= count:
            raise ToolError(f'page {page_no} does not exist')
        try:
            x1, y1, x2, y2 = [float(v) for v in pl['rect']]
        except (KeyError, TypeError, ValueError):
            raise ToolError('a placement needs its rectangle') from None
        x1, x2, y1, y2 = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
        if x2 - x1 < 2 or y2 - y1 < 2:
            raise ToolError('the signature is too small')
        page = writer.pages[page_no - 1]
        im = Image.open(io.BytesIO(pl['png'])).convert('RGBA')
        overlay = _overlay_pdf(im, page.mediabox, (x1, y1, x2, y2), int(page.get('/Rotate', 0) or 0) % 360)
        page.merge_page(pypdf.PdfReader(io.BytesIO(overlay)).pages[0])
    return _write(writer, compress=False)


def _overlay_pdf(im, mediabox, rect, rotate: int) -> bytes:
    rgb = zlib.compress(im.convert('RGB').tobytes())
    alpha = zlib.compress(im.getchannel('A').tobytes())
    w, h = im.size
    x1, y1, x2, y2 = rect
    W, H = x2 - x1, y2 - y1
    matrix = {0: (W, 0, 0, H, x1, y1), 90: (0, H, -W, 0, x2, y1), 180: (-W, 0, 0, -H, x2, y2),
              270: (0, -H, W, 0, x1, y2)}[rotate if rotate in (0, 90, 180, 270) else 0]
    content = ('q ' + ' '.join(f'{v:.3f}' for v in matrix) + ' cm /Sig Do Q').encode()
    box = ' '.join(f'{float(v):.3f}' for v in (mediabox.left, mediabox.bottom, mediabox.right, mediabox.top))
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        f'<< /Type /Page /Parent 2 0 R /MediaBox [{box}] /Contents 4 0 R /Resources << /XObject << /Sig 5 0 R >> >> >>'.encode(),
        (f'<< /Length {len(content)} >>\nstream\n').encode() + content + b'\nendstream',
        (f'<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB /BitsPerComponent 8 '
         f'/Filter /FlateDecode /SMask 6 0 R /Length {len(rgb)} >>\nstream\n').encode() + rgb + b'\nendstream',
        (f'<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray /BitsPerComponent 8 '
         f'/Filter /FlateDecode /Length {len(alpha)} >>\nstream\n').encode() + alpha + b'\nendstream',
    ]
    out = io.BytesIO()
    out.write(b'%PDF-1.4\n')
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f'{i} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = out.tell()
    out.write(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    for off in offsets:
        out.write(f'{off:010d} 00000 n \n'.encode())
    out.write(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return out.getvalue()


def images_to_pdf(images: list[bytes], page: str = 'fit') -> bytes:
    """One page per picture (``fit``: each page has the picture's size; ``a4``: centred on A4 pages)."""
    Image = _pil()
    if not images:
        raise ToolError('choose at least one picture')
    pages = []
    for data in images:
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception as exc:
            raise ToolError(f'a picture could not be read ({str(exc)[:80]})') from exc
        im = _flatten(im)
        if page == 'a4':
            canvas = Image.new('RGB', (1240, 1754), 'white')        # A4 at 150 dpi
            im.thumbnail((1140, 1654))
            canvas.paste(im, ((1240 - im.width) // 2, (1754 - im.height) // 2))
            im = canvas
        pages.append(im)
    buf = io.BytesIO()
    pages[0].save(buf, 'PDF', save_all=True, append_images=pages[1:], resolution=150)
    return buf.getvalue()


def pdf_to_images(data: bytes, fmt: str = 'png', dpi: int = 110, pages=None) -> list[tuple[str, bytes]]:
    """Pictures of the pages: needs PyMuPDF on the engine (the Notes page draws them itself otherwise)."""
    try:
        import fitz
    except ImportError as exc:
        raise ToolError('Turning PDF pages into pictures on the engine needs PyMuPDF (pip install pymupdf). '
                        'The Notes page can do it in the browser instead (PDF tools › Pages to pictures).') from exc
    doc = fitz.open(stream=data, filetype='pdf')
    chosen = parse_pages(pages, doc.page_count)
    out = []
    for p in chosen:
        pix = doc[p - 1].get_pixmap(dpi=int(dpi))
        png = pix.tobytes('png')
        out.append((f'page {p}', png if fmt == 'png' else convert_image(png, fmt)[0]))
    return out


# ---------------------------------------------------------------- text → PDF (no other program needed)
def text_to_pdf(text: str, title: str = '', markdown: bool = True) -> bytes:
    """A clean A4 PDF of the text (Markdown headings, lists and emphasis kept simple). Uses WeasyPrint when it is
    installed (Purrview's renderer: real typography); otherwise a small writer of its own."""
    if markdown:
        try:
            from .newspaper.render import render_pdf
            from .formula import to_html
            body = _md_html(str(text or ''), to_html)
            page = (f'<!doctype html><html><head><meta charset="utf-8"><title>{_esc(title)}</title><style>'
                    'body{font-family:Georgia,serif;font-size:11pt;line-height:1.45;margin:0}'
                    '@page{size:A4;margin:18mm}h1,h2,h3{font-family:sans-serif}pre{white-space:pre-wrap;'
                    'font-size:9pt;background:#f4f4f4;padding:6px}'
                    + __import__('agent_hub.formula', fromlist=['CSS']).CSS + '</style></head><body>' + body +
                    '</body></html>')
            return render_pdf(page)
        except Exception:
            pass
    return _simple_pdf(str(text or ''), title)


def _esc(s: str) -> str:
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _md_html(text: str, fx) -> str:
    out, code, para = [], None, []

    def flush():
        if para:
            out.append('<p>' + _inline(fx(' '.join(para))) + '</p>')
            para.clear()
    for line in text.split('\n'):
        if line.strip().startswith('```'):
            flush()
            if code is None:
                code = []
            else:
                out.append('<pre>' + _esc('\n'.join(code)) + '</pre>')
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        m = re.match(r'^(#{1,6})\s+(.*)', line)
        if m:
            flush()
            n = min(3, len(m.group(1)))
            out.append(f'<h{n}>' + _inline(fx(m.group(2))) + f'</h{n}>')
        elif re.match(r'^\s*([-*+]|\d+\.)\s+', line):
            flush()
            out.append('<ul><li>' + _inline(fx(re.sub(r'^\s*([-*+]|\d+\.)\s+', '', line))) + '</li></ul>')
        elif not line.strip():
            flush()
        else:
            para.append(line.strip())
    flush()
    if code is not None:
        out.append('<pre>' + _esc('\n'.join(code)) + '</pre>')
    return ''.join(out).replace('</ul><ul>', '')


def _inline(s: str) -> str:
    s = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', s)
    return re.sub(r'(^|[^*])\*([^*\s][^*]*)\*', r'\1<i>\2</i>', s)


def _pdf_string(s: str) -> str:
    raw = s.encode('cp1252', 'replace').decode('latin-1')
    return '(' + raw.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)') + ')'


def _simple_pdf(text: str, title: str = '') -> bytes:
    """A4, Helvetica 11 pt, wrapped lines, page numbers. Characters outside Windows-1252 become '?'."""
    width_chars, lines_per_page = 92, 58
    lines = []
    if title:
        lines += [('B', title), ('', '')]
    for raw in text.replace('\r\n', '\n').split('\n'):
        style = ''
        m = re.match(r'^(#{1,6})\s+(.*)', raw)
        if m:
            raw, style = m.group(2), 'B'
        raw = re.sub(r'\*\*([^*]+)\*\*', r'\1', raw).replace('\t', '    ')
        if not raw:
            lines.append(('', ''))
            continue
        indent = len(raw) - len(raw.lstrip(' '))
        words, current = raw.strip().split(' '), ' ' * indent
        for w in words:
            if len(current) + len(w) + 1 > width_chars and current.strip():
                lines.append((style, current.rstrip()))
                current = ' ' * indent
            while len(w) > width_chars:
                lines.append((style, w[:width_chars]))
                w = w[width_chars:]
            current += w + ' '
        lines.append((style, current.rstrip()))
    pages = [lines[i:i + lines_per_page] for i in range(0, max(1, len(lines)), lines_per_page)] or [[]]
    objects = [None, '<< /Type /Catalog /Pages 2 0 R >>', None,
               '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
               '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>']
    kids = []
    for n, page in enumerate(pages, start=1):
        ops = ['BT', '/F1 11 Tf', '14 TL', '56 790 Td']
        font = 'F1'
        for style, line in page:
            want = 'F2' if style == 'B' else 'F1'
            if want != font:
                ops.append(f'/{want} 11 Tf')
                font = want
            ops.append(_pdf_string(line) + " '")
        ops += ['ET', 'BT', '/F1 9 Tf', f'280 30 Td {_pdf_string(f"{n} / {len(pages)}")} Tj', 'ET']
        stream = zlib.compress('\n'.join(ops).encode('latin-1'))
        objects.append(stream)
        content = len(objects) - 1
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {content} 0 R '
                       '/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>')
        kids.append(len(objects) - 1)
    objects[2] = f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'
    out = io.BytesIO()
    out.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = [0]
    for i, obj in enumerate(objects[1:], start=1):
        offsets.append(out.tell())
        if isinstance(obj, bytes):
            out.write(f'{i} 0 obj\n<< /Length {len(obj)} /Filter /FlateDecode >>\nstream\n'.encode() + obj +
                      b'\nendstream\nendobj\n')
        else:
            out.write(f'{i} 0 obj\n{obj}\nendobj\n'.encode('latin-1'))
    xref = out.tell()
    out.write(f'xref\n0 {len(objects)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]:
        out.write(f'{off:010d} 00000 n \n'.encode())
    info = f' /Info << /Title {_pdf_string(title)} /Producer (Mona) >>' if title else ''
    out.write(f'trailer\n<< /Size {len(objects)} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n'.encode('latin-1'))
    return out.getvalue()


# ---------------------------------------------------------------- images
def _flatten(im):
    Image = _pil()
    if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
        im = im.convert('RGBA')
        bg = Image.new('RGB', im.size, 'white')
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im.convert('RGB') if im.mode not in ('RGB', 'L') else im


def _open_image(data: bytes):
    Image = _pil()
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:
        raise ToolError(f'this picture could not be read ({str(exc)[:100]})') from exc
    fmt = im.format
    try:
        from PIL import ImageOps
        im = ImageOps.exif_transpose(im)                       # photos from a phone stand the right way up
        im.format = fmt
    except Exception:
        pass
    return im


def _save(im, fmt: str, quality: int = 88) -> bytes:
    fmt = IMAGE_FORMATS.get(str(fmt).lower().lstrip('.'), str(fmt).upper())
    buf = io.BytesIO()
    if fmt in ('JPEG', 'PDF'):
        im = _flatten(im)
    kwargs = {}
    if fmt == 'JPEG':
        kwargs = {'quality': int(quality), 'optimize': True, 'progressive': True}
    elif fmt == 'WEBP':
        kwargs = {'quality': int(quality), 'method': 4}
    elif fmt == 'PNG':
        kwargs = {'optimize': False, 'compress_level': 7}
    elif fmt == 'PDF':
        kwargs = {'resolution': 150}
    im.save(buf, fmt, **kwargs)
    return buf.getvalue()


def image_info(data: bytes) -> dict:
    im = _open_image(data)
    return {'width': im.width, 'height': im.height, 'mode': im.mode, 'format': (im.format or '').upper(),
            'size': len(data)}


def edit_image(data: bytes, fmt: str, rotate: int = 0, flip: str = '', width: int = 0, height: int = 0,
               percent: float = 0, crop: list | None = None, grey: bool = False, quality: int = 88) -> bytes:
    Image = _pil()
    im = _open_image(data)
    out_fmt = IMAGE_FORMATS.get(str(fmt).lower().lstrip('.'), 'PNG')
    if crop and len(crop) == 4:                               # left, top, right, bottom in pixels or 0..1
        l, t, r, b = [float(v) for v in crop]
        if max(l, t, r, b) <= 1:
            l, t, r, b = l * im.width, t * im.height, r * im.width, b * im.height
        box = (int(max(0, l)), int(max(0, t)), int(min(im.width, r)), int(min(im.height, b)))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            raise ToolError('the crop is empty')
        im = im.crop(box)
    if int(rotate) % 360:
        im = im.rotate(-int(rotate), expand=True)             # clockwise, like the buttons
    if flip in ('h', 'horizontal'):
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    elif flip in ('v', 'vertical'):
        im = im.transpose(Image.FLIP_TOP_BOTTOM)
    if percent and float(percent) > 0:
        width, height = int(im.width * float(percent) / 100), int(im.height * float(percent) / 100)
    if width or height:
        width, height = int(width or 0), int(height or 0)
        if not height:
            height = round(im.height * width / im.width)
        if not width:
            width = round(im.width * height / im.height)
        if width < 1 or height < 1 or width > 20000 or height > 20000:
            raise ToolError('choose a size between 1 and 20000 pixels')
        im = im.resize((width, height), Image.LANCZOS)
    if grey:
        im = im.convert('LA' if 'A' in im.mode else 'L')
    return _save(im, out_fmt, quality)


def convert_image(data: bytes, fmt: str, quality: int = 88) -> tuple[bytes, str]:
    out_fmt = IMAGE_FORMATS.get(str(fmt).lower().lstrip('.'))
    if not out_fmt:
        raise ToolError('choose PNG, JPEG, WebP, GIF, BMP, TIFF or PDF')
    return _save(_open_image(data), out_fmt, quality), IMAGE_EXT[out_fmt]


def compress_image(data: bytes, level: str = 'medium', fmt: str = '') -> tuple[bytes, str]:
    """Smaller picture: scaled down to a sensible size and saved as JPEG (WebP or PNG when asked, or when the
    picture has transparency)."""
    Image = _pil()
    quality, longest = COMPRESS.get(str(level), COMPRESS['medium'])
    im = _open_image(data)
    if max(im.size) > longest:
        im.thumbnail((longest, longest), Image.LANCZOS)
    transparent = im.mode in ('RGBA', 'LA') or 'transparency' in im.info
    out_fmt = IMAGE_FORMATS.get(str(fmt).lower(), '') or ('PNG' if transparent else 'JPEG')
    if out_fmt == 'PNG' and transparent and level == 'strong':
        im = im.convert('RGBA').quantize(256)
    out = _save(im, out_fmt, quality)
    if len(out) >= len(data) and not fmt:
        return data, ''
    return out, IMAGE_EXT.get(out_fmt, '')


# ---------------------------------------------------------------- one entry point (web, agents, command line)
OPERATIONS = {
    # name: (works on, label, in place?)
    'pdf.compress': ('pdf', 'Compress', True), 'pdf.rotate': ('pdf', 'Rotate pages', True),
    'pdf.keep': ('pdf', 'Keep or reorder pages', True), 'pdf.delete': ('pdf', 'Delete pages', True),
    'pdf.reverse': ('pdf', 'Reverse the page order', True), 'pdf.extract': ('pdf', 'Extract pages to a new note', False),
    'pdf.split': ('pdf', 'Split into several notes', False), 'pdf.merge': ('pdf', 'Merge with other PDFs', False),
    'pdf.protect': ('pdf', 'Protect with a password', True), 'pdf.unlock': ('pdf', 'Remove the password', True),
    'pdf.metadata': ('pdf', 'Title and author', True), 'pdf.sign': ('pdf', 'Sign (place a signature)', True), 'pdf.annotate': ('pdf', 'Write the highlights into the PDF', False),
    'pdf.text': ('pdf', 'Text of the PDF as a note', False), 'pdf.images': ('pdf', 'Pages to pictures', False),
    'image.edit': ('image', 'Rotate, flip, resize, crop or grey', True), 'image.compress': ('image', 'Compress', True),
    'image.convert': ('image', 'Convert to another format', False), 'image.pdf': ('image', 'Pictures to one PDF', False),
    'text.pdf': ('text', 'Make a PDF of this note', False),
    'doc.pdf': ('doc', 'Office document to PDF', False),
}
OFFICE = {'.docx', '.doc', '.odt', '.rtf', '.xlsx', '.xls', '.ods', '.pptx', '.ppt', '.odp', '.csv', '.html', '.htm'}


def office_to_pdf(data: bytes, name: str) -> bytes:
    """Word, Excel, PowerPoint and OpenDocument files as PDF, with LibreOffice when it is installed on the engine's
    computer (``soffice``); it runs headless, in a temporary profile, without network access of its own."""
    import shutil
    import subprocess
    import tempfile
    exe = shutil.which('soffice') or shutil.which('libreoffice')
    if not exe:
        for candidate in ('/Applications/LibreOffice.app/Contents/MacOS/soffice',
                          r'C:\Program Files\LibreOffice\program\soffice.exe'):
            if Path(candidate).is_file():
                exe = candidate
                break
    if not exe:
        raise ToolError('Office documents become PDFs with LibreOffice, which is not installed on the engine\'s '
                        'computer (https://www.libreoffice.org, or: sudo apt install libreoffice-core).')
    suffix = Path(name).suffix.lower()
    if suffix not in OFFICE:
        raise ToolError('this kind of file cannot be turned into a PDF here')
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / ('document' + suffix)
        src.write_bytes(data)
        profile = Path(tmp) / 'profile'
        try:
            subprocess.run([exe, f'-env:UserInstallation={profile.as_uri()}', '--headless', '--convert-to', 'pdf',
                            '--outdir', tmp, str(src)], capture_output=True, timeout=180, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ToolError(f'LibreOffice could not convert the file ({exc})') from exc
        out = Path(tmp) / 'document.pdf'
        if not out.is_file():
            raise ToolError('LibreOffice could not convert this file')
        return out.read_bytes()


def describe() -> list[dict]:
    return [{'op': k, 'on': v[0], 'label': v[1], 'in_place': v[2]} for k, v in OPERATIONS.items()]


def run(op: str, data: bytes, name: str, args: dict | None = None, others: list[bytes] | None = None) -> dict:
    """``{'files': [(name, bytes)], 'text': str, 'in_place': bool}`` for one operation."""
    args = dict(args or {})
    stem = Path(name).stem or 'file'
    pw = str(args.get('password') or '')
    if op not in OPERATIONS:
        raise ToolError('unknown operation ' + str(op))
    in_place = OPERATIONS[op][2] and not args.get('as_new')
    if op == 'pdf.compress':
        out = compress(data, args.get('level', 'medium'), pw)
        saved = len(data) - len(out)
        text = (f'{_size(len(data))} → {_size(len(out))} ({saved * 100 // max(1, len(data))}% smaller)' if saved > 0
                else 'This PDF is already as small as these tools can make it.')
        return {'files': [(name, out)] if saved > 0 else [], 'text': text, 'in_place': in_place}
    if op == 'pdf.rotate':
        return {'files': [(name, rotate(data, args.get('angle', 90), args.get('pages'), pw))], 'in_place': in_place}
    if op == 'pdf.keep':
        return {'files': [(name, keep(data, args.get('pages'), pw))], 'in_place': in_place}
    if op == 'pdf.delete':
        return {'files': [(name, delete(data, args.get('pages'), pw))], 'in_place': in_place}
    if op == 'pdf.reverse':
        return {'files': [(name, reverse(data))], 'in_place': in_place}
    if op == 'pdf.extract':
        return {'files': [(f'{stem} (pages {args.get("pages")}).pdf', keep(data, args.get('pages'), pw))],
                'in_place': False}
    if op == 'pdf.split':
        parts = split(data, args.get('ranges'), int(args.get('every') or 0))
        return {'files': [(f'{stem} ({label}).pdf', b) for label, b in parts], 'in_place': False}
    if op == 'pdf.merge':
        return {'files': [(f'{stem} (merged).pdf', merge([data] + list(others or [])))], 'in_place': False}
    if op == 'pdf.protect':
        return {'files': [(name, protect(data, pw, args.get('owner_password', '')))], 'in_place': in_place}
    if op == 'pdf.unlock':
        return {'files': [(name, unlock(data, pw))], 'in_place': in_place}
    if op == 'pdf.metadata':
        return {'files': [(name, set_metadata(data, args.get('title'), args.get('author'), args.get('subject')))],
                'in_place': in_place}
    if op == 'pdf.sign':
        return {'files': [(name, stamp(data, args.get('placements') or [], pw))], 'in_place': in_place}
    if op == 'pdf.annotate':
        return {'files': [(f'{stem} (highlighted).pdf', annotate(data, args.get('highlights') or []))],
                'in_place': False}
    if op == 'pdf.text':
        return {'files': [], 'text': pdf_text(data, args.get('pages'), pw), 'in_place': False}
    if op == 'pdf.images':
        fmt = str(args.get('format') or 'png').lower()
        return {'files': [(f'{stem} ({label}){".jpg" if fmt in ("jpg", "jpeg") else ".png"}', b)
                          for label, b in pdf_to_images(data, fmt, int(args.get('dpi') or 110), args.get('pages'))],
                'in_place': False}
    if op == 'image.edit':
        fmt = Path(name).suffix.lstrip('.') or 'png'
        if fmt.lower() not in IMAGE_FORMATS or fmt.lower() == 'pdf':
            fmt = 'png'
        out = edit_image(data, fmt, int(args.get('rotate') or 0), str(args.get('flip') or ''),
                         int(args.get('width') or 0), int(args.get('height') or 0), float(args.get('percent') or 0),
                         args.get('crop'), bool(args.get('grey')), int(args.get('quality') or 88))
        return {'files': [(name, out)], 'in_place': in_place}
    if op == 'image.compress':
        out, ext = compress_image(data, args.get('level', 'medium'), str(args.get('format') or ''))
        if out is data:
            return {'files': [], 'text': 'This picture is already as small as it gets.', 'in_place': in_place}
        new_name = stem + (ext or Path(name).suffix)
        return {'files': [(new_name, out)], 'in_place': in_place,
                'text': f'{_size(len(data))} → {_size(len(out))}'}
    if op == 'image.convert':
        out, ext = convert_image(data, args.get('format', 'png'), int(args.get('quality') or 88))
        return {'files': [(stem + ext, out)], 'in_place': False}
    if op == 'image.pdf':
        return {'files': [(stem + '.pdf', images_to_pdf([data] + list(others or []), args.get('page', 'fit')))],
                'in_place': False}
    if op == 'doc.pdf':
        return {'files': [(stem + '.pdf', office_to_pdf(data, name))], 'in_place': False}
    if op == 'text.pdf':
        return {'files': [(stem + '.pdf', text_to_pdf(data.decode('utf-8', 'replace'), args.get('title') or stem,
                                                       markdown=not name.lower().endswith('.txt')))],
                'in_place': False}
    raise ToolError('unknown operation ' + op)


def _size(n: int) -> str:
    for unit in ('bytes', 'KB', 'MB'):
        if n < 1024 or unit == 'MB':
            return f'{n} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
        n /= 1024
    return str(n)


def main(argv=None) -> int:
    """``python -m agent_hub.doctools <op> <file> [more files] [--args '{"pages": "1-3"}'] [--out folder]``."""
    import argparse
    import json
    import sys
    parser = argparse.ArgumentParser(prog='python -m agent_hub.doctools', description=__doc__.split('\n\n')[0])
    parser.add_argument('op', choices=sorted(OPERATIONS) + ['list', 'info'])
    parser.add_argument('files', nargs='*')
    parser.add_argument('--args', default='{}', help='JSON options, e.g. {"pages": "1-3", "angle": 90}')
    parser.add_argument('--out', default='.', help='folder for the results')
    a = parser.parse_args(argv)
    if a.op == 'list':
        print(json.dumps(describe(), indent=1))
        return 0
    if not a.files:
        parser.error('give a file')
    first = Path(a.files[0])
    data = first.read_bytes()
    try:
        if a.op == 'info':
            print(json.dumps(pdf_info(data) if first.suffix.lower() == '.pdf' else image_info(data), indent=1))
            return 0
        result = run(a.op, data, first.name, json.loads(a.args), [Path(f).read_bytes() for f in a.files[1:]])
    except ToolError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for fname, blob in result['files']:
        target = out / fname
        if target.resolve() == first.resolve():
            target = out / (Path(fname).stem + ' (new)' + Path(fname).suffix)
        target.write_bytes(blob)
        print(target)
    if result.get('text'):
        print(result['text'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
