// Notes (0.11): as many notes as you like — a title, Markdown text, a project, tags and a pin — with a list you
// can search and filter, several notes open at once as tabs, and on the phone the list, then the note. Every note
// saves by itself on the engine (your server when you use one), so you continue on the PC what you wrote on the
// phone; a change saved meanwhile on another device is never overwritten (keep yours, take theirs or keep both).
// Text typed while the connection is lost stays on the device and is saved when you are online again.
// 0.15: plain-text notes, and files as notes — import (button or drop) a Markdown or text file, a PDF, a picture or
// any file; PDFs open in the reader (highlights, Ask Mona, tools), pictures can be edited, every change is on the
// engine, and the reading goes on where it stopped, on any device.
// 0.22: dictate into a note with the microphone of the message box (same button, Ctrl+Space, hold F11), and turn
// long written or dictated notes into a structured prompt — written by the model you pick, then sent to a new or an
// existing chat or project, with the model that answers chosen again before it goes.
// 0.23: pictures in a note (a photo from the camera, or pictures of the device), and photos of paper: handwritten
// notes become text, a sketch a clean redrawn drawing. The photo of paper is deleted on the server once read.
import { api } from './api.js';
import { h, icon, button, toast, dialog, confirmDialog, put, markdown, timeAgo, menu } from './ui.js';
import { FileNoteView, AskPanel, saveBlob } from './notefile.js';
import { kindIcon } from './preview.js';
import { Dictation } from './voice.js';
import { pickPhoto, shrink, photoMenu, svgUrl } from './capture.js';
import { Home, pdfThumb, textThumb, imageThumb, byName } from './home.js';
import { api as client } from './api.js';

const DRAFTS = 'mona-note-drafts';
const OPEN = 'mona-notes-open';

function load(key, fallback) { try { return JSON.parse(localStorage.getItem(key) || 'null') ?? fallback; } catch { return fallback; } }
function store(key, value) { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, JSON.stringify(value)); } catch {} }
function phone() { return window.matchMedia && window.matchMedia('(max-width: 760px), (max-height: 500px) and (orientation: landscape) and (max-width: 1000px)').matches; }

export class NotesView {
  constructor(state, hooks) {
    this.state = state;
    this.hooks = hooks;
    this.notes = [];
    this.tags = [];
    this.filter = { q: '', project: '__all', tag: '' };
    this.open = load(OPEN, []);                       // ids of the notes open as tabs (this device)
    this.current = null;                              // the note in the editor: {id, title, body, …, version}
    this.dirty = false;
    this.timer = null;
    this.saving = false;
    this.preview = false;
  }

  // ------------------------------------------------------------------ layout
  async mount(container, arg) {
    this.search = h('input', { type: 'search', class: 'notes-search', placeholder: 'Search notes', 'aria-label': 'Search notes',
      oninput: () => { this.filter.q = this.search.value; this.refreshList(); } });
    this.projectSel = h('select', { 'aria-label': 'Project', onchange: () => { this.filter.project = this.projectSel.value; this.refreshList(); } });
    this.listEl = h('div', { class: 'notes-list', role: 'list' });
    this.tagsEl = h('div', { class: 'notes-tags' });
    this.tabsEl = h('div', { class: 'notes-tabs', role: 'tablist' });
    this.editorEl = h('div', { class: 'notes-editor-pane' });
    this.status = h('span', { class: 'muted small-text', role: 'status' });
    this.root = h('div', { class: 'notes-shell' },
      h('aside', { class: 'notes-side' },
        h('div', { class: 'notes-side-head' }, this.search,
          button('New', { kind: 'primary small', icon: 'plus', onclick: () => this.create() })),
        h('div', { class: 'notes-filters' }, this.projectSel,
          this.newMenuBtn = button('More ways to add', { kind: 'small', icon: 'chevron-down', iconOnly: true, onclick: () => this.newMenu(this.newMenuBtn) }),
          this.scanBtn = button('Photo of notes', { kind: 'small', icon: 'camera', iconOnly: true, title: 'A photo of handwritten notes or a sketch becomes a new note', onclick: () => this.scanMenu(this.scanBtn, true) }),
          button('Import', { kind: 'small', icon: 'import', iconOnly: true, onclick: () => this.pickFiles() })),
        this.tagsEl, this.listEl),
      h('section', { class: 'notes-main' }, this.tabsEl, this.editorEl));
    container.append(h('div', { class: 'chat' }, h('div', { class: 'topbar' }, this.hooks.menuButton(),
      h('div', { class: 'titles' }, h('h1', {}, 'Notes')), this.status), this.root));
    // 0.15: drop files anywhere on Notes to import them
    this.root.addEventListener('dragover', (e) => { if ([...(e.dataTransfer.types || [])].includes('Files')) { e.preventDefault(); this.root.classList.add('dropping'); } });
    this.root.addEventListener('dragleave', (e) => { if (e.target === this.root) this.root.classList.remove('dropping'); });
    this.root.addEventListener('drop', (e) => {
      if (!e.dataTransfer.files || !e.dataTransfer.files.length) return;
      e.preventDefault();
      this.root.classList.remove('dropping');
      this.importFiles([...e.dataTransfer.files]);
    });
    this.fillProjects();
    await this.refreshList();
    // 0.24: Notes opens on all your notes (cards); a note asked for (a link, a search) opens directly
    if (arg) await this.show(arg);
    else { this.current = null; this.renderEditor(); }
  }

