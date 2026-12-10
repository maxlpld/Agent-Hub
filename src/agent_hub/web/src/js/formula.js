// Formulas as HTML (0.15), the twin of agent_hub/formula.py: same input, same HTML (tests/test_formula_015.py runs
// both). LaTeX between $…$, $$…$$, \(…\) or \[…\], chemistry in \ce{…}, and plain formulas such as CO2 in prose.
// The tables below are written by formula.py (python -m agent_hub.formula --js); do not edit them by hand.
export const T = {"ELEMENTS":["Ac","Ag","Al","Am","Ar","As","At","Au","B","Ba","Be","Bh","Bi","Bk","Br","C","Ca","Cd","Ce","Cf","Cl","Cm","Cn","Co","Cr","Cs","Cu","Db","Ds","Dy","Er","Es","Eu","F","Fe","Fl","Fm","Fr","Ga","Gd","Ge","H","He","Hf","Hg","Ho","Hs","I","In","Ir","K","Kr","La","Li","Lr","Lu","Lv","Mc","Md","Mg","Mn","Mo","Mt","N","Na","Nb","Nd","Ne","Nh","Ni","No","Np","O","Og","Os","P","Pa","Pb","Pd","Pm","Po","Pr","Pt","Pu","Ra","Rb","Re","Rf","Rg","Rh","Rn","Ru","S","Sb","Sc","Se","Sg","Si","Sm","Sn","Sr","Ta","Tb","Tc","Te","Th","Ti","Tl","Tm","Ts","U","V","W","Xe","Y","Yb","Zn","Zr"],"DIATOMIC":["Br","Cl","F","H","I","N","O"],"SYMBOLS":{"alpha":"α","beta":"β","gamma":"γ","delta":"δ","epsilon":"ϵ","varepsilon":"ε","zeta":"ζ","eta":"η","theta":"θ","vartheta":"ϑ","iota":"ι","kappa":"κ","lambda":"λ","mu":"μ","nu":"ν","xi":"ξ","pi":"π","varpi":"ϖ","rho":"ρ","varrho":"ϱ","sigma":"σ","varsigma":"ς","tau":"τ","upsilon":"υ","phi":"ϕ","varphi":"φ","chi":"χ","psi":"ψ","omega":"ω","Gamma":"Γ","Delta":"Δ","Theta":"Θ","Lambda":"Λ","Xi":"Ξ","Pi":"Π","Sigma":"Σ","Upsilon":"Υ","Phi":"Φ","Psi":"Ψ","Omega":"Ω","pm":"±","mp":"∓","times":"×","cdot":"·","div":"÷","ast":"∗","star":"⋆","circ":"∘","bullet":"•","leq":"≤","le":"≤","geq":"≥","ge":"≥","neq":"≠","ne":"≠","approx":"≈","simeq":"≃","sim":"∼","equiv":"≡","cong":"≅","propto":"∝","ll":"≪","gg":"≫","infty":"∞","partial":"∂","nabla":"∇","sum":"∑","prod":"∏","int":"∫","oint":"∮","iint":"∬","rightarrow":"→","to":"→","leftarrow":"←","gets":"←","leftrightarrow":"↔","Rightarrow":"⇒","Leftarrow":"⇐","Leftrightarrow":"⇔","rightleftharpoons":"⇌","uparrow":"↑","downarrow":"↓","mapsto":"↦","longrightarrow":"⟶","in":"∈","notin":"∉","ni":"∋","subset":"⊂","supset":"⊃","subseteq":"⊆","supseteq":"⊇","cup":"∪","cap":"∩","forall":"∀","exists":"∃","emptyset":"∅","varnothing":"∅","neg":"¬","wedge":"∧","vee":"∨","oplus":"⊕","otimes":"⊗","parallel":"∥","perp":"⊥","angle":"∠","prime":"′","dagger":"†","ddagger":"‡","ell":"ℓ","hbar":"ħ","Re":"ℜ","Im":"ℑ","aleph":"ℵ","AA":"Å","degree":"°","langle":"⟨","rangle":"⟩","lfloor":"⌊","rfloor":"⌋","lceil":"⌈","rceil":"⌉","ldots":"…","cdots":"⋯","dots":"…","vdots":"⋮","ddots":"⋱","quad":" ","qquad":"  ","lvert":"|","rvert":"|","vert":"|","mid":"|","Vert":"‖","backslash":"\\","textdegree":"°","celsius":"°C","kelvin":"K","metre":"m","meter":"m","gram":"g","second":"s","mole":"mol","litre":"L","liter":"L","nano":"n","milli":"m","kilo":"k","pico":"p","mega":"M","giga":"G","per":"/","squared":"²","cubed":"³","textmu":"µ","micro":"µ","percent":"%","S":"§","ohm":"Ω","Omega_":"Ω","log":"log","ln":"ln","exp":"exp","sin":"sin","cos":"cos","tan":"tan","lim":"lim","max":"max","min":"min","det":"det","arg":"arg","sup":"sup","inf":"inf"},"BLACKBOARD":{"R":"ℝ","N":"ℕ","Z":"ℤ","Q":"ℚ","C":"ℂ","P":"ℙ"},"REL":["Leftarrow","Leftrightarrow","Rightarrow","approx","cap","cdot","cong","cup","div","equiv","ge","geq","gets","gg","in","le","leftarrow","leftrightarrow","leq","ll","longrightarrow","mapsto","mid","mp","ne","neq","notin","oplus","otimes","perp","pm","propto","rightarrow","rightleftharpoons","sim","simeq","subset","subseteq","supset","supseteq","times","to","vee","wedge"],"TEXT":["hbox","mathcal","mathfrak","mathrm","mathscr","mathsf","mathtt","mbox","operatorname","rm","text","textnormal","textrm","textsc","textsf","texttt","textup"],"BOLD":["bf","bm","boldsymbol","mathbf","textbf"],"ITALIC":["emph","it","mathit","textit"],"ACCENT":{"hat":"̂","bar":"̄","vec":"⃗","tilde":"̃","dot":"̇","ddot":"̈","widehat":"̂","widetilde":"̃"},"IGNORED":["Big","Bigg","Bigl","Bigr","big","bigg","bigl","bigr","displaystyle","left","limits","mathstrut","nolimits","right","strut","textstyle"],"SPACES":{",":" ",";":" ",":":" "," ":" ","!":"",">":" "}};

