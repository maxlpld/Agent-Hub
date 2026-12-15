// 0.22: what the Presentations and Poster editors can place on a page beyond text, pictures and shapes.
//   Scientific Graphics   the kit that comes with Mona (it works offline): symbols with filled and outline variants,
//                         surface frames (a pastel lattice with the place of the scan), ready-made blocks and pages
//   Assets                the user's own library: pictures and SVG files, drawings made in the studio, SVG files and
//                         pages kept as templates; import and export as a bundle to back up, share or move
//   Colour favourites     the Scientific Graphics palette, preloaded, and the user's own colours, in every colour
//                         control of the document editors
// Everything placed on a page is copied into the deck's own media by the engine, so a deck stays complete when it is
// saved, duplicated, exported as a .zip or opened elsewhere.
import { api } from './api.js';
import { h, icon, button, toast, menu, confirmDialog, promptDialog, popover, put, dialog } from './ui.js';
import { pickFiles } from './latex.js';
import { saveAs } from './save.js';

const A = '/api/v1/docs/assets';
const qs = (o) => '?' + new URLSearchParams(o).toString();

// ================================================================== the library (one copy per window)
export const library = {
  data: null,
  pending: null,
  thumbs: new Map(),
  async load(force = false) {
    if (force) { this.data = null; this.pending = null; }
    if (this.data) return this.data;
    if (!this.pending) this.pending = api.get(A).then((d) => { this.data = d; return d; }).finally(() => { this.pending = null; });
    return this.pending;
  },
  // the picture of an asset as an address an <img> can show
  thumb(id) {
    if (!this.thumbs.has(id)) {
      const p = api.request('GET', `${A}/file${qs({ id })}`, undefined, { raw: true }).then((r) => r.blob()).then((b) => URL.createObjectURL(b));
      p.catch(() => this.thumbs.delete(id));
      this.thumbs.set(id, p);
    }
    return this.thumbs.get(id);
  },
  forget(id) { this.thumbs.delete(id); },
  colours() { return (this.data && this.data.colours) || []; },
};

// ================================================================== a sheet: a dialog that stays open while you browse
function sheet(title, body, { wide = true, onclose = null } = {}) {
  const prev = document.activeElement;
  const close = () => { overlay.remove(); if (prev && prev.focus) prev.focus(); if (onclose) onclose(); };
  const box = h('div', { class: 'dialog' + (wide ? ' wide asset-sheet' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
    h('div', { class: 'dialog-head' }, h('h2', {}, title), button('Close', { icon: 'close', iconOnly: true, kind: 'ghost', onclick: () => close() })),
    h('div', { class: 'dialog-body' }, body));
  const overlay = h('div', { class: 'overlay', onclick: (e) => { if (e.target === overlay) close(); } }, box);
  overlay.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  document.body.append(overlay);
  return { el: box, close };
}

function lazyImage(id, alt) {
  const img = h('img', { alt, loading: 'lazy', draggable: 'false' });
  const show = () => library.thumb(id).then((u) => { img.src = u; }).catch(() => { img.alt = 'Missing'; });
  if (typeof IntersectionObserver === 'undefined') show();
  else {
    const io = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) { io.disconnect(); show(); } }, { rootMargin: '200px' });
    io.observe(img);
  }
  return img;
}

// arrow keys move between the cells of a grid, as in a menu
function gridKeys(root) {
  root.addEventListener('keydown', (e) => {
    if (!['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].includes(e.key) || !e.target.classList || !e.target.classList.contains('asset-cell')) return;
    const cells = [...root.querySelectorAll('.asset-cell')];
    const i = cells.indexOf(e.target);
    let j = i;
    if (e.key === 'ArrowRight') j = i + 1; else if (e.key === 'ArrowLeft') j = i - 1;
    else {
      const x = e.target.getBoundingClientRect().left; const y = e.target.getBoundingClientRect().top;
      const rows = cells.filter((c) => Math.abs(c.getBoundingClientRect().left - x) < 4);
      const k = rows.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1);
      j = rows[k] ? cells.indexOf(rows[k]) : i;
      void y;
    }
    if (cells[j]) { e.preventDefault(); cells[j].focus(); }
  });
}

const matches = (query, ...texts) => {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = texts.join(' ').toLowerCase().replace(/[⁺]/g, '+').replace(/[⁻]/g, '-');
  return words.every((w) => hay.includes(w.replace(/[⁺]/g, '+').replace(/[⁻]/g, '-')));
};

// a small drawing of a ready-made block or page: where its text, picture boxes and symbols go
function layoutPreview(layout) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `0 0 ${layout.w} ${layout.h}`);
  svg.setAttribute('class', 'layout-preview');
  svg.setAttribute('role', 'img');
  const el = (tag, attrs) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); svg.append(e); return e; };
  el('rect', { x: 0, y: 0, width: layout.w, height: layout.h, fill: '#FFFFFF', stroke: '#D5DDE2', 'stroke-width': Math.max(1, layout.w / 300) });
  for (const i of layout.items) {
    if (i.k === 'fig') el('rect', { x: i.x, y: i.y, width: i.w, height: i.h, rx: i.r || 0, fill: '#EBF6F4', stroke: '#89DACC', 'stroke-width': Math.max(1, layout.w / 400), 'stroke-dasharray': `${layout.w / 100} ${layout.w / 150}` });
    else if (i.k === 'rect') el('rect', { x: i.x, y: i.y, width: i.w, height: i.h, rx: i.r || 0, fill: i.c || '#EBF6F4' });
    else if (i.k === 'badge') el('circle', { cx: i.x + i.w / 2, cy: i.y + i.h / 2, r: i.w / 2, fill: '#006D70' });
    else if (i.k === 'text') {
      const t = el('text', { x: i.x, y: i.y + i.s * 0.95, 'font-size': i.s, 'font-family': 'Arial, sans-serif', 'font-weight': i.bold ? 700 : 400, fill: i.c || '#182E39' });
      t.textContent = i.t;
    }
  }
  return svg;
}