  // 0.24: the start screen of Notes: ways to start, then every note as a card with a preview (its text, its first
  // PDF page or its picture). The list on the left comes back when a note is open.
  renderHome() {
    const notes = this.notes || [];
    const home = new Home({
      bare: true,
      choices: [
        { title: 'New note', text: 'Markdown with formulas, or plain text.', icon: 'notes', onclick: () => this.create() },
        { title: 'Photo of notes', text: 'Handwritten notes become text, a sketch a clean drawing.', icon: 'camera', onclick: (e) => this.scanMenu(e.currentTarget, true) },
        { title: 'Import a file', text: 'A PDF, a picture, a Markdown or text file — read, highlight and ask Mona about it.', icon: 'import', onclick: () => this.pickFiles() },
      ],
      heading: 'Notes', items: notes, sortKey: 'mona-notes-sort',
      sorts: [['recent', 'Last changed', (a, b) => Date.parse(b.updated || 0) - Date.parse(a.updated || 0)], ['title', 'Title', byName('title')],
        ['pinned', 'Pinned first', (a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0) || Date.parse(b.updated || 0) - Date.parse(a.updated || 0)]],
      search: (n) => (n.title || '') + ' ' + (n.preview || '') + ' ' + (n.tags || []).join(' '),
      empty: { icon: 'notes', title: this.filter.q || this.filter.tag ? 'No note matches.' : 'No notes yet.', text: 'Write one, take a photo of paper, or import a file.' },
      card: (n) => {
        const file = n.kind === 'file' ? (n.file || {}) : null;
        const isPdf = file && /pdf/.test(file.mime || '') ;
        const isPic = file && /^image\//.test(file.mime || '');
        return {
          title: n.title || 'Untitled', icon: file ? kindIcon(file.name || '') : n.kind === 'txt' ? 'file' : 'notes',
          meta: [this.projectName(n.project), (n.tags || []).slice(0, 3).map((t) => '#' + t).join(' ')].filter(Boolean).join(' · '),
          changed: Date.parse(n.updated) / 1000,
          badge: n.pinned ? icon('pin', 'pin') : null,
          thumb: isPdf ? (box) => pdfThumb(box, `/api/v1/notes/${n.id}/file`)
            : isPic ? async (box) => { const r = await client.request('GET', `/api/v1/notes/${n.id}/file`, undefined, { raw: true }); await imageThumb(box, URL.createObjectURL(await r.blob())); }
            : n.preview ? (box) => textThumb(box, n.preview) : null,
          open: () => this.show(n.id),
        };
      },
    });
    home.render(this.editorEl);
  }

  fillProjects() {
    const projects = this.state.projects || [];
    put(this.projectSel, h('option', { value: '__all' }, 'All projects'), h('option', { value: '' }, 'No project'),
      projects.map((p) => h('option', { value: p.id }, p.name)));
    this.projectSel.value = this.filter.project;
  }

  projectName(id) { return ((this.state.projects || []).find((p) => p.id === id) || {}).name || ''; }

  async refreshList() {
    const params = new URLSearchParams();
    if (this.filter.q) params.set('q', this.filter.q);
    if (this.filter.project !== '__all') params.set('project', this.filter.project);
    if (this.filter.tag) params.set('tag', this.filter.tag);
    let r;
    try { r = await api.get('/api/v1/notes?' + params.toString()); } catch (e) { this.status.textContent = 'Offline: ' + e.message; return; }
    this.notes = r.notes || [];
    this.tags = r.tags || [];
    put(this.tagsEl, this.tags.map((t) => h('button', { class: 'chip' + (this.filter.tag === t ? ' active' : ''), type: 'button',
      onclick: () => { this.filter.tag = this.filter.tag === t ? '' : t; this.refreshList(); } }, '#' + t)));
    if (!this.current && this.editorEl && this.root.classList.contains('home-mode')) this.renderHome();
    put(this.listEl, this.notes.length ? this.notes.map((n) => this.listItem(n))
      : h('div', { class: 'notes-empty' }, h('p', { class: 'muted' }, this.filter.q || this.filter.tag ? 'No note matches.' : 'No notes yet.'),
        button('Write a note', { icon: 'plus', onclick: () => this.create() })));
  }

  listItem(n) {
    const proj = this.projectName(n.project);
    return h('button', { class: 'note-item' + (this.current && this.current.id === n.id ? ' active' : ''), type: 'button',
      role: 'listitem', 'data-note': n.id, onclick: () => this.show(n.id) },
    h('div', { class: 'note-item-head' }, n.pinned ? icon('pin', 'pin') : null,
      n.kind === 'file' ? icon(kindIcon((n.file || {}).name || ''), 'note-kind') : n.kind === 'txt' ? icon('file', 'note-kind') : null,
      h('strong', {}, n.title || 'Untitled'),
      h('small', { class: 'muted' }, timeAgo(Date.parse(n.updated) / 1000))),
    n.preview ? h('div', { class: 'note-preview' }, n.preview) : null,
    proj || (n.tags || []).length ? h('div', { class: 'note-meta' }, proj ? h('span', { class: 'chip small' }, proj) : null,
      (n.tags || []).slice(0, 4).map((t) => h('span', { class: 'muted' }, '#' + t))) : null);
  }

  renderTabs() {
    put(this.tabsEl, this.open.map((id) => {
      const n = this.notes.find((x) => x.id === id) || (this.current && this.current.id === id ? this.current : null);
      const active = this.current && this.current.id === id;
      return h('div', { class: 'note-tab' + (active ? ' active' : ''), role: 'tab', 'aria-selected': String(!!active) },
        h('button', { type: 'button', class: 'note-tab-title', onclick: () => this.show(id) }, (n && n.title) || 'Note'),
        h('button', { type: 'button', class: 'note-tab-close', 'aria-label': 'Close', onclick: () => this.closeTab(id) }, icon('close')));
    }));
  }

  goHome() { return this.flush().then(() => { this.current = null; this.renderEditor(); this.refreshList(); }); }

