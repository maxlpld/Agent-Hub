# Integration contract (hosts)

* **Contract version** `agent_hub.host.CONTRACT = (1, 1)` (0.3; 1.0 hosts keep working). A host checks `agent_hub.host.compatible((1, 0), (2, 0))`
  and must fall back (e.g. to its own classic assistant) when it is false. Minor versions only add optional
  methods with safe defaults.
* **Pinning.** A host vendors an exact build: `tools/build_dist.py` writes `agent_hub.pin.json` with `version`,
  `commit`, `wheel_sha256` and `tree_sha256` (SHA-256 over every file path and content of `src/agent_hub`).
  SPM-Studio-Private keeps the vendored tree in `addon/agent_hub/` and its build refuses to package when the tree
  hash differs from the pin. Testers never need GitHub access: the package ships inside the host's signed
  extension.
* **Embedding.**

```python
from agent_hub import host
from agent_hub.core import HubCore
from agent_hub.instance import InstanceGuard
from agent_hub.ui.window import HubDock

class MyHost(host.Host):
    name, label = 'myapp', 'My App'
    def colors(self): ...                    # live theme tokens
    def app_folders(self): ...               # always-writable folders
    def base_context(self, workspace, tools): ...

host.set_host(MyHost())
guard = InstanceGuard(host.current().data_dir())
if guard.acquire():
    core = HubCore()
    dock = HubDock(core, main_window)        # docked by default; detach / re-dock keep every state
```

* **Methods** (all optional, defaults in `Host`): `data_dir`, `legacy_data_dirs`, `models_dir`, `colors`,
  `window_icon`, `managed_pi`, `ai_config`, `app_folders`, `workspace`, `base_context`, `agent_allowed_tools`,
  `extra_bin_dirs`, `default_projects`, `judge_port_hook`, `open_setup`, `integrations`, `entitlement_ok`,
  `assistant_state`, `scientific_context`; optional attributes `FOLDERS` (project folder choices) and method
  `classic_histories()` (import of an older assistant).
* **1.1 additions** (all optional): `organizer_dir()` (calendar / to-do / mail data, default
  `<data_dir>/organizer`), `legacy_todo_files()` (older to-do files copied once, read only), `handle_reply(text,
  chat, done)` (the host acts on its own request tags in a reply and may send a follow-up), `extra_instructions(kind)`
  (instructions for chat-only models), `settings_pages()` (extra pages of the settings window), `project_actions(
  project)` (project context-menu entries), `notify(title, text)` (desktop notifications), `display_text(text)`.
* **1.2 additions** (Agent Hub 0.5, all optional): `update_action()` → `{'label', 'open': callable(parent)}`: inside
  the host, Settings › Updates says that Agent Hub comes with the host and shows this action instead of installing
  anything. `settings_pages()` entries may carry a fourth element, the placement: `'host'` (default — one settings
  page named after the host, shown only inside it) or `'agents'` (on the Agents page, e.g. the host's own agent
  setup). Hosts keep the shared data folder (`data_dir` not overridden) so the standalone app and the host use the
  same chats, accounts, settings, skills and one engine; older host-specific locations go in `legacy_data_dirs()`
  (copied once, never moved).
* **1.3 additions** (Agent Hub 0.6, all optional): `settings_pages()` entries may carry a fifth and sixth element,
  an icon name (line icon set, e.g. `'book'`) and a one-sentence intro. Every entry not placed under Agents is its
  own settings page, **named by what it contains** (e.g. "Literature"), with that icon, shown only inside the host;
  a page is never named after the host. `agent_hub_versions()` → `{'bundled', 'host_version', 'active', 'source':
  'bundled' | 'user' | 'standalone', 'note', 'needs': (major, minor), 'restart': callable | None}`: Agent Hub can
  then be updated on its own inside the host. Its Updates page shows both versions, installs a checked release into
  the user's `<data>/versions/<version>/` folder (never into the host's install folder) and offers "Return to the
  bundled version" and "Use the previous version". The host calls `agent_hub/versions.py` (standard library only,
  loaded by path before anything imports `agent_hub`): `activate(bundled_package, needs)` loads the newest copy that
  fits the host contract (bundled, user-installed or the standalone app) and falls back to the bundled one, with a
  one-line note, when that copy fails. `integrations()` is no longer shown in the settings (the host's own page
  shows those connections).