// ================================================================== placing things on the page
async function place(view, id) {
  await view.save();                                    // the deck's folder and its media are on the engine
  return api.post(`${A}/place`, { path: view.path, id });
}

export async function insertSymbol(view, symbol, offset = 0) {
  let r;
  try { r = await place(view, 'symbol:' + symbol.id); } catch (e) { toast(e.message, 'error'); return null; }
  const [sw, sh] = view.size();
  const ratio = (r.w || 1) / (r.h || 1);
  const hh = Math.round(Math.min(sw, sh) * 0.13);
  const w = hh * ratio;
  return view.add(view.makeItem('image', (sw - w) / 2 + offset, (sh - hh) / 2 + offset, w, hh, { src: r.src, name: symbol.label }));
}

export async function insertAsset(view, asset) {
  let r;
  try { r = await place(view, asset.id); } catch (e) { toast(e.message, 'error'); return null; }
  const [sw, sh] = view.size();
  const s = Math.min(sw * 0.5 / (r.w || 1), sh * 0.5 / (r.h || 1));
  const w = (r.w || 100) * s; const hh = (r.h || 100) * s;
  return view.add(view.makeItem(r.kind === 'gif' ? 'gif' : 'image', (sw - w) / 2, (sh - hh) / 2, w, hh, { src: r.src, name: asset.name }));
}

// a ready-made block, a full page or a surface frame ("frame:<surface id>"): native items made by the engine
export async function insertLayout(view, id, { mode = '', newPage = false } = {}) {
  await view.save();
  if (newPage) view.newSlide('blank');
  let r;
  try { r = await api.post(`${A}/layout`, { path: view.path, id, mode }); } catch (e) { toast(e.message, 'error'); return null; }
  view.addItems(r.items, r.name);
  return r;
}

export async function pageBackground(view, surface, everyPage = false) {
  let r;
  try { r = await place(view, 'surface:' + surface.id); } catch (e) { toast(e.message, 'error'); return; }
  if (everyPage) view.themeProp('background_image', r.src);
  else { view.slide().background_image = r.src; view.commit(); view.renderStage(); view.refreshThumb(); view.renderProps(); }
  toast(everyPage ? `${surface.label} is behind every page` : `${surface.label} is behind this page (what was on it stays)`);
}

// ================================================================== Scientific Graphics
const TABS = [['symbols', 'Symbols'], ['surfaces', 'Surfaces'], ['blocks', 'Blocks'], ['pages', 'Pages']];

export class GraphicsPicker {
  constructor(view) {
    this.view = view;
    this.tab = 'symbols';
    this.variant = 'filled';
    this.query = '';
    this.surface = null;
    this.keepOpen = false;
  }

