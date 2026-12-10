"""0.15: formulas in the Daily Paper and in chats. The Python renderer (print PDF, Daily Paper page) and its JavaScript
twin (web interface) must give the same HTML; sources must keep sub/superscripts, MathML and TeX instead of turning
CO<sub>2</sub> into "CO 2"."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from agent_hub import formula
from agent_hub.newspaper.sources import clean_text

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'js' / 'formula.js'
CASES = json.loads((Path(__file__).parent / 'formula_cases.json').read_text(encoding='utf8'))


def test_chemistry_in_prose():
    assert formula.to_html('CO2 and H2O') == 'CO<sub>2</sub> and H<sub>2</sub>O'
    assert formula.to_html('Fe2O3') == 'Fe<sub>2</sub>O<sub>3</sub>'
    assert formula.to_html('SO4^2- and Na+') == 'SO<sub>4</sub><sup>2−</sup> and Na<sup>+</sup>'
    for word in ('COVID19', 'DNA', 'USA', 'H100', 'B12', 'C60', 'I', 'OK', 'CO'):
        assert formula.to_html(word) == word, word


def test_latex():
    assert formula.to_html('$E = mc^2$') == '<span class="math">E = mc<sup>2</sup></span>'
    assert '<span class="frac"><span class="num">a</span><span class="den">b</span></span>' in formula.to_html('$\\frac{a}{b}$')
    assert formula.to_html('$\\alpha \\leq \\beta$') == '<span class="math">α ≤ β</span>'
    assert formula.to_html('$25^\\circ$') == '<span class="math">25°</span>'
    assert 'display' in formula.to_html('$$x$$')
    assert formula.to_html('\\ce{2H2 + O2 -> 2H2O}') == \
        '<span class="math">2H<sub>2</sub> + O<sub>2</sub> → 2H<sub>2</sub>O</span>'
    assert formula.to_html('costs $5 and $10') == 'costs $5 and $10'          # money is not math


def test_output_is_escaped():
    out = formula.to_html('<script>alert(1)</script> $a<b$ \\ce{<img>}')
    assert '<script' not in out and '<img' not in out


def test_sources_keep_formulas():
    assert clean_text('Reduction of CO<jats:sub>2</jats:sub> to CH<sub>4</sub>') == 'Reduction of CO$_{2}$ to CH$_{4}$'
    assert clean_text('CO<sub>3</sub><sup>2-</sup> ions') == 'CO$_{3}^{2-}$ ions'
    assert clean_text('a <i>Cu</i>-based <b>wor</b>ld') == 'a Cu-based world'               # no space inside words
    mml = ('<mml:math xmlns:mml="http://www.w3.org/1998/Math/MathML"><mml:msup><mml:mi>x</mml:mi>'
           '<mml:mn>2</mml:mn></mml:msup></mml:math>')
    assert clean_text('We find ' + mml + ' grows') == 'We find $x^2$ grows'
    assert clean_text('<math alttext="\\alpha+1"><mi>α</mi></math>') == '$\\alpha+1$'
    assert clean_text('<inline-formula><tex-math>$\\Delta G$</tex-math></inline-formula>') == '$\\Delta G$'
    assert clean_text('Abstract: plain text') == 'plain text'
    shown = formula.to_html(clean_text('CO<sub>2</sub>'))
    assert '<sub>2</sub>' in shown and 'CO 2' not in shown


def test_print_html_shows_formulas():
    from agent_hub.newspaper import render
    art = {'id': 'x', 'title': 'Capture of CO2 by $\\alpha$-MOFs', 'abstract': 'H2O and \\ce{CH4}', 'text': {}}
    page = render.article_html(art, 'long', private=True)
    assert 'CO<sub>2</sub>' in page and 'α' in page and 'CH<sub>4</sub>' in page
    assert '.frac' in render.CSS


def test_js_tables_match():
    line = next(ln for ln in JS.read_text(encoding='utf8').split('\n') if ln.startswith('export const T = '))
    assert line == formula.js_tables(), 'run python -m agent_hub.formula --js'


@pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')
def test_python_and_javascript_agree(tmp_path):
    script = tmp_path / 'run.mjs'
    script.write_text(f"import {{ toHtml }} from {json.dumps(JS.as_uri())};\n"
                      f"const cases = {json.dumps(CASES)};\nconsole.log(JSON.stringify(cases.map((c) => toHtml(c))));\n",
                      encoding='utf8')
    out = json.loads(subprocess.run(['node', str(script)], capture_output=True, text=True, encoding='utf-8', check=True).stdout)
    for case, js in zip(CASES, out):
        assert js == formula.to_html(case), case
