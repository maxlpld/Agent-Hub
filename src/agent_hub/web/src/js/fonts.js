// 0.22: one source of fonts for the document editors and their exports. A document names fonts ("Calibri",
// "Inter" …); the computer where Mona runs says which real font stands for each name (the font itself, a font drawn
// to the same widths, or an explicit fallback) and hands over the font files. The editor loads those very files
// under the document's font names, so the page on screen, the picture drawn for a PDF or PNG, and the PDF the engine
// makes all use the same glyphs and widths — in the app window, a browser, the phone and Docker alike. A font that
// is missing is named with how to resolve it; nothing is swapped silently.
import { api } from './api.js';
import { h, button, dialog, toast, notice, put } from './ui.js';

const B = '/api/v1/docs/fonts';
const resolved = new Map();          // font name (lower case) -> what the engine answered
const loading = new Map();           // font name (lower case) -> Promise (its faces are in document.fonts)
const told = new Set();              // problems already shown in this window
let listing = null;                  // Promise<[{family, source, styles}]>
const STYLE_DESC = { regular: ['normal', '400'], bold: ['normal', '700'], italic: ['italic', '400'], bolditalic: ['italic', '700'] };
const GENERIC = new Set(['inherit', 'initial', 'unset', 'serif', 'sans-serif', 'monospace', 'system-ui', 'cursive', 'fantasy', '']);

