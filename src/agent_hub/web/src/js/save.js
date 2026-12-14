// 0.21.1: saving a file a page made (an export) where the user says — and always saying what happened.
//   in the app window   this computer's Save dialog, opened by Mona itself: where first, the file after
//   in a browser        the browser's own "Save as" picker where it has one, else its download folder
//   on an iPhone        the share sheet ("Save to Files")
// 0.21.2: a file is never handed to another program to be saved from there. An app window older than the page
// (it could not save) brings itself up to date, restarts, and then asks where to save the file that was waiting.
// Every download link of every page goes the same way in the app window.
// 0.21.3: an app window of any age saves through the page's own "Save as" window where it has one (a secure
// address): nothing to update first. A window from before 0.11 cannot update itself: it says the one command that
// installs the app again.
import { bridge, call } from './bridge.js';
import { h, toast, notice, dialog, button } from './ui.js';

const KINDS = { pdf: 'PDF', docx: 'Document', odt: 'Document', rtf: 'Rich text', html: 'Web page', md: 'Markdown', tex: 'LaTeX', txt: 'Plain text',
  zip: 'Archive', png: 'Picture', pptx: 'Presentation', json: 'Data' };

function fileName(name) {
  const clean = String(name || 'file').replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_').replace(/^[ .]+|[ .]+$/g, '');
  return clean.slice(0, 150) || 'file';
}

function toBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = () => reject(new Error('The file could not be read'));
    reader.readAsDataURL(blob);
  });
}

// The files the pages made (blob: addresses), so a download link in the app window is saved without being followed.
const made = new Map();
const makeUrl = URL.createObjectURL.bind(URL);
const dropUrl = URL.revokeObjectURL.bind(URL);
URL.createObjectURL = (thing) => { const url = makeUrl(thing); if (thing instanceof Blob) made.set(url, thing); return url; };
URL.revokeObjectURL = (url) => { made.delete(url); dropUrl(url); };

const plainClick = HTMLAnchorElement.prototype.click;
function download(blob, name) {
  const url = makeUrl(blob);
  const a = h('a', { href: url, download: name, rel: 'noopener' });
  document.body.append(a); plainClick.call(a); a.remove();
  setTimeout(() => dropUrl(url), 60_000);
}

const isApple = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const has = (slot) => !!(bridge() && typeof bridge()[slot] === 'function');
export const hostSaves = () => has('chooseSave') || has('saveFile');
const hasPicker = () => typeof window.showSaveFilePicker === 'function' && window.isSecureContext;

async function pick(name, mime) {
  const ext = (name.match(/\.[A-Za-z0-9]+$/) || [''])[0];
  const types = ext && /^[\w.+-]+\/[\w.+-]+$/.test(mime || '') ? [{ description: KINDS[ext.slice(1).toLowerCase()] || 'File', accept: { [mime]: [ext] } }] : undefined;
  try { return await window.showSaveFilePicker({ suggestedName: name, types }); } catch (e) {
    // the click is too old for the browser (the file took a while to make): one more click, then the same window
    if (!e || (e.name !== 'SecurityError' && e.name !== 'NotAllowedError')) throw e;
  }
  const go = await dialog('Where to save the file?', h('p', {}, `“${name}” is ready.`), [{ label: 'Cancel' }, { label: 'Save…', kind: 'primary', value: () => 'go' }]);
  if (go !== 'go') { const stop = new Error('cancelled'); stop.name = 'AbortError'; throw stop; }
  return window.showSaveFilePicker({ suggestedName: name, types });
}

async function write(handle, blob) {
  const out = await handle.createWritable();
  await out.write(blob);
  await out.close();
}

// The share sheet of an iPhone or iPad; needs a tap that is still "fresh", so a second tap is asked for when it is not.
async function share(blob, name) {
  const file = new File([blob], name, { type: blob.type || 'application/octet-stream' });
  if (!navigator.canShare || !navigator.canShare({ files: [file] })) return false;
  try { await navigator.share({ files: [file] }); return true; } catch (e) {
    if (e && e.name === 'AbortError') return 'cancelled';
    if (!e || e.name !== 'NotAllowedError') return false;
  }
  const go = await dialog('The file is ready', h('p', {}, `“${name}” is ready. Choose where to save it.`), [{ label: 'Cancel' }, { label: 'Save…', kind: 'primary', value: () => 'go' }]);
  if (go !== 'go') return 'cancelled';
  try { await navigator.share({ files: [file] }); return true; } catch (e) { return e && e.name === 'AbortError' ? 'cancelled' : false; }
}