const ELEMENTS = new Set(T.ELEMENTS);
const DIATOMIC = new Set(T.DIATOMIC);
const REL = new Set(T.REL), TEXT = new Set(T.TEXT), BOLD = new Set(T.BOLD), ITALIC = new Set(T.ITALIC), IGNORED = new Set(T.IGNORED);

export function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

const MATH = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\$([^$\s](?:[^$]*?[^$\s])?)\$(?![0-9])|\\\(([\s\S]+?)\\\)|\\ce\{((?:[^{}]|\{[^{}]*\})*)\}/g;
const W = '\\p{L}\\p{N}_';
const CHEM = new RegExp(`(?<![${W}/.\\-@#&$\\\\^])((?:[A-Z][a-z]?\\d*){1,8})(\\^?\\d*[+\\-−](?![${W}+\\-]))?(?![${W}/@#&^])`, 'gu');

function chemOk(token, charge) {
  const groups = [...token.matchAll(/([A-Z][a-z]?)(\d*)/g)].map((m) => [m[1], m[2]]);
  if (groups.map(([a, b]) => a + b).join('') !== token || !groups.every(([a]) => ELEMENTS.has(a))) return false;
  if (groups.some(([, b]) => b.startsWith('0') || b === '1' || b.length > 3)) return false;
  const digits = groups.some(([, b]) => b);
  if (groups.length === 1) {
    const [sym, num] = groups[0];
    if (charge) return sym.length === 2 || !!num;
    return DIATOMIC.has(sym) && (num === '2' || num === '3');
  }
  if (!digits && !charge) return false;
  let run = 0;
  for (const [sym, num] of groups) { run = num || sym.length === 2 ? 0 : run + 1; if (run >= 3) return false; }
  return true;
}

