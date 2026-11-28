# Changelog

## 0.3.1 — robustness

- Delayed actions (banner hiding, stopping an agent, calendar scrolling, the event popup after a search) are tied
  to their window, so closing a window just before never raises an error.

## 0.3.0 — calendar, to-do, e-mail; the send rule; usage rings; new sidebar

- **Calendar** in the style of a web calendar: day, week, month and schedule views, mini month, several calendars
  with colours and show / hide, create by click or drag, move and resize by drag, recurring events (daily,
  weekly, monthly, yearly, custom RRULE, exceptions, "this / following / all events"), time zones, several
  notifications per event, keyboard shortcuts (d w m a t j k c /). Import / export .ics, read-only iCal / webcal
  subscriptions with a refresh interval, optional two-way sync with Google Calendar, Microsoft 365 / Outlook and
  iCloud / CalDAV (credentials in the system keyring). Desktop notifications, and a "missed / upcoming" summary
  on start.
- **To-do**: lists with colour and icon, tags, priority, deadline with optional time, start date, repeat,
  subtasks, notes, links to files, chats, e-mails and events; Today, Upcoming, Overdue, Completed; search, sort,
  filter, drag and drop; natural-language quick add ("call Bob friday 10am #admin !high"). A task with a
  deadline appears in the calendar, linked both ways by stable ids. A host's older to-do file is copied once
  (never modified).
- **E-mail**: IMAP / SMTP for any mailbox (presets, app passwords) and optional OAuth with your own client id
  (Gmail; Microsoft 365 / Outlook through Graph). The assistant reads, searches, summarises and drafts.
  Administrative e-mails (forms, home-office days, timesheets) become a to-do with the deadline and a form card
  that asks only for the missing values, fills the PDF and drafts the reply, shown side by side.
- **The send rule, in the engine**: sending, replying, forwarding or moving e-mail only creates an outbox item;
  it leaves when the user presses Send on the card that shows the full message (a one-time ticket bound to the
  exact content). Any other action that would send something away — a push, a pull request, an upload, a web
  form post, a mail command, an MCP tool that sends or publishes — asks every time, **also with full access**,
  and can no longer be stored as "Always allow". Full access now keeps the approval path open (Pi gate always
  loaded; Claude Code uses the permission tool instead of bypassing permissions; Codex runs without sandbox
  network).
- **Assistant tools** for calendar, to-do and e-mail, usable by every backend (`<hub-tool>` blocks): list,
  search, create, update, delete, free time, plan time ("plan 3 hours for the report this week"), reminders on
  its own initiative (dismissible cards), preparation / follow-up to-dos for events (never duplicated), plan the
  day. Changes to the user's own events and to-dos ask first unless full access is on.
- **Usage rings**: one per connected cloud account, in the provider's colour (also used in the model picker and
  under each reply), always visible; the share of the current limit window and the time to reset as **reported**
  by the provider (Claude Code rate-limit events, Codex session log, API rate-limit headers); otherwise "limit
  n/a". A click shows the 5-hour and weekly windows, reset times and the tokens / cost observed in Agent Hub.
- **Sidebar**: "Projects" header with a + button, folder icons in per-project colours, regular weight, muted
  counts, fold / unfold, elided names with the full name as tooltip, hover and selection highlights, a project
  menu (rename, colour, archive, delete with confirmation), "Recent chats" with relative times.
- **Full access button**: icon only, an octopus (its tentacles reach anything), accent colour when on.
- Host contract 1.1 (optional additions: organizer folder, older to-do files, reply follow-ups, extra
  instructions, settings pages, project actions, notifications, display filter). Hosts for 1.0 keep working.

## 0.2.1 — icons

- Every icon is now the SPM Studio line-icon set (24 px SVG, 1.75 stroke, round caps), coloured from the theme;
  new icons (brainstorm, dock, full access, layouts, archive, help, regenerate, final prompt, usage, warning) are
  drawn in the same style. No emoji or font symbols anywhere in the interface (enforced by a test). Status
  badges are vector shapes.

## 0.2.0 — first independent release (private)

Extracted from SPM Studio's private Agent Hub (beta.7) into its own package; one engine for every view.

- Independent package (`agent_hub`) with a host contract (`agent_hub.host`, contract 1.0): runs without SPM
  Studio; SPM-specific context, folders, Pi set-up, theme and integrations come from a host adapter.
- Views: standalone window, **dockable panel** for a host main window, **detached window**; detach / re-dock
  re-parents the same widget (no restart, no lost stream, approval, draft, attachment or scroll position).
- Shared store in a per-user folder; safe one-time copy of the SPM beta.7 store (original untouched); one owner
  process at a time (lock + local socket; a second start brings the owner to the front).
- New: brainstorming mode (engine-enforced, economical routing, budget, running specification, final prompt,
  Start execution with linked chats); voice input (click / push-to-talk, en/fr/de offline, optional cloud with
  consent); routing profiles (Eco, Balanced, Performance, Local only, Manual); direct connections (API keys in the
  keyring, local servers, multiple accounts, model discovery); usage ledger (reported vs estimated, quotas never
  invented); local monitoring strip; per-reply model, route, duration, tokens, cost; pin / archive / export;
  regenerate / edit / copy; drag-and-drop attachments; narrow mode; light & dark themes, SPM theme tokens;
  onboarding with four paths; settings in 15 categories.
- Kept from beta.7: projects and sorting, parallel chats, layouts, account capacity and queue, approvals (Claude
  Code MCP tool, Pi gate, Codex sandbox), access policy and "Always allow", GitHub through `gh`, every shortcut.