* **1.4 additions** (Agent Hub 0.9.2, all optional, nothing changes for a 1.3 host): `settings.interface_choice(conf)`
  (Qt-free) says which window the host shows — `(True, address)` for the user's server when "My server" is chosen,
  `(True, '')` for the web interface of the engine on this computer, `(False, '')` for the native interface — so the
  host's panel opens what the Agent Hub app opens. `HubWebDock.open_page(page, detach=False)` shows one page of the
  web interface (`calendar`, `todo`, `notes`, `mail`, `paper`, `settings`, `chat`): a host's own menu entries for the
  calendar, to-do list or notes open the same pages as the phone, from the same engine. A server pairing is kept in
  the keyring (`shell.server_token(url)`), so the app and the host's panel connect with one pairing.
* **1.5 additions** (Mona 0.16, optional, nothing changes for a 1.3 or 1.4 host): `code_folders()` returns
  `[{'name', 'path', 'hint'}]`, the host's folders shown on the Code page under the host's label, one click to open
  (SPM Studio: its scripts, personalisation, guides, documents, data and settings). The default names the folders of
  `app_folders()`. `set_host` writes them to `<data>/engine/host-folders.json`, so an engine running in another
  process shows them too.
* **1.6 additions** (Mona 0.17, optional, nothing changes for a 1.0–1.5 host): a `code_folders()` entry may add
  `'guide'`, the file an agent must read before it changes anything in that folder or below it (SPM Studio: the
  `README.md` of its scripts and of each personalisation folder). A Code page chat is told to read the nearest guide
  first (`host.folder_guide`; a folder's own `AGENTS.md` counts too). When the engine runs without the host in its
  process (the app, the background service), chats with tools get the host's folders and guides in their context
  (`host.host_folders_text`), so asking Mona to build something for the host works without set-up. Mona's web view
  imports `PySide6.QtQuick` first: with PySide6 6.12 a host whose application has a Python event filter otherwise
  crashed when the view got the focus.
* **1.7 additions — linked applications** (Mona 0.18, nothing changes for a 1.0–1.6 host). An application can now
  work *with* Mona instead of running Mona inside itself: both programs stay separate (each works alone) and meet
  at the engine the user has (the Mona app's own engine, the background service, or the user's server).
  * `agent-hub link [--register FILE|-]` prints `{mode: 'local'|'server', url, token, running, data_root,
    server_file, token_file, version, contract}` and registers the application: through the API when the engine
    runs, else (local Mona) straight into its data folder. An application never imports Mona.
  * `PUT /api/v1/apps/{app}` registers `{name, version, instructions, tags: ['spm-app'], folders: [{key, name,
    category, hint, guide, mode: 'direct'|'sync', path, direction: 'both'|'push'}]}`. A *direct* folder is the
    application's own folder (the engine runs on the same computer). A *synced* folder lives in
    `<data>/apps/{app}/folders/{key}/` and the application syncs it both ways:
    `GET /api/v1/apps/{app}/sync/{key}` (manifest: path → sha256 with CRLF counted as LF, size, mtime),
    `GET|PUT|DELETE /api/v1/apps/{app}/sync/{key}/file?path=` (raw bytes). The Code page lists every folder by
    application and category, the agents read each folder's guide first, and a script patched from the phone
    reaches the application at its next sync, also when it was closed.
  * While open, the application reports what the user is doing (`PUT /api/v1/apps/{app}/live {state}`, at least
    every 45 s; `DELETE …/live` when it closes) and waits for requests (`GET …/requests?wait=25`, long poll). A
    reply of an agent that holds one of the application's tags arrives as `{id, kind: 'reply', chat, text}`; a page
    that asks something (`POST /api/v1/apps/{app}/ask {request}`) as `{id, kind: 'action', request}`. The
    application answers `POST …/requests/{id} {message, summary}`: `message` (data for the agent, or null) is sent
    back to the agent like the results of a host's `handle_reply`, `summary` is shown in the chat.
  * The agents' context lists the linked applications, their folders and guides, their instructions (while open)
    and what they show now.
  * Mona's **LaTeX and Presentations** pages (moved from SPM Studio) have their own API (`/api/v1/docs/…`, see
    API.md) and the `<mona-doc>` requests (SPM Studio's `<spm-doc>` still work). An application sends figures into
    a document with `POST /api/v1/docs/latex/figure` or `POST /api/v1/docs/slides/media`, and copies its older
    projects in with `POST /api/v1/docs/import/{latex|slides}?name=` (a zip).
* **Send rule.** A host can never release e-mail or other outbound actions: `organizer.mail.Outbox.execute` needs a
  ticket from the user's click on the mail card, and `policy.outbound()` makes every other outbound action ask.
