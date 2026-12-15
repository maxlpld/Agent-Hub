"""The text of an abstract (0.21, Qt-free): one small HTML dialect, cleaned on the way in, and read into blocks and
runs for the exports that are not HTML.

An abstract is edited on the Poster page as rich text (paragraphs with a *role* — title, authors, affiliation,
heading, body, caption, references —, lists, tables, figures the text flows around, formulas). This module

* keeps that HTML safe and small (:func:`sanitize`: only the tags, attributes and style properties the editor
  writes; nothing that could run or load something);
* gives the page and the exports **one** stylesheet (:func:`doc_css`), so the PDF looks like the page;
* reads the HTML into blocks and runs (:func:`parse`) for the writers: plain text, Markdown, LaTeX and RTF here,
  ``.docx`` and ``.odt`` in :mod:`.docx_io` and :mod:`.odt_io`.
"""
from __future__ import annotations

import base64
import re
from html import escape, unescape
from html.parser import HTMLParser

FORMAT = 'mona-abstract-v1'
PAGE_SIZES = {'A4': (210.0, 297.0), 'Letter': (215.9, 279.4), 'A5': (148.0, 210.0), 'A3': (297.0, 420.0)}
DEFAULT_PAGE = {'size': 'A4', 'orientation': 'portrait', 'margins_mm': [25.0, 25.0, 25.0, 25.0]}
SERIF = '"Times New Roman", "Liberation Serif", "Nimbus Roman", Tinos, Times, serif'
FONT_STACKS = {
    'times new roman': SERIF, 'times': SERIF, 'liberation serif': SERIF,
    'arial': 'Arial, "Liberation Sans", Arimo, Helvetica, sans-serif',
    'helvetica': 'Helvetica, Arial, "Liberation Sans", Arimo, sans-serif',
    'calibri': 'Calibri, Carlito, "Liberation Sans", Arial, sans-serif',
    'cambria': 'Cambria, Caladea, "Liberation Serif", serif',
    'courier new': '"Courier New", "Liberation Mono", Cousine, monospace',
    'georgia': 'Georgia, "DejaVu Serif", serif', 'garamond': 'Garamond, "EB Garamond", Georgia, serif',
    'palatino': 'Palatino, "Palatino Linotype", "TeX Gyre Pagella", Georgia, serif',
    'verdana': 'Verdana, "DejaVu Sans", sans-serif', 'tahoma': 'Tahoma, "DejaVu Sans", sans-serif',
}
FONTS = ('Times New Roman', 'Arial', 'Helvetica', 'Calibri', 'Cambria', 'Georgia', 'Garamond', 'Palatino', 'Verdana',
         'Tahoma', 'Courier New')
ROLES = ('title', 'authors', 'affiliation', 'heading', 'body', 'caption', 'references', 'note')
ROLE_LABELS = {'title': 'Title', 'authors': 'Authors', 'affiliation': 'Affiliation', 'heading': 'Heading',
               'body': 'Normal text', 'caption': 'Caption', 'references': 'References', 'note': 'Note'}
# What a paragraph of each role looks like unless the document or the paragraph says otherwise ("base" is the page)
ROLE_STYLES = {
    'base': {'font-family': 'Times New Roman', 'font-size': '11pt', 'line-height': '1.15', 'color': '#000000'},
    'title': {'font-size': '14pt', 'font-weight': 'bold', 'text-align': 'center', 'margin-bottom': '6pt'},
    'authors': {'font-size': '12pt', 'text-align': 'center'},
    'affiliation': {'font-size': '12pt', 'font-style': 'italic', 'text-align': 'center', 'margin-bottom': '6pt'},
    'heading': {'font-size': '11pt', 'font-weight': 'bold', 'text-align': 'left', 'margin-top': '6pt',
                'margin-bottom': '2pt'},
    'body': {'text-align': 'justify'},
    'caption': {'font-size': '9pt', 'text-align': 'justify'},
    'references': {'font-size': '10pt', 'text-align': 'left'},
    'note': {'font-size': '11pt', 'text-align': 'left'},
}

BLOCK_TAGS = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'li', 'blockquote', 'figcaption', 'td', 'th'}
INLINE_TAGS = {'span', 'b', 'strong', 'i', 'em', 'u', 's', 'strike', 'del', 'sub', 'sup', 'a', 'font', 'code'}
OTHER_TAGS = {'br', 'hr', 'ul', 'ol', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'colgroup', 'col', 'figure', 'img'}
ALLOWED_TAGS = BLOCK_TAGS | INLINE_TAGS | OTHER_TAGS
VOID_TAGS = {'br', 'hr', 'img', 'col'}
DROP_WITH_CONTENT = {'script', 'style', 'iframe', 'object', 'embed', 'head', 'title', 'meta', 'link', 'svg', 'math',
                     'noscript', 'template', 'form', 'input', 'button', 'select', 'textarea', 'video', 'audio',
                     'canvas'}
ALLOWED_CLASSES = {'ab-fig', 'ab-math', 'ab-pagebreak', 'ab-ph', 'placeholder'}
ALLOWED_STYLE = {'font-family', 'font-size', 'font-weight', 'font-style', 'font-variant', 'text-decoration',
                 'text-decoration-line', 'color', 'background-color', 'text-align', 'line-height', 'margin-top',
                 'margin-bottom', 'margin-left', 'margin-right', 'text-indent', 'padding-left', 'vertical-align',
                 'width', 'height', 'list-style-type', 'letter-spacing', 'border', 'border-color', 'border-width',
                 'border-style', 'white-space'}
DATA_IMAGE = re.compile(r'^data:image/(png|jpeg|gif|svg\+xml);base64,[A-Za-z0-9+/=\s]+$')
MEDIA_PATH = re.compile(r'^media/[A-Za-z0-9_\-. ()]+$')
BAD_VALUE = re.compile(r'url\s*\(|expression\s*\(|javascript:|@import|[<>{}\\]', re.I)
# characters XML does not allow (a paste can bring them): a file that holds one cannot be opened by a word processor
XML_UNSAFE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufdd0-\ufdef\ufffe\uffff]')


def xml_safe(text) -> str:
    """``text`` without the characters an XML file may not hold (control characters, lone surrogates)."""
    return XML_UNSAFE.sub('', str(text if text is not None else ''))


# ============================================================================ styles
def parse_style(text: str) -> dict:
    out = {}
    for part in str(text or '').split(';'):
        if ':' in part:
            key, value = part.split(':', 1)
            key, value = key.strip().lower(), value.strip()
            if key and value:
                out[key] = value
    return out


def clean_style(text: str) -> str:
    keep = []
    for key, value in parse_style(text).items():
        if key in ALLOWED_STYLE and not BAD_VALUE.search(value) and len(value) < 200:
            keep.append(f'{key}: {value}')
    return '; '.join(keep)


def font_stack(name: str) -> str:
    """A CSS font-family with the look-alike fonts a computer without ``name`` has (same widths, so the same
    line breaks on the page, on the phone and in the PDF made on the server)."""
    first = _first_font(name)
    known = FONT_STACKS.get(first.lower())
    if known:
        return known
    return f'"{first}", {SERIF}' if first else SERIF


