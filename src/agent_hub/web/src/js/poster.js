// 0.21: the Poster page. Conference projects that keep an abstract and its poster together: start a new abstract
// or a new poster, see every project with what it holds, open a project to work on its abstract (abstract.js) or
// its poster (the presentation editor, on one page of a poster size), import documents and templates.
import { api } from './api.js';
import { h, icon, button, clear, toast, notice, menu, dialog, confirmDialog, promptDialog, put, timeAgo } from './ui.js';
import { pickFiles } from './latex.js';
import { saveAs } from './save.js';
import { SlidesView, fittedSlide } from './slides.js';
import { AbstractEditor, cleanDoc, newPosterDialog } from './abstract.js';

const B = '/api/v1/docs/poster';
const qs = (o) => '?' + new URLSearchParams(o).toString();
const STATUS = { draft: 'Draft', submitted: 'Submitted', accepted: 'Accepted', presented: 'Presented' };
const SORT = 'mona-poster-sort';
function load(key) { try { return localStorage.getItem(key) || ''; } catch { return ''; } }
function store(key, value) { try { localStorage.setItem(key, value); } catch {} }
const link = (id, part = '') => '#/poster/' + encodeURIComponent(id) + (part ? '/' + part : '');

function deadlineText(date) {
  if (!date) return '';
  const day = new Date(date + 'T00:00:00');
  if (Number.isNaN(day.getTime())) return '';
  const days = Math.round((day - new Date(new Date().toDateString())) / 86400000);
  const when = day.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  if (days < 0) return `${when} (passed)`;
  if (days === 0) return `${when} (today)`;
  return days <= 60 ? `${when} (in ${days} day${days > 1 ? 's' : ''})` : when;
}

export class PosterView {
  constructor(state, hooks) {
    this.state = state;
    this.hooks = hooks;
    this.overview = null;
    this.query = '';
    this.sort = load(SORT) || 'recent';
    this.mode = 'home';
    this.editor = new AbstractEditor(state, { menuButton: hooks.menuButton, back: () => { location.hash = link(this.current); },
      openPoster: (id) => { location.hash = link(id, 'poster'); }, overview: () => this.fetch(), changed: () => { this.overview = null; } });
    // the poster is edited with the presentation editor: one page of a poster size
    this.slides = new SlidesView(state, { menuButton: hooks.menuButton, poster: {
      back: () => { location.hash = link(this.current); },
      sync: () => this.sync(this.current),
      saveTemplate: async (name) => {
        try { await api.post(`${B}/template`, { project: this.current, kind: 'poster', name }); toast(`“${name}” is now in the template list.`); this.overview = null; }
        catch (e) { toast(e.message, 'error'); }
      },
      templates: async () => ((await this.fetch()).templates.poster || []),
    } });
  }

  async fetch(force = false) {
    if (!this.overview || force) this.overview = await api.get(B);
    return this.overview;
  }

  // page: '' (all projects) | '<project>' | '<project>/abstract' | '<project>/poster'
  async mount(container, page) {
    this.container = container;
    const [id, part] = String(page || '').split('/').map((x) => { try { return decodeURIComponent(x); } catch { return x; } });
    await this.editor.flush();
    this.current = id || '';
    this.mode = !id ? 'home' : part === 'abstract' ? 'abstract' : part === 'poster' ? 'poster' : 'project';
    const token = this.token = {};
    try {
      if (this.mode === 'abstract') { await this.editor.mount(container, id); return; }
      if (this.mode === 'poster') {
        const info = await api.get(`${B}/project${qs({ project: id })}`);
        if (token !== this.token) return;
        if (!info.poster) { location.hash = link(id); return; }
        this.slides.path = info.poster.path;
        await this.slides.mount(container);
        return;
      }
      await this.fetch(true);
      if (token !== this.token) return;
      if (this.mode === 'project') await this.renderProject(id); else this.renderHome();
    } catch (e) {
      if (token !== this.token) return;
      clear(container).append(h('div', { class: 'doc-page' }, h('div', { class: 'topbar' }, this.hooks.menuButton(),
        button('All projects', { icon: 'arrow-left', iconOnly: true, kind: 'ghost back-btn', onclick: () => { location.hash = '#/poster'; } }),
        h('div', { class: 'titles' }, h('h1', {}, 'Posters'))), h('div', { class: 'empty' }, h('p', {}, e.message))));
    }
  }

