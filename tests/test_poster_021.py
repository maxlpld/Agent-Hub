"""0.21: the Poster page. Conference projects keep an abstract and its poster together; the abstract is a text
document (cleaned HTML) exported in every usual format and read back from a ``.docx`` file; one request places it on
a poster (a one-page deck of a poster size) and brings the poster up to date later. No network, no real agent."""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js'
B = '/api/v1/docs/poster'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAEElEQVR42mNk+M/wn4EIAAA8LQH/ASGqLgAAAABJRU5ErkJggg==')
ABSTRACT = ('<p data-role="title">Charge dissipation of C<sub>60</sub> on NaCl</p>'
            '<p data-role="authors"><u>M. Example</u>, A. Other</p>'
            '<p data-role="affiliation">Department of Physics, Example University</p>'
            '<figure class="ab-fig" data-wrap="left" style="width: 45%"><img data-media="media/scan.png" alt="">'
            '<figcaption><b>Figure 1.</b> A scan.</figcaption></figure>'
            '<p data-role="body">Energy is <b>dissipated</b> when the charge state changes; E = mc<sup>2</sup>.</p>'
            '<ul><li>first</li><li>second</li></ul>'
            '<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>'
            '<p data-role="references">[1] A. Author, <i>Journal</i> <b>1</b>, 2 (2026).</p>')


def q(**kw):
    return '?' + urllib.parse.urlencode(kw)


def raw(api, method, path, data: bytes, expect=200):
    return api.call(method, path, raw=data, headers={'Content-Type': 'application/octet-stream'}, expect=expect)


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    (tmp_path / 'home').mkdir()
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


def project_with_abstract(api, title='ECOSS abstract'):
    p = api.post(B, {'title': title, 'event': 'ECOSS 39', 'deadline': '2027-03-15', 'abstract': 'Conference_Abstract'})
    media = raw(api, 'POST', B + '/media' + q(project=p['id'], name='scan.png'), PNG)
    assert media == {'src': 'media/scan.png', 'width': 2, 'height': 1}
    got = api.get(B + '/abstract' + q(project=p['id']))
    doc = dict(got['abstract'], html=ABSTRACT)
    saved = api.call('PUT', B + '/abstract', {'project': p['id'], 'abstract': doc, 'base_mtime': got['mtime']})
    assert 'conflict' not in saved
    return p['id'], got


# ======================================================================= the text of an abstract
def test_the_html_of_an_abstract_is_cleaned():
    from agent_hub.documents import richdoc
    dirty = ('<p data-role="title" onclick="x()" style="font-size: 14pt; background: url(http://example.org/x)">T'
             '<script>alert(1)</script></p><img src="https://example.org/track.png"><img data-media="../secret.png">'
             '<a href="javascript:alert(1)">bad</a><a href="https://example.org">good</a>'
             '<figure class="ab-fig evil" data-wrap="left"><img data-media="media/a.png" onerror="x()"></figure>'
             '<span class="ab-math" data-latex="x^2"><img src="data:image/png;base64,AAAA"></span><iframe src="x"></iframe>')
    clean = richdoc.sanitize(dirty)
    assert 'script' not in clean and 'onclick' not in clean and 'onerror' not in clean and 'iframe' not in clean
    assert 'example.org/track' not in clean and 'secret' not in clean and 'javascript' not in clean and 'url(' not in clean
    assert '<p data-role="title" style="font-size: 14pt">T</p>' in clean and '<a href="https://example.org">good</a>' in clean
    assert '<figure class="ab-fig" data-wrap="left"><img data-media="media/a.png" alt=""></figure>' in clean
    assert 'data-latex="x^2"' in clean and richdoc.sanitize(clean) == clean          # cleaning again changes nothing


def test_blocks_runs_and_the_parts_a_poster_needs():
    from agent_hub.documents import richdoc
    blocks = richdoc.parse(ABSTRACT)
    assert [b['type'] for b in blocks] == ['para', 'para', 'para', 'figure', 'para', 'para', 'para', 'table', 'para']
    title = blocks[0]
    assert title['role'] == 'title' and title['align'] == 'center' and title['runs'][0]['b'] and title['runs'][0]['size'] == 14
    assert [r.get('sub') for r in title['runs']] == [None, True, None]
    assert blocks[3]['wrap'] == 'left' and blocks[3]['width_pct'] == 45 and blocks[3]['src'] == 'media/scan.png'
    assert richdoc.run_text(blocks[3]['caption']['runs']) == 'Figure 1. A scan.'
    assert blocks[5]['list'] == {'kind': 'ul', 'depth': 0, 'n': 1, 'id': 1} and blocks[4]['align'] == 'justify'
    parts = richdoc.parts(ABSTRACT)
    assert richdoc.run_text(parts['title']['runs']) == 'Charge dissipation of C60 on NaCl'
    assert len(parts['authors']) == 1 and len(parts['affiliations']) == 1 and len(parts['figures']) == 1
    assert len(parts['references']) == 1 and parts['figures'][0]['caption'] is not None
    # a document without roles (an imported one): the first paragraph is the title, centred lines the authors
    plain = ('<p style="text-align: center">My title</p><p style="text-align: center">A. Author</p>'
             '<p style="text-align: center; font-style: italic">Uni</p><p>Text.</p><p>References</p><p>[1] X</p>')
    guessed = richdoc.parts(plain)
    assert richdoc.run_text(guessed['title']['runs']) == 'My title' and len(guessed['authors']) == 1
    assert len(guessed['affiliations']) == 1 and len(guessed['body']) == 1 and len(guessed['references']) == 2


def test_text_markdown_latex_and_rtf():
    from agent_hub.documents import richdoc
    blocks = richdoc.parse(ABSTRACT)
    text = richdoc.to_text(blocks)
    assert text.startswith('Charge dissipation of C60 on NaCl\n\nM. Example, A. Other') and '- first\n- second' in text
    md = richdoc.to_markdown(blocks)
    assert md.startswith('# Charge dissipation of C<sub>60</sub> on NaCl') and '![Figure](media/scan.png)' in md
    assert 'Energy is **dissipated**' in md and '| A | B |' in md and '- first\n- second\n\n|' in md
    tex = richdoc.to_latex(blocks)
    assert '\\begin{wrapfigure}{l}{0.45\\textwidth}' in tex and '\\includegraphics[width=\\linewidth]{media/scan.png}' in tex
    assert 'C\\textsubscript{60}' in tex and '\\textbf{dissipated}' in tex and '\\begin{itemize}' in tex
    assert 'paperwidth=210.0mm' in tex and 'top=25.0mm' in tex and tex.rstrip().endswith('\\end{document}')
    assert 'ulem' not in tex                                  # a package only when the text needs it
    assert 'ulem' in richdoc.to_latex(richdoc.parse('<p><s>gone</s></p>'))
    rtf = richdoc.to_rtf(blocks).decode('ascii')
    assert rtf.startswith('{\\rtf1') and '\\paperw11906\\paperh16838' in rtf and '\\qc' in rtf and '\\b dissipated' in rtf
    assert '\\u181?m \\u224? 5 \\u197?' in richdoc.to_rtf(richdoc.parse('<p>µm à 5 Å</p>')).decode('ascii')