  renderEditor() {
    this.root.classList.toggle('editing', !!this.current);
    this.root.classList.toggle('home-mode', !this.current);           // 0.24: all notes as cards, like Posters
    this.renderTabs();
    if (!this.current) { this.renderHome(); return; }
    const n = this.current;
    if (this.fileView && (n.kind !== 'file' || this.fileView.note.id !== n.id)) { this.fileView.destroy(); this.fileView = null; }
    if (this.ask && this.ask.note.id !== n.id) { this.ask.close(); this.ask = null; }
    if (n.kind === 'file') { this.renderFile(); return; }
    this.titleIn = h('input', { class: 'note-title', value: n.title || '', placeholder: 'Title', 'aria-label': 'Title',
      oninput: () => this.changed() });
    const plain = n.kind === 'txt';
    if (plain) this.preview = false;
    this.body = h('textarea', { class: 'note-body' + (plain ? ' plain' : ''), placeholder: plain ? 'Write… (plain text)' : 'Write… (Markdown: # heading, - list, **bold**, $x^2$, CO2)', 'aria-label': 'Note',
      spellcheck: 'true', oninput: () => this.changed() });
    this.body.value = n.body || '';
    this.previewEl = h('div', { class: 'note-rendered body' });
    const proj = h('select', { 'aria-label': 'Project', onchange: () => { this.current.project = proj.value; this.changed(true); } },
      h('option', { value: '' }, 'No project'), (this.state.projects || []).map((p) => h('option', { value: p.id }, p.name)));
    proj.value = n.project || '';
    this.tagsIn = h('input', { class: 'note-tags-in', value: (n.tags || []).map((t) => '#' + t).join(' '), placeholder: '#tags',
      'aria-label': 'Tags', onchange: () => this.changed(true) });
    const pin = button(n.pinned ? 'Pinned' : 'Pin', { kind: 'small' + (n.pinned ? ' active' : ''), icon: 'pin',
      onclick: () => { this.current.pinned = !this.current.pinned; this.changed(true); this.renderEditor(); } });
    const view = plain ? h('span', { class: 'chip small' }, 'Plain text') : button(this.preview ? 'Edit' : 'Preview', { kind: 'small', icon: this.preview ? 'edit' : 'eye',
      onclick: () => { if (!this.preview) this.current.body = this.body.value; this.preview = !this.preview; this.renderEditor(); } });
    const askBtn = button('Ask Mona', { kind: 'small', icon: 'ai', onclick: () => this.openAsk() });
    // 0.22: the microphone of the message box, for the note (same button and shortcuts), and notes → prompt
    const mic = button('Voice (hold F11, or Ctrl+Space)', { icon: 'mic', iconOnly: true, kind: 'ghost mic', onclick: () => this.dictate() });
    mic.setAttribute('aria-pressed', 'false');
    this.setDictation(mic);
    const picBtn = button('Picture', { icon: 'image', iconOnly: true, kind: 'ghost', title: 'Add a photo or a picture; a photo of handwritten notes or of a sketch', onclick: () => this.pictureMenu(picBtn) });
    const promptBtn = button('To prompt', { kind: 'small', icon: 'prompt-magic', title: 'Turn these notes into a structured prompt, then send it to a chat or a project', onclick: () => this.toPrompt() });
    const more = button('More', { kind: 'ghost small', icon: 'more', iconOnly: true, onclick: () => this.moreMenu(more) });
    const back = phone() ? button('Notes', { kind: 'ghost small', icon: 'chevron-left', onclick: async () => { await this.flush(); this.current = null; this.renderEditor(); this.refreshList(); } }) : null;
    this.saveState = h('span', {}, '');
    put(this.editorEl, h('div', { class: 'note-editor' },
      h('div', { class: 'note-toolbar' }, back, proj, this.tagsIn, h('span', { class: 'grow' }), mic, plain ? null : picBtn, pin, view, promptBtn, askBtn, more),
      this.titleIn, this.preview ? this.previewEl : this.body,
      h('div', { class: 'note-foot muted small-text' }, `Created ${new Date(n.created).toLocaleDateString()}`, this.saveState)));
    if (this.ask) this.editorEl.append(this.ask.el);
    if (this.preview) { this.previewEl.innerHTML = markdown(n.body || '') || '<p class="muted">Empty</p>'; this.fillPictures(this.previewEl, n.id); }
  }

  // ------------------------------------------------------------------ 0.23: pictures, and photos of paper
  // The pictures of a rendered note (![caption](picture:name)), fetched with the engine's key
  fillPictures(root, noteId) {
    this.pictures = this.pictures || new Map();
    for (const img of root.querySelectorAll('img[data-note-image]')) {
      const key = noteId + '/' + img.dataset.noteImage;
      if (!this.pictures.has(key)) {
        const p = api.request('GET', `/api/v1/notes/${noteId}/images/${encodeURIComponent(img.dataset.noteImage)}`, undefined, { raw: true })
          .then((r) => r.blob()).then((b) => URL.createObjectURL(b));
        p.catch(() => this.pictures.delete(key));
        this.pictures.set(key, p);
      }
      this.pictures.get(key).then((u) => { img.src = u; }).catch(() => { img.replaceWith(h('span', { class: 'muted small-text' }, '(picture missing: ' + img.dataset.noteImage + ')')); });
    }
  }

  // Text put in the note at the caret, on lines of its own (the note switches from Preview to Edit for it)
  insertText(text) {
    if (!this.current) return;
    if (this.preview) { this.current.body = this.body ? this.body.value : this.current.body; this.preview = false; this.renderEditor(); }
    const el = this.body;
    const at = el === document.activeElement || el.selectionStart ? el.selectionStart : el.value.length;
    const before = el.value.slice(0, at); const after = el.value.slice(el.selectionEnd ?? at);
    const piece = (before && !before.endsWith('\n') ? '\n' : '') + text + (after && !after.startsWith('\n') ? '\n' : '');
    el.setRangeText(piece, at, el.selectionEnd ?? at, 'end');
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.focus();
  }

  async uploadPicture(noteId, file) {
    const small = /svg|gif/i.test(file.type || file.name) ? file : await shrink(file, 2400, 0.86);
    return api.request('POST', `/api/v1/notes/${noteId}/images?name=${encodeURIComponent(file.name || 'photo.jpg')}`, small);
  }

  async addPictures(camera) {
    const n = this.current;
    if (!n) return;
    const files = await pickPhoto({ camera, multiple: !camera });
    if (!files.length) return;
    const refs = [];
    for (const file of files) {
      try { refs.push((await this.uploadPicture(n.id, file)).ref); } catch (e) { toast(`${file.name}: ${e.message}`, 'error'); }
    }
    if (!refs.length) return;
    this.insertText(refs.join('\n\n'));
    toast(refs.length === 1 ? 'Picture added (Preview shows it)' : `${refs.length} pictures added (Preview shows them)`);
  }