def _first_font(value: str) -> str:
    first = str(value or '').split(',')[0].strip().strip('"\'')
    return re.sub(r'[^A-Za-z0-9 _\-]', '', first)[:60]


def to_pt(value, base: float = 11.0) -> float | None:
    """A CSS length as points (``11pt``, ``14.6667px``, ``1.2em``, ``120%``, ``x-large`` …)."""
    text = str(value or '').strip().lower()
    names = {'xx-small': 7, 'x-small': 7.5, 'small': 10, 'medium': 12, 'large': 13.5, 'x-large': 18,
             'xx-large': 24, 'xxx-large': 36, 'smaller': base * 0.83, 'larger': base * 1.2}
    if text in names:
        return float(names[text])
    m = re.fullmatch(r'(-?\d*\.?\d+)\s*(pt|px|em|rem|%|mm|cm|in)?', text)
    if not m:
        return None
    number, unit = float(m.group(1)), m.group(2) or 'px'
    factor = {'pt': 1.0, 'px': 0.75, 'em': base, 'rem': 12.0, '%': base / 100.0, 'mm': 72 / 25.4, 'cm': 72 / 2.54,
              'in': 72.0}[unit]
    return number * factor


def to_hex(value) -> str:
    """``#RRGGBB`` of a CSS colour (hex, ``rgb()``, a few names), or '' (transparent, unknown)."""
    text = str(value or '').strip().lower()
    names = {'black': '#000000', 'white': '#FFFFFF', 'red': '#FF0000', 'green': '#008000', 'blue': '#0000FF',
             'yellow': '#FFFF00', 'gray': '#808080', 'grey': '#808080', 'orange': '#FFA500', 'purple': '#800080'}
    if text in names:
        return names[text]
    m = re.fullmatch(r'#([0-9a-f]{3})', text)
    if m:
        return '#' + ''.join(c * 2 for c in m.group(1)).upper()
    m = re.fullmatch(r'#([0-9a-f]{6})([0-9a-f]{2})?', text)
    if m:
        return '#' + m.group(1).upper()
    m = re.fullmatch(r'rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,/\s]+([\d.]+%?))?\s*\)', text)
    if m:
        if m.group(4) is not None and float(m.group(4).rstrip('%')) == 0:
            return ''
        return '#%02X%02X%02X' % tuple(min(255, int(m.group(i))) for i in (1, 2, 3))
    return ''


def line_factor(value, default: float = 1.15) -> float:
    text = str(value or '').strip().lower()
    if not text or text == 'normal':
        return default
    m = re.fullmatch(r'(\d*\.?\d+)(%)?', text)
    if m:
        number = float(m.group(1))
        return number / 100 if m.group(2) else number
    return default


def role_styles(doc: dict | None = None) -> dict:
    """The role styles of a document: the defaults, with what the document (its template) changes."""
    out = {role: dict(props) for role, props in ROLE_STYLES.items()}
    for role, props in ((doc or {}).get('styles') or {}).items():
        if role in out and isinstance(props, dict):
            for key, value in props.items():
                if key in ALLOWED_STYLE and isinstance(value, str) and not BAD_VALUE.search(value):
                    out[role][key] = value
    return out


def doc_css(scope: str, doc: dict | None = None) -> str:
    """The stylesheet of an abstract, for the editor (``scope`` = the page element) and for the exports."""
    styles = role_styles(doc)
    base = dict(styles['base'])
    base['font-family'] = font_stack(base.get('font-family', ''))
    s = scope
    rules = [f'{s} {{ ' + '; '.join(f'{k}: {v}' for k, v in base.items()) + '; overflow-wrap: break-word; }',
             f'{s} p, {s} h1, {s} h2, {s} h3, {s} h4, {s} blockquote {{ margin: 0; font-size: inherit; '
             'font-weight: inherit; }',
             f'{s} p:empty::before {{ content: "\\200B"; }}']
    for role in ROLES:
        props = '; '.join(f'{k}: {v}' for k, v in styles[role].items())
        rules.append(f'{s} [data-role="{role}"] {{ {props}; }}')
    rules += [
        f'{s} ul, {s} ol {{ margin: 0; padding-left: 2em; }}',
        f'{s} table {{ border-collapse: collapse; margin: 4pt 0; }}',
        f'{s} td, {s} th {{ border: 0.5pt solid #000; padding: 2pt 4pt; vertical-align: top; min-width: 1.5em; }}',
        f'{s} td {{ text-align: left; }}',
        f'{s} th {{ font-weight: bold; text-align: center; }}',
        f'{s} figure.ab-fig {{ margin: 4pt 0; max-width: 100%; box-sizing: border-box; break-inside: avoid; }}',
        f'{s} figure.ab-fig[data-wrap="left"] {{ float: left; margin: 2pt 10pt 4pt 0; }}',
        f'{s} figure.ab-fig[data-wrap="right"] {{ float: right; margin: 2pt 0 4pt 10pt; }}',
        f'{s} figure.ab-fig[data-wrap="center"] {{ margin: 4pt auto; }}',
        f'{s} figure.ab-fig img {{ display: block; width: 100%; height: auto; }}',
        f'{s} figure.ab-fig .ab-ph {{ border: 0.75pt solid #000; height: 0; padding: 39% 6pt; text-align: center; '
        'font: 8pt/1.2 Arial, "Liberation Sans", sans-serif; color: #000; }}',
        f'{s} figcaption {{ margin-top: 3pt; }}',
        f'{s} figcaption:not([data-role]) {{ font-size: 9pt; text-align: justify; }}',
        f'{s} .ab-pagebreak {{ break-after: page; page-break-after: always; height: 0; }}',
        f'{s} hr {{ border: 0; border-top: 0.75pt solid #000; margin: 6pt 0; }}',
        f'{s} .ab-math img {{ vertical-align: middle; }}',
        f'{s} a {{ color: #1155CC; text-decoration: underline; }}',
        f'{s} sup, {s} sub, {s} span[style*="vertical-align: su"] {{ line-height: 0; font-size: 0.68em; }}',
    ]
    return '\n'.join(rules)


def page_box(page: dict | None) -> dict:
    """Page size and margins in millimetres: ``{'width', 'height', 'margins': [top, right, bottom, left]}``."""
    page = {**DEFAULT_PAGE, **(page or {})}
    w, h = PAGE_SIZES.get(str(page.get('size')), PAGE_SIZES['A4'])
    if page.get('orientation') == 'landscape':
        w, h = h, w
    margins = page.get('margins_mm')
    if not (isinstance(margins, (list, tuple)) and len(margins) == 4):
        margins = DEFAULT_PAGE['margins_mm']
    out = []
    for value in margins:
        try:
            out.append(min(80.0, max(0.0, float(value))))
        except (TypeError, ValueError):
            out.append(25.0)
    return {'width': w, 'height': h, 'margins': out}


