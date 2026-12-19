// 0.25: the geometry kernel of the CAD page: a model's features → solids (OpenCascade through replicad), meshes to
// show them, and exports (STEP, STL, OBJ). Runs in a worker (cad/worker.js); never touches the page.
// Every feature is built in order; a feature that fails is reported and the following ones go on without it.
// Results are kept per feature, so changing the last features does not rebuild the first ones.
import { evalVars, evalEntities, profiles, holePoints, holeDiameter, num, frame, PLANES, axisVector, toWorld, vec } from './model.js';
import { solve, formulaLocks } from './solver.js';

let R = null;                 // the replicad module
export function setKernel(replicad) { R = replicad; }

const keyOf = (o) => { const s = JSON.stringify(o); let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36) + ':' + s.length; };

class FeatureError extends Error {}

// ---------------------------------------------------------------- planes
function planeFrame(spec, offset, state, vars) {
  let fr;
  if (!spec || typeof spec === 'string') {
    const key = { top: 'XY', front: 'XZ', right: 'YZ', XY: 'XY', XZ: 'XZ', YZ: 'YZ', ZX: 'XZ', YX: 'XY', ZY: 'YZ' }[String(spec || 'XY').trim()] || String(spec || 'XY').toUpperCase();
    const p = PLANES[key];
    if (!p) throw new FeatureError(`unknown plane ${spec}`);
    fr = frame(p.origin, p.xDir, p.normal);
  } else if (spec.face) {
    const near = (spec.face.near || []).map((v) => num(v, vars));
    if (near.length !== 3) throw new FeatureError('a face plane needs "near": [x, y, z]');
    const body = state.bodies.get(spec.body || state.current);
    if (!body) throw new FeatureError('no part to sketch on');
    const face = nearestFace(body, near, (f) => f.geomType === 'PLANE');
    if (!face) throw new FeatureError('no flat face there');
    const n = face.normalAt(near);
    const normal = [n.x, n.y, n.z];
    const c = face.center;
    const d = vec.dot([near[0] - c.x, near[1] - c.y, near[2] - c.z], normal);
    const origin = spec.origin ? spec.origin.map((v) => num(v, vars)) : [near[0] - d * normal[0], near[1] - d * normal[1], near[2] - d * normal[2]];
    fr = frame(origin, spec.xDir ? spec.xDir.map(Number) : [1, 0, 0], normal);
    if (Math.abs(vec.dot(fr.xDir, [1, 0, 0])) < 1e-6 && !spec.xDir) fr = frame(origin, [0, 1, 0], normal);
  } else {
    const origin = (spec.origin || [0, 0, 0]).map((v) => num(v, vars));
    fr = frame(origin, spec.xDir ? spec.xDir.map(Number) : null, axisVector(spec.normal || 'Z'));
  }
  const off = num(offset, vars, 0);
  if (off) fr = { ...fr, origin: fr.origin.map((v, i) => v + off * fr.normal[i]) };
  return fr;
}
const rPlane = (fr) => new R.Plane(fr.origin, fr.xDir, fr.normal);

// ---------------------------------------------------------------- selections of edges and faces
const AXES = { X: 0, Y: 1, Z: 2 };
const TYPES = { line: 'LINE', circle: 'CIRCLE', ellipse: 'ELLIPSE', spline: 'BSPLINE_CURVE', bspline: 'BSPLINE_CURVE', bezier: 'BEZIER_CURVE',
  plane: 'PLANE', flat: 'PLANE', cylinder: 'CYLINDRE', cylindrical: 'CYLINDRE', cone: 'CONE', sphere: 'SPHERE', torus: 'TORUS' };