  pictureMenu(anchor) {
    menu(anchor, [
      { label: 'Take a photo', icon: 'camera', onclick: () => this.addPictures(true) },
      { label: 'Add pictures…', icon: 'image', onclick: () => this.addPictures(false) },
      '-',
      { label: 'Photo of handwritten notes → text', icon: 'edit', onclick: () => this.scanMenu(anchor, false, 'notes') },
      { label: 'Photo of a sketch → clean drawing', icon: 'pen', onclick: () => this.scanMenu(anchor, false, 'sketch') },
    ]);
  }

  // photos of paper: `fresh` makes a new note; otherwise the result goes into the open note
  scanMenu(anchor, fresh, only = '') {
    const items = [
      { label: 'Photo of handwritten notes', kind: 'notes', icon: 'camera', run: (r) => this.reviewNotes(r, fresh) },
      { label: 'Photo of a sketch', kind: 'sketch', icon: 'pen', run: (r) => this.placeSketch(r, fresh) },
    ].filter((it) => !only || it.kind === only);
    photoMenu(anchor, items);
  }

  async reviewNotes(r, fresh) {
    const area = h('textarea', { class: 'prompt-text', rows: 12, 'aria-label': 'The notes read from the photo' });
    area.value = r.markdown || '';
    const title = h('input', { type: 'text', value: r.title || '', 'aria-label': 'Title' });
    const shots = (r.drawings || []).map((svg, i) => h('figure', { class: 'capture-drawing' }, h('img', { src: svgUrl(svg), alt: 'Drawing ' + (i + 1) }), h('figcaption', {}, 'Drawing ' + (i + 1))));
    const canAdd = !fresh && this.current && this.current.kind !== 'file';
    const answer = await dialog('Your notes, read from the photo', h('div', { class: 'form' },
      h('p', { class: 'muted small-text' }, 'Check and correct the text; [?] marks a word that could not be read. The photo itself was not kept.'),
      fresh || !canAdd ? h('label', { class: 'field' }, h('span', {}, 'Title'), title) : null, area,
      shots.length ? h('div', { class: 'capture-drawings' }, shots) : null),
    [{ label: 'Discard' }, canAdd ? { label: 'New note', value: () => 'new' } : null, { label: canAdd ? 'Add to this note' : 'Create the note', kind: 'primary', value: () => (canAdd ? 'add' : 'new') }].filter(Boolean));
    if (answer !== 'add' && answer !== 'new') return;
    let target = this.current;
    if (answer === 'new') {
      await this.flush();
      const project = this.filter.project !== '__all' ? this.filter.project : '';
      try { target = await api.post('/api/v1/notes', { title: title.value.trim(), body: '', kind: 'md', project }); } catch (e) { toast(e.message, 'error'); return; }
    }
    // each drawing becomes a picture of the note, in the place the notes gave it
    let text = area.value;
    for (const [i, svg] of (r.drawings || []).entries()) {
      let ref = '';
      try { ref = (await this.uploadPicture(target.id, new File([svg], `drawing-${i + 1}.svg`, { type: 'image/svg+xml' }))).ref; } catch (e) { toast(e.message, 'error'); continue; }
      const mark = new RegExp(`^\\s*\\[\\[drawing ${i + 1}\\]\\]\\s*$`, 'mi');
      text = mark.test(text) ? text.replace(mark, ref) : text + '\n\n' + ref;
    }
    text = text.replace(/^\s*\[\[drawing \d+\]\]\s*$/gmi, '');
    if (answer === 'new') {
      try { target = await api.put('/api/v1/notes/' + target.id, { title: title.value.trim(), body: text }); } catch (e) { toast(e.message, 'error'); return; }
      await this.refreshList();
      this.preview = true;
      await this.show(target.id);
      toast('New note from your photo');
    } else this.insertText(text);
  }

  async placeSketch(r, fresh) {
    const answer = await dialog(r.traced ? 'Your sketch, redrawn' : 'Your sketch, redrawn cleanly', h('div', { class: 'form' },
      h('figure', { class: 'capture-drawing big' }, h('img', { src: svgUrl(r.svg), alt: r.title || 'Sketch' })),
      h('p', { class: 'muted small-text' }, (r.traced ? 'Redrawn on the computer where Mona runs, without AI: the strokes are kept, cleaned and smoothed.' : 'Redrawn as a clean vector drawing.') + ' It is kept as an SVG: sharp at any size. The photo itself was not kept.')),
    [{ label: 'Discard' }, { label: fresh || !this.current || this.current.kind === 'file' ? 'Create a note with it' : 'Add to this note', kind: 'primary', value: () => 'ok' }]);
    if (answer !== 'ok') return;
    const name = (r.title || 'sketch').replace(/[^A-Za-z0-9 _-]+/g, '').trim().replace(/\s+/g, '-').slice(0, 40) || 'sketch';
    if (fresh || !this.current || this.current.kind === 'file') {
      await this.flush();
      let n;
      try { n = await api.post('/api/v1/notes', { title: r.title || 'Sketch', body: '', kind: 'md' }); } catch (e) { toast(e.message, 'error'); return; }
      try {
        const ref = (await this.uploadPicture(n.id, new File([r.svg], name + '.svg', { type: 'image/svg+xml' }))).ref;
        await api.put('/api/v1/notes/' + n.id, { title: r.title || 'Sketch', body: ref + '\n' });
      } catch (e) { toast(e.message, 'error'); return; }
      await this.refreshList();
      this.preview = true;
      await this.show(n.id);
      return;
    }
    try { this.insertText((await this.uploadPicture(this.current.id, new File([r.svg], name + '.svg', { type: 'image/svg+xml' }))).ref); }
    catch (e) { toast(e.message, 'error'); }
  }

  // ------------------------------------------------------------------ 0.22: dictation, as in the message box
  setDictation(button) {
    if (this.dictation) this.dictation.destroy();
    this.dictation = new Dictation({ button, api, toast, target: () => {
      if (this.preview) { this.preview = false; this.renderEditor(); }          // words go into the text, not its preview
      return this.body && this.body.isConnected ? this.body : null;
    } });
  }