def test_one_stylesheet_for_the_page_and_the_exports():
    from agent_hub.documents import richdoc
    css = richdoc.doc_css('.ab-page')
    assert '.ab-page [data-role="title"] { font-size: 14pt; font-weight: bold; text-align: center' in css
    assert '"Times New Roman", "Liberation Serif"' in css and 'figure.ab-fig[data-wrap="left"] { float: left' in css
    sans = richdoc.doc_css('.x', {'styles': {'base': {'font-family': 'Arial', 'font-size': '10pt'},
                                             'title': {'font-size': '16pt'}, 'nope': {'color': 'red'},
                                             'body': {'background': 'url(x)'}}})
    assert '.x { font-family: Arial, "Liberation Sans"' in sans and 'font-size: 10pt' in sans and 'font-size: 16pt' in sans
    assert 'url(' not in sans and 'nope' not in sans
    page = richdoc.standalone_html(ABSTRACT, {'page': {'size': 'Letter', 'margins_mm': [20, 15, 20, 15]}},
                                   lambda rel: (PNG, 'image/png'), 'My abstract')
    assert '@page { size: 215.9mm 279.4mm; margin: 20.0mm 15.0mm 20.0mm 15.0mm; }' in page
    assert 'src="data:image/png;base64,' in page and 'data-media' not in page and '<title>My abstract</title>' in page


def test_docx_written_and_read_back():
    from agent_hub.documents import docx_io, richdoc
    blocks = richdoc.parse(ABSTRACT)
    data = docx_io.write_docx(blocks, {'title': 'T', 'page': {'size': 'A4', 'margins_mm': [20, 25, 20, 25]}},
                              lambda src, d: (PNG, 2, 1, 'png') if src else None)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        document = z.read('word/document.xml').decode('utf8')
        styles = z.read('word/styles.xml').decode('utf8')
        assert z.read('word/media/image1.png') == PNG
    assert {'[Content_Types].xml', '_rels/.rels', 'word/document.xml', 'word/styles.xml', 'word/numbering.xml'} <= set(names)
    assert '<w:pStyle w:val="Title"/>' in document and 'w:tblpXSpec="left"' in document        # the figure floats left
    assert '<w:vertAlign w:val="subscript"/>' in document and '<w:jc w:val="both"/>' in document
    assert 'w:styleId="Affiliation"' in styles and 'Times New Roman' in styles
    import xml.dom.minidom
    xml.dom.minidom.parseString(document)                    # well-formed
    back = docx_io.read_docx(data)
    assert back['title'] == 'Charge dissipation of C60 on NaCl' and back['page']['margins_mm'] == [20.0, 25.0, 20.0, 25.0]
    assert list(back['media']) == ['image1.png'] and back['styles']['base']['font-family'] == 'Times New Roman'
    again = richdoc.parse(back['html'])
    assert [b['type'] for b in again] == [b['type'] for b in blocks]
    assert [b.get('role') for b in again if b['type'] == 'para'][:3] == ['title', 'authors', 'affiliation']
    figure = next(b for b in again if b['type'] == 'figure')
    assert figure['wrap'] == 'left' and figure['src'] == 'media/image1.png' and abs(figure['width_pct'] - 45) <= 1
    assert richdoc.run_text(figure['caption']['runs']) == 'Figure 1. A scan.'
    title = again[0]
    assert title['align'] == 'center' and title['runs'][0]['b'] and title['runs'][0]['size'] == 14
    assert any(r.get('sub') for r in title['runs']) and any(r.get('u') for r in again[1]['runs'])
    with pytest.raises(docx_io.DocxError):
        docx_io.read_docx(b'not a document')


