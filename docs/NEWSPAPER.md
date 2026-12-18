# Purrview

Every day, at a time you choose, the engine prepares a short **edition** of new scientific papers chosen for you:
it finds new papers, ranks them against your interests on your own computer, picks a few, reads a legal full text,
writes a clear and pedagogical presentation of each paper **without changing what the paper says**, checks every
number against the paper, and publishes the edition in the app. It can print the edition every morning and offer it
as an RSS feed for a Magic Mirror, and it learns from your ratings and comments.

It works in every mode — the app on your PC, the local background service, and server mode (a home server or a VPS
reached through Tailscale), which is the natural home for it: the server prepares the edition at night, whether your
PC is on or not.

![](screenshots/desktop-light-daily-paper.png)

## Since 0.19: papers are read, not skimmed

* **Published papers only.** Preprints (arXiv, bioRxiv and other servers) are left out; an arXiv entry appears once
  it carries the DOI of its journal version. *Settings › Purrview › Sources › Published papers only.*
* **Established journals.** By default a paper passes when its journal has an h-index of 100 or more (or, for a
  young journal, a two-year mean citedness of 6 or more — figures from OpenAlex, looked up once a month per
  journal), or when you listed the journal yourself. *Journals accepted › Any journal* turns this off.
* **The whole paper.** The writer receives the paper page by page up to its reference list (about 24 000 tokens
  hold a whole paper; a longer one loses its acknowledgements and methods first, never its results), and pictures
  of up to six figures to look at. Claude Code works in the folder of the PDF and opens it itself.
* **Fact-checked.** A second call receives the paper and the article, corrects what the paper does not support,
  brings overstated claims back to the authors' words and rewrites a recap that only reworded the abstract. Then
  the local checks compare every number with the source, as before.
* **Readable papers first.** When no full text can be read for a chosen paper, the next best candidates are tried
  (up to eight) and the first that can be read takes its place; the edition says so. A paper with neither a full
  text nor an abstract is not shown.
* **Consensus.** When you are signed in (Settings › Research sources), Purrview asks Consensus for published
  papers on your focus — new ones join the candidates, an established older one can fill the *Background* slot —
  and for the literature on each chosen paper's question. The article then has **In context**: how the finding
  stands next to that work, naming only works Consensus returned (anything else is removed by the checks).
* **Is it ready?** Settings › Purrview starts with a check of the schedule, your interests, the sources, who
  writes, where full texts come from, Consensus and the last edition. `GET /api/v1/newspaper/check`.
* **The page.** An article starts with the finding, **The paper, explained**, its **figures** and the **main
  results**; question, method, equations, limits, glossary, further reading and the corrections made by the
  checks are under *More about this paper*.
* **Budget.** Reading whole papers and checking them takes more tokens: the default daily budget is 300 000
  (an earlier default of 60 000 is raised once; a value you chose is kept). The usage guard no longer skips a
  subscription only because one of its windows resets in more than four hours.

## What happens every day