  dictate() {
    if (this.preview && this.current && this.current.kind !== 'file') {
      // the note is switched to its text first; the new button takes over the recording
      this.preview = false; this.renderEditor();
    }
    if (this.dictation) this.dictation.toggle();
  }

  // ------------------------------------------------------------------ 0.22: notes → prompt → a chat or a project
  backendChoices() { return [['auto', 'The default model (Settings › Models & usage)']].concat((this.state.backends || []).map((b) => [b.key, b.label])); }

  async toPrompt() {
    const n = this.current;
    if (!n) return;
    await this.flush();
    try { this.state.backends = (await api.get('/api/v1/backends')).backends; } catch {}
    const whole = n.kind === 'file' ? '' : (this.body ? this.body.value : n.body || '');
    const picked = this.body && this.body.selectionEnd > this.body.selectionStart ? this.body.value.slice(this.body.selectionStart, this.body.selectionEnd).trim() : '';
    if (n.kind !== 'file' && !whole.trim()) { toast('This note is empty: write or dictate something first'); return; }
    const model = h('select', { 'aria-label': 'Model that writes the prompt' }, this.backendChoices().map(([k, l]) => h('option', { value: k }, l)));
    const onlySel = picked.length > 20 ? h('input', { type: 'checkbox' }) : null;
    const style = h('input', { type: 'text', placeholder: 'Optional: for whom, how detailed, which language …', 'aria-label': 'Wishes for the prompt' });
    const first = await dialog('Notes to prompt', h('div', { class: 'form' },
      h('p', { class: 'muted small-text' }, 'A model rewrites your notes as one structured prompt: goal, context, steps, constraints, expected result. You read and change it before it is sent anywhere.'),
      h('label', { class: 'field' }, h('span', {}, 'Model that writes the prompt'), model),
      onlySel ? h('label', { class: 'check' }, onlySel, ' Only the selected text') : null,
      h('label', { class: 'field' }, h('span', {}, 'Wishes'), style)),
    [{ label: 'Cancel' }, { label: 'Write the prompt', kind: 'primary', icon: 'prompt-magic', value: () => 'go' }]);
    if (first !== 'go') return;
    const text = await this.writePrompt(n, { backend: model.value, text: onlySel && onlySel.checked ? picked : '', style: style.value.trim() });
    if (text === null) return;
    await this.sendPrompt(n, text, { backend: model.value, text: onlySel && onlySel.checked ? picked : '', style: style.value.trim() });
  }

  // the model at work: the prompt appears as it is written; Cancel stops it
  async writePrompt(n, options) {
    let job;
    try { job = (await api.post(`/api/v1/notes/${n.id}/prompt`, options)).job; } catch (e) { toast(e.message, 'error'); return null; }
    const preview = h('pre', { class: 'prompt-stream', 'aria-live': 'polite' }, '');
    const state = h('span', { class: 'muted small-text', role: 'status' }, 'The model is writing…');
    let cancelled = false; let result = null; let closeIt = null;
    const shown = dialog('Writing the prompt', h('div', { class: 'form' }, state, preview), [{ label: 'Cancel', value: () => { cancelled = true; return 'cancel'; } }]);
    shown.then(() => { cancelled = cancelled || !result; });
    closeIt = () => { const o = preview.closest('.overlay'); if (o) o.remove(); };
    while (!cancelled) {
      await new Promise((r) => setTimeout(r, 450));
      if (cancelled) break;
      let r;
      try { r = await api.get('/api/v1/notes/prompt/' + job); } catch (e) { result = { state: 'error', error: e.message }; break; }
      if (r.state === 'running') { preview.textContent = r.text || ''; preview.scrollTop = preview.scrollHeight; if (r.info) state.textContent = r.info; continue; }
      result = r;
      break;
    }
    if (cancelled && !result) { api.del('/api/v1/notes/prompt/' + job).catch(() => {}); return null; }
    closeIt();
    if (result.state === 'asking') { toast(result.error, 'error'); location.hash = '#/chat/' + result.chat; return null; }
    if (result.state !== 'done') { toast('No prompt was written: ' + (result.error || 'the model stopped'), 'error'); return null; }
    return result.text;
  }

