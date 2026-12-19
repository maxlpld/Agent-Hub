// 0.25: the sketch solver of the CAD page. Geometric constraints (coincident, horizontal, tangent …) and dimensions
// (length, radius, distance, angle — numbers or formulas with the model's variables) are kept by moving the
// sketch's points as little as possible: a damped Gauss–Newton (Levenberg–Marquardt) on all free values, with a weak
// pull towards where things were (or towards the pointer while you drag). Values written as formulas in the model
// are not moved: they act as fixed.
import { value } from './expr.js';

const RAD = Math.PI / 180;

// the numbers each entity type is made of, in order
const PARAMS = {
  point: ['at.0', 'at.1'],
  line: ['from.0', 'from.1', 'to.0', 'to.1'],
  circle: ['center.0', 'center.1', 'radius'],
  arc: ['center.0', 'center.1', 'radius', 'start', 'end'],
  rect: ['corner.0', 'corner.1', 'size.0', 'size.1'],
};

function getPath(o, path) {
  const [k, i] = path.split('.');
  return i === undefined ? o[k] : (o[k] || [])[+i];
}
function setPath(o, path, v) {
  const [k, i] = path.split('.');
  if (i === undefined) o[k] = v; else { o[k] = (o[k] || []).slice(); o[k][+i] = v; }
}

// which values of the raw (model) entities are formulas: they stay as they are
export function formulaLocks(sketch) {
  const locks = {};
  for (const e of sketch.entities || []) {
    const set = new Set();
    for (const p of PARAMS[e.type] || []) {
      const raw = getPath(e, p);
      if (typeof raw === 'string' && raw.trim() !== '' && !/^-?\d+(\.\d+)?$/.test(raw.trim())) set.add(p);
    }
    if (e.type === 'rect' && e.center) {
      for (const i of [0, 1]) {
        const raw = (e.center || [])[i];
        if (typeof raw === 'string' && !/^-?\d+(\.\d+)?$/.test(raw.trim())) set.add('corner.' + i);
      }
    }
    if (set.size) locks[e.id] = set;
  }
  return locks;
}

class System {
  constructor(entities, locks = {}) {
    this.entities = entities;
    this.byId = new Map(entities.map((e) => [e.id, e]));
    this.x = [];
    this.free = [];               // per parameter: may it move?
    this.slots = new Map();       // "id:param" → index
    for (const e of entities) {
      for (const p of PARAMS[e.type] || []) {
        this.slots.set(e.id + ':' + p, this.x.length);
        this.x.push(+getPath(e, p) || 0);
        this.free.push(!(locks[e.id] && locks[e.id].has(p)));
      }
    }
  }
  i(id, p) { const k = this.slots.get(id + ':' + p); if (k === undefined) throw new Error(`unknown ${id}.${p}`); return k; }
  type(id) { const e = this.byId.get(id); if (!e) throw new Error(`no entity ${id}`); return e.type; }

  // a point reference → (x) => [px, py]
  point(ref) {
    if (ref === 'origin') return () => [0, 0];
    if (Array.isArray(ref)) return () => [+ref[0], +ref[1]];
    const [id, part] = String(ref).split('.');
    const t = this.type(id);
    if (t === 'point') { const a = this.i(id, 'at.0'), b = this.i(id, 'at.1'); return (x) => [x[a], x[b]]; }
    if (t === 'line') {
      const k = part === 'to' ? 'to' : 'from';
      if (part === 'mid') { const a = this.i(id, 'from.0'), b = this.i(id, 'from.1'), c = this.i(id, 'to.0'), d = this.i(id, 'to.1'); return (x) => [(x[a] + x[c]) / 2, (x[b] + x[d]) / 2]; }
      const a = this.i(id, k + '.0'), b = this.i(id, k + '.1');
      return (x) => [x[a], x[b]];
    }
    if (t === 'circle' || t === 'arc') {
      const cx = this.i(id, 'center.0'), cy = this.i(id, 'center.1');
      if (t === 'arc' && (part === 'start' || part === 'end')) {
        const r = this.i(id, 'radius'), ang = this.i(id, part);
        return (x) => [x[cx] + x[r] * Math.cos(x[ang] * RAD), x[cy] + x[r] * Math.sin(x[ang] * RAD)];
      }
      return (x) => [x[cx], x[cy]];
    }
    if (t === 'rect') {
      const a = this.i(id, 'corner.0'), b = this.i(id, 'corner.1'), w = this.i(id, 'size.0'), hh = this.i(id, 'size.1');
      const at = { corner: [0, 0], c0: [0, 0], c1: [1, 0], c2: [1, 1], c3: [0, 1], center: [0.5, 0.5] }[part || 'corner'] || [0, 0];
      return (x) => [x[a] + at[0] * x[w], x[b] + at[1] * x[hh]];
    }
    throw new Error(`${ref} is not a point`);
  }