def test_a_document_from_another_program_is_read_with_its_formatting():
    """Styles (document defaults, a style chain), direct formatting, a list, an anchored picture with text wrap."""
    from agent_hub.documents import docx_io, richdoc
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    ns = (w + ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"')
    styles = (f'<w:styles {w}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial"/><w:sz w:val="20"/></w:rPr>'
              '</w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
              '<w:name w:val="Normal"/></w:style><w:style w:type="paragraph" w:styleId="Big"><w:name w:val="Title"/>'
              '<w:basedOn w:val="Normal"/><w:pPr><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr>'
              '</w:style></w:styles>')
    anchor = ('<w:r><w:drawing><wp:anchor><wp:positionH relativeFrom="column"><wp:align>right</wp:align></wp:positionH>'
              '<wp:extent cx="2540000" cy="1270000"/><wp:wrapSquare wrapText="bothSides"/><a:graphic><a:graphicData>'
              '<a:blip r:embed="rId5"/></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')
    document = (f'<w:document {ns}><w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Big"/></w:pPr><w:r><w:t>My title</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>A. Author</w:t></w:r></w:p>'
                f'<w:p>{anchor}<w:r><w:t xml:space="preserve">Text with </w:t></w:r><w:r><w:rPr><w:i/><w:color w:val="FF0000"/>'
                '</w:rPr><w:t>red italic</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>item</w:t></w:r></w:p>'
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1080" w:bottom="1440" w:left="1080"/>'
                '</w:sectPr></w:body></w:document>')
    numbering = (f'<w:numbering {w}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl>'
                 '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId5" '
            'Type="x" Target="media/pic.png"/></Relationships>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('word/document.xml', document)
        z.writestr('word/styles.xml', styles)
        z.writestr('word/numbering.xml', numbering)
        z.writestr('word/_rels/document.xml.rels', rels)
        z.writestr('word/media/pic.png', PNG)
    got = docx_io.read_docx(buffer.getvalue())
    assert got['page'] == {'size': 'Letter', 'orientation': 'portrait', 'margins_mm': [25.4, 19.1, 25.4, 19.1]}
    assert got['title'] == 'My title' and got['styles']['base'] == {'font-family': 'Arial', 'font-size': '10pt'}
    blocks = richdoc.parse(got['html'])
    assert [b['type'] for b in blocks] == ['para', 'para', 'figure', 'para', 'para']
    assert blocks[0]['role'] == 'title' and blocks[0]['runs'][0]['size'] == 16 and blocks[0]['runs'][0]['font'] == 'Arial'
    assert blocks[1]['role'] == 'authors' and blocks[1]['runs'][0]['u']
    assert blocks[2]['wrap'] == 'right' and blocks[2]['src'] == 'media/pic.png' and 35 < blocks[2]['width_pct'] < 45
    assert blocks[3]['runs'][1]['i'] and blocks[3]['runs'][1]['color'] == '#FF0000' and blocks[3]['runs'][0]['size'] == 10
    assert blocks[4]['list']['kind'] == 'ol'


def test_a_figure_place_holder_and_its_caption_in_text_boxes_are_read():
    """The template of a conference: an outlined box "insert figure here" and its caption in a box of its own."""
    from agent_hub.documents import docx_io, richdoc
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
          'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
          'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')

    def box(text, outline, x):
        paras = ''.join(f'<w:p><w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:t>{line}</w:t></w:r></w:p>' for line in text)
        return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:anchor>'
                f'<wp:positionH relativeFrom="column"><wp:posOffset>{x}</wp:posOffset></wp:positionH>'
                '<wp:extent cx="2700000" cy="2000000"/><wp:wrapSquare wrapText="bothSides"/><a:graphic><a:graphicData>'
                f'<wps:wsp><wps:spPr>{"<a:ln><a:solidFill/></a:ln>" if outline else "<a:ln><a:noFill/></a:ln>"}</wps:spPr>'
                f'<wps:txbx><w:txbxContent>{paras}</w:txbxContent></wps:txbx></wps:wsp></a:graphicData></a:graphic>'
                '</wp:anchor></w:drawing></mc:Choice><mc:Fallback><w:pict><w:t>fallback text, not read</w:t></w:pict>'
                '</mc:Fallback></mc:AlternateContent></w:r>')
    document = (f'<w:document {ns}><w:body><w:p><w:r><w:t>Title</w:t></w:r></w:p>'
                f'<w:p>{box(["Figure place holder", "Insert figure here"], True, 0)}'
                f'{box(["Figure 1. Caption text"], False, 0)}<w:r><w:t>Main text beside the figure.</w:t></w:r></w:p>'
                '</w:body></w:document>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('word/document.xml', document)
    got = docx_io.read_docx(buffer.getvalue())
    blocks = richdoc.parse(got['html'])
    assert [b['type'] for b in blocks] == ['para', 'figure', 'para'] and 'fallback' not in got['html']
    figure = blocks[1]
    assert figure['placeholder'] and figure['wrap'] == 'left' and figure['placeholder_text'] == 'Figure place holder · Insert figure here'
    assert richdoc.run_text(figure['caption']['runs']) == 'Figure 1. Caption text' and figure['caption']['runs'][0]['size'] == 9
    assert richdoc.run_text(blocks[2]['runs']) == 'Main text beside the figure.'


# The order the format requires for the children of these elements (from the standard's schema): a word processor
# that checks it refuses a file that has them in another order.
DOCX_ORDER = {
    'pPr': ['pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr', 'widowControl', 'numPr',
        'suppressLineNumbers', 'pBdr', 'shd', 'tabs', 'suppressAutoHyphens', 'kinsoku', 'wordWrap',
        'overflowPunct', 'topLinePunct', 'autoSpaceDE', 'autoSpaceDN', 'bidi', 'adjustRightInd', 'snapToGrid',
        'spacing', 'ind', 'contextualSpacing', 'mirrorIndents', 'suppressOverlap', 'jc', 'textDirection',
        'textAlignment', 'textboxTightWrap', 'outlineLvl', 'divId', 'cnfStyle', 'rPr', 'sectPr', 'pPrChange'],
    'rPr': ['rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps', 'strike', 'dstrike', 'outline',
        'shadow', 'emboss', 'imprint', 'noProof', 'snapToGrid', 'vanish', 'webHidden', 'color', 'spacing', 'w',
        'kern', 'position', 'sz', 'szCs', 'highlight', 'u', 'effect', 'bdr', 'shd', 'fitText', 'vertAlign',
        'rtl', 'cs', 'em', 'lang', 'eastAsianLayout', 'specVanish', 'oMath', 'rPrChange'],
    'tblPr': ['tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual', 'tblStyleRowBandSize', 'tblStyleColBandSize',
        'tblW', 'jc', 'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout', 'tblCellMar', 'tblLook',
        'tblCaption', 'tblDescription', 'tblPrChange'],
    'tcPr': ['cnfStyle', 'tcW', 'gridSpan', 'hMerge', 'vMerge', 'tcBorders', 'shd', 'noWrap', 'tcMar',
        'textDirection', 'tcFitText', 'vAlign', 'hideMark', 'headers', 'cellIns', 'cellDel', 'cellMerge',
        'tcPrChange'],
    'trPr': ['cnfStyle', 'divId', 'gridBefore', 'gridAfter', 'wBefore', 'wAfter', 'cantSplit', 'trHeight',
        'tblHeader', 'tblCellSpacing', 'jc', 'hidden', 'ins', 'del', 'trPrChange'],
    'style': ['name', 'aliases', 'basedOn', 'next', 'link', 'autoRedefine', 'hidden', 'uiPriority',
        'semiHidden', 'unhideWhenUsed', 'qFormat', 'locked', 'personal', 'personalCompose', 'personalReply',
        'rsid', 'pPr', 'rPr', 'tblPr', 'trPr', 'tcPr', 'tblStylePr'],
    'lvl': ['start', 'numFmt', 'lvlRestart', 'pStyle', 'isLgl', 'suff', 'lvlText', 'lvlPicBulletId', 'legacy',
        'lvlJc', 'pPr', 'rPr'],
    'sectPr': ['headerReference', 'footerReference', 'footnotePr', 'endnotePr', 'type', 'pgSz', 'pgMar',
        'paperSrc', 'pgBorders', 'lnNumType', 'pgNumType', 'cols', 'formProt', 'vAlign', 'noEndnote',
        'titlePg', 'textDirection', 'bidi', 'rtlGutter', 'docGrid', 'printerSettings', 'sectPrChange'],
}
RICH = ('<p data-role="title">Title &amp; &lt;more&gt; C<sub>60</sub></p><p data-role="authors"><u>A. One</u><sup>1</sup></p>'
        '<figure class="ab-fig" data-wrap="left" style="width: 45%"><img data-media="media/scan.png" alt=""><figcaption>'
        '<b>Figure 1.</b> Caption.</figcaption></figure>'
        '<figure class="ab-fig" data-wrap="right" style="width: 30%"><img data-media="media/scan.png" alt=""></figure>'
        '<p data-role="body" style="line-height: 1.725; margin-top: 6pt; text-indent: 18pt; margin-left: 18pt">Text '
        '<span style="color: rgb(200, 0, 0); background-color: rgb(255, 255, 0); font-family: Arial; font-size: 9pt">x</span> '
        '<s>gone</s> <a href="https://example.org/a?b=1&amp;c=2">link</a> pasted\x0bcontrol\x00chars and 5 µm.</p>'
        '<p data-role="heading">Methods</p><ul><li>one<ul><li>nested</li></ul></li></ul><ol><li>first</li></ol><ol><li>again</li></ol>'
        '<table><tr><th>A</th><th>B</th></tr><tr><td colspan="2">wide</td></tr><tr><td></td><td>x<br>y</td></tr></table>'
        '<table><tr><td>a second table right after</td></tr></table><hr><div class="ab-pagebreak"></div>'
        '<figure class="ab-fig placeholder" data-wrap="none" style="width: 40%"><div class="ab-ph">Figure place holder</div></figure>'
        '<p data-role="references">[1] Ref.</p>'
        '<figure class="ab-fig" data-wrap="left" style="width: 25%"><img data-media="media/lost.png" alt="lost"></figure>')


def test_the_docx_file_is_one_a_word_processor_accepts():
    """What makes a word processor say "the file is damaged": text that is not XML, children in the wrong order,
    two tables stuck together, a picture or link without its part. Checked on a text with everything in it."""
    from xml.etree import ElementTree as ET
    from agent_hub.documents import docx_io, richdoc
    assert richdoc.sanitize('<p>a\x0bb\x00c\x1fd\ud800e</p>') == '<p>abcde</p>'          # stripped when the text is cleaned
    blocks = richdoc.parse(RICH)
    data = docx_io.write_docx(blocks, {'title': 'T & <x>\x0b'}, lambda src, d: (PNG, 2, 1, 'png') if src == 'media/scan.png' else None)
    w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        parts = {n: ET.fromstring(z.read(n)) for n in names if n.endswith(('.xml', '.rels'))}      # every part is XML
        document = z.read('word/document.xml').decode('utf8')
        types = z.read('[Content_Types].xml').decode('utf8')
        settings = z.read('word/settings.xml').decode('utf8')
        links = z.read('word/_rels/document.xml.rels').decode('utf8')
        rels = {r.get('Id'): r for r in parts['word/_rels/document.xml.rels']}
    for name in ('word/document.xml', 'word/styles.xml', 'word/numbering.xml'):
        for el in parts[name].iter():
            order = DOCX_ORDER.get(el.tag.replace(w, '')) if el.tag.startswith(w) else None
            if order is None:
                continue
            children = [c.tag.replace(w, '') for c in el]
            assert all(c in order for c in children), (name, el.tag, children)
            places = [order.index(c) for c in children]
            assert places == sorted(places), (name, el.tag.replace(w, ''), children)
    body = parts['word/document.xml'].find(w + 'body')
    kinds = [c.tag.replace(w, '') for c in body]
    assert kinds[-1] == 'sectPr' and kinds[-2] == 'p'                       # a paragraph ends the text
    assert all(not (a == 'tbl' and b == 'tbl') for a, b in zip(kinds, kinds[1:]))        # no two tables stuck together
    assert kinds.count('tbl') == 6 and 'tblpXSpec="left"' in document and 'tblpXSpec="right"' in document
    for cell in parts['word/document.xml'].iter(w + 'tc'):
        assert [c.tag for c in cell][-1] == w + 'p'                          # every cell ends with a paragraph
    for used in re.findall(r'r:(?:embed|id)="([^"]+)"', document):             # pictures and links have their part
        assert used in rels, used
        if rels[used].get('TargetMode') != 'External':
            assert 'word/' + rels[used].get('Target') in names
    for name in names:                                                        # every part has a content type
        assert f'Extension="{name.rsplit(".", 1)[-1]}"' in types or f'PartName="/{name}"' in types, name
    ids = re.findall(r'<wp:docPr id="(\d+)"', document)
    assert len(ids) == len(set(ids)) == 2
    assert 'pastedcontrolchars' in document and '\x0b' not in document and 'Title &amp; &lt;more&gt; C' in document
    assert 'w:name="compatibilityMode"' in settings and 'https://example.org/a?b=1&amp;c=2' in links
    # the same text through the reader: nothing lost, nothing added
    back = richdoc.parse(docx_io.read_docx(data)['html'])
    def words(bs):
        text = ' '.join(richdoc.run_text(b['runs']) for b in richdoc._walk(bs) if b['type'] == 'para')
        return sorted(re.findall(r'\w+', text))
    # (the empty figure box is written as a box with its label in it: these three words are the only ones more)
    assert words(back) == sorted(words(blocks) + ['Figure', 'place', 'holder'])
    assert [b['wrap'] for b in back if b['type'] == 'figure'][:2] == ['left', 'right']
    # the header cells of a table are centred and bold, as on the page
    cells = next(b for b in blocks if b['type'] == 'table')['rows'][0]
    assert [c['blocks'][0]['align'] for c in cells] == ['center', 'center'] and cells[0]['blocks'][0]['runs'][0]['b']


def test_odt_is_a_valid_package():
    from agent_hub.documents import odt_io, richdoc
    data = odt_io.write_odt(richdoc.parse(ABSTRACT), {'title': 'T'}, lambda src, d: (PNG, 2, 1, 'png') if src else None)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        first = z.infolist()[0]
        assert first.filename == 'mimetype' and first.compress_type == zipfile.ZIP_STORED
        assert z.read('mimetype') == b'application/vnd.oasis.opendocument.text'
        content = z.read('content.xml').decode('utf8')
        styles = z.read('styles.xml').decode('utf8')
        assert 'Pictures/image1.png' in z.namelist() and 'Pictures/image1.png' in z.read('META-INF/manifest.xml').decode()
    import xml.dom.minidom
    xml.dom.minidom.parseString(content)
    xml.dom.minidom.parseString(styles)
    assert 'draw:style-name="frLeft"' in content and '<draw:text-box' in content and '<text:list ' in content
    assert 'style:name="Frame"' in styles and 'fo:page-width="210mm"' in styles and 'style:name="Title"' in styles


# ======================================================================= projects
def test_projects_keep_an_abstract_and_its_poster_together(hub, tmp_path):
    _handle, api = hub
    ov = api.get(B)
    assert ov['projects'] == [] and ov['sizes'][0] == 'A0 portrait' and ov['statuses'] == ['draft', 'submitted', 'accepted', 'presented']
    assert [t['name'] for t in ov['templates']['abstract']] == ['Conference_Abstract.json', 'Extended_Abstract.json',
                                                               'Structured_Sans.json', 'Text_Only.json']
    assert {'Clean.json', 'Mono.json'} <= {t['name'] for t in ov['templates']['poster']}
    assert [e['format'] for e in ov['exports']] == ['pdf', 'docx', 'odt', 'rtf', 'html', 'md', 'tex', 'txt']
    assert Path(ov['root']).name == 'Posters' and (Path(ov['root']) / 'README.md').is_file()
    pid, got = project_with_abstract(api)
    assert got['abstract']['page_limit'] == 1 and got['abstract']['page']['size'] == 'A4' and '{scope}' in got['css']
    assert 'Figure place holder' in got['abstract']['html']                  # the template's figure box
    folder = Path(ov['root']) / pid
    assert sorted(p.name for p in folder.iterdir()) == ['abstract.json', 'media', 'project.json']
    info = api.get(B + '/project' + q(project=pid))
    assert info['title'] == 'ECOSS abstract' and info['event'] == 'ECOSS 39' and info['deadline'] == '2027-03-15'
    assert info['status'] == 'draft' and info['abstract']['words'] > 10 and info['poster'] is None and info['figures'] == 1
    assert info['abstract']['title'] == 'Charge dissipation of C60 on NaCl'             # taken from the text
    # what was saved is the cleaned text; a stale save is answered with the other version
    now = api.get(B + '/abstract' + q(project=pid))
    assert now['abstract']['html'].startswith('<p data-role="title">Charge dissipation')
    stale = api.call('PUT', B + '/abstract', {'project': pid, 'abstract': dict(now['abstract'], html='<p>old</p>'),
                                              'base_mtime': got['mtime']})
    assert stale['conflict'] is True and stale['abstract']['html'] == now['abstract']['html']
    # pictures stay inside the project
    assert api.get(B + '/media' + q(project=pid, file='media/scan.png')) == PNG
    api.get(B + '/media' + q(project=pid, file='../project.json'), expect=403)
    api.get(B + '/media' + q(project=pid, file='project.json'), expect=404)
    api.get(B + '/project' + q(project='../LaTeX'), expect=403)
    api.get(B + '/project' + q(project='nope'), expect=404)
    raw(api, 'POST', B + '/media' + q(project=pid, name='virus.exe'), b'MZ', expect=400)
    # status, a copy, the archive, and a delete that destroys nothing
    assert api.call('PATCH', B + '/project', {'project': pid, 'status': 'submitted', 'notes': 'Abstract #42'})['status'] == 'submitted'
    assert api.call('PATCH', B + '/project', {'project': pid, 'status': 'whatever'})['status'] == 'submitted'
    copy = api.post(B + '/copy', {'project': pid, 'title': 'Second conference'})
    assert copy['id'] == 'Second conference' and copy['status'] == 'draft' and copy['abstract']['words'] == info['abstract']['words']
    with zipfile.ZipFile(io.BytesIO(api.get(B + '/zip' + q(project=pid)))) as z:
        assert {f'{pid}/abstract.json', f'{pid}/project.json', f'{pid}/media/scan.png'} <= set(z.namelist())
    api.call('DELETE', B + '/project' + q(project=copy['id']))
    assert [p['id'] for p in api.get(B)['projects']] == [pid]
    assert any(p.name.startswith('Second conference') for p in (Path(ov['root']) / '.trash').iterdir())


def test_the_abstract_is_exported_in_every_format(hub):
    _handle, api = hub
    pid, _got = project_with_abstract(api)
    out = {}
    for fmt in ('docx', 'odt', 'rtf', 'html', 'md', 'tex', 'txt'):
        r = api.post(B + '/export', {'project': pid, 'format': fmt})
        out[fmt] = (r['name'], base64.b64decode(r['data']), r['mime'])
    assert out['docx'][0] == 'ECOSS abstract - abstract.docx' and out['docx'][1][:2] == b'PK'
    assert out['odt'][1][:2] == b'PK' and out['rtf'][1].startswith(b'{\\rtf1') and b'\\pict\\pngblip' in out['rtf'][1]
    assert out['html'][1].startswith(b'<!doctype html>') and b'data:image/png;base64' in out['html'][1]
    assert out['txt'][1].decode().startswith('Charge dissipation of C60 on NaCl')
    for fmt, inner in (('md', 'abstract.md'), ('tex', 'main.tex')):        # with a figure: the file and media/ together
        name, data, mime = out[fmt]
        assert name.endswith(f'({fmt}).zip') and mime == 'application/zip'
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert {f'ECOSS abstract - abstract/{inner}', 'ECOSS abstract - abstract/media/scan.png'} <= set(z.namelist())
    with zipfile.ZipFile(io.BytesIO(out['docx'][1])) as z:
        assert z.read('word/media/image1.png') == PNG
    assert api.post(B + '/export', {'project': pid, 'format': 'docx'})['warnings'] == []
    assert api.get(B + '/project' + q(project=pid))['export_stem'] == 'ECOSS abstract - abstract'
    assert api.get(B + '/project' + q(project=pid))['abstract']['has_figures'] is True
    assert {e['format']: e['mime'] for e in api.get(B)['exports']}['pdf'] == 'application/pdf'
    # a picture that cannot be put in the file is said, never dropped in silence
    doc = api.get(B + '/abstract' + q(project=pid))['abstract']
    doc['html'] += ('<figure class="ab-fig" data-wrap="left"><img data-media="media/lost.png" alt=""></figure>'
                    '<p>and <span class="ab-math" data-latex="x^2">x</span></p>')
    api.call('PUT', B + '/abstract', {'project': pid, 'abstract': doc})
    warned = api.post(B + '/export', {'project': pid, 'format': 'docx'})['warnings']
    assert len(warned) == 2 and 'lost.png' in warned[0] and '1 formula written as LaTeX text' in warned[1]
    api.post(B + '/export', {'project': pid, 'format': 'exe'}, expect=400)
    from agent_hub.newspaper import render
    if render.renderer_name():
        pdf = api.post(B + '/export', {'project': pid, 'format': 'pdf'})
        assert base64.b64decode(pdf['data'])[:4] == b'%PDF' and pdf['pages'] == 1 and pdf['page_limit'] == 1
    else:                                                   # no renderer here: said in words (the page prints instead)
        answer = api.post(B + '/export', {'project': pid, 'format': 'pdf'}, expect=400)
        assert 'PDF renderer' in answer['error']


def test_documents_and_templates_are_imported(hub):
    _handle, api = hub
    pid, _got = project_with_abstract(api)
    docx = base64.b64decode(api.post(B + '/export', {'project': pid, 'format': 'docx'})['data'])
    # the same file as a template …
    made = raw(api, 'POST', B + '/import' + q(name='Conference template.docx', **{'as': 'template'}), docx)
    assert made == {'kind': 'abstract', 'template': 'Conference_template'}
    template = next(t for t in api.get(B)['templates']['abstract'] if t['name'] == 'Conference_template')
    assert template['label'] == 'Conference template' and 'Conference template.docx' in template['description']
    fresh = api.post(B, {'title': 'From the template', 'abstract': 'Conference_template'})
    html = api.get(B + '/abstract' + q(project=fresh['id']))['abstract']['html']
    assert 'Charge dissipation' in html and 'data-media="media/image1.png"' in html
    assert api.get(B + '/media' + q(project=fresh['id'], file='media/image1.png')) == PNG      # its picture came along
    # … and as a new project, named after its title
    imported = raw(api, 'POST', B + '/import' + q(name='old.docx'), docx)
    assert imported['kind'] == 'abstract' and imported['project']['id'] == 'Charge dissipation of C60 on NaCl'
    # Markdown, text and a web page
    md = raw(api, 'POST', B + '/import' + q(name='notes.md'), b'# Tip charging\n\nWe show **bold** results.\n\n- one\n- two\n')
    assert md['project']['id'] == 'Tip charging'
    assert api.get(B + '/abstract' + q(project='Tip charging'))['abstract']['html'] == (
        '<p data-role="title">Tip charging</p><p data-role="body">We show <b>bold</b> results.</p><ul><li>one</li><li>two</li></ul>')
    page = raw(api, 'POST', B + '/import' + q(name='page.html'),
               b'<html><head><title>x</title><script>alert(1)</script></head><body><h1>Web title</h1><p onclick="x()">Text</p></body></html>')
    html = api.get(B + '/abstract' + q(project=page['project']['id']))['abstract']['html']
    assert html == '<p data-role="title">Web title</p><p>Text</p>'
    # what cannot be read says what to do; an abstract is not put over another one
    answer = raw(api, 'POST', B + '/import' + q(name='old.doc'), b'\xd0\xcf\x11\xe0', expect=400)
    assert 'Save it as .docx' in answer['error']
    raw(api, 'POST', B + '/import' + q(name='again.md', project=pid), b'# x', expect=400)
    # templates made here: saved from a project, listed, deleted
    assert api.post(B + '/template', {'project': pid, 'kind': 'abstract', 'name': 'My conference'}) == {
        'kind': 'abstract', 'template': 'My_conference'}
    assert 'My_conference' in [t['name'] for t in api.get(B)['templates']['abstract']]
    api.call('DELETE', B + '/template' + q(kind='abstract', name='My_conference'))
    assert 'My_conference' not in [t['name'] for t in api.get(B)['templates']['abstract']]
    api.call('DELETE', B + '/template' + q(kind='abstract', name='../Presentations'), expect=404)
    # a poster template file
    theme = {'format': 'spm-slides-template-v1', 'name': 'Uni red', 'size': 'A0 landscape', 'theme': {'accent_color': '#C8102E'}}
    assert raw(api, 'POST', B + '/import' + q(name='uni.json'), json.dumps(theme).encode()) == {'kind': 'poster', 'template': 'Uni_red.json'}
    raw(api, 'POST', B + '/import' + q(name='bad.json'), b'{"format": "spm-slides-template-v1", "size": "A9"}', expect=400)


# ======================================================================= abstract → poster
def test_one_request_places_the_abstract_on_a_poster(hub):
    _handle, api = hub
    pid, _got = project_with_abstract(api)
    made = api.post(B + '/poster', {'project': pid, 'size': 'A0 portrait', 'template': 'Clean'})
    assert made['project']['poster']['size'] == 'A0 portrait' and Path(made['path']).name == 'poster.spmdeck'
    opened = api.get('/api/v1/docs/slides/deck' + q(path=made['path']))          # the presentation editor opens it
    deck = opened['deck']
    assert opened['poster'] is True and opened['paper'] == [841.0, 1189.0]
    assert deck['size'] == 'A0 portrait' and deck['width'] == 960 and abs(deck['height'] - 1357.24) < 0.1
    assert len(deck['slides']) == 1 and deck['theme']['slide_numbers'] is False
    items = {i['from_abstract']: i for i in deck['slides'][0]['items'] if i.get('from_abstract')}
    assert set(items) == {'title', 'authors', 'affiliations', 'text', 'figure:1', 'caption:1', 'references'}
    assert 'Charge dissipation of C<sub>60</sub> on NaCl' in items['title']['html'] and 'font-weight:600' in items['title']['html']
    assert '<u>M. Example</u>' in items['authors']['html'] and 'font-style:italic' in items['affiliations']['html']
    assert '<b>dissipated</b>' in items['text']['html'] and '\u2022 first' in items['text']['html']
    assert items['figure:1']['src'] == 'media/scan.png' and items['figure:1']['type'] == 'image'
    assert abs(items['figure:1']['w'] / items['figure:1']['h'] - 2) < 0.01                  # the picture's proportions
    for item in deck['slides'][0]['items']:                                             # everything is on the page
        assert item['x'] >= 0 and item['x'] + item['w'] <= 960.5 and item['y'] + item['h'] <= deck['height'] + 0.5
    assert api.get('/api/v1/docs/slides/media' + q(path=made['path'], file='media/scan.png')) == PNG    # one media folder
    assert api.get('/api/v1/docs/slides')['recent'] == []                 # a poster is not a recent presentation
    assert api.get('/api/v1/docs/slides')['poster_sizes']['A0 portrait'][0] == 960
    api.post(B + '/poster', {'project': pid}, expect=400)                  # one poster per project
    # the PDF of a poster has the size of its paper
    from PIL import Image
    drawn = io.BytesIO()
    Image.new('RGB', (841, 1189), 'white').save(drawn, 'PNG')              # what the page draws: the poster's shape
    page = 'data:image/png;base64,' + base64.b64encode(drawn.getvalue()).decode()
    pdf = api.post('/api/v1/docs/slides/pdf', {'path': made['path'], 'pages': [page]})
    from pypdf import PdfReader
    box = PdfReader(io.BytesIO(pdf)).pages[0].mediabox
    assert abs(float(box.width) - 841 * 72 / 25.4) < 2 and abs(float(box.height) - 1189 * 72 / 25.4) < 4
    # the user moves the title box; later the abstract changes: the poster follows and the box stays where it was
    deck['slides'][0]['items'][1]['x'] = 77.0
    api.call('PUT', '/api/v1/docs/slides/deck', {'path': made['path'], 'deck': deck, 'base_mtime': opened['mtime']})
    assert api.post(B + '/sync', {'project': pid}) == {'changed': 0, 'added': 0, 'path': made['path']}
    doc = api.get(B + '/abstract' + q(project=pid))['abstract']
    doc['html'] = doc['html'].replace('Charge dissipation', 'Energy dissipation') + (
        '<figure class="ab-fig" data-wrap="right"><img data-media="media/scan.png" alt=""></figure>')
    api.call('PUT', B + '/abstract', {'project': pid, 'abstract': doc})
    assert api.post(B + '/sync', {'project': pid}) == {'changed': 1, 'added': 1, 'path': made['path']}
    after = api.get('/api/v1/docs/slides/deck' + q(path=made['path']))['deck']['slides'][0]['items']
    title = next(i for i in after if i.get('from_abstract') == 'title')
    assert 'Energy dissipation' in title['html'] and title['x'] == 77.0 and any(i.get('from_abstract') == 'figure:2' for i in after)
    # a poster on its own, in landscape: three columns of sections to write
    solo = api.post(B, {'title': 'Poster only', 'poster': True, 'size': 'A0 landscape', 'template': 'Mono'})
    assert solo['abstract'] is None and solo['poster']['size'] == 'A0 landscape'
    deck = api.get('/api/v1/docs/slides/deck' + q(path=solo['poster']['path']))['deck']
    assert abs(deck['height'] - 679.02) < 0.1 and 'Poster only' in deck['slides'][0]['items'][1]['html']
    assert len({round(i['x']) for i in deck['slides'][0]['items'] if i.get('role') == 'body'}) == 3
    # templates: the poster saved as one, and used for another project
    assert api.post(B + '/template', {'project': pid, 'kind': 'poster', 'name': 'My poster'})['template'] == 'My_poster'
    other = api.post(B, {'title': 'Next year', 'abstract': 'Text_Only', 'poster': True, 'template': 'My_poster'})
    kept = api.get('/api/v1/docs/slides/deck' + q(path=other['poster']['path']))['deck']
    assert kept['size'] == 'A0 portrait' and any('Title of the abstract' in i.get('html', '') for i in kept['slides'][0]['items'])


def test_poster_sizes_and_templates():
    from agent_hub.documents import deck, settings, templates
    assert settings.POSTER_SIZES['A0 landscape'] == (960.0, 679.02) and settings.POSTER_SIZES['A1 portrait'][1] > 1350
    made = deck.validate({'format': deck.FORMAT, 'size': 'A1 portrait', 'slides': []})
    assert made['size'] == 'A1 portrait' and made['width'] == 960 and made['height'] == settings.POSTER_SIZES['A1 portrait'][1]
    assert deck.validate({'format': deck.FORMAT, 'size': 'A9', 'slides': []})['size'] == '16:9'
    bundled = ROOT / 'src' / 'agent_hub' / 'resources' / 'document_templates'
    for file in (bundled / 'poster_templates').glob('*.json'):
        assert templates.validate_slides(file)['size'] in settings.POSTER_SIZES, file
    from agent_hub.documents import poster, richdoc
    for file in (bundled / 'abstract_templates').glob('*.json'):
        data = poster.load_abstract_template(file)
        assert richdoc.sanitize(data['html']) == data['html'], file              # the editor saves them unchanged
        assert richdoc.parts(data['html'], data)['title'] is not None, file


def test_the_chat_of_a_project_works_in_its_folder(hub):
    handle, api = hub
    pid, _got = project_with_abstract(api)
    chat = api.post('/api/v1/docs/chat', {'kind': 'poster', 'path': pid})
    assert chat['created'] and api.post('/api/v1/docs/chat', {'kind': 'poster', 'path': pid}) == {'id': chat['id'], 'created': False}
    stored = api.get(f"/api/v1/chats/{chat['id']}")
    assert stored['title'] == 'Poster: ECOSS abstract' and stored['doc_project']['kind'] == 'poster'
    assert Path(stored['doc_project']['path']).name == pid
    text = handle.engine.documents.instructions(stored)
    assert 'abstract.json' in text and 'page limit' in text and 'README.md' in text
    assert 'Abstracts and posters for conferences' in handle.engine.documents.context_text()
    api.call('PUT', '/api/v1/docs/open/poster', {'path': stored['doc_project']['path'], 'file': 'abstract.json'})
    assert 'poster project' in handle.engine.documents.context_text()
    assert any(Path(p).name == 'Posters' for p in map(str, handle.engine.documents.roots()))


# ======================================================================= the page
def test_the_page_is_registered_after_presentations():
    app = (JS / 'app.js').read_text(encoding='utf8')
    assert "views.poster = new PosterView" in app and "'slides', 'poster'][+e.key - 1]" in app
    assert app.index("item('slides', 'Presentations'") < app.index("item('poster', 'Posters', 'poster', 'Ctrl+9')")
    assert "views.slides = new SlidesView(state, { menuButton });" in app          # Presentations keeps its own editor
    for name in ('poster.js', 'abstract.js'):
        text = (JS / name).read_text(encoding='utf8')
        assert '\u2028' not in text
        strings = re.findall(r"'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`", text)
        named = [s for s in strings if re.search(r'Microsoft|\bWord\b|Google|PowerPoint|LibreOffice|OpenOffice|Overleaf', s)]
        assert named == [], (name, named[:3])                # no other product is named on the page
    poster = (JS / 'poster.js').read_text(encoding='utf8')
    assert "choice('New abstract'" in poster and "choice('New poster'" in poster and "'Import a template…'" in poster
    editor = (JS / 'abstract.js').read_text(encoding='utf8')
    for tool in ("'Bold'", "'Italic'", "'Underline'", "'Strike through'", "'Subscript'", "'Superscript'", "'Text colour'",
                 "'Highlight'", "'Justify'", "'Line and paragraph spacing'", "'Bullets'", "'Numbering'", "'Figure'", "'Table'",
                 "'Formula'", "'Symbol'", "'Link'", "'Find and replace'", "'Page setup…'", "'Undo'", "'Redo'"):
        assert tool in editor, tool
    from agent_hub.ui.svg_icons import ICONS
    for name in ('poster', 'strike', 'subscript', 'superscript', 'align-justify', 'indent', 'outdent', 'line-spacing',
                 'clear-format', 'page-break', 'omega', 'print', 'wrap-left', 'wrap-right', 'wrap-none', 'template'):
        assert name in ICONS, name


def _default_browsers() -> str:
    if sys.platform == 'win32':
        return str(Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'ms-playwright')
    if sys.platform == 'darwin':
        return str(Path.home() / 'Library' / 'Caches' / 'ms-playwright')
    return str(Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'ms-playwright')


os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', _default_browsers())


def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('playwright is not installed (pip install playwright && playwright install chromium)')
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except Exception as exc:                                  # no Chromium downloaded on this machine
        pw.stop()
        pytest.skip(f'Chromium for Playwright is not available: {str(exc).splitlines()[0]}')
    return pw, browser


def _caret_at_end(page, selector):
    """Put the caret at the end of a paragraph (the End key does not do it on every system)."""
    page.evaluate("""(selector) => { const el = document.querySelector(selector); const r = document.createRange();
        r.selectNodeContents(el); r.collapse(false); document.querySelector('.ab-page').focus();
        const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""", selector)


def test_writing_an_abstract_in_the_browser_and_putting_it_on_a_poster(hub):
    handle, api = hub
    pw, browser = _browser()
    errors = []
    try:
        ctx = browser.new_context(viewport={'width': 1300, 'height': 900})
        ctx.add_init_script(f"localStorage.setItem('agent-hub-token', '{api.token}')")
        page = ctx.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(handle.url + '/#/poster')
        page.wait_for_selector('.poster-choices')
        assert page.inner_text('.nav-item.active') == 'Posters'
        # the two ways in, then a new abstract from the default template
        assert page.locator('.poster-choice strong').all_inner_texts() == ['New abstract', 'New poster']
        page.click('.poster-choice >> nth=0')
        page.wait_for_selector('.dialog')
        page.fill('.dialog input[type=text] >> nth=0', 'Browser test')
        page.click('.dialog .btn.primary')
        page.wait_for_selector('.ab-page [data-role=title]')
        assert page.evaluate('location.hash') == '#/poster/Browser%20test/abstract'
        sheet = page.eval_on_selector('.ab-sheet', 'e => e.getBoundingClientRect().width')
        assert abs(sheet - 210 * 96 / 25.4) < 2                                   # an A4 page at 100 %
        assert page.eval_on_selector('.ab-ribbon .ab-role', 'e => e.value') == 'title'
        # three clicks select the title only: typing over it leaves the authors alone
        page.click('.ab-page [data-role=title]', click_count=3)
        page.keyboard.type('Tip-induced charging')
        assert page.inner_text('.ab-page [data-role=title]') == 'Tip-induced charging'
        assert 'Presenting Author' in page.inner_text('.ab-page [data-role=authors] >> nth=0')
        # bold on a selection, through the tool row
        page.evaluate("""() => { const t = document.querySelector('.ab-page [data-role=body]').firstChild;
            const r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 5);
            const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
        page.click('.ab-ribbon [aria-label="Bold"]')
        assert 'font-weight: bold' in page.inner_html('.ab-page [data-role=body] >> nth=0')
        # a list is not left inside a paragraph, and Enter after a title gives normal text
        _caret_at_end(page, '.ab-page [data-role=references]')
        page.keyboard.press('Enter')
        page.keyboard.type('a point')
        page.click('.ab-ribbon [aria-label="Bullets"]')
        assert page.locator('.ab-page > ul > li').count() == 1 and page.locator('.ab-page p ul').count() == 0
        _caret_at_end(page, '.ab-page [data-role=title]')
        page.keyboard.press('Enter')
        page.wait_for_function("() => document.querySelector('.ab-ribbon .ab-role').value === 'body'")
        page.keyboard.press('Backspace')
        # the page limit: one page fits, a long text does not
        assert page.inner_text('.ab-status .ab-pages').startswith('1 page')
        page.evaluate("""() => { for (let i = 0; i < 40; i += 1) { const p = document.createElement('p'); p.dataset.role = 'body';
            p.textContent = 'A long paragraph that fills the page. '.repeat(6); document.querySelector('.ab-page').append(p); }
            document.querySelector('.ab-page').dispatchEvent(new InputEvent('input', { bubbles: true })); }""")
        page.wait_for_function("() => document.querySelector('.ab-status .ab-pages').classList.contains('over')")
        assert 'limit 1' in page.inner_text('.ab-status .ab-pages') and page.locator('.ab-over').count() == 1
        page.keyboard.press('Control+z')                                     # … and undo takes it back
        page.wait_for_function("() => !document.querySelector('.ab-status .ab-pages').classList.contains('over')")
        # saved by itself, cleaned by the engine
        page.wait_for_function("() => document.querySelector('.ab-saved').textContent === 'Saved'")
        saved = api.get(B + '/abstract' + q(project='Browser test'))['abstract']['html']
        assert saved.startswith('<p data-role="title">Tip-induced charging</p>') and 'contenteditable' not in saved
        assert '<ul><li>a point</li></ul>' in saved and 'blob:' not in saved
        # to the poster: the title is on it, and the arrow comes back to the project with both parts
        page.click('.topbar >> text=To poster')
        page.wait_for_selector('.dialog')
        page.click('.dialog .btn.primary')
        page.wait_for_selector('.slide-stage .slide-page')
        assert page.evaluate('location.hash') == '#/poster/Browser%20test/poster'
        assert 'Tip-induced charging' in page.inner_text('.slide-stage .slide-page')
        assert page.inner_text('.nav-item.active') == 'Posters' and 'A0 portrait' in page.inner_text('.topbar .sub')
        page.click('.back-btn')
        page.wait_for_selector('.poster-tiles')
        assert page.locator('.poster-tile').count() == 2 and page.locator('.poster-tile.empty-tile').count() == 0
        page.click('.back-btn')
        page.wait_for_selector('.poster-card')
        assert page.inner_text('.poster-card-title') == 'Browser test'
        assert [t.split('\n')[0] for t in page.locator('.poster-part').all_inner_texts()] == ['Abstract', 'Poster']
        assert errors == []
    finally:
        browser.close()
        pw.stop()