const baseName = (path) => String(path).split(/[\\/]/).pop();
const savedNotice = (path) => notice(`Saved: ${baseName(path)}`, { detail: path, label: 'Show in folder', onclick: () => call('showSaved', path), iconName: 'check' });

// ---------------------------------------------------------------- the app window
async function saveInWindow(name, produce, quiet) {
  if (has('chooseSave')) {                                   // where first …
    const where = JSON.parse(await call('chooseSave', name) || '{}');
    if (where.cancelled || !where.ticket) return { saved: false, cancelled: true };
    const file = await produce();                             // … the file after (an error goes to the caller)
    const blob = file instanceof Blob ? file : file.blob;
    const r = JSON.parse(await call('saveChosen', where.ticket, await toBase64(blob)) || '{}');
    if (!r.path) { toast(r.error || 'The file could not be saved', 'error'); return { saved: false }; }
    if (!quiet) savedNotice(r.path);
    return { saved: true, how: 'app', path: r.path, name: baseName(r.path) };
  }
  const file = await produce();
  const blob = file instanceof Blob ? file : file.blob;
  if (!(file instanceof Blob) && file.name) name = fileName(file.name);
  if (has('saveFile')) {                                     // the app window of 0.21.1: the file, then where
    const r = JSON.parse(await call('saveFile', await toBase64(blob), name) || '{}');
    if (r.cancelled) return { saved: false, cancelled: true };
    if (!r.path) { toast(r.error || 'The file could not be saved', 'error'); return { saved: false }; }
    if (!quiet) savedNotice(r.path);
    return { saved: true, how: 'app', path: r.path, name: baseName(r.path) };
  }
  await outdatedWindow(blob, name);                          // an older app window: it cannot write a file
  return { saved: false, waiting: true };
}

// The one command that installs the app again on this computer, for a window that cannot update itself.
const installCommand = () => `curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install-desktop.sh | bash${/^https?:/.test(location.origin) && !/^https?:\/\/(127\.0\.0\.1|localhost)(:|$)/.test(location.origin) ? ' -s -- --server ' + location.origin : ''}`;
export function reinstallNote() {
  const command = installCommand();
  const copy = button('Copy', { kind: 'small', icon: 'copy', onclick: async () => { try { await navigator.clipboard.writeText(command); toast('Copied'); } catch { toast('Select the line and copy it', 'error'); } } });
  return h('div', {}, h('p', {}, 'The Mona app on this computer was installed before it could update itself, so updates never reached it. Close Mona, run this line once in a terminal, and open Mona again; from then on it updates itself.'),
    h('pre', { class: 'install-line' }, command), h('div', { class: 'row' }, copy));
}

