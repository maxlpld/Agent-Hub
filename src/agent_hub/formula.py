"""Formulas as HTML (0.15), without any library: LaTeX between ``$…$``, ``$$…$$`` or ``\\(…\\)``, chemistry in
``\\ce{…}``, and plain chemical formulas such as CO2, H2O or Fe2O3 in a sentence.

Used for the Daily Paper (the page and the print PDF, which WeasyPrint makes: MathML is not an option there) and, in
its JavaScript twin ``web/src/js/formula.js``, for chat replies. Both give the same HTML for the same text
(``tests/formula_cases.json``). The output is escaped HTML with ``<sub>``, ``<sup>``, Unicode symbols and small
spans for fractions, roots and overlines (styles: ``.math``, ``.frac``, ``.sqrt``, ``.ov``)."""
from __future__ import annotations

import html
import re

ELEMENTS = set(('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr '
                'Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb '
                'Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf '
                'Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og').split())
DIATOMIC = {'H', 'N', 'O', 'F', 'Cl', 'Br', 'I'}          # H2, O2, O3, Cl2 … alone are formulas too

SYMBOLS = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ϵ', 'varepsilon': 'ε', 'zeta': 'ζ', 'eta': 'η',
    'theta': 'θ', 'vartheta': 'ϑ', 'iota': 'ι', 'kappa': 'κ', 'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ',
    'pi': 'π', 'varpi': 'ϖ', 'rho': 'ρ', 'varrho': 'ϱ', 'sigma': 'σ', 'varsigma': 'ς', 'tau': 'τ', 'upsilon': 'υ',
    'phi': 'ϕ', 'varphi': 'φ', 'chi': 'χ', 'psi': 'ψ', 'omega': 'ω', 'Gamma': 'Γ', 'Delta': 'Δ', 'Theta': 'Θ',
    'Lambda': 'Λ', 'Xi': 'Ξ', 'Pi': 'Π', 'Sigma': 'Σ', 'Upsilon': 'Υ', 'Phi': 'Φ', 'Psi': 'Ψ', 'Omega': 'Ω',
    'pm': '±', 'mp': '∓', 'times': '×', 'cdot': '·', 'div': '÷', 'ast': '∗', 'star': '⋆', 'circ': '∘', 'bullet': '•',
    'leq': '≤', 'le': '≤', 'geq': '≥', 'ge': '≥', 'neq': '≠', 'ne': '≠', 'approx': '≈', 'simeq': '≃', 'sim': '∼',
    'equiv': '≡', 'cong': '≅', 'propto': '∝', 'll': '≪', 'gg': '≫', 'infty': '∞', 'partial': '∂', 'nabla': '∇',
    'sum': '∑', 'prod': '∏', 'int': '∫', 'oint': '∮', 'iint': '∬', 'rightarrow': '→', 'to': '→', 'leftarrow': '←',
    'gets': '←', 'leftrightarrow': '↔', 'Rightarrow': '⇒', 'Leftarrow': '⇐', 'Leftrightarrow': '⇔',
    'rightleftharpoons': '⇌', 'uparrow': '↑', 'downarrow': '↓', 'mapsto': '↦', 'longrightarrow': '⟶',
    'in': '∈', 'notin': '∉', 'ni': '∋', 'subset': '⊂', 'supset': '⊃', 'subseteq': '⊆', 'supseteq': '⊇', 'cup': '∪',
    'cap': '∩', 'forall': '∀', 'exists': '∃', 'emptyset': '∅', 'varnothing': '∅', 'neg': '¬', 'wedge': '∧',
    'vee': '∨', 'oplus': '⊕', 'otimes': '⊗', 'parallel': '∥', 'perp': '⊥', 'angle': '∠', 'prime': '′',
    'dagger': '†', 'ddagger': '‡', 'ell': 'ℓ', 'hbar': 'ħ', 'Re': 'ℜ', 'Im': 'ℑ', 'aleph': 'ℵ', 'AA': 'Å',
    'degree': '°', 'langle': '⟨', 'rangle': '⟩', 'lfloor': '⌊', 'rfloor': '⌋', 'lceil': '⌈', 'rceil': '⌉',
    'ldots': '…', 'cdots': '⋯', 'dots': '…', 'vdots': '⋮', 'ddots': '⋱', 'quad': '\u2003', 'qquad': '\u2003\u2003',
    'lvert': '|', 'rvert': '|', 'vert': '|', 'mid': '|', 'Vert': '‖', 'backslash': '\\',
    'textdegree': '°', 'celsius': '°C', 'kelvin': 'K', 'metre': 'm', 'meter': 'm', 'gram': 'g', 'second': 's', 'mole': 'mol', 'litre': 'L', 'liter': 'L', 'nano': 'n', 'milli': 'm', 'kilo': 'k', 'pico': 'p', 'mega': 'M', 'giga': 'G', 'per': '/', 'squared': '²', 'cubed': '³', 'textmu': 'µ', 'micro': 'µ', 'percent': '%', 'S': '§', 'ohm': 'Ω', 'Omega_': 'Ω',
    'log': 'log', 'ln': 'ln', 'exp': 'exp', 'sin': 'sin', 'cos': 'cos', 'tan': 'tan', 'lim': 'lim', 'max': 'max',
    'min': 'min', 'det': 'det', 'arg': 'arg', 'sup': 'sup', 'inf': 'inf',
}
BLACKBOARD = {'R': 'ℝ', 'N': 'ℕ', 'Z': 'ℤ', 'Q': 'ℚ', 'C': 'ℂ', 'P': 'ℙ'}
TEXT = {'mathrm', 'text', 'textrm', 'textup', 'mathsf', 'textsf', 'mathtt', 'texttt', 'operatorname', 'rm', 'mbox',
        'textnormal', 'mathcal', 'mathscr', 'mathfrak', 'hbox', 'textsc'}