export function cleanFamily(value) {
  return String(value || '').split(',')[0].trim().replace(/^["']|["']$/g, '').replace(/[^A-Za-z0-9 _\-.]/g, '').slice(0, 60).trim();
}

// the font names used by a piece of rich text (font-family declarations and <font face>)
export function familiesIn(html) {
  const out = [];
  const text = String(html || '');
  for (const m of text.matchAll(/font-family\s*:\s*([^;"}<]+)/gi)) out.push(m[1].replace(/&quot;|&#39;/g, ''));
  for (const m of text.matchAll(/<font\b[^>]*\bface\s*=\s*["']([^"']+)/gi)) out.push(m[1]);
  return unique(out);
}

function unique(names) {
  const seen = new Set();
  const out = [];
  for (const raw of names) {
    const name = cleanFamily(raw);
    if (!name || GENERIC.has(name.toLowerCase()) || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    out.push(name);
  }
  return out;
}

export function deckFamilies(deck) {
  const theme = (deck && deck.theme) || {};
  const names = [theme.title_font || 'Inter', theme.body_font || 'Inter'];
  for (const s of (deck && deck.slides) || []) for (const it of s.items || []) if (it.html) names.push(...familiesIn(it.html));
  return unique(names);
}

async function loadFamily(info) {
  if (!info.family || typeof FontFace === 'undefined') return;
  const faces = [];
  for (const style of info.styles || []) {
    if (info.variable && style.includes('bold')) continue;        // the variable file of this slant covers bold
    try {
      const r = await api.request('GET', `${B}/face?family=${encodeURIComponent(info.requested)}&style=${style}`, undefined, { raw: true });
      const [slant, weight] = STYLE_DESC[style];
      const face = new FontFace(info.requested, await r.arrayBuffer(), { style: slant, weight: info.variable ? '100 900' : weight });
      await face.load();
      faces.push(face);
    } catch { /* this face stays the browser's own choice; the report says so */ }
  }
  for (const face of faces) document.fonts.add(face);
}

// Load the engine's fonts for these font names; resolves with [{requested, family, status, message, …}] once the
// faces can be measured and drawn. Safe to call often: each name is asked for and loaded once.
export async function ensureFonts(families) {
  const names = unique(families || []);
  const unknown = names.filter((n) => !resolved.has(n.toLowerCase()));
  if (unknown.length) {
    try {
      const r = await api.post(`${B}/resolve`, { families: unknown });
      for (const info of r.fonts || []) resolved.set(String(info.requested).toLowerCase(), info);
    } catch { /* offline or an older engine: the device's own fonts are used, as before */ }
  }
  const out = [];
  const waits = [];
  for (const name of names) {
    const info = resolved.get(name.toLowerCase());
    if (!info) continue;
    out.push(info);
    if (!loading.has(name.toLowerCase())) loading.set(name.toLowerCase(), loadFamily(info));
    waits.push(loading.get(name.toLowerCase()));
  }
  await Promise.all(waits);
  if (document.fonts && document.fonts.ready) await document.fonts.ready;
  return out;
}

export function fontInfo(family) { return resolved.get(cleanFamily(family).toLowerCase()) || null; }

// Say once per window which fonts are missing and how to resolve that (a notice that leaves by itself). A font drawn
// to the same widths standing in for a well-known one (Liberation Serif for Times New Roman …) changes neither the
// look nor the line breaks much: it is listed in "Document fonts…" and not announced.
export function reportFonts(infos, where = '') {
  const missing = (infos || []).filter((i) => (i.status === 'fallback' || i.status === 'none') && !told.has(i.requested.toLowerCase() + '|' + i.status));
  if (!missing.length) return;
  for (const i of missing) told.add(i.requested.toLowerCase() + '|' + i.status);
  const head = missing.length === 1 ? `Font “${missing[0].requested}” is not available: “${missing[0].family || 'another font'}” is shown and exported instead`
    : `${missing.length} fonts are not available: other fonts are shown and exported instead`;
  notice(head + (where ? ` (${where})` : ''), { detail: missing.map((i) => i.message).join('\n'), label: 'Add a font…', onclick: () => fontsDialog(missing.map((i) => i.requested)), iconName: 'warning', seconds: 14 });
}

export function forgetFonts() { resolved.clear(); loading.clear(); listing = null; }

export function fontList(refresh = false) {
  if (!listing || refresh) listing = api.get(B).then((r) => r.fonts || []).catch(() => []);
  return listing;
}

function pickFontFiles() {
  return new Promise((resolve) => {
    const input = h('input', { type: 'file', accept: '.ttf,.otf,.ttc,.otc', multiple: true, style: { display: 'none' } });
    input.addEventListener('change', () => { const files = [...input.files]; input.remove(); resolve(files); });
    input.addEventListener('cancel', () => { input.remove(); resolve([]); });
    document.body.append(input);
    input.click();
  });
}

// Document fonts: what each font name of the open document turns into, and the fonts added to Mona
export async function fontsDialog(families = [], onchange = null) {
  const body = h('div', { class: 'form fonts-dialog' });
  const render = async () => {
    let ov = { fonts: [], added: [] };
    try { ov = await api.get(B); } catch (e) { put(body, h('p', { class: 'muted' }, e.message)); return; }
    forgetFonts();
    const infos = families.length ? await ensureFonts(families) : [];
    const label = { exact: 'installed', substitute: 'same widths', similar: 'similar font', fallback: 'missing', none: 'missing' };
    put(body,
      h('p', { class: 'muted small-text' }, 'Documents are shown and exported with the fonts of the computer where Mona runs, so the page and its PDF match on every device. A font added here is used everywhere at once.'),
      infos.length ? h('div', { class: 'section' }, h('h3', {}, 'Fonts of this document'), infos.map((i) => h('div', { class: 'list-row font-row', 'data-status': i.status },
        h('div', { class: 'grow' }, h('strong', { style: { fontFamily: `'${i.requested}'` } }, i.requested),
          h('small', {}, i.status === 'exact' ? (i.missing_styles.length ? i.message : 'The font itself') : i.message)),
        h('span', { class: 'chip small' + (i.status === 'fallback' || i.status === 'none' ? ' warn' : '') }, label[i.status] || i.status)))) : null,
      h('div', { class: 'section' }, h('h3', {}, 'Fonts added to Mona'),
        (ov.added || []).length ? ov.added.map((f) => h('div', { class: 'list-row' }, h('div', { class: 'grow' }, (f.families || []).join(', ') || f.file, h('small', {}, f.file)),
          button('Remove', { icon: 'trash', iconOnly: true, kind: 'ghost', onclick: async () => { try { await api.del(`${B}/file?name=${encodeURIComponent(f.file)}`); await render(); if (onchange) onchange(); } catch (e) { toast(e.message, 'error'); } } })))
          : h('p', { class: 'muted small-text' }, 'None yet.'),
        h('div', { class: 'row' }, button('Add a font…', { kind: 'primary', icon: 'plus', title: 'A font file (.ttf, .otf, .ttc) you have the right to use', onclick: async () => {
          const files = await pickFontFiles();
          for (const file of files) {
            try { const r = await api.request('POST', `${B}/add?name=${encodeURIComponent(file.name)}`, file); toast(`Added: ${(r.families || []).join(', ')}`); }
            catch (e) { toast(`${file.name}: ${e.message}`, 'error'); }
          }
          if (files.length) { await render(); if (onchange) onchange(); }
        } }))),
      h('p', { class: 'muted small-text' }, `${(ov.fonts || []).length} font families can be used, ${(ov.fonts || []).filter((f) => f.source === 'mona').length} of them come with Mona (common and publisher fonts, with stand-ins of the same widths for Times New Roman, Arial, Calibri, Cambria, Georgia, Palatino and Computer Modern).`));
  };
  await render();
  return dialog('Document fonts', body, [{ label: 'Close', kind: 'primary' }]);
}
