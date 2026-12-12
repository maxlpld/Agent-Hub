// 0.18: linked applications (SPM Studio): which ones are registered with this engine, which are open now and what
// they show, and a way for a page to ask an open one for something (export the open scan into a document …).
import { api } from './api.js';

const apps = new Map();
let loading = null;

export async function refreshApps() {
  if (loading) return loading;
  loading = api.get('/api/v1/apps').then((r) => {
    apps.clear();
    for (const a of r.apps || []) apps.set(a.id, a);
  }).catch(() => {}).finally(() => { loading = null; });
  return loading;
}

export function linkedApp(id) { return apps.get(id) || null; }
export function linkedApps() { return [...apps.values()]; }

// {message, summary} of the application's answer (up to a minute)
export function askApp(id, request) { return api.post(`/api/v1/apps/${encodeURIComponent(id)}/ask`, { request }); }

api.addEventListener('event', (e) => { if (e.detail && e.detail.type === 'apps.changed') refreshApps(); });
api.addEventListener('status', (e) => { if (e.detail && e.detail.connected) refreshApps(); });
setInterval(() => { if (document.visibilityState === 'visible' && api.connected) refreshApps(); }, 30000);