  refresh() { if (this.mode === 'home' || this.mode === 'project') this.mount(this.container, this.mode === 'home' ? '' : encodeURIComponent(this.current)); }

  onEvent(e) {
    if (this.mode === 'poster') this.slides.onEvent(e);
    if (this.mode === 'abstract') this.editor.onEvent(e);
    if (e.type === 'docs.changed' && e.kind === 'poster') {
      this.overview = null;
      if ((this.mode === 'home' || this.mode === 'project') && this.container && this.container.isConnected && this.state.view === 'poster' && !document.querySelector('.overlay')) {
        clearTimeout(this.refreshTimer);
        this.refreshTimer = setTimeout(() => this.refresh(), 400);
      }
    }
  }

  onKey(e) {
    if (this.mode === 'poster') return this.slides.onKey(e);
    if (this.mode === 'abstract') return this.editor.onKey(e);
    return false;
  }

  // ------------------------------------------------------------------ all projects
  renderHome() {
    const ov = this.overview;
    const top = h('div', { class: 'topbar' }, this.hooks.menuButton(), h('div', { class: 'titles' }, h('h1', {}, 'Posters'),
      h('div', { class: 'sub' }, h('span', { class: 'muted' }, 'Abstracts and posters for your conferences — each project keeps both together.'))),
    h('div', { class: 'row doc-actions' }, button('Import…', { icon: 'import', kind: 'tool', title: 'A document becomes an abstract, a poster file a poster — as a new project or as a template', onclick: () => this.importFile() })));
    const choice = (title, text, ic, onclick) => h('button', { type: 'button', class: 'poster-choice', onclick }, icon(ic), h('span', { class: 'poster-choice-text' }, h('strong', {}, title), h('span', { class: 'muted' }, text)), icon('plus', 'poster-choice-plus'));
    this.listEl = h('div', { class: 'poster-grid' });
    const search = h('input', { type: 'search', placeholder: 'Search projects', 'aria-label': 'Search projects', value: this.query, oninput: (e) => { this.query = e.target.value.toLowerCase(); this.fillList(); } });
    const sort = h('select', { 'aria-label': 'Sort the projects', onchange: (e) => { this.sort = e.target.value; store(SORT, this.sort); this.fillList(); } },
      [['recent', 'Last changed'], ['deadline', 'Deadline'], ['name', 'Name'], ['status', 'Status']].map(([v, l]) => h('option', { value: v, selected: v === this.sort }, l)));
    const body = h('div', { class: 'poster-home' },
      h('div', { class: 'poster-choices' },
        choice('New abstract', 'Write the abstract to submit: a page like a text document, exported in the format the conference wants.', 'file-doc', () => this.newAbstract()),
        choice('New poster', 'Make the poster — from an abstract with one click, or on its own.', 'poster', () => this.newPoster())),
      h('div', { class: 'poster-head' }, h('h2', {}, 'Projects'), h('span', { class: 'muted small-text' }, ov.projects.length ? String(ov.projects.length) : ''), h('span', { class: 'spacer' }),
        ov.projects.length > 3 ? search : null, ov.projects.length > 1 ? sort : null),
      this.listEl,
      this.templatesSection(),
      h('p', { class: 'muted small-text home-hint' }, 'Projects are in ', h('code', {}, ov.root || ''), '. Mona can help: open an abstract and ask in the Mona pane.'));
    clear(this.container).append(h('div', { class: 'doc-page poster-page' }, top, h('div', { class: 'poster-scroll' }, body)));
    this.fillList();
  }

