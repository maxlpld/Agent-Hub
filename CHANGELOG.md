# Changelog

## 0.2.0 (update) — icons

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