function samples(el, kind) {
  if (kind === 'edges') return [0, 0.25, 0.5, 0.75, 1].map((t) => { const p = el.pointAt(t); return [p.x, p.y, p.z]; });
  const b = el.boundingBox.bounds;
  const c = el.center;
  return [[c.x, c.y, c.z], b[0], b[1]];
}
function circleRadius(edge) {
  if (edge.geomType !== 'CIRCLE') return null;
  if (edge.isClosed) return edge.length / (2 * Math.PI);
  const [a, b, c] = [edge.pointAt(0), edge.pointAt(0.5), edge.pointAt(1)].map((p) => [p.x, p.y, p.z]);
  const ab = Math.hypot(...a.map((v, i) => v - b[i])), bc = Math.hypot(...b.map((v, i) => v - c[i])), ca = Math.hypot(...c.map((v, i) => v - a[i]));
  const s = (ab + bc + ca) / 2;
  const area = Math.sqrt(Math.max(1e-30, s * (s - ab) * (s - bc) * (s - ca)));
  return ab * bc * ca / (4 * area);
}
function distanceTo(el, point) {
  try { return R.measureDistanceBetween(el, R.makeVertex(point)); } catch { return Infinity; }
}
function nearestFace(body, point, accept = () => true) {
  let best = null, bestD = Infinity;
  for (const f of body.faces) {
    if (!accept(f)) continue;
    const d = distanceTo(f, point);
    if (d < bestD) { bestD = d; best = f; }
  }
  return bestD < 1 ? best : null;
}

function select(body, kind, sel, vars) {
  const all = kind === 'edges' ? body.edges : body.faces;
  if (sel === undefined || sel === null || sel === 'all' || (sel && sel.all === true && Object.keys(sel).length === 1)) return all;
  const box = body.boundingBox.bounds;
  const size = Math.hypot(box[1][0] - box[0][0], box[1][1] - box[0][1], box[1][2] - box[0][2]) || 1;
  const tol = 1e-4 * size + 1e-5;
  const test = (s, el) => {
    if (Array.isArray(s)) return s.some((x) => test(x, el));
    if (typeof s === 'string') return s === 'all';
    if (!s || typeof s !== 'object') return false;
    if (s.any && !s.any.some((x) => test(x, el))) return false;
    if (s.not && test(s.not, el)) return false;
    if (s.type) {
      const want = TYPES[String(s.type).toLowerCase()] || String(s.type).toUpperCase();
      if (el.geomType !== want) return false;
    }
    if (s.direction !== undefined) {
      const d = axisVector(s.direction);
      if (kind === 'edges') {
        if (el.geomType !== 'LINE') return false;
        const a = el.startPoint, b = el.endPoint;
        const e = vec.norm([b.x - a.x, b.y - a.y, b.z - a.z]);
        if (Math.abs(vec.dot(e, d)) < 0.9999) return false;
      } else {
        if (el.geomType !== 'PLANE') return false;
        const n = el.normalAt(); if (Math.abs(vec.dot([n.x, n.y, n.z], d)) < 0.9999) return false;
      }
    }
    if (s.facing !== undefined) {
      if (kind !== 'faces' || el.geomType !== 'PLANE') return false;
      const n = el.normalAt(); if (vec.dot([n.x, n.y, n.z], axisVector(s.facing)) < 0.9999) return false;
    }
    if (s.side !== undefined) {
      const t = String(s.side).toUpperCase();
      const k = AXES[t.replace(/^[-+]/, '')];
      const limit = t.startsWith('-') ? box[0][k] : box[1][k];
      if (!samples(el, kind).every((p) => Math.abs(p[k] - limit) <= tol * 10)) return false;
    }
    if (s.at && typeof s.at === 'object') {
      for (const [axis, v] of Object.entries(s.at)) {
        const k = AXES[axis.toUpperCase()];
        if (k === undefined) continue;
        const target = num(v, vars);
        if (!samples(el, kind).every((p) => Math.abs(p[k] - target) <= tol * 10)) return false;
      }
    }
    if (s.length !== undefined) {
      if (kind !== 'edges' || Math.abs(el.length - num(s.length, vars)) > 1e-3 * Math.max(1, num(s.length, vars))) return false;
    }
    if (s.radius !== undefined) {
      const want = num(s.radius, vars);
      const rs = kind === 'edges' ? [circleRadius(el)] : el.edges.map(circleRadius);
      if (!rs.some((r) => r !== null && Math.abs(r - want) <= 1e-3 * Math.max(1, want))) return false;
    }
    if (s.within) {
      const lo = (s.within.min || [-Infinity, -Infinity, -Infinity]).map((v) => num(v, vars));
      const hi = (s.within.max || [Infinity, Infinity, Infinity]).map((v) => num(v, vars));
      if (!samples(el, kind).every((p) => p.every((v, i) => v >= lo[i] - tol && v <= hi[i] + tol))) return false;
    }
    if (s.near !== undefined) {
      const p = s.near.map((v) => num(v, vars));
      if (distanceTo(el, p) > num(s.tolerance, vars, 0.5)) return false;
    }
    return true;
  };
  let list = all.filter((el) => test(sel, el));
  // "near" alone means that one element: the closest
  const nearOnly = (s) => s && typeof s === 'object' && !Array.isArray(s) && s.near !== undefined && s.nearest !== false;
  if (nearOnly(sel) && list.length > 1) {
    const p = sel.near.map((v) => num(v, vars));
    list = [list.reduce((a, b) => (distanceTo(a, p) <= distanceTo(b, p) ? a : b))];
  } else if (Array.isArray(sel) || (sel && sel.any)) {
    const parts = Array.isArray(sel) ? sel : sel.any;
    if (parts.every(nearOnly) && !(sel && !Array.isArray(sel) && Object.keys(sel).length > 1)) {
      const picked = [];
      for (const part of parts) {
        const p = part.near.map((v) => num(v, vars));
        const cand = all.filter((el) => distanceTo(el, p) <= num(part.tolerance, vars, 0.5));
        if (cand.length) {
          const best = cand.reduce((a, b) => (distanceTo(a, p) <= distanceTo(b, p) ? a : b));
          if (!picked.some((x) => x.isSame(best))) picked.push(best);
        }
      }
      list = picked;
    }
  }
  return list;
}