export function chemistry(text) {
  const out = []; let last = 0;
  for (const m of text.matchAll(CHEM)) {
    const token = m[1], charge = m[2] || '';
    if (!chemOk(token, charge)) continue;
    out.push(esc(text.slice(last, m.index)));
    const sign = charge ? (charge.endsWith('+') ? '+' : '−') : '';
    const size = charge.replace(/^[\^+\-−]+|[\^+\-−]+$/g, '');
    if ((token.match(/[A-Z]/g) || []).length === 1 && charge && !size) {
      const [, sym, num] = token.match(/([A-Z][a-z]?)(\d*)/);
      out.push(`${sym}<sup>${num}${sign}</sup>`);
    } else {
      out.push(token.replace(/(\d+)/g, '<sub>$1</sub>') + (charge ? `<sup>${size}${sign}</sup>` : ''));
    }
    last = m.index + m[0].length;
  }
  out.push(esc(text.slice(last)));
  return out.join('');
}

export function ce(src) {
  let s = String(src);
  for (const [a, b] of [['<=>', '⇌'], ['<->', '↔'], ['->', '→'], ['<-', '←']]) s = s.split(a).join('\x00' + b + '\x00');
  const out = s.split('\x00').map((part, i) => {
    if (i % 2) return ` ${part} `;
    let t = esc(part);
    t = t.replace(/\^\{([^}]*)\}|\^([0-9]*[+\-])/g, (m, a, b) => '<sup>' + (a !== undefined ? a : b).replace(/-/g, '−') + '</sup>');
    t = t.replace(/(?<=[A-Za-z)\]])(\d+)/g, '<sub>$1</sub>');
    t = t.replace(/(?<=[A-Za-z)\]>])([+\-])(?=\s|$)/g, (m, a) => '<sup>' + a.replace('-', '−') + '</sup>');
    return t;
  });
  return out.join('').replace(/\s{2,}/g, ' ').trim();
}

