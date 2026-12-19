// 0.25: the CAD model — a short recipe of features that every device (and Mona) reads and writes. The geometry is
// rebuilt from it on each device (cad/kernel.js), so a model is a small JSON file that syncs at once.
// The full format is explained to Mona in the README.md of the CAD folder (agent_hub/documents/cad.py): keep both
// in step.
import { value, variables } from './expr.js';

export const FORMAT = 'mona-cad';
export const VERSION = 1;

export function emptyModel(title = 'Part') {
  return { format: FORMAT, version: VERSION, title, units: 'mm', variables: [], features: [], rollback: null };
}

export function newId(model, prefix = 'f') {
  const used = new Set();
  for (const f of (model && model.features) || []) {
    used.add(f.id);
    for (const e of f.entities || []) used.add(e.id);
  }
  let n = 1;
  while (used.has(prefix + n)) n++;
  return prefix + n;
}

export function entityId(sketch, prefix) {
  const used = new Set((sketch.entities || []).map((e) => e.id));
  let n = 1;
  while (used.has(prefix + n)) n++;
  return prefix + n;
}

// ---------------------------------------------------------------- the features, for the interface
// type: [label, line icon, what it does]
export const FEATURES = {
  sketch: ['Sketch', 'pen', 'Lines, arcs, circles and rectangles on a plane or a flat face'],
  extrude: ['Extrude', 'extrude', 'Pull a sketch into a solid, or cut with it'],
  revolve: ['Revolve', 'revolve', 'Turn a sketch around an axis'],
  hole: ['Hole', 'hole', 'Drilled, threaded-size, counterbored or countersunk holes at sketch points'],
  fillet: ['Fillet', 'fillet', 'Round edges'],
  chamfer: ['Chamfer', 'chamfer', 'Bevel edges'],
  shell: ['Shell', 'shell', 'Hollow out a part, leaving walls'],
  box: ['Box', 'box', 'A block from its size'],
  cylinder: ['Cylinder', 'cylinder', 'A cylinder from its radius and height'],
  sphere: ['Sphere', 'sphere', 'A sphere from its radius'],
  linear_pattern: ['Linear pattern', 'pattern', 'Repeat features along a direction'],
  circular_pattern: ['Circular pattern', 'pattern-circle', 'Repeat features around an axis'],
  mirror: ['Mirror', 'mirror', 'Mirror features or a whole part'],
  transform: ['Move', 'move', 'Move or turn a part'],
  boolean: ['Combine', 'combine', 'Join, subtract or intersect parts'],
  loft: ['Loft', 'loft', 'A solid through sketches on several planes'],
  import: ['Imported part', 'import', 'A part from a STEP or STL file'],
};
export const featureLabel = (f) => (f && (f.name || (FEATURES[f.type] || [f.type])[0])) || '';

export const OPERATIONS = [['new', 'New part'], ['add', 'Add'], ['cut', 'Remove'], ['intersect', 'Intersect']];

// metric holes (ISO 273 clearance, tap drill for a thread)
export const HOLES = {
  'M1.6': { close: 1.7, clearance: 1.8, loose: 2.0, tap: 1.25, head: 3.2, cbore: 3.3, cdepth: 1.6 },
  M2: { close: 2.2, clearance: 2.4, loose: 2.6, tap: 1.6, head: 3.8, cbore: 4.4, cdepth: 2 },
  'M2.5': { close: 2.7, clearance: 2.9, loose: 3.1, tap: 2.05, head: 4.5, cbore: 5.4, cdepth: 2.5 },
  M3: { close: 3.2, clearance: 3.4, loose: 3.6, tap: 2.5, head: 5.5, cbore: 6.5, cdepth: 3 },
  M4: { close: 4.3, clearance: 4.5, loose: 4.8, tap: 3.3, head: 7, cbore: 8, cdepth: 4 },
  M5: { close: 5.3, clearance: 5.5, loose: 5.8, tap: 4.2, head: 8.5, cbore: 10, cdepth: 5 },
  M6: { close: 6.4, clearance: 6.6, loose: 7, tap: 5, head: 10, cbore: 11, cdepth: 6 },
  M8: { close: 8.4, clearance: 9, loose: 10, tap: 6.8, head: 13, cbore: 15, cdepth: 8 },
  M10: { close: 10.5, clearance: 11, loose: 12, tap: 8.5, head: 16, cbore: 18, cdepth: 10 },
  M12: { close: 13, clearance: 13.5, loose: 14.5, tap: 10.2, head: 18, cbore: 20, cdepth: 12 },
};

