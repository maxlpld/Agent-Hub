# Abstract templates

One `.json` file per template (or a folder with `template.json` and a `media/` folder for its pictures):

    {"format": "mona-abstract-template-v1", "name": "...", "description": "...",
     "page": {"size": "A4", "orientation": "portrait", "margins_mm": [25, 25, 25, 25]},
     "page_limit": 1, "styles": {...}, "html": "..."}

- `page.size`: A4, Letter, A5 or A3; `margins_mm`: top, right, bottom, left.
- `page_limit`: the number of pages the abstract may have (0 = no limit); the editor warns beyond it.
- `styles` (optional): what the roles look like when it differs from the defaults, for example
  `{"base": {"font-family": "Arial", "font-size": "11pt"}, "title": {"font-size": "16pt"}}`.
  Roles: base (the page), title, authors, affiliation, heading, body, caption, references, note.
- `html`: the text, as described in the README of the Posters folder (paragraphs with `data-role`, figures the
  text flows around, lists, tables).

The Poster page also makes a template from a document: *Import…* reads a `.docx` file (the one a conference hands
out), and *Save as template…* in the abstract editor keeps the open abstract.
