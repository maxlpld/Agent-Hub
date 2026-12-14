// 0.21.1: saving a file a page made (an export) where the user says — and always saying what happened.
//   in the app window   this computer's Save dialog (through the host; a download link is not followed there)
//   in a browser        the browser's own "Save as" picker where it has one, else its download folder
//   on an iPhone        the share sheet ("Save to Files")
import { bridge, call } from './bridge.js';
import { h, toast, notice, dialog } from './ui.js';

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

function download(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: name, rel: 'noopener' });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

const isApple = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
export const hostSaves = () => !!(bridge() && typeof bridge().saveFile === 'function');
const hasPicker = () => !bridge() && typeof window.showSaveFilePicker === 'function' && window.isSecureContext;

function pick(name, mime) {
  const ext = (name.match(/\.[A-Za-z0-9]+$/) || [''])[0];
  const types = ext && /^[\w.+-]+\/[\w.+-]+$/.test(mime || '') ? [{ description: KINDS[ext.slice(1).toLowerCase()] || 'File', accept: { [mime]: [ext] } }] : undefined;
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

// Save the file `produce()` makes — a Blob, or {blob, name} when the engine names it — under `name` (a proposal: the
// user chooses). `pickFirst`: ask where before making the file (in a browser the question must follow the click at
// once). Resolves to {saved, how: 'app' | 'picker' | 'share' | 'download', path, name, cancelled}; an error of
// `produce` is thrown to the caller, one of saving is shown here.
export async function saveAs(name, mime, produce, { pickFirst = false, quiet = false } = {}) {
  name = fileName(name);
  let handle = null;
  if (pickFirst && hasPicker()) {
    try { handle = await pick(name, mime); } catch (e) {
      if (e && e.name === 'AbortError') return { saved: false, cancelled: true };
      handle = null;                                         // no picker after all: the download folder
    }
  }
  let made;
  try { made = await produce(); } catch (e) {
    if (handle && handle.remove) handle.remove().catch(() => {});      // the empty file the picker created
    throw e;
  }
  const blob = made instanceof Blob ? made : made.blob;
  if (!(made instanceof Blob) && made.name && !handle) name = fileName(made.name);
  try {
    if (bridge()) {
      if (!hostSaves()) {                                   // an app window from before 0.21.1: its viewer opens the file
        const opened = typeof bridge().openFile === 'function' && await call('openFile', await toBase64(blob), name);
        if (opened) { notice(`“${name}” was opened: save it from there.`, { detail: 'Update the Mona app on this computer (Settings › Updates) to choose where files are saved.' }); return { saved: true, how: 'opened', name }; }
        toast('Update the Mona app on this computer to save files from it (Settings › Updates).', 'error');
        return { saved: false };
      }
      const r = JSON.parse(await call('saveFile', await toBase64(blob), name) || '{}');
      if (r.cancelled) return { saved: false, cancelled: true };
      if (!r.path) { toast(r.error || 'The file could not be saved', 'error'); return { saved: false }; }
      if (!quiet) notice(`Saved: ${r.path.split(/[\\/]/).pop()}`, { detail: r.path, label: 'Show in folder', onclick: () => call('showSaved', r.path), iconName: 'check' });
      return { saved: true, how: 'app', path: r.path, name: r.path.split(/[\\/]/).pop() };
    }
    if (!handle && !pickFirst && hasPicker()) {
      try { handle = await pick(name, mime); } catch (e) { if (e && e.name === 'AbortError') return { saved: false, cancelled: true }; }
    }
    if (handle) {
      await write(handle, blob);
      if (!quiet) notice(`Saved: ${handle.name}`, { iconName: 'check', seconds: 6 });
      return { saved: true, how: 'picker', name: handle.name };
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

// For the pages that save through a download link: in the app window the file goes through the Save dialog instead.
export function saveInApp(blob, name) {
  if (!hostSaves()) return false;
  saveAs(name, blob.type, async () => blob);
  return true;
}

// A download the app window handled itself (a link to a file): it tells the page where the file went.
window.addEventListener('mona-saved', (e) => {
  const d = e.detail || {};
  if (!d.path) return;
  if (d.ok) notice(`Saved: ${String(d.path).split(/[\\/]/).pop()}`, { detail: d.path, label: 'Show in folder', onclick: () => call('showSaved', d.path), iconName: 'check' });
  else toast('The file could not be saved', 'error');
});