// ---------------------------------------------------------------- sketches → drawings
function loopDrawing(loop) {
  if (loop.length === 1 && loop[0].t === 'circle') return R.drawCircle(loop[0].r).translate(loop[0].c[0], loop[0].c[1]);
  const first = loop[0];
  const start = first.t === 'line' ? first.a : first.t === 'arc' ? first.from : first.pts[0];
  let pen = R.draw(start);
  loop.forEach((c, i) => {
    const last = i === loop.length - 1;
    if (c.t === 'line') { if (!last) pen = pen.lineTo(c.b); else if (Math.hypot(c.b[0] - start[0], c.b[1] - start[1]) > 1e-7) pen = pen.lineTo(c.b); }
    else if (c.t === 'arc') pen = pen.threePointsArcTo(last ? start : c.to, c.mid);
    else {
      const pts = c.pts.slice(1);
      pts.forEach((p, k) => { pen = pen.smoothSplineTo(last && k === pts.length - 1 ? start : p); });
    }
  });
  return pen.close();
}

function profileDrawing(p) {
  let d = loopDrawing(p.outer);
  for (const hole of p.holes) d = d.cut(loopDrawing(hole));
  return d;
}

function sketchInfo(state, f, vars) {
  const cached = state.sketches.get(f.id);
  if (cached) return cached;
  throw new FeatureError(`sketch ${f.id} is not built`);
}

function chosenProfiles(info, which) {
  if (which === undefined || which === null || which === 'all') return info.profiles;
  const list = (Array.isArray(which) ? which : [which]).map(Number).filter((i) => info.profiles[i]);
  if (!list.length) throw new FeatureError('none of the chosen regions exists in the sketch');
  return list.map((i) => info.profiles[i]);
}

function sketchesOf(info, which) {
  const plane = rPlane(info.frame);
  return chosenProfiles(info, which).map((p) => {
    const s = profileDrawing(p).sketchOnPlane(plane);
    return s;
  });
}

// ---------------------------------------------------------------- bodies
function nextName(state) { let n = state.bodies.size + 1; while (state.bodies.has('Part ' + n)) n++; return 'Part ' + n; }

function apply(state, f, tool, fallbackOp = null) {
  const op = f.operation || fallbackOp || (state.bodies.size ? 'add' : 'new');
  if (op === 'new') {
    const name = f.body && !state.bodies.has(f.body) ? f.body : (f.body && state.bodies.has(f.body) ? nextName(state) : nextName(state));
    state.bodies.set(name, tool);
    state.current = name;
    return { op, body: name };
  }
  const name = f.body || state.current;
  const body = name ? state.bodies.get(name) : null;
  if (!body) {
    if (op === 'add') { const n = f.body || nextName(state); state.bodies.set(n, tool); state.current = n; return { op: 'new', body: n }; }
    throw new FeatureError(f.body ? `there is no part "${f.body}"` : 'there is no part to work on yet');
  }
  let out;
  if (op === 'add') out = body.fuse(tool);
  else if (op === 'cut') out = body.cut(tool);
  else if (op === 'intersect') out = body.intersect(tool);
  else throw new FeatureError(`unknown operation ${op}`);
  state.bodies.set(name, out);
  state.current = name;
  return { op, body: name };
}

