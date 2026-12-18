// A file kept as a note (0.15): the PDF reader (highlights, Ask Mona, tools), pictures (rotate, flip, resize,
// compress, convert, to PDF), and every other file through the same preview as chats and the Code page. The tools
// run on the engine; a change made in place can be undone. "Ask Mona" opens a panel next to the file with the
// note's own chat, so a question asked on the PC can be read and continued on the phone.
import { saveInApp } from './save.js';
import { api } from './api.js';
import { h, icon, button, toast, dialog, menu, markdown, confirmDialog } from './ui.js';
import { renderPreview, previewKind } from './preview.js';
import { PdfReader } from './pdfreader.js';
import { chooseSignature, newSignature, manageSignatures } from './signatures.js';

const QUESTIONS = {
  explain: (t) => `Explain this passage in plain words:\n\n"${t}"`,
  summarise: (t) => `Summarise this passage in a few sentences:\n\n"${t}"`,
  translate: (t) => `Translate this passage into English (or into French if it is already English), keeping formulas and terms exact:\n\n"${t}"`,
};

function fmtSize(n) {
  n = Number(n || 0);
  if (n < 1024) return n + ' bytes';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}

export function noteFileUrl(id) { return '/api/v1/notes/' + encodeURIComponent(id) + '/file'; }

export async function noteBlob(id) {
  const r = await api.request('GET', noteFileUrl(id), undefined, { raw: true });
  return r.blob();
}

export function saveBlob(blob, name) {
  if (saveInApp(blob, name || 'file')) return;          // 0.21.1: in the app window, its Save dialog
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: name || 'file', rel: 'noopener' });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// ---------------------------------------------------------------------- the Ask Mona panel (a note's own chat)
export class AskPanel {
  constructor(note, hooks = {}) {
    this.note = note;
    this.hooks = hooks;
    this.chat = note.chat || '';
    this.timer = null;
    this.input = h('textarea', { class: 'ask-in', rows: 2, placeholder: 'Ask Mona about this note…', 'aria-label': 'Question',
      onkeydown: (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.ask(this.input.value); } } });
    this.list = h('div', { class: 'ask-list', 'aria-live': 'polite' });
    this.el = h('aside', { class: 'ask-panel', 'aria-label': 'Ask Mona' },
      h('div', { class: 'ask-head' }, icon('ai'), h('strong', { class: 'grow' }, 'Ask Mona'),
        button('Open in Chats', { kind: 'ghost small', icon: 'chat', iconOnly: true, onclick: () => { if (this.chat) location.hash = '#/chat/' + this.chat; } }),
        button('Close', { kind: 'ghost small', icon: 'close', iconOnly: true, onclick: () => this.close() })),
      this.list,
      h('div', { class: 'ask-quick' },
        button('Summarise it all', { kind: 'small', onclick: () => this.ask('Summarise this whole document: the main point, the key results and anything I should look at closely.') }),
        button('Key points', { kind: 'small', onclick: () => this.ask('List the key points of this document as short bullets.') }),
        button('Questions to check my understanding', { kind: 'small', onclick: () => this.ask('Ask me five short questions to check that I understood this document, with the answers hidden at the end.') })),
      h('div', { class: 'ask-compose' }, this.input, button('Send', { kind: 'primary small', icon: 'send', iconOnly: true, onclick: () => this.ask(this.input.value) })));
  }

  open(parent) { if (!this.el.isConnected) parent.append(this.el); this.el.classList.add('open'); this.load(); }
  close() { this.el.classList.remove('open'); clearTimeout(this.timer); this.el.remove(); if (this.hooks.closed) this.hooks.closed(); }

  async ask(question, selection = '', page = 0) {
    question = String(question || '').trim();
    if (!question) return;
    this.input.value = '';
    try {
      const r = await api.post(`/api/v1/notes/${encodeURIComponent(this.note.id)}/ask`, { question, selection, page });
      this.chat = r.chat;
      this.note.chat = r.chat;
      this.load();
    } catch (e) { toast(e.message, 'error'); }
  }

  async load() {
    clearTimeout(this.timer);
    if (!this.chat) {
      this.list.replaceChildren(h('p', { class: 'muted small-text' }, 'Select text in the file and choose Explain, Summarise or Ask, or ask anything about the whole note below.'));
      return;
    }
    let c;
    try { c = await api.get('/api/v1/chats/' + encodeURIComponent(this.chat)); } catch { return; }
    const msgs = (c.messages || []).filter((m) => m.role === 'user' || m.role === 'assistant').slice(-20);
    const running = c.run && ['running', 'approval', 'queued'].includes(c.run.state);
    const items = msgs.map((m) => h('div', { class: 'ask-msg ' + m.role },
      m.role === 'user' ? h('div', { class: 'small-text' }, m.display || m.content) : h('div', { class: 'body', html: markdown(m.content || '') })));
    if (running) items.push(h('div', { class: 'ask-msg assistant' }, c.run.partial ? h('div', { class: 'body', html: markdown(c.run.partial) })
      : h('div', { class: 'muted small-text' }, c.run.state === 'approval' ? 'Mona is waiting for your approval in Chats.' : 'Mona is thinking…')));
    const atEnd = this.list.scrollHeight - this.list.scrollTop - this.list.clientHeight < 40;
    this.list.replaceChildren(...items);
    if (atEnd || running) this.list.scrollTop = this.list.scrollHeight;
    if (running && this.el.isConnected) this.timer = setTimeout(() => this.load(), 900);
    else if (this.hooks.answered) this.hooks.answered();
  }
}