| Step | Where | Model |
|---|---|---|
| 1. **Collect** new papers since the last edition: arXiv (your categories), OpenAlex and Crossref (your journals, your keywords), journal RSS feeds, Semantic Scholar (references, citation counts). Only metadata and abstracts are kept; a preprint and its journal version become one item with both links. | engine | none |
| 2. **Rank**: similarity to your interests (a local embedding model through Ollama, or word statistics in pure Python when none is set) + what your ratings taught it (topics, sources, venues, kinds of article) + quality signals (venue, citation speed, authors you follow) − papers already shown; muted topics never appear. The top is diversified (Maximal Marginal Relevance). | engine | none |
| 3. **Shortlist**: a local model reads the best 20 titles and abstracts and gives each a score with a one-line reason. Without a local model this step is skipped. | engine | local only |
| 4. **Choose** the edition: new papers closest to your focus, a *Background* paper (an older work cited by several of today's papers, that you have never been shown), and an *Exploration* paper (outside your focus, close in method). | engine | none |
| 5. **Full text**: a legal copy (open access first, your library only if you allow it, see below), read on the engine: the whole text page by page, figure captions and pictures, references. | engine | none |
| 6. **Write**: one request per paper to the writing model, strict JSON, both a long and a short version of every part. | engine → your model | cloud (or local) |
| 7. **Check**: every number with its unit must appear in the paper; every result must point to a real section or page; "read next" items must come from the paper's references or today's candidates. Anything failing is removed or flagged — never kept silently. A retracted paper is never chosen. | engine | none |
| 8. **Publish**: the edition in the app, a print PDF, the feed, and a notification "Today's paper is ready". | engine | none |

If the engine was off at the set time, it prepares the edition once when it starts (catch-up, on by default) — never
twice for the same day. "Prepare an edition now" (in Purrview view) adds one at any time, within the budget.

### An article

Each article has: the title, authors, venue, date, DOI and arXiv links, an *Open access* or *Library* badge (or
*Based on the abstract only*), then **TL;DR**, **The question**, **What they did**, **Main results** (each with the
section or page it comes from), **Key figure** (the original caption, cited, and what to look at), **Why it matters
to you** (clearly marked as the assistant's commentary, not a claim of the paper), **Limits** (only those the authors
state), **Glossary** and **Read next**. At the end of the edition: **Sources** (every paper and link used, with DOI)
and the tokens and cost of the edition.

Under each article: **Open PDF** (the cached legal copy, otherwise the open-access link, otherwise the DOI link —
through your library's prefix when set), **Discuss in chat** (a new chat in *Research & literature* with the stored
text and presentation attached — no new download, no new summary), **Get full text** (for an abstract-only article:
tries your library now, or lets you drop a PDF you have; the article is then rewritten from the full text), two
ratings (quality of the presentation, relevance to you), quick tags (Too long, Too technical, Unclear figure
explanation, Great pick, Not my field), a comment box and a **Star** (keeps the article after the retention period).

## What an article explains (0.16)

Each article explains the paper, not only its abstract: after the TL;DR comes **The paper, explained**, a recap built
step by step (the context and the gap, what was done and why, what was found with its numbers, how the results
support the conclusion, what it changes), in plain words with every notion defined, and never going beyond the
source. Then the **key equations** (as in the paper, with what each symbol means) and the **figures** that illustrate
the recap (up to three, each with what to look at), with their pictures cut from the PDF (the region above the
caption; with PyMuPDF the best cut, otherwise the largest picture on the page, and in the app the page itself when
there is no picture). Every number in the recap and the explanations is checked against the source; a sentence
whose number is not there is removed.

**Who writes**: an API key, then a local model, then **the agents** (Claude Code or Codex, with their own sign-in)
when nothing else can, within the subscription guard; an agent whose usage is not reported yet may write (Settings ›
Purrview › Writing model: *Let the agents write*, *Unknown usage is fine*, *Recap, equations and figures*). An
article that stays "abstract only" says why, and **Write it now** writes it (from the kept PDF, a full text found
now, or the abstract).

## Formulas (0.15)

Titles and abstracts keep their formulas: subscripts and superscripts (`CO<sub>2</sub>`), MathML and TeX from the
publishers' metadata are kept as LaTeX instead of being flattened to "CO 2". The writer is told to keep every
formula, unit and chemical species and to write them as plain formulas (CO2, SO4^2-), in `\ce{…}` or in LaTeX
(`$T_c$`). The page in the app and the printed PDF both show them with real subscripts, superscripts, fractions and
symbols (Mona's own renderer: nothing is loaded from another site). See [Notes › Formulas](NOTES.md#formulas).

## Setting it up on a server

1. Install and pair the server as in [SERVER_MODE.md](SERVER_MODE.md).
2. For printing and PDF extraction: since 0.14 the Docker image, `install.sh` and every update install them
   (PyMuPDF, WeasyPrint with its system libraries and fonts, pypdf, and CUPS); elsewhere Settings › Daily
   Paper › Printing › *Repair* adds the Python parts (or `pip install "agent-hub[newspaper]"`).
   Without it, Mona uses Playwright's headless Chromium for the print PDF when it is installed, and pypdf for
   reading PDFs; Settings › Purrview › Printing says which renderer it found.
3. In the app (any device): **Settings › Purrview**.
   * *Interests*: your current focus in your own words, keywords, other interests with weights, seed papers (DOIs
     that describe your interests well), authors you follow, muted topics.
   * *Sources*: arXiv categories, journals (ISSN or name), journal RSS feeds, and a **contact e-mail** — the
     literature services ask for one for polite use, and Unpaywall needs it. It is stored on the engine only and is
     never exported.
   * *Writing model & budget*: see below.
   * *Schedule*: turn it on; 03:00 by default, in the server's local time.

Your interests, your contact e-mail, your proxy and your printer are settings in the data folder
(`newspaper/settings.json`, readable only by the engine's user). Nothing about you is in the code or the repository.

## Model and budget

* **Writing model**: by default the first **API key** you added (a mid-size model is enough — the task is careful
  explanation, not deep reasoning). You can pick another model in the settings.
* **Fallback order** when that model is unavailable or over budget: another API key, then a local model, then
  "abstract only" (the article shows the abstract and metadata, with no generated text).
* **Subscriptions** (Claude Code, Codex) are used only if you pick one explicitly, and then only under the **usage
  guard**: at most 50 % of each usage window used (above it, only when the window resets within 4 hours; both are
  settings).
* **Daily budget** in tokens (300 000 by default) and an optional **cost cap**. Before writing, the engine estimates
  the cost; over the budget it writes fewer papers, then falls back as above. With a cost cap and a model whose
  price it does not know, it does not use that model.
* **Saving tokens**: the batch API when the account offers it (Anthropic message batches: results are needed only
  by the print time); prompt caching (the fixed instructions, style rules and your writing notes come first, the
  same for every paper and every day); one request per paper writes both the long and the short version; a paper is
  never summarised twice (cached by DOI / arXiv id), and chats about a paper reuse the stored text.
* The tokens and cost of each edition appear in the usage figures as **Purrview**, and at the foot of the edition.

## Learning from you

* Ratings and tags adjust the ranking weights of the paper's topics, source, venue and kind of article (a simple
  rule, no model). Rating an article again replaces its earlier effect.
* Comments are kept as you wrote them. Once a week (or after 10 new comments) one small request condenses them into
  the **writing notes** (300 words at most), which you can read, edit or regenerate in Settings › Purrview ›
  Writing notes. They go into the cached part of every writing request.
* Optional (off by default): Mona can suggest new keywords from recent chats of projects you choose. Each
  suggestion is a card you accept or reject; nothing changes without your click.
* When you change your focus, the previous focus fades out slowly (half its weight after 30 days, a setting)
  instead of vanishing.

## The research crew: the agents practise on every edition

Reading papers every day is how a researcher learns a field and learns to write about it; Purrview is that
practice for the agents. Five roles learn from each edition and help with your own research work afterwards:

| Role | Helps you with | Learns from |
|---|---|---|
| **Scout** | finding sources for an article, a report or a question | which sources, venues and topics gave papers you rated relevant; which routes to a full text worked |
| **Reader** | reading a paper faithfully | every number, page reference, figure or reference the fact checker had to remove |
| **Explainer** | explaining, writing and rewriting clearly | your ratings of the presentation, the quick tags and the writing notes |
| **Synthesist** | connecting papers, building an argument or a theory | its research notebook: every paper read (finding, DOI, terms, topics) and a glossary with sources |
| **Critic** | checking a text against its sources before it goes out | the checker's rules and the mistakes found so far |

* Each role is a skill in Settings › Skills, given to Claude Code and Codex, and the built-in Searcher, Reader, Writer, Synthesist and Reviewer agents (0.24) (chat models get it as context when
  a message matches). Its instructions end with **What practice has taught**, rewritten after every edition. You
  can turn any of them off there; a turned-off role stays off.
* Learning costs no tokens: it counts and copies what each edition already contains. Optionally (on by default),
  once a week, one small request within Purrview's budget reflects on the week's corrections, ratings and
  comments and writes **practice notes** for the Reader and the Explainer, which you can read and edit.
* Purrview's own writing also follows what the crew learned (Settings › Purrview › Research crew ›
  Use in Purrview).
* Settings › Purrview › Research crew shows what each role has learned, can practise on the editions already
  stored ("Learn from past editions") and can start the practice again (the notebook, counts and practice notes are
  erased; your editions, ratings and comments stay).
* Everything the crew learns stays in the data folder (`newspaper/crew/`) on the computer that runs the engine.

## Library access (optional)

> Your institution's terms of use for e-resources apply. Check them before turning this on.

Open-access copies are always tried first (arXiv — also the arXiv version of a journal paper —, Unpaywall, OpenAlex,
the publisher's open-access PDF), even for papers your library would give you.

Settings › Purrview › Library access (off by default):

* **Proxy prefix**, EZproxy style, for example `https://library-proxy.example.edu/login?url=` (https only).
* **Sign-in**: preferably a **session** — *Sign in now* opens your library's sign-in page in a window of the app
  (single sign-on and two-factor work there); the session cookie is kept in the keyring, or the engine's encrypted
  vault on a server, until it expires. A username and password (kept there too) is the fallback for proxies without
  single sign-on. In a browser without the app, an advanced field takes a session cookie you copy yourself.
* When the session expires you get one notification "Library sign-in needed"; the engine never retries a failed
  login in a loop.
* The library is used **only for the papers chosen for an edition** (never for candidates or in bulk), at most 5 a
  day (a setting; 10 at the very most), one request at a time with pauses — and on demand when you press *Get full
  text*. *Test with a DOI* shows whether a full text is found, and how.
* Downloaded PDFs stay in the private data folder and are deleted with their edition (unless the article is starred).
  They are only ever served to your own paired devices.

## Printing

Settings › Purrview › Printing: print time (05:00 by default), printer, copies, two-sided, paper size (A4 or
Letter) and a **page limit** (2 by default). To fit the limit Mona uses the short versions, then smaller figures,
then leaves out the glossary, then the exploration article, then the background article — rendering and counting the
pages after each step. Body text never goes below 10 pt.

Where it prints:

* **On the server**: when the server can reach your printer through CUPS (for example a network printer at home),
  the engine prints with `lp` itself. Printers are listed with `lpstat` (Windows: the system's printer list).
* **On a paired desktop**: in server mode the printer is often at home, not next to the server. The engine prepares
  the PDF and, at the print time, the Mona app running on your PC receives the edition and prints it on its own
  printer. If no desktop is online, it prints when one comes online later that day, or skips the day (a setting).

Scheduled printing is a local action you set up once in the settings; it sends nothing away on your behalf, so it does
not ask for approval each day. The settings page says exactly what will be printed, where and when. *Print a test
page* checks the printer.

**Colour** (on by default): off prints in black and white (`print-color-mode=monochrome`, and `ColorModel=Gray` for
older drivers such as many Epson ones). On Windows, the printer's own setting decides.

### The printing check (0.14)

The top of Settings › Purrview › Printing shows what works and what is missing: the PDF renderer (WeasyPrint and
its version, or why it does not load), the printing software (CUPS) and whether the printing service can be reached,
the printers found with their status (ready, printing, paused), the printer used, the last successful print and the
last error. Every problem is a sentence that says what to do, never a raw error such as `[Errno 2] No such file or
directory: 'lp'`. Buttons: *Refresh printers*, *Check again*, *Repair* (installs the missing Python parts into Mona's
own folder, kept across updates), *Print a test page*, *Generate a test PDF* (no printer needed) and *Print the latest
edition now*. When something needs an administrator (system packages), the exact command for where Mona runs is
shown. A printing problem never stops the edition: it is made, published and readable in the app; the scheduled print
is tried once that day, and the error is kept for the check.

### Printing from Docker

The container uses the server's own printing service through its socket (`/run/cups/cups.sock`, mounted read-only,
`CUPS_SERVER` set): no privileged container, no extra capability, no printing port. On the server:

```bash
sudo apt install cups cups-client      # most network printers are found by themselves
sudo lpadmin -d <printer>              # optional: a default printer (Mona can also use a chosen one without it)
curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install.sh | sudo bash -s -- --docker
```

The last line installs or updates Mona in Docker with this setup and keeps your data (the volume, settings, sign-ins,
paired devices and chats). Then choose the printer in Settings › Purrview › Printing. Without CUPS on the server,
the check says so and the PDF still works.

## Magic Mirror feed

Settings › Purrview › Feed & notifications › *Magic Mirror feed* turns on
`GET /feed/daily-paper.rss?token=…`: the titles, the one-line reason each paper was chosen, authors, venue and the DOI
link of the recent editions — no images and no commentary beyond that one line. The address shows its own token;
*Regenerate feed address* replaces it (the old address stops working). The feed is reachable only where the engine
is reachable: on the engine's computer, or on your tailnet through Tailscale Serve, with the engine's usual host check.

Add it as one more feed of MagicMirror's default `newsfeed` module, next to the feeds you already have
(`config/config.js`; host and token are placeholders):

```js
{
  module: "newsfeed",
  position: "bottom_bar",
  config: {
    feeds: [
      // … your existing feeds stay as they are …
      {
        title: "Purrview",
        url: "https://myserver.tail1234.ts.net/feed/daily-paper.rss?token=PASTE-THE-FEED-TOKEN",
      },
    ],
    showSourceTitle: true,
    showPublishDate: true,
    showDescription: true,
  },
},
```

The Magic Mirror must be on the same tailnet (or on the engine's computer, with `http://127.0.0.1:8765/…`).

## Privacy

* **Stored on the engine only** (the data folder, owner-only): your Purrview settings and interests, your contact
  e-mail, the editions, the extracted texts and presentations (`newspaper/cache/`), downloaded PDFs (deleted with their
  edition after the retention period, 14 days by default, unless starred), your ratings, comments and writing notes.
* **Secrets** (library password and session, feed token) are in the keyring or the engine's encrypted vault — never
  in a plain file, never sent to a device (the settings show only whether they are set).
* **What leaves the engine**: requests to the literature services (arXiv, OpenAlex, Crossref, Unpaywall, Semantic
  Scholar, your journal feeds) with your contact e-mail in the `User-Agent` when you set one; downloads of legal full
  texts; requests through your library's proxy when you turned that on; and, for each chosen paper, the extracted text
  and your interests sent to **the writing model you chose** (none of it when you use a local model). Nothing else.
* "Export setup" (moving to another computer) does not include Purrview's data.

## For developers

The package `agent_hub.newspaper` is Qt-free: `settings`, `profile`, `net` (the one HTTP client: timeouts, retries
with backoff, per-host rate limits, a polite `User-Agent`), `sources`, `rank`, `edition`, `fulltext`, `write`,
`verify`, `render`, `printing`, `feed`, `feedback`, `store` and `job` (the schedule and the pipeline). The engine
connects it in `engine/paper.py` (routes in [API.md](API.md), the 30 s ticker in `engine/background.py`); the native
window uses it directly (`ui/newspaper_view.py`) when no engine runs. Tests run offline on recorded generic responses
(`tests/fixtures/newspaper`).
