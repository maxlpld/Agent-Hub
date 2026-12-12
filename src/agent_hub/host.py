"""The host contract: everything Agent Hub may ask of the application it runs in (Qt-free).

The engine and the GUI never import a host application. A host (SPM Studio, another
program) subclasses :class:`Host`, overrides what it offers and calls :func:`set_host` before creating the
hub. The standalone app uses :class:`Host` itself.

Contract version: bump the major number of ``CONTRACT`` for any incompatible change; a host declares the
range it supports with :func:`compatible`.
"""
from __future__ import annotations

from pathlib import Path

CONTRACT = (1, 7)
# 1.1 (Agent Hub 0.3): optional organizer_dir, legacy_todo_files, handle_reply, extra_instructions,
#     settings_pages, project_actions, notify; all with safe defaults below.
# 1.2 (Agent Hub 0.5): optional update_action, shared_data_dirs; settings_pages entries may carry a placement
#     ('host' or 'agents') as a fourth element.
# 1.3 (Agent Hub 0.6): settings_pages entries may carry an icon and an intro (fifth and sixth elements); each host
#     page is its own page named by its content. Optional agent_hub_versions(): which Agent Hub copy the host
#     loaded (bundled, user-installed or standalone), so Agent Hub can be updated on its own inside the host.
# 1.5 (Agent Hub 0.16): optional code_folders(): the host's folders (scripts, personalisation, documents …) listed
#     on the Code page, one click to open; default: app_folders() named after their folder.
# 1.6 (Agent Hub 0.17): code_folders() entries may carry 'guide': a file (e.g. the folder's README.md) that every
#     agent working in that folder reads first; Mona tells it so, also when it runs in its own app or service.

GENERAL_PROJECTS = [
    {'id': 'everyday', 'name': 'Everyday & admin', 'folder': 'general',
     'keywords': ['email', 'e-mail', 'mail', 'reply to', 'letter', 'form', 'invoice', 'appointment', 'bank',
                  'insurance', 'tax', 'administrative', 'translate', 'courrier', 'répondre', 'lettre',
                  'facture', 'impôt', 'administratif', 'rendez-vous', 'traduire', 'assurance'],
     'instructions': 'Everyday tasks: e-mails, letters, forms, administrative questions, translations. Write '
                     'drafts the user can copy; never send anything on the user\'s behalf without asking.'},
    {'id': 'research', 'name': 'Research & literature', 'folder': 'general',
     'keywords': ['paper', 'literature', 'citation', 'reference', 'bibtex', 'study', 'review article', 'doi',
                  'zotero', 'consensus', 'publication', 'bibliographie'],
     'instructions': 'Scientific research and literature. Cite only sources you actually retrieved; separate '
                     'verified facts from interpretation.'},
    {'id': 'programming', 'name': 'Programming', 'folder': 'general',
     'keywords': ['python', 'javascript', 'rust', 'compile', 'refactor', 'unit test', 'stack trace',
                  'exception', 'repository', 'docker', 'bash script'],
     'instructions': 'Software projects. Keep changes minimal and tested.'},
]


