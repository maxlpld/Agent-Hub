// 0.22: the design tools of the Presentations and Poster editor — what one otherwise opens a drawing program for.
// Groups (move, resize and select together), a layer list (name, hide, lock, order), stacking one step at a time,
// aligning and distributing a selection, free paths with editable points, polygons and stars, picture tools
// (crop, flip, mask, adjustments), recolouring an SVG, empty picture boxes and surface frames, pages kept as
// templates, a page as a vector SVG, and the asset studio (this editor on a canvas of its own). These are methods of
// SlidesView (slides.js): everything goes through the same model, undo stack, save and media as the rest.
import { api } from './api.js';
import { h, icon, button, toast, menu, dialog, promptDialog, put } from './ui.js';
import { pickFiles } from './latex.js';
import { saveAs } from './save.js';
import { library, saveStudioDialog, colourField } from './assets.js';
import { fontsDialog, deckFamilies } from './fonts.js';

const B = '/api/v1/docs/slides';
const A = '/api/v1/docs/assets';
const qs = (o) => '?' + new URLSearchParams(o).toString();
const TYPE_ICON = { text: 'text', latex: 'sigma', image: 'image', gif: 'gif', video: 'video', shape: 'shape' };
const TYPE_NAME = { text: 'Text', latex: 'LaTeX', image: 'Picture', gif: 'GIF', video: 'Video', shape: 'Shape' };
export const FILTERS = [['brightness', 'Brightness', 0, 2, 1, 0.05], ['contrast', 'Contrast', 0, 2, 1, 0.05], ['saturate', 'Saturation', 0, 2, 1, 0.05],
  ['grayscale', 'Grey', 0, 1, 0, 0.05], ['sepia', 'Sepia', 0, 1, 0, 0.05], ['invert', 'Invert', 0, 1, 0, 0.05], ['hue', 'Hue (°)', -180, 180, 0, 5], ['blur', 'Blur (px)', 0, 20, 0, 0.5]];