  async open(tab = '') {
    if (tab) this.tab = tab;
    let data;
    try { data = await library.load(); } catch (e) { toast(e.message, 'error'); return; }
    this.kit = data.kit;
    if (!this.surface) this.surface = this.kit.surfaces.find((s) => s.id === 'ag-111') || this.kit.surfaces[0] || null;
    this.search = h('input', { type: 'search', class: 'asset-search', placeholder: 'Search by name: sputtering, STM, Ag(111) …', 'aria-label': 'Search Scientific Graphics', value: this.query });
    this.search.addEventListener('input', () => { this.query = this.search.value; this.render(); });
    this.tabsEl = h('div', { class: 'seg', role: 'tablist' });
    this.toolsEl = h('div', { class: 'row tight asset-tools' });
    this.bodyEl = h('div', { class: 'asset-body' });
    gridKeys(this.bodyEl);
    const keep = h('label', { class: 'check small-text', title: 'Insert several in a row' }, h('input', { type: 'checkbox', checked: this.keepOpen, onchange: (e) => { this.keepOpen = e.target.checked; } }), ' Keep open');
    this.sheet = sheet('Scientific Graphics', h('div', { class: 'asset-picker' }, h('div', { class: 'asset-head' }, this.tabsEl, this.search, this.toolsEl, h('span', { class: 'grow' }), keep), this.bodyEl));
    this.render();
    this.search.focus();
  }

  done() { if (!this.keepOpen && this.sheet) this.sheet.close(); this.view.stageEl.focus({ preventScroll: true }); }