// ---------------------------------------------------------------------- the file view
export class FileNoteView {
  constructor(note, hooks) {
    this.note = note;
    this.hooks = hooks;            // {changed(note), created(notes), position(pos), openNote(id), askPanel()}
    this.reader = null;
    this.free = null;
  }

  get meta() { return this.note.file || {}; }
  get kind() {
    const m = this.meta.mime || '';
    if (m === 'application/pdf') return 'pdf';
    if (m.startsWith('image/') && m !== 'image/svg+xml') return 'image';
    return 'other';
  }

  async mount(box) {
    this.box = box;
    box.replaceChildren(h('div', { class: 'muted small-text preview-loading' }, 'Loading ' + (this.meta.name || 'the file') + '…'));
    let blob;
    try { blob = await noteBlob(this.note.id); } catch (e) {
      box.replaceChildren(h('div', { class: 'no-preview' }, icon('warning'), h('p', {}, e.message)));
      return;
    }
    this.blob = blob;
    if (this.kind === 'pdf') {
      this.reader = new PdfReader({ data: new Uint8Array(await blob.arrayBuffer()), highlights: this.note.highlights || [],
        position: this.note.position || {},
        onHighlight: async (change) => (await api.post(`/api/v1/notes/${encodeURIComponent(this.note.id)}/highlights`, change)).highlights,
        onPosition: (pos) => { api.put(`/api/v1/notes/${encodeURIComponent(this.note.id)}/position`, pos).catch(() => {}); this.note.position = pos; },
        onAsk: (kind, text, page) => this.ask(kind, text, page),
        onSignMenu: (anchor) => chooseSignature(anchor, (sig) => this.sign(sig)) });
      await this.reader.mount(box);
    } else if (this.kind === 'image') {
      const url = URL.createObjectURL(blob);
      this.free = () => URL.revokeObjectURL(url);
      this.zoom = 0;
      const img = h('img', { src: url, alt: this.note.title || this.meta.name, onload: () => { this.dims.textContent = `${img.naturalWidth} × ${img.naturalHeight} px · ${fmtSize(this.meta.size)}`; } });
      this.dims = h('span', { class: 'muted small-text' }, fmtSize(this.meta.size));
      const zoomBtn = button('Actual size', { kind: 'ghost small', onclick: () => {
        this.zoom = this.zoom ? 0 : 1; frame.classList.toggle('actual', !!this.zoom);
        zoomBtn.querySelector('span:last-child').textContent = this.zoom ? 'Fit' : 'Actual size';
      } });
      const frame = h('div', { class: 'note-image' }, img);
      box.replaceChildren(h('div', { class: 'note-image-view' }, h('div', { class: 'pdf-bar' },
        button('Rotate left', { kind: 'ghost small', icon: 'rotate', onclick: () => this.tool('image.edit', { rotate: 270 }), title: 'Rotate left' }),
        button('Rotate right', { kind: 'ghost small', icon: 'rotate', onclick: () => this.tool('image.edit', { rotate: 90 }) }),
        zoomBtn, h('span', { class: 'grow' }), this.dims), frame));
    } else {
      const name = this.meta.name || 'file';
      const src = { key: 'n:' + this.note.id + ':' + (this.meta.sha || ''), url: noteFileUrl(this.note.id),
        textUrl: `/api/v1/notes/${encodeURIComponent(this.note.id)}/text`, name };
      this.free = await renderPreview(box, previewKind(name) === 'none' ? Object.assign(src, { name }) : src);
    }
  }