# ============================================================================ cleaning
class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.open: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self.skip or tag in DROP_WITH_CONTENT:
            if tag not in VOID_TAGS and tag not in ('meta', 'link', 'input'):
                self.skip += 1
            return
        if tag == 'font':
            tag_out = 'span'
        elif tag not in ALLOWED_TAGS:
            return
        else:
            tag_out = tag
        a = {k.lower(): xml_safe(v or '') for k, v in attrs}
        keep = []
        style = clean_style(a.get('style', ''))
        if tag == 'font':
            extra = []
            if a.get('color') and to_hex(a['color']):
                extra.append('color: ' + to_hex(a['color']))
            if a.get('face') and _first_font(a['face']):
                extra.append(f"font-family: {_first_font(a['face'])}")
            style = '; '.join(filter(None, [style] + extra))
        classes = [c for c in a.get('class', '').split() if c in ALLOWED_CLASSES]
        if classes:
            keep.append(('class', ' '.join(classes)))
        if a.get('data-role') in ROLES:
            keep.append(('data-role', a['data-role']))
        if tag == 'figure' and a.get('data-wrap') in ('left', 'right', 'center', 'none'):
            keep.append(('data-wrap', a['data-wrap']))
        if a.get('data-latex') and tag == 'span':
            keep.append(('data-latex', a['data-latex'][:4000]))
        if tag == 'img':
            media = a.get('data-media', '')
            src = a.get('src', '')
            if MEDIA_PATH.match(media) and '..' not in media:
                keep.append(('data-media', media))
            elif MEDIA_PATH.match(src) and '..' not in src:
                keep.append(('data-media', src))
            elif DATA_IMAGE.match(src) and len(src) < 3_000_000:
                keep.append(('src', re.sub(r'\s+', '', src)))
            else:
                return                                    # a picture from somewhere else is never loaded
            keep.append(('alt', a.get('alt', '')[:300]))
        if tag == 'a':
            href = a.get('href', '').strip()
            if re.match(r'^(https?://|mailto:)', href, re.I) and len(href) < 2000:
                keep.append(('href', href))
        if tag in ('td', 'th'):
            for key in ('colspan', 'rowspan'):
                if a.get(key, '').isdigit() and 1 < int(a[key]) <= 50:
                    keep.append((key, a[key]))
        if tag in ('p', 'div', 'h1', 'h2', 'h3', 'h4', 'td', 'th') and a.get('align', '').lower() in (
                'left', 'right', 'center', 'justify') and 'text-align' not in style:
            style = '; '.join(filter(None, [style, 'text-align: ' + a['align'].lower()]))
        if style:
            keep.append(('style', style))
        self.out.append('<' + tag_out + ''.join(f' {k}="{escape(v, quote=True)}"' for k, v in keep) + '>')
        if tag not in VOID_TAGS:
            self.open.append(tag_out)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag not in VOID_TAGS and tag not in ('meta', 'link', 'input'):
                self.skip -= 1
            return
        if tag in VOID_TAGS or tag in DROP_WITH_CONTENT:
            return
        tag = 'span' if tag == 'font' else tag
        if tag in self.open:
            while self.open:                              # close what was left open inside it
                top = self.open.pop()
                self.out.append(f'</{top}>')
                if top == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(xml_safe(data), quote=False))

    def result(self) -> str:
        while self.open:
            self.out.append(f'</{self.open.pop()}>')
        return ''.join(self.out)


def sanitize(html: str) -> str:
    """The abstract's HTML with only what the editor writes: no script, no event handler, no outside picture."""
    cleaner = _Cleaner()
    cleaner.feed(str(html or '')[:6_000_000])
    cleaner.close()
    return cleaner.result()


# ============================================================================ blocks and runs
def _run_format(parent: dict, tag: str, attrs: dict, base_pt: float) -> dict:
    f = dict(parent)
    if tag in ('b', 'strong'):
        f['b'] = True
    elif tag in ('i', 'em'):
        f['i'] = True
    elif tag == 'u':
        f['u'] = True
    elif tag in ('s', 'strike', 'del'):
        f['s'] = True
    elif tag == 'sup':
        f['sup'], f['sub'] = True, False
    elif tag == 'sub':
        f['sub'], f['sup'] = True, False
    elif tag == 'code':
        f['font'] = 'Courier New'
    elif tag == 'a' and attrs.get('href'):
        f['href'] = attrs['href']
    _apply_css(f, parse_style(attrs.get('style', '')), base_pt)
    return f


def _apply_css(f: dict, css: dict, base_pt: float = 11.0):
    if 'font-family' in css and _first_font(css['font-family']):
        f['font'] = _first_font(css['font-family'])
    if 'font-size' in css:
        size = to_pt(css['font-size'], f.get('size') or base_pt)
        if size:
            f['size'] = round(min(400.0, max(1.0, size)), 2)
    if 'font-weight' in css:
        weight = css['font-weight'].lower()
        f['b'] = weight in ('bold', 'bolder') or (weight.isdigit() and int(weight) >= 600)
    if 'font-style' in css:
        f['i'] = css['font-style'].lower() in ('italic', 'oblique')
    for key in ('text-decoration', 'text-decoration-line'):
        if key in css:
            value = css[key].lower()
            if 'underline' in value:
                f['u'] = True
            if 'line-through' in value:
                f['s'] = True
            if value.strip() == 'none':
                f['u'] = f['s'] = False
    if 'color' in css and to_hex(css['color']):
        f['color'] = to_hex(css['color'])
    if 'background-color' in css:
        f['bg'] = to_hex(css['background-color'])
    if 'vertical-align' in css:
        value = css['vertical-align'].lower()
        f['sup'], f['sub'] = value == 'super', value == 'sub'


def _block_style(css: dict, base_pt: float) -> dict:
    out = {}
    if css.get('text-align', '').lower() in ('left', 'right', 'center', 'justify'):
        out['align'] = css['text-align'].lower()
    if 'line-height' in css:
        out['line'] = line_factor(css['line-height'])
    for key, name in (('margin-top', 'before'), ('margin-bottom', 'after'), ('margin-left', 'left'),
                      ('padding-left', 'left'), ('margin-right', 'right'), ('text-indent', 'first')):
        if key in css:
            value = to_pt(css[key], base_pt)
            if value is not None:
                out[name] = round(out.get(name, 0.0) + value if name == 'left' else value, 2)
    return out


