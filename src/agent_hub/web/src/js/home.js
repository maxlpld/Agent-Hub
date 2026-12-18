// 0.24: one start screen for every page where you make things (Code, LaTeX, PDF, Notes, Presentations), in the
// spirit of the Posters page: the ways to start at the top, then every project as a card with a preview, searchable
// and sortable. The same calm layout everywhere, on the computer, the tablet and the phone.
import { api } from './api.js';
import { h, icon, button, put, timeAgo, dialog, toast } from './ui.js';

function load(key) { try { return localStorage.getItem(key) || ''; } catch { return ''; } }
function store(key, value) { try { localStorage.setItem(key, value); } catch {} }

// thumbnails are drawn when their card scrolls into view, two at a time
const queue = [];
let running = 0;
function pump() {
  while (running < 2 && queue.length) {
    const job = queue.shift();
    if (!job.box.isConnected) continue;
    running += 1;
    Promise.resolve().then(() => job.draw(job.box)).catch(() => {}).finally(() => { running -= 1; job.box.classList.add('drawn'); pump(); });
  }
}
const seen = typeof IntersectionObserver !== 'undefined' ? new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    seen.unobserve(e.target);
    const draw = e.target._draw;
    if (draw) { queue.push({ box: e.target, draw }); pump(); }
  }
}, { rootMargin: '200px' }) : null;

function lazyThumb(box, draw) {
  if (!draw) return;
  box._draw = draw;
  if (seen) seen.observe(box); else { queue.push({ box, draw }); pump(); }
}

// ``opts``: { title, sub, menuButton, actions: [nodes], choices: [{title, text, icon, onclick}], heading, items,
//            card(item) → {title, meta, changed (seconds), icon, badge, thumb(box) (async, optional), open(), menu(anchor)},
//            search(item) → text, sorts: [[key, label, compare]], sortKey, empty: {icon, title, text}, after: [nodes],
//            footer: node }
export class Home {
  constructor(opts) {
    this.o = opts;
    this.query = '';
    this.sort = load(opts.sortKey || '') || (opts.sorts && opts.sorts[0] ? opts.sorts[0][0] : '');
  }

  render(container) {
    const o = this.o;
    const top = h('div', { class: 'topbar' }, o.menuButton ? o.menuButton() : null, o.back || null,
      h('div', { class: 'titles' }, h('h1', {}, o.title), o.sub ? h('div', { class: 'sub' }, h('span', { class: 'muted' }, o.sub)) : null),
      h('div', { class: 'row doc-actions' }, o.actions || []));
    const choice = (c) => h('button', { type: 'button', class: 'poster-choice home-choice', onclick: c.onclick, title: c.tip || null },
      icon(c.icon), h('span', { class: 'poster-choice-text' }, h('strong', {}, c.title), h('span', { class: 'muted' }, c.text)),
      icon(c.plus === false ? 'chevron-right' : 'plus', 'poster-choice-plus'));
    this.gridEl = h('div', { class: 'proj-grid' });
    const search = h('input', { type: 'search', placeholder: 'Search', 'aria-label': 'Search ' + (o.heading || 'projects').toLowerCase(), value: this.query,
      oninput: (e) => { this.query = e.target.value.toLowerCase(); this.fill(); } });
    const sort = o.sorts && o.sorts.length > 1 ? h('select', { 'aria-label': 'Sort', onchange: (e) => { this.sort = e.target.value; store(o.sortKey || '', this.sort); this.fill(); } },
      o.sorts.map(([v, l]) => h('option', { value: v, selected: v === this.sort }, l))) : null;
    this.countEl = h('span', { class: 'muted small-text' });
    this.toolsEl = h('span', { class: 'row proj-tools' }, search, sort);
    const body = h('div', { class: 'poster-home proj-home' },
      o.before || null,
      (o.choices || []).length ? h('div', { class: 'poster-choices' }, o.choices.map(choice)) : null,
      o.afterChoices || null,
      h('div', { class: 'poster-head' }, h('h2', {}, o.heading || 'Projects'), this.countEl, h('span', { class: 'spacer' }), this.toolsEl),
      this.gridEl,
      ...(o.after || []),
      o.footer ? h('p', { class: 'muted small-text home-hint' }, o.footer) : null);
    this.el = o.bare ? h('div', { class: 'poster-scroll home-bare' }, body)          // inside a page that has its own top bar
      : h('div', { class: 'doc-page poster-page home-page' }, top, h('div', { class: 'poster-scroll' }, body));
    put(container, this.el);
    this.fill();
    return this.el;
  }

  set(items) { this.o.items = items; this.fill(); }

  fill() {
    const o = this.o;
    const all = o.items || [];
    let list = all.filter((it) => !this.query || (o.search ? o.search(it) : JSON.stringify(it)).toLowerCase().includes(this.query));
    const s = (o.sorts || []).find(([k]) => k === this.sort);
    if (s && s[2]) list = [...list].sort(s[2]);
    this.countEl.textContent = all.length ? String(all.length) : '';
    this.toolsEl.hidden = all.length < 2;
    if (!all.length) {
      const e = o.empty || {};
      put(this.gridEl, h('div', { class: 'poster-empty' }, icon(e.icon || 'folder'), h('p', {}, e.title || 'Nothing here yet.'),
        e.text ? h('p', { class: 'muted' }, e.text) : null));
      return;
    }
    put(this.gridEl, list.length ? list.map((it) => this.card(it)) : h('p', { class: 'muted' }, 'Nothing matches.'));
  }