export function boundsOf(items) {
  const x0 = Math.min(...items.map((i) => +i.x)); const y0 = Math.min(...items.map((i) => +i.y));
  const x1 = Math.max(...items.map((i) => +i.x + +i.w)); const y1 = Math.max(...items.map((i) => +i.y + +i.h));
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

// scale an item about a point (text sizes, borders and corners follow), as the engine does for ready-made blocks
export function scaleItem(item, k, ox, oy) {
  item.x = Math.round((ox + (item.x - ox) * k) * 100) / 100;
  item.y = Math.round((oy + (item.y - oy) * k) * 100) / 100;
  item.w = Math.max(2, Math.round(item.w * k * 100) / 100);
  item.h = Math.max(2, Math.round(item.h * k * 100) / 100);
  for (const key of ['line_width', 'radius', 'padding', 'size']) if (typeof item[key] === 'number') item[key] = Math.round(item[key] * k * 1000) / 1000;
  if (item.html && Math.abs(k - 1) > 1e-6) item.html = item.html.replace(/font-size:\s*([\d.]+)pt/g, (m, v) => `font-size:${Math.round(+v * k * 100) / 100}pt`);
}

export function installStudio(View, { makeItem, newId, clone, shapeSvg, slideCanvas, slideSvg, filterCss }) {
  const P = View.prototype;

  P.makeItem = function (...args) { return makeItem(...args); };
  P.filterCss = function (f) { return filterCss(f); };

  // ------------------------------------------------------------------ groups
  P.groupIds = function (id) {
    const item = this.slide().items.find((x) => x.id === id);
    if (!item || !item.group) return [id];
    return this.slide().items.filter((x) => x.group === item.group).map((x) => x.id);
  };

  P.expand = function (ids) { const out = new Set(); for (const id of ids) for (const g of this.groupIds(id)) out.add(g); return [...out]; };

  // the selection as units: a group counts once
  P.units = function () {
    const seen = new Set(); const out = [];
    for (const it of this.items()) {
      const key = it.group || it.id;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(it.group ? this.slide().items.filter((x) => x.group === it.group) : [it]);
    }
    return out;
  };

  P.groupSelected = function () {
    const items = this.items();
    if (items.length < 2) { toast('Select two or more items to group them'); return; }
    const id = newId();
    for (const it of items) it.group = id;
    this.commit(); this.paintSelection(); this.renderProps();
    toast(`${items.length} items grouped (Ctrl+Shift+G ungroups)`);
  };

  P.ungroupSelected = function () {
    const items = this.items().filter((i) => i.group);
    if (!items.length) return;
    for (const it of items) delete it.group;
    this.commit(); this.paintSelection(); this.renderProps();
  };

  // ------------------------------------------------------------------ adding ready-made items and pages
  P.addItems = function (items, name = '', regroup = false) {
    if (!items || !items.length) return [];
    const groups = new Map();
    const fresh = items.map((d) => {
      const c = clone(d);
      c.id = newId();
      if (c.group && regroup) { if (!groups.has(c.group)) groups.set(c.group, newId()); c.group = groups.get(c.group); }
      return c;
    });
    if (regroup && fresh.length > 1 && !fresh.some((i) => i.group)) {
      // a page placed on another page: fitted to it and kept together
      const [sw, sh] = this.size();
      const b = boundsOf(fresh);
      const k = Math.min(1, sw * 0.86 / b.w, sh * 0.7 / b.h);
      const gid = newId();
      for (const it of fresh) { scaleItem(it, k, b.x, b.y); it.x += (sw - b.w * k) / 2 - b.x; it.y += (sh - b.h * k) / 2 - b.y; it.group = gid; }
    }
    this.slide().items.push(...fresh);
    this.commit();
    this.selected = new Set(fresh.map((i) => i.id));
    this.renderStage(); this.renderProps();
    this.loadFonts();
    return fresh;
  };

  P.addSlide = function (slide) {
    const s = clone(slide);
    s.id = newId();
    for (const it of s.items || []) it.id = newId();
    this.slides().splice(this.index + 1, 0, s);
    this.commit();
    this.refreshThumbs();
    this.showSlide(this.index + 1);
    this.loadFonts();
    return s;
  };

  P.savePageTemplate = async function (name) {
    await this.save();
    try { await api.post(`${A}/page`, { path: this.path, deck: this.deck, index: this.index, name }); toast(`“${name}” is in your templates (Assets › Templates).`); library.load(true).catch(() => {}); }
    catch (e) { toast(e.message, 'error'); }
  };

  P.savePageTemplateDialog = async function () {
    const name = await promptDialog(this.hooks.poster ? 'Save this poster page as a template' : 'Save this slide as a template', 'Template name', this.title());
    if (name) await this.savePageTemplate(name);
  };

  // an SVG file kept as a template (File › Import an SVG as a template…)
  P.importSvgTemplate = async function () {
    const files = await pickFiles('.svg', true);
    let n = 0;
    for (const file of files) {
      try { await api.request('POST', `${A}/add${qs({ name: file.name, kind: 'template' })}`, file); n += 1; } catch (e) { toast(`${file.name}: ${e.message}`, 'error'); }
    }
    if (n) { toast(`${n === 1 ? 'The SVG is' : n + ' SVG files are'} in your templates (Assets › Templates).`); library.load(true).catch(() => {}); }
  };

  // ------------------------------------------------------------------ stacking, aligning, distributing
  P.restackStep = function (dir) {
    const items = this.slide().items;
    const chosen = new Set(this.selected);
    if (!chosen.size) return;
    const order = items.slice();
    if (dir > 0) { for (let i = order.length - 2; i >= 0; i -= 1) if (chosen.has(order[i].id) && !chosen.has(order[i + 1].id)) [order[i], order[i + 1]] = [order[i + 1], order[i]]; }
    else { for (let i = 1; i < order.length; i += 1) if (chosen.has(order[i].id) && !chosen.has(order[i - 1].id)) [order[i], order[i - 1]] = [order[i - 1], order[i]]; }
    this.slide().items = order;
    this.commit(); this.renderStage(); if (this.propTab === 'layers') this.renderProps();
  };

  P.alignUnits = function (where) {
    const units = this.units();
    const [sw, sh] = this.size();
    // one thing selected: on the page (inside its margins); several: on the selection itself
    const frame = units.length > 1 ? boundsOf(this.items()) : { x: 48, y: 48, w: sw - 96, h: sh - 96 };
    for (const unit of units) {
      const b = boundsOf(unit);
      let dx = 0; let dy = 0;
      if (where === 'left') dx = frame.x - b.x; else if (where === 'right') dx = frame.x + frame.w - (b.x + b.w);
      else if (where === 'hcenter') dx = (units.length > 1 ? frame.x + frame.w / 2 : sw / 2) - (b.x + b.w / 2);
      else if (where === 'top') dy = frame.y - b.y; else if (where === 'bottom') dy = frame.y + frame.h - (b.y + b.h);
      else dy = (units.length > 1 ? frame.y + frame.h / 2 : sh / 2) - (b.y + b.h / 2);
      for (const it of unit) { it.x = Math.round((it.x + dx) * 100) / 100; it.y = Math.round((it.y + dy) * 100) / 100; }
    }
    this.commit(); this.renderStage(); this.refreshGeometryRows();
  };

  P.distribute = function (axis) {
    const units = this.units().map((u) => ({ items: u, b: boundsOf(u) }));
    if (units.length < 3) { toast('Select three or more items to space them evenly'); return; }
    const pos = axis === 'h' ? 'x' : 'y'; const len = axis === 'h' ? 'w' : 'h';
    units.sort((a, b) => a.b[pos] - b.b[pos]);
    const first = units[0].b; const last = units[units.length - 1].b;
    const free = (last[pos] + last[len] - first[pos]) - units.reduce((n, u) => n + u.b[len], 0);
    const gap = free / (units.length - 1);
    let at = first[pos];
    for (const u of units) {
      const d = at - u.b[pos];
      for (const it of u.items) it[pos] = Math.round((it[pos] + d) * 100) / 100;
      at += u.b[len] + gap;
    }
    this.commit(); this.renderStage();
  };

  // ------------------------------------------------------------------ layers
  P.layerName = function (it) {
    if (it.name) return it.name;
    if (it.type === 'text') { const t = (it.html || '').replace(/<[^>]+>/g, ' ').replace(/&nbsp;|&amp;|&lt;|&gt;/g, ' ').replace(/\s+/g, ' ').trim(); return t ? t.slice(0, 28) : 'Text'; }
    if (it.type === 'shape') return { rect: 'Rectangle', rounded: 'Rounded rectangle', ellipse: 'Ellipse', triangle: 'Triangle', line: 'Line', arrow: 'Arrow', polygon: 'Polygon', star: 'Star', path: 'Path' }[it.shape] || 'Shape';
    if (it.src) return it.src.split('/').pop();
    return (it.type === 'image' ? 'Empty picture box' : TYPE_NAME[it.type]) || it.type;
  };

  P.layersPage = function (body) {
    const items = this.slide().items;
    this.section(body, 'Layers (front first)');
    if (!items.length) { body.append(h('p', { class: 'muted' }, 'Nothing on this page yet.')); return; }
    const list = h('div', { class: 'layer-list', role: 'listbox', 'aria-label': 'Layers' });
    items.slice().reverse().forEach((it) => {
      const row = h('div', { class: 'layer-row' + (this.selected.has(it.id) ? ' selected' : '') + (it.hidden ? ' is-hidden' : ''), role: 'option', 'aria-selected': String(this.selected.has(it.id)), draggable: 'true', 'data-id': it.id },
        h('button', { type: 'button', class: 'layer-main', title: 'Select (double-click: rename)', onclick: (e) => this.select(e.shiftKey || e.ctrlKey || e.metaKey ? [...this.selected, it.id] : [it.id]),
          ondblclick: async () => { const name = await promptDialog('Layer name', 'Name', this.layerName(it)); if (name !== null) { if (name.trim()) it.name = name.trim(); else delete it.name; this.commit(); this.renderProps(); } } },
        icon(TYPE_ICON[it.type] || 'shape'), h('span', { class: 'layer-name' }, this.layerName(it)), it.group ? h('span', { class: 'chip small', title: 'In a group' }, 'group') : null),
        button(it.hidden ? 'Show' : 'Hide', { icon: it.hidden ? 'eye-off' : 'eye', iconOnly: true, kind: 'ghost small', onclick: () => { if (it.hidden) delete it.hidden; else it.hidden = true; this.commit(); this.renderStage(); this.renderProps(); } }),
        button(it.locked ? 'Unlock' : 'Lock', { icon: it.locked ? 'lock' : 'unlock', iconOnly: true, kind: 'ghost small', onclick: () => { it.locked = !it.locked; this.commit(); this.paintSelection(); this.renderProps(); } }));
      row.addEventListener('dragstart', (e) => e.dataTransfer.setData('text/x-layer', it.id));
      row.addEventListener('dragover', (e) => e.preventDefault());
      row.addEventListener('drop', (e) => {
        e.preventDefault();
        const from = e.dataTransfer.getData('text/x-layer');
        if (!from || from === it.id) return;
        const all = this.slide().items;
        const moved = all.find((x) => x.id === from);
        const rest = all.filter((x) => x.id !== from);
        rest.splice(rest.findIndex((x) => x.id === it.id) + 1, 0, moved);     // dropped on a row: just in front of it
        this.slide().items = rest;
        this.commit(); this.renderStage(); this.renderProps();
      });
      list.append(row);
    });
    body.append(list, h('div', { class: 'row tight' },
      button('Forward', { kind: 'small', icon: 'forward', title: 'One step forward (Ctrl+])', onclick: () => this.restackStep(1) }),
      button('Backward', { kind: 'small', icon: 'backward', title: 'One step backward (Ctrl+[)', onclick: () => this.restackStep(-1) }),
      button('Front', { kind: 'small', onclick: () => this.restack('front') }), button('Back', { kind: 'small', onclick: () => this.restack('back') })),
    h('div', { class: 'row tight' },
      button('Group', { kind: 'small', icon: 'group', title: 'Group the selection (Ctrl+G)', onclick: () => this.groupSelected() }),
      button('Ungroup', { kind: 'small', icon: 'ungroup', title: 'Ungroup (Ctrl+Shift+G)', onclick: () => this.ungroupSelected() })),
    h('p', { class: 'muted small-text' }, 'Drag a layer onto another to reorder. A hidden layer is neither shown nor exported.'));
  };

  // ------------------------------------------------------------------ pictures: empty boxes, crop, flip, mask, adjustments
  P.addScan = async function (item) {
    const [file] = await pickFiles('image/*,.pdf,.svg');
    if (!file) return;
    try {
      const r = await api.request('POST', `${B}/media${qs({ path: this.path, name: file.name })}`, file);
      item.src = r.src;
      if (r.kind === 'gif') item.type = 'gif';
      delete item.placeholder;
      if (!item.fit) item.fit = 'contain';                 // axes and scale bars stay visible
      this.commit(); this.renderStage(); this.renderProps();
    } catch (e) { toast(e.message, 'error'); }
  };

  P.clearPicture = function (item) {
    item.src = ''; item.placeholder = true; item.type = 'image';
    delete item.crop; delete item.filters;
    this.commit(); this.renderStage(); this.renderProps();
  };

  // another lattice behind the same scan: only the lattice (and its label, when untouched) changes
  P.changeSurface = async function (item) {
    let data;
    try { data = await library.load(); } catch (e) { toast(e.message, 'error'); return; }
    const surfaces = data.kit.surfaces;
    const sel = h('select', { 'aria-label': 'Surface' }, surfaces.map((s) => h('option', { value: s.id, selected: s.id === item.surface }, `${s.label} · ${s.description}`)));
    const ok = await dialog('Change the surface', h('div', { class: 'form' }, h('label', { class: 'field' }, h('span', {}, 'Material and face'), sel),
      h('p', { class: 'muted small-text' }, 'The scan, its caption and the acquisition settings stay as they are.')), [{ label: 'Cancel' }, { label: 'Change', kind: 'primary', value: () => 'ok' }]);
    if (ok !== 'ok') return;
    const next = surfaces.find((s) => s.id === sel.value);
    const old = surfaces.find((s) => s.id === item.surface);
    await this.save();
    try {
      const r = await api.post(`${A}/place`, { path: this.path, id: 'surface:' + next.id });
      item.src = r.src; item.surface = next.id; item.name = next.label + ' lattice';
      const label = this.slide().items.find((x) => x.group && x.group === item.group && x.frame === 'label');
      if (label && old && label.html.includes(esc(old.label))) label.html = label.html.replace(esc(old.label), esc(next.label));
      this.commit(); this.renderStage(); this.renderProps();
    } catch (e) { toast(e.message, 'error'); }
  };

  P.pictureRows = function (body, item) {
    const frameItems = item.group ? this.slide().items.filter((x) => x.group === item.group) : [];
    const lattice = item.frame === 'lattice' ? item : frameItems.find((x) => x.frame === 'lattice');
    if (item.frame === 'scan' || item.frame === 'lattice') {
      this.section(body, 'Surface frame');
      const scan = item.frame === 'scan' ? item : frameItems.find((x) => x.frame === 'scan');
      body.append(h('div', { class: 'row tight' },
        scan ? button(scan.src ? 'Change the scan…' : 'Add your scan…', { kind: 'small primary', icon: 'image', onclick: () => this.addScan(scan) }) : null,
        lattice ? button('Change the surface…', { kind: 'small', icon: 'atom', onclick: () => this.changeSurface(lattice) }) : null),
      h('p', { class: 'muted small-text' }, 'The lattice and the scan are two layers of one group: they move and resize together. Double-click the caption or the settings to edit them.'));
    }
    if (!item.src) {
      body.append(h('p', { class: 'small-text' }, 'An empty picture box.'), button(item.frame === 'scan' ? 'Add your scan…' : 'Add a picture…', { kind: 'small primary', icon: 'image', onclick: () => this.addScan(item) }));
      this.row(body, 'Fit', this.choice([['contain', 'Fit inside'], ['cover', 'Fill (crop)'], ['stretch', 'Stretch']], item.fit || 'contain', (v) => this.setProp(item, 'fit', v)));
      this.row(body, 'Corners (pt)', this.num(item.radius || 0, 0, 200, 1, (v) => this.setProp(item, 'radius', v)));
      return;
    }
    this.section(body, 'Crop (% cut off each side)');
    const crop = Array.isArray(item.crop) ? item.crop.slice() : [0, 0, 0, 0];
    const cropRow = h('div', { class: 'crop-grid' });
    ['Left', 'Top', 'Right', 'Bottom'].forEach((l, i) => {
      const input = this.num(Math.round(crop[i] * 100), 0, 90, 1, (v) => {
        const c = Array.isArray(item.crop) ? item.crop.slice() : [0, 0, 0, 0];
        c[i] = v / 100;
        if (c[0] + c[2] > 0.95 || c[1] + c[3] > 0.95) { toast('That would cut the whole picture off'); return; }
        if (c.some((x) => x > 0)) item.crop = c; else delete item.crop;
        this.commitSoon(); this.renderStage();
      });
      input.setAttribute('aria-label', 'Crop ' + l.toLowerCase());
      cropRow.append(h('label', { class: 'field' }, h('span', {}, l), input));
    });
    body.append(cropRow, h('div', { class: 'row tight' },
      button('Flip', { kind: 'small', icon: 'flip-h', title: 'Flip left to right', onclick: () => { item.flip_h = !item.flip_h; if (!item.flip_h) delete item.flip_h; this.commit(); this.renderStage(); } }),
      button('Flip', { kind: 'small', icon: 'flip-v', title: 'Flip top to bottom', onclick: () => { item.flip_v = !item.flip_v; if (!item.flip_v) delete item.flip_v; this.commit(); this.renderStage(); } }),
      button('Reset crop', { kind: 'small', onclick: () => { delete item.crop; this.commit(); this.renderStage(); this.renderProps(); } })));
    this.row(body, 'Mask', this.choice([['', 'None (corners below)'], ['ellipse', 'Ellipse']], item.mask || '', (v) => { if (v) item.mask = v; else delete item.mask; this.commitSoon(); this.renderStage(); }));
    this.section(body, 'Adjustments');
    for (const [key, label, lo, hi, neutral, step] of FILTERS) {
      const value = item.filters && item.filters[key] != null ? item.filters[key] : neutral;
      const range = h('input', { type: 'range', min: lo, max: hi, step, value, 'aria-label': label });
      range.addEventListener('input', () => {
        const f = Object.assign({}, item.filters || {});
        if (Math.abs(+range.value - neutral) < 1e-6) delete f[key]; else f[key] = +range.value;
        if (Object.keys(f).length) item.filters = f; else delete item.filters;
        const el = this.itemEl(item.id); const img = el && el.querySelector('img');
        if (img) img.style.filter = this.filterCss(item.filters);
        this.commitSoon();
      });
      this.row(body, label, range);
    }
    body.append(h('div', { class: 'row tight' },
      button('Reset adjustments', { kind: 'small', onclick: () => { delete item.filters; this.commit(); this.renderStage(); this.renderProps(); } }),
      /\.svg$/i.test(item.src) ? button('Recolour…', { kind: 'small', icon: 'palette', title: 'Swap the colours of this SVG drawing', onclick: () => this.recolourSvg(item) }) : null));
  };

  // the colours an SVG drawing uses, each one replaceable (a new file is made; the original stays in the media)
  P.recolourSvg = async function (item) {
    let text;
    try { text = await (await api.request('GET', `${B}/media${qs({ path: this.path, file: item.src })}`, undefined, { raw: true })).text(); } catch (e) { toast(e.message, 'error'); return; }
    const found = [...new Set((text.match(/#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b/g) || []).map((c) => c.toUpperCase()))].slice(0, 24);
    if (!found.length) { toast('This drawing names no colour that can be swapped'); return; }
    const long = (c) => (c.length === 4 ? '#' + [...c.slice(1)].map((x) => x + x).join('') : c);
    const map = new Map(found.map((c) => [c, long(c)]));
    const rows = found.map((c) => h('div', { class: 'row tight recolour-row' }, h('span', { class: 'swatch static', style: { background: c }, title: c }), h('span', { class: 'small-text mono' }, c), icon('chevron-right'),
      colourField(long(c), false, (v) => map.set(c, v.toUpperCase()), { theme: () => this.theme(), label: 'Replace ' + c })));
    const ok = await dialog('Recolour the drawing', h('div', { class: 'form' }, h('p', { class: 'muted small-text' }, 'Each colour of the drawing, and what to draw it in. The favourites hold the Scientific Graphics palette.'), rows),
      [{ label: 'Cancel' }, { label: 'Recolour', kind: 'primary', value: () => 'ok' }]);
    if (ok !== 'ok') return;
    let out = text;
    for (const [from, to] of map) if (long(from) !== to) out = out.replace(new RegExp(from.replace('#', '#') + '\\b', 'gi'), to);
    if (out === text) return;
    try {
      const name = item.src.split('/').pop().replace(/(_recoloured)?(_\d+)?\.svg$/i, '') + '_recoloured.svg';
      const r = await api.request('POST', `${B}/media${qs({ path: this.path, name })}`, new Blob([out], { type: 'image/svg+xml' }));
      item.src = r.src;
      this.commit(); this.renderStage(); this.renderProps();
    } catch (e) { toast(e.message, 'error'); }
  };

  // ------------------------------------------------------------------ shapes: polygon, star, free paths with points
  P.vectorRows = function (body, item) {
    if (item.shape === 'polygon' || item.shape === 'star') this.row(body, item.shape === 'star' ? 'Points' : 'Sides', this.num(item.sides || 5, 3, 24, 1, (v) => this.setProp(item, 'sides', Math.round(v))));
    if (item.shape === 'star') this.row(body, 'Inner radius (%)', this.num(Math.round((item.inner || 0.45) * 100), 5, 95, 1, (v) => this.setProp(item, 'inner', v / 100)));
    if (item.shape === 'path') {
      body.append(this.check('Closed shape', item.closed, (on) => { item.closed = on; this.commit(); this.renderStage(); }),
        this.check('Smooth curve', item.smooth, (on) => { item.smooth = on; this.commit(); this.renderStage(); }),
        button('Edit the points', { kind: 'small', icon: 'nodes', title: 'Drag a point; double-click the line to add one; Delete removes the chosen point; Esc ends', onclick: () => this.editNodes(item) }),
        h('p', { class: 'muted small-text' }, `${(item.points || []).length} points.`));
    }
  };

  // Draw on the page: 'free' follows the pointer; 'line' adds a point at each click (double-click or Enter ends)
  P.drawPath = function (mode = 'free') {
    this.finishTextEdit();
    this.endDraw();
    this.select([]);
    const accent = this.theme().accent_color || '#0F7C6F';
    const ns = 'http://www.w3.org/2000/svg';
    const [sw, sh] = this.size();
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'draw-layer');
    svg.setAttribute('viewBox', `0 0 ${sw} ${sh}`);
    const line = document.createElementNS(ns, 'polyline');
    for (const [k, v] of Object.entries({ fill: 'none', stroke: accent, 'stroke-width': 3, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })) line.setAttribute(k, v);
    svg.append(line);
    this.pageEl.append(svg);
    const pts = [];
    let hover = null;
    const paint = () => line.setAttribute('points', pts.concat(hover ? [hover] : []).map((p) => p.join(',')).join(' '));
    const finish = (keep = true) => {
      this.endDraw();
      let points = pts;
      if (mode === 'free') points = thin(pts, 2.5);
      if (!keep || points.length < 2) return;
      const xs = points.map((p) => p[0]); const ys = points.map((p) => p[1]);
      const x = Math.min(...xs); const y = Math.min(...ys); const w = Math.max(8, Math.max(...xs) - x); const hh = Math.max(8, Math.max(...ys) - y);
      const first = points[0]; const last = points[points.length - 1];
      const closed = points.length > 3 && Math.hypot(first[0] - last[0], first[1] - last[1]) < 10;
      if (closed) points = points.slice(0, -1);
      this.add(makeItem('shape', x, y, w, hh, { shape: 'path', points: points.map((p) => [Math.round((p[0] - x) / w * 10000) / 10000, Math.round((p[1] - y) / hh * 10000) / 10000]),
        closed, smooth: mode === 'free', fill_color: closed ? accent : '', line_color: accent, line_width: 3, radius: 0 }));
    };
    const at = (e) => { const p = this.pointToSlide(e); return [Math.round(p.x * 10) / 10, Math.round(p.y * 10) / 10]; };
    const down = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      if (mode === 'free') {
        pts.push(at(e));
        const move = (ev) => { pts.push(at(ev)); paint(); };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); finish(true); };
        window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
      } else { if (e.detail > 1) { finish(true); return; } pts.push(at(e)); paint(); }
    };
    const move = (e) => { if (mode !== 'free' && pts.length) { hover = at(e); paint(); } };
    const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(mode !== 'free' && pts.length > 1); } else if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); finish(true); } };
    svg.addEventListener('pointerdown', down);
    svg.addEventListener('pointermove', move);
    document.addEventListener('keydown', key, true);
    this.drawing = { svg, key };
    put(this.statusEl, mode === 'free' ? 'Draw: press and drag on the page. Esc cancels.' : 'Draw: click for each point; double-click or Enter ends; Esc ends too.');
  };

  P.endDraw = function () {
    if (!this.drawing) return;
    this.drawing.svg.remove();
    document.removeEventListener('keydown', this.drawing.key, true);
    this.drawing = null;
    if (this.statusEl && this.deck) put(this.statusEl, `Slide ${this.index + 1} of ${this.slides().length}`);
  };

  // the points of a path as handles on the page
  P.editNodes = function (item) {
    this.endNodes();
    if (item.rotation) { item.rotation = 0; this.renderStage(); }
    const el = this.itemEl(item.id);
    if (!el || !(item.points || []).length) return;
    this.select([item.id]);
    const layer = h('div', { class: 'node-layer' });
    el.append(layer);
    el.classList.add('editing-nodes');
    let chosen = -1;
    const redraw = () => {
      const svg = el.querySelector('svg.slide-shape');
      if (svg) svg.replaceWith(shapeSvg(item));
      put(layer, item.points.map((p, i) => {
        const node = h('div', { class: 'node' + (i === chosen ? ' chosen' : ''), 'data-node': i, style: { left: p[0] * 100 + '%', top: p[1] * 100 + '%', width: 9 / this.scale + 'px', height: 9 / this.scale + 'px', borderWidth: 1 / this.scale + 'px' } });
        node.addEventListener('pointerdown', (e) => {
          e.preventDefault(); e.stopPropagation();
          chosen = i; redraw();
          const move = (ev) => { const q = this.pointToSlide(ev); item.points[i] = [Math.round((q.x - item.x) / item.w * 10000) / 10000, Math.round((q.y - item.y) / item.h * 10000) / 10000]; redraw(); };
          const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); this.fitPath(item); this.commit(); redraw(); };
          window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
        });
        return node;
      }));
    };
    const add = (e) => {
      if (e.target.closest('.node')) return;
      e.preventDefault(); e.stopPropagation();
      const q = this.pointToSlide(e);
      const p = [(q.x - item.x) / item.w, (q.y - item.y) / item.h];
      let best = 0; let bestD = Infinity;
      const n = item.points.length;
      for (let i = 0; i < (item.closed ? n : n - 1); i += 1) {
        const a = item.points[i]; const b = item.points[(i + 1) % n];
        const d = segmentDistance(p, a, b);
        if (d < bestD) { bestD = d; best = i; }
      }
      item.points.splice(best + 1, 0, [Math.round(p[0] * 10000) / 10000, Math.round(p[1] * 10000) / 10000]);
      chosen = best + 1;
      this.commit(); redraw();
    };
    const key = (e) => {
      if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); this.endNodes(); }
      else if ((e.key === 'Delete' || e.key === 'Backspace') && chosen >= 0 && item.points.length > 2) { e.preventDefault(); e.stopPropagation(); item.points.splice(chosen, 1); chosen = -1; this.fitPath(item); this.commit(); redraw(); }
    };
    el.addEventListener('dblclick', add, true);
    document.addEventListener('keydown', key, true);
    this.nodes = { el, layer, key, add };
    redraw();
    put(this.statusEl, 'Points: drag to move; double-click the line to add; Delete removes the chosen point; Esc ends.');
  };

  // after a point moved: the box follows the points again (they stay fractions of it)
  P.fitPath = function (item) {
    const abs = item.points.map((p) => [item.x + p[0] * item.w, item.y + p[1] * item.h]);
    const xs = abs.map((p) => p[0]); const ys = abs.map((p) => p[1]);
    const x = Math.min(...xs); const y = Math.min(...ys); const w = Math.max(4, Math.max(...xs) - x); const hh = Math.max(4, Math.max(...ys) - y);
    Object.assign(item, { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100, w: Math.round(w * 100) / 100, h: Math.round(hh * 100) / 100 });
    item.points = abs.map((p) => [Math.round((p[0] - x) / w * 10000) / 10000, Math.round((p[1] - y) / hh * 10000) / 10000]);
    this.placeEl(item);
  };

  P.endNodes = function () {
    if (!this.nodes) return;
    this.nodes.layer.remove();
    this.nodes.el.classList.remove('editing-nodes');
    this.nodes.el.removeEventListener('dblclick', this.nodes.add, true);
    document.removeEventListener('keydown', this.nodes.key, true);
    this.nodes = null;
    if (this.statusEl && this.deck) put(this.statusEl, `Slide ${this.index + 1} of ${this.slides().length}`);
    this.renderStage();
  };

  // ------------------------------------------------------------------ exports of one page
  // the part of the page that holds something (what a saved asset is trimmed to)
  P.contentBox = function () {
    const items = this.slide().items.filter((i) => !i.hidden && !((i.type === 'image' || i.type === 'gif') && !i.src));
    const [sw, sh] = this.size();
    if (!items.length) return null;
    const grow = (i) => { const r = (i.rotation || 0) * Math.PI / 180; const w = Math.abs(i.w * Math.cos(r)) + Math.abs(i.h * Math.sin(r)); const hh = Math.abs(i.w * Math.sin(r)) + Math.abs(i.h * Math.cos(r));
      const pad = (+i.line_width || 0) / 2 + (i.type === 'shape' && ['line', 'arrow', 'path'].includes(i.shape) ? Math.max(2, +i.line_width || 3) : 0);
      return { x: i.x + i.w / 2 - w / 2 - pad, y: i.y + i.h / 2 - hh / 2 - pad, w: w + 2 * pad, h: hh + 2 * pad }; };
    const b = boundsOf(items.map(grow));
    const x = Math.max(0, Math.floor(b.x)); const y = Math.max(0, Math.floor(b.y));
    const w = Math.min(sw, Math.ceil(b.x + b.w)) - x; const hh = Math.min(sh, Math.ceil(b.y + b.h)) - y;
    return w > 1 && hh > 1 ? { x, y, w, h: hh } : null;
  };

  P.pageCanvas = function (index, width) { return slideCanvas(this.deck, index, this.path, width); };
  P.pageSvg = function (index) { return slideSvg(this.deck, index, this.path); };

  P.exportSvg = async function () {
    await this.save();
    try {
      await saveAs(`${this.title()}${this.slides().length > 1 ? ' ' + (this.index + 1) : ''}.svg`, 'image/svg+xml', async () => new Blob([await this.pageSvg(this.index)], { type: 'image/svg+xml' }), { pickFirst: true });
    } catch (e) { toast(e.message, 'error'); }
  };

  P.showFonts = function () { return fontsDialog(deckFamilies(this.deck), () => this.loadFonts(true)); };

  // ------------------------------------------------------------------ the asset studio
  P.enterStudio = async function (info) {
    await this.save();
    if (!this.studio) this.returnTo = { path: this.path, index: this.index };
    this.studio = info;
    this.index = 0;
    try { await this.openDeck(info.path); }
    catch (e) { this.studio = null; toast(e.message, 'error'); if (this.returnTo) await this.openDeck(this.returnTo.path, true).catch(() => {}); return; }
    toast(info.edit ? 'Editing a copy: the original stays unless you untick “Keep original” when saving' : 'The asset studio: draw, then Save asset');
  };

  P.leaveStudio = async function (placed = null) {
    await this.save();
    const back = this.returnTo;
    this.studio = null;
    this.returnTo = null;
    if (!back || !back.path) { if (this.hooks.poster) this.hooks.poster.back(); else this.welcome(); return; }
    this.index = back.index || 0;
    await this.openDeck(back.path, true).catch(() => {});
    if (placed) {
      const { insertAsset } = await import('./assets.js');
      await insertAsset(this, placed);
    }
  };

  P.saveStudio = async function () {
    const entry = await saveStudioDialog(this);
    if (!entry) return;
    const where = await dialog('Saved', h('p', {}, entry.replaced ? `“${entry.name}” was replaced by your new version.` : `“${entry.name}” is in your assets${this.studio.edit ? '; the original is unchanged' : ''}.`),
      [{ label: 'Keep drawing', value: () => 'stay' }, { label: 'Back to my page', value: () => 'back' }, { label: 'Place it on my page', kind: 'primary', value: () => 'place' }]);
    if (where === 'back') await this.leaveStudio();
    else if (where === 'place') await this.leaveStudio(entry);
  };
}

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// fewer points for a hand-drawn line: one every `step` units of the page at most
function thin(points, step) {
  if (points.length < 3) return points;
  const out = [points[0]];
  for (const p of points.slice(1, -1)) { const q = out[out.length - 1]; if (Math.hypot(p[0] - q[0], p[1] - q[1]) >= step * 3) out.push(p); }
  out.push(points[points.length - 1]);
  return out;
}

function segmentDistance(p, a, b) {
  const dx = b[0] - a[0]; const dy = b[1] - a[1];
  const len = dx * dx + dy * dy;
  const t = len ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len)) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}