class _Reader(HTMLParser):
    """HTML (already cleaned) → blocks: paragraphs with runs, lists, tables, figures, rules and page breaks."""

    def __init__(self, styles: dict):
        super().__init__(convert_charrefs=True)
        self.styles = styles
        base = styles['base']
        self.base_pt = to_pt(base.get('font-size'), 11.0) or 11.0
        self.base_format = {'font': _first_font(base.get('font-family', '')) or 'Times New Roman', 'size': self.base_pt,
                            'color': to_hex(base.get('color')) or '#000000'}
        self.base_line = line_factor(base.get('line-height'))
        self.blocks: list[dict] = []
        self.containers: list[list] = [self.blocks]
        self.formats: list[tuple[str, dict]] = []          # open inline tags
        self.para: dict | None = None
        self.para_tag = ''
        self.lists: list[dict] = []
        self.tables: list[dict] = []
        self.figure: dict | None = None
        self.math = 0
        self._math_run: dict | None = None
        self.skip_ph = 0

    # ---- paragraphs
    def _format(self) -> dict:
        return self.formats[-1][1] if self.formats else (self.para or {}).get('_format', self.base_format)

    def _start_para(self, tag: str, attrs: dict, role: str = ''):
        self._end_para()
        role = role or attrs.get('data-role') or ('heading' if tag in ('h1', 'h2', 'h3', 'h4') else
                                                   'caption' if tag == 'figcaption' else 'body')
        if role not in ROLES:
            role = 'body'
        rs = self.styles[role]
        fmt = dict(self.base_format)
        if self.tables and tag in ('p', 'div', 'td', 'th'):
            fmt.update(self.tables[-1].get('_cell_format') or {})
        _apply_css(fmt, rs, self.base_pt)
        if tag == 'th':
            fmt['b'] = True
        style = {'align': 'left', 'line': self.base_line, 'before': 0.0, 'after': 0.0, 'left': 0.0, 'right': 0.0,
                 'first': 0.0}
        style.update(_block_style(rs, fmt['size']))
        if tag in ('td', 'th'):                             # as the page shows a cell: left, a header cell centred
            style['align'] = 'center' if tag == 'th' else 'left'
        css = parse_style(attrs.get('style', ''))
        _apply_css(fmt, css, self.base_pt)
        style.update(_block_style(css, fmt['size']))
        self.para = {'type': 'para', 'role': role, 'runs': [], '_format': fmt, **style}
        if tag in ('h1', 'h2', 'h3', 'h4'):
            self.para['level'] = int(tag[1])
        if tag == 'li' and self.lists:
            current = self.lists[-1]
            current['n'] += 1
            self.para['list'] = {'kind': current['kind'], 'depth': len(self.lists) - 1, 'n': current['n'],
                                 'id': current['id']}
        self.para_tag = tag
        self.formats = []

    def _end_para(self):
        para, self.para = self.para, None
        self.formats = []
        if para is None:
            return
        runs = para['runs']
        while runs and runs[-1].get('br'):                 # a trailing line break is the browser's filler
            runs.pop()
        if self.figure is not None and self.para_tag == 'figcaption':
            self.figure['caption'] = para
            return
        if not runs and para.get('list') is None and self.para_tag in ('div', 'td', 'th'):
            if self.para_tag == 'div':
                return
        self.containers[-1].append(para)

    def _ensure_para(self):
        if self.para is None:
            self._start_para('p', {})

    def _add_run(self, run: dict):
        self._ensure_para()
        runs = self.para['runs']
        if runs and 'text' in run and 'text' in runs[-1] and all(
                runs[-1].get(k) == run.get(k) for k in ('b', 'i', 'u', 's', 'sup', 'sub', 'font', 'size', 'color',
                                                         'bg', 'href')):
            runs[-1]['text'] += run['text']
        else:
            runs.append(run)

    # ---- parser events
    def handle_starttag(self, tag, attrs):
        a = {k: (v or '') for k, v in attrs}
        classes = a.get('class', '').split()
        if self.math:
            if tag == 'img' and self._math_run is not None:  # the formula as the engine drew it (an SVG picture)
                css = parse_style(a.get('style', ''))
                self._math_run['data'] = a.get('src', '')
                self._math_run['width'] = to_pt(css.get('width'), self.base_pt) if css.get('width') else None
            if tag not in VOID_TAGS:
                self.math += 1
            return
        if self.skip_ph:
            if tag not in VOID_TAGS:
                self.skip_ph += 1
            return
        if tag == 'span' and 'ab-math' in classes:
            fmt = self._format()
            self._ensure_para()
            self._math_run = {'math': a.get('data-latex', ''), **{k: v for k, v in fmt.items() if k != 'href'}}
            self.para['runs'].append(self._math_run)
            self.math = 1
            return
        if tag == 'figure':
            self._end_para()
            css = parse_style(a.get('style', ''))
            width = css.get('width', '')
            pct = float(width[:-1]) if re.fullmatch(r'\d*\.?\d+%', width) else None
            self.figure = {'type': 'figure', 'wrap': a.get('data-wrap') or 'none', 'width_pct': pct, 'src': '',
                           'data': '', 'alt': '', 'caption': None, 'placeholder': 'placeholder' in classes,
                           'placeholder_text': ''}
            return
        if tag == 'img':
            src = a.get('data-media') or ''
            data = a.get('src') if not src else ''
            if self.figure is not None:
                self.figure.update(src=src, data=data or '', alt=a.get('alt', ''))
            else:
                css = parse_style(a.get('style', ''))
                self._add_run({'img': src, 'data': data or '', 'alt': a.get('alt', ''),
                               'width': to_pt(css.get('width'), self.base_pt) if css.get('width') and
                               not css['width'].endswith('%') else None})
            return
        if tag == 'div' and 'ab-ph' in classes and self.figure is not None:
            self.skip_ph = 1
            return
        if tag == 'div' and 'ab-pagebreak' in classes:
            self._end_para()
            self.containers[-1].append({'type': 'pagebreak'})
            self.skip_ph = 1
            return
        if tag == 'br':
            if self.para is not None:
                self._add_run({'br': True})
            return
        if tag == 'hr':
            self._end_para()
            self.containers[-1].append({'type': 'hr'})
            return
        if tag in ('ul', 'ol'):
            self._end_para()
            self._list_id = getattr(self, '_list_id', 0) + 1
            self.lists.append({'kind': tag, 'n': 0, 'id': self._list_id})
            return
        if tag == 'table':
            self._end_para()
            self.tables.append({'type': 'table', 'rows': []})
            return
        if tag == 'tr' and self.tables:
            self.tables[-1]['rows'].append([])
            return
        if tag in ('td', 'th') and self.tables:
            self._end_para()
            table = self.tables[-1]
            if not table['rows']:
                table['rows'].append([])
            cell = {'blocks': [], 'header': tag == 'th', 'colspan': int(a.get('colspan') or 1),
                    'rowspan': int(a.get('rowspan') or 1)}
            table['rows'][-1].append(cell)
            self.containers.append(cell['blocks'])
            cell_css = parse_style(a.get('style', ''))
            cell_format: dict = {}
            _apply_css(cell_format, cell_css, self.base_pt)
            table['_cell_format'] = cell_format
            table['_cell_align'] = cell_css.get('text-align', '')
            self._start_para(tag, {'style': a.get('style', '')})
            return
        if tag in BLOCK_TAGS:
            if tag == 'div' and self.para is not None and not self.para['runs'] and self.para_tag in ('td', 'th', 'li'):
                return                                     # a wrapper inside a cell or list item
            if tag in ('p', 'div') and self.para is not None and self.para_tag == 'li' and not self.para['runs']:
                _apply_css(self.para['_format'], parse_style(a.get('style', '')), self.base_pt)
                self.para.update(_block_style(parse_style(a.get('style', '')), self.para['_format']['size']))
                return
            self._start_para(tag, a)
            return
        if tag in INLINE_TAGS:
            self._ensure_para()
            self.formats.append((tag, _run_format(self._format(), tag, a, self.base_pt)))

    def handle_endtag(self, tag):
        if self.math:
            self.math -= 1
            return
        if self.skip_ph:
            self.skip_ph -= 1
            return
        if tag == 'figure' and self.figure is not None:
            self._end_para()
            figure, self.figure = self.figure, None
            self.containers[-1].append(figure)
            return
        if tag in ('ul', 'ol') and self.lists:
            self._end_para()
            self.lists.pop()
            return
        if tag in ('td', 'th') and self.tables:
            self._end_para()
            if len(self.containers) > 1:
                cell_blocks = self.containers.pop()
                if not cell_blocks:
                    cell_blocks.append({'type': 'para', 'role': 'body', 'runs': [], 'align': 'left',
                                        'line': self.base_line, 'before': 0.0, 'after': 0.0, 'left': 0.0,
                                        'right': 0.0, 'first': 0.0, '_format': dict(self.base_format)})
            return
        if tag == 'table' and self.tables:
            self._end_para()
            table = self.tables.pop()
            table.pop('_cell_format', None)
            table.pop('_cell_align', None)
            table['rows'] = [row for row in table['rows'] if row]
            if table['rows']:
                self.containers[-1].append(table)
            return
        if tag in BLOCK_TAGS:
            if tag == self.para_tag or tag in ('p', 'h1', 'h2', 'h3', 'h4', 'li', 'figcaption', 'blockquote'):
                self._end_para()
            return
        if tag in INLINE_TAGS:
            for i in range(len(self.formats) - 1, -1, -1):
                if self.formats[i][0] == tag:
                    del self.formats[i:]
                    break

    def handle_data(self, data):
        if self.math:
            return
        if self.skip_ph:
            if self.figure is not None:
                self.figure['placeholder_text'] = (self.figure['placeholder_text'] + ' ' + data.strip()).strip()
            return
        text = re.sub(r'[ \t\r\n\f]+', ' ', xml_safe(data)).replace('\u200b', '')
        if not text:
            return
        if self.para is None and not text.strip():
            return                                         # white space between blocks
        fmt = self._format()
        self._add_run({'text': text, **fmt})

    def result(self) -> list[dict]:
        self._end_para()
        for block in _walk(self.blocks):
            block.pop('_format', None)
            if block['type'] == 'para':
                _trim(block['runs'])
        return self.blocks