function fuseAll(list) {
  let t = list[0];
  for (let i = 1; i < list.length; i++) t = t.fuse(list[i]);
  return t;
}

function bigSize(state) {
  let lo = [0, 0, 0], hi = [0, 0, 0];
  for (const b of state.bodies.values()) {
    const [a, c] = b.boundingBox.bounds;
    lo = lo.map((v, i) => Math.min(v, a[i])); hi = hi.map((v, i) => Math.max(v, c[i]));
  }
  return 2 * Math.hypot(...hi.map((v, i) => v - lo[i])) + 2 * Math.hypot(...hi.map((v, i) => Math.max(Math.abs(v), Math.abs(lo[i])))) + 10;
}

// a solid of revolution from a profile given as [radial, along-axis] points, around the axis through ``at``
function revolvedProfile(points, at, dir) {
  const fr = frame(at, null, dir);              // x ⟂ axis; the profile lies in the plane (x, axis)
  const u = fr.xDir;
  const normal = vec.cross(u, dir);
  const plane = new R.Plane(at, u, normal);    // in this plane: x = radial, y = normal × u = along the axis
  let pen = R.draw(points[0]);
  for (let i = 1; i < points.length; i++) pen = pen.lineTo(points[i]);
  return pen.close().sketchOnPlane(plane).revolve(dir, { origin: at });
}

