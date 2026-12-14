"""Abstracts as OpenDocument text (``.odt``, 0.21, Qt-free, no extra package), written from the blocks of
:mod:`.richdoc`: named paragraph styles, character formatting, lists, tables, hyperlinks, page size and margins,
and figures as frames the text flows around (picture above, caption below, both inside the frame).
"""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

from . import richdoc

NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
      'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
      'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
      'xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:dc="http://purl.org/dc/elements/1.1/" '
      'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
      'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"')
STYLE_NAMES = {'title': 'Title', 'authors': 'Authors', 'affiliation': 'Affiliation', 'heading': 'Heading_20_1',
               'body': 'Text_20_body', 'caption': 'Caption', 'references': 'References', 'note': 'Note'}
DISPLAY = {'Heading_20_1': 'Heading 1', 'Text_20_body': 'Text body'}


def _text_props(fmt: dict) -> str:
    out = []
    if fmt.get('font'):
        name = quoteattr(fmt['font'])
        out.append(f'style:font-name={name} style:font-name-complex={name}')
    if fmt.get('size'):
        out.append(f'fo:font-size="{fmt["size"]:g}pt" style:font-size-complex="{fmt["size"]:g}pt"')
    if 'b' in fmt:
        out.append(f'fo:font-weight="{"bold" if fmt["b"] else "normal"}"')
    if 'i' in fmt:
        out.append(f'fo:font-style="{"italic" if fmt["i"] else "normal"}"')
    if fmt.get('u'):
        out.append('style:text-underline-style="solid" style:text-underline-width="auto" '
                   'style:text-underline-color="font-color"')
    if fmt.get('s'):
        out.append('style:text-line-through-style="solid"')
    if fmt.get('color'):
        out.append(f'fo:color="{fmt["color"]}"')
    if fmt.get('bg'):
        out.append(f'fo:background-color="{fmt["bg"]}"')
    if fmt.get('sup'):
        out.append('style:text-position="super 58%"')
    elif fmt.get('sub'):
        out.append('style:text-position="sub 58%"')
    return '<style:text-properties ' + ' '.join(out) + '/>' if out else ''