def _walk(blocks):
    for block in blocks:
        yield block
        if block['type'] == 'table':
            for row in block['rows']:
                for cell in row:
                    yield from _walk(cell['blocks'])
        elif block['type'] == 'figure' and block.get('caption'):
            yield block['caption']


def _trim(runs: list):
    if runs and 'text' in runs[0]:
        runs[0]['text'] = runs[0]['text'].lstrip()
    if runs and 'text' in runs[-1]:
        runs[-1]['text'] = runs[-1]['text'].rstrip()
    runs[:] = [r for r in runs if r.get('text') != '']


def parse(html: str, doc: dict | None = None) -> list[dict]:
    """The blocks of an abstract. A paragraph: ``{'type': 'para', 'role', 'runs', 'align', 'line', 'before',
    'after', 'left', 'right', 'first', 'list'?}``; a run: ``{'text', 'b', 'i', 'u', 's', 'sup', 'sub', 'font',
    'size', 'color', 'bg', 'href'}``, ``{'br': True}``, ``{'math': latex}`` or ``{'img': media path}``; also
    ``table`` (rows of cells with blocks), ``figure`` (src, wrap, width_pct, caption paragraph), ``hr``,
    ``pagebreak``."""
    reader = _Reader(role_styles(doc))
    reader.feed(sanitize(html))
    reader.close()
    return reader.result()


def run_text(runs: list) -> str:
    return ''.join('\n' if r.get('br') else ('$' + r['math'] + '$') if r.get('math') else r.get('text', '')
                   for r in runs)


def is_empty(html: str) -> bool:
    return not any(b['type'] != 'para' or run_text(b['runs']).strip() for b in parse(html))


# ============================================================================ the parts of an abstract
def parts(html: str, doc: dict | None = None) -> dict:
    """What a poster needs from an abstract: ``{'title', 'authors', 'affiliations', 'body', 'figures',
    'references', 'headings'}`` — paragraphs (with their runs) by role. Paragraphs without a role (an imported
    file) are told apart by where they are and how they look."""
    blocks = parse(html, doc)
    out = {'title': None, 'authors': [], 'affiliations': [], 'body': [], 'figures': [], 'references': []}
    paras = [b for b in blocks if b['type'] == 'para' and run_text(b['runs']).strip()]
    has_roles = any(p['role'] not in ('body',) for p in paras)
    in_refs = False
    seen_body = False
    for block in blocks:
        if block['type'] == 'figure':
            if block.get('src') or block.get('data'):
                out['figures'].append(block)
            continue
        if block['type'] == 'table':
            out['body'].append(block)
            continue
        if block['type'] != 'para':
            continue
        text = run_text(block['runs']).strip()
        if not text:
            continue
        role = block['role']
        if not has_roles:                                  # guess: the title first, centred lines, then the text
            size = max((r.get('size') or 0) for r in block['runs'])
            centred = block.get('align') == 'center'
            if out['title'] is None and not seen_body:
                role = 'title'
            elif not seen_body and centred:
                italic = all(r.get('i') for r in block['runs'] if r.get('text', '').strip())
                role = 'affiliation' if italic else 'authors'
            elif re.match(r'^(references?|literature)\b', text, re.I) or in_refs or re.match(r'^\[1\]', text):
                role = 'references'
            elif re.match(r'^(fig(ure)?\.?|table)\s*\d+', text, re.I) and size and size < 11:
                role = 'caption'
            else:
                role = 'body'
        if role == 'title' and out['title'] is None:
            out['title'] = block
        elif role == 'title':
            out['body'].append(block)
        elif role == 'authors':
            out['authors'].append(block)
        elif role == 'affiliation':
            out['affiliations'].append(block)
        elif role == 'references':
            in_refs = True
            out['references'].append(block)
        elif role == 'caption':
            if out['figures'] and not out['figures'][-1].get('caption'):
                out['figures'][-1]['caption'] = block
        elif role == 'note':
            continue                                       # instructions of the template stay off the poster
        else:
            seen_body = True
            out['body'].append(block)
    return out


# ============================================================================ plain text, Markdown, LaTeX
def to_text(blocks: list) -> str:
    lines = []
    for block in blocks:
        kind = block['type']
        if kind == 'para':
            text = run_text(block['runs']).strip()
            info = block.get('list')
            if info:
                text = ('  ' * info['depth']) + (f"{info['n']}. " if info['kind'] == 'ol' else '- ') + text
                lines.append(text)
            else:
                lines.append(text)
                lines.append('')
        elif kind == 'figure':
            caption = run_text(block['caption']['runs']).strip() if block.get('caption') else ''
            lines += [f'[{caption or block.get("alt") or "Figure"}]', '']
        elif kind == 'table':
            for row in block['rows']:
                lines.append('\t'.join(' '.join(run_text(b['runs']).strip() for b in cell['blocks']
                                                if b['type'] == 'para') for cell in row))
            lines.append('')
        elif kind == 'hr':
            lines += ['-' * 40, '']
    text = '\n'.join(lines)
    return re.sub(r'\n{3,}', '\n\n', text).strip() + '\n'