// ---------------------------------------------------------------- the features
const BUILD = {
  sketch(state, f, vars) {
    const fr = planeFrame(f.plane, f.offset, state, vars);
    let ents = evalEntities(f, vars);
    let solved = null;
    if ((f.constraints || []).length) {
      solved = solve(ents, f.constraints, vars, { locks: formulaLocks(f) });
      ents = solved.entities;
    }
    const ps = profiles(ents);
    state.sketches.set(f.id, { frame: fr, entities: ents, profiles: ps });
    const out = { sketch: { frame: fr, entities: ents, profiles: ps.map((p) => ({ poly: p.poly, area: p.area })), free: solved ? solved.free : null, solved: solved ? solved.ok : true } };
    if (solved && !solved.ok) out.warning = `the sketch's constraints cannot all be kept (${solved.failing.length} of them)`;
    return out;
  },

  extrude(state, f, vars) {
    const info = sketchInfo(state, { id: f.sketch }, vars);
    const fr = info.frame;
    const mode = f.direction || 'normal';
    let d = f.extent === 'through' ? bigSize(state) : num(f.distance, vars, 10);
    if (d === 0) throw new FeatureError('the distance is 0');
    const sign = mode === 'reverse' ? -1 : 1;
    if (d < 0) d = -d;
    const tools = chosenProfiles(info, f.profiles).map((p) => {
      let plane = fr;
      if (mode === 'symmetric') plane = { ...fr, origin: fr.origin.map((v, i) => v - d / 2 * fr.normal[i]) };
      const s = profileDrawing(p).sketchOnPlane(rPlane(plane));
      const dir = fr.normal.map((v) => v * sign * (mode === 'symmetric' ? 1 : 1));
      return s.extrude(d, { extrusionDirection: dir });
    });
    if (!tools.length) throw new FeatureError('the sketch has no closed region to extrude');
    const tool = fuseAll(tools);
    return { tool, ...apply(state, f, tool) };
  },

  revolve(state, f, vars) {
    const info = sketchInfo(state, { id: f.sketch }, vars);
    const fr = info.frame;
    let a2 = [0, 0], b2 = [0, 1];
    const axis = f.axis === undefined ? (info.entities.find((e) => e.type === 'line' && e.construction) || {}).id || 'y' : f.axis;
    if (axis === 'x' || axis === 'X') b2 = [1, 0];
    else if (axis !== 'y' && axis !== 'Y') {
      const line = info.entities.find((e) => e.id === axis && e.type === 'line');
      if (!line) throw new FeatureError(`no line "${axis}" in the sketch for the axis`);
      a2 = line.from; b2 = line.to;
    }
    const a = toWorld(fr, a2), b = toWorld(fr, b2);
    const dir = vec.norm(b.map((v, i) => v - a[i]));
    const angle = num(f.angle, vars, 360);
    const tools = chosenProfiles(info, f.profiles).map((p) => profileDrawing(p).sketchOnPlane(rPlane(fr)).revolve(dir, { origin: a, angle }));
    if (!tools.length) throw new FeatureError('the sketch has no closed region to revolve');
    const tool = fuseAll(tools);
    return { tool, ...apply(state, f, tool) };
  },

  hole(state, f, vars) {
    const info = sketchInfo(state, { id: f.sketch }, vars);
    const fr = info.frame;
    const pts = holePoints(info.entities, f.points);
    if (!pts.length) throw new FeatureError('the sketch has no point (or circle) where to drill');
    const r = holeDiameter(f, vars) / 2;
    const through = f.through === true || f.extent === 'through';
    const big = bigSize(state);
    const depth = through ? big : num(f.depth, vars, 10);
    // which way: as asked, else towards the part (a sketch on top of it drills down, one under it drills up)
    let sign = -1;
    if (f.direction === 'normal') sign = 1;
    else if (f.direction === 'reverse') sign = -1;
    else {
      const body = state.bodies.get(f.body || state.current);
      if (body) {
        const [lo, hi] = body.boundingBox.bounds;
        const c = lo.map((v, i) => (v + hi[i]) / 2);
        sign = vec.dot(c.map((v, i) => v - fr.origin[i]), fr.normal) > 0 ? 1 : -1;
      }
    }
    const dir = fr.normal.map((v) => v * sign);
    const e = through && !f.counterbore && !f.countersink ? big : 0.01;
    const prof = [[0, -e]];
    let top = r;
    if (f.counterbore) {
      const cr = num(f.counterbore.diameter, vars) / 2, cd = num(f.counterbore.depth, vars);
      prof.push([cr, -e], [cr, cd], [r, cd]);
      top = null;
    } else if (f.countersink) {
      const sr = num(f.countersink.diameter, vars) / 2, ang = num(f.countersink.angle, vars, 90);
      const sd = (sr - r) / Math.tan(ang / 2 * Math.PI / 180);
      prof.push([sr, -e], [sr, 0], [r, sd]);
      top = null;
    }
    if (top !== null) prof.push([r, -e]);
    prof.push([r, depth]);
    if (!through && f.tip !== false && f.tip !== 'flat') prof.push([0, depth + r / Math.tan(59 * Math.PI / 180)]);
    else prof.push([0, depth]);
    const tools = pts.map((p2) => revolvedProfile(prof, toWorld(fr, p2), dir));
    const tool = fuseAll(tools);
    return { tool, ...apply(state, f, tool, 'cut') };
  },

  fillet(state, f, vars) {
    const name = f.body || state.current;
    const body = state.bodies.get(name);
    if (!body) throw new FeatureError('there is no part to round');
    const edges = select(body, 'edges', f.edges, vars);
    if (!edges.length) throw new FeatureError('no edge matches the selection');
    state.bodies.set(name, body.fillet(num(f.radius, vars, 1), (e) => e.inList(edges)));
    return { body: name, count: edges.length };
  },

  chamfer(state, f, vars) {
    const name = f.body || state.current;
    const body = state.bodies.get(name);
    if (!body) throw new FeatureError('there is no part to bevel');
    const edges = select(body, 'edges', f.edges, vars);
    if (!edges.length) throw new FeatureError('no edge matches the selection');
    state.bodies.set(name, body.chamfer(num(f.distance, vars, 1), (e) => e.inList(edges)));
    return { body: name, count: edges.length };
  },

  shell(state, f, vars) {
    const name = f.body || state.current;
    const body = state.bodies.get(name);
    if (!body) throw new FeatureError('there is no part to hollow out');
    const faces = select(body, 'faces', f.faces === undefined ? { side: '+Z' } : f.faces, vars);
    if (!faces.length) throw new FeatureError('no face matches the selection (the faces to open)');
    state.bodies.set(name, body.shell(num(f.thickness, vars, 1), (x) => x.inList(faces)));
    return { body: name, count: faces.length };
  },

  box(state, f, vars) {
    const s = (f.size || [10, 10, 10]).map((v) => num(v, vars));
    const p = (f.position || [0, 0, 0]).map((v) => num(v, vars));
    const c = f.centered === true ? [1, 1, 1] : f.centered === 'xy' ? [1, 1, 0] : [0, 0, 0];
    const lo = p.map((v, i) => v - c[i] * s[i] / 2);
    const tool = R.makeBox(lo, lo.map((v, i) => v + s[i]));
    return { tool, ...apply(state, f, tool) };
  },

  cylinder(state, f, vars) {
    const p = (f.position || [0, 0, 0]).map((v) => num(v, vars));
    const dir = axisVector(f.axis || 'Z');
    const height = num(f.height, vars, 10);
    const base = f.centered ? p.map((v, i) => v - dir[i] * height / 2) : p;
    const tool = R.makeCylinder(num(f.radius, vars, 5), height, base, dir);
    return { tool, ...apply(state, f, tool) };
  },

  sphere(state, f, vars) {
    const p = (f.position || [0, 0, 0]).map((v) => num(v, vars));
    const tool = R.makeSphere(num(f.radius, vars, 5)).translate(p);
    return { tool, ...apply(state, f, tool) };
  },

  linear_pattern(state, f, vars) {
    const d1 = axisVector(f.direction || 'X'), n1 = Math.max(1, Math.round(num(f.count, vars, 2))), s1 = num(f.spacing, vars, 10);
    const d2 = f.direction2 ? axisVector(f.direction2) : null, n2 = d2 ? Math.max(1, Math.round(num(f.count2, vars, 1))) : 1, s2 = d2 ? num(f.spacing2, vars, 10) : 0;
    const moves = [];
    for (let i = 0; i < n1; i++) for (let j = 0; j < n2; j++) if (i || j) moves.push((t) => t.clone().translate(d1.map((v, k) => v * i * s1 + (d2 ? d2[k] * j * s2 : 0))));
    return repeat(state, f, moves);
  },

  circular_pattern(state, f, vars) {
    const axis = axisVector(f.axis || 'Z');
    const origin = (f.origin || [0, 0, 0]).map((v) => num(v, vars));
    const n = Math.max(1, Math.round(num(f.count, vars, 4)));
    const total = num(f.angle, vars, 360);
    const step = Math.abs(total - 360) < 1e-9 ? 360 / n : total / Math.max(1, n - 1);
    const moves = [];
    for (let i = 1; i < n; i++) moves.push((t) => t.clone().rotate(step * i, origin, axis));
    return repeat(state, f, moves);
  },

  mirror(state, f, vars) {
    let normal, origin = [0, 0, 0];
    if (!f.plane || typeof f.plane === 'string') { const fr = planeFrame(f.plane || 'YZ', 0, state, vars); normal = fr.normal; origin = fr.origin; }
    else { normal = axisVector(f.plane.normal || 'X'); origin = (f.plane.origin || [0, 0, 0]).map((v) => num(v, vars)); }
    if ((f.features || []).length) return repeat(state, f, [(t) => t.clone().mirror(normal, origin)]);
    const name = f.body || state.current;
    const body = state.bodies.get(name);
    if (!body) throw new FeatureError('there is no part to mirror');
    state.bodies.set(name, body.fuse(body.clone().mirror(normal, origin)));
    return { body: name };
  },

  transform(state, f, vars) {
    const name = f.body || state.current;
    let body = state.bodies.get(name);
    if (!body) throw new FeatureError(`there is no part "${name || ''}" to move`);
    body = body.clone();              // moving a shape uses it up: the earlier steps keep theirs
    if (f.rotate) body = body.rotate(num(f.rotate.angle, vars, 0), (f.rotate.origin || [0, 0, 0]).map((v) => num(v, vars)), axisVector(f.rotate.axis || 'Z'));
    if (f.translate) body = body.translate(f.translate.map((v) => num(v, vars)));
    state.bodies.set(name, body);
    return { body: name };
  },

  boolean(state, f, vars) {
    const name = f.body || state.current;
    const target = state.bodies.get(name);
    if (!target) throw new FeatureError(`there is no part "${name || ''}"`);
    const tools = (f.tools || []).map((t) => { const b = state.bodies.get(t); if (!b) throw new FeatureError(`there is no part "${t}"`); return b; });
    if (!tools.length) throw new FeatureError('choose the parts to combine with');
    const tool = fuseAll(tools);
    const op = f.operation || 'add';
    const out = op === 'cut' ? target.cut(tool) : op === 'intersect' ? target.intersect(tool) : target.fuse(tool);
    state.bodies.set(name, out);
    if (!f.keep) for (const t of f.tools) if (t !== name) state.bodies.delete(t);
    state.current = name;
    return { body: name };
  },

  loft(state, f, vars) {
    const list = (f.sketches || []).map((id) => sketchInfo(state, { id }, vars));
    if (list.length < 2) throw new FeatureError('a loft needs two sketches or more');
    const shapes = list.map((info) => {
      const p = info.profiles[0];
      if (!p) throw new FeatureError('each sketch of a loft needs a closed region');
      return loopDrawing(p.outer).sketchOnPlane(rPlane(info.frame));
    });
    const tool = shapes[0].loftWith(shapes.slice(1), { ruled: !!f.ruled });
    return { tool, ...apply(state, f, tool) };
  },

  async import(state, f, vars, files) {
    const data = files && files[f.file];
    if (!data) throw new FeatureError(`the file ${f.file || ''} is missing`);
    const blob = new Blob([data]);
    let shape = /\.stl$/i.test(f.file) ? await R.importSTL(blob) : await R.importSTEP(blob);
    if (f.position) shape = shape.translate(f.position.map((v) => num(v, vars)));
    return { tool: shape, ...apply(state, f, shape, 'new') };
  },
};