  // a line reference → (x) => [[ax, ay], [bx, by]]
  line(ref) {
    const [id, side] = String(ref).split('.');
    const t = this.type(id);
    if (t === 'line') { const a = this.point(id + '.from'), b = this.point(id + '.to'); return (x) => [a(x), b(x)]; }
    if (t === 'rect') {
      const ends = { bottom: ['c0', 'c1'], right: ['c1', 'c2'], top: ['c2', 'c3'], left: ['c3', 'c0'] }[side || 'bottom'];
      if (!ends) throw new Error(`${ref} is not a line`);
      const a = this.point(id + '.' + ends[0]), b = this.point(id + '.' + ends[1]);
      return (x) => [a(x), b(x)];
    }
    throw new Error(`${ref} is not a line`);
  }

  // a circle reference → (x) => [cx, cy, r]
  circle(ref) {
    const id = String(ref).split('.')[0];
    const t = this.type(id);
    if (t !== 'circle' && t !== 'arc') throw new Error(`${ref} is not a circle or an arc`);
    const cx = this.i(id, 'center.0'), cy = this.i(id, 'center.1'), r = this.i(id, 'radius');
    return (x) => [x[cx], x[cy], x[r]];
  }

  isLine(ref) { try { this.line(ref); return true; } catch { return false; } }
  isCircle(ref) { try { this.circle(ref); return true; } catch { return false; } }

  write() {
    const out = this.entities.map((e) => ({ ...e }));
    const byId = new Map(out.map((e) => [e.id, e]));
    for (const [key, k] of this.slots) {
      const [id, p] = key.split(':');
      setPath(byId.get(id), p, this.x[k]);
    }
    for (const e of out) {
      if (e.type === 'arc') { e.start = ((e.start % 360) + 360) % 360; e.end = ((e.end % 360) + 360) % 360; if (e.radius < 0) e.radius = -e.radius; }
      if (e.type === 'circle' && e.radius < 0) e.radius = -e.radius;
    }
    return out;
  }
}

const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
const len = (v) => Math.hypot(v[0], v[1]);
const crs = (a, b) => a[0] * b[1] - a[1] * b[0];
const dt = (a, b) => a[0] * b[0] + a[1] * b[1];
const sgn = (v) => (v < 0 ? -1 : 1);