  render() {
    put(this.tabsEl, TABS.map(([k, l]) => button(l, { kind: this.tab === k ? 'small active' : 'small', onclick: () => { this.tab = k; this.query = ''; this.search.value = ''; this.render(); } })));
    this.tabsEl.querySelectorAll('button').forEach((b, i) => { b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(TABS[i][0] === this.tab)); });
    put(this.toolsEl);
    if (this.tab === 'symbols') this.symbols();
    else if (this.tab === 'surfaces') this.surfaces();
    else this.layouts(this.tab === 'blocks' ? 'block' : 'page');
  }

  cell(label, picture, onclick, extra = {}) {
    const b = h('button', Object.assign({ type: 'button', class: 'asset-cell', title: extra.title || label, 'aria-label': label, onclick }, extra.attrs || {}),
      h('span', { class: 'asset-thumb' + (extra.thumbClass ? ' ' + extra.thumbClass : '') }, picture), h('span', { class: 'asset-name' }, label));
    if (extra.oncontext) b.addEventListener('contextmenu', (e) => { e.preventDefault(); extra.oncontext(b); });
    return b;
  }

  symbols() {
    put(this.toolsEl, h('div', { class: 'seg', role: 'group', 'aria-label': 'Variant' }, [['filled', 'Filled'], ['outline', 'Outline']].map(([k, l]) =>
      button(l, { kind: this.variant === k ? 'small active' : 'small', title: k === 'filled' ? 'Filled symbols' : 'Outline symbols', onclick: () => { this.variant = k; this.render(); } }))));
    // a symbol without the chosen variant (a label, an arrow, a panel letter) is shown as it is
    const wanted = this.kit.symbols.filter((s) => s.variant === this.variant || (!s.pair && this.variant === 'outline'));
    const found = wanted.filter((s) => matches(this.query, s.label, s.id, s.group, s.keywords || '', s.variant));
    const groups = [];
    for (const s of found) { let g = groups.find((x) => x.name === s.group); if (!g) { g = { name: s.group, items: [] }; groups.push(g); } g.items.push(s); }
    let n = 0;
    put(this.bodyEl, groups.length ? groups.map((g) => h('section', { class: 'asset-group' }, h('h3', {}, g.name),
      h('div', { class: 'asset-grid' }, g.items.map((s) => this.cell(s.label, lazyImage('symbol:' + s.id, s.label), async () => {
        const item = await insertSymbol(this.view, s, this.keepOpen ? (n++ % 6) * 14 : 0);
        if (item) { toast(`${s.label} is on the page`); this.done(); }
      }, { title: `${s.label} · ${s.variant}${s.keywords ? ' · ' + s.keywords : ''}`, attrs: { 'data-symbol': s.id },
        oncontext: (b) => menu(b, [{ label: 'Insert', icon: 'plus', onclick: () => b.click() },
          { label: 'Edit a copy in the studio…', icon: 'edit', onclick: () => { this.sheet.close(); openStudio(this.view, { edit: 'symbol:' + s.id }); } }]) })))))
      : h('p', { class: 'muted pad' }, `No symbol matches “${this.query}”.`));
  }

  surfaces() {
    const k = this.kit;
    const materials = [...new Set(k.surfaces.map((s) => s.material))];
    const found = k.surfaces.filter((s) => matches(this.query, s.label, s.material, s.face, s.description, s.id));
    if (found.length && !found.includes(this.surface)) this.surface = found[0];
    const s = this.surface;
    const material = h('select', { 'aria-label': 'Material' }, materials.map((m) => h('option', { value: m, selected: s && s.material === m }, m)));
    material.addEventListener('change', () => { this.query = ''; this.search.value = ''; this.surface = k.surfaces.find((x) => x.material === material.value); this.render(); });
    const faces = k.surfaces.filter((x) => s && x.material === s.material);
    const face = h('select', { 'aria-label': 'Face' }, faces.map((x) => h('option', { value: x.id, selected: s && x.id === s.id }, x.face)));
    face.addEventListener('change', () => { this.surface = k.surfaces.find((x) => x.id === face.value); this.render(); });
    put(this.toolsEl, h('label', { class: 'small-text muted' }, 'Material '), material, h('label', { class: 'small-text muted' }, 'Face '), face);
    const bg = button('Use as page background', { kind: 'small', icon: 'chevron-down', title: 'The lattice behind the page; what is on the page stays', onclick: (e) => menu(e.currentTarget, [
      { label: 'This page', onclick: async () => { await pageBackground(this.view, s, false); this.done(); } },
      { label: 'Every page', onclick: async () => { await pageBackground(this.view, s, true); this.done(); } }]) });
    const detail = s ? h('aside', { class: 'surface-detail' },
      h('div', { class: 'surface-preview' }, lazyImage('surface:' + s.id, s.label + ' lattice')),
      h('h3', {}, s.label), h('p', { class: 'small-text' }, `${s.material} ${s.face}`), h('p', { class: 'muted small-text' }, s.description),
      h('p', { class: 'muted small-text' }, 'A schematic of the ideal top layer: no reconstruction, defects, thermal expansion or instrument contrast is implied. Colours and sizes are illustrative.'
        + (/termination/.test(s.face) ? ' A (111) salt face is an ideal polar termination: choose it only when it suits your sample.' : '')),
      h('div', { class: 'row' }, button('Insert frame', { kind: 'primary', icon: 'plus', title: 'The lattice with an empty picture box for your scan, a label and the acquisition settings, as one group',
        onclick: async () => { const r = await insertLayout(this.view, 'frame:' + s.id); if (r) { toast(`${s.label} frame is on the page: add your scan`); this.done(); } } }), bg)) : null;
    put(this.bodyEl, h('div', { class: 'surface-pane' },
      h('div', { class: 'asset-grid surfaces' }, found.length ? found.map((x) => this.cell(x.label, lazyImage('surface:' + x.id, x.label), () => { this.surface = x; this.render(); },
        { title: `${x.label} · ${x.description}`, thumbClass: x === s ? 'chosen' : '', attrs: { 'data-surface': x.id, 'aria-pressed': String(x === s) } }))
        : h('p', { class: 'muted pad' }, `No surface matches “${this.query}”.`)), detail));
  }

  layouts(kind) {
    const poster = !!this.view.hooks.poster || this.view.isPoster();
    const list = this.kit.layouts.filter((l) => (kind === 'block' ? l.kind === 'block' : l.kind !== 'block') && matches(this.query, l.name, l.id, l.kind));
    const act = (l, b) => {
      if (kind === 'block') { this.insert(l, 'block'); return; }
      menu(b, [
        poster ? null : { label: 'Add as a new page', icon: 'plus', onclick: () => this.insert(l, 'page', true) },
        { label: 'Place on this page (what is there stays)', onclick: () => this.insert(l, poster && l.kind === 'poster' ? 'page' : 'block') },
      ]);
    };
    put(this.bodyEl, h('p', { class: 'muted small-text pad' }, kind === 'block'
      ? 'A block is placed on the page you are on, as one group of native text boxes, picture boxes and symbols. What is already on the page stays.'
      : 'Full pages. They are also in the template lists: New presentation › Scientific Graphics, and the poster templates of the Poster page.'),
    h('div', { class: 'asset-grid layouts' }, list.length ? list.map((l) => {
      const b = this.cell(l.name, layoutPreview(l), () => act(l, b), { attrs: { 'data-layout': l.id }, title: l.name + (l.kind === 'poster' ? ' (A0 portrait)' : '') });
      return b;
    }) : h('p', { class: 'muted pad' }, `Nothing matches “${this.query}”.`)));
  }

  async insert(layout, mode, newPage = false) {
    const r = await insertLayout(this.view, layout.id, { mode, newPage });
    if (r) { toast(`${layout.name} is on the page`); this.done(); }
  }
}

// ================================================================== the user's assets and templates
export class AssetBrowser {
  constructor(view) { this.view = view; this.tab = 'assets'; this.query = ''; this.selected = new Set(); }

  async open(tab = '') {
    if (tab) this.tab = tab;
    this.search = h('input', { type: 'search', class: 'asset-search', placeholder: 'Search your assets', 'aria-label': 'Search your assets', value: this.query });
    this.search.addEventListener('input', () => { this.query = this.search.value; this.render(); });
    this.tabsEl = h('div', { class: 'seg', role: 'tablist' });
    this.bodyEl = h('div', { class: 'asset-body' });
    this.barEl = h('div', { class: 'row tight asset-tools' });
    gridKeys(this.bodyEl);
    this.sheet = sheet('Assets', h('div', { class: 'asset-picker' }, h('div', { class: 'asset-head' }, this.tabsEl, this.search, h('span', { class: 'grow' }), this.barEl), this.bodyEl));
    await this.reload();
  }