// copies of earlier features' tools, applied the same way (patterns, mirror of features)
function repeat(state, f, moves) {
  const ids = f.features || [];
  if (!ids.length) throw new FeatureError('choose the features to repeat');
  let count = 0;
  const made = [];
  for (const id of ids) {
    const t = state.tools.get(id);
    if (!t) throw new FeatureError(`feature ${id} cannot be repeated (only extrudes, revolves, holes, boxes, cylinders, spheres, lofts, patterns and mirrors of them)`);
    const copies = moves.map((m) => m(t.tool));
    if (!copies.length) continue;
    const tool = fuseAll(copies);
    const op = t.op === 'new' ? 'add' : t.op;
    apply(state, { operation: op, body: t.body }, tool);
    made.push({ tool, op, body: t.body });
    count += copies.length;
  }
  // what this feature added or removed, so a later pattern or mirror can repeat it too
  if (made.length && made.every((m) => m.op === made[0].op && m.body === made[0].body)) return { count, tool: fuseAll(made.map((m) => m.tool)), op: made[0].op, body: made[0].body };
  return { count };
}

// ---------------------------------------------------------------- building a model
let chain = [];           // [{key, state}] after each feature of the last build

function cloneState(s) {
  return { bodies: new Map(s.bodies), tools: new Map(s.tools), sketches: new Map(s.sketches), current: s.current };
}