// a constraint → residual functions (each (x) => number, 0 when kept)
function residuals(sys, c, vars, x0) {
  const v = () => value(c.value, vars);
  const T = c.type;
  if (T === 'coincident' || T === 'concentric') {
    const p = T === 'concentric' ? ((x) => sys.circle(c.a)(x)) : sys.point(c.a);
    const q = T === 'concentric' ? ((x) => sys.circle(c.b)(x)) : sys.point(c.b);
    return [(x) => p(x)[0] - q(x)[0], (x) => p(x)[1] - q(x)[1]];
  }
  if (T === 'horizontal' || T === 'vertical') {
    const k = T === 'horizontal' ? 1 : 0;
    if (c.b !== undefined) { const p = sys.point(c.a), q = sys.point(c.b); return [(x) => p(x)[k] - q(x)[k]]; }
    const l = sys.line(c.a);
    return [(x) => { const [a, b] = l(x); return b[k] - a[k]; }];
  }
  if (T === 'parallel' || T === 'perpendicular') {
    const l1 = sys.line(c.a), l2 = sys.line(c.b);
    return [(x) => {
      const [a, b] = l1(x), [p, q] = l2(x);
      const d1 = sub(b, a), d2 = sub(q, p);
      const n = (len(d1) * len(d2)) || 1;
      return (T === 'parallel' ? crs(d1, d2) : dt(d1, d2)) / n;
    }];
  }
  if (T === 'equal') {
    if (sys.isCircle(c.a) && sys.isCircle(c.b)) { const p = sys.circle(c.a), q = sys.circle(c.b); return [(x) => p(x)[2] - q(x)[2]]; }
    const l1 = sys.line(c.a), l2 = sys.line(c.b);
    return [(x) => { const [a, b] = l1(x), [p, q] = l2(x); return len(sub(b, a)) - len(sub(q, p)); }];
  }
  if (T === 'tangent') {
    const lineFirst = sys.isLine(c.a);
    if (lineFirst || sys.isLine(c.b)) {
      const l = sys.line(lineFirst ? c.a : c.b), ci = sys.circle(lineFirst ? c.b : c.a);
      return [(x) => { const [a, b] = l(x); const [cx, cy, r] = ci(x); const d = sub(b, a); return Math.abs(crs(d, sub([cx, cy], a))) / (len(d) || 1) - Math.abs(r); }];
    }
    const p = sys.circle(c.a), q = sys.circle(c.b);
    const [ax, ay, ar] = p(x0), [bx, by, br] = q(x0);
    const d0 = Math.hypot(bx - ax, by - ay);
    const inner = Math.abs(d0 - Math.abs(ar - br)) < Math.abs(d0 - (ar + br));
    return [(x) => { const [a1, a2, r1] = p(x), [b1, b2, r2] = q(x); const d = Math.hypot(b1 - a1, b2 - a2); return inner ? d - Math.abs(r1 - r2) : d - (Math.abs(r1) + Math.abs(r2)); }];
  }
  if (T === 'onLine') {
    const p = sys.point(c.a), l = sys.line(c.b);
    return [(x) => { const [a, b] = l(x); const d = sub(b, a); return crs(d, sub(p(x), a)) / (len(d) || 1); }];
  }
  if (T === 'onCircle') {
    const p = sys.point(c.a), ci = sys.circle(c.b);
    return [(x) => { const [cx, cy, r] = ci(x); return len(sub(p(x), [cx, cy])) - Math.abs(r); }];
  }
  if (T === 'midpoint') {
    const p = sys.point(c.a), l = sys.line(c.b);
    return [(x) => { const [a, b] = l(x); return p(x)[0] - (a[0] + b[0]) / 2; }, (x) => { const [a, b] = l(x); return p(x)[1] - (a[1] + b[1]) / 2; }];
  }
  if (T === 'fix') {
    const p = sys.point(c.a);
    const at = c.at ? [value(c.at[0], vars), value(c.at[1], vars)] : p(x0);
    return [(x) => p(x)[0] - at[0], (x) => p(x)[1] - at[1]];
  }
  if (T === 'distance') {
    const target = v();
    if (c.b !== undefined && !String(c.b).includes('.') && sys.byId.has(c.b) && sys.type(c.b) === 'line') {
      const p = sys.point(c.a), l = sys.line(c.b);
      const f = (x) => { const [a, b] = l(x); const d = sub(b, a); return crs(d, sub(p(x), a)) / (len(d) || 1); };
      const s = sgn(f(x0));
      return [(x) => s * f(x) - target];
    }
    const p = sys.point(c.a), q = sys.point(c.b === undefined ? 'origin' : c.b);
    if (c.axis === 'x' || c.axis === 'y') {
      const k = c.axis === 'x' ? 0 : 1;
      const s = sgn(q(x0)[k] - p(x0)[k]);
      return [(x) => s * (q(x)[k] - p(x)[k]) - target];
    }
    return [(x) => len(sub(q(x), p(x))) - target];
  }
  if (T === 'length') {
    const target = v();
    const l = sys.line(c.a);
    return [(x) => { const [a, b] = l(x); return len(sub(b, a)) - target; }];
  }
  if (T === 'radius' || T === 'diameter') {
    const target = v() / (T === 'diameter' ? 2 : 1);
    const ci = sys.circle(c.a);
    return [(x) => Math.abs(ci(x)[2]) - target];
  }
  if (T === 'width' || T === 'height') {
    const target = v();
    const id = String(c.a).split('.')[0];
    const k = sys.i(id, T === 'width' ? 'size.0' : 'size.1');
    return [(x) => Math.abs(x[k]) - target];
  }
  if (T === 'angle') {
    const target = v() * RAD;
    const l1 = sys.line(c.a), l2 = sys.line(c.b);
    const ang = (x) => { const [a, b] = l1(x), [p, q] = l2(x); const d1 = sub(b, a), d2 = sub(q, p); return Math.atan2(crs(d1, d2), dt(d1, d2)); };
    const s = sgn(ang(x0));
    return [(x) => { let d = s * ang(x) - target; while (d > Math.PI) d -= 2 * Math.PI; while (d < -Math.PI) d += 2 * Math.PI; return d * 10; }];
  }
  if (T === 'symmetric') {
    const p = sys.point(c.a), q = sys.point(c.b), l = sys.line(c.about);
    return [
      (x) => { const [a, b] = l(x); const d = sub(b, a); const m = [(p(x)[0] + q(x)[0]) / 2, (p(x)[1] + q(x)[1]) / 2]; return crs(d, sub(m, a)) / (len(d) || 1); },
      (x) => { const [a, b] = l(x); const d = sub(b, a); return dt(d, sub(q(x), p(x))) / (len(d) || 1); }];
  }
  throw new Error(`unknown constraint ${T}`);
}