def _md_runs(runs: list, base: dict | None = None) -> str:
    base = base or {}
    out = []
    for r in runs:
        if r.get('br'):
            out.append('  \n')
            continue
        if r.get('math') is not None:
            out.append('$' + r['math'] + '$')
            continue
        if 'img' in r:
            out.append(f"![{r.get('alt', '')}]({r['img']})" if r.get('img') else '')
            continue
        text = re.sub(r'([\\`*_\[\]#])', r'\\\1', r.get('text', ''))
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):] if text.strip() else ''
        core = text.strip()
        if not core:
            out.append(text)
            continue
        if r.get('sup'):
            core = f'<sup>{core}</sup>'
        elif r.get('sub'):
            core = f'<sub>{core}</sub>'
        if r.get('b') and not base.get('b'):
            core = f'**{core}**'
        if r.get('i') and not base.get('i'):
            core = f'*{core}*'
        if r.get('s'):
            core = f'~~{core}~~'
        if r.get('u'):
            core = f'<u>{core}</u>'
        if r.get('href'):
            core = f"[{core}]({r['href']})"
        out.append(lead + core + trail)
    return ''.join(out).strip()


def to_markdown(blocks: list, doc: dict | None = None) -> str:
    styles = role_styles(doc)
    lines = []
    in_list = False

    def role_format(role):
        fmt = {}
        _apply_css(fmt, styles.get(role, {}))
        return fmt
    for block in blocks:
        kind = block['type']
        info = block.get('list') if kind == 'para' else None
        if in_list and not info:
            lines.append('')
        in_list = bool(info)
        if kind == 'para':
            if info:
                text = _md_runs(block['runs'])
                lines.append(('   ' * info['depth']) + (f"{info['n']}. " if info['kind'] == 'ol' else '- ') + text)
                continue
            role = block['role']
            text = _md_runs(block['runs'], {'b': True, 'i': True} if role in ('title', 'heading', 'caption')
                            else role_format(role))
            if not text:
                continue
            if role == 'title':
                lines += ['# ' + text, '']
            elif role == 'heading':
                lines += ['#' * min(4, block.get('level', 2)) + ' ' + text, '']
            elif role in ('caption', 'affiliation'):
                lines += ['*' + text + '*', '']
            else:
                lines += [text, '']
        elif kind == 'figure':
            caption = _md_runs(block['caption']['runs'], {'b': True, 'i': True}) if block.get('caption') else ''
            if block.get('src'):
                lines += [f"![{block.get('alt') or 'Figure'}]({block['src']})", '']
            if caption:
                lines += ['*' + caption + '*', '']
        elif kind == 'table':
            rows = [[' '.join(_md_runs(b['runs'], {'b': cell['header']}) for b in cell['blocks']
                              if b['type'] == 'para').replace('|', '\\|') for cell in row] for row in block['rows']]
            width = max(len(r) for r in rows)
            rows = [r + [''] * (width - len(r)) for r in rows]
            lines.append('| ' + ' | '.join(rows[0]) + ' |')
            lines.append('|' + ' --- |' * width)
            lines += ['| ' + ' | '.join(r) + ' |' for r in rows[1:]]
            lines.append('')
        elif kind == 'hr':
            lines += ['---', '']
        elif kind == 'pagebreak':
            lines += ['<div style="page-break-after: always"></div>', '']
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip() + '\n'


_TEX = {'\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#', '_': r'\_', '{': r'\{',
        '}': r'\}', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}', '\u00a0': '~', '\u2013': '--',
        '\u2014': '---', '\u00b0': r'\textdegree{}', '\u00b5': r'\textmu{}', '\u00b1': r'$\pm$', '\u00d7': r'$\times$',
        '\u2264': r'$\leq$', '\u2265': r'$\geq$', '\u2248': r'$\approx$', '\u2192': r'$\rightarrow$',
        '\u221e': r'$\infty$', '\u00c5': r'\AA{}', '\u2212': r'$-$', '\u2032': r"$'$"}
_GREEK = dict(zip('αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ',
                  ['alpha', 'beta', 'gamma', 'delta', 'varepsilon', 'zeta', 'eta', 'theta', 'iota', 'kappa', 'lambda',
                   'mu', 'nu', 'xi', 'pi', 'rho', 'sigma', 'tau', 'upsilon', 'varphi', 'chi', 'psi', 'omega', 'Gamma',
                   'Delta', 'Theta', 'Lambda', 'Xi', 'Pi', 'Sigma', 'Phi', 'Psi', 'Omega']))


def tex_escape(text: str) -> str:
    return ''.join(_TEX.get(c) or (f'$\\{_GREEK[c]}$' if c in _GREEK else c) for c in text)


def _tex_runs(runs: list, base: dict) -> str:
    out = []
    for r in runs:
        if r.get('br'):
            out.append('\\\\\n')
            continue
        if r.get('math') is not None:
            source = r['math'].strip()
            out.append(source if source.startswith(('$', '\\(', '\\[', '\\begin')) else '$' + source + '$')
            continue
        if 'img' in r:
            if r.get('img'):
                out.append('\\includegraphics[height=1.2em]{' + r['img'] + '}')
            continue
        text = tex_escape(r.get('text', ''))
        if not text.strip():
            out.append(text)
            continue
        if r.get('sup'):
            text = '\\textsuperscript{' + text + '}'
        elif r.get('sub'):
            text = '\\textsubscript{' + text + '}'
        if r.get('b') and not base.get('b'):
            text = '\\textbf{' + text + '}'
        if r.get('i') and not base.get('i'):
            text = '\\textit{' + text + '}'
        if r.get('u'):
            text = '\\underline{' + text + '}'
        if r.get('s'):
            text = '\\sout{' + text + '}'
        if r.get('color') and r['color'] not in ('#000000', base.get('color', '#000000')):
            text = '\\textcolor[HTML]{' + r['color'][1:] + '}{' + text + '}'
        if r.get('href'):
            text = '\\href{' + r['href'].replace('%', '\\%').replace('#', '\\#') + '}{' + text + '}'
        out.append(text)
    return ''.join(out).strip()