// build(model, {files, upTo}) → {bodies: [{name, shape}], features: [{id, ok, error, warning, ms, ...}], sketches: {id: info}, vars}
export async function build(model, opts = {}) {
  const { values: vars, errors: varErrors } = evalVars(model);
  const features = model.features || [];
  const stop = opts.upTo !== undefined && opts.upTo !== null ? opts.upTo
    : (model.rollback !== null && model.rollback !== undefined ? model.rollback : features.length);
  let state = { bodies: new Map(), tools: new Map(), sketches: new Map(), current: '' };
  const report = [];
  const sketches = {};
  let key = keyOf([vars, Object.keys(opts.files || {}).map((k) => [k, (opts.files[k] || {}).byteLength])]);
  const next = [];
  let reuse = true;
  for (let i = 0; i < features.length; i++) {
    const f = features[i];
    if (i >= stop) { report.push({ id: f.id, ok: true, skipped: 'rolled back' }); continue; }
    key = keyOf([key, f]);
    const old = chain[i];
    if (reuse && old && old.key === key) {
      state = cloneState(old.state);
      report.push(old.report);
      if (old.report.sketch) sketches[f.id] = old.report.sketch;
      next.push(old);
      continue;
    }
    reuse = false;
    const t0 = Date.now();
    let rep = { id: f.id, ok: true };
    if (f.suppressed) rep.skipped = 'suppressed';
    else {
      const fn = BUILD[f.type];
      try {
        if (!fn) throw new FeatureError(`unknown feature type "${f.type}"`);
        const work = cloneState(state);
        const out = await fn(work, f, vars, opts.files);
        if (out && out.tool) work.tools.set(f.id, { tool: out.tool, op: out.op, body: out.body });
        state = work;
        rep = { ...rep, ...(out ? { body: out.body, op: out.op, count: out.count, warning: out.warning } : {}) };
        if (out && out.sketch) { rep.sketch = out.sketch; sketches[f.id] = out.sketch; }
      } catch (e) {
        rep.ok = false;
        rep.error = cleanError(e);
      }
    }
    rep.ms = Date.now() - t0;
    report.push(rep);
    next.push({ key, state: cloneState(state), report: rep });
  }
  chain = next;
  return { state, features: report, sketches, vars, varErrors };
}