  fillList() {
    const all = this.overview.projects;
    const q = this.query;
    let list = all.filter((p) => !q || (p.title + ' ' + p.event).toLowerCase().includes(q));
    const order = Object.keys(STATUS);
    if (this.sort === 'name') list = [...list].sort((a, b) => a.title.localeCompare(b.title));
    else if (this.sort === 'deadline') list = [...list].sort((a, b) => (a.deadline || '9999').localeCompare(b.deadline || '9999'));
    else if (this.sort === 'status') list = [...list].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
    if (!all.length) {
      put(this.listEl, h('div', { class: 'poster-empty' }, icon('poster'), h('p', {}, 'No project yet.'),
        h('p', { class: 'muted' }, 'Start with an abstract or a poster above, or import the document a conference gave you.')));
      return;
    }
    put(this.listEl, list.length ? list.map((p) => this.card(p)) : h('p', { class: 'muted' }, 'No project matches.'));
  }

  card(p) {
    const part = (label, ic, has, text, part_) => h('span', { class: 'poster-part' + (has ? '' : ' none'), role: 'link', tabindex: has ? '0' : null, title: has ? `Open the ${label.toLowerCase()}` : `No ${label.toLowerCase()} yet`,
      onclick: has ? (e) => { e.stopPropagation(); location.hash = link(p.id, part_); } : null,
      onkeydown: has ? (e) => { if (e.key === 'Enter') { e.stopPropagation(); location.hash = link(p.id, part_); } } : null },
    icon(ic), h('span', {}, h('strong', {}, label), h('span', { class: 'muted small-text' }, text)));
    const el = h('div', { class: 'poster-card', role: 'button', tabindex: '0', 'data-project': p.id, title: p.path,
      onclick: () => { location.hash = link(p.id); }, onkeydown: (e) => { if (e.key === 'Enter' && e.target === el) location.hash = link(p.id); },
      oncontextmenu: (e) => { e.preventDefault(); this.projectMenu(el, p); } },
    h('div', { class: 'poster-card-head' }, h('span', { class: 'poster-card-title' }, p.title),
      h('span', { class: 'poster-status st-' + p.status }, STATUS[p.status] || p.status),
      button('More', { icon: 'more', iconOnly: true, kind: 'ghost small', onclick: (e) => { e.stopPropagation(); this.projectMenu(e.currentTarget, p); } })),
    h('div', { class: 'muted small-text poster-card-meta' }, [p.event, deadlineText(p.deadline) && 'Deadline ' + deadlineText(p.deadline)].filter(Boolean).join(' · ') || ' '),
    h('div', { class: 'poster-parts' },
      part('Abstract', 'file-doc', !!p.abstract, p.abstract ? `${p.abstract.words} words` : 'not yet', 'abstract'),
      part('Poster', 'poster', !!p.poster, p.poster ? p.poster.size : 'not yet', 'poster')),
    h('div', { class: 'muted small-text' }, 'Changed ' + timeAgo(p.modified)));
    return el;
  }

