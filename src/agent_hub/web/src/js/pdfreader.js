// The PDF reader of Notes (0.15), built on PDF.js (vendored in vendor/pdfjs, served by the engine): pages drawn as
// you scroll, selectable text, zoom, find, highlights in six colours with comments, and a menu on any selection to
// highlight it or ask Mona to explain, summarise or translate it. Highlights are kept in PDF coordinates, so they
// sit on the same words at any zoom and on every device. Works with a mouse, a trackpad and touch (iPhone, iPad).
import { h, icon, button, toast, dialog } from './ui.js';

const BASE = new URL('../vendor/pdfjs/', import.meta.url).href;
export const COLORS = ['yellow', 'green', 'blue', 'pink', 'orange', 'purple'];
let lib = null;

export async function pdfjs() {
  if (!lib) {
    lib = await import('../vendor/pdfjs/pdf.min.js');
    lib.GlobalWorkerOptions.workerSrc = BASE + 'pdf.worker.min.js';
  }
  return lib;
}

export async function openPdf(data, askPassword) {
  const L = await pdfjs();
  const task = L.getDocument({ data, cMapUrl: BASE + 'cmaps/', cMapPacked: true, standardFontDataUrl: BASE + 'standard_fonts/',
    wasmUrl: BASE + 'wasm/', iccUrl: BASE + 'iccs/', isEvalSupported: false, enableXfa: false, useSystemFonts: false });
  task.onPassword = async (update, reason) => {
    const pw = askPassword ? await askPassword(reason === L.PasswordResponses.INCORRECT_PASSWORD) : null;
    if (pw == null) { task.destroy(); return; }
    update(pw);
  };
  return task.promise;
}

function phone() { return window.matchMedia && window.matchMedia('(max-width: 760px), (pointer: coarse), (max-height: 500px) and (orientation: landscape) and (max-width: 1000px)').matches; }

export class PdfReader {
  constructor(opts) {
    this.o = opts;                       // {data, highlights, position, onHighlight, onPosition, onAsk, title}
    this.highlights = (opts.highlights || []).slice();
    this.pages = [];                     // {n, el, canvasBox, textBox, hlBox, viewport, page, rendered, task}
    this.scale = 1;
    this.fit = true;
    this.doc = null;
    this.texts = new Map();              // page -> text (for find)
    this.findTerm = '';
    this.findHits = [];
    this.findAt = -1;
  }