BOLD = {'mathbf', 'textbf', 'boldsymbol', 'bm', 'bf'}
ITALIC = {'mathit', 'textit', 'emph', 'it'}
ACCENT = {'hat': '\u0302', 'bar': '\u0304', 'vec': '\u20d7', 'tilde': '\u0303', 'dot': '\u0307', 'ddot': '\u0308',
          'widehat': '\u0302', 'widetilde': '\u0303'}
IGNORED = {'left', 'right', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'displaystyle',
           'textstyle', 'limits', 'nolimits', 'mathstrut', 'strut'}
REL = {'pm', 'mp', 'times', 'cdot', 'div', 'leq', 'le', 'geq', 'ge', 'neq', 'ne', 'approx', 'simeq', 'sim', 'equiv',
       'cong', 'propto', 'll', 'gg', 'rightarrow', 'to', 'leftarrow', 'gets', 'leftrightarrow', 'Rightarrow',
       'Leftarrow', 'Leftrightarrow', 'rightleftharpoons', 'mapsto', 'longrightarrow', 'in', 'notin', 'subset',
       'supset', 'subseteq', 'supseteq', 'cup', 'cap', 'wedge', 'vee', 'oplus', 'otimes', 'perp', 'mid'}
SPACES = {',': '\u2009', ';': '\u2005', ':': '\u2005', ' ': ' ', '!': '', '>': '\u2005'}

MATH = re.compile(r'\$\$(.+?)\$\$|\\\[(.+?)\\\]|\$([^$\s](?:[^$]*?[^$\s])?)\$(?![0-9])|\\\((.+?)\\\)|'
                  r'\\ce\{((?:[^{}]|\{[^{}]*\})*)\}', re.S)
# plain chemistry in a sentence: CO2, Fe2O3, SO4 … and ions such as Na+ or Fe3+
CHEM = re.compile(r'(?<![\w/.\-@#&$\\^])((?:[A-Z][a-z]?\d*){1,8})(\^?\d*[+\-−](?![\w+\-]))?(?![\w/@#&^])')


def esc(text) -> str:
    return html.escape(str(text), quote=False)


