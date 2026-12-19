// 0.24: keep working when the server cannot be reached (on a train, a plane, a weak Wi-Fi).
//
// Every answer the engine gave is kept on this device (IndexedDB), so pages open and show your notes, tasks,
// events, chats and documents while offline. What you change meanwhile — notes, tasks, events, the files of LaTeX
// and code projects, presentations and abstracts, the model of a chat — is kept in an outbox on this device and
// shown as done at once. As soon as the server answers again the outbox is sent, in order, in the background: a
// small bar says "Syncing 2 of 5" and you keep working. A change made meanwhile on another device is never lost:
// a note edited on both becomes two notes, a file edited on both asks which version to keep.
//
// Works the same in the browser, the iPhone/iPad web app and the desktop app connected to a server.

const DB = 'mona-offline';
const MAX_ENTRY = 4_000_000;          // bytes of one remembered answer (bigger files are not kept)
const MAX_RAW = 30_000_000;           // a PDF or a picture kept for reading offline
const MAX_ENTRIES = 2500;

function openDb() {
  return new Promise((resolve) => {
    if (typeof indexedDB === 'undefined') { resolve(null); return; }
    let req;
    try { req = indexedDB.open(DB, 1); } catch { resolve(null); return; }
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('cache')) db.createObjectStore('cache');
      if (!db.objectStoreNames.contains('meta')) db.createObjectStore('meta');
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => resolve(null);
  });
}

function tx(db, store, mode, fn) {
  return new Promise((resolve) => {
    if (!db) { resolve(undefined); return; }
    try {
      const t = db.transaction(store, mode);
      const s = t.objectStore(store);
      const r = fn(s);
      t.oncomplete = () => resolve(r && 'result' in r ? r.result : undefined);
      t.onerror = () => resolve(undefined);
      t.onabort = () => resolve(undefined);
    } catch { resolve(undefined); }
  });
}

// what can be done offline: [method, pattern, collection, kind]
const QUEUEABLE = [
  ['POST', /^\/api\/v1\/notes$/, 'notes', 'create'],
  ['PUT', /^\/api\/v1\/notes\/([\w-]+)$/, 'notes', 'update'],
  ['DELETE', /^\/api\/v1\/notes\/([\w-]+)$/, 'notes', 'delete'],
  ['POST', /^\/api\/v1\/todo\/tasks$/, 'tasks', 'create'],
  ['PATCH', /^\/api\/v1\/todo\/tasks\/([\w-]+)$/, 'tasks', 'update'],
  ['DELETE', /^\/api\/v1\/todo\/tasks\/([\w-]+)$/, 'tasks', 'delete'],
  ['POST', /^\/api\/v1\/calendar\/events$/, 'events', 'create'],
  ['PATCH', /^\/api\/v1\/calendar\/events\/([\w-]+)$/, 'events', 'update'],
  ['DELETE', /^\/api\/v1\/calendar\/events\/([\w-]+)$/, 'events', 'delete'],
  ['PATCH', /^\/api\/v1\/chats\/([\w-]+)$/, 'chats', 'update'],
  ['PUT', /^\/api\/v1\/docs\/latex\/file$/, '', 'file'],
  ['PUT', /^\/api\/v1\/docs\/slides\/deck$/, '', 'file'],
  ['PUT', /^\/api\/v1\/docs\/poster\/abstract$/, '', 'file'],
  ['PUT', /^\/api\/v1\/cad\/model$/, '', 'file'],
  ['PUT', /^\/api\/v1\/code\/file$/, '', 'file'],
  ['PUT', /^\/api\/v1\/code\/draft$/, '', 'file'],
  ['PUT', /^\/api\/v1\/code\/tabs$/, '', 'file'],
];
const COLLECTIONS = { notes: /^\/api\/v1\/notes(\?|$)/, tasks: /^\/api\/v1\/todo\/tasks(\?|$)/, events: /^\/api\/v1\/calendar\/events(\?|$)/ };
const ITEM = { notes: /^\/api\/v1\/notes\/([\w-]+)$/, tasks: /^\/api\/v1\/todo\/tasks\/([\w-]+)$/, events: /^\/api\/v1\/calendar\/events\/([\w-]+)$/,
  chats: /^\/api\/v1\/chats\/([\w-]+)$/ };