// solve linear system A x = b (n×n, dense), Gaussian elimination with partial pivoting
function linsolve(A, b) {
  const n = b.length;
  const M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-14) continue;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = c + 1; r < n; r++) {
      const f = M[r][c] / M[c][c];
      if (!f) continue;
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  const x = new Array(n).fill(0);
  for (let r = n - 1; r >= 0; r--) {
    if (Math.abs(M[r][r]) < 1e-14) { x[r] = 0; continue; }
    let s = M[r][n];
    for (let k = r + 1; k < n; k++) s -= M[r][k] * x[k];
    x[r] = s / M[r][r];
  }
  return x;
}

function rank(J, tol = 1e-7) {
  const M = J.map((r) => r.slice());
  const rows = M.length, cols = rows ? M[0].length : 0;
  let rk = 0;
  for (let c = 0; c < cols && rk < rows; c++) {
    let p = rk;
    for (let r = rk + 1; r < rows; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < tol) continue;
    [M[rk], M[p]] = [M[p], M[rk]];
    for (let r = rk + 1; r < rows; r++) { const f = M[r][c] / M[rk][c]; for (let k = c; k < cols; k++) M[r][k] -= f * M[rk][k]; }
    rk++;
  }
  return rk;
}

// Solve. entities: evaluated (numbers). constraints: as in the model. vars: the model's variables.
// opts: {locks (formulaLocks), drag: {ref, to: [x, y]}, iterations}
// → {entities, ok, error (largest residual), free (degrees of freedom left), failing: [constraint index], messages}
export function solve(entities, constraints, vars = {}, opts = {}) {
  const sys = new System(entities, opts.locks || {});
  const x0 = sys.x.slice();
  const funcs = [];
  const owner = [];
  const messages = [];
  (constraints || []).forEach((c, ci) => {
    if (!c || c.suppressed) return;
    try { for (const f of residuals(sys, c, vars, x0)) { funcs.push(f); owner.push(ci); } }
    catch (e) { messages.push({ index: ci, message: e.message }); }
  });
  const idx = [];
  for (let k = 0; k < sys.x.length; k++) if (sys.free[k]) idx.push(k);
  // where values are pulled to: where they were, the dragged point to the pointer
  const target = x0.slice();
  const weight = new Array(sys.x.length).fill(1e-3);
  if (opts.drag) {
    try {
      const [id, part] = String(opts.drag.ref).split('.');
      const t = sys.type(id);
      const keys = t === 'point' ? ['at'] : t === 'line' ? [part === 'to' ? 'to' : 'from'] : (t === 'circle' || t === 'arc') && (!part || part === 'center') ? ['center'] : t === 'rect' ? ['corner'] : [];
      for (const k of keys) {
        const a = sys.i(id, k + '.0'), b = sys.i(id, k + '.1');
        target[a] = opts.drag.to[0]; target[b] = opts.drag.to[1]; weight[a] = weight[b] = 0.1;
      }
      if ((t === 'circle' || t === 'arc') && part === 'radius') {
        const r = sys.i(id, 'radius'), cx = sys.i(id, 'center.0'), cy = sys.i(id, 'center.1');
        target[r] = Math.hypot(opts.drag.to[0] - x0[cx], opts.drag.to[1] - x0[cy]); weight[r] = 0.1;
      }
      if (t === 'arc' && (part === 'start' || part === 'end')) {
        const a = sys.i(id, part), cx = sys.i(id, 'center.0'), cy = sys.i(id, 'center.1');
        let ang = Math.atan2(opts.drag.to[1] - x0[cy], opts.drag.to[0] - x0[cx]) / RAD;
        while (ang - x0[a] > 180) ang -= 360;
        while (x0[a] - ang > 180) ang += 360;
        target[a] = ang; weight[a] = 0.1;
      }
      if (t === 'rect' && (part === 'c2' || part === 'size')) {
        const a = sys.i(id, 'corner.0'), b = sys.i(id, 'corner.1'), w = sys.i(id, 'size.0'), hh = sys.i(id, 'size.1');
        target[a] = x0[a]; target[b] = x0[b]; target[w] = opts.drag.to[0] - x0[a]; target[hh] = opts.drag.to[1] - x0[b];
        weight[w] = weight[hh] = 0.1;
      }
    } catch { /* nothing to drag */ }
  }
  const x = sys.x;
  const R = () => funcs.map((f) => f(x));
  let r = R();
  const iterations = opts.iterations || 60;
  // two passes: first towards the pointer (and where things were), then the constraints exactly, moving as little
  // as the damping allows
  for (const pass of [weight, weight.map(() => 1e-12)]) {
    if (!idx.length) break;
    let mu = 1e-3;
    const cost = (rr) => rr.reduce((s, v) => s + v * v, 0) + idx.reduce((s, k) => s + pass[k] * (x[k] - target[k]) ** 2, 0);
    for (let it = 0; it < iterations; it++) {
      const J = funcs.map(() => new Array(idx.length).fill(0));
      for (let j = 0; j < idx.length; j++) {
        const k = idx[j];
        const h = 1e-7 * Math.max(1, Math.abs(x[k]));
        const keep = x[k];
        x[k] = keep + h;
        for (let i = 0; i < funcs.length; i++) J[i][j] = (funcs[i](x) - r[i]) / h;
        x[k] = keep;
      }
      const n = idx.length;
      const A = Array.from({ length: n }, () => new Array(n).fill(0));
      const g = new Array(n).fill(0);
      for (let i = 0; i < funcs.length; i++) {
        const row = J[i];
        for (let a = 0; a < n; a++) {
          if (!row[a]) continue;
          g[a] += row[a] * r[i];
          for (let b = 0; b < n; b++) A[a][b] += row[a] * row[b];
        }
      }
      for (let a = 0; a < n; a++) { const k = idx[a]; A[a][a] += pass[k]; g[a] += pass[k] * (x[k] - target[k]); }
      const before = cost(r);
      let improved = false;
      for (let tries = 0; tries < 10; tries++) {
        const Ad = A.map((row, a) => row.map((v, b) => (a === b ? v + mu * (v + 1e-6) : v)));
        const dx = linsolve(Ad, g.map((v) => -v));
        const old = idx.map((k) => x[k]);
        idx.forEach((k, a) => { x[k] += dx[a]; });
        const rn = R();
        if (cost(rn) < before) { r = rn; mu = Math.max(1e-12, mu / 5); improved = true; break; }
        idx.forEach((k, a) => { x[k] = old[a]; });
        mu *= 6;
      }
      const err = r.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
      if (!improved || (pass !== weight && err < 1e-10)) break;
    }
  }
  const err = r.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
  const failing = [...new Set(r.map((v, i) => (Math.abs(v) > 1e-5 ? owner[i] : -1)).filter((i) => i >= 0))];
  // degrees of freedom left: free values minus independent constraint equations
  let free = idx.length;
  if (funcs.length && idx.length) {
    const J = funcs.map(() => new Array(idx.length).fill(0));
    for (let j = 0; j < idx.length; j++) {
      const k = idx[j];
      const h = 1e-6 * Math.max(1, Math.abs(x[k]));
      const keep = x[k];
      x[k] = keep + h;
      for (let i = 0; i < funcs.length; i++) J[i][j] = (funcs[i](x) - r[i]) / h;
      x[k] = keep;
    }
    free = idx.length - rank(J);
  }
  return { entities: sys.write(), ok: err < 1e-5 && !messages.length, error: err, free, failing, messages };
}