// ---------------------------------------------------------------- planes
const norm = (v) => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const vec = { norm, cross, dot };

// The three main planes. Z is up; the front view looks along +Y. Each sketch's x and y axes, and the side its
// offset moves to (the normal): XY = top (normal +Z), XZ = front (normal −Y, x = X, y = Z), YZ = right (normal +X,
// x = Y, y = Z).
export const PLANES = {
  XY: { origin: [0, 0, 0], xDir: [1, 0, 0], normal: [0, 0, 1], label: 'Top (XY)' },
  XZ: { origin: [0, 0, 0], xDir: [1, 0, 0], normal: [0, -1, 0], label: 'Front (XZ)' },
  YZ: { origin: [0, 0, 0], xDir: [0, 1, 0], normal: [1, 0, 0], label: 'Right (YZ)' },
};

export function axisVector(a) {
  if (Array.isArray(a)) return norm(a.map(Number));
  const s = String(a || 'Z').trim().toUpperCase();
  const sign = s.startsWith('-') ? -1 : 1;
  const k = s.replace(/^[-+]/, '');
  return { X: [sign, 0, 0], Y: [0, sign, 0], Z: [0, 0, sign] }[k] || [0, 0, 1];
}

// {origin, xDir, yDir, normal} of a frame given by origin, x direction and normal
export function frame(origin, xDir, normal) {
  const n = norm(normal);
  let x = xDir ? norm(xDir) : null;
  if (!x || Math.abs(dot(x, n)) > 0.999) x = Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
  const d = dot(x, n);
  x = norm([x[0] - d * n[0], x[1] - d * n[1], x[2] - d * n[2]]);
  return { origin: origin.slice(), xDir: x, yDir: cross(n, x), normal: n };
}

export const toWorld = (fr, p) => [
  fr.origin[0] + p[0] * fr.xDir[0] + p[1] * fr.yDir[0],
  fr.origin[1] + p[0] * fr.xDir[1] + p[1] * fr.yDir[1],
  fr.origin[2] + p[0] * fr.xDir[2] + p[1] * fr.yDir[2]];
export const toLocal = (fr, w) => {
  const d = [w[0] - fr.origin[0], w[1] - fr.origin[1], w[2] - fr.origin[2]];
  return [dot(d, fr.xDir), dot(d, fr.yDir)];
};

// ---------------------------------------------------------------- values
export function evalVars(model) { return variables(model.variables || []); }

export function num(expr, vars, fallback) {
  if ((expr === undefined || expr === null || expr === '') && fallback !== undefined) return fallback;
  return value(expr, vars);
}
const pt = (p, vars) => [num(p[0], vars), num(p[1], vars)];

