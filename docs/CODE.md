# The Code page

A light editor in the spirit of VS Code, inside Mona (Ctrl+7, or *Code* in the sidebar). It is made for Python
first, and opens and colours any kind of text file.

## Opening a folder

*Browse…* picks a folder on the engine computer; you can also type its path, or click a recent folder or one of your
Mona projects' folders. The page remembers the open tabs of each folder.

## The layout

- **Left: the folder.** *Files* (new file, new folder, rename with F2, delete with Del, right-click for more),
  *Changes* (what Mona changed and you have not accepted yet) and *Search* (file names and lines, Ctrl+Shift+F).
  Ctrl+P goes to a file by name. Folders such as `.git`, `node_modules` and virtual environments are listed but never
  searched.
- **Middle: tabs and the editor.** A dot on a tab means it is not saved (Ctrl+S). Markdown and HTML files have a
  *Preview* beside the text; pictures and PDFs open as previews.
- **Below: Output and Terminal.** Ctrl+` shows or hides them.
- **Right: Mona**, a chat that works in this folder. Each message carries the open file and the cursor line, and the
  selection when there is one.

## Writing code

| Key | What it does |
|---|---|
| Enter | New line with the same indentation; one level more after `:` (Python, YAML) or an opening bracket, one level less after `return`, `pass`, `break`, `continue`, `raise` |
| Tab / Shift+Tab | Indent / outdent the selected lines (or insert spaces up to the next indent stop) |
| `(` `[` `{` `"` `'` | Closed automatically; typing the closing one steps over it; with a selection, wraps it |
| Backspace | In the indentation: back one level |
| Ctrl+/ | Comment or uncomment the lines (`#`, `//`, `--`, `<!-- -->` … by language) |
| Alt+Up / Alt+Down | Move the lines; with Shift: copy them |
| Ctrl+Shift+K | Delete the lines |
| Ctrl+F / Ctrl+H / Ctrl+G | Find / replace / go to a line |
| Ctrl+Z / Ctrl+Y | Undo / redo (every automatic step too) |

Long lines wrap at the edge of the window and follow it when the window is resized. Settings › Code sets the indent
size, the font size and wrapping. **Format** (the sparkle button) uses `ruff format` or `black` for Python when the
folder's environment (or the computer) has one, pretty-prints JSON, and otherwise turns tabs in the indentation into
spaces and removes trailing spaces. *Format on save* does it on every Ctrl+S.

## Running

**Run** (F5) saves the open file and runs it in the folder:

- Python in the folder's virtual environment: `.venv`, `venv` or `env`, found by itself. Without one, the Python
  set in Settings › Code, or the one on the computer.
- `node`, `bash`, `go run`, `ruby`, `perl`, `php`, `Rscript`, `julia`, `java`, `swift` … by the file's extension;
  C, C++ and Rust are compiled into `.mona-build/` first (`cargo run` when the folder has a `Cargo.toml`).
- Or the folder's own **run command** (the arrow next to Run), for example `python -m mypackage` or `npm start`.

The output streams below; a line for the program's input appears while it runs, and *Stop* ends it (and what it
started). `File "x.py", line 3` and `file.c:12` open the file at that line. When the program fails, **Ask Mona to fix
this** sends the output to Mona, who finds the cause and changes the code.

**The terminal** runs one command at a time in the folder with its virtual environment active (`cd` works, Up and
Down recall earlier commands, Ctrl+C stops a command).

## Python environment and packages

*No virtual environment: create .venv* (under the folder's name) creates one with one click. **Packages** lists what
is installed, installs packages (names with versions, `requirements.txt`, `pip install -e .`) and removes them,
always in the folder's environment. Only package names, versions, `-r <file in the folder>`, `-e`, `-U` and `--pre`
are accepted.

## Reviewing Mona's changes

When Mona changes files in the folder, the editor shows them as they happen: the new lines in **green**, the old ones
in **red**, unchanged stretches folded. Each change has **Accept** and **Reject**; *Accept all* / *Reject all* do a
whole file, and the *Changes* list does the whole folder. Rejecting a change puts the old lines back; rejecting a new
file removes it; rejecting a deletion brings the file back. *Edit* lets you change a file before you decide.

What counts as "changed" is the difference from the folder as you last approved it: the first time Mona works in the
folder that is how it was then; what you save yourself, rename or delete from the page is approved by doing it.
Changes made by another program while the page is open also show here.

## On your other devices: start at work, continue at home

The Code page shows the files of the computer where Mona's engine runs, and runs programs there. Every device paired
with that engine — your PC at work, your laptop at home, your iPhone — opens the same folders, the same files, the
same Mona chat and the same changes waiting for review (Settings › Code › *Use from paired devices*, on by default).

- **Unsaved edits follow you**: what you type is kept on the engine as a draft until you save; another device opens
  the file with it, marked *Unsaved changes from your other device* (Save or Discard).
- **The last run follows you**: opening the folder shows the last program run there with its output; still running,
  its output keeps coming in, and you can give it input or stop it.
- **Mona on your PC**: the PC must stay on (and Mona running), and your devices must reach it (Settings › Devices).
- **Mona on a server**: nothing else to do; it is always on. The folders are on the server (in Docker, inside
  `/home/agenthub`, which is kept across updates) — for example a git repository cloned there.

**Linked applications (0.18).** An application that works together with Mona — SPM Studio — registers its folders
with the engine you use: the welcome screen lists them by application and category (Scripts, Personalisation,
Results …), each with the guide its agents read first. When the engine is on this computer, they are the
application's own folders. On a server, they are copies the application keeps in step both ways: patch a script from
the phone, and the application has it at its next start (or at once when it is open). Mona's own documents (LaTeX
projects, presentations, templates) are listed too.

Turning it off: Settings › Code on any device. Turning it on again is only possible on the engine computer: Settings ›
Code there, or on a server `agent-hub code allow` (Docker: `docker compose exec agent-hub agent-hub code allow`;
`agent-hub code deny` and `agent-hub code status` too).

On a phone the file list and Mona open as panels; there is no Tab key or F5, so use the Run button (the automatic
indentation still works).

## Files from the agents in every chat

In any chat, the files an agent creates or changes during a turn are listed under its reply, and the first ones are
shown right there (Markdown, code, CSV, pictures, PDFs, web pages without their scripts, audio, video, and the text of
Word, Excel, PowerPoint and OpenDocument files). A card opens the file beside the chat, or downloads it. Keys, wallets
and `.env` files are never listed, and the preview only serves files listed in that chat.

## LaTeX (0.20: part of the Code page)

The start screen of the Code page lists your LaTeX projects under **LaTeX**: *New LaTeX project*, *Import…* (a
project archive, or its `.tex`, `.bib` and figure files — Mona works out which) and, on the computer itself, *Open a
project folder…*. A project opens in the LaTeX editor: files and outline on the left, the source in the middle, the
**PDF on the right, compiled again a moment after you stop typing** (*Auto-compile*, on by default; *Recompile* or
Ctrl+Enter at any time). *Code* (the arrow at the top left) goes back to the list; so does pressing **Code** in the
sidebar again.

* **No LaTeX on the computer where Mona runs** (a server, a container): press **Install LaTeX**. Mona downloads its
  own LaTeX engine (about 15 MB) into its data folder — no administrator, nothing else changes — and that engine
  fetches each package the first time a document uses it. A LaTeX distribution of the computer is used first when
  there is one.
* **Packages**: type a name or what the package does, tick it, *Add and install*: the `\usepackage` line goes into
  the preamble of the main document and the package is installed where LaTeX looks for it (the distribution's
  package manager, or its ready-made files into your personal TeX folder).
* **Sync**: push to and pull from an online LaTeX service through its Git access (address and token under *Sync
  settings*).

