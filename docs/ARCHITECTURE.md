# Architecture

![How the server setup fits together](img/server-overview.svg)

```
                 ┌──────────── Agent Hub engine (agent_hub.engine, no Qt) ─────────────┐
                 │ chats, projects, runs (Pi, Claude Code, Codex, APIs, local models),  │
                 │ router / scheduler, approvals, usage, skills, worktrees, calendar,   │
                 │ to-do, e-mail, voice, settings, storage                             │
                 │ HTTP /api/v1 + one WebSocket event stream on 127.0.0.1 (token auth)  │
                 └───────────────▲───────────────────▲──────────────────▲──────────────┘
                                 │                   │                  │
              Standalone app window     SPM Studio docked panel    Browser / iPhone web app
              (Qt shell + web UI)       (same web UI + bridge)     (through Tailscale Serve)
```

## The engine (`agent_hub.engine`)

* **No Qt.** `loop.py` gives the engine one *engine loop* thread — every change of engine state runs on it, like
  the Qt event loop of the native interface — plus `Signal`, `Process` (subprocess with output delivered on the
  loop) and `Worker`. `core.py` is a port of the native engine's run logic (`agent_hub.core`, kept unchanged
  for the native interface): the same scheduling, brainstorming, approval and organizer-tool behaviour.
* **Runs belong to the engine.** A `Run` per open chat; closing a window or a browser never stops it. The run table
  is saved (`engine/runs.json`, including the partial reply); after a restart cut-off runs are *interrupted* with
  a Resume action.
* **Events.** Every change is a numbered event (`events.py`). Clients load a snapshot (`/api/v1/state`), then
  follow the WebSocket from its sequence number; after a disconnection they ask for everything after the last
  number they saw. A new engine start changes the `epoch`, which tells clients to reload.
* **Approvals** have ids. Any paired client answers the card it saw; the engine checks the id, so a card answered
  on the phone disappears everywhere. Outbound actions always ask and are never stored as "Always allow"; mail
  needs the digest of the message shown on the card (one-time ticket, `organizer.mail.Outbox`).
* **Backends** (`backends.py`): Pi RPC with the approval gate, Claude Code / Codex one process per turn, direct
  chat in a worker thread — the same events and limits as the native backends.
* **Skills** (`skills.py`), **worktrees** (`worktrees.py`), **devices** (`devices.py`), **web push** (`push.py`),
  **vault** (`vault.py`), **export / profile** (`portable.py`), **background service** (`service.py`),
  **diagnostics** (`diagnose.py`), reminders / sync / mail checks (`background.py`).
* **One owner per data folder** (`lock.py`): the engine writes `hub.lock` in the format of Qt's `QLockFile`, so
  an engine and a native window never open the same store; a second window connects to the running engine.

## The Daily Paper (`agent_hub.newspaper`, 0.9)

A Qt-free package beside the engine: `sources` → `rank` → `edition` (slots) → `fulltext` → `write` → `verify` →
`render` / `feed` / `printing`, with `profile`, `feedback`, `settings`, `store` and the one HTTP client `net`
(timeouts, retries, per-host rate limits, a polite `User-Agent`). `job.Newspaper` owns the schedule and the pipeline
and talks to its host through a small set of hooks (backends, usage, notifications, events, chats).

* **In the engine** (`engine/paper.py`): the routes of `/api/v1/newspaper/…` and `GET /feed/daily-paper.rss`; the 30 s
  `Ticker` calls `Newspaper.tick()` in its own thread (due edition, catch-up, printing, retention). The pipeline runs
  in a thread too, never on the engine loop; it publishes `newspaper.progress` / `newspaper.ready` events and records
  its tokens in the usage ledger as the account "Daily Paper".
* **In the native window** (`ui/newspaper_view.py`): when no engine runs, the window uses the same package directly
  and keeps the schedule with a timer — like the calendar windows use `agent_hub.organizer`.
* **Storage**: `newspaper/` in the data folder (settings, state, editions with their private PDFs, the per-paper
  cache, feedback, writing notes); secrets in the keyring or the vault. Not part of "Export setup".
* **The cloud** is used in one step only (writing), within the daily budget; ranking and the shortlist stay local.

## Run modes

| Mode | How | Where it listens |
|---|---|---|
| Embedded | started by the app or by SPM Studio (`runner.start_embedded`) | 127.0.0.1, free port |
| Local background service | systemd user service / launchd agent / log-on task (`agent-hub service install`) | 127.0.0.1:8765 |
| Server | `agent-hub serve` (home server, VPS, Docker) | 127.0.0.1:8765, reached through Tailscale Serve |