  setHighlights(list) { if (this.reader) this.reader.setHighlights(list); }

  ask(kind, text, page) {
    const panel = this.hooks.askPanel();
    if (!panel) return;
    if (kind === 'ask') {
      panel.input.value = '';
      panel.input.placeholder = 'Your question about the selected passage…';
      panel.pending = { text, page };
      panel.input.focus();
      const send = panel.ask.bind(panel);
      panel.ask = (q) => { panel.ask = send; const p = panel.pending || {}; panel.pending = null; panel.input.placeholder = 'Ask Mona about this note…'; return send(q, p.text, p.page); };
      return;
    }
    panel.ask(QUESTIONS[kind](text), text, page);
  }

  // 0.16: place a signature on the page being read, then write it into the PDF (Undo keeps the unsigned file)
  async sign(sig) {
    if (!this.reader) return;
    const placements = await this.reader.placeSignature(sig);
    if (!placements) return;
    await this.tool('pdf.sign', { placements: placements.map((p) => ({ ...p, signature: sig.id })) });
  }

  // ---------------------------------------------------------------- tools
  async tool(op, args = {}, extra = {}) {
    const busy = toast('Working…');
    try {
      const r = await api.post(`/api/v1/notes/${encodeURIComponent(this.note.id)}/tool`, { op, args, ...extra });
      if (busy && busy.remove) busy.remove();
      if (r.note) {
        this.note = r.note;
        this.hooks.changed(r.note, true);
        toast(r.text || 'Done. Undo is in the menu.');
      }
      if ((r.created || []).length) {
        this.hooks.created(r.created);
        toast(r.created.length === 1 ? `New note: ${r.created[0].title}` : `${r.created.length} new notes`, '', );
      } else if (!r.note && r.text) toast(r.text);
    } catch (e) {
      if (busy && busy.remove) busy.remove();
      toast(e.message, 'error');
    }
  }

  async undo() {
    try {
      const n = await api.post(`/api/v1/notes/${encodeURIComponent(this.note.id)}/undo`);
      this.note = n;
      this.hooks.changed(n, true);
      toast('Undone');
    } catch (e) { toast(e.message, 'error'); }
  }

  async download(withHighlights = false) {
    if (withHighlights) {
      try {
        const r = await api.post(`/api/v1/notes/${encodeURIComponent(this.note.id)}/tool`, { op: 'pdf.annotate' });
        const made = (r.created || [])[0];
        if (made) { saveBlob(await noteBlob(made.id), made.file.name); await api.del('/api/v1/notes/' + made.id); }
      } catch (e) { toast(e.message, 'error'); }
      return;
    }
    saveBlob(this.blob || await noteBlob(this.note.id), this.meta.name);
  }

  async askFor(title, fields, okLabel = 'Apply') {
    const inputs = {};
    const body = h('div', { class: 'tool-form' }, fields.map((f) => {
      let input;
      if (f.options) {
        input = h('select', {}, f.options.map(([v, l]) => h('option', { value: v }, l)));
        input.value = f.value != null ? f.value : f.options[0][0];
      } else {
        input = h('input', { type: f.type || 'text', placeholder: f.placeholder || '', value: f.value != null ? f.value : '' });
      }
      inputs[f.key] = input;
      return h('label', { class: 'field' }, h('span', {}, f.label), input, f.hint ? h('small', { class: 'muted' }, f.hint) : null);
    }));
    const ok = await dialog(title, body, [{ label: 'Cancel', value: () => null }, { label: okLabel, kind: 'primary', value: () => true }]);
    if (!ok) return null;
    const out = {};
    for (const [k, el] of Object.entries(inputs)) out[k] = el.value;
    return out;
  }