  projectMenu(anchor, p) {
    menu(anchor, [
      { label: 'Open', icon: 'folder-open', onclick: () => { location.hash = link(p.id); } },
      { label: 'Rename…', icon: 'rename', onclick: async () => {
        const name = await promptDialog('Rename the project', 'Name', p.title);
        if (name) { await api.patch(`${B}/project`, { project: p.id, title: name }).catch((e) => toast(e.message, 'error')); this.refresh(); }
      } },
      { label: 'Status', icon: 'flag', onclick: () => menu(anchor, Object.entries(STATUS).map(([k, l]) => ({ label: l, icon: k === p.status ? 'check' : null,
        onclick: async () => { await api.patch(`${B}/project`, { project: p.id, status: k }).catch((e) => toast(e.message, 'error')); this.refresh(); } }))) },
      { label: 'Duplicate…', icon: 'copy', onclick: async () => {
        const name = await promptDialog('Duplicate the project', 'Name of the copy', p.title + ' (copy)');
        if (name) { await api.post(`${B}/copy`, { project: p.id, title: name }).catch((e) => toast(e.message, 'error')); this.refresh(); }
      } },
      { label: 'Download (.zip)', icon: 'archive', onclick: () => this.download(p) },
      '-',
      { label: 'Delete', icon: 'trash', danger: true, onclick: async () => {
        if (!(await confirmDialog('Delete the project', `Delete “${p.title}” with its abstract and poster? The folder is moved to .trash in the posters folder.`, 'Delete', 'danger solid'))) return;
        try { await api.del(`${B}/project${qs({ project: p.id })}`); if (this.current === p.id) location.hash = '#/poster'; else this.refresh(); } catch (e) { toast(e.message, 'error'); }
      } },
    ]);
  }

  async download(p) {
    try { await saveAs(p.title + '.zip', 'application/zip', async () => (await api.request('GET', `${B}/zip${qs({ project: p.id })}`, undefined, { raw: true })).blob(), { pickFirst: true }); }
    catch (e) { toast(e.message, 'error'); }
  }

  // ------------------------------------------------------------------ templates
  templatesSection() {
    const ov = this.overview;
    const list = (kind, items) => h('div', { class: 'home-card' }, h('h3', {}, kind === 'abstract' ? 'Abstract templates' : 'Poster templates'),
      h('div', { class: 'home-list' }, items.map((t) => h('div', { class: 'poster-template', title: t.path },
        icon(kind === 'abstract' ? 'file-doc' : 'poster'),
        h('span', { class: 'grow' }, h('span', { class: 'recent-name' }, t.label), h('span', { class: 'muted small-text recent-path' }, t.description || (kind === 'abstract' ? t.page : t.size))),
        button('Use', { kind: 'small', title: kind === 'abstract' ? 'New abstract from this template' : 'New poster from this template', onclick: () => (kind === 'abstract' ? this.newAbstract(t.name) : this.newPoster(t.name)) }),
        button('Delete the template', { icon: 'trash', iconOnly: true, kind: 'ghost small', onclick: async () => {
          if (!(await confirmDialog('Delete the template', `Delete the template “${t.label}”? Projects made from it are not changed.`, 'Delete', 'danger solid'))) return;
          try { await api.del(`${B}/template${qs({ kind, name: t.name })}`); this.refresh(); } catch (e) { toast(e.message, 'error'); }
        } })))));
    return h('div', { class: 'poster-templates' },
      h('div', { class: 'poster-head' }, h('h2', {}, 'Templates'), h('span', { class: 'spacer' }),
        button('Import a template…', { icon: 'import', kind: 'small', title: 'The document a conference hands out (.docx), a web page, text — or a poster file (.pptx)', onclick: () => this.importFile('template') })),
      h('div', { class: 'home-grid' }, list('abstract', ov.templates.abstract || []), list('poster', ov.templates.poster || [])));
  }

  // One Import: the file says what it is; you say whether it becomes a project or a template.
  async importFile(use = '', project = '') {
    const [file] = await pickFiles('.docx,.html,.htm,.md,.markdown,.txt,.json,.pptx,.zip,.spmdeck');
    if (!file) return;
    const isPoster = /\.(pptx|zip|spmdeck)$/i.test(file.name);
    const isTemplateFile = /\.json$/i.test(file.name);
    if (!use && !isTemplateFile) {
      const what = isPoster ? 'poster' : 'abstract';
      use = await dialog('Import', h('p', {}, `“${file.name}” can become a new project with this ${what}, or a template to start new ${what}s from.`),
        [{ label: 'Cancel' }, { label: 'A template', value: () => 'template' }, { label: 'A new project', kind: 'primary', value: () => 'project' }]);
      if (use !== 'template' && use !== 'project') return;
    }
    const t = toast('Importing…');
    try {
      const r = await api.request('POST', `${B}/import${qs({ name: file.name, as: use || 'project', project })}`, file);
      this.overview = null;
      if (r.project) location.hash = link(r.project.id, r.kind === 'poster' ? 'poster' : 'abstract');
      else { toast(`The ${r.kind} template “${String(r.template).replace(/\.json$/, '').replace(/_/g, ' ')}” was added.`); this.refresh(); }
    } catch (e) { toast(e.message, 'error'); } finally { t.remove(); }
  }