## Clients

* **Web interface** (`agent_hub/web/src`): one page for every client. Plain ES modules and CSS custom properties
  — no framework, no npm, nothing from a CDN. `tools/build_web.py` generates the icon module from the native icon
  set (`ui/svg_icons.py`), copies `src` to `dist` with the service-worker cache list and version, renders the PNG
  app icons, and refuses external resources and emoji. The wheel ships both; the engine serves `dist` when it
  exists, else `src`. Chosen because it stays small, readable and maintainable without a toolchain, and works
  offline on localhost.
* **Qt shell** (`agent_hub/shell.py`): `HubWebView` (QWebEngineView + QWebChannel bridge `host`: token of the
  local engine, theme tokens, native file picker, active scan context, notifications, dock toggle, connect to a
  server), `HubWebWindow` (standalone; closing it while agents run keeps the engine alive until they finish) and
  `HubWebDock` (for a host main window: docked by default, detach / re-dock, Ctrl+Alt+A).
* **Native interface** (`agent_hub/ui`, `agent_hub/core.py`): unchanged; chosen by Settings › General ›
  Interface. It stays the default until the web interface passes every row of `docs/FEATURES.md`.

## Security

* 127.0.0.1 by default; binding every interface needs a setting plus an acknowledged warning (Docker: inside the
  container only, published on the host's 127.0.0.1). Tailscale Funnel is never used.
* Every API call needs a device token (WebSocket: in its first message, never in a URL). Tokens are 256-bit random,
  stored as SHA-256 hashes; pairing codes are one-time, valid five minutes, rate limited.
* Host check (DNS rebinding) and Origin check: only this engine's addresses and the configured Tailscale names.
* No secrets in logs (the optional access log has method and path only); secrets in the keyring, or the vault on a
  server.

## Storage and privacy

* Code and defaults in the repository. User data in the data folder (`~/.local/share/agent-hub` on Linux,
  `~/Library/Application Support/Agent Hub` on macOS, `%APPDATA%\Agent Hub` on Windows; `AGENT_HUB_DATA`
  overrides): `hub/` (chats, projects, settings, usage, skills, engine state) and `organizer/`. Settings live in
  the data folder too (one folder to back up).
* Secrets: keyring, or `hub/engine/vault.enc` + `vault.key` (owner only) on a server.
* Per-machine identity, generated on first run: `engine/local-token`, `engine/devices.json` (hashes),
  `engine/vapid.pem`, `serve_hosts` / `remote_url` settings. None of it is exported.

## One engine per data folder (0.5)

The standalone app and a host app (SPM Studio) use the same data folder. `engine.runner.open_shared()` connects to an
engine already running for it (background service or the other app); an older idle engine hands the folder over
(`POST /api/v1/engine/handoff`) and its windows reconnect to the newer one; a busy one keeps serving both.
`instance.acquire_shared()` does the same for native windows, which hand the folder over when no agent is working.

## Host contract

`agent_hub.host.CONTRACT = (1, 2)` (see INTEGRATION_CONTRACT.md). SPM Studio checks it before embedding and
falls back to a clear message (and keeps working) when the versions are incompatible.

## Native interface (unchanged since 0.3)

```
                     ┌──────────────────────── views (PySide6) ────────────────────────┐
                     │  HubWindow (standalone)   HubDock (host main window)   Detached │
                     │            └────────────── HubWidget ──────────────┘             │
                     │   sidebar · tabs · ChatPanel(s) · composer · cards · monitor     │
                     └───────────────────────────────┬──────────────────────────────────┘
                                                     │ signals only (no agent state in widgets)
┌──────────────── engine: agent_hub.core.HubCore ────┴───────────────────────────────────┐
│ ChatRun per open chat  ·  scheduler (profiles, capacity, queue)  ·  policy (approvals)  │
│ brainstorm (enforced)  ·  usage ledger  ·  ApprovalServer (127.0.0.1 + token)           │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

* **Storage.** JSON files written atomically in the per-user data folder: `projects.json`, `chats/<id>.json`,
  `settings.json`, `usage.jsonl`. Stable ids; old stores are copied once (`migrate.py`), never modified.
* **Organizer.** `agent_hub.organizer` is Qt-free (calendar, RRULE, .ics, to-do, links, reminders, sync, mail with
  the outbox, administrative e-mails, the assistant's `<hub-tool>` requests); the engine and the native interface
  use the same code.
* **Limits.** `limits.Limits` keeps only provider-reported windows; the usage rings show them or "limit n/a".
