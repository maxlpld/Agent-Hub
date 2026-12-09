// 0.13: reading a file inside Mona: Markdown as a document, code coloured with line numbers, tables for CSV,
// pictures, PDFs, audio and video, web pages (without their scripts), and the text of Word, Excel, PowerPoint and
// OpenDocument files. Used under a chat reply (the files an agent made) and on the Code page.
import { api } from './api.js';
import { h, icon, button, escapeHtml, toast } from './ui.js';
import { highlightLines, languageOf } from './highlight.js';

const EXT = (name) => (String(name || '').split('.').pop() || '').toLowerCase();
const IMAGE = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg', 'ico', 'avif'];
const AUDIO = ['mp3', 'wav', 'ogg', 'm4a', 'flac', 'aac', 'opus'];
const VIDEO = ['mp4', 'webm', 'mov', 'm4v', 'ogv'];
const EXTRACT = ['docx', 'doc', 'odt', 'rtf', 'xlsx', 'xlsm', 'xls', 'ods', 'pptx', 'ppt', 'odp', 'eml', 'msg', 'epub'];
const TEXT_NAMES = ['dockerfile', 'makefile', 'license', 'readme', '.gitignore', '.env.example'];
const MAX_TEXT = 3_000_000;

export function previewKind(name) {
  const ext = EXT(name);
  const base = String(name || '').split(/[\\/]/).pop().toLowerCase();
  if (['md', 'markdown', 'mdown'].includes(ext)) return 'markdown';
  if (IMAGE.includes(ext)) return 'image';
  if (ext === 'pdf') return 'pdf';
  if (['html', 'htm', 'xhtml'].includes(ext)) return 'html';
  if (['csv', 'tsv'].includes(ext)) return 'table';
  if (AUDIO.includes(ext)) return 'audio';
  if (VIDEO.includes(ext)) return 'video';
  if (EXTRACT.includes(ext)) return 'extract';
  if (ext === 'ipynb') return 'notebook';
  if (languageOf(name) !== 'text' || ['txt', 'log', 'text', 'out', 'err'].includes(ext) || TEXT_NAMES.includes(base) || !base.includes('.')) return 'code';
  return 'none';
}

export function canPreview(name) { return previewKind(name) !== 'none'; }

// Where the bytes come from: the chat (a file listed under a reply) or the Code page (a file in the open folder)
export function chatSource(chatId, f) {
  const q = `/api/v1/chats/${chatId}/file?path=${encodeURIComponent(f.path)}`;
  return { key: 'c:' + f.path + ':' + (f.mtime || ''), url: q, textUrl: q + '&as=text', name: f.name };
}
export function codeSource(folder, rel) {
  const q = `/api/v1/code/raw?folder=${encodeURIComponent(folder)}&path=${encodeURIComponent(rel)}`;
  return { key: 'k:' + folder + ':' + rel + ':' + Date.now(), url: q, name: rel.split('/').pop() };
}

const cache = new Map();          // key -> Promise<Blob>
function blobOf(src) {
  if (!cache.has(src.key)) {
    const p = api.request('GET', src.url, undefined, { raw: true }).then((r) => r.blob());
    p.catch(() => cache.delete(src.key));
    cache.set(src.key, p);
    if (cache.size > 40) cache.delete(cache.keys().next().value);
  }
  return cache.get(src.key);
}

// Download / open the file with the computer's own app
export async function download(src) {
  try {
    const blob = await blobOf(src);
    const url = URL.createObjectURL(blob);
    const a = h('a', { href: url, download: src.name || 'file', rel: 'noopener' });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) { toast(e.message, 'error'); }
}

