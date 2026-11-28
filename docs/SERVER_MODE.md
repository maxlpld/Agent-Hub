# Future: server mode, iPhone / web access (design only — not implemented)

E-mail is implemented since 0.3 (see EMAIL_CALENDAR_OAUTH.md); the server and phone parts below are still a design.

Nothing in 0.2 listens on the network: the only socket is the approval channel on 127.0.0.1 with a one-time
token, plus a user-only local socket for the single-owner guard.

## Server mode

* `agent-hub serve` would run `HubCore` headless on a workstation or Linux server (same store, same backends).
* API: HTTPS + server-sent events — chats (list, read, send, stop), events (text deltas, state, approvals,
  usage), approvals (allow / always / deny), projects, providers (read-only status), jobs.
* Authentication: per-device keys created on the desktop (QR code), revocable; every request authenticated;
  approval answers require an authenticated device; no unauthenticated endpoint, no raw shell endpoint.
* Network: bind to the Tailscale interface only (or localhost behind a reverse proxy); never a public address.

## iPhone / web

* A responsive web client (PWA) served by the server: chat list, conversation, approvals with the same cards,
  progress, generated files (download), notifications (web push) when a job finishes or needs approval.
* Models keep running on your own computers; the phone is only a client.

## E-mail assistance

* Connector interface (read, draft, send) with permissions per action. Drafting first; sending, forwarding and
  deleting always ask; scheduled automations must be explicitly authorised, scoped, logged and stoppable.
* E-mails are untrusted content: they never change permissions or trigger tools by themselves.
