# Notes: text, PDFs, pictures and any file

Notes (Notes in the sidebar) holds three kinds of note, all kept by the engine, so every device you paired (your PC,
a laptop, your phone, the browser of a server) shows the same notes and continues where you stopped.

| Kind | What it is | Made by |
|---|---|---|
| Markdown | text with headings, lists, **bold**, formulas (`$x^2$`, `\ce{H2O}`, CO2) | New, or importing a `.md` file |
| Plain text | text shown as it is, in a fixed-width font | New › Plain-text note, or importing a `.txt` file |
| File | a PDF, a picture or any other file, with your own notes about it | Import (the button next to the project list) or dropping files on Notes |

A Markdown or text file can also be kept as a file (`?as=file` in the API). *More › Turn into a plain-text note*
switches a note between Markdown and plain text; *More › Download as a file* saves it as `.md` or `.txt`;
*More › Make a PDF of this note* makes a PDF of it (a new note).

## Reading a PDF

- Pages are drawn as you scroll; the text can be selected and copied. Zoom with − and +, *Fit width* fits the page to
  the window. Type a page number to jump. *Find in the PDF* searches every page (Enter: next, Shift+Enter: previous).
- **Highlights**: select text, choose a colour. Click a highlight for its comment, another colour, *Ask Mona* or
  *Delete*. The highlight button in the bar lists them all (with their comments) and jumps to each one. Highlights
  are saved in the PDF's own coordinates: they stay on the same words at any zoom and on every device, and two
  devices highlighting at the same time both keep theirs.
- **Ask Mona** about a selection: *Explain*, *Summarise*, *Translate* or *Ask…* (your own question). The answer
  appears in a panel next to the file (at the bottom on a phone). *Ask Mona* in the note's toolbar asks about the
  whole file: *Summarise it all*, *Key points*, *Questions to check my understanding*, or anything you type. Each
  note has its own chat (also in Chats, *Open in Chats*), so you can continue the conversation on another device.
- **Where you stopped**: the page and zoom are saved as you read; opening the note on another device starts there.
- Password-protected PDFs ask for the password when they open (it is not kept).

On the phone the selection menu sits at the bottom of the screen, above the keyboard area.

## Signing a PDF

*Sign* in the reader's bar (or *Tools › Sign…*) lists your signatures, with their pictures, as in Apple's Preview:

- **New signature…**: sign in the box with the mouse, the trackpad, a pen (pressure counts) or your finger, in black
  or blue, or **import a picture** — a photo or scan of your signature on white paper; the paper becomes transparent
  and the border is cut off. Give it a name (for example *Full signature* and *Initials*): keep as many as you like.
- Choose one: it appears on the page you are reading. Drag it into place, drag its corner to size it, then *Sign
  here*. The signature is written into the PDF (upright, even on a turned page); *Undo the last change* gives back
  the unsigned file.
- Your signatures are kept by the engine: drawn on the phone, they sign on the PC. *Manage signatures…* deletes
  them; PDFs already signed keep theirs.

This is a picture of your signature on the page (like Preview), not a certified digital signature.

## Tools

*Tools* in the note's toolbar. A change made to the note itself keeps the earlier file: *Tools › Undo the last
change* (five steps back). Tools that make something new add new notes next to it (same project and tags).

| PDF | Pictures |
|---|---|
| Compress (a little, medium, strong) | Rotate left or right, flip |
| Rotate pages (one, some or all) | Resize (percent or pixels) |
| Delete pages; keep or reorder pages; reverse the order | Crop |
| Extract pages to a new note; split (every N pages, or ranges) | Black and white |
| Merge with other PDFs (in the order you tick) | Compress |
| Pages to pictures (PNG or JPEG) | Convert (PNG, JPEG, WebP, GIF, TIFF, BMP, PDF) |
| Text of the PDF as a note | Put pictures into one PDF |
| Sign (your saved signatures); title and author; protect with a password; remove the password | |
| Copy with the highlights written in (real PDF highlight annotations) | |
| Download; download with the highlights; replace with another file | Download; replace with another file |

Pages are given like `1-3, 5, 8-`, `odd`, `even`, `last` or `all`.

The tools run on the engine with **pypdf** and **Pillow** (installed with Mona; *Repair* in Settings › Purrview ›
Printing installs them again). With **PyMuPDF** installed, compression is stronger and the engine can turn pages into
pictures for the agents too (the Notes page does it in the browser either way). Other files (Word, Excel, PowerPoint,
CSV, code, audio, video, web pages) open in the same preview as in chats, and can be downloaded or replaced; Word,
Excel, PowerPoint and OpenDocument files can be turned into a PDF (*Tools › Make a PDF of it*) when LibreOffice is
installed on the engine's computer.

## Mona and the other agents

Agents can read, search and change your notes and their files:

- **Claude Code** and **Codex** get the `mona-notes` MCP server with every turn: `notes_list`, `note_read`,
  `note_create`, `note_update`, `note_operations`, `note_tool`, `note_merge`, `note_import`, `note_export`,
  `signatures_list` (to sign a PDF when you ask them to).
- **Pi** and any agent with a shell use the same as a command (JSON on stdout):

  ```
  python -m agent_hub.notes_tools list "battery"
  python -m agent_hub.notes_tools read <note id>
  python -m agent_hub.notes_tools tool <note id> pdf.compress --args '{"level": "strong"}'
  python -m agent_hub.notes_tools tool <note id> pdf.delete --args '{"pages": "3-4"}'
  python -m agent_hub.notes_tools merge <id> <id>
  python -m agent_hub.notes_tools create "Summary" --body "..."
  python -m agent_hub.notes_tools import ~/Downloads/report.pdf
  python -m agent_hub.notes_tools export <note id> ~/Desktop/
  ```

Both talk to the engine running on the same computer, with its local token, so a change appears at once on every
device and can be undone in Notes. To turn the tools off for agents, set `notes_tools` to `false` in the settings.

The same operations work on files outside Notes: `python -m agent_hub.doctools <operation> <file> [files]
--args '{...}' --out <folder>` (`python -m agent_hub.doctools list` lists them).

## Formulas

Chats, Markdown notes and Purrview show formulas with real subscripts and superscripts, without loading
anything from another site:

- LaTeX between `$…$`, `$$…$$` (centred), `\(…\)` or `\[…\]`: fractions, roots, Greek letters, operators, arrows,
  `\mathrm`, `\text`, `\mathbb`, accents, `\SI{5}{\micro\metre}`;
- chemistry in `\ce{…}` (`\ce{2H2 + O2 -> 2H2O}`, `\ce{N2 + 3H2 <=> 2NH3}`, `\ce{SO4^2-}`);
- formulas written plainly in a sentence: CO2, H2O, Fe2O3, CaCO3, SO4^2-, Na+, Fe3+. Words such as COVID19, H1N1,
  B12 or H100 are left alone.

`$5 and $10` stays money. Inline code and links are never changed.