def to_latex(blocks: list, doc: dict | None = None) -> str:
    """A LaTeX file of the abstract (compiles with pdfLaTeX; figures are the files of ``media/``)."""
    doc = doc or {}
    box = page_box(doc.get('page'))
    styles = role_styles(doc)
    base_pt = to_pt(styles['base'].get('font-size'), 11.0) or 11.0
    font = _first_font(styles['base'].get('font-family', '')).lower()
    font_package = '\\usepackage{mathptmx}' if 'times' in font or 'liberation serif' in font else \
        '\\usepackage{helvet}\\renewcommand{\\familydefault}{\\sfdefault}' if font in ('arial', 'helvetica') else ''
    t, r_, b_, l_ = box['margins']
    struck = any(r.get('s') for b in _walk(blocks) if b['type'] == 'para' for r in b['runs'])
    head = [
        '\\documentclass[%dpt]{article}' % (10 if base_pt < 10.5 else 11 if base_pt < 11.5 else 12),
        '\\usepackage[T1]{fontenc}', '\\usepackage[utf8]{inputenc}', font_package,
        '\\usepackage[paperwidth=%.1fmm,paperheight=%.1fmm,top=%.1fmm,right=%.1fmm,bottom=%.1fmm,left=%.1fmm]{geometry}'
        % (box['width'], box['height'], t, r_, b_, l_),
        '\\usepackage{graphicx}', '\\usepackage{wrapfig}', '\\usepackage{amsmath,amssymb}', '\\usepackage{xcolor}',
        '\\usepackage[normalem]{ulem}' if struck else None, '\\usepackage{textcomp}',
        '\\usepackage[hidelinks]{hyperref}',
        '\\usepackage{caption}', '\\captionsetup{font=footnotesize,labelformat=empty}',
        '\\setlength{\\parindent}{0pt}', '\\setlength{\\parskip}{0pt}', '\\pagestyle{empty}', '',
        '\\begin{document}', '']
    body: list[str] = []
    open_list: list[str] = []

    def close_lists(depth=0):
        while len(open_list) > depth:
            body.append('\\end{' + open_list.pop() + '}')

    for block in blocks:
        kind = block['type']
        info = block.get('list') if kind == 'para' else None
        if not info:
            close_lists()
        if kind == 'para':
            fmt = {}
            _apply_css(fmt, styles[block['role']], base_pt)
            text = _tex_runs(block['runs'], fmt)
            if info:
                env = 'enumerate' if info['kind'] == 'ol' else 'itemize'
                close_lists(info['depth'] + 1)
                while len(open_list) < info['depth'] + 1:
                    open_list.append(env)
                    body.append('\\begin{' + env + '}\\setlength{\\itemsep}{0pt}')
                body.append('  \\item ' + text)
                continue
            if not text:
                body.append('\\medskip')
                continue
            size = max((r.get('size') or base_pt) for r in block['runs'] if 'text' in r) if any(
                'text' in r for r in block['runs']) else base_pt
            if abs(size - base_pt) > 0.4:
                text = '{\\fontsize{%g}{%g}\\selectfont %s\\par}' % (size, round(size * 1.2, 1), text)
            if fmt.get('b'):
                text = '\\textbf{' + text + '}' if not text.startswith('{\\fontsize') else text.replace(
                    '\\selectfont ', '\\selectfont\\bfseries ', 1)
            if fmt.get('i'):
                text = '\\textit{' + text + '}' if not text.startswith('{\\fontsize') else text.replace(
                    '\\selectfont', '\\selectfont\\itshape', 1)
            align = block.get('align')
            if align == 'center':
                text = '\\begin{center}\n' + text + '\n\\end{center}'
            elif align == 'right':
                text = '\\begin{flushright}\n' + text + '\n\\end{flushright}'
            elif align == 'left' and block['role'] == 'body':
                text = '{\\raggedright ' + text + '\\par}'
            if block.get('before'):
                body.append('\\vspace{%gpt}' % block['before'])
            body.append(text)
            if block.get('after'):
                body.append('\\vspace{%gpt}' % block['after'])
            body.append('')
        elif kind == 'figure':
            caption = _tex_runs(block['caption']['runs'], {}) if block.get('caption') else ''
            width = (block.get('width_pct') or 45.0) / 100.0
            picture = ('\\includegraphics[width=\\linewidth]{' + block['src'] + '}') if block.get('src') else \
                '\\fbox{\\parbox[c][0.75\\linewidth][c]{0.95\\linewidth}{\\centering Figure}}'
            if block.get('wrap') in ('left', 'right'):
                body += ['\\begin{wrapfigure}{%s}{%.2f\\textwidth}' % ('l' if block['wrap'] == 'left' else 'r', width),
                         '  \\centering', '  ' + picture] + (['  \\caption{' + caption + '}'] if caption else []) + \
                        ['\\end{wrapfigure}']
            else:
                body += ['\\begin{figure}[h]', '  \\centering',
                         '  \\begin{minipage}{%.2f\\textwidth}' % width, '  ' + picture] + \
                        (['  \\caption{' + caption + '}'] if caption else []) + ['  \\end{minipage}', '\\end{figure}', '']
        elif kind == 'table':
            columns = max(sum(c['colspan'] for c in row) for row in block['rows'])
            body += ['\\begin{center}', '\\begin{tabular}{|' + 'l|' * columns + '}', '\\hline']
            for row in block['rows']:
                cells = []
                for cell in row:
                    text = ' '.join(_tex_runs(b['runs'], {'b': cell['header']}) for b in cell['blocks']
                                    if b['type'] == 'para')
                    if cell['header']:
                        text = '\\textbf{' + text + '}'
                    cells.append('\\multicolumn{%d}{|l|}{%s}' % (cell['colspan'], text) if cell['colspan'] > 1 else text)
                body.append(' & '.join(cells) + ' \\\\ \\hline')
            body += ['\\end{tabular}', '\\end{center}', '']
        elif kind == 'hr':
            body += ['\\noindent\\rule{\\linewidth}{0.4pt}', '']
        elif kind == 'pagebreak':
            body += ['\\newpage', '']
    close_lists()
    return '\n'.join(line for line in head if line is not None) + '\n'.join(body).rstrip() + '\n\n\\end{document}\n'


# ============================================================================ RTF
def _rtf_text(text: str) -> str:
    out = []
    for c in text:
        code = ord(c)
        if c in '\\{}':
            out.append('\\' + c)
        elif code < 128:
            out.append(c)
        elif code < 0x10000:
            out.append('\\u%d?' % (code if code < 32768 else code - 65536))
        else:
            code -= 0x10000
            for unit in (0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)):
                out.append('\\u%d?' % (unit - 65536))
    return ''.join(out)