  async reload() {
    try { this.data = await library.load(true); } catch (e) { toast(e.message, 'error'); return; }
    this.render();
  }

  render() {
    const tabs = [['assets', 'My assets'], ['templates', 'Templates']];
    put(this.tabsEl, tabs.map(([k, l]) => button(l, { kind: this.tab === k ? 'small active' : 'small', onclick: () => { this.tab = k; this.selected.clear(); this.render(); } })));
    put(this.barEl,
      this.tab === 'assets' ? button('Create asset', { kind: 'small primary', icon: 'pen', title: 'Draw a new asset in the studio', onclick: () => this.create() }) : null,
      this.tab === 'templates' ? button('Save this page', { kind: 'small primary', icon: 'template', title: 'Keep the page you are on as a reusable template', onclick: () => this.savePage() }) : null,
      button('Import…', { kind: 'small', icon: 'import', title: this.tab === 'assets' ? 'Pictures (SVG, PNG, JPEG, WebP, GIF), an asset bundle, or a .zip of pictures' : 'An SVG file kept as a template, or an asset bundle', onclick: () => this.importFiles() }),
      button(this.selected.size ? `Export ${this.selected.size}…` : 'Export all…', { kind: 'small', icon: 'export', title: 'A bundle (.zip) to back up, share with a colleague or import into another Mona', onclick: () => this.exportBundle() }));
    const all = (this.data.library || []).filter((a) => (this.tab === 'assets' ? a.kind === 'asset' : a.kind !== 'asset') && matches(this.query, a.name, a.group || '', (a.tags || []).join(' ')));
    if (!all.length) {
      put(this.bodyEl, h('div', { class: 'empty pad' }, h('p', { class: 'muted' }, this.query ? `Nothing matches “${this.query}”.` : (this.tab === 'assets'
        ? 'No asset of your own yet. Create one in the studio, or import pictures, a bundle, or the .zip of a graphics kit.'
        : 'No template yet. Import an SVG file as a template, or save the page you are on.'))));
      return;
    }
    const groups = [];
    for (const a of all) { const name = a.group || 'My assets'; let g = groups.find((x) => x.name === name); if (!g) { g = { name, items: [] }; groups.push(g); } g.items.push(a); }
    put(this.bodyEl, groups.map((g) => h('section', { class: 'asset-group' }, h('h3', {}, g.name), h('div', { class: 'asset-grid' }, g.items.map((a) => this.assetCell(a))))));
  }

  assetCell(a) {
    const picture = a.kind === 'page' ? h('span', { class: 'page-thumb' }, icon('slides'), h('small', {}, `${Math.round(a.w)} × ${Math.round(a.h)}`)) : lazyImage(a.id, a.name);
    const cell = h('div', { class: 'asset-cell-wrap' + (this.selected.has(a.id) ? ' selected' : '') });
    const main = h('button', { type: 'button', class: 'asset-cell', title: a.kind === 'asset' ? `Place “${a.name}” on the page` : `Use “${a.name}”`, 'aria-label': a.name, 'data-asset': a.id,
      onclick: (e) => { if (e.shiftKey || e.ctrlKey || e.metaKey) { this.toggle(a.id); return; } this.use(a, main); } },
    h('span', { class: 'asset-thumb' }, picture), h('span', { class: 'asset-name' }, a.name));
    const more = button('More', { icon: 'more', iconOnly: true, kind: 'ghost small asset-more', onclick: () => this.more(a, more) });
    main.addEventListener('contextmenu', (e) => { e.preventDefault(); this.more(a, main); });
    cell.append(main, more);
    return cell;
  }

  toggle(id) { if (this.selected.has(id)) this.selected.delete(id); else this.selected.add(id); this.render(); }

  async use(a, anchor) {
    if (a.kind === 'asset') { const item = await insertAsset(this.view, a); if (item) { toast(`${a.name} is on the page`); this.sheet.close(); } return; }
    const poster = !!this.view.hooks.poster || this.view.isPoster();
    if (a.kind === 'page') {
      menu(anchor, [
        poster ? null : { label: 'New page from this template', icon: 'plus', onclick: () => this.usePage(a, true) },
        { label: 'Place on this page (what is there stays)', onclick: () => this.usePage(a, false) }]);
      return;
    }
    menu(anchor, [                                         // an SVG file kept as a template
      poster ? null : { label: 'New page with this template', icon: 'plus', onclick: () => this.useSvg(a, 'new') },
      { label: 'Place on this page', onclick: () => this.useSvg(a, 'place') },
      { label: 'Use as the background of this page', onclick: () => this.useSvg(a, 'background') }]);
  }