// The numbers of solved entities written back into the model's entities: values that are formulas stay formulas.
export function writeBack(rawEntities, solved) {
  const byId = new Map(solved.map((e) => [e.id, e]));
  const round = (v) => Math.round(v * 1e6) / 1e6;
  return rawEntities.map((e) => {
    const s = byId.get(e.id);
    if (!s || !PARAMS[e.type]) return e;
    const out = JSON.parse(JSON.stringify(e));
    for (const p of PARAMS[e.type]) {
      if (e.type === 'rect' && e.center && p.startsWith('corner')) continue;
      const raw = getPath(e, p);
      if (typeof raw === 'string' && raw.trim() && !/^-?\d+(\.\d+)?$/.test(raw.trim())) continue;
      setPath(out, p, round(getPath(s, p)));
    }
    if (e.type === 'rect' && e.center) {
      for (const i of [0, 1]) {
        const raw = e.center[i];
        if (typeof raw === 'string' && raw.trim() && !/^-?\d+(\.\d+)?$/.test(raw.trim())) continue;
        out.center[i] = round(s.corner[i] + s.size[i] / 2);
      }
    }
    return out;
  });
}

export const CONSTRAINTS = {
  coincident: 'Coincident', horizontal: 'Horizontal', vertical: 'Vertical', parallel: 'Parallel', perpendicular: 'Perpendicular',
  equal: 'Equal', tangent: 'Tangent', concentric: 'Concentric', onLine: 'Point on line', onCircle: 'Point on circle',
  midpoint: 'Midpoint', fix: 'Fix', symmetric: 'Symmetric', distance: 'Distance', length: 'Length', radius: 'Radius',
  diameter: 'Diameter', angle: 'Angle', width: 'Width', height: 'Height',
};
export const DIMENSIONS = new Set(['distance', 'length', 'radius', 'diameter', 'angle', 'width', 'height']);