// ---- an app window older than the page. The file waits here (in this window's own storage) while the window
// brings itself up to date and restarts; then Mona asks where to save it. No other program is involved.
const store = () => new Promise((resolve, reject) => {
  const open = indexedDB.open('mona-save', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('waiting');
  open.onsuccess = () => resolve(open.result);
  open.onerror = () => reject(open.error);
});
async function waiting(mode, value) {
  const db = await store();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('waiting', mode === 'get' ? 'readonly' : 'readwrite');
      const box = tx.objectStore('waiting');
      const req = mode === 'get' ? box.get('file') : mode === 'put' ? box.put(value, 'file') : box.delete('file');
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}

let job = null;                                             // one update of this window at a time
let installed = false;
const watchers = new Set();
function updateWindow(watch) {
  if (watch) watchers.add(watch);
  if (installed) return Promise.resolve({ ok: true });
  if (!job) {
    job = new Promise((resolve) => {
      const b = bridge();
      const finish = (v) => { try { b.updateProgress.disconnect(on); } catch {} job = null; installed = !!v.ok; watchers.clear(); resolve(v); };
      const on = (json) => {
        let pr = {};
        try { pr = JSON.parse(json); } catch {}
        watchers.forEach((w) => w(pr));
        if (pr.state === 'failed') finish({ ok: false, error: pr.error || 'the installation failed' });
        else if (pr.state === 'done') finish({ ok: true, version: pr.version || '', fresh: pr.message !== 'Already up to date' });
      };
      try { b.updateProgress.connect(on); } catch {}
      call('updateApp').then((started) => { if (!started) finish({ ok: false, error: 'the update could not be started' }); });
    });
  }
  return job;
}

async function windowInfo() {
  let info = {};
  let host = null;
  try { info = JSON.parse(await call('appUpdateInfo') || '{}'); } catch {}
  try { host = JSON.parse(await call('hostUpdate') || 'null'); } catch {}
  return { version: info.version || '', can: !!info.can && has('updateApp') && has('restartApp'), host: host && host.host ? host.host : '' };
}

async function outdatedWindow(blob, name, again = false) {
  const info = await windowInfo();
  if (!info.can && !info.host) {                            // from before 0.11: it has no update of its own
    await dialog('This Mona window is too old to save files', reinstallNote(), [{ label: 'Close' }]);
    return;
  }
  if (!info.can) {                                          // Mona inside another program: that program updates it
    const go = await dialog('This window cannot save files yet', h('p', {}, `Mona here is version ${info.version || 'older than the page'}, inside ${info.host}. ` +
      `Update Mona, restart ${info.host}, then export again.`), [{ label: 'Close' }, { label: 'Open Updates', kind: 'primary', value: () => 'go' }]);
    if (go === 'go') location.hash = '#/settings/updates';
    return;
  }
  try { await waiting('put', { blob, name, type: blob.type }); } catch {}
  const fill = h('div', { class: 'update-fill' });
  const state = h('span', { class: 'muted small-text' }, 'Starting');
  const text = h('p', {}, again ? `Mona restarted but is still version ${info.version}. Trying once more; “${name}” is kept.`
    : `This window is Mona ${info.version}; saving files needs the current version. It is being installed, then Mona restarts and asks where to save “${name}”.`);
  const actions = h('div', { class: 'row' });
  const body = h('div', {}, text, h('div', { class: 'update-bar' }, h('div', { class: 'update-head' }, h('strong', {}, 'This app'), state),
    h('div', { class: 'update-track', role: 'progressbar', 'aria-label': 'This app update', 'aria-valuemin': 0, 'aria-valuemax': 100 }, fill)), actions);
  dialog('Updating Mona on this computer', body, []);
  const run = async () => {
    actions.replaceChildren();
    fill.classList.remove('failed');
    const r = await updateWindow((pr) => { fill.style.width = Math.max(3, Math.min(100, pr.percent || 3)) + '%'; state.textContent = pr.message || 'Working'; });
    if (!r.ok) {
      fill.classList.add('failed');
      state.textContent = 'Not installed';
      text.textContent = `Mona on this computer could not be updated: ${r.error}. “${name}” is kept.`;
      actions.replaceChildren(button('Try again', { kind: 'primary', onclick: run }));
      return;
    }
    fill.style.width = '100%';
    state.textContent = 'Restarting';
    // written with the file, where a restart cannot lose it: what to do when the window is back
    try { await waiting('put', { blob, name, type: blob.type, resume: { at: Date.now(), from: info.version, hash: location.hash, again } }); } catch {}
    const going = await call('restartApp');
    if (!going) text.textContent = `The update is installed. Close Mona and open it again: it then asks where to save “${name}”.`;
  };
  await run();
}

// At the start of the page: the file that waited for the restart is saved now (the Save dialog opens by itself).
export async function resumeSave() {
  if (!bridge()) return;
  let file = null;
  try { file = await waiting('get'); } catch {}
  if (!file) return;
  const flag = file.resume;
  try { await waiting('delete'); } catch {}                 // once: whatever happens next, the start after asks nothing
  if (!flag || !file.blob || Date.now() - (flag.at || 0) > 30 * 60_000) return;
  if (flag.hash && location.hash !== flag.hash) location.hash = flag.hash;
  if (!hostSaves()) {                                       // restarted, and still the old window
    const info = await windowInfo();
    if (!info.can) return;
    if (flag.again) {
      dialog('Mona could not update itself here', h('p', {}, `This window is still Mona ${info.version}. Install Mona again on this computer (the same command as the first time), then export once more.`), [{ label: 'Close' }]);
      return;
    }
    await outdatedWindow(file.blob, file.name, true);
    return;
  }
  await saveAs(file.name, file.type, async () => file.blob);
}

// At the start of the page: an app window older than the server brings itself up to date in the background (once a
// day at most), so the next export does not have to wait for it.
const numbers = (v) => String(v || '').split('.').map((n) => parseInt(n, 10) || 0);
const older = (a, b) => { const x = numbers(a); const y = numbers(b); for (let i = 0; i < 3; i += 1) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0); } return false; };
export async function keepWindowCurrent(serverVersion) {
  if (!bridge() || !serverVersion) return;
  const info = await windowInfo();
  if (!info.can || !info.version || !older(info.version, serverVersion)) return;
  const key = `${serverVersion}@${new Date().toISOString().slice(0, 10)}`;
  try { if (localStorage.getItem('mona-window-update') === key) return; localStorage.setItem('mona-window-update', key); } catch {}
  const r = await updateWindow();
  if (r.ok && r.fresh) notice(`Mona on this computer is updated${r.version ? ' to ' + r.version : ''}. Restart it to finish.`, { label: 'Restart', onclick: () => call('restartApp'), iconName: 'download', seconds: 20 });
}