  current() { return this.reader ? this.reader.current() : 1; }

  toolsMenu(anchor, otherNotes) {
    const pages = this.reader ? this.reader.pageCount : 0;
    const pageHint = `Like 1-3, 5, 8- or "odd" (the file has ${pages} page${pages === 1 ? '' : 's'})`;
    let items = [];
    if (this.kind === 'pdf') {
      items = [
        { label: 'Compress…', icon: 'compress', onclick: async () => { const a = await this.askFor('Compress the PDF', [{ key: 'level', label: 'How much', options: [['light', 'A little (keeps the most detail)'], ['medium', 'Medium (good for e-mail)'], ['strong', 'Strong (smallest file)']], value: 'medium' }], 'Compress'); if (a) this.tool('pdf.compress', a); } },
        { label: 'Rotate pages…', icon: 'rotate', onclick: async () => { const a = await this.askFor('Rotate pages', [{ key: 'angle', label: 'Turn', options: [['90', 'Right (90°)'], ['270', 'Left (90°)'], ['180', 'Upside down (180°)']] }, { key: 'pages', label: 'Pages', value: String(this.current()), hint: pageHint + '; "all" for every page' }], 'Rotate'); if (a) this.tool('pdf.rotate', { angle: Number(a.angle), pages: a.pages }); } },
        { label: 'Delete pages…', icon: 'trash', onclick: async () => { const a = await this.askFor('Delete pages', [{ key: 'pages', label: 'Pages to delete', value: String(this.current()), hint: pageHint }], 'Delete'); if (a) this.tool('pdf.delete', a); } },
        { label: 'Keep or reorder pages…', icon: 'sort', onclick: async () => { const a = await this.askFor('Keep or reorder pages', [{ key: 'pages', label: 'The pages, in the new order', value: pages ? `1-${pages}` : '', hint: 'Like 3, 1, 2, 4- (pages not listed are left out)' }]); if (a) this.tool('pdf.keep', a); } },
        { label: 'Reverse the page order', icon: 'repeat', onclick: () => this.tool('pdf.reverse') },
        { label: 'Extract pages to a new note…', icon: 'export', onclick: async () => { const a = await this.askFor('Extract pages', [{ key: 'pages', label: 'Pages', value: String(this.current()), hint: pageHint }], 'Extract'); if (a) this.tool('pdf.extract', a); } },
        { label: 'Split…', icon: 'layout-columns', onclick: async () => { const a = await this.askFor('Split into several notes', [{ key: 'how', label: 'How', options: [['every', 'Every N pages'], ['ranges', 'At these ranges']] }, { key: 'value', label: 'N or the ranges', value: '1', hint: 'A number (1 = one note per page) or ranges like 1-3, 4-9, 10-' }], 'Split'); if (a) this.tool('pdf.split', a.how === 'every' ? { every: Number(a.value) || 1 } : { ranges: a.value }); } },
        { label: 'Merge with other PDFs…', icon: 'merge', onclick: () => this.merge(otherNotes) },
        { label: 'Open on the PDF page (no new note)', icon: 'file-pdf', onclick: async () => {        // 0.24
          try { const r = await api.post('/api/v1/pdf/from-note', { note: this.note.id }); location.hash = '#/pdf'; toast(`“${r.name}” is on the PDF page`); }
          catch (e) { toast(e.message, 'error'); } } },
        { label: 'Pages to pictures…', icon: 'file-image', onclick: () => this.toImages() },
        { label: 'Text of the PDF as a note', icon: 'file-doc', onclick: () => this.tool('pdf.text') },
        { label: 'Title and author…', icon: 'rename', onclick: async () => { const a = await this.askFor('Title and author', [{ key: 'title', label: 'Title', value: this.note.title }, { key: 'author', label: 'Author' }], 'Save'); if (a) this.tool('pdf.metadata', a); } },
        { label: 'Sign…', icon: 'signature', onclick: () => chooseSignature(anchor, (sig) => this.sign(sig)) },
        { label: 'New signature…', icon: 'plus', onclick: () => newSignature() },
        { label: 'Manage signatures…', icon: 'gear', onclick: () => manageSignatures() },
        { label: 'Protect with a password…', icon: 'key', onclick: async () => { const a = await this.askFor('Protect with a password', [{ key: 'password', label: 'Password', type: 'password', hint: 'Needed to open the file in any reader. Mona does not keep it.' }], 'Protect'); if (a && a.password) this.tool('pdf.protect', a); } },
        { label: 'Remove the password…', icon: 'shield', onclick: async () => { const a = await this.askFor('Remove the password', [{ key: 'password', label: 'Current password', type: 'password' }], 'Remove'); if (a) this.tool('pdf.unlock', a); } },
        { label: 'Copy with the highlights written in', icon: 'highlight', onclick: () => this.tool('pdf.annotate') },
      ];
    } else if (this.kind === 'image') {
      items = [
        { label: 'Rotate right', icon: 'rotate', onclick: () => this.tool('image.edit', { rotate: 90 }) },
        { label: 'Rotate left', icon: 'rotate', onclick: () => this.tool('image.edit', { rotate: 270 }) },
        { label: 'Flip horizontally', icon: 'compare', onclick: () => this.tool('image.edit', { flip: 'h' }) },
        { label: 'Flip vertically', icon: 'compare', onclick: () => this.tool('image.edit', { flip: 'v' }) },
        { label: 'Resize…', icon: 'full', onclick: async () => { const a = await this.askFor('Resize', [{ key: 'percent', label: 'Percent', type: 'number', value: '50', hint: 'Or leave empty and give a width or height in pixels' }, { key: 'width', label: 'Width (px)', type: 'number' }, { key: 'height', label: 'Height (px)', type: 'number' }], 'Resize'); if (a) this.tool('image.edit', { percent: Number(a.percent) || 0, width: Number(a.width) || 0, height: Number(a.height) || 0 }); } },
        { label: 'Crop…', icon: 'scan', onclick: async () => { const a = await this.askFor('Crop (percent of the picture)', [{ key: 'left', label: 'From the left', type: 'number', value: '0' }, { key: 'top', label: 'From the top', type: 'number', value: '0' }, { key: 'right', label: 'From the right', type: 'number', value: '0' }, { key: 'bottom', label: 'From the bottom', type: 'number', value: '0' }], 'Crop'); if (a) this.tool('image.edit', { crop: [a.left / 100, a.top / 100, 1 - a.right / 100, 1 - a.bottom / 100] }); } },
        { label: 'Black and white', icon: 'palette', onclick: () => this.tool('image.edit', { grey: true }) },
        { label: 'Compress…', icon: 'compress', onclick: async () => { const a = await this.askFor('Compress the picture', [{ key: 'level', label: 'How much', options: [['light', 'A little'], ['medium', 'Medium'], ['strong', 'Strong']], value: 'medium' }], 'Compress'); if (a) this.tool('image.compress', a); } },
        { label: 'Convert…', icon: 'refresh', onclick: async () => { const a = await this.askFor('Convert to', [{ key: 'format', label: 'Format', options: [['png', 'PNG'], ['jpeg', 'JPEG'], ['webp', 'WebP'], ['pdf', 'PDF'], ['gif', 'GIF'], ['tiff', 'TIFF'], ['bmp', 'BMP']] }], 'Convert'); if (a) this.tool('image.convert', a); } },
        { label: 'Put pictures into one PDF…', icon: 'file-pdf', onclick: () => this.merge(otherNotes, 'image') },
      ];
    }
    if (/\.(docx?|odt|rtf|xlsx?|ods|pptx?|odp|csv|html?)$/i.test(this.meta.name || '')) {
      items.push({ label: 'Make a PDF of it (LibreOffice)', icon: 'file-pdf', onclick: () => this.tool('doc.pdf') });
    }
    items.push({ label: 'Download', icon: 'download', onclick: () => this.download() });
    if (this.kind === 'pdf') items.push({ label: 'Download with the highlights', icon: 'download', onclick: () => this.download(true) });
    items.push({ label: 'Replace with another file…', icon: 'upload', onclick: () => this.replaceWith() });
    if (this.note.versions || (this.meta.rev || 1) > 1) items.push({ label: 'Undo the last change', icon: 'undo', onclick: () => this.undo() });
    menu(anchor, items);
  }