  // ------------------------------------------------------------------ new abstract, new poster
  async newAbstract(templateName = '') {
    const ov = await this.fetch();
    const conf = ov.settings || {};
    const name = h('input', { type: 'text', placeholder: 'For example: the conference and the subject', 'aria-label': 'Project name' });
    const event = h('input', { type: 'text', placeholder: 'Conference (optional)' });
    const deadline = h('input', { type: 'date' });
    const templates = ov.templates.abstract || [];
    const wanted = templateName || conf.abstract_default_template;
    const template = h('select', {}, templates.map((t) => h('option', { value: t.name, selected: t.name === wanted || t.name.replace(/\.json$/, '') === wanted }, t.label)), h('option', { value: '(none)' }, 'Blank page'));
    const note = h('p', { class: 'muted small-text' });
    const describe = () => { const t = templates.find((x) => x.name === template.value); note.textContent = t ? t.description : 'An empty A4 page.'; };
    template.addEventListener('change', describe);
    describe();
    const ok = await dialog('New abstract', h('div', { class: 'form' },
      h('label', { class: 'field' }, h('span', {}, 'Project name'), name),
      h('label', { class: 'field' }, h('span', {}, 'Conference'), event),
      h('label', { class: 'field' }, h('span', {}, 'Submission deadline'), deadline),
      h('label', { class: 'field' }, h('span', {}, 'Template'), template), note),
    [{ label: 'Cancel' }, { label: 'Create', kind: 'primary', value: () => (name.value.trim() || event.value.trim() ? 'ok' : (name.focus(), false)) }]);
    if (ok !== 'ok') return;
    try {
      const p = await api.post(B, { title: name.value.trim() || event.value.trim(), event: event.value.trim(), deadline: deadline.value, abstract: template.value });
      this.overview = null;
      location.hash = link(p.id, 'abstract');
    } catch (e) { toast(e.message, 'error'); }
  }

  async newPoster(templateName = '') {
    const ov = await this.fetch();
    const conf = ov.settings || {};
    const open = ov.projects.filter((p) => !p.poster);
    const project = h('select', {}, h('option', { value: '' }, 'A new project'), open.map((p) => h('option', { value: p.id }, p.title + (p.abstract ? ' (has an abstract)' : ''))));
    const name = h('input', { type: 'text', placeholder: 'Name of the new project' });
    const nameField = h('label', { class: 'field' }, h('span', {}, 'Project name'), name);
    const templates = ov.templates.poster || [];
    const wanted = templateName || conf.poster_default_template;
    const template = h('select', {}, templates.map((t) => h('option', { value: t.name, selected: t.name === wanted || t.name.replace(/\.json$/, '') === wanted }, t.label)));
    const size = h('select', {}, (ov.sizes || ['A0 portrait']).map((s) => h('option', { value: s, selected: s === conf.poster_size }, s)));
    const note = h('p', { class: 'muted small-text' });
    const update = () => {
      nameField.hidden = !!project.value;
      const p = open.find((x) => x.id === project.value);
      note.textContent = p && p.abstract ? 'The title, authors, affiliations, text, figures and references of its abstract are placed on the poster.'
        : 'The poster starts with a header and the sections to fill in.';
    };
    project.addEventListener('change', update);
    update();
    const ok = await dialog('New poster', h('div', { class: 'form' },
      open.length ? h('label', { class: 'field' }, h('span', {}, 'For'), project) : null, nameField,
      h('label', { class: 'field' }, h('span', {}, 'Template'), template),
      h('label', { class: 'field' }, h('span', {}, 'Paper'), size), note),
    [{ label: 'Cancel' }, { label: 'Create the poster', kind: 'primary', value: () => (project.value || name.value.trim() ? 'ok' : (name.focus(), false)) }]);
    if (ok !== 'ok') return;
    try {
      let id = project.value;
      if (id) await api.post(`${B}/poster`, { project: id, size: size.value, template: template.value });
      else id = (await api.post(B, { title: name.value.trim(), poster: true, size: size.value, template: template.value })).id;
      this.overview = null;
      location.hash = link(id, 'poster');
    } catch (e) { toast(e.message, 'error'); }
  }

