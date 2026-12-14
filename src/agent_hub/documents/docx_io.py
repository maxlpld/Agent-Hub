"""Abstracts as ``.docx`` files (0.21, Qt-free, no extra package): written from the blocks of :mod:`.richdoc`, and
read back into the editor's HTML — so the template a conference hands out can be imported and the finished abstract
handed in as the same kind of file.

Written: paragraphs with their named style (Title, Authors, Affiliation, Heading, Body Text, Caption, References),
character formatting, lists, tables, hyperlinks, pictures, page size and margins. A figure the text flows around
becomes a floating one-column table (picture above, caption below): text wraps around it and the caption stays
editable text.

Read: paragraphs and runs with the formatting their styles give them (document defaults → style chain → direct
formatting), lists, tables, pictures (in the line or anchored: left or right with text wrap), text boxes (a figure
place holder or its caption), page size and margins.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from html import escape
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from . import richdoc

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
WP = 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
PIC = 'http://schemas.openxmlformats.org/drawingml/2006/picture'
MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
WPS = 'http://schemas.microsoft.com/office/word/2010/wordprocessingShape'
V = 'urn:schemas-microsoft-com:vml'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
NS_DECL = (f'xmlns:w="{W}" xmlns:r="{R}" xmlns:wp="{WP}" xmlns:a="{A}" xmlns:pic="{PIC}"')
STYLE_IDS = {'title': ('Title', 'Title'), 'authors': ('Authors', 'Authors'), 'affiliation': ('Affiliation', 'Affiliation'),
             'heading': ('Heading1', 'heading 1'), 'body': ('BodyText', 'Body Text'), 'caption': ('Caption', 'caption'),
             'references': ('References', 'References'), 'note': ('Note', 'Note')}
PICTURE_TYPES = {'png': 'image/png', 'jpeg': 'image/jpeg'}


def _q(ns, name):
    return '{%s}%s' % (ns, name)


def _attr(el, name, ns=W):
    return el.get(_q(ns, name)) if el is not None else None


# ============================================================================ writing
def _rpr(run: dict, link: bool = False) -> str:
    parts = []
    if link:
        parts.append('<w:rStyle w:val="Hyperlink"/>')
    font = xml_escape(run.get('font') or '', {'"': '&quot;'})
    if font:
        parts.append(f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>')
    if run.get('b'):
        parts.append('<w:b/><w:bCs/>')
    if run.get('i'):
        parts.append('<w:i/><w:iCs/>')
    if run.get('s'):
        parts.append('<w:strike/>')
    color = run.get('color')
    if link and (not color or color == '#000000'):
        color = '#1155CC'
    if color:
        parts.append(f'<w:color w:val="{color[1:]}"/>')
    if run.get('size'):
        half = max(2, round(run['size'] * 2))
        parts.append(f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/>')
    if run.get('u') or link:
        parts.append('<w:u w:val="single"/>')
    if run.get('bg'):
        parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{run["bg"][1:]}"/>')
    if run.get('sup'):
        parts.append('<w:vertAlign w:val="superscript"/>')
    elif run.get('sub'):
        parts.append('<w:vertAlign w:val="subscript"/>')
    return '<w:rPr>' + ''.join(parts) + '</w:rPr>' if parts else ''


def _text(text: str) -> str:
    return '<w:t xml:space="preserve">' + xml_escape(richdoc.xml_safe(text)) + '</w:t>'


class _Writer:
    def __init__(self, doc: dict, images):
        self.doc = doc or {}
        self.images = images
        self.box = richdoc.page_box(self.doc.get('page'))
        self.content_pt = (self.box['width'] - self.box['margins'][1] - self.box['margins'][3]) * 72 / 25.4
        self.rels: list[tuple[str, str, str, bool]] = []       # id, type, target, external
        self.media: dict[str, bytes] = {}
        self.drawing_id = 0
        self.numbers: dict[int, tuple[int, str]] = {}          # list id -> (numId, kind)

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        rid = f'rId{len(self.rels) + 10}'
        self.rels.append((rid, kind, target, external))
        return rid

    # ---- pictures
    def picture(self, src, data, width_pt=None, max_pt=None) -> str:
        got = self.images(src, data) if self.images else None
        if not got:
            return ''
        raw, w_px, h_px, kind = got
        name = f'image{len(self.media) + 1}.{"jpg" if kind == "jpeg" else "png"}'
        self.media[name] = raw
        rid = self.rel(R + '/image', 'media/' + name)
        width = width_pt or min(max_pt or self.content_pt, w_px * 0.75)
        width = min(width, max_pt or self.content_pt)
        height = width * h_px / max(1, w_px)
        cx, cy = round(width * 12700), round(height * 12700)
        self.drawing_id += 1
        n = self.drawing_id
        return ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Picture {n}"/>'
                '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                f'<a:graphic><a:graphicData uri="{PIC}"><pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="{name}"/>'
                f'<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/>'
                f'</a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/>'
                '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData>'
                '</a:graphic></wp:inline></w:drawing></w:r>')

    # ---- paragraphs
    def runs(self, runs: list) -> str:
        out = []
        for r in runs:
            if r.get('br'):
                out.append('<w:r><w:br/></w:r>')
            elif r.get('math') is not None:
                size = r.get('size') or 11
                pic = self.picture(None, r.get('data'), r.get('width'), max_pt=self.content_pt) if r.get('data') else ''
                out.append(pic or f'<w:r>{_rpr({**r, "i": True})}{_text(r["math"])}</w:r>')
                del size
            elif 'img' in r:
                out.append(self.picture(r.get('img'), r.get('data'), r.get('width')))
            elif r.get('href'):
                rid = self.rel(R + '/hyperlink', r['href'], True)
                out.append(f'<w:hyperlink r:id="{rid}"><w:r>{_rpr(r, True)}{_text(r.get("text", ""))}</w:r></w:hyperlink>')
            else:
                out.append(f'<w:r>{_rpr(r)}{_text(r.get("text", ""))}</w:r>')
        return ''.join(out)

    def ppr(self, block: dict, extra: str = '') -> str:
        style = STYLE_IDS.get(block.get('role', 'body'), STYLE_IDS['body'])[0]
        parts = [f'<w:pStyle w:val="{style}"/>', extra]
        info = block.get('list')
        left = block.get('left', 0.0)
        if info:
            if info['id'] not in self.numbers:
                self.numbers[info['id']] = (len(self.numbers) + 1, info['kind'])
            parts.append(f'<w:numPr><w:ilvl w:val="{min(8, info["depth"])}"/>'
                         f'<w:numId w:val="{self.numbers[info["id"]][0]}"/></w:numPr>')
        line = round(block.get('line', 1.15) / 1.15 * 240)
        parts.append(f'<w:spacing w:before="{round(block.get("before", 0) * 20)}" '
                     f'w:after="{round(block.get("after", 0) * 20)}" w:line="{line}" w:lineRule="auto"/>')
        if not info and (left or block.get('right') or block.get('first')):
            first = block.get('first', 0.0)
            indent = f'w:left="{round(left * 20)}" w:right="{round(block.get("right", 0) * 20)}"'
            indent += f' w:firstLine="{round(first * 20)}"' if first >= 0 else f' w:hanging="{round(-first * 20)}"'
            parts.append(f'<w:ind {indent}/>')
        parts.append('<w:jc w:val="%s"/>' % {'justify': 'both', 'center': 'center', 'right': 'right'}.get(
            block.get('align'), 'left'))
        return '<w:pPr>' + ''.join(parts) + '</w:pPr>'

    def para(self, block: dict) -> str:
        return '<w:p>' + self.ppr(block) + self.runs(block['runs']) + '</w:p>'

    def empty(self) -> str:
        """The paragraph a table must be followed by, one point high so it leaves no blank line."""
        return ('<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/><w:rPr><w:sz w:val="2"/>'
                '<w:szCs w:val="2"/></w:rPr></w:pPr></w:p>')

    # ---- figures and tables
    def figure(self, block: dict) -> str:
        wrap = block.get('wrap') or 'none'
        width = self.content_pt * (block.get('width_pct') or (45.0 if wrap in ('left', 'right') else 60.0)) / 100.0
        dxa = round(width * 20)
        picture = self.picture(block.get('src'), block.get('data'), width, max_pt=width)
        centre = '<w:pPr><w:spacing w:before="0" w:after="0"/><w:jc w:val="center"/></w:pPr>'
        if picture:
            first = f'<w:tr><w:tc><w:tcPr><w:tcW w:w="{dxa}" w:type="dxa"/></w:tcPr><w:p>{centre}{picture}</w:p></w:tc></w:tr>'
        else:                                               # a place holder: an outlined box to put the figure in
            border = ''.join(f'<w:{side} w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
                             for side in ('top', 'left', 'bottom', 'right'))
            label = xml_escape(richdoc.xml_safe(block.get('placeholder_text') or block.get('alt') or 'Figure'))
            first = (f'<w:tr><w:trPr><w:trHeight w:val="{round(dxa * 0.78)}" w:hRule="exact"/></w:trPr><w:tc><w:tcPr>'
                     f'<w:tcW w:w="{dxa}" w:type="dxa"/><w:tcBorders>{border}</w:tcBorders><w:vAlign w:val="center"/>'
                     f'</w:tcPr><w:p>{centre}<w:r><w:rPr><w:sz w:val="16"/></w:rPr>{_text(label)}</w:r></w:p></w:tc></w:tr>')
        caption = ''
        if block.get('caption') and richdoc.run_text(block['caption']['runs']).strip():
            caption = (f'<w:tr><w:tc><w:tcPr><w:tcW w:w="{dxa}" w:type="dxa"/></w:tcPr>'
                       f'{self.para(block["caption"])}</w:tc></w:tr>')
        if wrap in ('left', 'right'):
            place = (f'<w:tblpPr w:leftFromText="{0 if wrap == "left" else 200}" '
                     f'w:rightFromText="{200 if wrap == "left" else 0}" w:topFromText="40" w:bottomFromText="80" '
                     f'w:vertAnchor="text" w:horzAnchor="margin" w:tblpXSpec="{wrap}" w:tblpY="1"/>'
                     '<w:tblOverlap w:val="never"/>')
            align = ''
        else:
            place, align = '', '<w:jc w:val="center"/>'
        return ('<w:tbl><w:tblPr>' + place + f'<w:tblW w:w="{dxa}" w:type="dxa"/>' + align +
                '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
                '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr>'
                f'<w:tblGrid><w:gridCol w:w="{dxa}"/></w:tblGrid>' + first + caption + '</w:tbl>')

    def table(self, block: dict) -> str:
        columns = max(sum(c['colspan'] for c in row) for row in block['rows'])
        col = round(self.content_pt * 20 / columns)
        border = ''.join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                         for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
        rows = []
        for row in block['rows']:
            cells = []
            for cell in row:
                span = f'<w:gridSpan w:val="{cell["colspan"]}"/>' if cell['colspan'] > 1 else ''
                inner = self.blocks(cell['blocks'], top=False) or self.empty()
                if not inner.rstrip().endswith('</w:p>'):
                    inner += self.empty()
                cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{col * cell["colspan"]}" w:type="dxa"/>{span}</w:tcPr>'
                             f'{inner}</w:tc>')
            rows.append('<w:tr>' + ''.join(cells) + '</w:tr>')
        return (f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{border}</w:tblBorders>'
                '<w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>'
                '</w:tblPr><w:tblGrid>' + f'<w:gridCol w:w="{col}"/>' * columns + '</w:tblGrid>' + ''.join(rows)
                + '</w:tbl>')

    def blocks(self, blocks: list, top: bool = True) -> str:
        out = []
        for block in blocks:
            kind = block['type']
            # two tables in a row would become one table: a figure (a floating table) or a table that follows
            # another one is kept apart by a paragraph
            if kind in ('figure', 'table') and out and out[-1].endswith('</w:tbl>'):
                out.append(self.empty())
            if kind == 'para':
                out.append(self.para(block))
            elif kind == 'figure':
                out.append(self.figure(block))
                if block.get('wrap') not in ('left', 'right'):
                    out.append(self.empty())
            elif kind == 'table':
                out.append(self.table(block))
                out.append(self.empty())
            elif kind == 'hr':
                out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="000000"/>'
                           '</w:pBdr><w:spacing w:before="0" w:after="120"/></w:pPr></w:p>')
            elif kind == 'pagebreak':
                out.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        return ''.join(out)

    # ---- the parts of the file
    def styles_xml(self) -> str:
        styles = richdoc.role_styles(self.doc)
        base = styles['base']
        font = xml_escape(richdoc._first_font(base.get('font-family', '')) or 'Times New Roman', {'"': '&quot;'})
        size = round((richdoc.to_pt(base.get('font-size'), 11.0) or 11.0) * 2)
        line = round(richdoc.line_factor(base.get('line-height')) / 1.15 * 240)
        out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}"><w:docDefaults>'
               f'<w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>'
               f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
               f'<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="0" w:line="{line}" w:lineRule="auto"/></w:pPr>'
               '</w:pPrDefault></w:docDefaults>'
               '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>'
               '</w:style>'
               '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
               '<w:name w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>'
               '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>'
               '<w:basedOn w:val="DefaultParagraphFont"/><w:rPr><w:color w:val="1155CC"/><w:u w:val="single"/></w:rPr>'
               '</w:style>'
               '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
               '<w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>'
               '<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
               '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>']
        base_pt = size / 2
        for role in richdoc.ROLES:
            sid, name = STYLE_IDS[role]
            css = styles[role]
            fmt: dict = {}
            richdoc._apply_css(fmt, css, base_pt)
            block = richdoc._block_style(css, fmt.get('size') or base_pt)
            ppr = (f'<w:spacing w:before="{round(block.get("before", 0) * 20)}" w:after="{round(block.get("after", 0) * 20)}"/>'
                   + '<w:jc w:val="%s"/>' % {'justify': 'both', 'center': 'center', 'right': 'right'}.get(
                       block.get('align'), 'left'))
            if role == 'heading':
                ppr = '<w:keepNext/>' + ppr + '<w:outlineLvl w:val="0"/>'
            out.append(f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>'
                       f'<w:basedOn w:val="Normal"/><w:next w:val="{"BodyText" if role != "body" else sid}"/><w:qFormat/>'
                       f'<w:pPr>{ppr}</w:pPr>{_rpr(fmt)}</w:style>')
        out.append('</w:styles>')
        return ''.join(out)

    def numbering_xml(self) -> str:
        def levels(kind):
            out = []
            for i in range(9):
                if kind == 'ul':
                    fmt, text, extra = 'bullet', '\u2022o\u2013'[i % 3], ''
                else:
                    fmt, text, extra = ('decimal', 'lowerLetter', 'lowerRoman')[i % 3], f'%{i + 1}.', ''
                out.append(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
                           f'<w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{360 * (i + 1)}" '
                           f'w:hanging="360"/></w:pPr>{extra}</w:lvl>')
            return ''.join(out)
        out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="{W}">',
               f'<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{levels("ul")}</w:abstractNum>',
               f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{levels("ol")}</w:abstractNum>']
        for num, kind in sorted(self.numbers.values()):
            override = '' if kind == 'ul' else '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
            out.append(f'<w:num w:numId="{num}"><w:abstractNumId w:val="{0 if kind == "ul" else 1}"/>{override}</w:num>')
        out.append('</w:numbering>')
        return ''.join(out)

    def build(self, blocks: list) -> bytes:
        body = self.blocks(blocks)
        if not body.rstrip().endswith('</w:p>'):
            body += self.empty()
        tw = lambda mm: round(mm * 1440 / 25.4)          # noqa: E731
        t, r, b, l_ = self.box['margins']
        orient = ' w:orient="landscape"' if self.box['width'] > self.box['height'] else ''
        sect = (f'<w:sectPr><w:pgSz w:w="{tw(self.box["width"])}" w:h="{tw(self.box["height"])}"{orient}/>'
                f'<w:pgMar w:top="{tw(t)}" w:right="{tw(r)}" w:bottom="{tw(b)}" w:left="{tw(l_)}" w:header="{tw(min(t, 12.5))}" '
                f'w:footer="{tw(min(b, 12.5))}" w:gutter="0"/></w:sectPr>')
        document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS_DECL}><w:body>'
                    + body + sect + '</w:body></w:document>')
        rels = ''.join(f'<Relationship Id="{rid}" Type="{kind}" Target="{xml_escape(target, {chr(34): "&quot;"})}"'
                       + (' TargetMode="External"' if external else '') + '/>'
                       for rid, kind, target, external in self.rels)
        title = xml_escape(richdoc.xml_safe(self.doc.get('title') or 'Abstract'))
        files = {
            '[Content_Types].xml': (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Default Extension="png" ContentType="image/png"/><Default Extension="jpg" ContentType="image/jpeg"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.document.main+xml"/>'
                '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.styles+xml"/>'
                '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.numbering+xml"/>'
                '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.settings+xml"/>'
                '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
                'core-properties+xml"/></Types>'),
            '_rels/.rels': (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{REL}">'
                f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/'
                'core-properties" Target="docProps/core.xml"/></Relationships>'),
            'docProps/core.xml': (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title></cp:coreProperties>'),
            'word/document.xml': document,
            'word/styles.xml': self.styles_xml(),
            'word/numbering.xml': self.numbering_xml(),
            # opened as a current document (not in the compatibility mode of old versions, which lays text out
            # differently)
            'word/settings.xml': (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings xmlns:w="{W}">'
                '<w:defaultTabStop w:val="720"/><w:characterSpacingControl w:val="doNotCompress"/><w:compat>'
                '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" '
                'w:val="15"/></w:compat></w:settings>'),
            'word/_rels/document.xml.rels': (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{REL}">'
                f'<Relationship Id="rId1" Type="{R}/styles" Target="styles.xml"/>'
                f'<Relationship Id="rId2" Type="{R}/numbering" Target="numbering.xml"/>'
                f'<Relationship Id="rId3" Type="{R}/settings" Target="settings.xml"/>' + rels + '</Relationships>'),
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, text in files.items():
                z.writestr(name, text.encode('utf8'))
            for name, data in self.media.items():
                z.writestr('word/media/' + name, data)
        return buffer.getvalue()


def write_docx(blocks: list, doc: dict | None = None, images=None) -> bytes:
    """The abstract as a ``.docx`` file. ``images(src, data) -> (bytes, width_px, height_px, 'png' | 'jpeg')``."""
    return _Writer(doc or {}, images).build(blocks)


# ============================================================================ reading
HIGHLIGHTS = {'yellow': '#FFFF00', 'green': '#00FF00', 'cyan': '#00FFFF', 'magenta': '#FF00FF', 'blue': '#0000FF',
              'red': '#FF0000', 'darkBlue': '#000080', 'darkCyan': '#008080', 'darkGreen': '#008000',
              'darkMagenta': '#800080', 'darkRed': '#800000', 'darkYellow': '#808000', 'darkGray': '#808080',
              'lightGray': '#C0C0C0', 'black': '#000000'}
KEEP_PICTURES = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.svg')


class DocxError(ValueError):
    pass


def _outer_drawings(node):
    """The drawings of a run, without those inside a text box (a picture in a text box belongs to the box)."""
    for child in node:
        if child.tag == _q(W, 'drawing'):
            yield child
        elif child.tag != _q(W, 'txbxContent'):
            yield from _outer_drawings(child)


def _on(el) -> bool | None:
    """A toggle property (``<w:b/>``, ``<w:b w:val="0"/>``): True, False, or None when it is not there."""
    if el is None:
        return None
    return str(_attr(el, 'val') or 'true').lower() not in ('0', 'false', 'off', 'none')


class _Reader:
    def __init__(self, data: bytes):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
            self.document = self._xml('word/document.xml')
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            raise DocxError('This file is not a document that can be read (.docx)') from exc
        if self.document is None:
            raise DocxError('This file is not a document that can be read (.docx)')
        self.rels = self._rels('word/_rels/document.xml.rels')
        self.media: dict[str, bytes] = {}
        self.theme = self._theme_fonts()
        self.styles, self.defaults, self.default_style = self._styles()
        self.numbering = self._numbering()
        self.page = self._page()
        base = self._para_format(None)
        self.base = base
        self.content_pt = (self.page['width'] - self.page['margins'][1] - self.page['margins'][3]) * 72 / 25.4
        self.items: list[dict] = []

    def _xml(self, name):
        try:
            raw = self.zip.read(name)
        except KeyError:
            return None
        if len(raw) > 40_000_000:
            raise DocxError('This document is too large')
        return ET.fromstring(raw)

    def _rels(self, name) -> dict:
        root = self._xml(name)
        out = {}
        if root is not None:
            for rel in root:
                out[rel.get('Id')] = (rel.get('Target') or '', rel.get('TargetMode') == 'External')
        return out

    def _theme_fonts(self) -> dict:
        out = {}
        for name in self.zip.namelist():
            if re.match(r'word/theme/theme\d*\.xml$', name):
                root = self._xml(name)
                for key, tag in (('major', 'majorFont'), ('minor', 'minorFont')):
                    latin = root.find(f'.//{{{A}}}{tag}/{{{A}}}latin') if root is not None else None
                    if latin is not None and latin.get('typeface'):
                        out[key] = latin.get('typeface')
                break
        return out

    # ---- formatting
    def _rpr(self, rpr) -> dict:
        out = {}
        if rpr is None:
            return out
        fonts = rpr.find(_q(W, 'rFonts'))
        if fonts is not None:
            name = _attr(fonts, 'ascii') or _attr(fonts, 'hAnsi')
            theme = _attr(fonts, 'asciiTheme') or _attr(fonts, 'hAnsiTheme')
            if not name and theme:
                name = self.theme.get('major' if theme.startswith('major') else 'minor')
            if name:
                out['font'] = name
        for key, tag in (('b', 'b'), ('i', 'i'), ('s', 'strike')):
            value = _on(rpr.find(_q(W, tag)))
            if value is not None:
                out[key] = value
        u = rpr.find(_q(W, 'u'))
        if u is not None:
            out['u'] = (_attr(u, 'val') or 'single') != 'none'
        size = rpr.find(_q(W, 'sz'))
        if size is not None and (_attr(size, 'val') or '').replace('.', '').isdigit():
            out['size'] = float(_attr(size, 'val')) / 2
        color = rpr.find(_q(W, 'color'))
        if color is not None and re.fullmatch(r'[0-9A-Fa-f]{6}', _attr(color, 'val') or ''):
            out['color'] = '#' + _attr(color, 'val').upper()
        highlight = rpr.find(_q(W, 'highlight'))
        if highlight is not None:
            out['bg'] = HIGHLIGHTS.get(_attr(highlight, 'val') or '', '')
        shade = rpr.find(_q(W, 'shd'))
        if shade is not None and re.fullmatch(r'[0-9A-Fa-f]{6}', _attr(shade, 'fill') or ''):
            out['bg'] = '#' + _attr(shade, 'fill').upper()
        vert = rpr.find(_q(W, 'vertAlign'))
        if vert is not None:
            out['sup'] = _attr(vert, 'val') == 'superscript'
            out['sub'] = _attr(vert, 'val') == 'subscript'
        return out

    @staticmethod
    def _ppr(ppr) -> dict:
        out = {}
        if ppr is None:
            return out
        jc = ppr.find(_q(W, 'jc'))
        if jc is not None:
            out['align'] = {'both': 'justify', 'distribute': 'justify', 'center': 'center', 'right': 'right',
                            'end': 'right'}.get(_attr(jc, 'val') or '', 'left')
        spacing = ppr.find(_q(W, 'spacing'))
        if spacing is not None:
            for key, name in (('before', 'before'), ('after', 'after')):
                value = _attr(spacing, key)
                if value and value.lstrip('-').isdigit():
                    out[name] = int(value) / 20
            line = _attr(spacing, 'line')
            if line and line.isdigit():
                rule = _attr(spacing, 'lineRule') or 'auto'
                out['line'] = round(int(line) / 240 * 1.15, 3) if rule == 'auto' else f'{int(line) / 20:g}pt'
        ind = ppr.find(_q(W, 'ind'))
        if ind is not None:
            for keys, name in ((('left', 'start'), 'left'), (('right', 'end'), 'right')):
                for key in keys:
                    value = _attr(ind, key)
                    if value and value.lstrip('-').isdigit():
                        out[name] = int(value) / 20
            if (_attr(ind, 'firstLine') or '').isdigit():
                out['first'] = int(_attr(ind, 'firstLine')) / 20
            if (_attr(ind, 'hanging') or '').isdigit():
                out['first'] = -int(_attr(ind, 'hanging')) / 20
        num = ppr.find(_q(W, 'numPr'))
        if num is not None:
            num_id = num.find(_q(W, 'numId'))
            level = num.find(_q(W, 'ilvl'))
            out['num'] = (_attr(num_id, 'val') or '0', int(_attr(level, 'val') or 0) if level is not None else 0)
        style = ppr.find(_q(W, 'pStyle'))
        if style is not None:
            out['style'] = _attr(style, 'val') or ''
        if ppr.find(_q(W, 'pageBreakBefore')) is not None and _on(ppr.find(_q(W, 'pageBreakBefore'))):
            out['break_before'] = True
        return out

    def _styles(self):
        root = self._xml('word/styles.xml')
        styles, defaults, default_style = {}, {'r': {}, 'p': {}}, ''
        if root is None:
            return styles, defaults, default_style
        doc_defaults = root.find(_q(W, 'docDefaults'))
        if doc_defaults is not None:
            defaults['r'] = self._rpr(doc_defaults.find(f'{_q(W, "rPrDefault")}/{_q(W, "rPr")}'))
            defaults['p'] = self._ppr(doc_defaults.find(f'{_q(W, "pPrDefault")}/{_q(W, "pPr")}'))
        for style in root.findall(_q(W, 'style')):
            sid = _attr(style, 'styleId') or ''
            name = style.find(_q(W, 'name'))
            based = style.find(_q(W, 'basedOn'))
            styles[sid] = {'type': _attr(style, 'type') or 'paragraph', 'name': (_attr(name, 'val') or sid),
                           'based': _attr(based, 'val') if based is not None else '',
                           'r': self._rpr(style.find(_q(W, 'rPr'))), 'p': self._ppr(style.find(_q(W, 'pPr')))}
            if _attr(style, 'type') == 'paragraph' and _on(style) is not None and _attr(style, 'default') in ('1', 'true'):
                default_style = sid
        return styles, defaults, default_style

    def _chain(self, sid: str) -> list[dict]:
        chain, seen = [], set()
        while sid and sid in self.styles and sid not in seen:
            seen.add(sid)
            chain.append(self.styles[sid])
            sid = self.styles[sid]['based']
        return list(reversed(chain))

    def _para_format(self, ppr) -> dict:
        """What a paragraph looks like: {'p': paragraph properties, 'r': the run format its style gives}."""
        direct = self._ppr(ppr)
        sid = direct.get('style') or self.default_style
        p = dict(self.defaults['p'])
        r = dict(self.defaults['r'])
        for style in self._chain(sid):
            p.update(style['p'])
            r.update(style['r'])
        p.update(direct)
        name = self.styles.get(sid, {}).get('name', '')
        return {'p': p, 'r': r, 'style_name': name}

    def _numbering(self) -> dict:
        root = self._xml('word/numbering.xml')
        out = {}
        if root is None:
            return out
        abstract = {}
        for a in root.findall(_q(W, 'abstractNum')):
            levels = {}
            for lvl in a.findall(_q(W, 'lvl')):
                fmt = lvl.find(_q(W, 'numFmt'))
                levels[int(_attr(lvl, 'ilvl') or 0)] = _attr(fmt, 'val') if fmt is not None else 'decimal'
            abstract[_attr(a, 'abstractNumId')] = levels
        for num in root.findall(_q(W, 'num')):
            ref = num.find(_q(W, 'abstractNumId'))
            out[_attr(num, 'numId')] = abstract.get(_attr(ref, 'val') if ref is not None else '', {})
        return out

    def _page(self) -> dict:
        body = self.document.find(_q(W, 'body'))
        sect = body.find(_q(W, 'sectPr')) if body is not None else None
        if sect is None and body is not None:
            found = body.findall(f'.//{_q(W, "sectPr")}')
            sect = found[-1] if found else None
        width, height, margins = 210.0, 297.0, [25.0, 25.0, 25.0, 25.0]
        if sect is not None:
            size = sect.find(_q(W, 'pgSz'))
            if size is not None and (_attr(size, 'w') or '').isdigit() and (_attr(size, 'h') or '').isdigit():
                width, height = int(_attr(size, 'w')) * 25.4 / 1440, int(_attr(size, 'h')) * 25.4 / 1440
            mar = sect.find(_q(W, 'pgMar'))
            if mar is not None:
                got = []
                for key in ('top', 'right', 'bottom', 'left'):
                    value = _attr(mar, key) or ''
                    got.append(abs(int(value)) * 25.4 / 1440 if value.lstrip('-').isdigit() else 25.0)
                margins = [round(v, 1) for v in got]
        landscape = width > height
        short, long = sorted((width, height))
        name = min(richdoc.PAGE_SIZES, key=lambda k: abs(richdoc.PAGE_SIZES[k][0] - short) + abs(richdoc.PAGE_SIZES[k][1] - long))
        return {'size': name, 'orientation': 'landscape' if landscape else 'portrait', 'margins_mm': margins,
                'width': width, 'height': height, 'margins': margins}

    # ---- content
    def _picture(self, rid: str) -> str:
        target, external = self.rels.get(rid, ('', False))
        if not target or external:
            return ''
        path = posixpath.normpath(posixpath.join('word', target))
        if not path.lower().endswith(KEEP_PICTURES):
            return ''
        try:
            raw = self.zip.read(path)
        except KeyError:
            return ''
        if len(raw) > 30_000_000:
            return ''
        stem = re.sub(r'[^A-Za-z0-9_\-]+', '_', posixpath.splitext(posixpath.basename(path))[0]).strip('_') or 'figure'
        name = f'{stem}{posixpath.splitext(path)[1].lower()}'
        n = 2
        while name in self.media and self.media[name] != raw:
            name = f'{stem}_{n}{posixpath.splitext(path)[1].lower()}'
            n += 1
        self.media[name] = raw
        return 'media/' + name

    def _drawing(self, drawing) -> dict | None:
        """A picture or a text box of the document: {'kind': 'inline' | 'float', 'src', 'width', 'wrap', 'paras'}."""
        holder = drawing.find(_q(WP, 'inline'))
        floating = holder is None
        if floating:
            holder = drawing.find(_q(WP, 'anchor'))
        if holder is None:
            return None
        extent = holder.find(_q(WP, 'extent'))
        width = int(extent.get('cx') or 0) / 12700 if extent is not None else 0.0
        height = int(extent.get('cy') or 0) / 12700 if extent is not None else 0.0
        blip = holder.find(f'.//{_q(A, "blip")}')
        src = self._picture(blip.get(_q(R, 'embed')) or '') if blip is not None else ''
        out = {'kind': 'float' if floating else 'inline', 'src': src, 'width': width, 'height': height, 'wrap': 'none',
               'paras': [], 'outlined': False}
        if floating:
            wrapped = any(holder.find(_q(WP, tag)) is not None for tag in ('wrapSquare', 'wrapTight', 'wrapThrough'))
            pos = holder.find(_q(WP, 'positionH'))
            side = 'left'
            if pos is not None:
                align = pos.find(_q(WP, 'align'))
                offset = pos.find(_q(WP, 'posOffset'))
                if align is not None and align.text:
                    side = {'right': 'right', 'outside': 'right', 'center': 'center'}.get(align.text.strip(), 'left')
                elif offset is not None and (offset.text or '').strip().lstrip('-').isdigit():
                    x = int(offset.text) / 12700
                    if pos.get('relativeFrom') == 'page':
                        x -= self.page['margins'][3] * 72 / 25.4
                    side = 'right' if x + width / 2 > self.content_pt * 0.55 else 'left'
            out['wrap'] = side if wrapped or side == 'center' else 'none'
            box = holder.find(f'.//{_q(WPS, "txbx")}/{_q(W, "txbxContent")}')
            if box is not None:
                out['paras'] = [self._paragraph(p) for p in box.findall(_q(W, 'p'))]
                line = holder.find(f'.//{_q(WPS, "spPr")}/{_q(A, "ln")}')
                out['outlined'] = line is not None and line.find(_q(A, 'noFill')) is None
        return out

    def _runs(self, p, fmt: dict) -> tuple[list, list]:
        runs, drawings = [], []

        def walk(node, href=''):
            for child in node:
                tag = child.tag
                if tag == _q(W, 'r'):
                    rfmt = dict(fmt)
                    rpr = child.find(_q(W, 'rPr'))
                    if rpr is not None:
                        style = rpr.find(_q(W, 'rStyle'))
                        if style is not None:
                            for s in self._chain(_attr(style, 'val') or ''):
                                rfmt.update(s['r'])
                        rfmt.update(self._rpr(rpr))
                    if href:
                        rfmt['href'] = href
                    for part in child:
                        if part.tag == _q(W, 't'):
                            runs.append({'text': part.text or '', **rfmt})
                        elif part.tag == _q(W, 'tab'):
                            runs.append({'text': ' ', **rfmt})
                        elif part.tag == _q(W, 'noBreakHyphen'):
                            runs.append({'text': '‑', **rfmt})
                        elif part.tag == _q(W, 'br'):
                            runs.append({'pagebreak': True} if _attr(part, 'type') == 'page' else {'br': True})
                        elif part.tag == _q(W, 'sym'):
                            code = _attr(part, 'char') or ''
                            if re.fullmatch(r'[0-9A-Fa-f]{4}', code):
                                value = int(code, 16)
                                runs.append({'text': chr(value - 0xF000 if value >= 0xF000 else value), **rfmt})
                        elif part.tag == _q(W, 'drawing'):
                            got = self._drawing(part)
                            if got:
                                drawings.append(got) if got['kind'] == 'float' else runs.append(
                                    {'img': got['src'], 'width': got['width']} if got['src'] else {'text': ''})
                        elif part.tag == _q(MC, 'AlternateContent'):
                            choice = part.find(_q(MC, 'Choice'))
                            for drawing in (_outer_drawings(choice) if choice is not None else ()):
                                got = self._drawing(drawing)
                                if got:
                                    drawings.append(got)
                elif tag == _q(W, 'hyperlink'):
                    target, external = self.rels.get(child.get(_q(R, 'id')) or '', ('', False))
                    walk(child, target if external and re.match(r'^(https?://|mailto:)', target, re.I) else '')
                elif tag in (_q(W, 'ins'), _q(W, 'smartTag'), _q(W, 'sdt'), _q(W, 'sdtContent'), _q(W, 'fldSimple')):
                    walk(child, href)
        walk(p)
        return runs, drawings

    def _paragraph(self, p) -> dict:
        info = self._para_format(p.find(_q(W, 'pPr')))
        runs, drawings = self._runs(p, info['r'])
        return {'type': 'para', 'p': info['p'], 'r': info['r'], 'runs': runs, 'drawings': drawings,
                'style_name': info['style_name']}

    def _table(self, tbl) -> dict:
        rows = []
        for tr in tbl.findall(_q(W, 'tr')):
            row = []
            for tc in tr.findall(_q(W, 'tc')):
                pr = tc.find(_q(W, 'tcPr'))
                span = pr.find(_q(W, 'gridSpan')) if pr is not None else None
                merge = pr.find(_q(W, 'vMerge')) if pr is not None else None
                if merge is not None and (_attr(merge, 'val') or 'continue') != 'restart':
                    continue                               # the lower part of a cell merged downwards
                row.append({'items': self._body(tc), 'colspan': int(_attr(span, 'val') or 1) if span is not None else 1})
            if row:
                rows.append(row)
        figure = self._figure_table(tbl, rows)
        return figure or {'type': 'table', 'rows': rows}

    def _figure_table(self, tbl, rows) -> dict | None:
        """A one-column table that holds a picture (or an outlined empty box) and at most a caption below is a
        figure — the way this module writes one; floating left or right, the text flows around it."""
        if not rows or len(rows) > 2 or any(len(row) != 1 for row in rows):
            return None
        first = [i for i in rows[0][0]['items'] if i['type'] == 'para']
        if len(first) != len(rows[0][0]['items']):
            return None
        pictures = [r for i in first for r in i['runs'] if r.get('img')]
        pr = tbl.find(_q(W, 'tblPr'))
        place = pr.find(_q(W, 'tblpPr')) if pr is not None else None
        text = ' '.join(self._text(i['runs']) for i in first)
        outlined = tbl.find(f'{_q(W, "tr")}/{_q(W, "tc")}/{_q(W, "tcPr")}/{_q(W, "tcBorders")}') is not None
        if len(pictures) != 1 and not (place is not None and outlined and not pictures):
            return None
        if pictures and text:
            return None
        width = tbl.find(f'{_q(W, "tblPr")}/{_q(W, "tblW")}')
        dxa = int(_attr(width, 'w')) / 20 if width is not None and (_attr(width, 'w') or '').isdigit() and \
            _attr(width, 'type') == 'dxa' else (pictures[0].get('width') or 0 if pictures else 0)
        wrap = 'none'
        if place is not None:
            wrap = {'right': 'right', 'center': 'center'}.get(_attr(place, 'tblpXSpec') or '', 'left')
        else:
            jc = pr.find(_q(W, 'jc')) if pr is not None else None
            wrap = 'center' if jc is not None and _attr(jc, 'val') == 'center' else 'none'
        caption = None
        if len(rows) == 2:
            paras = [i for i in rows[1][0]['items'] if i['type'] == 'para' and self._text(i['runs'])]
            if paras:
                caption = dict(paras[0])
                for extra in paras[1:]:
                    caption['runs'] = caption['runs'] + [{'br': True}] + extra['runs']
        return {'type': 'figure', 'p': {}, 'r': {}, 'runs': [], 'drawings': [], 'caption': caption,
                'drawing': {'src': pictures[0]['img'] if pictures else '', 'width': dxa, 'wrap': wrap,
                            'paras': first if not pictures else []}}

    def _body(self, parent) -> list:
        items = []
        for child in parent:
            if child.tag == _q(W, 'p'):
                items.append(self._paragraph(child))
            elif child.tag == _q(W, 'tbl'):
                items.append(self._table(child))
            elif child.tag == _q(W, 'sdt'):
                content = child.find(_q(W, 'sdtContent'))
                if content is not None:
                    items += self._body(content)
        return items

    # ---- HTML
    @staticmethod
    def _text(runs) -> str:
        return ''.join(r.get('text', '') for r in runs).strip()

    def _roles(self, items: list):
        """Title, authors, affiliation, caption, references: from the style names, else from place and look."""
        seen_body = False
        in_refs = False
        title_done = False
        for item in items:
            if item['type'] != 'para':
                continue
            text = self._text(item['runs'])
            if not text:
                item['role'] = ''
                continue
            name = item.get('style_name', '').lower()
            fmt = item['r']
            align = item['p'].get('align', 'left')
            sizes = [r.get('size') or 0 for r in item['runs'] if r.get('text', '').strip()]
            size = max(sizes) if sizes else 0
            if name == 'title' and not title_done:
                role = 'title'
            elif name.startswith('heading'):
                role = 'heading'
            elif name == 'caption':
                role = 'caption'
            elif not title_done and not seen_body:
                role = 'title'
            elif not seen_body and align == 'center':
                italic = all(r.get('i', fmt.get('i')) for r in item['runs'] if r.get('text', '').strip())
                role = 'affiliation' if italic else 'authors'
            elif re.match(r'^(references?|literature)\b', text, re.I) or re.match(r'^\[1\]', text) or in_refs:
                role = 'references'
                in_refs = True
            elif re.match(r'^(fig(ure)?\.?|table)\s*\d+', text, re.I) and len(text) < 600:
                role = 'caption'
            else:
                role = 'body'
                del size
            if role == 'title':
                title_done = True
            if role == 'body':
                seen_body = True
            item['role'] = role

    def _run_html(self, runs: list, base: dict) -> str:
        out = []
        for r in runs:
            if r.get('br'):
                out.append('<br>')
                continue
            if 'img' in r:
                if r.get('img'):
                    width = f' style="width: {r["width"]:.1f}pt"' if r.get('width') else ''
                    out.append(f'<img data-media="{escape(r["img"], quote=True)}" alt=""{width}>')
                continue
            if 'text' not in r:
                continue
            text = escape(r['text'], quote=False)
            if not text:
                continue
            css = []
            if r.get('font') and r['font'] != base.get('font'):
                css.append(f"font-family: {richdoc._first_font(r['font'])}")
            if r.get('size') and r['size'] != base.get('size'):
                css.append(f"font-size: {r['size']:g}pt")
            if bool(r.get('b')) != bool(base.get('b')):
                css.append('font-weight: ' + ('bold' if r.get('b') else 'normal'))
            if bool(r.get('i')) != bool(base.get('i')):
                css.append('font-style: ' + ('italic' if r.get('i') else 'normal'))
            if r.get('color') and r['color'] != base.get('color', '#000000'):
                css.append('color: ' + r['color'])
            if r.get('bg'):
                css.append('background-color: ' + r['bg'])
            if r.get('u'):
                text = f'<u>{text}</u>'
            if r.get('s'):
                text = f'<s>{text}</s>'
            if r.get('sup'):
                text = f'<sup>{text}</sup>'
            elif r.get('sub'):
                text = f'<sub>{text}</sub>'
            if css:
                text = f'<span style="{"; ".join(css)}">{text}</span>'
            if r.get('href'):
                text = f'<a href="{escape(r["href"], quote=True)}">{text}</a>'
            out.append(text)
        return ''.join(out)

    def _para_html(self, item: dict, tag: str = 'p', in_list: bool = False) -> str:
        p, base = item['p'], dict(item['r'])
        texts = [r for r in item['runs'] if r.get('text', '').strip()]
        for key in ('font', 'size', 'b', 'i'):                 # what every run shares belongs to the paragraph
            values = {(r.get(key) or None) for r in texts}
            if len(values) == 1 and texts:
                base[key] = next(iter(values))
        css = []
        if base.get('font'):
            css.append(f"font-family: {richdoc._first_font(base['font'])}")
        css.append(f"font-size: {(base.get('size') or 10):g}pt")
        css.append('font-weight: ' + ('bold' if base.get('b') else 'normal'))
        css.append('font-style: ' + ('italic' if base.get('i') else 'normal'))
        if base.get('color') and base['color'] != '#000000':
            css.append('color: ' + base['color'])
        css.append('text-align: ' + p.get('align', 'left'))
        if p.get('line') is not None:
            css.append(f"line-height: {p['line']}")
        css.append(f"margin-top: {p.get('before', 0):g}pt")
        css.append(f"margin-bottom: {p.get('after', 0):g}pt")
        if not in_list:
            if p.get('left'):
                css.append(f"margin-left: {p['left']:g}pt")
            if p.get('right'):
                css.append(f"margin-right: {p['right']:g}pt")
            if p.get('first'):
                css.append(f"text-indent: {p['first']:g}pt")
        role = f' data-role="{item["role"]}"' if item.get('role') and tag == 'p' else ''
        inner = self._run_html(item['runs'], base) or '<br>'
        return f'<{tag}{role} style="{"; ".join(css)}">{inner}</{tag}>'

    def _merged(self, paras: list) -> dict | None:
        """Several paragraphs as one (a caption), a line break between them."""
        paras = [q for q in paras if self._text(q['runs'])]
        if not paras:
            return None
        merged = dict(paras[0], role='caption')
        merged['runs'] = [r for r in merged['runs'] if 'img' not in r]
        for extra in paras[1:]:
            merged['runs'] = merged['runs'] + [{'br': True}] + [r for r in extra['runs'] if 'img' not in r]
        return merged

    def _figure_html(self, drawing: dict, caption: dict | None = None) -> str:
        pct = max(10.0, min(100.0, drawing['width'] / max(1.0, self.content_pt) * 100)) if drawing.get('width') else 45.0
        wrap = drawing.get('wrap') or 'none'
        cap = self._para_html(caption, 'figcaption') if caption else ''
        if drawing.get('src'):
            inner = f'<img data-media="{escape(drawing["src"], quote=True)}" alt="">'
            cls = 'ab-fig'
        else:
            label = ' · '.join(filter(None, (self._text(p['runs']) for p in drawing.get('paras', [])))) or 'Figure'
            inner = f'<div class="ab-ph">{escape(label[:200])}</div>'
            cls = 'ab-fig placeholder'
        return f'<figure class="{cls}" data-wrap="{wrap}" style="width: {pct:.0f}%">{inner}{cap}</figure>'

    def _html(self, items: list, top: bool = True) -> str:
        out: list[str] = []
        lists: list[str] = []
        last_figure = -1                                    # index in ``out`` of a figure that has no caption yet

        def close_lists(depth=0):
            while len(lists) > depth:
                out.append(f'</{lists.pop()}>')
        after_table = False
        for item in items:
            was_table, after_table = after_table, item['type'] in ('figure', 'table')
            if item['type'] == 'figure':
                close_lists()
                out.append(self._figure_html(item['drawing'], item.get('caption')))
                continue
            if item['type'] == 'table':
                close_lists()
                rows = ''.join('<tr>' + ''.join(
                    '<td' + (f' colspan="{c["colspan"]}"' if c['colspan'] > 1 else '') + '>'
                    + self._html(c['items'], top=False) + '</td>' for c in row) + '</tr>' for row in item['rows'])
                out.append(f'<table><tbody>{rows}</tbody></table>')
                continue
            p = item['p']
            floats = []
            for drawing in item.get('drawings', []):
                texts = [q for q in drawing.get('paras', []) if self._text(q['runs'])]
                captions = [q for q in texts if re.match(r'^\s*(fig(ure)?\.?|table)\s*\d+', self._text(q['runs']), re.I)]
                labels = [q for q in texts if q not in captions]
                label = ' '.join(self._text(q['runs']) for q in labels)
                if drawing['src']:                           # a picture in a box: the text of the box is its caption
                    drawing['own_caption'] = self._merged(texts)
                    floats.append(('figure', drawing))
                elif captions and not labels:
                    floats.append(('caption', drawing))
                elif texts and (drawing['outlined'] or re.search(r'figure|place\s*holder|image|picture', label, re.I)):
                    drawing['paras'], drawing['own_caption'] = labels, self._merged(captions)
                    floats.append(('figure', drawing))
                elif texts:
                    floats.append(('text', drawing))
            pending = None
            for kind, drawing in floats:
                if kind == 'figure':
                    pending = drawing
            caption_for_pending = None
            for kind, drawing in floats:
                if kind == 'caption':
                    paras = [q for q in drawing['paras'] if self._text(q['runs'])]
                    merged = dict(paras[0])
                    for extra in paras[1:]:
                        merged['runs'] = merged['runs'] + [{'br': True}] + extra['runs']
                    merged['role'] = 'caption'
                    if pending is not None and caption_for_pending is None:
                        caption_for_pending = merged
                    elif last_figure >= 0:
                        out[last_figure] = out[last_figure].replace('</figure>', self._para_html(merged, 'figcaption') + '</figure>')
                        last_figure = -1
                    else:
                        close_lists()
                        out.append(self._para_html(merged))
            for kind, drawing in floats:
                if kind == 'figure':
                    close_lists()
                    caption = drawing.get('own_caption') or (caption_for_pending if drawing is pending else None)
                    out.append(self._figure_html(drawing, caption))
                    last_figure = len(out) - 1 if caption is None else -1
                elif kind == 'text':
                    close_lists()
                    for q in drawing['paras']:
                        if self._text(q['runs']):
                            q['role'] = 'body'
                            out.append(self._para_html(q))
            if p.get('break_before') or any(r.get('pagebreak') for r in item['runs']):
                close_lists()
                out.append('<div class="ab-pagebreak"></div>')
                item['runs'] = [r for r in item['runs'] if not r.get('pagebreak')]
            num = p.get('num')
            text = self._text(item['runs'])
            has_content = text or any('img' in r for r in item['runs'])
            if num and num[0] != '0' and has_content:
                kind = 'ul' if self.numbering.get(num[0], {}).get(num[1], 'bullet') == 'bullet' else 'ol'
                depth = num[1] + 1
                close_lists(depth)
                if len(lists) == depth and lists[-1] != kind:
                    close_lists(depth - 1)
                while len(lists) < depth:
                    lists.append(kind)
                    out.append(f'<{kind}>')
                out.append(self._para_html(item, 'li', in_list=True))
                continue
            close_lists()
            if item.get('drawings') and not has_content:
                continue                                    # the paragraph only held the anchor of a figure
            if not has_content and (not top or was_table):
                continue                                    # the empty paragraph a table must be followed by
            out.append(self._para_html(item))
        close_lists()
        return ''.join(out)

    def read(self) -> dict:
        body = self.document.find(_q(W, 'body'))
        items = self._body(body) if body is not None else []
        self._roles(items)
        html = self._html(items)
        html = re.sub(r'(<p[^>]*><br></p>)+$', '', html)         # empty paragraphs at the end
        title = next((self._text(i['runs']) for i in items if i['type'] == 'para' and i.get('role') == 'title'), '')
        base_r = self.base['r']
        styles = {'base': {'font-family': richdoc._first_font(base_r.get('font') or 'Times New Roman') or 'Times New Roman',
                           'font-size': f"{(base_r.get('size') or 10):g}pt"}}
        return {'html': richdoc.sanitize(html), 'media': self.media, 'title': title[:200], 'styles': styles,
                'page': {k: self.page[k] for k in ('size', 'orientation', 'margins_mm')}}


def read_docx(data: bytes) -> dict:
    """``{'html', 'page', 'styles', 'media': {file name: bytes}, 'title'}`` of a ``.docx`` file."""
    return _Reader(data).read()