  async usePage(a, newPage) {
    await this.view.save();
    let r;
    try { r = await api.get(`${A}/page${qs({ path: this.view.path, id: a.id })}`); } catch (e) { toast(e.message, 'error'); return; }
    if (newPage) this.view.addSlide(r.slide);
    else this.view.addItems(r.slide.items, a.name, true);
    this.sheet.close();
    toast(newPage ? `New page from “${a.name}”` : `“${a.name}” is on the page`);
  }

  async useSvg(a, how) {
    if (how === 'new') this.view.newSlide('blank');
    let r;
    try { r = await place(this.view, a.id); } catch (e) { toast(e.message, 'error'); return; }
    const [sw, sh] = this.view.size();
    if (how === 'background') { const s = this.view.slide(); s.background_image = r.src; s.background_fit = 'contain'; this.view.commit(); this.view.renderStage(); this.view.refreshThumb(); }
    else {
      const k = Math.min(sw / (r.w || 1), sh / (r.h || 1)) * (how === 'new' ? 1 : 0.7);
      const w = (r.w || 100) * k; const hh = (r.h || 100) * k;
      this.view.add(this.view.makeItem('image', (sw - w) / 2, (sh - hh) / 2, w, hh, { src: r.src, name: a.name }));
    }
    this.sheet.close();
  }

  more(a, anchor) {
    menu(anchor, [
      a.kind !== 'page' ? { label: 'Edit…', icon: 'edit', onclick: () => { this.sheet.close(); openStudio(this.view, { edit: a.id }); } } : null,
      { label: 'Rename…', icon: 'rename', onclick: async () => { const name = await promptDialog('Rename', 'Name', a.name); if (name) { await api.patch(`${A}/item`, { id: a.id, name }); await this.reload(); } } },
      { label: 'Move to a group…', icon: 'folder', onclick: async () => { const group = await promptDialog('Group', 'Group name', a.group || ''); if (group) { await api.patch(`${A}/item`, { id: a.id, group }); await this.reload(); } } },
      a.kind !== 'page' ? { label: 'Duplicate', icon: 'copy', onclick: async () => { try { await api.post(`${A}/duplicate`, { id: a.id }); await this.reload(); } catch (e) { toast(e.message, 'error'); } } } : null,
      a.kind !== 'page' ? { label: 'Download…', icon: 'download', onclick: () => this.download(a) } : null,
      { label: this.selected.has(a.id) ? 'Remove from the export' : 'Choose for export', icon: 'check', onclick: () => this.toggle(a.id) },
      '-',
      { label: 'Delete', icon: 'trash', danger: true, onclick: async () => {
        if (!await confirmDialog('Delete', `Delete “${a.name}” from your library? Pages that already use it keep their own copy.`, 'Delete', 'danger solid')) return;
        try { await api.del(`${A}/item${qs({ id: a.id })}`); library.forget(a.id); this.selected.delete(a.id); await this.reload(); } catch (e) { toast(e.message, 'error'); }
      } },
    ]);
  }

  async download(a) {
    const ext = (a.file.match(/\.[a-z0-9]+$/i) || ['.svg'])[0];
    try { await saveAs(a.name + ext, ext === '.svg' ? 'image/svg+xml' : 'application/octet-stream', async () => (await api.request('GET', `${A}/file${qs({ id: a.id })}`, undefined, { raw: true })).blob(), { pickFirst: true }); }
    catch (e) { toast(e.message, 'error'); }
  }

  create() { this.sheet.close(); openStudio(this.view, {}); }

  async savePage() {
    const name = await promptDialog('Save this page as a template', 'Template name', this.view.title());
    if (!name) return;
    await this.view.savePageTemplate(name);
    await this.reload();
  }

  async importFiles() {
    const template = this.tab === 'templates';
    const files = await pickFiles(template ? '.svg,.zip' : '.svg,.png,.jpg,.jpeg,.webp,.gif,.zip', true);
    let added = 0; let skipped = 0;
    for (const file of files) {
      try {
        if (/\.zip$/i.test(file.name)) {
          const r = await api.request('POST', `${A}/import${qs({ name: file.name })}`, file);
          added += (r.added || []).length; skipped += r.skipped || 0;
          if (r.favourites) toast(`${r.favourites} colours added to My colours`);
        } else { await api.request('POST', `${A}/add${qs({ name: file.name, kind: template ? 'template' : 'asset' })}`, file); added += 1; }
      } catch (e) { toast(`${file.name}: ${e.message}`, 'error'); }
    }
    if (files.length) { toast(added ? `${added} imported${skipped ? `, ${skipped} skipped` : ''}` : 'Nothing was imported'); await this.reload(); }
  }