// the GET that reads back what a file save wrote (so a page opened offline shows your latest text)
const READBACK = {
  '/api/v1/docs/latex/file': (b) => [`/api/v1/docs/latex/file?${new URLSearchParams({ path: b.path || '', file: b.file || '' })}`, (old) => ({ ...(old || {}), content: b.content, text: b.content })],
  '/api/v1/code/file': (b) => [`/api/v1/code/file?${new URLSearchParams({ folder: b.folder || '', path: b.path || '' })}`, (old) => ({ ...(old || {}), content: b.content, text: b.content })],
  '/api/v1/docs/slides/deck': (b) => [`/api/v1/docs/slides/deck?${new URLSearchParams({ path: b.path || '' })}`, (old) => ({ ...(old || {}), ...(b.deck || {}) })],
  '/api/v1/cad/model': (b) => [`/api/v1/cad/model?${new URLSearchParams({ project: b.project || '' })}`, (old) => ({ ...(old || {}), model: b.model })],
  '/api/v1/docs/poster/abstract': (b) => [`/api/v1/docs/poster/abstract?${new URLSearchParams({ project: b.project || '' })}`, (old) => ({ ...(old || {}), abstract: b.abstract })],
};

const now = () => new Date().toISOString();
const tmpId = () => 'off' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

export class Offline extends EventTarget {
  constructor(client) {
    super();
    this.client = client;
    this.mem = new Map();               // path → {json} | {blob, type}
    this.outbox = [];                   // [{id, method, path, body, type, at, label, coll, item}]
    this.local = { notes: {}, tasks: {}, events: {}, chats: {} };    // what the outbox changed, shown at once
    this.ids = {};                      // temporary id → the id the server gave
    this.conflicts = [];
    this.down = false;                  // the last request could not reach the engine
    this.syncing = false;
    this.done = 0;
    this.total = 0;
    this._writes = 0;
    this.ready = this.load();
    if (typeof window !== 'undefined') {
      window.addEventListener('online', () => this.kick(500));
      setInterval(() => { if (this.outbox.length && !this.syncing) this.kick(0); }, 20_000);
    }
  }

  async load() {
    this.db = await openDb();
    const saved = await tx(this.db, 'meta', 'readonly', (s) => s.get('state'));
    if (saved && typeof saved === 'object') {
      this.outbox = Array.isArray(saved.outbox) ? saved.outbox : [];
      this.local = Object.assign(this.local, saved.local || {});
      this.ids = saved.ids || {};
      this.conflicts = saved.conflicts || [];
    }
    this.emit();
  }

  persist() { return tx(this.db, 'meta', 'readwrite', (s) => s.put({ outbox: this.outbox, local: this.local, ids: this.ids, conflicts: this.conflicts }, 'state')); }

  key(path) { return (this.client.base || '') + '|' + path; }

  emit() {
    this.dispatchEvent(new CustomEvent('change', { detail: this.status() }));
  }

  status() {
    return { offline: this.down, pending: this.outbox.length, syncing: this.syncing, done: this.done, total: this.total,
      conflicts: this.conflicts.length };
  }

  // ------------------------------------------------------------ answers kept on the device
  async remember(path, value) {
    if (!this.db && !this.mem) return;
    try {
      if (value instanceof Blob) {
        if (value.size > MAX_RAW) return;
        this.mem.set(path, { blob: value });
        await tx(this.db, 'cache', 'readwrite', (s) => s.put({ blob: value, at: Date.now() }, this.key(path)));
        return;
      }
      const text = JSON.stringify(value);
      if (text.length > MAX_ENTRY) return;
      this.mem.set(path, { json: value });
      await tx(this.db, 'cache', 'readwrite', (s) => s.put({ json: text, at: Date.now() }, this.key(path)));
      this.prune();
    } catch { /* storage full or refused: the page still works online */ }
  }

  prune() {
    if (++this._writes % 200 !== 0 || !this.db) return;
    tx(this.db, 'cache', 'readonly', (s) => s.count()).then((n) => {
      if (!n || n <= MAX_ENTRIES) return;
      const old = [];
      tx(this.db, 'cache', 'readwrite', (s) => {
        const req = s.openCursor();
        req.onsuccess = () => {
          const c = req.result;
          if (!c) return;
          old.push([c.key, c.value.at || 0]);
          c.continue();
        };
        return req;
      }).then(() => {
        old.sort((a, b) => a[1] - b[1]);
        const drop = old.slice(0, n - MAX_ENTRIES + 100).map(([k]) => k);
        tx(this.db, 'cache', 'readwrite', (s) => drop.forEach((k) => s.delete(k)));
      });
    });
  }

