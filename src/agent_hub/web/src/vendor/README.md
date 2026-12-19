# Vendored libraries

Served by the engine itself, so the interface never loads anything from another host.

| Folder  | Library                    | Version  | Licence    | Source                                   |
|---------|----------------------------|----------|------------|------------------------------------------|
| pdfjs   | PDF.js (legacy build)      | 6.2.108  | Apache-2.0 | npm package `pdfjs-dist`, `legacy/build` |
| replicad | replicad (CAD modelling)  | 1.2.2    | MIT        | npm package `replicad`, `dist/replicad.js` and its chunk |
| occt    | OpenCascade, replicad build | 1.2.1  | LGPL-2.1   | npm package `replicad-opencascadejs`, `dist/replicad_single.*` |
| three   | three.js                   | 0.187.0  | MIT        | npm package `three`, `build/three.module.js` and `three.core.js` |

`pdfjs/` holds `pdf.min.js` and `pdf.worker.min.js` (renamed from `.mjs`), the character maps (`cmaps/`), the
standard fonts (`standard_fonts/`), the image decoders (`wasm/`, with their own licence files) and colour profiles
(`iccs/`). The PDF scripting engine (QuickJS) is left out: Mona never runs scripts inside PDFs.

`SHA256SUMS` lists every vendored file with its checksum (`sha256sum`). `tools/build_web.py` refuses a file that is
not the published one, and `tools/privacy_scan.py` skips only files that match it.

`replicad/`, `occt/` and `three/` (0.25) are the CAD page's geometry kernel and 3D view. They run only on the CAD
page, in a worker of the browser, and are kept by the service worker once opened (about 23 MB). The OpenCascade build
is LGPL-2.1: it is shipped unchanged as its own files (`replicad_single.js` and `.wasm`), so it can be replaced by
another build of the same version.