class _Writer:
    def __init__(self, doc: dict, images):
        self.doc = doc or {}
        self.images = images
        self.box = richdoc.page_box(self.doc.get('page'))
        self.content_pt = (self.box['width'] - self.box['margins'][1] - self.box['margins'][3]) * 72 / 25.4
        self.auto: list[str] = []
        self.para_styles: dict[str, str] = {}
        self.text_styles: dict[str, str] = {}
        self.pictures: dict[str, bytes] = {}
        self.fonts: set[str] = set()
        self.frames = 0
        self.tables = 0
        self.pending: list[str] = []                     # frames waiting for the paragraph they are anchored to
        self.list_styles: dict[int, str] = {}

    def para_style(self, block: dict, extra: str = '') -> str:
        parent = STYLE_NAMES.get(block.get('role', 'body'), 'Text_20_body')
        info = block.get('list')
        left = 0.0 if info else block.get('left', 0.0)
        first = 0.0 if info else block.get('first', 0.0)
        props = (f'fo:text-align="{ {"justify": "justify", "center": "center", "right": "end"}.get(block.get("align"), "start") }" '
                 f'fo:margin-top="{block.get("before", 0):g}pt" fo:margin-bottom="{block.get("after", 0):g}pt" '
                 f'fo:margin-left="{left:g}pt" fo:margin-right="{(0.0 if info else block.get("right", 0.0)):g}pt" '
                 f'fo:text-indent="{first:g}pt" fo:line-height="{round(block.get("line", 1.15) / 1.15 * 100)}%"' + extra)
        key = parent + '|' + props
        if key not in self.para_styles:
            name = f'P{len(self.para_styles) + 1}'
            self.para_styles[key] = name
            self.auto.append(f'<style:style style:name="{name}" style:family="paragraph" '
                             f'style:parent-style-name="{parent}"><style:paragraph-properties {props}/></style:style>')
        return self.para_styles[key]

    def text_style(self, run: dict) -> str:
        fmt = {k: run.get(k) for k in ('font', 'size', 'b', 'i', 'u', 's', 'color', 'bg', 'sup', 'sub')
               if run.get(k) not in (None, '')}
        fmt.setdefault('b', False)
        fmt.setdefault('i', False)
        if fmt.get('font'):
            self.fonts.add(fmt['font'])
        props = _text_props(fmt)
        if props not in self.text_styles:
            name = f'T{len(self.text_styles) + 1}'
            self.text_styles[props] = name
            self.auto.append(f'<style:style style:name="{name}" style:family="text">{props}</style:style>')
        return self.text_styles[props]

    def image(self, src, data, width_pt=None, max_pt=None, style='frImage') -> str:
        got = self.images(src, data) if self.images else None
        if not got:
            return ''
        raw, w_px, h_px, kind = got
        name = f'Pictures/image{len(self.pictures) + 1}.{"jpg" if kind == "jpeg" else "png"}'
        self.pictures[name] = raw
        width = min(width_pt or w_px * 0.75, max_pt or self.content_pt)
        height = width * h_px / max(1, w_px)
        self.frames += 1
        return (f'<draw:frame draw:style-name="{style}" draw:name="Image{self.frames}" text:anchor-type="as-char" '
                f'svg:width="{width:.2f}pt" svg:height="{height:.2f}pt" draw:z-index="1">'
                f'<draw:image xlink:href="{name}" xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad" '
                f'draw:mime-type="{"image/jpeg" if kind == "jpeg" else "image/png"}"/>'
                '</draw:frame>')

    def runs(self, runs: list) -> str:
        out = []
        for r in runs:
            if r.get('br'):
                out.append('<text:line-break/>')
            elif r.get('math') is not None:
                pic = self.image(None, r.get('data'), r.get('width'), style='frMath') if r.get('data') else ''
                out.append(pic or f'<text:span text:style-name="{self.text_style({**r, "i": True})}">'
                                  f'{escape(richdoc.xml_safe(r["math"]))}</text:span>')
            elif 'img' in r:
                out.append(self.image(r.get('img'), r.get('data'), r.get('width')))
            else:
                span = (f'<text:span text:style-name="{self.text_style(r)}">'
                        + escape(richdoc.xml_safe(r.get('text', ''))).replace('  ', ' <text:s/>') + '</text:span>')
                if r.get('href'):
                    span = f'<text:a xlink:type="simple" xlink:href={quoteattr(r["href"])}>{span}</text:a>'
                out.append(span)
        return ''.join(out)

    def para(self, block: dict, extra: str = '') -> str:
        frames, self.pending = ''.join(self.pending), []
        return f'<text:p text:style-name="{self.para_style(block, extra)}">{frames}{self.runs(block["runs"])}</text:p>'

    def figure(self, block: dict) -> str:
        wrap = block.get('wrap') or 'none'
        width = self.content_pt * (block.get('width_pct') or (45.0 if wrap in ('left', 'right') else 60.0)) / 100.0
        centre = {'type': 'para', 'role': 'body', 'runs': [], 'align': 'center', 'line': 1.15}
        picture = self.image(block.get('src'), block.get('data'), width, max_pt=width)
        if picture:
            inner = f'<text:p text:style-name="{self.para_style(centre)}">{picture}</text:p>'
        else:
            label = escape(block.get('placeholder_text') or 'Figure')
            box = self.para_style(centre, f' fo:border="0.75pt solid #000000" fo:padding="{width * 0.36:.1f}pt"')
            inner = f'<text:p text:style-name="{box}">{label}</text:p>'
        if block.get('caption') and richdoc.run_text(block['caption']['runs']).strip():
            saved, self.pending = self.pending, []
            inner += self.para(block['caption'])
            self.pending = saved
        self.frames += 1
        style = {'left': 'frLeft', 'right': 'frRight'}.get(wrap, 'frCentre')
        frame = (f'<draw:frame draw:style-name="{style}" draw:name="Figure{self.frames}" text:anchor-type="paragraph" '
                 f'svg:width="{width:.2f}pt" draw:z-index="0"><draw:text-box fo:min-height="12pt">{inner}'
                 '</draw:text-box></draw:frame>')
        if wrap in ('left', 'right'):
            self.pending.append(frame)                   # anchored to the next paragraph: its text flows beside it
            return ''
        return f'<text:p text:style-name="{self.para_style(centre)}">{frame}</text:p>'

    def table(self, block: dict) -> str:
        self.tables += 1
        columns = max(sum(c['colspan'] for c in row) for row in block['rows'])
        rows = []
        for row in block['rows']:
            cells = []
            for cell in row:
                span = f' table:number-columns-spanned="{cell["colspan"]}"' if cell['colspan'] > 1 else ''
                inner = self.blocks(cell['blocks']) or '<text:p/>'
                cells.append(f'<table:table-cell table:style-name="Cell" office:value-type="string"{span}>{inner}'
                             '</table:table-cell>' + '<table:covered-table-cell/>' * (cell['colspan'] - 1))
            rows.append('<table:table-row>' + ''.join(cells) + '</table:table-row>')
        return (f'<table:table table:name="Table{self.tables}" table:style-name="Table">'
                f'<table:table-column table:number-columns-repeated="{columns}"/>' + ''.join(rows) + '</table:table>')

    def list_style(self, info: dict) -> str:
        if info['id'] not in self.list_styles:
            name = f'L{len(self.list_styles) + 1}'
            self.list_styles[info['id']] = name
            levels = []
            for i in range(1, 10):
                place = (f'<style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
                         f'<style:list-level-label-alignment text:label-followed-by="listtab" '
                         f'fo:text-indent="-18pt" fo:margin-left="{18 * i}pt"/></style:list-level-properties>')
                if info['kind'] == 'ul':
                    levels.append(f'<text:list-level-style-bullet text:level="{i}" text:bullet-char="•">{place}'
                                  '</text:list-level-style-bullet>')
                else:
                    levels.append(f'<text:list-level-style-number text:level="{i}" style:num-suffix="." '
                                  f'style:num-format="{("1", "a", "i")[(i - 1) % 3]}">{place}'
                                  '</text:list-level-style-number>')
            self.auto.append(f'<text:list-style style:name="{name}">' + ''.join(levels) + '</text:list-style>')
        return self.list_styles[info['id']]

    def blocks(self, blocks: list) -> str:
        out = []
        depth = 0
        current = None

        def close(to=0):
            nonlocal depth
            while depth > to:
                out.append('</text:list-item></text:list>')
                depth -= 1
        for block in blocks:
            kind = block['type']
            info = block.get('list') if kind == 'para' else None
            if info:
                wanted = info['depth'] + 1
                if current is not None and current != info['id'] and info['depth'] == 0:
                    close()
                current = info['id']
                close(wanted)
                if depth == wanted:
                    out.append('</text:list-item>')
                while depth < wanted:
                    depth += 1
                    out.append(f'<text:list text:style-name="{self.list_style(info)}">')
                    if depth < wanted:
                        out.append('<text:list-item>')
                out.append('<text:list-item>' + self.para(block))
                continue
            close()
            current = None
            if kind == 'para':
                out.append(self.para(block))
            elif kind == 'figure':
                out.append(self.figure(block))
            elif kind == 'table':
                out.append(self.table(block))
            elif kind == 'hr':
                rule = {'type': 'para', 'role': 'body', 'runs': [], 'after': 6.0}
                out.append(self.para(rule, ' fo:border-bottom="0.75pt solid #000000" fo:padding="0pt"'))
            elif kind == 'pagebreak':
                out.append(self.para({'type': 'para', 'role': 'body', 'runs': []}, ' fo:break-before="page"'))
        close()
        return ''.join(out)

    def build(self, blocks: list) -> bytes:
        body = self.blocks(blocks)
        if self.pending:                                   # a figure after the last paragraph
            body += self.para({'type': 'para', 'role': 'body', 'runs': []})
        styles = richdoc.role_styles(self.doc)
        base = styles['base']
        font = richdoc._first_font(base.get('font-family', '')) or 'Times New Roman'
        self.fonts.add(font)
        size = richdoc.to_pt(base.get('font-size'), 11.0) or 11.0
        line = round(richdoc.line_factor(base.get('line-height')) / 1.15 * 100)
        faces = ''.join(f'<style:font-face style:name={quoteattr(f)} svg:font-family={quoteattr(chr(39) + f + chr(39))}/>'
                        for f in sorted(self.fonts))
        named = []
        for role in richdoc.ROLES:
            name = STYLE_NAMES[role]
            css = styles[role]
            fmt: dict = {}
            richdoc._apply_css(fmt, css, size)
            block = richdoc._block_style(css, fmt.get('size') or size)
            display = f' style:display-name="{DISPLAY[name]}"' if name in DISPLAY else ''
            named.append(
                f'<style:style style:name="{name}"{display} style:family="paragraph" style:parent-style-name="Standard" '
                f'style:class="text"><style:paragraph-properties fo:text-align="'
                f'{ {"justify": "justify", "center": "center", "right": "end"}.get(block.get("align"), "start") }" '
                f'fo:margin-top="{block.get("before", 0):g}pt" fo:margin-bottom="{block.get("after", 0):g}pt"/>'
                f'{_text_props(fmt)}</style:style>')
        t, r, b, l_ = self.box['margins']
        orientation = 'landscape' if self.box['width'] > self.box['height'] else 'portrait'
        frame = ('<style:style style:name="{n}" style:family="graphic" style:parent-style-name="Frame">'
                 '<style:graphic-properties style:wrap="{w}" '
                 'style:number-wrapped-paragraphs="no-limit" style:vertical-pos="top" style:vertical-rel="paragraph-content" '
                 'style:horizontal-pos="{h}" style:horizontal-rel="paragraph" fo:margin-left="{ml}" '
                 'fo:margin-right="{mr}" fo:margin-top="1pt" fo:margin-bottom="4pt" fo:border="none" fo:padding="0pt"/>'
                 '</style:style>')
        content = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {NS} office:version="1.3">'
                   f'<office:font-face-decls>{faces}</office:font-face-decls><office:automatic-styles>'
                   + ''.join(self.auto)
                   + frame.format(n='frLeft', w='parallel', h='left', ml='0pt', mr='10pt')
                   + frame.format(n='frRight', w='parallel', h='right', ml='10pt', mr='0pt')
                   + frame.format(n='frCentre', w='none', h='center', ml='0pt', mr='0pt')
                   + '<style:style style:name="frImage" style:family="graphic" style:parent-style-name="Graphics">'
                     '<style:graphic-properties '
                     'style:vertical-pos="top" style:vertical-rel="baseline" fo:border="none" fo:padding="0pt"/>'
                     '</style:style>'
                     '<style:style style:name="frMath" style:family="graphic" style:parent-style-name="Graphics">'
                     '<style:graphic-properties '
                     'style:vertical-pos="middle" style:vertical-rel="line" fo:border="none" fo:padding="0pt"/>'
                     '</style:style>'
                     '<style:style style:name="Table" style:family="table"><style:table-properties '
                     f'style:width="{self.content_pt:.1f}pt" table:align="left" fo:margin-top="4pt" '
                     'fo:margin-bottom="4pt"/></style:style>'
                     '<style:style style:name="Cell" style:family="table-cell"><style:table-cell-properties '
                     'fo:border="0.5pt solid #000000" fo:padding="2pt"/></style:style>'
                     '</office:automatic-styles><office:body><office:text>' + body
                   + '</office:text></office:body></office:document-content>')
        styles_xml = (
            f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {NS} office:version="1.3">'
            f'<office:font-face-decls>{faces}</office:font-face-decls><office:styles>'
            '<style:default-style style:family="paragraph"><style:paragraph-properties fo:margin-top="0pt" '
            f'fo:margin-bottom="0pt" fo:line-height="{line}%"/><style:text-properties style:font-name={quoteattr(font)} '
            f'fo:font-size="{size:g}pt" style:font-name-complex={quoteattr(font)} style:font-size-complex="{size:g}pt" '
            'fo:language="en" fo:country="GB"/></style:default-style>'
            '<style:style style:name="Standard" style:family="paragraph" style:class="text"/>'
            + ''.join(named)
            # the parents that make a frame a text frame (not a drawn shape) and a picture a picture
            + '<style:style style:name="Frame" style:family="graphic"><style:graphic-properties '
              'text:anchor-type="paragraph" svg:x="0pt" svg:y="0pt" style:wrap="parallel" '
              'style:number-wrapped-paragraphs="no-limit" style:wrap-contour="false" style:vertical-pos="top" '
              'style:vertical-rel="paragraph-content" style:horizontal-pos="center" '
              'style:horizontal-rel="paragraph-content"/></style:style>'
              '<style:style style:name="Graphics" style:family="graphic"><style:graphic-properties '
              'text:anchor-type="paragraph" svg:x="0pt" svg:y="0pt" style:wrap="dynamic" '
              'style:number-wrapped-paragraphs="no-limit" style:wrap-contour="false" style:vertical-pos="top" '
              'style:vertical-rel="paragraph" style:horizontal-pos="center" style:horizontal-rel="paragraph"/>'
              '</style:style>'
            + '</office:styles><office:automatic-styles>'
            f'<style:page-layout style:name="pm1"><style:page-layout-properties fo:page-width="{self.box["width"]:g}mm" '
            f'fo:page-height="{self.box["height"]:g}mm" style:print-orientation="{orientation}" fo:margin-top="{t:g}mm" '
            f'fo:margin-right="{r:g}mm" fo:margin-bottom="{b:g}mm" fo:margin-left="{l_:g}mm"/></style:page-layout>'
            '</office:automatic-styles><office:master-styles><style:master-page style:name="Standard" '
            'style:page-layout-name="pm1"/></office:master-styles></office:document-styles>')
        meta = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-meta {NS} office:version="1.3"><office:meta>'
                f'<dc:title>{escape(str(self.doc.get("title") or "Abstract"))}</dc:title><meta:generator>Mona'
                '</meta:generator></office:meta></office:document-meta>')
        entries = ''.join(f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type='
                          f'"{"image/jpeg" if name.endswith(".jpg") else "image/png"}"/>' for name in self.pictures)
        manifest = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
                    'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
                    '<manifest:file-entry manifest:full-path="/" manifest:version="1.3" '
                    'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                    '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                    '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                    '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>'
                    + entries + '</manifest:manifest>')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo('mimetype'), 'application/vnd.oasis.opendocument.text', zipfile.ZIP_STORED)
            z.writestr('content.xml', content.encode('utf8'))
            z.writestr('styles.xml', styles_xml.encode('utf8'))
            z.writestr('meta.xml', meta.encode('utf8'))
            z.writestr('META-INF/manifest.xml', manifest.encode('utf8'))
            for name, data in self.pictures.items():
                z.writestr(name, data)
        return buffer.getvalue()


def write_odt(blocks: list, doc: dict | None = None, images=None) -> bytes:
    """The abstract as an ``.odt`` file. ``images(src, data) -> (bytes, width_px, height_px, 'png' | 'jpeg')``."""
    return _Writer(doc or {}, images).build(blocks)