  async recall(path) {
    await this.ready;
    let hit = this.mem.get(path);
    if (!hit) {
      const row = await tx(this.db, 'cache', 'readonly', (s) => s.get(this.key(path)));
      if (row) hit = row.blob ? { blob: row.blob } : { json: JSON.parse(row.json) };
      if (hit) this.mem.set(path, hit);
    }
    return hit || null;
  }

  // a GET answered from the device, with what the outbox changed on top
  async read(path, raw) {
    const hit = await this.recall(path);
    if (raw) return hit && hit.blob ? new Response(hit.blob, { status: 200 }) : null;
    let json = hit && 'json' in hit ? hit.json : undefined;
    for (const [coll, re] of Object.entries(ITEM)) {
      const m = path.match(re);
      if (!m) continue;
      const mine = this.local[coll][m[1]];
      if (mine && mine.deleted) return undefined;
      if (mine) return { ...(json || {}), ...mine.value };
    }
    for (const [coll, re] of Object.entries(COLLECTIONS)) {
      if (!re.test(path)) continue;
      if (json === undefined) json = { [coll]: [] };
      return this.overlay(coll, json);
    }
    return json;
  }

  overlay(coll, json) {
    const list = Array.isArray(json[coll]) ? json[coll] : null;
    if (!list) return json;
    const mine = this.local[coll] || {};
    const out = list.filter((x) => !(mine[x.id] && mine[x.id].deleted)).map((x) => (mine[x.id] && mine[x.id].value ? { ...x, ...mine[x.id].value } : x));
    for (const [id, m] of Object.entries(mine)) {
      if (m.created && !m.deleted && !out.some((x) => x.id === id)) out.unshift({ ...m.value, id });
    }
    return { ...json, [coll]: out };
  }

  // ------------------------------------------------------------ changes made offline
  spec(method, path) {
    const bare = path.split('?')[0];
    for (const [m, re, coll, kind] of QUEUEABLE) {
      if (m !== method) continue;
      const hit = bare.match(re);
      if (hit) return { coll, kind, item: hit[1] || '', bare };
    }
    return null;
  }

  canQueue(method, path, body) {
    return !!this.spec(method, path) && !(body instanceof Blob || body instanceof ArrayBuffer || body instanceof Uint8Array);
  }

  async enqueue(method, path, body) {
    await this.ready;
    const sp = this.spec(method, path);
    const b = body && typeof body === 'object' ? JSON.parse(JSON.stringify(body)) : {};
    let answer = { ok: true, offline: true };
    if (sp.kind === 'create') {
      const id = tmpId();
      const value = { ...b, id, created: now(), updated: now(), offline: true };
      if (sp.coll === 'notes') Object.assign(value, { version: 'offline', preview: String(b.body || '').slice(0, 160), kind: b.kind || 'md', tags: b.tags || [] });
      if (sp.coll === 'tasks') Object.assign(value, { done: !!b.done, subtasks: b.subtasks || [] });
      this.local[sp.coll][id] = { created: true, value };
      this.outbox.push({ id: tmpId(), method, path, body: b, at: Date.now(), coll: sp.coll, item: id, create: true });
      answer = value;
    } else if (sp.kind === 'update') {
      const cached = await this.read(sp.bare, false);
      const prev = this.local[sp.coll][sp.item];
      const fields = { ...b };
      delete fields.base;
      const value = { ...(cached && typeof cached === 'object' ? cached : {}), ...(prev ? prev.value : {}), ...fields, id: sp.item, updated: now() };
      if (sp.coll === 'notes' && b.base) value.version = b.base;      // the version the server knows, for the next save
      this.local[sp.coll][sp.item] = { created: !!(prev && prev.created), value };
      // one change per item in the outbox: the latest fields, with the version the server knew first
      const same = this.outbox.find((o) => o.method === method && o.path === path);
      if (same) { const base = same.body.base; same.body = { ...same.body, ...b }; if (base !== undefined) same.body.base = base; }
      else this.outbox.push({ id: tmpId(), method, path, body: b, at: Date.now(), coll: sp.coll, item: sp.item });
      answer = value;
    } else if (sp.kind === 'delete') {
      const prev = this.local[sp.coll][sp.item];
      if (prev && prev.created) {                        // made offline and deleted offline: nothing to send
        this.outbox = this.outbox.filter((o) => o.item !== sp.item);
        delete this.local[sp.coll][sp.item];
      } else {
        this.outbox = this.outbox.filter((o) => !(o.item === sp.item && o.method !== 'POST'));
        this.local[sp.coll][sp.item] = { deleted: true };
        this.outbox.push({ id: tmpId(), method, path, body: b, at: Date.now(), coll: sp.coll, item: sp.item });
      }
    } else {                                              // a file saved: the newest text replaces a waiting one
      const key = sp.bare + '|' + (b.folder || '') + '|' + (b.path || '') + '|' + (b.file || '') + '|' + (b.project || '');
      const same = this.outbox.find((o) => o.fileKey === key);
      if (same) { const base = same.body.base_mtime; same.body = { ...b }; if (base !== undefined) same.body.base_mtime = base; }
      else this.outbox.push({ id: tmpId(), method, path, body: b, at: Date.now(), fileKey: key, label: b.path || b.file || 'a file' });
      answer = { ok: true, offline: true, path: b.file || b.path || '', mtime: b.base_mtime ?? null };
      const rb = READBACK[sp.bare];
      if (rb) {
        const [getPath, merge] = rb(b);
        const old = await this.recall(getPath);
        await this.remember(getPath, merge(old && old.json));
      }
    }
    await this.persist();
    this.emit();
    return answer;
  }