class Host:
    """Standalone defaults. Every method is safe to call and never raises."""
    name = 'standalone'
    label = 'Agent Hub'

    # ---- storage
    def data_dir(self) -> Path:
        from .paths import hub_dir
        return hub_dir()

    def legacy_data_dirs(self) -> list[Path]:
        """Older stores to copy once into the shared store (never modified)."""
        return []

    def models_dir(self) -> Path | None:
        return None

    # ---- appearance (semantic tokens; see ui/theme.py)
    def colors(self) -> dict:
        return {}

    def window_icon(self):
        return None

    # ---- agents
    def managed_pi(self) -> dict | None:
        """``{'executable', 'env', 'router': {...}, 'label'}`` for a Pi set up by the host, else None."""
        return None

    def ai_config(self) -> dict:
        """Connections and Judge settings (``connections``, ``provider``, ``model``, ``judge`` …)."""
        from .settings_store import load_ai
        return load_ai()

    def app_folders(self) -> list[Path]:
        """Folders the agent may always change (the host's own customization folders)."""
        return []

    def code_folders(self) -> list[dict]:
        """1.5: ``[{'name', 'path', 'hint'}]`` shown on the Code page under the host's name, to open in one click
        (its scripts, personalisation, documents …). Default: :meth:`app_folders`, named after each folder.
        1.6: an entry may add ``'guide'``: the file an agent must read before changing anything in that folder."""
        out = []
        for p in self.app_folders():
            p = Path(p)
            out.append({'name': p.name.replace('_', ' ').replace('-', ' ').strip().capitalize() or str(p),
                        'path': str(p), 'hint': ''})
        return out

    def workspace(self, folder_key: str) -> Path | None:
        """Working folder for a project folder key, or None for the hub's own folder."""
        return None

    def base_context(self, workspace: Path, tools: bool) -> str:
        """Host instructions put before the hub's (e.g. SPM Studio folders, guides, literature tools)."""
        return ''

    def agent_allowed_tools(self) -> list[str]:
        """Extra tools pre-allowed for Claude Code (e.g. literature MCP tools)."""
        return []

    def extra_bin_dirs(self) -> list[Path]:
        return []

    def default_projects(self) -> list[dict]:
        return [dict(p) for p in GENERAL_PROJECTS]

    def judge_port_hook(self):
        """Called before starting the managed Pi (e.g. start a Judge proxy)."""
        return None

    # ---- host UI
    def open_setup(self, parent=None) -> bool:
        """Open the host's own AI setup wizard; False when the host has none."""
        return False

    def integrations(self) -> list[dict]:
        """Connections shown under Settings › Connections: ``{'id','label','status','open': callable}``."""
        return []

    def entitlement_ok(self) -> bool:
        return True

    def assistant_state(self, state: str):
        """The hub's overall state (idle, working, listening, success, error) for host decorations."""
        return None

    def scientific_context(self) -> str:
        """Optional context the user can attach (e.g. the active scan's metadata)."""
        return ''

    # ---- 1.1: organizer (calendar, to-do, e-mail) and host follow-ups
    def organizer_dir(self) -> Path | None:
        """Folder of the calendar, to-do and mail data (default: ``<data_dir>/organizer``)."""
        return None

    def legacy_todo_files(self) -> list[Path]:
        """Older to-do files to copy once into the to-do store (only read, never modified)."""
        return []

    def extra_instructions(self, kind: str) -> str:
        """More instructions for chat-only models (``kind`` = 'direct'): e.g. the host's own request tags."""
        return ''

    def handle_reply(self, text: str, chat: dict, done) -> bool:
        """The host may act on a finished reply (its own request tags). Return True when it does, then call
        ``done(message_or_None, summary)`` once: a message is sent back to the assistant as a follow-up."""
        return False

    def settings_pages(self) -> list[tuple]:
        """Host options inside the Agent Hub settings:
        ``[(title, factory(parent) -> QWidget, save|None[, place[, icon[, intro]]])]``. Each entry is its own page,
        named by what it contains (e.g. "Literature", icon "book"), shown only inside the host; ``place`` 'agents'
        puts it under Agents › Pi instead (e.g. the host's own Pi setup). Never name a page after the host."""
        return []

    def update_action(self) -> dict | None:
        """1.2: ``{'label', 'open': callable(parent)}``: the host's own update check, shown on Settings › Updates
        inside the host."""
        return None

    def agent_hub_versions(self) -> dict | None:
        """1.3: which Agent Hub the host loaded, for Settings › Updates: ``{'bundled': version of the copy that comes
        with the host, 'host_version': the host's version, 'active': loaded version, 'source': 'bundled' | 'user' |
        'standalone', 'note': one sentence after a fallback, 'needs': (major, minor) host contract,
        'restart': callable() | None}``. None: Agent Hub is updated together with the host only."""
        return None

    def project_actions(self, project: dict) -> list[tuple]:
        """Extra entries of a project's context menu: ``[(label, callable(hub_widget))]``."""
        return []

    def ask_assistant(self, text: str, send: bool = True) -> bool:
        """Hand a request to the assistant (e.g. "do this to-do"); False when the host has no assistant view."""
        return False

    def todo_writing_actions(self) -> list[tuple]:
        """Extra "write from my notes" requests of the to-do window: ``[(label, what to write)]``."""
        return []

    def display_text(self, text: str) -> str:
        """Reply text as shown in a chat (a host may shorten its own request tags)."""
        return text

    def notify(self, title: str, text: str) -> bool:
        """Show a desktop notification through the host (True when shown)."""
        return False


_current: Host = Host()


class IncompatibleHost(RuntimeError):
    """The host was written for another major version of the contract."""


def check_host(host: Host) -> str:
    """'' when Agent Hub can serve this host; otherwise a sentence for the user. A host may declare the contract
    it was written for (``contract = (1, 1)``); minor versions only add optional methods, a major version breaks."""
    wanted = tuple(getattr(host, 'contract', CONTRACT[:1] + (0,)))
    if wanted[:1] != CONTRACT[:1] or wanted > CONTRACT:
        return (f'{getattr(host, "label", "This application")} needs Agent Hub host contract {".".join(map(str, wanted))}, '
                f'but this Agent Hub provides {".".join(map(str, CONTRACT))}. Update the application or Agent Hub.')
    return ''