// Fill `box` with the preview of the file. Returns a function that frees what it made (object URLs).
export async function renderPreview(box, src, opts = {}) {
  const urls = [];
  const kind = previewKind(src.name);
  const url = async (type) => {
    const blob = await blobOf(src);
    const u = URL.createObjectURL(type ? new Blob([blob], { type }) : blob);
    urls.push(u);
    return u;
  };
  const text = async () => {
    const blob = await blobOf(src);
    if (blob.size > MAX_TEXT) throw new Error('This file is too large to show here: open it instead.');
    return blob.text();
  };
  box.replaceChildren(h('div', { class: 'muted small-text preview-loading' }, 'Loading…'));
  try {
    if (kind === 'markdown') {
      box.replaceChildren(h('article', { class: 'doc-preview', html: documentMarkdown(await text()) }));
    } else if (kind === 'code') {
      box.replaceChildren(codeBlock(await text(), src.name, opts.line));
    } else if (kind === 'notebook') {
      box.replaceChildren(notebook(await text()));
    } else if (kind === 'table') {
      box.replaceChildren(table(await text(), EXT(src.name) === 'tsv' ? '\t' : ','));
    } else if (kind === 'image') {
      box.replaceChildren(h('div', { class: 'image-preview' }, h('img', { src: await url(EXT(src.name) === 'svg' ? 'image/svg+xml' : ''), alt: src.name })));
    } else if (kind === 'pdf') {
      box.replaceChildren(h('iframe', { class: 'pdf-preview', src: await url('application/pdf'), title: src.name }));
    } else if (kind === 'html') {
      // a web page made by an agent: shown without running its scripts (sandbox), the source one click away
      const source = await text();
      const frame = h('iframe', { class: 'html-preview', sandbox: '', title: src.name });
      frame.srcdoc = source;
      let showing = 'page';
      const toggle = button('Source', { icon: 'code', kind: 'small ghost', onclick: () => {
        showing = showing === 'page' ? 'source' : 'page';
        body.replaceChildren(showing === 'page' ? frame : codeBlock(source, src.name));
        toggle.querySelector('span:last-child').textContent = showing === 'page' ? 'Source' : 'Page';
      } });
      const body = h('div', { class: 'html-body' }, frame);
      box.replaceChildren(h('div', { class: 'preview-tools' }, toggle), body);
    } else if (kind === 'audio') {
      box.replaceChildren(h('audio', { controls: true, src: await url(), class: 'media-preview' }));
    } else if (kind === 'video') {
      box.replaceChildren(h('video', { controls: true, src: await url(), class: 'media-preview' }));
    } else if (kind === 'extract' && src.textUrl) {
      const r = await api.get(src.textUrl);
      box.replaceChildren(r.text ? h('pre', { class: 'extract-preview' }, r.text)
        : h('p', { class: 'muted' }, r.error || r.summary || 'No text could be read from this file.'));
    } else {
      box.replaceChildren(h('div', { class: 'no-preview' }, icon('file'), h('p', {}, 'No preview for this kind of file.'),
        button('Open', { icon: 'download', onclick: () => download(src) })));
    }
  } catch (e) {
    box.replaceChildren(h('div', { class: 'no-preview' }, icon('warning'), h('p', {}, e.message || 'Cannot show this file.')));
  }
  return () => urls.forEach((u) => URL.revokeObjectURL(u));
}

export function codeBlock(text, name, line = 0) {
  const lines = highlightLines(text, languageOf(name));
  const pre = h('pre', { class: 'code-preview' });
  pre.innerHTML = lines.map((l, i) => `<div class="l${i + 1 === line ? ' hit' : ''}">${l || ' '}</div>`).join('');
  return pre;
}

function table(text, sep) {
  const rows = parseCsv(text, sep).slice(0, 1001);
  const t = h('table', { class: 'csv-preview' });
  rows.forEach((r, i) => t.append(h('tr', {}, r.map((c) => h(i === 0 ? 'th' : 'td', {}, c)))));
  const note = rows.length > 1000 ? h('p', { class: 'muted small-text' }, 'The first 1000 rows.') : null;
  return h('div', { class: 'csv-wrap' }, t, note);
}

export function parseCsv(text, sep = ',') {
  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i += 1; } else if (c === '"') quoted = false; else cell += c;
    } else if (c === '"' && cell === '') quoted = true;
    else if (c === sep) { row.push(cell); cell = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i += 1;
      row.push(cell); rows.push(row); row = []; cell = '';
      if (rows.length > 5000) return rows;
    } else cell += c;
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

function notebook(text) {
  let nb;
  try { nb = JSON.parse(text); } catch { return codeBlock(text, 'x.json'); }
  const box = h('div', { class: 'nb-preview' });
  for (const cell of (nb.cells || []).slice(0, 400)) {
    const src = Array.isArray(cell.source) ? cell.source.join('') : String(cell.source || '');
    if (cell.cell_type === 'markdown') box.append(h('div', { class: 'doc-preview nb-md', html: documentMarkdown(src) }));
    else {
      box.append(codeBlock(src, 'cell.py'));
      for (const o of cell.outputs || []) {
        const t = o.text || (o.data && o.data['text/plain']) || '';
        if (t) box.append(h('pre', { class: 'nb-out' }, Array.isArray(t) ? t.join('') : String(t)));
      }
    }
  }
  return box;
}