  async mount(box) {
    this.pageIn = h('input', { class: 'pdf-page-in', type: 'number', min: 1, value: 1, 'aria-label': 'Page',
      onchange: () => this.goto(parseInt(this.pageIn.value, 10) || 1) });
    this.countEl = h('span', { class: 'muted small-text' }, '/ …');
    this.zoomEl = h('span', { class: 'pdf-zoom small-text' }, '');
    this.findIn = h('input', { type: 'search', class: 'pdf-find', placeholder: 'Find in the PDF', 'aria-label': 'Find in the PDF',
      onkeydown: (e) => { if (e.key === 'Enter') { e.preventDefault(); this.find(this.findIn.value, e.shiftKey ? -1 : 1); } } });
    this.findInfo = h('span', { class: 'muted small-text pdf-find-info' }, '');
    this.hlCount = h('span', {}, String(this.highlights.length));
    this.scroller = h('div', { class: 'pdf-pages', tabindex: '0' });
    this.sideList = h('div', { class: 'pdf-hl-list' });
    this.side = h('aside', { class: 'pdf-side hidden' }, h('div', { class: 'pdf-side-head' }, h('strong', {}, 'Highlights'),
      button('Close', { kind: 'ghost small', icon: 'close', iconOnly: true, onclick: () => this.toggleSide(false) })), this.sideList);
    const bar = h('div', { class: 'pdf-bar' },
      h('span', { class: 'pdf-nav' }, button('Previous page', { kind: 'ghost small', icon: 'chevron-left', iconOnly: true, onclick: () => this.goto(this.current() - 1) }),
        this.pageIn, this.countEl,
        button('Next page', { kind: 'ghost small', icon: 'chevron-right', iconOnly: true, onclick: () => this.goto(this.current() + 1) })),
      h('span', { class: 'pdf-zoom-tools' }, button('Zoom out', { kind: 'ghost small', icon: 'minus', iconOnly: true, onclick: () => this.zoom(1 / 1.2) }),
        this.zoomEl, button('Zoom in', { kind: 'ghost small', icon: 'plus', iconOnly: true, onclick: () => this.zoom(1.2) }),
        button('Fit width', { kind: 'ghost small', onclick: () => this.fitWidth() })),
      this.o.onSignMenu ? (this.signBtn = button('Sign', { kind: 'ghost small', icon: 'signature', onclick: () => this.o.onSignMenu(this.signBtn) })) : null,
      h('span', { class: 'pdf-find-box' }, this.findIn, this.findInfo),
      h('button', { type: 'button', class: 'btn ghost small pdf-hl-btn', title: 'Highlights', onclick: () => this.toggleSide() },
        icon('highlight'), h('span', { class: 'sr-only' }, 'Highlights'), this.hlCount));
    this.root = h('div', { class: 'pdf-reader' }, bar, h('div', { class: 'pdf-body' }, this.scroller, this.side));
    box.replaceChildren(this.root);
    try {
      this.doc = await openPdf(this.o.data, (wrong) => this.askPassword(wrong));
    } catch (e) {
      box.replaceChildren(h('div', { class: 'no-preview' }, icon('warning'), h('p', {}, 'This PDF cannot be shown: ' + (e.message || e))));
      return false;
    }
    this.countEl.textContent = '/ ' + this.doc.numPages;
    this.pageIn.max = this.doc.numPages;
    const first = await this.doc.getPage(1);
    this.base = first.getViewport({ scale: 1 });
    const pos = this.o.position || {};
    if (pos.zoom) { this.fit = false; this.scale = pos.zoom; } else this.scale = this.fitScale();
    for (let n = 1; n <= this.doc.numPages; n++) {
      const el = h('div', { class: 'pdf-page', 'data-page': n });
      const p = { n, el, canvasBox: h('div', { class: 'pdf-canvas' }), textBox: h('div', { class: 'textLayer' }), hlBox: h('div', { class: 'pdf-hl-layer' }) };
      el.append(p.canvasBox, p.hlBox, p.textBox, h('div', { class: 'pdf-page-num muted small-text' }, String(n)));
      this.pages.push(p);
      this.scroller.append(el);
    }
    this.layout();
    this.observer = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) this.render(this.pages[Number(e.target.dataset.page) - 1]);
    }, { root: this.scroller, rootMargin: '600px 0px' });
    this.pages.forEach((p) => this.observer.observe(p.el));
    this.scroller.addEventListener('scroll', () => this.scrolled(), { passive: true });
    this.scroller.addEventListener('pointerup', (e) => setTimeout(() => this.selectionEnded(e), 10));
    this.scroller.addEventListener('keyup', (e) => { if (e.shiftKey) this.selectionEnded(e); });
    this.onSel = () => { clearTimeout(this.selTimer); this.selTimer = setTimeout(() => this.selectionEnded(null, true), 450); };
    document.addEventListener('selectionchange', this.onSel);
    this.scroller.addEventListener('click', (e) => this.clicked(e));
    this.resizeObs = new ResizeObserver(() => { if (this.fit) this.fitWidth(true); });
    this.resizeObs.observe(this.scroller);
    this.renderSide();
    if (pos.page) requestAnimationFrame(() => this.goto(pos.page, pos.top || 0, true));
    return true;
  }

  askPassword(wrong) {
    const input = h('input', { type: 'password', class: 'grow', 'aria-label': 'Password', autocomplete: 'off' });
    setTimeout(() => input.focus(), 50);
    return dialog(wrong ? 'Wrong password' : 'Password', h('div', {}, h('p', {}, 'This PDF is protected. Its password:'), input),
      [{ label: 'Cancel', value: () => null }, { label: 'Open', kind: 'primary', value: () => input.value }]);
  }

  fitScale() { return Math.max(0.3, Math.min(4, ((this.scroller.clientWidth || 800) - 28) / this.base.width)); }

  layout() {
    this.zoomEl.textContent = Math.round(this.scale * 100) + '%';
    for (const p of this.pages) {
      const vp = p.viewport ? p.page.getViewport({ scale: this.scale }) : null;
      const w = vp ? vp.width : this.base.width * this.scale, ht = vp ? vp.height : this.base.height * this.scale;
      p.el.style.width = Math.floor(w) + 'px';
      p.el.style.height = Math.floor(ht) + 'px';
      p.el.style.setProperty('--scale-factor', String(this.scale));
      p.el.style.setProperty('--total-scale-factor', String(this.scale));
    }
  }

  async render(p) {
    if (!p || p.rendered === this.scale || !this.doc) return;
    const scale = this.scale;
    p.rendered = scale;
    try {
      if (!p.page) p.page = await this.doc.getPage(p.n);
      const vp = p.page.getViewport({ scale });
      p.viewport = vp;
      p.el.style.width = Math.floor(vp.width) + 'px';
      p.el.style.height = Math.floor(vp.height) + 'px';
      const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
      const canvas = h('canvas', {});
      canvas.width = Math.floor(vp.width * dpr);
      canvas.height = Math.floor(vp.height * dpr);
      canvas.style.width = Math.floor(vp.width) + 'px';
      canvas.style.height = Math.floor(vp.height) + 'px';
      if (p.task) { try { p.task.cancel(); } catch {} }
      p.task = p.page.render({ canvas, canvasContext: canvas.getContext('2d'), viewport: vp, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null });
      await p.task.promise;
      if (this.scale !== scale) return;
      p.canvasBox.replaceChildren(canvas);
      const L = await pdfjs();
      const textBox = h('div', { class: 'textLayer' });
      const layer = new L.TextLayer({ textContentSource: p.page.streamTextContent(), container: textBox, viewport: vp });
      await layer.render();
      if (this.scale !== scale) return;
      p.textBox.replaceWith(textBox);
      p.textBox = textBox;
      this.drawHighlights(p);
      if (this.findTerm) this.markFind(p);
    } catch (e) {
      if (e && e.name === 'RenderingCancelledException') return;
      p.rendered = null;
    }
  }

  rerender() {
    for (const p of this.pages) { p.rendered = null; }
    this.layout();
    for (const p of this.pages) {
      const r = p.el.getBoundingClientRect(), s = this.scroller.getBoundingClientRect();
      if (r.bottom > s.top - 600 && r.top < s.bottom + 600) this.render(p);
    }
  }

  zoom(f) {
    const at = this.where();
    this.fit = false;
    this.scale = Math.max(0.3, Math.min(5, this.scale * f));
    this.rerender();
    this.goto(at.page, at.top, true);
    this.savePosition();
  }

  fitWidth(quiet = false) {
    if (!this.base) return;
    const s = this.fitScale();
    if (quiet && Math.abs(s - this.scale) < 0.01) return;
    const at = this.where();
    this.fit = true;
    this.scale = s;
    this.rerender();
    this.goto(at.page, at.top, true);
    if (!quiet) this.savePosition();
  }

  where() {
    const top = this.scroller.scrollTop;
    for (const p of this.pages) {
      const y = p.el.offsetTop, ht = p.el.offsetHeight;
      if (y + ht > top + 4) return { page: p.n, top: Math.max(0, Math.min(1, (top - y) / Math.max(1, ht))) };
    }
    return { page: 1, top: 0 };
  }

  current() { return this.where().page; }

  goto(n, top = 0, quiet = false) {
    n = Math.max(1, Math.min(this.pages.length, n | 0));
    const p = this.pages[n - 1];
    if (!p) return;
    this.scroller.scrollTop = p.el.offsetTop + top * p.el.offsetHeight - (top ? 0 : 8);
    this.pageIn.value = n;
    if (!quiet) this.savePosition();
  }

  scrolled() {
    this.pageIn.value = this.current();
    clearTimeout(this.posTimer);
    this.posTimer = setTimeout(() => this.savePosition(), 1500);
    this.hideMenu();
  }

  savePosition() {
    if (!this.o.onPosition || !this.doc) return;
    const at = this.where();
    this.o.onPosition({ page: at.page, top: Math.round(at.top * 1000) / 1000, zoom: this.fit ? 0 : Math.round(this.scale * 100) / 100 });
  }

  // ------------------------------------------------------------------ selection and highlights
  selection() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const range = sel.getRangeAt(0);
    if (!this.scroller.contains(range.commonAncestorContainer)) return null;
    const text = sel.toString().replace(/\s+/g, ' ').trim();
    if (!text) return null;
    const byPage = new Map();
    for (const r of range.getClientRects()) {
      if (r.width < 1 || r.height < 1) continue;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const p = this.pages.find((pg) => { const b = pg.el.getBoundingClientRect(); return cx >= b.left && cx <= b.right && cy >= b.top && cy <= b.bottom; });
      if (!p || !p.viewport) continue;
      const b = p.el.getBoundingClientRect();
      const [x1, y1] = p.viewport.convertToPdfPoint(r.left - b.left, r.top - b.top);
      const [x2, y2] = p.viewport.convertToPdfPoint(r.right - b.left, r.bottom - b.top);
      if (!byPage.has(p.n)) byPage.set(p.n, []);
      byPage.get(p.n).push([Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)].map((v) => Math.round(v * 100) / 100));
    }
    if (!byPage.size) return null;
    const last = range.getBoundingClientRect();
    return { text, byPage, page: [...byPage.keys()][0], box: last };
  }

  selectionEnded(e, fromChange = false) {
    if (this.menuEl && this.menuEl.contains(document.activeElement)) return;
    const s = this.selection();
    if (!s) { if (!fromChange) this.hideMenu(); return; }
    this.showMenu(s);
  }

  showMenu(s) {
    this.hideMenu();
    const ask = (kind) => { this.hideMenu(); if (this.o.onAsk) this.o.onAsk(kind, s.text, s.page); };
    const dots = COLORS.map((c) => h('button', { type: 'button', class: 'hl-dot ' + c, title: 'Highlight (' + c + ')', 'aria-label': 'Highlight in ' + c,
      onclick: () => this.addHighlight(s, c) }));
    this.menuEl = h('div', { class: 'pdf-sel-menu' + (phone() ? ' docked' : ''), role: 'toolbar', 'aria-label': 'Selection' },
      h('span', { class: 'hl-dots' }, dots),
      button('Explain', { kind: 'small', icon: 'ai', onclick: () => ask('explain') }),
      button('Summarise', { kind: 'small', onclick: () => ask('summarise') }),
      button('Translate', { kind: 'small', onclick: () => ask('translate') }),
      button('Ask…', { kind: 'small', onclick: () => ask('ask') }),
      button('Copy', { kind: 'ghost small', icon: 'copy', iconOnly: true, onclick: () => { navigator.clipboard && navigator.clipboard.writeText(s.text); toast('Copied'); this.hideMenu(); } }));
    this.menuEl.addEventListener('pointerdown', (e) => e.preventDefault());   // keep the selection
    document.body.append(this.menuEl);
    if (!phone()) {
      const r = s.box, m = this.menuEl.getBoundingClientRect();
      let top = r.top - m.height - 8;
      if (top < 8) top = r.bottom + 8;
      this.menuEl.style.top = Math.max(8, Math.min(window.innerHeight - m.height - 8, top)) + 'px';
      this.menuEl.style.left = Math.max(8, Math.min(window.innerWidth - m.width - 8, r.left + r.width / 2 - m.width / 2)) + 'px';
    }
  }

  hideMenu() { if (this.menuEl) { this.menuEl.remove(); this.menuEl = null; } if (this.popEl) { this.popEl.remove(); this.popEl = null; } }

  async addHighlight(s, color) {
    this.hideMenu();
    window.getSelection().removeAllRanges();
    for (const [page, rects] of s.byPage) {
      const temp = { id: 'tmp' + Math.random().toString(36).slice(2), page, rects: mergeRects(rects), text: s.text, color, note: '' };
      this.highlights.push(temp);
      this.drawHighlights(this.pages[page - 1]);
      try {
        const saved = await this.o.onHighlight({ add: { page, rects: temp.rects, text: s.byPage.size > 1 ? s.text : s.text, color } });
        if (saved) this.setHighlights(saved);
      } catch (e) {
        this.highlights = this.highlights.filter((x) => x !== temp);
        this.drawHighlights(this.pages[page - 1]);
        toast('Not saved: ' + e.message, 'error');
      }
    }
  }

  setHighlights(list) {
    this.highlights = (list || []).slice();
    this.hlCount.textContent = String(this.highlights.length);
    for (const p of this.pages) if (p.viewport) this.drawHighlights(p);
    this.renderSide();
  }

  drawHighlights(p) {
    if (!p || !p.viewport) return;
    const els = [];
    for (const hl of this.highlights) {
      if (hl.page !== p.n) continue;
      for (const r of hl.rects || []) {
        const [x1, y1, x2, y2] = toView(p.viewport, r);
        els.push(h('div', { class: 'pdf-hl ' + (hl.color || 'yellow') + (hl.note ? ' has-note' : ''), 'data-hl': hl.id,
          style: { left: Math.min(x1, x2) + 'px', top: Math.min(y1, y2) + 'px', width: Math.abs(x2 - x1) + 'px', height: Math.abs(y2 - y1) + 'px' } }));
      }
    }
    p.hlBox.replaceChildren(...els);
    this.hlCount.textContent = String(this.highlights.length);
  }

  clicked(e) {
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed) return;
    const pageEl = e.target.closest && e.target.closest('.pdf-page');
    if (!pageEl) return;
    const hit = [...pageEl.querySelectorAll('.pdf-hl')].find((el) => {
      const b = el.getBoundingClientRect();
      return e.clientX >= b.left && e.clientX <= b.right && e.clientY >= b.top && e.clientY <= b.bottom;
    });
    if (hit) this.openHighlight(hit.dataset.hl, hit.getBoundingClientRect());
  }

  openHighlight(id, rect) {
    const hl = this.highlights.find((x) => x.id === id);
    if (!hl) return;
    this.hideMenu();
    const note = h('textarea', { class: 'hl-note', rows: 3, placeholder: 'Comment', 'aria-label': 'Comment' });
    note.value = hl.note || '';
    const save = async (change) => {
      try { this.setHighlights(await this.o.onHighlight({ change: { id, ...change } })); } catch (e) { toast(e.message, 'error'); }
    };
    this.popEl = h('div', { class: 'pdf-hl-pop' + (phone() ? ' docked' : ''), role: 'dialog', 'aria-label': 'Highlight' },
      h('blockquote', { class: 'small-text' }, (hl.text || '').slice(0, 300)),
      h('span', { class: 'hl-dots' }, COLORS.map((c) => h('button', { type: 'button', class: 'hl-dot ' + c + (c === hl.color ? ' on' : ''),
        'aria-label': c, onclick: () => { save({ color: c }); this.hideMenu(); } }))),
      note,
      h('div', { class: 'row' },
        button('Ask Mona', { kind: 'small', icon: 'ai', onclick: () => { this.hideMenu(); this.o.onAsk && this.o.onAsk('explain', hl.text, hl.page); } }),
        button('Delete', { kind: 'small danger', icon: 'trash', onclick: async () => {
          this.hideMenu();
          try { this.setHighlights(await this.o.onHighlight({ remove: id })); } catch (e) { toast(e.message, 'error'); }
        } }),
        h('span', { class: 'grow' }),
        button('Save', { kind: 'small primary', onclick: () => { save({ note: note.value }); this.hideMenu(); } })));
    document.body.append(this.popEl);
    if (!phone()) {
      const m = this.popEl.getBoundingClientRect();
      this.popEl.style.top = Math.max(8, Math.min(window.innerHeight - m.height - 8, rect.bottom + 6)) + 'px';
      this.popEl.style.left = Math.max(8, Math.min(window.innerWidth - m.width - 8, rect.left)) + 'px';
    }
  }

  toggleSide(force) {
    const show = force === undefined ? this.side.classList.contains('hidden') : force;
    this.side.classList.toggle('hidden', !show);
    if (show) this.renderSide();
  }

  renderSide() {
    if (!this.sideList) return;
    const items = this.highlights.slice().sort((a, b) => a.page - b.page);
    this.sideList.replaceChildren(...(items.length ? items.map((hl) => h('button', { type: 'button', class: 'pdf-hl-item', onclick: () => {
      const p = this.pages[hl.page - 1];
      const r = (hl.rects || [])[0];
      let top = 0;
      if (p && r && p.viewport) top = Math.max(0, Math.min(...[toView(p.viewport, r)[1], toView(p.viewport, r)[3]]) / p.el.offsetHeight - 0.15);
      this.goto(hl.page, top);
    } }, h('span', { class: 'hl-dot ' + (hl.color || 'yellow') }), h('span', { class: 'grow' }, h('span', { class: 'small-text muted' }, 'Page ' + hl.page),
      h('span', { class: 'hl-item-text' }, (hl.text || '').slice(0, 160)), hl.note ? h('em', { class: 'small-text' }, hl.note.slice(0, 160)) : null)))
      : [h('p', { class: 'muted small-text' }, 'Select text to highlight it.')]));
  }

  // ------------------------------------------------------------------ signing (0.16)
  // Shows the signature on the page you are reading; drag it into place, drag the corner to size it, then
  // "Sign here". Resolves to [{page, rect: [x1, y1, x2, y2] in PDF points}] or null.
  placeSignature(sig) {
    this.cancelPlacement();
    const p = this.pages[this.current() - 1];
    if (!p || !p.viewport) return Promise.resolve(null);
    const pw = p.el.offsetWidth, ph = p.el.offsetHeight;
    const ratio = (sig.height || 1) / (sig.width || 3);
    let w = Math.min(pw * 0.35, 260 * this.scale), hgt = w * ratio;
    const visibleTop = Math.max(0, this.scroller.scrollTop - p.el.offsetTop);
    let x = pw - w - pw * 0.12, y = Math.min(ph - hgt - 10, visibleTop + Math.min(this.scroller.clientHeight, ph) * 0.55);
    const img = h('img', { src: sig.url, alt: sig.name || 'Signature', draggable: 'false' });
    const handle = h('span', { class: 'sig-handle', title: 'Drag to resize', 'aria-hidden': 'true' });
    const ghost = h('div', { class: 'sig-ghost', role: 'img', 'aria-label': 'Signature to place' }, img, handle);
    const place = () => { ghost.style.left = x + 'px'; ghost.style.top = y + 'px'; ghost.style.width = w + 'px'; ghost.style.height = hgt + 'px'; };
    place();
    p.el.append(ghost);
    let mode = null, sx = 0, sy = 0, ox = 0, oy = 0, ow = 0;
    const down = (e, m) => { e.preventDefault(); e.stopPropagation(); mode = m; sx = e.clientX; sy = e.clientY; ox = x; oy = y; ow = w; ghost.setPointerCapture(e.pointerId); };
    ghost.addEventListener('pointerdown', (e) => down(e, e.target === handle ? 'size' : 'move'));
    ghost.addEventListener('pointermove', (e) => {
      if (!mode) return;
      const dx = e.clientX - sx, dy = e.clientY - sy;
      if (mode === 'move') { x = Math.max(0, Math.min(pw - w, ox + dx)); y = Math.max(0, Math.min(ph - hgt, oy + dy)); }
      else { w = Math.max(30, Math.min(pw - x, ow + dx)); hgt = w * ratio; if (y + hgt > ph) { hgt = ph - y; w = hgt / ratio; } }
      place();
    });
    ghost.addEventListener('pointerup', () => { mode = null; });
    return new Promise((resolve) => {
      const finish = (ok) => {
        let out = null;
        if (ok) {
          const [ax, ay] = p.viewport.convertToPdfPoint(x, y);
          const [bx, by] = p.viewport.convertToPdfPoint(x + w, y + hgt);
          out = [{ page: p.n, rect: [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)].map((v) => Math.round(v * 100) / 100) }];
        }
        this.cancelPlacement();
        resolve(out);
      };
      this.placing = { ghost, bar: h('div', { class: 'pdf-sel-menu sig-bar docked', role: 'toolbar', 'aria-label': 'Place the signature' },
        h('span', { class: 'small-text' }, `Page ${p.n}: drag the signature into place, drag its corner to size it.`),
        button('Cancel', { kind: 'small', onclick: () => finish(false) }),
        button('Sign here', { kind: 'small primary', icon: 'signature', onclick: () => finish(true) })), finish };
      document.body.append(this.placing.bar);
    });
  }

  cancelPlacement() {
    if (!this.placing) return;
    const pl = this.placing;
    this.placing = null;
    pl.ghost.remove(); pl.bar.remove();
  }

  // ------------------------------------------------------------------ find
  async pageText(n) {
    if (!this.texts.has(n)) {
      const page = await this.doc.getPage(n);
      const content = await page.getTextContent();
      this.texts.set(n, content.items.map((i) => i.str).join(' ').replace(/\s+/g, ' '));
    }
    return this.texts.get(n);
  }

  async find(term, dir = 1) {
    term = String(term || '').trim().toLowerCase();
    if (!term) { this.findTerm = ''; this.findInfo.textContent = ''; this.pages.forEach((p) => this.markFind(p)); return; }
    if (term !== this.findTerm) {
      this.findTerm = term;
      this.findHits = [];
      this.findAt = -1;
      this.findInfo.textContent = 'Searching…';
      for (let n = 1; n <= this.pages.length; n++) {
        const text = (await this.pageText(n)).toLowerCase();
        let i = text.indexOf(term);
        while (i >= 0) { this.findHits.push(n); i = text.indexOf(term, i + term.length); }
        if (this.findTerm !== term) return;
      }
      this.pages.forEach((p) => this.markFind(p));
    }
    if (!this.findHits.length) { this.findInfo.textContent = 'Not found'; return; }
    this.findAt = (this.findAt + dir + this.findHits.length) % this.findHits.length;
    this.findInfo.textContent = `${this.findAt + 1} of ${this.findHits.length}`;
    this.goto(this.findHits[this.findAt]);
  }

  markFind(p) {
    if (!p.textBox) return;
    for (const span of p.textBox.querySelectorAll('span')) {
      span.classList.toggle('find-hit', !!this.findTerm && span.textContent.toLowerCase().includes(this.findTerm));
    }
  }

  // ------------------------------------------------------------------ pictures of pages (PDF tools › Pages to pictures)
  async pageImage(n, scale = 2, type = 'image/png') {
    const page = await this.doc.getPage(n);
    const vp = page.getViewport({ scale });
    const canvas = document.createElement('canvas');
    canvas.width = Math.floor(vp.width);
    canvas.height = Math.floor(vp.height);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    await page.render({ canvas, canvasContext: ctx, viewport: vp }).promise;
    return new Promise((resolve) => canvas.toBlob(resolve, type, 0.9));
  }

  get pageCount() { return this.doc ? this.doc.numPages : 0; }

  destroy() {
    this.hideMenu();
    if (this.placing) this.placing.finish(false);
    document.removeEventListener('selectionchange', this.onSel);
    if (this.observer) this.observer.disconnect();
    if (this.resizeObs) this.resizeObs.disconnect();
    if (this.doc) { try { this.doc.destroy(); } catch {} }
    this.doc = null;
  }
}

// a rectangle in PDF coordinates [x1, y1, x2, y2] → page pixels at this viewport (zoom and rotation)
function toView(vp, r) {
  const [ax, ay] = vp.convertToViewportPoint(r[0], r[1]);
  const [bx, by] = vp.convertToViewportPoint(r[2], r[3]);
  return [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)];
}

// rectangles of one line joined, so a highlighted line is one band and not one box per word
export function mergeRects(rects) {
  const out = [];
  for (const r of rects.slice().sort((a, b) => b[3] - a[3] || a[0] - b[0])) {
    const last = out[out.length - 1];
    if (last && Math.abs(last[1] - r[1]) < 2 && Math.abs(last[3] - r[3]) < 2 && r[0] <= last[2] + 6) {
      last[2] = Math.max(last[2], r[2]); last[0] = Math.min(last[0], r[0]);
    } else out.push(r.slice());
  }
  return out.slice(0, 200);
}