  // ------------------------------------------------------------ sending the outbox
  kick(delay = 0) { clearTimeout(this._kick); this._kick = setTimeout(() => this.sync(), delay); }

  realPath(path) { return path.replace(/off[a-z0-9]{8,}/g, (t) => this.ids[t] || t); }
  realBody(body) { return JSON.parse(JSON.stringify(body || {}).replace(/off[a-z0-9]{8,}/g, (t) => this.ids[t] || t)); }

  async sync() {
    await this.ready;
    if (this.syncing || !this.outbox.length) return;
    this.syncing = true;
    this.done = 0;
    this.total = this.outbox.length;
    this.emit();
    let reached = true;
    while (this.outbox.length) {
      const op = this.outbox[0];
      let result;
      try {
        result = await this.client.send(op.method, this.realPath(op.path), this.realBody(op.body));
      } catch (e) {
        if (!e.status) { reached = false; break; }          // still offline: try again later
        if (e.status === 409 && op.coll === 'notes') await this.keepBoth(op, e);
        else if (e.status !== 404 || op.method !== 'DELETE') this.failed(op, e.message);
        result = null;
      }
      if (result && result.conflict) {                       // a file changed on another device meanwhile
        this.conflicts.push({ ...op, theirs: result.content ?? null, mtime: result.mtime ?? null, at: Date.now() });
        this.dispatchEvent(new CustomEvent('conflict', { detail: op }));
      }
      if (op.create && result && result.id) {
        this.ids[op.item] = result.id;
        delete this.local[op.coll][op.item];
      }
      this.outbox.shift();
      if (op.item && !this.outbox.some((o) => o.item === op.item) && this.local[op.coll]) delete this.local[op.coll][op.item];
      this.done += 1;
      await this.persist();
      this.emit();
    }
    this.syncing = false;
    if (reached) { this.down = false; if (!this.outbox.length) { this.ids = {}; await this.persist(); } }
    this.emit();
    if (reached && this.total) this.dispatchEvent(new CustomEvent('synced', { detail: { count: this.done } }));
  }

  async keepBoth(op, err) {
    // the note was changed on another device too: theirs stays, yours becomes a note of its own
    const mine = op.body || {};
    try {
      await this.client.send('POST', '/api/v1/notes', { title: (mine.title || 'Note') + ' (written offline)', body: mine.body || '',
        kind: mine.kind || 'md', project: mine.project || '', tags: mine.tags || [] });
      this.dispatchEvent(new CustomEvent('notice', { detail: 'A note changed on another device while you were offline: both versions are kept.' }));
    } catch { this.failed(op, err.message); }
  }

  failed(op, why) {
    this.dispatchEvent(new CustomEvent('notice', { detail: `A change made offline could not be saved (${why}).` }));
  }

  // "Keep mine" on a conflict: the file is written again, over the other version
  async keepMine(index) {
    const c = this.conflicts[index];
    if (!c) return;
    const body = { ...c.body };
    delete body.base_mtime;
    if (/\/code\/file$/.test(c.path)) body.force = true;
    await this.client.send(c.method, c.path, body);
    this.conflicts.splice(index, 1);
    await this.persist();
    this.emit();
  }

  async keepTheirs(index) {
    this.conflicts.splice(index, 1);
    await this.persist();
    this.emit();
  }
}