  card(it) {
    const c = this.o.card(it);
    const thumb = h('div', { class: 'proj-thumb' + (c.thumb ? '' : ' plain') }, h('span', { class: 'proj-thumb-icon' }, icon(c.icon || 'file')));
    lazyThumb(thumb, c.thumb);
    const more = c.menu ? button('More', { icon: 'more', iconOnly: true, kind: 'ghost small proj-more', onclick: (e) => { e.stopPropagation(); c.menu(e.currentTarget); } }) : null;
    const el = h('div', { class: 'proj-card', role: 'button', tabindex: '0', title: c.tip || c.title,
      onclick: () => c.open(), onkeydown: (e) => { if (e.key === 'Enter' && e.target === el) c.open(); },
      oncontextmenu: c.menu ? (e) => { e.preventDefault(); c.menu(el); } : null },
    thumb,
    h('div', { class: 'proj-info' },
      h('div', { class: 'proj-title-row' }, h('span', { class: 'proj-title' }, c.title), c.badge || null, more),
      c.meta ? h('div', { class: 'muted small-text proj-meta' }, c.meta) : null,
      c.changed ? h('div', { class: 'muted small-text' }, 'Changed ' + timeAgo(c.changed)) : null));
    return el;
  }
}

// ---------------------------------------------------------------- thumbnails
// the first page of a PDF (bytes, or the address of an engine route that returns it)
export async function pdfThumb(box, source) {
  const { openPdf } = await import('./pdfreader.js');
  let data = source;
  if (typeof source === 'string') {
    const r = await api.request('GET', source, undefined, { raw: true });
    data = new Uint8Array(await r.arrayBuffer());
  }
  const doc = await openPdf(data, null);
  try {
    const page = await doc.getPage(1);
    const base = page.getViewport({ scale: 1 });
    const width = Math.max(160, box.clientWidth || 240) * Math.min(2, window.devicePixelRatio || 1);
    const vp = page.getViewport({ scale: width / base.width });
    const canvas = h('canvas', { width: Math.round(vp.width), height: Math.round(vp.height), class: 'proj-thumb-page' });
    await page.render({ canvasContext: canvas.getContext('2d'), viewport: vp }).promise;
    put(box, canvas);
  } finally { doc.destroy(); }
}

// a few lines of text, as on a page
export function textThumb(box, text) {
  const t = String(text || '').replace(/^\s{0,3}#{1,6}\s+/gm, '').replace(/\*\*|__|`/g, '').trim();
  if (!t) return;
  put(box, h('div', { class: 'proj-thumb-text' }, t.slice(0, 600)));
}

// a picture
export function imageThumb(box, url) {
  return new Promise((resolve) => {
    const img = h('img', { class: 'proj-thumb-img', alt: '', src: url });
    img.onload = () => { put(box, img); resolve(); };
    img.onerror = () => resolve();
  });
}

export const byChanged = (key = 'modified') => (a, b) => (b[key] || 0) - (a[key] || 0);
export const byName = (key = 'name') => (a, b) => String(a[key] || '').localeCompare(String(b[key] || ''));

// ---------------------------------------------------------------- where a new project goes (0.24)
// A folder of the computer where Mona runs, chosen in a small browser (Settings › General › Default folder gives
// the first one; you can always choose another).
export async function chooseFolder(title = 'Choose a folder', start = '') {
  let at = start || '';
  const list = h('div', { class: 'browse-list' });
  const where = h('div', { class: 'browse-path small-text' });
  let failed = false;
  const show = async (path) => {
    try {
      const r = await api.get('/api/v1/code/browse?path=' + encodeURIComponent(path || ''));
      at = r.path;
      where.textContent = r.path;
      put(list, r.parent ? h('button', { type: 'button', class: 'browse-item', onclick: () => show(r.parent) }, icon('arrow-left'), '..') : null,
        ...r.folders.map((f) => h('button', { type: 'button', class: 'browse-item', onclick: () => show(f.path) }, icon('folder'), f.name)));
    } catch (e) {
      if (path && !failed) { failed = true; return show(''); }     // the default folder does not exist yet
      put(list, h('p', { class: 'muted small-text' }, 'Folders cannot be browsed from this device (' + e.message + '). Type the path instead.'));
    }
  };
  const typed = h('input', { type: 'text', placeholder: 'Or type a full path', 'aria-label': 'Folder path' });
  show(at);
  const r = await dialog(title, h('div', { class: 'browse' }, where, list, typed),
    [{ label: 'Cancel' }, { label: 'Use this folder', kind: 'primary', value: () => (typed.value.trim() || at) }]);
  if (!r || r === 'Cancel') return null;
  if (!/^(\/|[A-Za-z]:[\\/]|~)/.test(r)) { toast('Give a full path', 'error'); return null; }
  return r;
}

export function locationField(initial = '', title = 'Where to save it') {
  const input = h('input', { type: 'text', value: initial, placeholder: 'Default folder', 'aria-label': 'Location' });
  const pick = button('Change…', { kind: 'small', icon: 'folder-open', onclick: async () => {
    const chosen = await chooseFolder(title, input.value.trim());
    if (chosen) input.value = chosen;
  } });
  return { el: h('div', { class: 'row location-field' }, input, pick), value: () => input.value.trim(), input };
}