# ---------------------------------------------------------------- plain chemical formulas
def _chem_ok(token: str, charge: str) -> bool:
    groups = re.findall(r'([A-Z][a-z]?)(\d*)', token)
    if ''.join(a + b for a, b in groups) != token or not all(a in ELEMENTS for a, _ in groups):
        return False
    if any(b.startswith('0') or b == '1' or len(b) > 3 for _, b in groups):     # chemists never write a 1: H1N1
        return False
    digits = any(b for _, b in groups)
    if len(groups) == 1:
        sym, num = groups[0]
        if charge:                                   # an ion: Na+, Fe3+ (one-letter symbols need the number)
            return len(sym) == 2 or bool(num)
        return sym in DIATOMIC and num in ('2', '3')
    if not digits and not charge:
        return False
    run = 0
    for sym, num in groups:                          # COVID19 is not a formula: too many capitals in a row
        run = 0 if num or len(sym) == 2 else run + 1
        if run >= 3:
            return False
    return True


def chemistry(text: str) -> str:
    """Plain text with chemical formulas written with subscripts (escaped HTML)."""
    out, last = [], 0
    for m in CHEM.finditer(text):
        token, charge = m.group(1), m.group(2) or ''
        if not _chem_ok(token, charge):
            continue
        out.append(esc(text[last:m.start()]))
        sign = ('+' if charge[-1] == '+' else '−') if charge else ''
        size = charge.strip('^+-−')
        if len(re.findall(r'[A-Z]', token)) == 1 and charge and not size:
            sym, num = re.match(r'([A-Z][a-z]?)(\d*)', token).groups()
            out.append(f'{sym}<sup>{num}{sign}</sup>')
        else:
            body = re.sub(r'(\d+)', r'<sub>\1</sub>', token)
            out.append(body + (f'<sup>{size}{sign}</sup>' if charge else ''))
        last = m.end()
    out.append(esc(text[last:]))
    return ''.join(out)


def ce(src: str) -> str:
    """mhchem's \\ce{…}: subscripts after elements, charges, arrows (escaped HTML)."""
    s = str(src)
    for a, b in (('<=>', '⇌'), ('<->', '↔'), ('->', '→'), ('<-', '←')):
        s = s.replace(a, '\x00' + b + '\x00')
    parts = s.split('\x00')
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(f' {part} ')
            continue
        t = esc(part)
        t = re.sub(r'\^\{([^}]*)\}|\^([0-9]*[+\-])', lambda m: '<sup>' + (m.group(1) if m.group(1) is not None
                                                                         else m.group(2)).replace('-', '−') + '</sup>', t)
        t = re.sub(r'(?<=[A-Za-z)\]])(\d+)', r'<sub>\1</sub>', t)
        t = re.sub(r'(?<=[A-Za-z)\]>])([+\-])(?=\s|$)', lambda m: '<sup>' + m.group(1).replace('-', '−') + '</sup>', t)
        out.append(t)
    return re.sub(r'\s{2,}', ' ', ''.join(out)).strip()