// a sketch's entities with every value as a number
export function evalEntities(sketch, vars) {
  const out = [];
  for (const e of sketch.entities || []) {
    const c = { id: e.id, type: e.type, construction: !!e.construction };
    switch (e.type) {
      case 'point': c.at = pt(e.at || [0, 0], vars); break;
      case 'line': c.from = pt(e.from, vars); c.to = pt(e.to, vars); break;
      case 'circle': c.center = pt(e.center, vars); c.radius = num(e.radius, vars); break;
      case 'arc': c.center = pt(e.center, vars); c.radius = num(e.radius, vars); c.start = num(e.start, vars, 0); c.end = num(e.end, vars, 90); break;
      case 'rect': {
        const size = pt(e.size || [10, 10], vars);
        const corner = e.center ? (() => { const m = pt(e.center, vars); return [m[0] - size[0] / 2, m[1] - size[1] / 2]; })() : pt(e.corner || [0, 0], vars);
        c.corner = corner; c.size = size; c.radius = num(e.radius, vars, 0);
        if (e.center) c.centered = true;
        break;
      }
      case 'polygon': c.points = (e.points || []).map((p) => pt(p, vars)); break;
      case 'slot': c.from = pt(e.from, vars); c.to = pt(e.to, vars); c.width = num(e.width, vars); break;
      case 'regular': c.center = pt(e.center, vars); c.radius = num(e.radius, vars); c.sides = Math.max(3, Math.round(num(e.sides, vars, 6))); c.angle = num(e.angle, vars, 0); break;
      case 'spline': c.points = (e.points || []).map((p) => pt(p, vars)); c.closed = !!e.closed; break;
      default: continue;
    }
    out.push(c);
  }
  return out;
}

// ---------------------------------------------------------------- profiles: the closed regions of a sketch
const EPS = 1e-4;
const same = (a, b) => Math.abs(a[0] - b[0]) < EPS && Math.abs(a[1] - b[1]) < EPS;
const rad = (d) => d * Math.PI / 180;
const onCircle = (c, r, deg) => [c[0] + r * Math.cos(rad(deg)), c[1] + r * Math.sin(rad(deg))];

export function arcEnds(a) { return [onCircle(a.center, a.radius, a.start), onCircle(a.center, a.radius, a.end)]; }
export function arcSweep(a) { let s = (a.end - a.start) % 360; if (s <= 1e-9) s += 360; return s; }

// a curve: {t: 'line', a, b} | {t: 'arc', c, r, from, to, ccw, mid} | {t: 'circle', c, r} | {t: 'spline', pts}
function arcCurve(c, r, a0, a1, ccw) {
  let sweep = ccw ? a1 - a0 : a0 - a1;
  while (sweep <= 0) sweep += 360;
  const mid = a0 + (ccw ? 1 : -1) * sweep / 2;
  return { t: 'arc', c, r, a0, a1, ccw, from: onCircle(c, r, a0), to: onCircle(c, r, a1), mid: onCircle(c, r, mid) };
}

function rectLoop(e) {
  const [x, y] = e.corner;
  const [w, hgt] = e.size;
  const r = Math.min(Math.max(0, e.radius || 0), Math.abs(w) / 2 - 1e-6, Math.abs(hgt) / 2 - 1e-6);
  const x0 = Math.min(x, x + w), x1 = Math.max(x, x + w), y0 = Math.min(y, y + hgt), y1 = Math.max(y, y + hgt);
  if (r <= 1e-6) return polyLoop([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]);
  return [
    { t: 'line', a: [x0 + r, y0], b: [x1 - r, y0] }, arcCurve([x1 - r, y0 + r], r, 270, 360, true),
    { t: 'line', a: [x1, y0 + r], b: [x1, y1 - r] }, arcCurve([x1 - r, y1 - r], r, 0, 90, true),
    { t: 'line', a: [x1 - r, y1], b: [x0 + r, y1] }, arcCurve([x0 + r, y1 - r], r, 90, 180, true),
    { t: 'line', a: [x0, y1 - r], b: [x0, y0 + r] }, arcCurve([x0 + r, y0 + r], r, 180, 270, true)];
}
function polyLoop(points) {
  const out = [];
  for (let i = 0; i < points.length; i++) {
    const a = points[i], b = points[(i + 1) % points.length];
    if (!same(a, b)) out.push({ t: 'line', a, b });
  }
  return out;
}
function slotLoop(e) {
  const [a, b] = [e.from, e.to];
  const r = e.width / 2;
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI;
  const n = [Math.cos(rad(ang + 90)) * r, Math.sin(rad(ang + 90)) * r];
  return [
    { t: 'line', a: [a[0] - n[0], a[1] - n[1]], b: [b[0] - n[0], b[1] - n[1]] }, arcCurve(b, r, ang - 90, ang + 90, true),
    { t: 'line', a: [b[0] + n[0], b[1] + n[1]], b: [a[0] + n[0], a[1] + n[1]] }, arcCurve(a, r, ang + 90, ang + 270, true)];
}
function regularPoints(e) {
  const pts = [];
  for (let i = 0; i < e.sides; i++) pts.push(onCircle(e.center, e.radius, e.angle + 90 + 360 * i / e.sides));
  return pts;
}

