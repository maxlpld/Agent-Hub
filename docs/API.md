# Agent Hub engine API (v1)

Base: the engine's address (`http://127.0.0.1:<port>` locally, `https://<server>.<tailnet>.ts.net` through
Tailscale Serve). JSON in and out unless stated. Every route needs `Authorization: Bearer <device token>`
except `GET /api/v1/hello` and `POST /api/v1/pair`. Routes marked *(engine computer)* accept only the engine
computer's own device token. Errors: `{"error": "…"}` with 400 (bad input), 401 (no / wrong token), 403
(refused — e.g. a changed message, a red CI, another device), 404, 409 (state conflict — e.g. a card already
answered), 421 (unknown host name), 504.

`tests/test_engine_api.py` checks that every route of the engine is listed here.

## Pairing and devices

| Method | Path | |
|---|---|---|
| GET | `/api/v1/hello` | name, version, API version, host contract, epoch, push availability (no token) |
| POST | `/api/v1/pair` | `{code, name}` → `{token, device}`; one-time code, rate limited (no token) |
| GET | `/api/v1/me` | this device |
| GET | `/api/v1/devices` | paired devices (name, kind, created, last seen — never the token) |
| POST | `/api/v1/devices/pairing` | *(engine computer)* `{name?, base?}` → `{code, seconds, link, qr}` (QR as SVG) |
| PATCH | `/api/v1/devices/{id}` | *(engine computer)* rename |
| DELETE | `/api/v1/devices/{id}` | *(engine computer)* revoke (open streams of that device close) |

## Files and project files

`{id}` of a project may be `general` (chats without a project).