# ---------------------------------------------------------------- LaTeX
class _Latex:
    def __init__(self, src: str):
        self.s = src
        self.i = 0

    def peek(self):
        return self.s[self.i] if self.i < len(self.s) else ''

    def group_raw(self) -> str:
        """The text of the next {…} (or the next character)."""
        while self.peek() == ' ':
            self.i += 1
        if self.peek() != '{':
            ch = self.peek()
            self.i += 1
            return ch
        depth, start = 0, self.i
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == '\\':
                self.i += 2
                continue
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return self.s[start + 1:self.i - 1]
            self.i += 1
        return self.s[start + 1:]

    def atom(self) -> str:
        """The next item as HTML: a group, a command or one character."""
        while self.peek() == ' ':
            self.i += 1
        c = self.peek()
        if c == '{':
            return render_latex(self.group_raw())
        if c == '\\':
            return self.command()
        self.i += 1
        return esc(c)

    def command(self) -> str:
        self.i += 1                                    # the backslash
        m = re.match(r'[A-Za-z]+', self.s[self.i:])
        if not m:
            ch = self.peek()
            self.i += 1
            if ch in SPACES:
                return SPACES[ch]
            return esc(ch)
        name = m.group(0)
        self.i += len(name)
        if self.peek() == ' ':                         # a space after a command name only ends the name
            self.i += 1
        if name in IGNORED:
            if name in ('left', 'right') and self.peek() == '.':
                self.i += 1
            return ''
        if name in ('frac', 'dfrac', 'tfrac', 'cfrac'):
            num, den = self.atom(), self.atom()
            return f'<span class="frac"><span class="num">{num}</span><span class="den">{den}</span></span>'
        if name == 'sqrt':
            index = ''
            if self.peek() == '[':
                end = self.s.find(']', self.i)
                index = render_latex(self.s[self.i + 1:end]) if end > 0 else ''
                self.i = end + 1 if end > 0 else self.i
            body = self.atom()
            return (f'<sup>{index}</sup>' if index else '') + f'√<span class="sqrt">{body}</span>'
        if name == 'ce':
            return ce(self.group_raw())
        if name in ('SI', 'qty', 'si', 'unit', 'num'):
            value = render_latex(self.group_raw()) if name in ('SI', 'qty', 'num') else ''
            units = render_latex(self.group_raw()) if name != 'num' else ''
            return value + ('\u2009' if value and units else '') + units.replace(' ', '')
        if name in TEXT:
            raw = self.group_raw()
            if name == 'mathbb':
                return ''.join(BLACKBOARD.get(ch, ch) for ch in raw)
            return render_latex(raw, text=name in ('text', 'mbox', 'textrm', 'textnormal', 'hbox', 'textup'))
        if name == 'mathbb':
            return ''.join(BLACKBOARD.get(ch, esc(ch)) for ch in self.group_raw())
        if name in BOLD:
            return f'<b>{self.atom()}</b>'
        if name in ITALIC:
            return f'<i>{self.atom()}</i>'
        if name in ('overline', 'bar') and self.peek() == '{' and len(self.s) > self.i + 2 and \
                self.s.find('}', self.i) - self.i > 2:
            return f'<span class="ov">{self.atom()}</span>'
        if name in ACCENT:
            body = self.atom()
            return body + ACCENT[name] if len(html.unescape(re.sub('<[^>]+>', '', body))) == 1 else \
                f'<span class="ov">{body}</span>'
        if name == 'overline':
            return f'<span class="ov">{self.atom()}</span>'
        if name == 'underline':
            return f'<u>{self.atom()}</u>'
        if name in SYMBOLS:
            return f' {esc(SYMBOLS[name])} ' if name in REL else esc(SYMBOLS[name])
        return esc(name)


def render_latex(src: str, text: bool = False) -> str:
    """LaTeX (math mode, or text mode inside \\text{…}) as escaped HTML."""
    p = _Latex(str(src))
    out = []
    while p.i < len(p.s):
        c = p.peek()
        if c in '^_' and not text:
            p.i += 1
            body = p.atom()
            if c == '^' and body in ('∘', '\\circ'):
                out.append('°')
                continue
            if c == '^' and body == '′':
                out.append('′')
                continue
            out.append(f'<sup>{body}</sup>' if c == '^' else f'<sub>{body}</sub>')
        elif c == '\\':
            out.append(p.command())
        elif c == '{':
            out.append(render_latex(p.group_raw(), text))
        elif c == '}':
            p.i += 1
        elif c == '~':
            p.i += 1
            out.append(' ')
        elif c in ' \t\n':
            p.i += 1
            if out and not out[-1].endswith(' '):
                out.append(' ')
        else:
            p.i += 1
            out.append('−' if c == '-' and not text else esc(c))
    return re.sub(' {2,}', ' ', ''.join(out)).strip()