  async exportBundle() {
    const ids = [...this.selected];
    try { await saveAs('Mona assets.zip', 'application/zip', async () => (await api.request('POST', `${A}/export`, { ids }, { raw: true })).blob(), { pickFirst: true }); }
    catch (e) { toast(e.message, 'error'); }
  }
}

// ================================================================== the studio: draw a new asset, or edit one
// Edit duplicates by default: the original stays unless "Keep original" is unchecked when saving.
export async function openStudio(view, { edit = '' } = {}) {
  let name = '';
  let size = [512, 512];
  if (!edit) {
    const nameIn = h('input', { type: 'text', placeholder: 'Asset name', 'aria-label': 'Asset name' });
    const w = h('input', { type: 'number', min: 16, max: 8000, value: 512, 'aria-label': 'Width' });
    const hh = h('input', { type: 'number', min: 16, max: 8000, value: 512, 'aria-label': 'Height' });
    const ok = await dialog('Create asset', h('div', { class: 'form' }, h('label', { class: 'field' }, h('span', {}, 'Name'), nameIn),
      h('div', { class: 'row' }, h('label', { class: 'field' }, h('span', {}, 'Width (px)'), w), h('label', { class: 'field' }, h('span', {}, 'Height (px)'), hh)),
      h('p', { class: 'muted small-text' }, 'The studio is this editor on a canvas of its own: shapes, paths, text, pictures and layers. The drawing is kept as a vector (SVG) in your assets.')),
    [{ label: 'Cancel' }, { label: 'Open the studio', kind: 'primary', value: () => 'ok' }]);
    if (ok !== 'ok') return;
    name = nameIn.value.trim() || 'Asset';
    size = [+w.value || 512, +hh.value || 512];
  }
  await view.save();
  let r;
  try { r = await api.post(`${A}/studio`, { name, width: size[0], height: size[1], edit }); } catch (e) { toast(e.message, 'error'); return; }
  await view.enterStudio(r);
}

export async function saveStudioDialog(view) {
  const info = view.studio;
  const nameIn = h('input', { type: 'text', value: info.name || view.title(), 'aria-label': 'Asset name' });
  const keep = h('input', { type: 'checkbox', checked: true, disabled: !!info.edit && !info.editable });
  const format = h('select', { 'aria-label': 'Format' }, h('option', { value: 'svg' }, 'Vector (SVG)'), h('option', { value: 'png' }, 'Picture (PNG, transparent)'));
  const trim = h('input', { type: 'checkbox', checked: true });
  const body = h('div', { class: 'form' }, h('label', { class: 'field' }, h('span', {}, 'Name'), nameIn), h('label', { class: 'field' }, h('span', {}, 'Keep as'), format),
    h('label', { class: 'check' }, trim, ' Trim the empty space around the drawing'),
    info.edit ? h('label', { class: 'check' }, keep, ' Keep original') : null,
    info.edit ? h('p', { class: 'muted small-text' }, info.editable
      ? 'Checked: your changes are saved as a new asset and the original stays as it is. Unchecked: the original is replaced.'
      : 'This graphic comes with Mona: your version is always saved as a new asset of your own.') : null);
  const ok = await dialog(info.edit ? 'Save the edited asset' : 'Save asset', body, [{ label: 'Cancel' }, { label: 'Save', kind: 'primary', value: () => 'ok' }]);
  if (ok !== 'ok') return null;
  await view.save();
  let picture;
  try {
    const box = trim.checked ? view.contentBox() : null;
    if (format.value === 'png') {
      const k = Math.max(512, Math.round(view.size()[0] * 2)) / view.size()[0];
      let canvas = await view.pageCanvas(0, Math.round(view.size()[0] * k));
      if (box) {
        const cut = document.createElement('canvas');
        cut.width = Math.max(1, Math.round(box.w * k)); cut.height = Math.max(1, Math.round(box.h * k));
        cut.getContext('2d').drawImage(canvas, -Math.round(box.x * k), -Math.round(box.y * k));
        canvas = cut;
      }
      picture = canvas.toDataURL('image/png');
    } else {
      picture = await view.pageSvg(0);
      if (box) picture = picture.replace(/^<svg ([^>]*?)width="[^"]*" height="[^"]*" viewBox="[^"]*"/, `<svg $1width="${box.w}" height="${box.h}" viewBox="${box.x} ${box.y} ${box.w} ${box.h}"`);
    }
  } catch (e) { toast('The drawing could not be rendered: ' + e.message, 'error'); return null; }
  try {
    const entry = await api.post(`${A}/studio/save`, { path: view.path, picture, name: nameIn.value.trim(), edit: info.edit || '', keep_original: keep.checked });
    library.forget(entry.id);
    await library.load(true);
    return entry;
  } catch (e) { toast(e.message, 'error'); return null; }
}

