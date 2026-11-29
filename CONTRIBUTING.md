# Contributing

Thank you for helping. Small, focused pull requests are easiest to review.

## Setting up

```bash
git clone https://github.com/maxlpld/Agent-Hub && cd Agent-Hub
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test,server]" numpy && python -m playwright install chromium
python tools/build_web.py
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

## Rules

* **Tests stay honest.** Never make a test pass by deleting it, skipping it, loosening an assertion or marking it
  flaky; fix the cause. A test changes only when the test itself is wrong, with the reason in the commit message.
* **No feature is removed** without an issue that agrees on it. Moving code is fine.
* **No personal data** in code, tests, docs or screenshots: no home paths, e-mail addresses, IP addresses, tokens,
  tailnet names. Use `example.org`, `myserver.tail1234.ts.net` and generic sample data. `python
  tools/privacy_scan.py` must report nothing.
* **Approvals stay in the engine.** Anything that sends something away on the user's behalf must ask through the
  engine's approval path, also with full access.
* **The web interface loads nothing from another host** at runtime, and uses the line icons of
  `agent_hub/ui/svg_icons.py` (24 px, stroke 1.75, round caps) — no emoji or font symbols. `python
  tools/build_web.py` checks both.
* **The engine (`agent_hub/engine`) imports no Qt.**
* Keep `docs/API.md` (every route) and `docs/FEATURES.md` up to date; `docs/SERVER_MODE.md` is generated from the
  in-app guide (`python tools/build_docs.py`).

## Commit messages

Say what changed and why, in plain language.