// ---------------------------------------------------------------- every page
// Save the file `produce()` makes — a Blob, or {blob, name} when the engine names it — under `name` (a proposal: the
// user chooses). `pickFirst`: ask where before making the file (in a browser the question must follow the click at
// once; the app window always asks first). Resolves to {saved, how: 'app' | 'picker' | 'share' | 'download', path,
// name, cancelled}; an error of `produce` is thrown to the caller, one of saving is shown here.
export async function saveAs(name, mime, produce, { pickFirst = false, quiet = false } = {}) {
  name = fileName(name);
  const inWindow = !!bridge();
  if (inWindow && hostSaves()) {
    let failed = null;
    const made_ = async () => { try { return await produce(); } catch (e) { failed = e; throw e; } };
    try { return await saveInWindow(name, made_, quiet); } catch (e) {
      if (failed) throw failed;
      toast('The file could not be saved: ' + (e && e.message ? e.message : 'error'), 'error');
      return { saved: false };
    }
  }
  // a browser — or an app window that cannot save by itself yet: the page's own "Save as" window, where there is one
  let handle = null;
  if ((pickFirst || inWindow) && hasPicker()) {
    try { handle = await pick(name, mime); } catch (e) {
      if (e && e.name === 'AbortError') return { saved: false, cancelled: true };
      handle = null;                                         // no picker after all
    }
  }
  let file;
  try { file = await produce(); } catch (e) {
    if (handle && handle.remove) handle.remove().catch(() => {});      // the empty file the picker created
    throw e;
  }
  const blob = file instanceof Blob ? file : file.blob;
  if (!(file instanceof Blob) && file.name && !handle) name = fileName(file.name);
  try {
    if (!handle && !pickFirst && !inWindow && hasPicker()) {
      try { handle = await pick(name, mime); } catch (e) { if (e && e.name === 'AbortError') return { saved: false, cancelled: true }; }
    }
    if (handle) {
      let written = true;
      try { await write(handle, blob); } catch (e) {
        if (!inWindow) throw e;
        written = false;                                     // this window's engine refused: the window's own way
        if (handle.remove) handle.remove().catch(() => {});
      }
      if (written) {
        if (!quiet) notice(`Saved: ${handle.name}`, { iconName: 'check', seconds: 6 });
        return { saved: true, how: 'picker', name: handle.name };
      }
    }
    if (inWindow) {                                          // no way to write from this window: update or reinstall
      await outdatedWindow(blob, name);
      return { saved: false, waiting: true };
    }
    if (isApple()) {
      const shared = await share(blob, name);
      if (shared === 'cancelled') return { saved: false, cancelled: true };
      if (shared) return { saved: true, how: 'share', name };
    }
    download(blob, name);
    if (!quiet) notice(`Downloaded: ${name}`, { detail: 'The file is in the download folder of your browser. To be asked where each file goes, turn that on in the browser’s download settings.', iconName: 'download', seconds: 7 });
    return { saved: true, how: 'download', name };
  } catch (e) {
    toast('The file could not be saved: ' + (e && e.message ? e.message : 'error'), 'error');
    return { saved: false };
  }
}

// For the pages that save through a download link: in the app window the file goes through Mona's own saving.
export function saveInApp(blob, name) {
  if (!bridge()) return false;
  saveAs(name, blob.type, async () => blob).catch((e) => toast(e.message, 'error'));
  return true;
}

// In the app window a download link is not followed (nothing would be saved): the file it points to is saved here.
function takeOver(a) {
  if (!bridge() || !a || !a.hasAttribute('download')) return false;
  const href = a.href || '';
  const name = a.getAttribute('download') || 'file';
  const known = made.get(href);
  if (!known && !/^https?:/.test(href)) return false;
  saveAs(name, known ? known.type : '', async () => {
    if (known) return known;
    const r = await fetch(href, { credentials: 'same-origin' });
    if (!r.ok) throw new Error('The file could not be read');
    return r.blob();
  }).catch((e) => toast(e.message, 'error'));
  return true;
}
HTMLAnchorElement.prototype.click = function click() { if (!takeOver(this)) plainClick.call(this); };
document.addEventListener('click', (e) => {
  const a = e.target && e.target.closest ? e.target.closest('a[download]') : null;
  if (a && takeOver(a)) e.preventDefault();
}, true);

// A download the app window handled itself (a file opened as a page): it tells the page where the file went.
window.addEventListener('mona-saved', (e) => {
  const d = e.detail || {};
  if (!d.path) return;
  if (d.ok) savedNotice(d.path);
  else toast('The file could not be saved', 'error');
});