  async merge(otherNotes, kind = 'pdf') {
    const others = (otherNotes || []).filter((n) => n.id !== this.note.id && n.kind === 'file' &&
      (kind === 'pdf' ? /\.pdf$/i.test((n.file || {}).name || n.preview || '') : /\.(png|jpe?g|webp|gif|bmp|tiff?)$/i.test((n.file || {}).name || n.preview || '')));
    if (!others.length) { toast(kind === 'pdf' ? 'Import another PDF into Notes first.' : 'Import more pictures into Notes first.'); return; }
    const boxes = others.map((n) => ({ n, cb: h('input', { type: 'checkbox' }) }));
    const ok = await dialog(kind === 'pdf' ? 'Merge with' : 'Pictures to add', h('div', { class: 'tool-form' },
      h('p', { class: 'muted small-text' }, 'This note comes first, then the ones you tick, in this order.'),
      boxes.map(({ n, cb }) => h('label', { class: 'check-line' }, cb, h('span', {}, n.title)))),
    [{ label: 'Cancel', value: () => null }, { label: kind === 'pdf' ? 'Merge' : 'Make the PDF', kind: 'primary', value: () => true }]);
    if (!ok) return;
    const ids = [this.note.id, ...boxes.filter((b) => b.cb.checked).map((b) => b.n.id)];
    if (ids.length < 2) return;
    try {
      const r = await api.post('/api/v1/notes/tools/merge', { ids });
      this.hooks.created(r.created || []);
      toast('New note: ' + ((r.created || [])[0] || {}).title);
    } catch (e) { toast(e.message, 'error'); }
  }