| Method | Path | |
|---|---|---|
| POST | `/api/v1/files` | `?name=`; body: the file (any type, 50 MB at most) → `{id, name, size, kind, label, summary, error?, path, pages?, fields?, sheets?}` |
| POST | `/api/v1/files/from-path` | `{path}` of a file on the engine computer → the same (a copy; key and password files are refused, 403) |
| GET | `/api/v1/files/search?q=&where=&limit=` | files whose name matches, newest first (hidden and program folders skipped) |
| GET | `/api/v1/files/{id}` | description of an uploaded file |
| GET | `/api/v1/files/{id}/content` | the file itself |
| GET | `/api/v1/projects/{id}/library` | `{folder, files, archived, me, values, placeholders, missing, watches}` |
| GET | `/api/v1/projects/{id}/library/file?path=` | one project file |
| PUT | `/api/v1/projects/{id}/library/file` | `{path, content}` — a text file (instructions.md, playbooks/*.md); the old version is archived |
| DELETE | `/api/v1/projects/{id}/library/file?path=` | moves the file to the project's trash |
| POST | `/api/v1/projects/{id}/library/upload` | `?name=&section=&replace=`; body: a file kept in the project (default section: templates; .md → playbooks); a file of the same name is archived and replaced; `me.private.json` / `profile.private.json` are merged into the private values instead (the file is not kept) |
| POST | `/api/v1/projects/{id}/library/keep` | `{file_id \| path, section?}` — keep an uploaded or local file in the project |
| PUT | `/api/v1/projects/{id}/library/values` | `{scope: me\|project, values, replace?}` — private values (never exported) |
| GET | `/api/v1/watches` | `?chat=`; open "wait for this e-mail" watches |
| DELETE | `/api/v1/watches/{id}` | stop waiting |

## Live state

| Method | Path | |
|---|---|---|
| GET | `/api/v1/state` | `{epoch, seq, overall, runs: {chat: snapshot}, queue, interrupted, version, mode}` |
| GET | `/api/v1/events?since=&epoch=&wait=` | long-poll fallback: events after `since` (`resync` true when some were lost) |
| GET (WebSocket) | `/api/v1/stream` | first message `{"type":"auth","token":…,"since":n,"epoch":e}`; then `hello` and every event |

Events: `{seq, epoch, type, time, chat?, …}` — `run.state`, `run.delta` (text), `run.info`, `run.model`,
`run.activity`, `run.finished`, `run.final_prompt`, `chat.message`, `chats.changed`, `approval.asked` (card),
`approval.answered` (id, choice, device), `route.asked` / `route.answered`, `budget.asked` / `budget.answered`,
`tool.approval` / `tool.answered`, `tool.card`, `move.suggested`, `skill.approval` / `skill.answered`,
`skills.changed`, `worktree.changed`, `worktree.review`, `organizer.changed`, `outbox.sent`, `admin.found`,
`settings.changed`, `backends.changed`, `usage.changed`, `limits.changed`, `local.stats`, `devices.changed`,
`notify` (kind, title, text), `overall`, `library.changed` (project).

## Projects and chats

| Method | Path | |
|---|---|---|
| GET | `/api/v1/projects` | projects |
| POST | `/api/v1/projects` | `{name, instructions?, folder?}` |
| PATCH | `/api/v1/projects/{id}` | name, instructions, folder, colour, icon, pinned, archived, order |
| DELETE | `/api/v1/projects/{id}` | `?delete_chats` |
| POST | `/api/v1/projects/import` | body: an exported project (.zip) → `{project, files, missing}` (a new project; private values are never in the file) |
| GET | `/api/v1/projects/{id}/export` | the shared part of the project as .zip: instructions, playbooks, templates, `profile.schema.json` (value names only) |
| GET | `/api/v1/chats` | `?project=&q=&archived=1|all` |
| POST | `/api/v1/chats` | `{project?, backend?, title?, mode?: "brainstorm"}` |
| GET | `/api/v1/chats/{id}` | the chat with its messages and the run snapshot |
| PATCH | `/api/v1/chats/{id}` | title, project, pinned, archived, backend, mode, budget |
| DELETE | `/api/v1/chats/{id}` | (stop it first) |
| POST | `/api/v1/chats/{id}/send` | `{text, backend?, attachments?: [{id} \| {path} \| {name, text}]}` — files are read into the prompt (any type); file paths written in `text` are attached too (setting `attach_paths`). The user message keeps `display` (what was typed) and `files` (for the cards) |
| POST | `/api/v1/chats/{id}/stop` · `/regenerate` · `/resume` · `/edit-last` · `/final-prompt` | |
| POST | `/api/v1/chats/{id}/execute` | `{prompt, backend?}` → the new linked chat (brainstorming → execution) |
| POST | `/api/v1/chats/{id}/approval` | `{card, choice: allow|always|deny}` (outbound: "always" counts as allow once) |
| POST | `/api/v1/chats/{id}/route` | `{card, choice: alternative|queue|anyway}` |
| POST | `/api/v1/chats/{id}/budget` | `{card, choice: continue|stop}` |
| POST | `/api/v1/chats/{id}/tool` | `{card, allow}` (a change to the user's own event / to-do) |
| POST | `/api/v1/chats/{id}/move` | `{project}` |
| GET | `/api/v1/chats/{id}/worktree` | the chat's worktree (repo, path, branch, base, state, last CI) |
| POST | `/api/v1/chats/{id}/worktree/{action}` | `review` (commit, merge base, CI → card) · `merge` (green only) · `pr` · `keep` · `discard` · `venv` |
| GET | `/api/v1/worktrees` | every chat worktree |

## Models, usage, settings

| Method | Path | |
|---|---|---|
| GET | `/api/v1/backends` | models and agents found on the engine computer |
| POST | `/api/v1/backends/refresh` | detect again |
| GET | `/api/v1/usage` | observed usage, provider-reported limits (`null` = nothing reported yet, with `reasons`), one ring per cloud account (`rings`; Pi has none) |
| GET | `/api/v1/settings/layout` | settings pages (one-sentence intros) and every option's label and help, for the search; `?pages=<json>` adds the host app's own pages (`[{title, icon, intro, place}]`, named by what they contain) |
| GET | `/api/v1/accounts` | sign-in states of Claude Code, Codex and Pi (names and states only, never a secret) and one plain line each |
| POST | `/api/v1/accounts/refresh` | look again for agents, sign-ins and local models, and refresh the usage rings |
| GET | `/api/v1/updates/check` | the latest Agent Hub release: version, newer, changelog, wheel and checksum file |
| POST | `/api/v1/engine/handoff` | this computer only: a newer Agent Hub asks for the data folder; accepted only when no agent is working (the windows reconnect to the newer engine) |
| POST | `/api/v1/updates/install` | this computer only: download the wheel, verify its SHA-256, install it (pipx / pip); `{hosted: true, needs: [1, 3]}` inside a host: also check the release pin (wheel and package tree hash) and unpack it into the user versions folder |
| GET | `/api/v1/badges` | sidebar badges: `calendar` (events left today), `todo` (due today or overdue), `mail` (unread + drafts waiting) |
| POST | `/api/v1/usage/refresh` | refresh one ring now: `{group}` (`anthropic`: one tiny Claude Code request; `openai`: re-reads Codex's logs) |
| GET | `/api/v1/settings` | every setting (no secrets) |
| PUT | `/api/v1/settings` | change settings (keys with key / token / secret / password are refused) |
| GET | `/api/v1/providers` | provider catalogue and direct connections (`has_key`, never the key) |
| POST | `/api/v1/providers` | `{provider, model, label?, base?, api_key?}` (the key goes to the keyring / vault) |
| DELETE | `/api/v1/providers/{id}` | |

## Skills and tool servers

| Method | Path | |
|---|---|---|
| GET | `/api/v1/skills` | installed skills, waiting approval cards, agent skill folders, MCP servers |
| POST | `/api/v1/skills/prepare` | `{input}` (anything pasted into "Add a skill": GitHub URL, `owner/repo`, `npx skills add …` / `/plugin marketplace add …` — read, never run — or a SKILL.md text), `{source}` (folder, .zip / .skill path, GitHub or git URL), `{files: [{path, data}]}` (a folder, base64) or a .zip body → preview card (files, scripts, pinned commit or content hash, agents, checklist of skills) |
| POST | `/api/v1/skills/approve` | `{id, hash}` — installs exactly the content that was shown |
| POST | `/api/v1/skills/reject` | `{id}` |
| PATCH | `/api/v1/skills/{name}` | `{enabled}` |
| DELETE | `/api/v1/skills/{name}` | uninstall |
| POST | `/api/v1/skills/{name}/update` | fetch again; a change returns a new approval card |

## Calendar, to-do, e-mail

| Method | Path | |
|---|---|---|
| GET | `/api/v1/calendar/calendars` | |
| POST | `/api/v1/calendar/calendars` | `{name, color?}` |
| PATCH | `/api/v1/calendar/calendars/{id}` | name, colour, visible, order |
| POST | `/api/v1/calendar/subscriptions` | `{url, name?}` (read-only iCal / webcal) |
| GET | `/api/v1/calendar/events` | `?start=&end=` → occurrences, each with `link` (the detected meeting link or null) |
| POST | `/api/v1/calendar/events` | event fields (title, start, end, all_day, calendar, rrule, reminders, location, description, `kind: event|meeting|task|ooo|focus`, `conference`, `meeting_reminder`); `kind: task` creates a linked to-do |
| PATCH | `/api/v1/calendar/events/{id}` | fields + `instance`, `scope: this|following|all` |
| DELETE | `/api/v1/calendar/events/{id}` | `?instance=&scope=this|following|all` → `{deleted, undo}` |
| POST | `/api/v1/calendar/restore` | `{undo}` from a DELETE: puts the event (and its to-do) back |
| POST | `/api/v1/calendar/link` | `{conference, location, description}` → `{link}`: the meeting link the editor shows |
| GET | `/api/v1/calendar/search` | `?q=` |
| GET | `/api/v1/calendar/ics` | export (`text/calendar`), `?calendar=` |
| POST | `/api/v1/calendar/ics` | import (`text/calendar` body), `?name=` |
| GET | `/api/v1/todo/lists` | lists, counts, tags |
| POST | `/api/v1/todo/lists` | `{name, color?, icon?}` |
| GET | `/api/v1/todo/tasks` | `?view=today|upcoming|overdue|completed|open|list:<id>&q=&tag=&sort=` |
| POST | `/api/v1/todo/tasks` | task fields |
| POST | `/api/v1/todo/quick` | `{text, list?}` natural-language quick add |
| PATCH | `/api/v1/todo/tasks/{id}` | fields, or `{done}`, or `{subtask, subtask_done}` |
| DELETE | `/api/v1/todo/tasks/{id}` | |
| GET | `/api/v1/mail/accounts` | (no passwords) |
| GET | `/api/v1/mail/messages` | `?account=&folder=&q=&cached=0|1` |
| GET | `/api/v1/outbox` | waiting items with their digest |
| POST | `/api/v1/outbox/{id}/send` | `{digest}` of the message shown on the card — the only way anything is sent |
| PATCH | `/api/v1/outbox/{id}` | edit (the digest changes: review again) |
| DELETE | `/api/v1/outbox/{id}` | discard |
| GET | `/api/v1/reminders/summary` | missed / upcoming / overdue counts at start |

## Notifications and voice

| Method | Path | |
|---|---|---|
| GET | `/api/v1/push/key` | the engine's VAPID public key |
| POST | `/api/v1/push/subscribe` | `{subscription, kinds?}` for this device |
| DELETE | `/api/v1/push/subscribe` | this device |
| POST | `/api/v1/push/test` | |
| GET | `/api/v1/voice/status` | offline engine and model present, language, cloud consent |
| POST | `/api/v1/voice/transcribe` | body: 16-bit mono PCM (`?rate=16000`) or WAV → `{text}` |

## Moving a setup, profiles, diagnostics, service

| Method | Path | |
|---|---|---|
| GET | `/api/v1/export` | .zip of chats, projects, settings, skills, calendar, to-do — no secrets, no machine identity |
| POST | `/api/v1/import` | *(engine computer)* the .zip; existing chats / projects are kept |
| GET | `/api/v1/profile` | shareable profile (routing, skill list, project templates), personal values stripped |
| POST | `/api/v1/profile` | apply a profile |
| GET | `/api/v1/diagnose` | checks: engine, local-only, Tailscale, Serve, Funnel off, names, agents, push |
| GET | `/api/v1/service` | background service installed? |
| POST | `/api/v1/service` | *(engine computer)* `{enable}` |
