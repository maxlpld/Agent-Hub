"""Where Mona's documents live, and the guides agents read before they change them (0.18)."""
from __future__ import annotations

from pathlib import Path

from . import settings

LATEX_GUIDE = """# LaTeX projects of Mona

Each folder here is one LaTeX project: a root `.tex` file with `\\documentclass`
(usually `main.tex`), other `.tex` files it `\\input`s or `\\include`s, a `.bib` bibliography and `figures/`.
The user edits them in the LaTeX editor of Mona's Code page (computer or phone) and compiles them there.

Rules for agents:
- Read the files you change first, and change only what was asked. Keep the user's text, numbers and references
  exactly; never invent results or citations.
- Put figures in `figures/` and include them with `\\includegraphics` inside a `figure` environment with a
  `\\caption` and a `\\label{fig:...}`; refer to them with `\\ref`.
- Add packages to the preamble of the main file (after the other `\\usepackage` lines).
- Never edit `.spm_build/` (compile output) or `.spm_latex.json` (project settings: `main` = root file,
  `engine` = latexmk | pdflatex | xelatex | lualatex | tectonic).
- To check your work, compile: `latexmk -pdf -interaction=nonstopmode -outdir=.spm_build main.tex` in the project
  folder (or ask for it with `<mona-doc>{"app": "latex", "action": "compile"}</mona-doc>`), and fix the errors.
- The page shows your changes as soon as the files are saved.
"""

SLIDES_GUIDE = """# Presentations of Mona

Each folder here is one presentation: `<Name>.spmdeck` (JSON, format `spm-deck-v1`) and `media/` (pictures,
GIFs, videos). The user edits them on Mona's Presentations page (computer or phone) and presents from there.

The deck: `{"format": "spm-deck-v1", "title", "size": "16:9" | "4:3" | "16:10", "width": 960, "height": 540,
"theme": {...}, "formula_preamble": "\\\\usepackage{...}", "slides": [...]}`. Coordinates are points of a 960 pt
wide slide, origin top left.

- Theme keys: background_color, text_color, muted_color, accent_color (#RRGGBB), title_font, body_font,
  title_size, body_size (pt), background_image (media path), title_bar (bool), title_bar_color, footer,
  slide_numbers (bool).
- A slide: `{"id", "layout", "background_color", "background_image", "hidden", "transition": "none" | "fade" |
  "push", "notes", "items": [...]}`; items are drawn in list order (last on top).
- Every item: `{"id", "type", "x", "y", "w", "h", "rotation", "opacity", "locked"}` plus, by type:
  - `text`: `html` (paragraphs `<p align=… style="font-family:'Inter'; font-size:20pt; color:#1A1D22;">`, or
    `<ul><li>` bullets), `fill_color`, `line_color`, `line_width`, `padding`, `valign` (top | middle | bottom),
    `role` (title | subtitle | body | caption)
  - `latex`: `source` (text with `$math$` or `\\\\[ … \\\\]`), `size` (pt), `color`, `align`, `fill_color`
  - `image` / `gif` / `video`: `src` (`media/…`), `fit` (contain | cover | stretch), video: autoplay, loop, muted;
    pictures: line_color, line_width, radius
  - `shape`: `shape` (rect | rounded | ellipse | triangle | line | arrow), fill_color, line_color, line_width,
    radius, `html` (text inside)

Rules for agents: keep ids unique (10 hex characters), keep text short (at most 6 bullets, titles at most 8 words),
copy pictures into `media/` and refer to them by their relative path, and write valid JSON (the page reloads the
file as soon as it changes). You can also act with requests such as
`<mona-doc>{"app": "slides", "action": "read"}</mona-doc>` (see your instructions).
"""

TEMPLATES_GUIDE = """# Templates of Mona's documents

- `LaTeX/`: one folder per template (`template.json` with name, description, main, category + the files, with
  `{{title}}`, `{{author}}`, `{{date}}` placeholders) or one `.tex` file.
- `Presentations/`: one `.json` file per template (`{"format": "spm-slides-template-v1", "name", "description",
  "size", "theme": {...}, "slides": [...]}`) or a folder with `template.json` and its pictures.
New projects are made from them on the LaTeX and Presentations pages.
"""


OLD_GUIDE_MARKS = ('like an Overleaf project', "on Mona's LaTeX page (computer or phone)")


def _outdated(guide: Path) -> bool:
    """A guide Mona wrote in an earlier version (recognised by a sentence only Mona's old text had)."""
    try:
        text = guide.read_text(encoding='utf8', errors='replace')
    except OSError:
        return False
    return any(mark in text for mark in OLD_GUIDE_MARKS)


def ensure(conf: dict | None = None) -> dict:
    """Create the folders and their guides (never overwriting a guide the user changed)."""
    roots = {'latex': settings.latex_root(conf), 'slides': settings.slides_root(conf),
             'templates': settings.templates_root(conf)}
    for key, text in (('latex', LATEX_GUIDE), ('slides', SLIDES_GUIDE), ('templates', TEMPLATES_GUIDE)):
        folder = roots[key]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            guide = folder / 'README.md'
            if not guide.exists() or _outdated(guide):
                guide.write_text(text, encoding='utf8')
        except OSError:
            pass
    return roots


def code_folders(data_root) -> list[dict]:
    """Mona's own documents on the Code page, next to the linked applications' folders."""
    settings.configure(data_root)
    out = []
    try:
        conf = settings.load()
        for name, path, hint in (('LaTeX projects', settings.latex_root(conf), 'Your LaTeX documents'),
                                 ('Presentations', settings.slides_root(conf), 'Your slide decks'),
                                 ('Templates', settings.templates_root(conf), 'LaTeX and presentation templates')):
            if Path(path).is_dir():
                guide = Path(path) / 'README.md'
                out.append({'name': name, 'path': str(path), 'hint': hint, 'category': 'Documents', 'app': 'Mona',
                            'guide': str(guide) if guide.is_file() else ''})
    except Exception:
        pass
    return out