const start = (c) => (c.t === 'line' ? c.a : c.t === 'arc' ? c.from : c.pts[0]);
const end = (c) => (c.t === 'line' ? c.b : c.t === 'arc' ? c.to : c.pts[c.pts.length - 1]);
function reverse(c) {
  if (c.t === 'line') return { t: 'line', a: c.b, b: c.a };
  if (c.t === 'arc') return { ...arcCurve(c.c, c.r, c.a1, c.a0, !c.ccw) };
  return { t: 'spline', pts: c.pts.slice().reverse() };
}

// The closed loops of a sketch (construction entities left out): [[curves]]
export function loops(entities) {
  const out = [];
  const open = [];
  for (const e of entities) {
    if (e.construction) continue;
    if (e.type === 'circle' && e.radius > 0) out.push([{ t: 'circle', c: e.center, r: e.radius }]);
    else if (e.type === 'rect' && e.size[0] && e.size[1]) out.push(rectLoop(e));
    else if (e.type === 'polygon' && e.points.length >= 3) out.push(polyLoop(e.points));
    else if (e.type === 'regular' && e.radius > 0) out.push(polyLoop(regularPoints(e)));
    else if (e.type === 'slot' && e.width > 0 && !same(e.from, e.to)) out.push(slotLoop(e));
    else if (e.type === 'spline' && e.closed && e.points.length >= 3) out.push([{ t: 'spline', pts: [...e.points, e.points[0]], closed: true }]);
    else if (e.type === 'line' && !same(e.from, e.to)) open.push({ t: 'line', a: e.from, b: e.to, id: e.id });
    else if (e.type === 'arc' && e.radius > 0) { const c = arcCurve(e.center, e.radius, e.start, e.end, true); c.id = e.id; open.push(c); }
    else if (e.type === 'spline' && e.points.length >= 2) open.push({ t: 'spline', pts: e.points, id: e.id });
  }
  // chains of lines, arcs and open splines that close
  const used = new Set();
  for (let i = 0; i < open.length; i++) {
    if (used.has(i)) continue;
    const chain = [open[i]];
    const taken = [i];
    let closed = false;
    for (let guard = 0; guard < open.length + 1; guard++) {
      const tail = end(chain[chain.length - 1]);
      if (chain.length > 1 && same(tail, start(chain[0]))) { closed = true; break; }
      if (chain.length === 1 && chain[0].t === 'arc' && same(chain[0].from, chain[0].to)) { closed = true; break; }
      let found = -1, flip = false;
      for (let j = 0; j < open.length; j++) {
        if (used.has(j) || taken.includes(j)) continue;
        if (same(start(open[j]), tail)) { found = j; break; }
        if (same(end(open[j]), tail)) { found = j; flip = true; break; }
      }
      if (found < 0) break;
      taken.push(found);
      chain.push(flip ? reverse(open[found]) : open[found]);
    }
    if (closed) { for (const t of taken) used.add(t); out.push(chain); }
  }
  return out;
}

