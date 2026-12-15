// 0.23: photos of paper. On the phone (or any device) a photo of handwritten notes, of a handwritten to-do list or
// of a sketch goes to the engine, a model you choose reads it, and the notes, the tasks or a clean redrawn drawing
// come back. The photo is made smaller here first (less to send over the phone's connection), and the engine
// deletes it as soon as the model has read it: nothing of it is kept on the server.
import { api } from './api.js';
import { h, button, toast, dialog, menu } from './ui.js';

const MODEL = 'mona-capture-model';
const SIDE = 2000;

export function captureModel() { try { return localStorage.getItem(MODEL) || 'auto'; } catch { return 'auto'; } }
function rememberModel(key) { try { localStorage.setItem(MODEL, key); } catch {} }

// A photo from the camera (on a phone: the camera opens at once) or from the pictures of the device
export function pickPhoto({ camera = true, multiple = false } = {}) {
  return new Promise((resolve) => {
    const input = h('input', { type: 'file', accept: 'image/*', multiple, style: { display: 'none' } });
    if (camera) input.setAttribute('capture', 'environment');
    let done = false;
    const finish = (files) => { if (done) return; done = true; input.remove(); resolve(files); };
    input.addEventListener('change', () => finish([...input.files]));
    input.addEventListener('cancel', () => finish([]));
    document.body.append(input);
    input.click();
  });
}

// At most SIDE px, upright, JPEG: a 12-megapixel phone photo of 4 MB becomes about 400 kB
export async function shrink(file, side = SIDE, quality = 0.88) {
  if (!/^image\/(jpeg|png|webp|heic|heif)$/i.test(file.type || '') && !/\.(jpe?g|png|webp|heic|heif)$/i.test(file.name || '')) return file;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const k = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
    if (k === 1 && file.size < 1_500_000 && /jpe?g/i.test(file.type)) { bitmap.close(); return file; }
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * k); canvas.height = Math.round(bitmap.height * k);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise((res) => canvas.toBlob(res, 'image/jpeg', quality));
    return blob ? new File([blob], (file.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' }) : file;
  } catch { return file; }                                  // the engine makes it smaller anyway
}

// The models that read pictures, for the chooser
async function models() {
  let list = [];
  try { list = (await api.get('/api/v1/backends')).backends || []; } catch {}
  const reads = list.filter((b) => ['claude-code', 'codex', 'pi', 'ollama'].includes(b.kind) || (b.kind === 'api' && ['openai', 'anthropic', 'gemini', 'ollama'].includes(b.wire)));
  return [['auto', 'Auto (the first that reads pictures)']].concat(reads.map((b) => [b.key, b.label]));
}

export async function chooseModel() {
  const options = await models();
  const sel = h('select', { 'aria-label': 'Model that reads the photo' }, options.map(([k, l]) => h('option', { value: k, selected: k === captureModel() }, l)));
  const ok = await dialog('Model that reads photos', h('div', { class: 'form' }, sel,
    h('p', { class: 'muted small-text' }, 'Used for photos of notes, to-do lists and sketches. The photo is deleted from the server as soon as it has been read.')),
  [{ label: 'Cancel' }, { label: 'Use it', kind: 'primary', value: () => 'ok' }]);
  if (ok === 'ok') { rememberModel(sel.value); toast('Photos are read by ' + options.find(([k]) => k === sel.value)[1]); }
}

const WHAT = { notes: 'Reading your notes…', todo: 'Reading your list…', sketch: 'Redrawing your sketch…' };

// Send a photo and wait for the result, with a Cancel; null when cancelled or failed (said in a pop-up)
export async function readPhoto(kind, file, { local = false } = {}) {
  const photo = await shrink(file);
  const q = new URLSearchParams({ kind, backend: captureModel() });
  if (local) q.set('local', '1');
  let job;
  try { job = await api.request('POST', '/api/v1/capture?' + q, photo); } catch (e) { toast(e.message, 'error'); return null; }
  const state = h('p', { role: 'status' }, (local ? 'Redrawing on the computer where Mona runs…' : WHAT[kind]) + (job.label && !local ? ` (${job.label})` : ''));
  const note = h('p', { class: 'muted small-text' }, 'The photo is deleted from the server as soon as it has been read.');
  let cancelled = false;
  const box = h('div', { class: 'form capture-wait' }, h('div', { class: 'update-track' }, h('div', { class: 'update-fill indeterminate' })), state, note);
  dialog('Photo', box, [{ label: 'Cancel', value: () => { cancelled = true; return 'cancel'; } }]);
  const close = () => { const o = box.closest('.overlay'); if (o) o.remove(); };
  let r = null;
  while (!cancelled) {
    await new Promise((res) => setTimeout(res, 700));
    if (!box.isConnected) cancelled = true;                 // closed with Esc: the same as Cancel
    if (cancelled) break;
    try { r = await api.get('/api/v1/capture/' + job.id); } catch (e) { r = { state: 'error', error: e.message }; }
    if (r.state !== 'running') break;
  }
  if (cancelled) { api.del('/api/v1/capture/' + job.id).catch(() => {}); return null; }
  close();
  if (r.state !== 'done') {
    toast((r.error || 'The photo could not be read') + (kind === 'sketch' && !local ? ' — or choose “Redraw without AI”' : ''), 'error');
    return null;
  }
  return r.result;
}

// The menu of photo actions next to a button; `items` are [{label, kind, icon, run(result)}]
export function photoMenu(anchor, items) {
  const go = (it, camera, local = false) => async () => {
    const [file] = await pickPhoto({ camera });
    if (!file) return;
    const result = await readPhoto(it.kind, file, { local });
    if (result) await it.run(result);
  };
  const entries = [];
  for (const it of items) {
    entries.push({ label: it.label, icon: it.icon || 'camera', onclick: go(it, true) });
    entries.push({ label: it.label.replace(/^Photo of/, 'Picture of') + ' (from your pictures)', icon: 'image', onclick: go(it, false) });
    if (it.kind === 'sketch') entries.push({ label: 'Redraw a sketch without AI', icon: 'pen', onclick: go(it, true, true) });
  }
  entries.push('-', { label: 'Model that reads photos…', icon: 'ai', onclick: () => chooseModel() });
  menu(anchor, entries);
}

export function svgUrl(svg) { return URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' })); }