  async sync(id) {
    try {
      const r = await api.post(`${B}/sync`, { project: id });
      toast(r.changed || r.added ? `Poster updated: ${r.changed} box(es) changed, ${r.added} figure(s) added` : 'The poster is already up to date with the abstract');
      return r;
    } catch (e) { toast(e.message, 'error'); return null; }
  }

  // ------------------------------------------------------------------ one project
  async renderProject(id) {
    const p = await api.get(`${B}/project${qs({ project: id })}`);
    const ov = this.overview;
    const patch = async (changes) => { try { Object.assign(p, await api.patch(`${B}/project`, { project: id, ...changes })); } catch (e) { toast(e.message, 'error'); } };
    const status = h('select', { 'aria-label': 'Status', class: 'poster-status-select', onchange: (e) => patch({ status: e.target.value }) },
      Object.entries(STATUS).map(([k, l]) => h('option', { value: k, selected: k === p.status }, l)));
    const top = h('div', { class: 'topbar' }, this.hooks.menuButton(),
      button('All projects', { icon: 'arrow-left', iconOnly: true, kind: 'ghost back-btn', onclick: () => { location.hash = '#/poster'; } }),
      h('div', { class: 'titles' }, h('h1', {}, p.title), h('div', { class: 'sub' }, h('span', { class: 'muted small-text' }, [p.event, deadlineText(p.deadline) && 'Deadline ' + deadlineText(p.deadline)].filter(Boolean).join(' · ') || 'Conference project'))),
      h('div', { class: 'row doc-actions' }, status, button('More', { icon: 'more', iconOnly: true, kind: 'ghost', onclick: (e) => this.projectMenu(e.currentTarget, p) })));
    const event = h('input', { type: 'text', value: p.event, placeholder: 'Name of the conference', onchange: (e) => patch({ event: e.target.value }) });
    const deadline = h('input', { type: 'date', value: p.deadline, onchange: (e) => patch({ deadline: e.target.value }) });
    const notes = h('textarea', { rows: 2, placeholder: 'Notes: submission link, abstract number, session, room…', onchange: (e) => patch({ notes: e.target.value }) }, p.notes);
    const abstractPreview = h('div', { class: 'poster-preview' });
    const posterPreview = h('div', { class: 'poster-preview' });
    const templateSel = h('select', { 'aria-label': 'Abstract template' }, (ov.templates.abstract || []).map((t) => h('option', { value: t.name, selected: t.name.replace(/\.json$/, '') === (ov.settings || {}).abstract_default_template }, t.label)), h('option', { value: '(none)' }, 'Blank page'));
    const abstractTile = p.abstract
      ? h('div', { class: 'poster-tile' }, h('button', { type: 'button', class: 'poster-preview-btn', title: 'Open the abstract', onclick: () => { location.hash = link(id, 'abstract'); } }, abstractPreview),
        h('div', { class: 'poster-tile-body' }, h('h2', {}, icon('file-doc'), 'Abstract'),
          h('p', { class: 'muted small-text' }, `${p.abstract.words} words` + (p.abstract.page_limit ? ` · limit ${p.abstract.page_limit} page${p.abstract.page_limit > 1 ? 's' : ''}` : '') + ` · changed ${timeAgo(p.abstract.modified)}`),
          h('div', { class: 'row' }, button('Open', { kind: 'primary', icon: 'edit', onclick: () => { location.hash = link(id, 'abstract'); } }),
            button('Export', { icon: 'export', onclick: (e) => menu(e.currentTarget, (ov.exports || []).map((x) => ({ label: x.label, onclick: () => this.exportAbstract(id, x.format, p) }))) }))))
      : h('div', { class: 'poster-tile empty-tile' }, h('div', { class: 'poster-tile-body' }, h('h2', {}, icon('file-doc'), 'Abstract'),
        h('p', { class: 'muted' }, 'No abstract yet.'),
        h('div', { class: 'row' }, templateSel, button('Create the abstract', { kind: 'primary', icon: 'plus', onclick: async () => {
          try { await api.post(`${B}/abstract`, { project: id, template: templateSel.value }); location.hash = link(id, 'abstract'); } catch (e) { toast(e.message, 'error'); }
        } })),
        h('div', { class: 'row' }, button('Import a document…', { icon: 'import', kind: 'small', onclick: () => this.importInto(id, '.docx,.html,.htm,.md,.markdown,.txt') }))));
    const posterTile = p.poster
      ? h('div', { class: 'poster-tile' }, h('button', { type: 'button', class: 'poster-preview-btn', title: 'Open the poster', onclick: () => { location.hash = link(id, 'poster'); } }, posterPreview),
        h('div', { class: 'poster-tile-body' }, h('h2', {}, icon('poster'), 'Poster'),
          h('p', { class: 'muted small-text' }, `${p.poster.size} · changed ${timeAgo(p.poster.modified)}`),
          h('div', { class: 'row' }, button('Open', { kind: 'primary', icon: 'edit', onclick: () => { location.hash = link(id, 'poster'); } }),
            p.abstract ? button('Update from the abstract', { icon: 'refresh', title: 'Bring the title, authors, text, captions and references up to date with the abstract; the boxes keep their place',
              onclick: async () => { if (await this.sync(id)) this.refresh(); } }) : null)))
      : h('div', { class: 'poster-tile empty-tile' }, h('div', { class: 'poster-tile-body' }, h('h2', {}, icon('poster'), 'Poster'),
        h('p', { class: 'muted' }, p.abstract ? 'No poster yet. One click places the title, authors, text and figures of the abstract on it.' : 'No poster yet.'),
        h('div', { class: 'row' }, button(p.abstract ? 'Create the poster from the abstract' : 'Create the poster', { kind: 'primary', icon: 'plus', onclick: async () => {
          const made = await newPosterDialog(ov, !!p.abstract);
          if (!made) return;
          try { await api.post(`${B}/poster`, { project: id, size: made.size, template: made.template }); location.hash = link(id, 'poster'); } catch (e) { toast(e.message, 'error'); }
        } })),
        h('div', { class: 'row' }, button('Import a poster…', { icon: 'import', kind: 'small', onclick: () => this.importInto(id, '.pptx,.zip,.spmdeck') }))));
    const body = h('div', { class: 'poster-project' },
      h('div', { class: 'poster-fields' },
        h('label', { class: 'field' }, h('span', {}, 'Conference'), event),
        h('label', { class: 'field' }, h('span', {}, 'Submission deadline'), deadline),
        h('label', { class: 'field poster-notes' }, h('span', {}, 'Notes'), notes)),
      h('div', { class: 'poster-tiles' }, abstractTile, posterTile),
      h('p', { class: 'muted small-text home-hint' }, `${p.figures} figure file${p.figures === 1 ? '' : 's'} in the project · `, h('code', {}, p.path)));
    clear(this.container).append(h('div', { class: 'doc-page poster-page' }, top, h('div', { class: 'poster-scroll' }, body)));
    if (p.abstract) this.previewAbstract(id, abstractPreview);
    if (p.poster) this.previewPoster(p.poster.path, posterPreview);
  }