  // read, change, choose where it goes and which model answers, send
  async sendPrompt(n, text, options) {
    let chats = [];
    try { chats = (await api.get('/api/v1/chats')).chats || []; } catch {}
    const projects = this.state.projects || [];
    const area = h('textarea', { class: 'prompt-text', rows: 14, 'aria-label': 'The prompt', spellcheck: 'true' });
    area.value = text;
    const where = h('select', { 'aria-label': 'Send to' }, [['new-chat', 'A new chat'], ['new-project', 'A new project'], ['chat', 'An existing chat'], ['project', 'An existing project']]
      .filter(([k]) => (k !== 'chat' || chats.length) && (k !== 'project' || projects.length)).map(([k, l]) => h('option', { value: k }, l)));
    const chatSel = h('select', { 'aria-label': 'Chat' }, chats.slice(0, 200).map((c) => h('option', { value: c.id }, (c.title || 'Chat') + (c.project ? ' · ' + this.projectName(c.project) : ''))));
    const projSel = h('select', { 'aria-label': 'Project' }, projects.map((p) => h('option', { value: p.id, selected: p.id === n.project }, p.name)));
    const projName = h('input', { type: 'text', placeholder: 'Project name', value: n.title || '', 'aria-label': 'Name of the new project' });
    const model = h('select', { 'aria-label': 'Model that answers' }, this.backendChoices().map(([k, l]) => h('option', { value: k }, l)));
    const extra = h('div', {});
    const sync = () => {
      const k = where.value;
      put(extra, k === 'chat' ? h('label', { class: 'field' }, h('span', {}, 'Chat'), chatSel) : k === 'project' ? h('label', { class: 'field' }, h('span', {}, 'Project'), projSel)
        : k === 'new-project' ? h('label', { class: 'field' }, h('span', {}, 'Name of the new project'), projName) : null);
      if (k === 'chat') { const c = chats.find((x) => x.id === chatSel.value); model.value = (c && c.backend && [...model.options].some((o) => o.value === c.backend)) ? c.backend : 'auto'; }
    };
    where.addEventListener('change', sync);
    chatSel.addEventListener('change', sync);
    sync();
    const answer = await dialog('Your prompt', h('div', { class: 'form prompt-dialog' }, area,
      h('div', { class: 'row' }, h('label', { class: 'field grow' }, h('span', {}, 'Send to'), where), h('label', { class: 'field grow' }, h('span', {}, 'Model that answers'), model)), extra),
    [{ label: 'Close' }, { label: 'Copy', icon: 'copy', value: () => { navigator.clipboard.writeText(area.value).then(() => toast('Prompt copied')).catch(() => toast('Copying is not allowed here', 'error')); return false; } },
      { label: 'Write again', icon: 'refresh', value: () => 'again' }, { label: 'Send', kind: 'primary', icon: 'send', value: () => 'send' }]);
    if (answer === 'again') { const next = await this.writePrompt(n, options); if (next !== null) await this.sendPrompt(n, next, options); return; }
    if (answer !== 'send') return;
    const prompt = area.value.trim();
    if (!prompt) { toast('The prompt is empty'); return; }
    try {
      let chatId = '';
      if (where.value === 'chat') chatId = chatSel.value;
      else {
        let project = '';
        if (where.value === 'project') project = projSel.value;
        else if (where.value === 'new-project') {
          const p = await api.post('/api/v1/projects', { name: projName.value.trim() || n.title || 'New project' });
          project = p.id;
          this.state.projects = (await api.get('/api/v1/projects')).projects || this.state.projects;
        }
        chatId = (await api.post('/api/v1/chats', { project, backend: model.value, title: (n.title || '').slice(0, 60) })).id;
      }
      await api.post(`/api/v1/chats/${chatId}/send`, { text: prompt, backend: model.value });
      toast('Sent');
      location.hash = '#/chat/' + chatId;
    } catch (e) { toast('Not sent: ' + e.message, 'error'); }
  }

