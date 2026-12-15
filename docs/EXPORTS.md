# Export paths and how each is checked (0.22)

Typeset outputs (fixed layout: the file must look like the page) are separated from editable files (formatting and
media kept at the level the format supports), archives and plain text.

## Typeset: PDF, PNG, SVG

| Path | Renderer | Fonts | Check |
|---|---|---|---|
| Presentation / poster › Export as PDF | the page draws each slide on a canvas from its own layout (`slideCanvas`), the engine wraps the pictures in a PDF at the slide's size, a poster at its paper size (A0 841 × 1189 mm …) | the engine's font files, loaded by the page (`fonts.js`) before anything is measured; raster PDF, so no font table | `test_studio_022`: editor render vs export picture at 1920 × 1080 (under 1 % of inked pixels may differ by more than 64 grey levels; was about 24 %), page box 960 × 540 pt, A0 page box 841 × 1189 mm |
| Presentation / poster › Export slides as PNG | same canvas, 1920 px wide | as above | PNG size checked |
| Presentation / poster › Export as SVG (0.22) | the same layout written as SVG: text stays text, shapes stay shapes, pictures embedded | names the document fonts (a viewer without them substitutes) | text, font, shapes and opacity checked |
| Presentation / poster › Print / save as PDF (vector) | the browser's print of the page itself; waits for fonts, pictures and formulas (no fixed delay); a poster at its paper size | the browser embeds the fonts it shows (the engine's files) | manual: Chromium "Save as PDF"; depends on the browser's print dialog |
| Abstract › Export › PDF | `richdoc.standalone_html` + WeasyPrint (or Chromium) on the engine computer | `@font-face` with the same font files the editor loads, the PDF names and embeds the font really used; replacements reported with the export | `test_studio_022`: embedded families, extracted text with scientific glyphs, A4 page box; `test_poster_021` |
| Abstract › Print | the browser's print of the page | the engine's files (loaded first) | manual |
| LaTeX › PDF | LaTeX on the engine computer (or Mona's own engine) | LaTeX's own fonts, embedded by LaTeX | `test_mona_020_latex` |
| Notes › Make a PDF of this note; Purrview PDF | WeasyPrint / Chromium | system fonts of the engine computer | `test_notes_files_015`, `test_newspaper` |

## Editable files

| Path | What is kept | Limits | Check |
|---|---|---|---|
| Presentation / poster › .pptx | text boxes with runs (font name, size, bold, italic, colour), shapes, groups (0.22), polygons/stars/paths as freeforms (0.22), pictures, videos, notes | LaTeX boxes, SVG pictures, curved paths, cropped/filtered/masked pictures and page backgrounds go as the picture the page shows; the viewer needs the fonts named | `test_studio_022` (groups, freeforms, hidden layers, empty picture boxes), `test_mona_019` |
| Abstract › .docx / .odt / .rtf | paragraph styles, runs with fonts and sizes, figures with wrap, tables, page setup | a viewer without the font substitutes it; formulas as pictures | `test_poster_021` (written, read back, opened by a word processor) |
| Abstract › .html / .md / .tex / .txt | structure and text (figures in a .zip for md and tex) | no layout guarantee by design | `test_poster_021` |

## Archives

| Path | Check |
|---|---|
| Presentation / poster › .zip; poster project download | the deck and every file of `media/` (asset placed = copied into `media/`): `test_studio_022` (frame and scan survive copy and zip) |
| Assets › Export (bundle) / Import | manifest, files, studio sources, page templates, favourites: `test_studio_022` |
| Calendar › .ics, chat › Markdown | plain text formats, unchanged |

## Runtimes

Desktop app window, browser and Docker draw the page with the same font files (served by the engine), so the
fonts follow the engine computer, not the device. 0.23.2: Mona brings its own document fonts in the wheel (62 families,
`tools/font_pack.json`, built by `tools/fetch_fonts.py`): stand-ins of the same widths for Times New Roman (Tinos),
Arial and Helvetica (Arimo), Courier New (Cousine), Calibri (Carlito), Cambria (Caladea), Georgia (Gelasio), Palatino
and Book Antiqua (TeX Gyre Pagella), Bookman, Century Schoolbook, Avant Garde (TeX Gyre) and Computer Modern (Latin
Modern), and the fonts journals and theses use (STIX Two, EB Garamond, Charis SIL, Source Serif, Noto, IBM Plex,
Libre Baskerville …). So every server, a Docker image updated with the Update button included, has them without
installing anything; a font really installed on the computer still wins. Not exercised in this change: the Windows and macOS print dialogs,
and a real Docker build (CI's `printing-in-docker` job builds the image's base).