  async toImages() {
    if (!this.reader) return;
    const pages = this.reader.pageCount;
    const a = await this.askFor('Pages to pictures', [{ key: 'pages', label: 'Pages', value: String(this.current()), hint: `Like 1-3, 5 or "all" (${pages} pages)` },
      { key: 'format', label: 'Format', options: [['png', 'PNG (sharp, larger)'], ['jpeg', 'JPEG (smaller)']] }], 'Make pictures');
    if (!a) return;
    let list = [];
    const spec = String(a.pages || '').trim().toLowerCase();
    if (!spec || spec === 'all') list = Array.from({ length: pages }, (_, i) => i + 1);
    else for (const part of spec.split(/[\s,;]+/)) {
      const m = part.match(/^(\d*)-(\d*)$/);
      if (m) { for (let p = Number(m[1] || 1); p <= Number(m[2] || pages); p++) list.push(p); } else if (/^\d+$/.test(part)) list.push(Number(part));
    }
    list = list.filter((p) => p >= 1 && p <= pages).slice(0, 200);
    if (!list.length) { toast('No such page', 'error'); return; }
    const made = [];
    const type = a.format === 'jpeg' ? 'image/jpeg' : 'image/png';
    for (const p of list) {
      const blob = await this.reader.pageImage(p, 2, type);
      const name = `${(this.note.title || 'page').replace(/[\\/:*?"<>|]+/g, '_')} (page ${p}).${a.format === 'jpeg' ? 'jpg' : 'png'}`;
      try {
        made.push(await api.request('POST', `/api/v1/notes/import?name=${encodeURIComponent(name)}&project=${encodeURIComponent(this.note.project || '')}`, blob, { type }));
      } catch (e) { toast(e.message, 'error'); break; }
    }
    if (made.length) { this.hooks.created(made); toast(made.length === 1 ? 'New note: ' + made[0].title : `${made.length} pictures added to Notes`); }
  }

  replaceWith() {
    const input = h('input', { type: 'file', style: { display: 'none' }, onchange: async () => {
      const f = input.files[0];
      input.remove();
      if (!f) return;
      if (!(await confirmDialog('Replace the file', `Replace “${this.meta.name}” with “${f.name}”? The current file stays available with Undo.`, 'Replace'))) return;
      try {
        const n = await api.request('PUT', `/api/v1/notes/${encodeURIComponent(this.note.id)}/file?name=${encodeURIComponent(f.name)}&highlights=0`, f, { type: f.type || 'application/octet-stream' });
        this.note = n;
        this.hooks.changed(n, true);
      } catch (e) { toast(e.message, 'error'); }
    } });
    document.body.append(input);
    input.click();
  }

  destroy() {
    if (this.reader) this.reader.destroy();
    if (this.free) this.free();
    this.reader = null;
  }
}