function cleanError(e) {
  const m = (e && (e.message || String(e))) || 'failed';
  if (typeof e === 'number' || /^\d+$/.test(m)) return 'the geometry kernel could not do this (try other values)';
  return m.replace(/^Error:\s*/, '').slice(0, 300);
}

// meshes of the bodies, to show them
export function meshes(state) {
  const out = [];
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const s of state.bodies.values()) {
    const [a, b] = s.boundingBox.bounds;
    lo = lo.map((v, i) => Math.min(v, a[i])); hi = hi.map((v, i) => Math.max(v, b[i]));
  }
  const diag = Number.isFinite(lo[0]) ? Math.hypot(...hi.map((v, i) => v - lo[i])) : 10;
  const tolerance = Math.min(0.5, Math.max(0.003, diag / 1500));
  for (const [name, shape] of state.bodies) {
    try {
      const m = shape.mesh({ tolerance, angularTolerance: 0.25 });
      const e = shape.meshEdges({ tolerance, angularTolerance: 0.25 });
      let volume = null;
      try { volume = R.measureVolume(shape); } catch {}
      out.push({
        name,
        vertices: new Float32Array(m.vertices), normals: new Float32Array(m.normals), triangles: new Uint32Array(m.triangles),
        faces: m.faceGroups, lines: new Float32Array(e.lines), edges: e.edgeGroups,
        bounds: shape.boundingBox.bounds, volume,
      });
    } catch (err) {
      out.push({ name, error: cleanError(err) });
    }
  }
  return { bodies: out, bounds: Number.isFinite(lo[0]) ? [lo, hi] : null };
}

// exports of the bodies (all, or those named)
export function exportBodies(state, format, names = null) {
  const list = [...state.bodies].filter(([n]) => !names || !names.length || names.includes(n));
  if (!list.length) throw new Error('there is nothing to export');
  if (format === 'step') return R.exportSTEP(list.map(([name, shape]) => ({ shape, name })), { unit: 'MM' });
  if (format === 'stl') {
    const shape = list.length === 1 ? list[0][1] : R.makeCompound(list.map(([, s]) => s));
    return shape.blobSTL({ tolerance: 0.01, angularTolerance: 0.1, binary: true });
  }
  if (format === 'obj') {
    let text = '# Mona CAD\n', base = 1;
    for (const [name, shape] of list) {
      const m = shape.mesh({ tolerance: 0.01, angularTolerance: 0.1 });
      text += `o ${name.replace(/\s+/g, '_')}\n`;
      for (let i = 0; i < m.vertices.length; i += 3) text += `v ${m.vertices[i]} ${m.vertices[i + 1]} ${m.vertices[i + 2]}\n`;
      for (let i = 0; i < m.normals.length; i += 3) text += `vn ${m.normals[i]} ${m.normals[i + 1]} ${m.normals[i + 2]}\n`;
      for (let i = 0; i < m.triangles.length; i += 3) {
        const [a, b, c] = [m.triangles[i] + base, m.triangles[i + 1] + base, m.triangles[i + 2] + base];
        text += `f ${a}//${a} ${b}//${b} ${c}//${c}\n`;
      }
      base += m.vertices.length / 3;
    }
    return new Blob([text], { type: 'text/plain' });
  }
  throw new Error('unknown format ' + format);
}
