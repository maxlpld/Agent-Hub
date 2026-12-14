# Poster templates

A poster is a presentation with one page of a poster size, so a poster template is a presentation template: one
`.json` file (or a folder with `template.json` and its pictures):

    {"format": "spm-slides-template-v1", "name": "...", "description": "...",
     "size": "A0 portrait", "theme": {...}, "slides": [ ... ]}

- `size`: A0 portrait, A0 landscape, A1 portrait, A1 landscape, 36 x 48 in, 48 x 36 in. The page is 960 points
  wide; on an A0 portrait poster a font size of 11 pt prints at about 39 pt.
- `theme`: background_color, text_color, muted_color, accent_color, title_bar_color (the header), title_font,
  body_font, title_size, body_size.
- `slides` (optional): one page with its own layout. Without it Mona lays the poster out itself: a header with
  the title, authors and affiliations, then columns with the abstract, its figures and the sections to write.
  With it, the text box of role `title` takes the title, the first two of role `subtitle` the authors and the
  affiliations, the first of role `body` the text, and shapes marked `"placeholder": true` the figures.

*Import…* on the Poster page makes a template from a `.pptx` file or an exported poster; *Save as template…* in the
poster editor keeps the open poster.
