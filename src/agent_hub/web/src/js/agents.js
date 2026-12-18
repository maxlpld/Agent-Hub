// 0.24: the Agents page. Specialists — Searcher, Reader, Writer, Synthesist, Reviewer, Planner, Coder and your own —
// each with its mark, what it is for and its instructions. How to use them is said in three short steps at the top;
// adding one is a form, or one Import that takes a file (.md, .txt, .json, .zip), a GitHub link or pasted text.
import { api } from './api.js';
import { h, icon, button, toast, menu, dialog, confirmDialog, put } from './ui.js';
import { Home } from './home.js';
import { saveAs } from './save.js';
import { pickFiles } from './latex.js';
import { agentMark } from './picker.js';

const MARK_NAMES = { searcher: 'Search', reader: 'Read', writer: 'Write', synthesist: 'Connect', reviewer: 'Check', coder: 'Code',
  planner: 'Plan', teacher: 'Teach', translator: 'Translate', analyst: 'Analyse', designer: 'Design', custom: 'Other' };

export class AgentsView {
  constructor(state, hooks) {
    this.state = state;
    this.hooks = hooks;
  }

  async mount(container) {
    this.container = container;
    await this.render();
  }

  goHome() { return this.render(); }

  onEvent(e) {
    if (e.type === 'agents.changed' && this.container && this.container.isConnected && this.state.view === 'agents' && !document.querySelector('.overlay')) {
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.render(), 300);
    }
  }

  async render() {
    let r = { agents: [], marks: Object.keys(MARK_NAMES) };
    try { r = await api.get('/api/v1/agents'); } catch (e) { toast(e.message, 'error'); }
    this.marks = r.marks || Object.keys(MARK_NAMES);
    this.state.agents = r.agents || [];
    const step = (n, title, text, ic) => h('div', { class: 'how-step' }, h('span', { class: 'how-n' }, String(n)), h('div', {}, h('strong', {}, title), h('p', { class: 'muted small-text' }, text)), icon(ic, 'how-icon'));
    const how = h('section', { class: 'agents-how', 'aria-label': 'How agents work' },
      step(1, 'Pick them in the message box', 'The Agents button sits next to the model. With none picked, all agents are available and the model decides which ones help.', 'users'),
      step(2, 'Or name one in a message', 'Write @reviewer, @searcher … anywhere in a message: that agent works on that message only.', 'prompt'),
      step(3, 'Several work together', 'Pick several: they work in order (Searcher → Reader → Writer → Reviewer), side by side when the model can run sub-agents.', 'nodes'));
    const home = new Home({
      title: 'Agents', sub: 'Specialists that work on your requests — with any model you choose.',
      menuButton: this.hooks.menuButton,
      before: how,
      choices: [
        { title: 'New agent', text: 'Give it a name, a mark and what it should do.', icon: 'agent-custom', onclick: () => this.edit(null) },
        { title: 'Import agents', text: 'A file (.md, .txt, .json, .zip), a GitHub link to a file or a folder, or pasted text.', icon: 'import', onclick: () => this.importDialog() },
      ],
      heading: 'Your agents', items: this.state.agents, sorts: [],
      search: (a) => a.name + ' ' + (a.description || ''),
      empty: { icon: 'users', title: 'No agent yet.' },
      card: (a) => ({
        title: a.name, icon: 'agent-' + (a.mark || 'custom'),
        meta: a.description || '',
        badge: h('span', { class: 'chip small' }, a.builtin ? (a.changed ? 'Built in · changed' : 'Built in') : 'Yours'),
        thumb: (box) => { put(box, h('div', { class: 'agent-hero' }, agentMark(a, 'big'), h('span', { class: 'agent-hero-at' }, '@' + a.id))); },
        open: () => this.edit(a),
        menu: (anchor) => menu(anchor, [
          { label: 'Try it in a new chat', icon: 'chat-new', onclick: () => this.tryIt(a) },
          { label: 'Change…', icon: 'edit', onclick: () => this.edit(a) },
          { label: 'Share (.md file)', icon: 'export', onclick: () => this.exportOne(a) },
          '-',
          a.builtin ? (a.changed ? { label: 'Reset to the original', icon: 'undo', onclick: () => this.remove(a) } : null)
            : { label: 'Delete', icon: 'trash', danger: true, onclick: () => this.remove(a) },
        ]),
      }),
      footer: 'Built-in research agents keep learning from Purrview (Settings › Purrview › Research crew). Agents are kept on the computer where Mona runs, for every device.',
    });
    home.render(this.container);
    home.el.classList.add('agents-page');
  }

  async tryIt(a) {
    try {
      const chat = await api.post('/api/v1/chats', { agents: [a.id] });
      this.state.chats.unshift(chat);
      location.hash = '#/chat/' + chat.id;
    } catch (e) { toast(e.message, 'error'); }
  }

  async exportOne(a) {
    try { await saveAs(a.id + '.md', 'text/markdown', async () => (await api.request('GET', `/api/v1/agents/${encodeURIComponent(a.id)}/file`, undefined, { raw: true })).blob(), { pickFirst: true }); }
    catch (e) { toast(e.message, 'error'); }
  }

  async remove(a) {
    const reset = a.builtin;
    if (!(await confirmDialog(reset ? 'Reset the agent' : 'Delete the agent', reset ? `Bring back the original ${a.name}? Your changes are removed.` : `Delete ${a.name}? Chats that asked it keep their answers.`, reset ? 'Reset' : 'Delete', reset ? 'primary' : 'danger solid'))) return;
    try { await api.del('/api/v1/agents/' + encodeURIComponent(a.id)); await this.reload(); } catch (e) { toast(e.message, 'error'); }
  }

  async reload() { if (this.hooks.reload) await this.hooks.reload(); await this.render(); }

  // ------------------------------------------------------------------ new / change
  async edit(a) {
    let full = a;
    if (a) { try { full = await api.get('/api/v1/agents/' + encodeURIComponent(a.id)); } catch (e) { toast(e.message, 'error'); return; } }
    let mark = (full && full.mark) || 'custom';
    const name = h('input', { type: 'text', value: (full && full.name) || '', placeholder: 'e.g. Proofreader', 'aria-label': 'Name' });
    const desc = h('input', { type: 'text', value: (full && full.description) || '', placeholder: 'One line: what it is for (shown in the message box)', 'aria-label': 'What it is for' });
    const text = h('textarea', { rows: 14, class: 'agent-instructions', placeholder: '# Proofreader\n\nUse this when …\n\n1. …\n2. …', 'aria-label': 'Instructions' }, (full && full.instructions) || '');
    const marks = h('div', { class: 'mark-grid', role: 'radiogroup', 'aria-label': 'Mark' });
    const drawMarks = () => put(marks, this.marks.map((m) => h('button', { type: 'button', class: 'mark-choice' + (m === mark ? ' on' : ''), role: 'radio', 'aria-checked': String(m === mark), title: MARK_NAMES[m] || m,
      onclick: () => { mark = m; drawMarks(); } }, agentMark({ mark: m, name: MARK_NAMES[m] || m }), h('small', {}, MARK_NAMES[m] || m))));
    drawMarks();
    const helper = button('Write it with Mona', { icon: 'sparkle', kind: 'small', title: 'A new chat that writes the instructions with you', onclick: () => {
      const goal = desc.value.trim() || name.value.trim() || 'an agent';
      this.startChat(`Write the instructions of a specialist agent for Mona: ${goal}. Answer with Markdown only: a heading with its name, when to use it, then 4 to 7 numbered steps of how it works, and what it must never do.`);
    } });
    const body = h('div', { class: 'form agent-form' },
      h('label', { class: 'field' }, h('span', {}, 'Name'), name),
      h('div', { class: 'field' }, h('span', {}, 'Mark'), marks),
      h('label', { class: 'field' }, h('span', {}, 'What it is for'), desc),
      h('label', { class: 'field' }, h('span', { class: 'row' }, 'Instructions', h('span', { class: 'spacer' }), helper), text),
      full && full.builtin ? h('p', { class: 'muted small-text' }, 'A built-in agent: your version is used from now on; Reset brings back the original.') : null);
    const r = await dialog(a ? `Agent: ${full.name}` : 'New agent', body, [{ label: 'Cancel' },
      a ? { label: 'Try in a chat', icon: 'chat-new', value: () => 'try' } : null,
      { label: 'Save', kind: 'primary', value: () => 'save' }].filter(Boolean));
    if (r === 'try') { this.tryIt(full); return; }
    if (r !== 'save') return;
    const data = { name: name.value.trim(), mark, description: desc.value.trim(), instructions: text.value };
    try {
      if (a) await api.put('/api/v1/agents/' + encodeURIComponent(a.id), data);
      else await api.post('/api/v1/agents', data);
      toast(a ? 'Saved' : `“${data.name}” is ready: pick it in the message box, or write @${data.name.toLowerCase().replace(/[^a-z0-9-]+/g, '-')} in a message.`);
      await this.reload();
    } catch (e) { toast(e.message, 'error'); }
  }

  async startChat(text) {
    try {
      const chat = await api.post('/api/v1/chats', { agents: ['writer'] });
      this.state.chats.unshift(chat);
      this.state.pendingAsk = { chat: chat.id, text, send: false };
      document.querySelectorAll('.overlay').forEach((o) => o.remove());
      location.hash = '#/chat/' + chat.id;
    } catch (e) { toast(e.message, 'error'); }
  }

  // ------------------------------------------------------------------ one Import for everything
  async importDialog() {
    const url = h('input', { type: 'url', placeholder: 'https://github.com/owner/repository/tree/main/agents', 'aria-label': 'GitHub link' });
    const paste = h('textarea', { rows: 7, placeholder: '---\nname: Proofreader\ndescription: Checks spelling and style\n---\n\nInstructions…', 'aria-label': 'Pasted agent' });
    let files = [];
    const chosen = h('span', { class: 'muted small-text' }, 'No file chosen');
    const pick = button('Choose files…', { icon: 'upload', onclick: async () => {
      files = await pickFiles('.md,.markdown,.txt,.json,.zip', true);
      chosen.textContent = files.length ? files.map((f) => f.name).join(', ') : 'No file chosen';
    } });
    const body = h('div', { class: 'form agent-import' },
      h('p', { class: 'muted small-text' }, 'Any of these works. An agent file is Markdown: a short header with its name and description, then its instructions — the format of Claude Code agents and of most agent collections.'),
      h('div', { class: 'import-way' }, h('strong', {}, icon('file'), 'From files'), h('div', { class: 'row' }, pick, chosen)),
      h('div', { class: 'import-way' }, h('strong', {}, icon('link'), 'From a GitHub link'), url, h('small', { class: 'muted' }, 'A file, a folder of agents, or a repository (its agents folder is found by itself).')),
      h('div', { class: 'import-way' }, h('strong', {}, icon('text'), 'Pasted text'), paste));
    const r = await dialog('Import agents', body, [{ label: 'Cancel' }, { label: 'Import', kind: 'primary', icon: 'import', value: () => 'go' }]);
    if (r !== 'go') return;
    const results = [];
    const t = toast('Importing…');
    try {
      for (const f of files) results.push(await api.request('POST', '/api/v1/agents/import?' + new URLSearchParams({ name: f.name }), f));
      if (url.value.trim()) results.push(await api.post('/api/v1/agents/import', { url: url.value.trim() }));
      if (paste.value.trim()) results.push(await api.post('/api/v1/agents/import', { text: paste.value, name: 'pasted.md' }));
    } catch (e) { toast(e.message, 'error'); }
    if (t && t.remove) t.remove();
    if (!results.length) { if (!files.length && !url.value.trim() && !paste.value.trim()) toast('Choose a file, give a link or paste an agent', 'error'); return; }
    const imported = results.flatMap((x) => x.imported || []);
    const skipped = results.flatMap((x) => x.skipped || []);
    await this.reload();
    await dialog('Import agents', h('div', {},
      imported.length ? h('p', {}, `${imported.length} agent${imported.length > 1 ? 's' : ''} added:`) : h('p', {}, 'No agent was added.'),
      h('div', { class: 'import-result' }, imported.map((a) => h('div', { class: 'row' }, agentMark(a), h('strong', {}, a.name), h('span', { class: 'muted small-text' }, '@' + a.id)))),
      skipped.length ? h('details', { class: 'small-text muted' }, h('summary', {}, `${skipped.length} file${skipped.length > 1 ? 's' : ''} skipped`),
        skipped.map((s) => h('div', {}, `${s.name || 'text'}: ${s.why}`))) : null,
      imported.length ? h('p', { class: 'muted small-text' }, 'Pick them in the message box (the Agents button), or write @ and their name in a message.') : null),
    [{ label: 'OK', kind: 'primary' }]);
  }
}