const plainLen = (h) => [...h.replace(/<[^>]+>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')].length;

class Latex {
  constructor(src) { this.s = src; this.i = 0; }
  peek() { return this.i < this.s.length ? this.s[this.i] : ''; }
  groupRaw() {
    while (this.peek() === ' ') this.i++;
    if (this.peek() !== '{') { const ch = this.peek(); this.i++; return ch; }
    let depth = 0; const start = this.i;
    while (this.i < this.s.length) {
      const c = this.s[this.i];
      if (c === '\\') { this.i += 2; continue; }
      if (c === '{') depth++;
      else if (c === '}') { depth--; if (depth === 0) { this.i++; return this.s.slice(start + 1, this.i - 1); } }
      this.i++;
    }
    return this.s.slice(start + 1);
  }
  atom() {
    while (this.peek() === ' ') this.i++;
    const c = this.peek();
    if (c === '{') return renderLatex(this.groupRaw());
    if (c === '\\') return this.command();
    this.i++;
    return esc(c);
  }
  command() {
    this.i++;
    const m = this.s.slice(this.i).match(/^[A-Za-z]+/);
    if (!m) {
      const ch = this.peek(); this.i++;
      if (ch in T.SPACES) return T.SPACES[ch];
      return esc(ch);
    }
    const name = m[0];
    this.i += name.length;
    if (this.peek() === ' ') this.i++;
    if (IGNORED.has(name)) { if ((name === 'left' || name === 'right') && this.peek() === '.') this.i++; return ''; }
    if (['frac', 'dfrac', 'tfrac', 'cfrac'].includes(name)) {
      const num = this.atom(), den = this.atom();
      return `<span class="frac"><span class="num">${num}</span><span class="den">${den}</span></span>`;
    }
    if (name === 'sqrt') {
      let index = '';
      if (this.peek() === '[') {
        const end = this.s.indexOf(']', this.i);
        index = end > 0 ? renderLatex(this.s.slice(this.i + 1, end)) : '';
        if (end > 0) this.i = end + 1;
      }
      const body = this.atom();
      return (index ? `<sup>${index}</sup>` : '') + `√<span class="sqrt">${body}</span>`;
    }
    if (name === 'ce') return ce(this.groupRaw());
    if (['SI', 'qty', 'si', 'unit', 'num'].includes(name)) {
      const value = ['SI', 'qty', 'num'].includes(name) ? renderLatex(this.groupRaw()) : '';
      const units = name !== 'num' ? renderLatex(this.groupRaw()) : '';
      return value + (value && units ? ' ' : '') + units.replace(/ /g, '');
    }
    if (TEXT.has(name)) {
      return renderLatex(this.groupRaw(), ['text', 'mbox', 'textrm', 'textnormal', 'hbox', 'textup'].includes(name));
    }
    if (name === 'mathbb') return [...this.groupRaw()].map((ch) => T.BLACKBOARD[ch] || esc(ch)).join('');
    if (BOLD.has(name)) return `<b>${this.atom()}</b>`;
    if (ITALIC.has(name)) return `<i>${this.atom()}</i>`;
    if ((name === 'overline' || name === 'bar') && this.peek() === '{' && this.s.length > this.i + 2
        && this.s.indexOf('}', this.i) - this.i > 2) return `<span class="ov">${this.atom()}</span>`;
    if (name in T.ACCENT) {
      const body = this.atom();
      return plainLen(body) === 1 ? body + T.ACCENT[name] : `<span class="ov">${body}</span>`;
    }
    if (name === 'overline') return `<span class="ov">${this.atom()}</span>`;
    if (name === 'underline') return `<u>${this.atom()}</u>`;
    if (Object.prototype.hasOwnProperty.call(T.SYMBOLS, name)) return REL.has(name) ? ` ${esc(T.SYMBOLS[name])} ` : esc(T.SYMBOLS[name]);
    return esc(name);
  }
}

export function renderLatex(src, text = false) {
  const p = new Latex(String(src));
  const out = [];
  while (p.i < p.s.length) {
    const c = p.peek();
    if ((c === '^' || c === '_') && !text) {
      p.i++;
      const body = p.atom();
      if (c === '^' && (body === '∘' || body === '\\circ')) { out.push('°'); continue; }
      if (c === '^' && body === '′') { out.push('′'); continue; }
      out.push(c === '^' ? `<sup>${body}</sup>` : `<sub>${body}</sub>`);
    } else if (c === '\\') out.push(p.command());
    else if (c === '{') out.push(renderLatex(p.groupRaw(), text));
    else if (c === '}') p.i++;
    else if (c === '~') { p.i++; out.push(' '); }
    else if (c === ' ' || c === '\t' || c === '\n') {
      p.i++;
      if (out.length && !out[out.length - 1].endsWith(' ')) out.push(' ');
    } else { p.i++; out.push(c === '-' && !text ? '−' : esc(c)); }
  }
  return out.join('').replace(/ {2,}/g, ' ').trim();
}

export function toHtml(text, chem = true) {
  text = String(text == null ? '' : text);
  const out = []; let last = 0;
  for (const m of text.matchAll(MATH)) {
    const plain = text.slice(last, m.index);
    out.push(chem ? chemistry(plain) : esc(plain));
    const [, block, bracket, inline, paren, chemSrc] = m;
    if (chemSrc !== undefined) out.push(`<span class="math">${ce(chemSrc)}</span>`);
    else {
      const src = [block, bracket, inline, paren].find((x) => x !== undefined);
      const cls = block !== undefined || bracket !== undefined ? 'math display' : 'math';
      out.push(`<span class="${cls}">${renderLatex(src)}</span>`);
    }
    last = m.index + m[0].length;
  }
  const tail = text.slice(last);
  out.push(chem ? chemistry(tail) : esc(tail));
  return out.join('');
}

export function hasMath(text) { MATH.lastIndex = 0; return new RegExp(MATH.source).test(String(text || '')); }