def to_html(text, chem: bool = True) -> str:
    """Text with its formulas as HTML (escaped). ``chem``: plain formulas like CO2 too."""
    text = str(text or '')
    out, last = [], 0
    for m in MATH.finditer(text):
        plain = text[last:m.start()]
        out.append(chemistry(plain) if chem else esc(plain))
        block, bracket, inline, paren, chem_src = m.groups()
        if chem_src is not None:
            out.append(f'<span class="math">{ce(chem_src)}</span>')
        else:
            src = block if block is not None else bracket if bracket is not None else inline if inline is not None \
                else paren
            cls = 'math display' if (block is not None or bracket is not None) else 'math'
            out.append(f'<span class="{cls}">{render_latex(src)}</span>')
        last = m.end()
    tail = text[last:]
    out.append(chemistry(tail) if chem else esc(tail))
    return ''.join(out)


def has_math(text) -> bool:
    return bool(MATH.search(str(text or '')))


CSS = ('.math { white-space: nowrap; } .math.display { display: block; text-align: center; margin: .4em 0; } '
       '.frac { display: inline-block; vertical-align: middle; text-align: center; font-size: 90%; margin: 0 .1em; } '
       '.frac > .num { display: block; border-bottom: 1px solid currentColor; padding: 0 .15em; } '
       '.frac > .den { display: block; padding: 0 .15em; } .sqrt { border-top: 1px solid currentColor; '
       'padding-top: .05em; } .ov { border-top: 1px solid currentColor; } '
       'sub, sup { font-size: 75%; line-height: 0; position: relative; vertical-align: baseline; } '
       'sup { top: -.5em; } sub { bottom: -.25em; }')


# ---------------------------------------------------------------- markup from paper sources (JATS, HTML, MathML)
INLINE_TAGS = r'(?:jats:|mml:)?(?:i|b|u|em|strong|italic|bold|sc|span|a|font|small|underline|monospace|' \
              r'inline-formula|styled-content|named-content|ext-link|xref|roman|sans-serif|disp-formula|label)'
SCRIPT_TAG = re.compile(r'<((?:jats:)?(?:sub|sup|inf))\b[^>]*>(.*?)</\1\s*>', re.S | re.I)
MATHML = re.compile(r'<((?:mml:)?math)\b([^>]*)>(.*?)</\1\s*>', re.S | re.I)
TEX = re.compile(r'<((?:jats:)?tex-math)\b[^>]*>(.*?)</\1\s*>', re.S | re.I)


def _tex_body(tex: str) -> str:
    tex = html.unescape(re.sub(r'<!\[CDATA\[(.*?)\]\]>', r'\1', tex, flags=re.S))
    m = re.search(r'\\begin\{document\}(.*?)\\end\{document\}', tex, re.S)
    tex = (m.group(1) if m else tex).strip()
    m = re.fullmatch(r'\$\$?(.+?)\$\$?|\\\((.+?)\\\)|\\\[(.+?)\\\]', tex, re.S)
    if m:
        tex = next(g for g in m.groups() if g is not None)
    return ' '.join(tex.split())


def _mathml_tex(node) -> str:
    tag = node.tag.rsplit('}', 1)[-1].split(':')[-1]
    kids = list(node)
    sub = [_mathml_tex(k) for k in kids]
    text = (node.text or '').strip()

    def g(x):
        return x if len(x) == 1 else '{' + x + '}'
    if tag in ('mi', 'mn', 'mo', 'mtext', 'ms'):
        rev = {v: k for k, v in SYMBOLS.items() if len(v) == 1 and k.isalpha() and not k.startswith('var')}
        return ''.join('\\' + rev[c] + ' ' if c in rev and tag != 'mtext' else c for c in text)
    if tag == 'msub' and len(sub) >= 2:
        return g(sub[0]) + '_' + g(sub[1])
    if tag == 'msup' and len(sub) >= 2:
        return g(sub[0]) + '^' + g(sub[1])
    if tag == 'msubsup' and len(sub) >= 3:
        return g(sub[0]) + '_' + g(sub[1]) + '^' + g(sub[2])
    if tag == 'mfrac' and len(sub) >= 2:
        return '\\frac{' + sub[0] + '}{' + sub[1] + '}'
    if tag == 'msqrt':
        return '\\sqrt{' + ''.join(sub) + '}'
    if tag == 'mroot' and len(sub) >= 2:
        return '\\sqrt[' + sub[1] + ']{' + sub[0] + '}'
    if tag in ('mover', 'munder', 'munderover') and sub:
        return sub[0] + ('^' + g(sub[-1]) if len(sub) > 1 else '')
    if tag == 'annotation':
        return ''
    if tag == 'semantics' and sub:
        return sub[0]
    return text + ''.join(sub)


