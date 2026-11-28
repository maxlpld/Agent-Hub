# Architecture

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
└───────┬───────────────┬────────────────┬──────────────────┬─────────────────────────────┘
        │               │                │                  │
   Pi RPC + gate   Claude Code CLI   Codex CLI         Direct: Ollama (stream+stats),
   (pi -e gate)    (MCP approve)     (sandbox)         OpenAI-compatible, Anthropic, Gemini
        │
┌───────┴──────────── agent_hub.host.Host (contract 1.0) ─────────────────────────────────┐
│ data dir · legacy stores · theme tokens · managed Pi · AI config · app folders ·         │
│ workspaces · base context · allowed tools · default projects · setup wizard ·            │
│ integrations (Consensus, Zotero…) · entitlement · state for decorations · context attach │
└──────────────────────────────────────────────────────────────────────────────────────────┘
   standalone: Host()                     SPM Studio: SPMHost (SPM-Studio-Private add-on)
```

* **One engine, many views.** `HubCore` owns every running agent. Widgets only display a `ChatRun`; detaching,
  re-docking or closing a panel re-parents or hides widgets and never touches a process.
* **Host contract.** The engine imports no host. A host subclasses `Host` and calls `set_host()` before creating
  `HubCore`. SPM-specific context is injected only through the host, so standalone chats get none of it.
* **Storage.** JSON files written atomically (temp file + rename + fsync) in the per-user data folder:
  `hub/projects.json`, `hub/chats/<id>.json`, `hub/settings.json`, `hub/usage.jsonl`, `ai.json` (no secrets).
  Stable ids; old stores are copied once (`migrate.py`), never modified.
* **Single owner.** `InstanceGuard` (lock file + user-only local socket): one process owns the store; a second
  one asks it to come to the front instead of opening the store. This prevents duplicate jobs and conflicting
  writes between the standalone app and the embedded panel.
* **Approvals.** One policy (`policy.py`) for all agents; brainstorming adds a hard deny layer
  (`brainstorm.tool_decision`) checked before the policy.
* **Secrets.** API keys in the OS keyring (`CredentialStore`); never in files, logs, exports or prompts. Mail,
  CalDAV and OAuth credentials likewise (`organizer.secrets`).
* **Organizer (0.3).** `agent_hub.organizer` is Qt-free: `calendar` (events, RRULE, overrides, time zones, free
  time, .ics), `todo` (lists, tags, priority, deadlines, recurrence, subtasks, quick add), `links` (task ↔ event by
  stable ids), `reminders`, `sync` (subscriptions, CalDAV, Google, Graph), `mail` (accounts, IMAP / SMTP / Graph,
  **outbox with one-time tickets**), `admin` (administrative e-mails, PDF filling), `tools` (the assistant's
  `<hub-tool>` requests and who decides). One `Organizer` per data folder and process (`organizer.shared()`), so
  the calendar window, the to-do window, the tools and the notifier share data and change notifications. It
  imports no AI backend: the calendar and the to-do list work without any assistant.
* **Send rule.** Outgoing mail exists only as outbox items; `Outbox.execute` needs a ticket that only
  `Outbox.approve(item, digest_shown)` creates (user click on the mail card; digest of recipients, subject, text,
  attachments). `policy.outbound()` makes every other outbound action ask, before full access and "Always allow".
* **Limits.** `limits.Limits` keeps only provider-reported windows (Claude Code `rate_limit_event`, Codex
  `rate_limits`, API rate-limit headers); the usage rings show them or "limit n/a".