  moreMenu(anchor) {
    const n = this.current;
    const asFile = n.kind === 'file';
    menu(anchor, [
      { label: 'Ask Mona (panel)', icon: 'ai', onclick: () => this.openAsk() },
      { label: 'Turn into a prompt…', icon: 'prompt-magic', onclick: () => this.toPrompt() },
      !asFile ? { label: 'Make a PDF of this note', icon: 'file-pdf', onclick: () => this.textTool('text.pdf') } : null,
      !asFile ? { label: 'Download as a file', icon: 'download', onclick: () => saveBlob(new Blob([this.fields().body], { type: 'text/plain' }), (this.fields().title || 'note').replace(/[\\/:*?"<>|]+/g, '_') + (n.kind === 'txt' ? '.txt' : '.md')) } : null,
      !asFile ? { label: n.kind === 'txt' ? 'Turn into a Markdown note' : 'Turn into a plain-text note', icon: 'refresh', onclick: () => { this.current.kind = n.kind === 'txt' ? 'md' : 'txt'; this.changed(true); this.renderEditor(); } } : null,
      asFile ? { label: this.showBody ? 'Hide my notes about it' : 'My notes about it', icon: 'notes', onclick: () => { this.showBody = !this.showBody; this.renderEditor(); } } : null,
      { label: this.current.archived ? 'Restore from the archive' : 'Archive', icon: 'archive', onclick: () => { this.current.archived = !this.current.archived; this.changed(true); setTimeout(() => this.closeTab(this.current.id), 100); } },
      { label: 'Discuss in a new chat', icon: 'chat', onclick: () => { const text = `About my note "${this.titleIn.value}":\n\n${(this.body ? this.body.value : n.body || '').slice(0, 4000)}`; location.hash = '#/chat'; if (this.hooks.newChat) this.hooks.newChat(text); } },
      { label: 'Delete', icon: 'trash', danger: true, onclick: () => this.remove() },
    ].filter(Boolean));
  }

  // ------------------------------------------------------------------ 0.15: files, plain text, Ask Mona
  newMenu(anchor) {
    menu(anchor, [
      { label: 'Markdown note', icon: 'notes', onclick: () => this.create('md') },
      { label: 'Plain-text note', icon: 'file', onclick: () => this.create('txt') },
      { label: 'Import files (Markdown, text, PDF, pictures, anything)…', icon: 'import', onclick: () => this.pickFiles() },
    ]);
  }

  pickFiles() {
    const input = h('input', { type: 'file', multiple: true, style: { display: 'none' }, onchange: () => { const files = [...input.files]; input.remove(); this.importFiles(files); } });
    document.body.append(input);
    input.click();
  }

  async importFiles(files) {
    const project = this.filter.project !== '__all' ? this.filter.project : '';
    let last = null;
    for (const f of files) {
      this.status.textContent = `Importing ${f.name}…`;
      try {
        last = await api.request('POST', `/api/v1/notes/import?name=${encodeURIComponent(f.name)}&project=${encodeURIComponent(project)}`
          + (this.filter.tag ? `&tags=${encodeURIComponent(this.filter.tag)}` : ''), f, { type: f.type || 'application/octet-stream' });
      } catch (e) { toast(`${f.name}: ${e.message}`, 'error'); }
    }
    this.status.textContent = '';
    await this.refreshList();
    if (last) { await this.show(last.id, last); toast(files.length === 1 ? 'Imported' : `${files.length} files imported`); }
  }

  renderFile() {
    const n = this.current;
    const keepAt = this.fileView && this.fileView.reader && this.fileView.note.id === n.id && this.fileView.reader.doc ? this.fileView.reader.where() : null;
    this.titleIn = h('input', { class: 'note-title small', value: n.title || '', placeholder: 'Title', 'aria-label': 'Title', oninput: () => this.changed() });
    this.tagsIn = h('input', { class: 'note-tags-in', value: (n.tags || []).map((t) => '#' + t).join(' '), placeholder: '#tags', 'aria-label': 'Tags', onchange: () => this.changed(true) });
    const proj = h('select', { 'aria-label': 'Project', onchange: () => { this.current.project = proj.value; this.changed(true); } },
      h('option', { value: '' }, 'No project'), (this.state.projects || []).map((p) => h('option', { value: p.id }, p.name)));
    proj.value = n.project || '';
    const back = phone() ? button('Notes', { kind: 'ghost small', icon: 'chevron-left', onclick: async () => { await this.flush(); this.current = null; this.renderEditor(); this.refreshList(); } }) : null;
    const tools = button('Tools', { kind: 'small', icon: 'tools', onclick: () => this.fileView && this.fileView.toolsMenu(tools, this.notes) });
    const more = button('More', { kind: 'ghost small', icon: 'more', iconOnly: true, onclick: () => this.moreMenu(more) });
    const pin = button(n.pinned ? 'Pinned' : 'Pin', { kind: 'small' + (n.pinned ? ' active' : ''), icon: 'pin', iconOnly: phone(),
      onclick: () => { this.current.pinned = !this.current.pinned; this.changed(true); this.renderEditor(); } });
    this.saveState = h('span', {}, '');
    this.body = null;
    if (this.showBody) {
      this.body = h('textarea', { class: 'note-body file-notes', placeholder: 'Your notes about this file (Markdown)', 'aria-label': 'My notes', oninput: () => this.changed() });
      this.body.value = n.body || '';
    }
    const viewBox = h('div', { class: 'note-file-box' });
    const editor = h('div', { class: 'note-editor file' },
      h('div', { class: 'note-toolbar' }, back, this.titleIn, h('span', { class: 'grow' }), proj, this.tagsIn, pin,
        button('To prompt', { kind: 'small', icon: 'prompt-magic', title: 'Turn the text of this file into a structured prompt, then send it to a chat or a project', onclick: () => this.toPrompt() }),
        button('Ask Mona', { kind: 'small', icon: 'ai', onclick: () => this.openAsk() }), tools, more),
      this.body, viewBox,
      h('div', { class: 'note-foot muted small-text' }, `${(n.file || {}).name || ''} · added ${new Date(n.created).toLocaleDateString()}`, this.saveState));
    put(this.editorEl, editor);
    if (this.ask) this.editorEl.append(this.ask.el);
    if (this.fileView && this.fileView.note.id === n.id && this.fileView.box && this.fileView.rev === (n.file || {}).sha) {
      viewBox.replaceWith(this.fileView.box);                     // same file: keep the reader where it is
      this.fileView.box.classList.add('note-file-box');
      if (keepAt) requestAnimationFrame(() => this.fileView.reader.goto(keepAt.page, keepAt.top, true));
      return;
    }
    if (this.fileView) this.fileView.destroy();
    this.fileView = new FileNoteView(n, {
      changed: (note, reload) => { Object.assign(this.current, note); if (reload) { this.fileView.destroy(); this.fileView = null; } this.renderEditor(); this.refreshList(); },
      created: async (notes) => { await this.refreshList(); if (notes.length === 1) this.show(notes[0].id, notes[0]); },
      askPanel: () => this.openAsk(),
    });
    this.fileView.rev = (n.file || {}).sha;
    this.fileView.mount(viewBox);
  }

  openAsk() {
    if (!this.current) return null;
    if (!this.ask || this.ask.note.id !== this.current.id) {
      if (this.ask) this.ask.close();
      this.ask = new AskPanel(this.current, { closed: () => { this.ask = null; } });
    }
    this.ask.open(this.editorEl);
    return this.ask;
  }

  async textTool(op) {
    await this.flush();
    try {
      const r = await api.post(`/api/v1/notes/${encodeURIComponent(this.current.id)}/tool`, { op });
      await this.refreshList();
      if ((r.created || []).length) { toast('New note: ' + r.created[0].title); this.show(r.created[0].id, r.created[0]); }
    } catch (e) { toast(e.message, 'error'); }
  }

  // ------------------------------------------------------------------ actions
  async create(kind = 'md') {
    await this.flush();
    const project = this.filter.project !== '__all' ? this.filter.project : '';
    let n;
    try { n = await api.post('/api/v1/notes', { title: '', body: '', kind: kind === 'txt' ? 'txt' : 'md', project, tags: this.filter.tag ? [this.filter.tag] : [] }); }
    catch (e) { toast(e.message, 'error'); return; }
    await this.refreshList();
    await this.show(n.id, n);
    if (this.titleIn) { this.titleIn.value = ''; this.titleIn.focus(); }
  }

  async show(id, given = null) {
    await this.flush();
    let n = given;
    if (!n) { try { n = await api.get('/api/v1/notes/' + id); } catch { toast('This note is gone.'); this.closeTab(id); return; } }
    this.current = n;
    this.dirty = false;
    if (!this.open.includes(id)) this.open = this.open.concat(id).slice(-8);
    store(OPEN, this.open);
    const draft = load(DRAFTS, {})[id];
    if (draft && draft.base === n.version && (draft.body !== n.body || draft.title !== n.title)) {
      Object.assign(this.current, { body: draft.body, title: draft.title });
      this.dirty = true;
    }
    this.renderEditor();
    for (const el of this.listEl.querySelectorAll('.note-item')) el.classList.toggle('active', el.dataset.note === id);
    if (this.dirty) this.save();
  }

  closeTab(id) {
    this.open = this.open.filter((x) => x !== id);
    store(OPEN, this.open);
    if (this.current && this.current.id === id) {
      this.current = null;
      const next = this.open[this.open.length - 1];
      if (next && !phone()) { this.show(next); return; }
    }
    this.renderEditor();
  }

  async remove() {
    const n = this.current;
    if (!(await confirmDialog('Delete note', `Delete “${n.title || 'Untitled'}”? It cannot be undone.`, 'Delete', 'danger solid'))) return;
    await api.del('/api/v1/notes/' + n.id);
    this.dirty = false;
    this.closeTab(n.id);
    this.refreshList();
  }

  fields() {
    const tags = (this.tagsIn ? this.tagsIn.value : '').split(/[\s,]+/).map((t) => t.replace(/^#/, '')).filter(Boolean);
    const body = this.preview || !this.body ? this.current.body : this.body.value;
    const out = { title: this.titleIn ? this.titleIn.value : this.current.title, body,
      project: this.current.project || '', tags, pinned: !!this.current.pinned, archived: !!this.current.archived };
    if (this.current.kind === 'md' || this.current.kind === 'txt') out.kind = this.current.kind;
    return out;
  }

  changed(now = false) {
    if (!this.current) return;
    this.dirty = true;
    if (this.saveState) this.saveState.textContent = ' · editing';
    const drafts = load(DRAFTS, {});
    const f = this.fields();
    drafts[this.current.id] = { base: this.current.version, body: f.body, title: f.title };
    store(DRAFTS, drafts);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.save(), now ? 50 : 800);
  }

  async flush() { if (this.dirty) { clearTimeout(this.timer); await this.save(); } }

  async save(force = false) {
    if (!this.current) return;
    if (this.saving) { clearTimeout(this.timer); this.timer = setTimeout(() => this.save(force), 300); return; }
    this.saving = true;
    const id = this.current.id;
    const f = this.fields();
    try {
      const n = await api.put('/api/v1/notes/' + id, force ? f : { ...f, base: this.current.version });
      if (this.current && this.current.id === id) {
        Object.assign(this.current, { version: n.version, updated: n.updated, body: f.body, title: n.title });
        if (JSON.stringify(this.fields()) === JSON.stringify(f)) this.dirty = false;
      }
      const drafts = load(DRAFTS, {});
      delete drafts[id];
      store(DRAFTS, drafts);
      if (this.saveState) this.saveState.textContent = ' · saved';
      const item = this.notes.find((x) => x.id === id);
      if (item) {
        Object.assign(item, { title: n.title, pinned: n.pinned, project: n.project, tags: n.tags, updated: n.updated,
          preview: (f.body || '').replace(/\s+/g, ' ').slice(0, 160) });
        const el = this.listEl.querySelector(`[data-note="${id}"]`);
        if (el) el.replaceWith(this.listItem(item));
      }
      this.renderTabs();
    } catch (e) {
      if (e.status === 409) {
        let theirs = {};
        try { theirs = JSON.parse(e.message); } catch {}
        await this.conflict(theirs, f);
      } else if (this.saveState) {
        this.saveState.textContent = ' · not saved yet (' + e.message + '); kept on this device and saved when you are online again';
      }
    } finally { this.saving = false; }
  }

  async conflict(theirs, mine) {
    const choice = await dialog('Note changed on another device', h('div', {},
      h('p', {}, 'This note was saved on another device while you were writing here. Which version do you keep?'),
      h('pre', { class: 'small-text', style: { maxHeight: '30vh', overflow: 'auto', whiteSpace: 'pre-wrap' } }, String(theirs.body || '').slice(0, 4000))),
    [{ label: 'Take theirs', value: () => 'theirs' }, { label: 'Keep both', value: () => 'both' },
      { label: 'Keep mine', kind: 'primary', value: () => 'mine' }]);
    if (!choice) { this.dirty = true; return; }
    const drafts = load(DRAFTS, {});
    if (choice === 'theirs') {
      delete drafts[theirs.id]; store(DRAFTS, drafts);
      this.current = theirs; this.dirty = false;
      this.renderEditor();
      return;
    }
    this.current.version = theirs.version;
    if (choice === 'both') {
      this.current.body = String(theirs.body || '').replace(/\s*$/, '') + '\n\n---- written on this device ----\n' + mine.body;
      if (this.body) this.body.value = this.current.body;
    }
    this.dirty = true;
    await this.save(true);
    toast(choice === 'both' ? 'Both versions kept' : 'Your version kept');
  }

  // ------------------------------------------------------------------ engine events, keys
  onEvent(e) {
    if (e.type !== 'organizer.changed' || e.kind !== 'notes' || this.state.view !== 'notes') return;
    this.refreshList();
    if (this.current && e.note === this.current.id && !this.dirty && !this.saving) {
      api.get('/api/v1/notes/' + e.note).then((n) => {
        if (this.dirty || !this.current || this.current.id !== n.id) return;
        if (n.kind === 'file' && this.fileView) {            // 0.15: highlights or the file changed on another device
          this.fileView.setHighlights(n.highlights || []);
          const fileChanged = (n.file || {}).sha !== (this.current.file || {}).sha;
          if (!fileChanged && n.version === this.current.version) return;
          this.current = n;
          if (fileChanged) { this.fileView.destroy(); this.fileView = null; }
          this.renderEditor();
          return;
        }
        if (n.version === this.current.version) return;
        this.current = n;
        this.renderEditor();
      }).catch(() => {});
    }
  }

  refresh() { this.fillProjects(); this.refreshList(); }

  onKey(e) {
    const mod = e.ctrlKey || e.metaKey;
    // 0.22: the dictation shortcuts of the message box, in a note
    if (this.current && this.dictation && this.dictation.button.isConnected && ((e.ctrlKey && e.key === ' ') || e.key === 'F11')) { this.dictation.key(e); return; }
    if (mod && e.key === 's') { e.preventDefault(); this.flush(); }
    else if (mod && e.altKey && e.key.toLowerCase() === 'n') { e.preventDefault(); this.create(); }
    else if (mod && e.key.toLowerCase() === 'e' && this.current) { e.preventDefault(); this.preview = !this.preview; this.renderEditor(); }
  }
}

// 0.11: the note of a task or an event — opened when it exists, created (with the title and project) otherwise
export async function openLinkedNote(kind, id, title, project = '') {
  let found = [];
  try { found = (await api.get(`/api/v1/notes?${kind}=${encodeURIComponent(id)}`)).notes || []; } catch {}
  const note = found[0] || await api.post('/api/v1/notes', { title, body: '', project, [kind]: id });
  location.hash = '#/notes/' + note.id;
}