def _mathml(attrs: str, body: str, whole: str) -> str:
    m = re.search(r'alttext\s*=\s*"([^"]*)"', attrs)
    if m and m.group(1).strip():
        return '$' + _tex_body(m.group(1)) + '$'
    tex = re.search(r'<(?:mml:)?annotation\b[^>]*encoding="application/x-tex"[^>]*>(.*?)</', body, re.S)
    if tex:
        return '$' + _tex_body(tex.group(1)) + '$'
    try:
        import xml.etree.ElementTree as ET
        clean = re.sub(r'<(/?)[\w-]+:', r'<\1', whole)
        clean = re.sub(r'\s(?:xmlns(?::\w+)?|[\w-]+:[\w-]+)="[^"]*"', '', clean)
        return '$' + _mathml_tex(ET.fromstring(clean)).strip() + '$'
    except Exception:
        return re.sub(r'<[^>]+>', '', body)


def from_markup(text) -> str:
    """Abstract or title markup as plain text that keeps its formulas as LaTeX: CO<sub>2</sub> → CO$_{2}$,
    MathML and tex-math → $…$. Other inline tags vanish without a space (so words stay whole), block tags
    become a space."""
    text = str(text or '')
    text = TEX.sub(lambda m: '$' + _tex_body(m.group(2)) + '$', text)
    text = MATHML.sub(lambda m: _mathml(m.group(2), m.group(3), m.group(0)), text)

    def script(m):
        inner = re.sub(r'<[^>]+>', '', m.group(2)).strip()
        inner = html.unescape(inner)
        if not inner:
            return ''
        mark = '^' if m.group(1).lower().endswith('sup') else '_'
        inner = inner.replace('$', '')
        return '$' + mark + '{' + re.sub(r'([{}\\])', r'\\\1', inner).replace('\\\\', '\\backslash ') + '}$'
    for _ in range(2):                                         # nested sub inside sup
        text = SCRIPT_TAG.sub(script, text)
    text = re.sub(r'</?' + INLINE_TAGS + r'\b[^>]*>', '', text, flags=re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    text = re.sub(r'\}\$\$([_^]\{)', r'}\1', text)             # CO$_{3}$$^{2-}$ → one formula
    return text


def js_tables() -> str:
    """The ``export const T = …;`` line of web/src/js/formula.js (the shared tables)."""
    import json
    tables = dict(ELEMENTS=sorted(ELEMENTS), DIATOMIC=sorted(DIATOMIC), SYMBOLS=SYMBOLS, BLACKBOARD=BLACKBOARD,
                  REL=sorted(REL), TEXT=sorted(TEXT), BOLD=sorted(BOLD), ITALIC=sorted(ITALIC), ACCENT=ACCENT, IGNORED=sorted(IGNORED),
                  SPACES=SPACES)
    return 'export const T = ' + json.dumps(tables, ensure_ascii=False, separators=(',', ':')) + ';'


if __name__ == '__main__':                     # python -m agent_hub.formula --js: refresh the tables in formula.js
    import sys
    from pathlib import Path
    if '--js' in sys.argv:
        target = Path(__file__).parent / 'web' / 'src' / 'js' / 'formula.js'
        lines = target.read_text(encoding='utf8').split('\n')
        lines = [js_tables() if ln.startswith('export const T = ') else ln for ln in lines]
        target.write_text('\n'.join(lines), encoding='utf8')
        print('tables written to', target)