def to_rtf(blocks: list, doc: dict | None = None, images=None) -> bytes:
    """Rich Text Format: text with its character and paragraph formatting, lists, simple tables and pictures
    (in the line; RTF has no text wrap). ``images(src, data) -> (png or jpeg bytes, width_px, height_px)``."""
    doc = doc or {}
    box = page_box(doc.get('page'))
    fonts: list[str] = []
    colors: list[str] = []

    def font(name):
        name = name or 'Times New Roman'
        if name not in fonts:
            fonts.append(name)
        return fonts.index(name)

    def color(value):
        if not value:
            return 0
        if value not in colors:
            colors.append(value)
        return colors.index(value) + 1

    def runs_rtf(runs):
        out = []
        for r in runs:
            if r.get('br'):
                out.append('\\line ')
                continue
            if r.get('math') is not None:
                out.append('{\\i ' + _rtf_text(r['math']) + '}')
                continue
            if 'img' in r:
                out.append(picture(r.get('img'), r.get('data'), r.get('width')))
                continue
            codes = '\\f%d\\fs%d' % (font(r.get('font')), round((r.get('size') or 11) * 2))
            codes += '\\b' if r.get('b') else ''
            codes += '\\i' if r.get('i') else ''
            codes += '\\ul' if r.get('u') or r.get('href') else ''
            codes += '\\strike' if r.get('s') else ''
            codes += '\\super' if r.get('sup') else '\\sub' if r.get('sub') else ''
            if r.get('color') and r['color'] != '#000000':
                codes += '\\cf%d' % color(r['color'])
            if r.get('bg'):
                codes += '\\highlight%d' % color(r['bg'])
            out.append('{' + codes + ' ' + _rtf_text(r.get('text', '')) + '}')
        return ''.join(out)

    def picture(src, data, width_pt=None, max_pt=None):
        got = images(src, data) if images else None
        if not got:
            return ''
        raw, w_px, h_px, kind = got
        width = width_pt or min(max_pt or 400.0, w_px * 0.75)
        height = width * h_px / max(1, w_px)
        return ('{\\pict\\%s\\picw%d\\pich%d\\picwgoal%d\\pichgoal%d ' % (
            'jpegblip' if kind == 'jpeg' else 'pngblip', w_px, h_px, round(width * 20), round(height * 20))
            + raw.hex() + '}')

    def para_rtf(block, in_table=False):
        codes = '\\pard' + ('\\intbl' if in_table else '')
        codes += {'center': '\\qc', 'right': '\\qr', 'justify': '\\qj'}.get(block.get('align'), '\\ql')
        codes += '\\sb%d\\sa%d' % (round(block.get('before', 0) * 20), round(block.get('after', 0) * 20))
        codes += '\\sl%d\\slmult1' % round(block.get('line', 1.15) / 1.15 * 240)
        left = block.get('left', 0)
        text = runs_rtf(block['runs'])
        info = block.get('list')
        if info:
            left += 18 * (info['depth'] + 1)
            mark = f"{info['n']}." if info['kind'] == 'ol' else '\\bullet'
            codes += '\\fi-%d' % 360
            text = '{' + mark + '\\tab}' + text
        elif block.get('first'):
            codes += '\\fi%d' % round(block['first'] * 20)
        if left:
            codes += '\\li%d' % round(left * 20)
        return codes + ' ' + text

    content_width = (box['width'] - box['margins'][1] - box['margins'][3]) * 72 / 25.4
    body = []
    for block in blocks:
        kind = block['type']
        if kind == 'para':
            body.append(para_rtf(block) + '\\par')
        elif kind == 'figure':
            width = content_width * (block.get('width_pct') or 45.0) / 100.0
            pic = picture(block.get('src'), block.get('data'), width)
            if pic:
                body.append('\\pard\\qc ' + pic + '\\par')
            if block.get('caption'):
                body.append(para_rtf(block['caption']) + '\\par')
        elif kind == 'table':
            columns = max(sum(c['colspan'] for c in row) for row in block['rows'])
            col = content_width / columns
            for row in block['rows']:
                line, edge = '\\trowd\\trgaph60', 0.0
                for cell in row:
                    edge += col * cell['colspan']
                    line += ('\\clbrdrt\\brdrs\\brdrw10\\clbrdrl\\brdrs\\brdrw10\\clbrdrb\\brdrs\\brdrw10'
                             '\\clbrdrr\\brdrs\\brdrw10\\cellx%d' % round(edge * 20))
                for cell in row:
                    paras = [b for b in cell['blocks'] if b['type'] == 'para']
                    line += '\\par'.join(para_rtf(p, True) for p in paras) + '\\cell'
                body.append(line + '\\row')
        elif kind == 'hr':
            body.append('\\pard\\brdrb\\brdrs\\brdrw10\\brsp20 \\par')
        elif kind == 'pagebreak':
            body.append('\\page')
    mm = lambda v: round(v * 1440 / 25.4)       # noqa: E731
    head = ('{\\rtf1\\ansi\\ansicpg1252\\deff0\\uc1{\\fonttbl' +
            ''.join('{\\f%d\\fnil %s;}' % (i, _rtf_text(name)) for i, name in enumerate(fonts or ['Times New Roman']))
            + '}{\\colortbl;' + ''.join('\\red%d\\green%d\\blue%d;' % (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
                                        for c in colors) + '}'
            + '\\paperw%d\\paperh%d\\margt%d\\margr%d\\margb%d\\margl%d' % (
                mm(box['width']), mm(box['height']), *(mm(m) for m in box['margins']))
            + ('\\landscape' if box['width'] > box['height'] else '') + '\\widowctrl\n')
    return (head + '\n'.join(body) + '}').encode('ascii', 'replace')


# ============================================================================ a page that stands alone (HTML, PDF)
def doc_families(doc: dict | None) -> list[str]:
    """0.22: the font names an abstract uses (its page font, the fonts of its styles and of its text)."""
    from . import fonts
    doc = doc or {}
    styles = role_styles(doc)
    names = [_first_font(styles['base'].get('font-family', '')) or 'Times New Roman']
    names += [_first_font(props['font-family']) for props in styles.values() if props.get('font-family')]
    names += ['Arial']                                        # the placeholder of an empty figure
    out, seen = [], set()
    for name in names + fonts.families_in(doc.get('html') or ''):
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def standalone_html(html: str, doc: dict | None = None, media=None, title: str = '', font_css: str = '') -> str:
    """The abstract as one HTML file: its stylesheet, the page size for printing, pictures inside the file.
    ``media(path) -> (bytes, mime type)`` gives the pictures of ``media/``. ``font_css`` (0.22): ``@font-face``
    rules giving each font name of the document the very font files the editor shows (``fonts.face_css``)."""
    doc = doc or {}
    box = page_box(doc.get('page'))
    t, r, b, l_ = box['margins']
    clean = sanitize(html)

    def embed(match):
        path = unescape(match.group(1))
        got = media(path) if media else None
        if not got:
            return 'alt="'
        data, mime = got
        return f'src="data:{mime};base64,{base64.b64encode(data).decode()}" alt="'
    clean = re.sub(r'data-media="([^"]+)"\s+alt="', embed, clean)
    css = doc_css('.ab-doc', doc)
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title or doc.get("title") or "Abstract")}</title>\n<style>\n'
            f'{font_css}\n'
            f'@page {{ size: {box["width"]}mm {box["height"]}mm; margin: {t}mm {r}mm {b}mm {l_}mm; }}\n'
            'html, body { margin: 0; padding: 0; }\n'
            f'{css}\n'
            '.ab-doc::after { content: ""; display: block; clear: both; }\n'
            '@media screen { body { background: #E9E9E9; } .ab-doc { background: #FFFFFF; box-sizing: border-box; '
            f'width: {box["width"]}mm; max-width: 100%; min-height: {box["height"]}mm; margin: 12px auto; '
            f'padding: {t}mm {r}mm {b}mm {l_}mm; box-shadow: 0 1px 6px rgba(0, 0, 0, .25); }} }}\n'
            f'</style></head>\n<body><div class="ab-doc">{clean}</div></body></html>\n')
