// 0.25: expressions of the CAD page. Every number of a model can be a number or a short formula with the model's
// variables: "wall * 2 + 1", "len / 2", "3 mm", "sqrt(2) * r", "atan2(h, w)". Units: mm (default), cm, m, in, and
// deg for angles (plain numbers are degrees anyway). Trigonometry works in degrees. No code is ever run: the text
// is read by this small parser only.

const FUNCS = {
  sqrt: Math.sqrt, abs: Math.abs, min: Math.min, max: Math.max, round: Math.round, floor: Math.floor, ceil: Math.ceil,
  sin: (d) => Math.sin(d * Math.PI / 180), cos: (d) => Math.cos(d * Math.PI / 180), tan: (d) => Math.tan(d * Math.PI / 180),
  asin: (x) => Math.asin(x) * 180 / Math.PI, acos: (x) => Math.acos(x) * 180 / Math.PI, atan: (x) => Math.atan(x) * 180 / Math.PI,
  atan2: (y, x) => Math.atan2(y, x) * 180 / Math.PI, hypot: Math.hypot, pow: Math.pow,
};
const CONSTS = { pi: Math.PI, PI: Math.PI };
const UNITS = { mm: 1, cm: 10, m: 1000, in: 25.4, inch: 25.4, deg: 1, '°': 1 };

export class ExprError extends Error {}

function tokens(text) {
  const out = [];
  const re = /\s*(?:(\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(°)|(\*\*|[-+*/^(),%]))/y;
  let i = 0;
  const s = String(text);
  while (i < s.length) {
    re.lastIndex = i;
    const m = re.exec(s);
    if (!m) {
      if (/^\s*$/.test(s.slice(i))) break;
      throw new ExprError(`cannot read "${s.slice(i).trim().slice(0, 12)}"`);
    }
    i = re.lastIndex;
    if (m[1] !== undefined) out.push({ t: 'num', v: parseFloat(m[1]) });
    else if (m[2] !== undefined) out.push({ t: 'name', v: m[2] });
    else if (m[3] !== undefined) out.push({ t: 'name', v: '°' });
    else out.push({ t: 'op', v: m[4] === '**' ? '^' : m[4] });
  }
  return out;
}

// value(expr, vars) → number. ``vars`` maps names to numbers (already evaluated).
export function value(expr, vars = {}) {
  if (typeof expr === 'number') {
    if (!Number.isFinite(expr)) throw new ExprError('not a number');
    return expr;
  }
  if (expr === null || expr === undefined || expr === '') throw new ExprError('empty value');
  const list = tokens(expr);
  let p = 0;
  const peek = () => list[p];
  const take = (v) => { const t = list[p]; if (!t || (v && t.v !== v)) throw new ExprError(v ? `"${v}" expected` : 'unfinished formula'); p++; return t; };
  const unit = (n) => {
    const t = peek();
    if (t && t.t === 'name' && UNITS[t.v] !== undefined && !(t.v in vars)) { p++; return n * UNITS[t.v]; }
    return n;
  };
  function primary() {
    const t = take();
    if (t.t === 'num') return unit(t.v);
    if (t.t === 'op' && t.v === '(') { const v = sum(); take(')'); return unit(v); }
    if (t.t === 'op' && (t.v === '-' || t.v === '+')) { const v = power(); return t.v === '-' ? -v : v; }
    if (t.t === 'name') {
      const nx = peek();
      if (nx && nx.t === 'op' && nx.v === '(') {
        const f = FUNCS[t.v];
        if (!f) throw new ExprError(`unknown function ${t.v}`);
        p++;
        const args = [];
        if (!(peek() && peek().v === ')')) { args.push(sum()); while (peek() && peek().v === ',') { p++; args.push(sum()); } }
        take(')');
        return f(...args);
      }
      if (t.v in vars) return unit(+vars[t.v]);
      if (t.v in CONSTS) return CONSTS[t.v];
      throw new ExprError(`unknown variable ${t.v}`);
    }
    throw new ExprError(`unexpected "${t.v}"`);
  }
  function power() {
    const base = primary();
    if (peek() && peek().v === '^') { p++; return Math.pow(base, factorSigned()); }
    return base;
  }
  function factorSigned() {
    const t = peek();
    if (t && t.t === 'op' && (t.v === '-' || t.v === '+')) { p++; const v = factorSigned(); return t.v === '-' ? -v : v; }
    return power();
  }
  function product() {
    let v = factorSigned();
    for (;;) {
      const t = peek();
      if (!t || t.t !== 'op' || !['*', '/', '%'].includes(t.v)) return v;
      p++;
      const r = factorSigned();
      v = t.v === '*' ? v * r : t.v === '/' ? v / r : v % r;
    }
  }
  function sum() {
    let v = product();
    for (;;) {
      const t = peek();
      if (!t || t.t !== 'op' || !['+', '-'].includes(t.v)) return v;
      p++;
      const r = product();
      v = t.v === '+' ? v + r : v - r;
    }
  }
  const v = sum();
  if (p < list.length) throw new ExprError(`unexpected "${list[p].v}"`);
  if (!Number.isFinite(v)) throw new ExprError('the result is not a number');
  return v;
}

// The names a formula uses (to order variables and to say which are missing).
export function names(expr) {
  if (typeof expr !== 'string') return [];
  try { return tokens(expr).filter((t, i, all) => t.t === 'name' && !(all[i + 1] && all[i + 1].v === '(') && !(t.v in CONSTS) && UNITS[t.v] === undefined).map((t) => t.v); }
  catch { return []; }
}

// The model's variables, in an order where each one is computed after those it uses:
// [{name, value}] → {values: {name: number}, errors: {name: message}}
export function variables(list) {
  const values = {};
  const errors = {};
  const pending = (list || []).filter((v) => v && v.name);
  for (let round = 0; round <= pending.length; round++) {
    let progress = false;
    for (const v of pending) {
      if (v.name in values || v.name in errors) continue;
      const needs = names(v.value).filter((n) => n !== v.name);
      if (needs.some((n) => !(n in values) && pending.some((o) => o.name === n) && !(n in errors))) continue;
      try { values[v.name] = value(v.value, values); } catch (e) { errors[v.name] = e.message; }
      progress = true;
    }
    if (!progress) break;
  }
  for (const v of pending) if (!(v.name in values) && !(v.name in errors)) errors[v.name] = 'uses itself (directly or through other variables)';
  return { values, errors };
}

// A value for display: 12, 12.5, 0.125 (no float noise)
export function fmt(n, digits = 4) {
  if (typeof n !== 'number' || !Number.isFinite(n)) return String(n);
  const r = Math.round(n * 10 ** digits) / 10 ** digits;
  return String(Object.is(r, -0) ? 0 : r);
}