// a loop as a polygon (for areas and "is inside")
export function polygonOf(loop, steps = 24) {
  const pts = [];
  for (const c of loop) {
    if (c.t === 'circle') { for (let i = 0; i < 48; i++) pts.push(onCircle(c.c, c.r, i * 7.5)); continue; }
    if (c.t === 'line') { pts.push(c.a); continue; }
    if (c.t === 'arc') {
      let sweep = c.ccw ? c.a1 - c.a0 : c.a0 - c.a1;
      while (sweep <= 0) sweep += 360;
      const n = Math.max(2, Math.ceil(sweep / 10));
      for (let i = 0; i < n; i++) pts.push(onCircle(c.c, c.r, c.a0 + (c.ccw ? 1 : -1) * sweep * i / n));
      continue;
    }
    for (let i = 0; i < c.pts.length - 1; i++) for (let k = 0; k < steps; k++) pts.push(catmull(c.pts, i, k / steps));
  }
  return pts;
}
function catmull(p, i, t) {
  const p0 = p[Math.max(0, i - 1)], p1 = p[i], p2 = p[i + 1], p3 = p[Math.min(p.length - 1, i + 2)];
  const f = (a, b, c, d) => 0.5 * ((2 * b) + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (-a + 3 * b - 3 * c + d) * t * t * t);
  return [f(p0[0], p1[0], p2[0], p3[0]), f(p0[1], p1[1], p2[1], p3[1])];
}
export function area(poly) {
  let a = 0;
  for (let i = 0; i < poly.length; i++) { const p = poly[i], q = poly[(i + 1) % poly.length]; a += p[0] * q[1] - q[0] * p[1]; }
  return a / 2;
}
export function inside(poly, p) {
  let r = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i], b = poly[j];
    if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) r = !r;
  }
  return r;
}

// Profiles: each outer loop with the loops directly inside it as holes, the largest first.
// → [{outer: loop, holes: [loop], area}]
export function profiles(entities) {
  const ls = loops(entities).map((l) => { const poly = polygonOf(l); return { loop: l, poly, area: Math.abs(area(poly)) }; })
    .filter((l) => l.area > 1e-9).sort((a, b) => b.area - a.area);
  for (let i = 0; i < ls.length; i++) {
    const probe = ls[i].poly[0];
    ls[i].parents = [];
    for (let j = 0; j < i; j++) if (inside(ls[j].poly, probe) || inside(ls[j].poly, centroid(ls[i].poly))) ls[i].parents.push(j);
  }
  const out = [];
  const index = new Map();
  for (let i = 0; i < ls.length; i++) {
    if (ls[i].parents.length % 2 === 0) { index.set(i, out.length); out.push({ outer: ls[i].loop, holes: [], area: ls[i].area, poly: ls[i].poly }); }
  }
  for (let i = 0; i < ls.length; i++) {
    if (ls[i].parents.length % 2 === 1) {
      const owner = ls[i].parents[ls[i].parents.length - 1];
      const p = out[index.get(owner)];
      if (p) { p.holes.push(ls[i].loop); p.area -= ls[i].area; }
    }
  }
  return out;
}
function centroid(poly) {
  let x = 0, y = 0;
  for (const p of poly) { x += p[0]; y += p[1]; }
  return [x / poly.length, y / poly.length];
}

// where holes go: the sketch's point entities (not construction), else the centres of its circles
export function holePoints(entities, ids) {
  const want = Array.isArray(ids) && ids.length ? new Set(ids) : null;
  const pts = entities.filter((e) => e.type === 'point' && (want ? want.has(e.id) : !e.construction)).map((e) => e.at);
  if (pts.length || want) {
    if (want) for (const e of entities) if (e.type === 'circle' && want.has(e.id)) pts.push(e.center);
    return pts;
  }
  return entities.filter((e) => e.type === 'circle').map((e) => e.center);
}

export function holeDiameter(f, vars) {
  if (f.size && HOLES[String(f.size).toUpperCase()]) {
    const s = HOLES[String(f.size).toUpperCase()];
    return s[f.fit || 'clearance'] || s.clearance;
  }
  return num(f.diameter, vars, 3.4);
}