def set_host(host: Host) -> Host:
    global _current
    problem = check_host(host)
    if problem:
        raise IncompatibleHost(problem)
    _current = host
    remember_code_folders(host)
    return host


def remember_code_folders(host: Host):
    """1.5: the host's Code folders written next to the data (``engine/host-folders.json``), so an engine running
    in another process (the background service) shows them too. Never raises."""
    if getattr(host, 'name', 'standalone') == 'standalone':
        return
    try:
        import json
        folders = [f for f in host.code_folders() if f.get('path')]
        target = Path(host.data_dir()) / 'engine' / 'host-folders.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'host': getattr(host, 'label', host.name), 'folders': folders}, indent=1),
                          encoding='utf8')
    except Exception:
        pass


def code_folders_of(data_root: Path, linked: bool = True) -> dict:
    """{'host': label, 'folders': [...]} for the Code page: from the host of this process, else from the file the
    host wrote; only folders that exist. 0.18: plus the folders of linked applications (SPM Studio registered with
    this engine, also from another computer), each with its ``app`` and ``category``."""
    data = _legacy_folders(data_root)
    if not linked:
        return data
    seen = {f['path'] for f in data['folders']}
    try:
        from .apps import shared
        for f in shared(data_root).folders():
            if f['path'] not in seen:
                seen.add(f['path'])
                data['folders'].append(f)
    except Exception:
        pass
    return data


def _legacy_folders(data_root: Path) -> dict:
    import json
    host = current()
    data = {'host': '', 'folders': []}
    if getattr(host, 'name', 'standalone') != 'standalone':
        try:
            data = {'host': getattr(host, 'label', host.name), 'folders': list(host.code_folders())}
        except Exception:
            pass
    if not data['folders']:
        try:
            data = json.loads((Path(data_root) / 'engine' / 'host-folders.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            pass
    seen, folders = set(), []
    for f in data.get('folders') or []:
        try:
            path = str(Path(str(f.get('path', ''))).expanduser().resolve())
        except (OSError, ValueError):
            continue
        if path in seen or not Path(path).is_dir():
            continue
        seen.add(path)
        entry = {'name': str(f.get('name') or Path(path).name), 'path': path, 'hint': str(f.get('hint') or '')}
        guide = str(f.get('guide') or '')
        if guide and Path(guide).expanduser().is_file():
            entry['guide'] = str(Path(guide).expanduser().resolve())
        if f.get('category'):
            entry['category'] = str(f['category'])
        folders.append(entry)
    return {'host': str(data.get('host') or ''), 'folders': folders}


GUIDE_NAMES = ('AGENTS.md',)


def folder_guide(folder, data_root) -> str:
    """0.17: the guide an agent reads before working in ``folder``: the guide the host gave for that folder or the
    nearest folder above it, else an ``AGENTS.md`` in the folder. Empty when there is none."""
    try:
        target = Path(folder).expanduser().resolve()
    except (OSError, ValueError):
        return ''
    best, depth = '', -1
    for f in code_folders_of(data_root).get('folders', []):
        root = Path(f['path'])
        if f.get('guide') and (target == root or root in target.parents) and len(root.parts) > depth:
            best, depth = f['guide'], len(root.parts)
    if best:
        return best
    for name in GUIDE_NAMES:
        if (target / name).is_file():
            return str(target / name)
    return ''


def host_folders_text(data_root) -> str:
    """0.17: for an engine that runs on its own (Mona app, background service) while a host such as SPM Studio
    registered its folders: tell the agent they exist and that each guide is read first."""
    data = code_folders_of(data_root, linked=False)       # 0.18: linked applications are told by apps.context_text
    folders = data.get('folders') or []
    if not folders:
        return ''
    host = data.get('host') or 'the host application'
    lines = [f'## {host} on this computer',
             f'{host} keeps its files in these folders. Before creating or changing anything in one of them, read its '
             'guide completely (it says exactly how files must be built there) and follow it:']
    for f in folders:
        lines.append(f"- {f['name']}: `{f['path']}`" + (f" — guide: `{f['guide']}`" if f.get('guide') else '')
                     + (f" ({f['hint']})" if f.get('hint') else ''))
    return '\n'.join(lines)


def current() -> Host:
    return _current


def compatible(minimum: tuple = (1, 0), below: tuple = (2, 0)) -> bool:
    return tuple(minimum) <= CONTRACT < tuple(below)