// ------------------------------------------------------------ Markdown as a document (headings, tables, lists, quotes)
export function documentMarkdown(src) {
  const lines = String(src || '').replace(/\r\n/g, '\n').split('\n');
  let out = '';
  let i = 0;
  const para = [];
  const flush = () => { if (para.length) { out += '<p>' + inlineMd(para.join(' ')) + '</p>'; para.length = 0; } };
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if ((m = line.match(/^\s*(```+|~~~+)\s*([\w+-]*)/))) {
      flush();
      const fence = m[1];
      const lang = m[2] || '';
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith(fence)) { body.push(lines[i]); i += 1; }
      i += 1;
      const coloured = highlightLines(body.join('\n'), languageOf('x.' + (lang || 'txt'))).join('\n');
      out += `<pre class="code"><code>${coloured}</code></pre>`;
      continue;
    }
    if ((m = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/))) { flush(); out += `<h${m[1].length}>${inlineMd(m[2])}</h${m[1].length}>`; i += 1; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); out += '<hr>'; i += 1; continue; }
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      flush();
      const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const head = cells(line);
      const align = cells(lines[i + 1]).map((c) => (c.startsWith(':') && c.endsWith(':') ? 'center' : c.endsWith(':') ? 'right' : ''));
      i += 2;
      let t = '<table><thead><tr>' + head.map((c, k) => `<th${align[k] ? ` style="text-align:${align[k]}"` : ''}>${inlineMd(c)}</th>`).join('') + '</tr></thead><tbody>';
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        t += '<tr>' + cells(lines[i]).map((c, k) => `<td${align[k] ? ` style="text-align:${align[k]}"` : ''}>${inlineMd(c)}</td>`).join('') + '</tr>';
        i += 1;
      }
      out += t + '</tbody></table>';
      continue;
    }
    if (/^\s*>/.test(line)) {
      flush();
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { q.push(lines[i].replace(/^\s*>\s?/, '')); i += 1; }
      out += '<blockquote>' + documentMarkdown(q.join('\n')) + '</blockquote>';
      continue;
    }
    if ((m = line.match(/^(\s*)([-*+]|\d+[.)])\s+/))) {
      flush();
      const ordered = /\d/.test(m[2]);
      out += ordered ? '<ol>' : '<ul>';
      while (i < lines.length && (m = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/))) {
        let item = m[3];
        const task = item.match(/^\[( |x|X)\]\s+(.*)$/);
        if (task) item = `<input type="checkbox" disabled${task[1] !== ' ' ? ' checked' : ''}> ` + inlineMd(task[2]);
        else item = inlineMd(item);
        const nested = m[1].length >= 2 ? ' class="nested"' : '';
        out += `<li${nested}>${item}</li>`;
        i += 1;
      }
      out += ordered ? '</ol>' : '</ul>';
      continue;
    }
    if (!line.trim()) { flush(); i += 1; continue; }
    para.push(line.trim());
    i += 1;
  }
  flush();
  return out;
}

function inlineMd(s) {
  const codes = [];
  let t = escapeHtml(s).replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  t = t.replace(/!\[([^\]]*)\]\(([^)\s]+)[^)]*\)/g, (_, alt) => `<span class="img-alt">[${alt || 'image'}]</span>`)
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_, a, b) => `<strong>${a || b}</strong>`)
    .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>')
    .replace(/(^|\W)_([^_\s][^_]*)_(?=\W|$)/g, '$1<em>$2</em>')
    .replace(/~~([^~]+)~~/g, '<del>$1</del>');
  return t.replace(/\u0000(\d+)\u0000/g, (_, k) => `<code>${codes[+k]}</code>`);
}

// ------------------------------------------------------------ the chat's file cards and inline previews
export function producedFiles(chatId, files, opts = {}) {
  const wrap = h('div', { class: 'produced' });
  const list = h('div', { class: 'produced-list' });
  files.forEach((f, idx) => {
    const src = chatSource(chatId, f);
    const card = h('button', { type: 'button', class: 'produced-card', title: f.path,
      onclick: () => (opts.onOpen ? opts.onOpen(f, src) : null) },
    icon(kindIcon(f.name)), h('span', { class: 'produced-name' }, f.name),
    h('span', { class: 'produced-meta' }, (f.rel && f.rel !== f.name ? f.rel.replace(/\/[^/]*$/, '') + ' · ' : '') + size(f.size)));
    list.append(card);
    if (idx < (opts.inline || 0) && canPreview(f.name) && f.size < 2_000_000) {
      const body = h('div', { class: 'produced-body' });
      const box = h('div', { class: 'produced-preview' },
        h('div', { class: 'produced-head' }, icon(kindIcon(f.name)), h('span', { class: 'produced-name' }, f.name),
          h('span', { class: 'spacer' }),
          opts.onOpen ? button('Open beside the chat', { icon: 'layout-columns', iconOnly: true, kind: 'ghost small', onclick: () => opts.onOpen(f, src) }) : null,
          button('Download', { icon: 'download', iconOnly: true, kind: 'ghost small', onclick: () => download(src) })),
        body);
      wrap.append(box);
      renderPreview(body, src);
    }
  });
  wrap.prepend(list);
  return wrap;
}

function size(n) {
  n = Number(n || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${Math.max(1, Math.round(n / 1024))} kB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

export function kindIcon(name) {
  const k = previewKind(name);
  return { markdown: 'file-doc', image: 'file-image', pdf: 'file-pdf', table: 'file-sheet', audio: 'mic', video: 'video',
    html: 'code', code: 'code', notebook: 'code', extract: EXT(name).startsWith('xl') || EXT(name) === 'ods' ? 'file-sheet'
      : EXT(name).startsWith('pp') || EXT(name) === 'odp' ? 'file-slides' : 'file-doc' }[k] || 'file';
}