  async importInto(id, accept) {
    const [file] = await pickFiles(accept);
    if (!file) return;
    const t = toast('Importing…');
    try {
      const r = await api.request('POST', `${B}/import${qs({ name: file.name, as: 'project', project: id })}`, file);
      this.overview = null;
      location.hash = link(id, r.kind === 'poster' ? 'poster' : 'abstract');
    } catch (e) { toast(e.message, 'error'); } finally { t.remove(); }
  }

  async exportAbstract(id, format, p) {
    const kind = (this.overview.exports || []).find((x) => x.format === format) || {};
    const archive = (format === 'md' || format === 'tex') && !!(p && p.abstract && p.abstract.has_figures);
    const stem = (p && p.export_stem) || 'abstract';
    let r = null;
    let t = null;
    try {
      const done = await saveAs(archive ? `${stem} (${format}).zip` : `${stem}.${format}`, archive ? 'application/zip' : kind.mime, async () => {
        t = toast('Making the file…');
        r = await api.post(`${B}/export`, { project: id, format });
        return { blob: new Blob([Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0))], { type: r.mime }), name: r.name };
      }, { pickFirst: true });
      if (!done.saved || !r) return;
      if (format === 'pdf' && r.page_limit && r.pages > r.page_limit) notice(`The PDF has ${r.pages} pages — the limit is ${r.page_limit}.`, { iconName: 'warning' });
      for (const w of r.warnings || []) notice('Check the file: something could not be put in it.', { iconName: 'warning', detail: w, seconds: 14 });
    } catch (e) { toast(e.message, 'error'); } finally { if (t) t.remove(); }
  }

  // a small picture of the abstract's first page, drawn from its text (the same stylesheet as the editor)
  async previewAbstract(id, holder) {
    try {
      const r = await api.get(`${B}/abstract${qs({ project: id })}`);
      const sizes = this.overview.pages || { A4: [210, 297] };
      let [w, hh] = sizes[r.abstract.page.size] || sizes.A4;
      if (r.abstract.page.orientation === 'landscape') [w, hh] = [hh, w];
      const page = h('div', { class: 'ab-page ab-thumb-' + id.replace(/[^A-Za-z0-9]/g, '') });
      const scope = '.' + page.className.split(' ')[1];
      page.append(cleanDoc(r.abstract.html));
      for (const img of page.querySelectorAll('img[data-media]')) {
        api.request('GET', `${B}/media${qs({ project: id, file: img.getAttribute('data-media') })}`, undefined, { raw: true }).then((x) => x.blob()).then((b) => { img.src = URL.createObjectURL(b); }).catch(() => {});
      }
      const sheet = h('div', { class: 'ab-sheet ab-sheet-thumb', style: { width: w + 'mm', height: hh + 'mm', padding: (r.abstract.page.margins_mm || [25, 25, 25, 25]).map((v) => v + 'mm').join(' ') } },
        h('style', {}, String(r.css).replaceAll('{scope}', scope)), page);
      const widthPx = w * 96 / 25.4;
      const target = 250;
      sheet.style.zoom = String(target / widthPx);
      put(holder, sheet);
    } catch { /* no preview */ }
  }

  async previewPoster(path, holder) {
    try {
      const r = await api.get(`/api/v1/docs/slides/deck${qs({ path })}`);
      const tall = r.deck.height > r.deck.width;
      put(holder, fittedSlide(r.deck, 0, r.path, tall ? 250 : 330, {}));
    } catch { /* no preview */ }
  }
}