// ================================================================== colours: favourites in every colour control
function swatch(s, onpick) {
  const b = h('button', { type: 'button', class: 'swatch', style: { background: s.hex }, title: `${s.name}${s.role ? ' · ' + s.role : ''} · ${s.hex}`,
    'aria-label': `${s.name}${s.role ? ', ' + s.role : ''}`, 'data-colour': s.hex, onclick: () => onpick(s.hex) });
  if (/^#(F[0-9A-F]){3}$/i.test(s.hex) || s.hex.toUpperCase() === '#FFFFFF') b.classList.add('light');
  return b;
}

// the favourites next to a colour control: the Scientific Graphics palette, the user's colours, the theme's colours
export async function swatchPopover(anchor, { value = '', onpick, theme = null }) {
  let data;
  try { data = await library.load(); } catch { data = { colours: [] }; }
  const content = h('div', { class: 'swatch-pop' });
  let pop = null;
  const pick = (hex) => { if (pop) pop.close(); onpick(hex); };
  const render = () => {
    const groups = (library.colours().length ? library.colours() : data.colours || []).slice();
    if (theme) groups.push({ name: 'This document', swatches: [['Text', theme.text_color], ['Secondary', theme.muted_color], ['Accent', theme.accent_color], ['Background', theme.background_color]]
      .filter(([, c]) => /^#[0-9a-f]{6}$/i.test(c || '')).map(([name, hex]) => ({ name, hex: hex.toUpperCase(), role: '' })) });
    const mine = groups.find((g) => g.preloaded === false);
    const current = /^#[0-9a-f]{6}$/i.test(value || '') ? value.toUpperCase() : '';
    put(content, groups.map((g) => h('div', { class: 'swatch-group' }, h('div', { class: 'swatch-title' }, g.name, g.preloaded ? h('span', { class: 'muted' }, ' · favourites') : null),
      g.swatches.length ? h('div', { class: 'swatch-row' }, g.swatches.map((s) => {
        const b = swatch(s, pick);
        if (g === mine) b.addEventListener('contextmenu', async (e) => { e.preventDefault(); await saveFavourites(mine.swatches.map((x) => x.hex).filter((c) => c !== s.hex)); render(); });
        return b;
      })) : h('div', { class: 'muted small-text' }, g === mine ? 'Add the colour you are using to keep it.' : 'None'))),
    current && mine && !mine.swatches.some((s) => s.hex === current) ? button(`Add ${current} to My colours`, { kind: 'small', icon: 'plus', onclick: async () => { await saveFavourites(mine.swatches.map((x) => x.hex).concat(current)); render(); } }) : null,
    mine && mine.swatches.length ? h('div', { class: 'muted small-text' }, 'Right-click one of your colours to remove it.') : null);
  };
  render();
  pop = popover(anchor, content, { label: 'Favourite colours' });
  pop.classList.add('swatch-popover');
  return pop;
}

async function saveFavourites(colours) {
  try { const r = await api.put(`${A}/favourites`, { colours }); if (library.data) library.data.colours = r.colours; }
  catch (e) { toast(e.message, 'error'); }
}

// A colour control: the system colour box (any colour, hex codes), "none" where it makes sense, and the favourites
export function colourField(value, allowNone, onchange, { theme = null, label = '' } = {}) {
  const input = h('input', { type: 'color', value: /^#[0-9a-f]{6}$/i.test(value || '') ? value : '#000000', 'aria-label': label || 'Colour' });
  let current = value || '';
  input.addEventListener('input', () => { current = input.value; if (noneBox) noneBox.checked = false; onchange(input.value); });
  const noneBox = allowNone ? h('input', { type: 'checkbox', checked: !value, onchange: (e) => { current = e.target.checked ? '' : input.value; onchange(current); } }) : null;
  const fav = button('Favourite colours', { icon: 'palette', iconOnly: true, kind: 'ghost small swatch-btn', onclick: () => swatchPopover(fav, { value: current, theme: typeof theme === 'function' ? theme() : theme,
    onpick: (hex) => { current = hex; input.value = hex; if (noneBox) noneBox.checked = false; onchange(hex); } }) });
  return h('span', { class: 'row tight colour-field' }, input, fav, noneBox ? h('label', { class: 'check small-text' }, noneBox, ' none') : null);
}
