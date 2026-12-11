// Signatures (0.16): draw one with the mouse, a trackpad, a pen or a finger, or import a photo or scan of it; keep
// several (kept on the engine, so they are on every device) and choose one when signing, as in Apple's Preview.
import { api } from './api.js';
import { h, button, toast, dialog, menu, confirmDialog } from './ui.js';

const urls = new Map();       // signature id → object URL of its picture

export async function signatureList() {
  try { return (await api.get('/api/v1/signatures')).signatures || []; } catch { return []; }
}

export async function signatureUrl(sig) {
  if (!urls.has(sig.id)) {
    const r = await api.request('GET', `/api/v1/signatures/${encodeURIComponent(sig.id)}/image`, undefined, { raw: true });
    urls.set(sig.id, URL.createObjectURL(await r.blob()));
  }
  return urls.get(sig.id);
}

// The menu of the Sign button: every saved signature (with its picture), a new one, managing them. ``onPick`` gets
// the chosen signature with the URL of its picture.
export async function chooseSignature(anchor, onPick) {
  const list = await signatureList();
  const items = list.map((s) => ({ label: s.name, icon: 'signature', onclick: async () => onPick({ ...s, url: await signatureUrl(s) }) }));
  items.push({ label: 'New signature…', icon: 'plus', onclick: async () => {
    const made = await newSignature();
    if (made) onPick({ ...made, url: await signatureUrl(made) });
  } });
  if (list.length) items.push({ label: 'Manage signatures…', icon: 'gear', onclick: () => manageSignatures() });
  const m = menu(anchor, items);
  const entries = [...m.querySelectorAll('.menu-item')];
  list.forEach(async (s, i) => { if (entries[i]) entries[i].append(h('img', { class: 'sig-thumb', src: await signatureUrl(s), alt: '' })); });
}

// Draw (or import) a new signature. Resolves to the saved signature or null.
export async function newSignature() {
  const canvas = h('canvas', { class: 'sig-pad', 'aria-label': 'Draw your signature here' });
  const name = h('input', { type: 'text', placeholder: 'Name (for example: Full signature, Initials)', 'aria-label': 'Name' });
  let ink = '#14213d', width = 2.6, strokes = 0, imported = null;
  const colours = [['#14213d', 'Black'], ['#1d4ed8', 'Blue']].map(([c, label]) => h('button', { type: 'button', class: 'hl-dot' + (c === ink ? ' on' : ''),
    style: { background: c }, 'aria-label': label, onclick: (e) => { ink = c; e.currentTarget.parentNode.querySelectorAll('.hl-dot').forEach((b) => b.classList.remove('on')); e.currentTarget.classList.add('on'); } }));
  const thick = h('input', { type: 'range', min: '1.2', max: '5', step: '0.2', value: String(width), 'aria-label': 'Pen width', oninput: () => { width = Number(thick.value); } });
  const preview = h('img', { class: 'sig-imported hidden', alt: 'Imported signature' });
  const fileIn = h('input', { type: 'file', accept: 'image/*', class: 'sr-only', onchange: () => {
    const f = fileIn.files[0];
    if (!f) return;
    imported = f;
    preview.src = URL.createObjectURL(f);
    preview.classList.remove('hidden');
    canvas.classList.add('hidden');
    if (!name.value) name.value = f.name.replace(/\.[^.]+$/, '');
  } });
  const body = h('div', { class: 'sig-dialog' },
    h('p', { class: 'muted small-text' }, 'Sign in the box with the mouse, the trackpad, a pen or your finger — or import a photo or scan of your signature on white paper (the paper becomes transparent).'),
    canvas, preview,
    h('div', { class: 'row' }, h('span', { class: 'hl-dots' }, colours), thick, h('span', { class: 'grow' }),
      button('Clear', { kind: 'small', onclick: () => { clear(); imported = null; preview.classList.add('hidden'); canvas.classList.remove('hidden'); } }),
      button('Import a picture…', { kind: 'small', icon: 'upload', onclick: () => fileIn.click() })),
    name, fileIn);
  const ctx = canvas.getContext('2d');
  const dpr = Math.min(window.devicePixelRatio || 1, 3);
  const size = () => {
    const w = Math.min(560, (window.innerWidth || 600) - 80), hh = Math.round(w * 0.36);
    canvas.style.width = w + 'px'; canvas.style.height = hh + 'px';
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(hh * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  };
  const clear = () => { ctx.clearRect(0, 0, canvas.width, canvas.height); strokes = 0; };
  let last = null, mid = null;
  const at = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top, p: e.pressure || 0.5 }; };
  canvas.addEventListener('pointerdown', (e) => { e.preventDefault(); canvas.setPointerCapture(e.pointerId); last = at(e); mid = last; strokes++;
    ctx.beginPath(); ctx.fillStyle = ink; ctx.arc(last.x, last.y, width / 2, 0, Math.PI * 2); ctx.fill(); });
  canvas.addEventListener('pointermove', (e) => {
    if (!last) return;
    const pt = at(e);
    const m = { x: (last.x + pt.x) / 2, y: (last.y + pt.y) / 2 };
    ctx.strokeStyle = ink;
    ctx.lineWidth = width * (e.pointerType === 'pen' ? 0.6 + pt.p : 1);
    ctx.beginPath(); ctx.moveTo(mid.x, mid.y); ctx.quadraticCurveTo(last.x, last.y, m.x, m.y); ctx.stroke();
    last = pt; mid = m;
  });
  const up = () => { last = null; };
  canvas.addEventListener('pointerup', up); canvas.addEventListener('pointercancel', up);
  setTimeout(size, 0);
  const ok = await dialog('New signature', body, [{ label: 'Cancel', value: () => null }, { label: 'Save', kind: 'primary', value: () => true }]);
  if (!ok) return null;
  let blob = imported;
  if (!blob) {
    if (!strokes) { toast('Draw your signature first', 'error'); return null; }
    blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
  }
  try {
    const saved = await api.request('POST', `/api/v1/signatures?name=${encodeURIComponent(name.value || '')}`, blob, { type: blob.type || 'image/png' });
    toast('Signature saved');
    return saved;
  } catch (e) { toast(e.message, 'error'); return null; }
}

export async function manageSignatures() {
  const list = await signatureList();
  const rows = h('div', { class: 'sig-manage' });
  const render = async (items) => {
    rows.replaceChildren(...(items.length ? await Promise.all(items.map(async (s) => h('div', { class: 'sig-row' },
      h('img', { class: 'sig-thumb big', src: await signatureUrl(s), alt: s.name }),
      h('span', { class: 'grow' }, s.name),
      button('Delete', { kind: 'ghost small danger', icon: 'trash', iconOnly: true, onclick: async () => {
        if (!(await confirmDialog('Delete the signature', `Delete “${s.name}”? PDFs already signed keep it.`, 'Delete', 'danger'))) return;
        try { await api.del('/api/v1/signatures/' + encodeURIComponent(s.id)); urls.delete(s.id); render(await signatureList()); } catch (e) { toast(e.message, 'error'); }
      } })))) : [h('p', { class: 'muted' }, 'No signature yet.')]));
  };
  await render(list);
  await dialog('Signatures', h('div', {}, rows, h('div', { class: 'row' }, button('New signature…', { kind: 'small', icon: 'plus', onclick: async () => { await newSignature(); render(await signatureList()); } }))),
    [{ label: 'Done', kind: 'primary', value: () => true }]);
}

