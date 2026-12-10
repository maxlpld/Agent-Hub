# Vendored libraries

Served by the engine itself, so the interface never loads anything from another host.

| Folder  | Library                    | Version  | Licence    | Source                                   |
|---------|----------------------------|----------|------------|------------------------------------------|
| pdfjs   | PDF.js (legacy build)      | 6.2.108  | Apache-2.0 | npm package `pdfjs-dist`, `legacy/build` |

`pdfjs/` holds `pdf.min.js` and `pdf.worker.min.js` (renamed from `.mjs`), the character maps (`cmaps/`), the
standard fonts (`standard_fonts/`), the image decoders (`wasm/`, with their own licence files) and colour profiles
(`iccs/`). The PDF scripting engine (QuickJS) is left out: Mona never runs scripts inside PDFs.

`SHA256SUMS` lists every vendored file with its checksum (`sha256sum`). `tools/build_web.py` refuses a file that is
not the published one, and `tools/privacy_scan.py` skips only files that match it.
