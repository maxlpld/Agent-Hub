// 0.25: the CAD page's worker: loads the geometry kernel once (OpenCascade, about 23 MB, kept by the service worker
// after the first time) and builds models on request, so the page never freezes while a part is computed.
// Messages: {id, cmd: 'build', model, files, upTo} → {id, result} · {id, cmd: 'export', format, bodies} → {id, blob}
import { setKernel, build, meshes, exportBodies } from './kernel.js';

let ready = null;
let last = null;

function load() {
  if (!ready) {
    ready = (async () => {
      const occt = await import('../../vendor/occt/replicad_single.js');
      const replicad = await import('../../vendor/replicad/replicad.js');
      const oc = await occt.default();
      replicad.setOC(oc);
      setKernel(replicad);
      return true;
    })();
  }
  return ready;
}

self.onmessage = async (event) => {
  const { id, cmd } = event.data || {};
  try {
    await load();
    if (cmd === 'ping') { self.postMessage({ id, result: { ready: true } }); return; }
    if (cmd === 'build') {
      const { state, features, sketches, vars, varErrors } = await build(event.data.model, { files: event.data.files || {}, upTo: event.data.upTo });
      last = state;
      const mesh = meshes(state);
      const transfer = [];
      for (const b of mesh.bodies) for (const k of ['vertices', 'normals', 'triangles', 'lines']) if (b[k]) transfer.push(b[k].buffer);
      self.postMessage({ id, result: { ...mesh, features, sketches, vars, varErrors } }, transfer);
      return;
    }
    if (cmd === 'export') {
      if (!last) throw new Error('build the part first');
      const blob = exportBodies(last, event.data.format, event.data.bodies);
      self.postMessage({ id, result: { blob } });
      return;
    }
    throw new Error('unknown command ' + cmd);
  } catch (e) {
    self.postMessage({ id, error: (e && e.message) || String(e) });
  }
};
