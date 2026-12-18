"""Specialist agents (0.24, Qt-free): roles such as Searcher, Reader, Writer or Reviewer that any model can work as.

An agent is a name, a mark (one of the ``agent-…`` line icons), one line saying what it is for and its
instructions. In the message box the user picks which agents work on a request — one, several, or none, which
means *all*: the model decides which ones help, and may combine several.

* **Built in**: Searcher, Reader, Writer, Synthesist and Reviewer (the research crew that practises on Purrview,
  with what practice has taught them), Planner and Coder. They can be adjusted; Reset brings back the original.
* **Your own**: created on the Agents page, or imported from a Markdown file with a short header (the format of
  Claude Code's ``.claude/agents/*.md`` and of most agent collections), a plain text file, a ``.json`` file, a
  ``.zip`` of several, or a GitHub link to one file or to a folder.

They are stored in ``<data>/hub/agents/<id>.md`` (header + instructions), never in the repository.
"""
from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path

MARKS = ('searcher', 'reader', 'writer', 'synthesist', 'reviewer', 'coder', 'planner', 'teacher', 'translator',
         'analyst', 'designer', 'custom')
MAX_TEXT = 40_000
MAX_AGENTS = 200

# name of the research crew skill whose base text and lessons a built-in agent uses (newspaper.crew.ROLES)
CREW = {'searcher': 'research-scout', 'reader': 'research-reader', 'writer': 'research-explainer',
        'synthesist': 'research-synthesist', 'reviewer': 'research-critic'}

BUILTIN = {
    'searcher': {'name': 'Searcher', 'mark': 'searcher',
                 'description': 'Finds sources: papers, data, documentation — your Zotero and Consensus first, '
                                'with exact citations.'},
    'reader': {'name': 'Reader', 'mark': 'reader',
               'description': 'Reads a paper or a long document faithfully: question, method, results with their '
                              'numbers, where each point is.'},
    'writer': {'name': 'Writer', 'mark': 'writer',
               'description': 'Writes and explains clearly: articles, reports, summaries, e-mails, answers to '
                              '"how does this work".'},
    'synthesist': {'name': 'Synthesist', 'mark': 'synthesist',
                   'description': 'Connects several sources, compares results and builds an argument, saying where '
                                  'the evidence stops.'},
    'reviewer': {'name': 'Reviewer', 'mark': 'reviewer',
                 'description': 'Checks a text, a result or code before it leaves your hands: numbers, citations, '
                                'claims, mistakes.'},
    'planner': {'name': 'Planner', 'mark': 'planner',
                'description': 'Turns a goal into a short plan: steps, order, what is needed, what could go wrong.',
                'instructions': """# Planner — from a goal to a plan

Use this when the user starts something with several steps (a project, a migration, an article, an event) or
asks how to go about something.

1. Restate the goal in one sentence and what "done" means.
2. List what is already there and what is missing (files, data, people, decisions).
3. Give the steps in order, each one small enough to finish in one sitting, with what it produces.
4. Mark the steps that can run in parallel and the ones that wait for another.
5. Name the two or three risks most likely to cause trouble and how to notice them early.
6. Keep it short: a plan the user can follow, not an essay. Ask only the questions that change the plan.
"""},
    'coder': {'name': 'Coder', 'mark': 'coder',
              'description': 'Writes, fixes and improves code: reads the project first, changes only what is '
                             'needed, runs the tests.',
              'instructions': """# Coder — changing code safely

Use this when code has to be written, fixed, explained or improved.

1. Read before changing: the files involved, how they are used, the project's own conventions and tests.
2. Change only what the request needs; keep the existing style, names and structure.
3. Never remove an existing feature, option or behaviour unless the user asked for it.
4. Run the tests (or the program) after the change; say exactly what you ran and what it gave.
5. When something cannot be checked here, say so instead of guessing.
6. Answer with the result first: what changed, where, and how to try it.
"""},
}
ORDER = ('searcher', 'reader', 'writer', 'synthesist', 'reviewer', 'planner', 'coder')

_ID = re.compile(r'[^a-z0-9-]+')


def slug(name: str) -> str:
    s = _ID.sub('-', str(name or '').strip().lower()).strip('-')
    return s[:40] or 'agent'


def _plain(text, limit: int) -> str:
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(text or ''))
    return text.strip()[:limit]


def parse(text: str, fallback_name: str = '') -> dict:
    """An agent from a Markdown file with a ``---`` header (``name``, ``description``, ``icon``/``mark``,
    ``model``, ``tools`` …; other keys are kept as they are), or from plain text (the first heading or line names
    it). Raises ValueError when there is nothing usable."""
    text = str(text or '').replace('\r\n', '\n').lstrip('\ufeff')
    meta: dict = {}
    body = text
    m = re.match(r'^---\s*\n(.*?)\n---\s*(?:\n|$)', text, re.S)
    if m:
        body = text[m.end():]
        key = ''
        for line in m.group(1).splitlines():
            kv = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', line)
            if kv:
                key = kv.group(1).lower()
                meta[key] = kv.group(2).strip().strip('"\'')
            elif key and line.startswith((' ', '\t')):          # a folded value on the next lines
                meta[key] = (meta[key] + ' ' + line.strip()).strip()
    body = body.strip()
    name = meta.get('name') or ''
    if not name:
        h = re.search(r'^#\s+(.+)$', body, re.M)
        name = (h.group(1) if h else '') or fallback_name or (body.splitlines()[0] if body else '')
        name = re.split(r'\s+[—–-]\s+', name)[0]
    name = _plain(name.replace('-', ' ').replace('_', ' ') if meta.get('name') and ' ' not in name else name, 60)
    if name and name == name.lower():
        name = name[:1].upper() + name[1:]
    if not body or not name:
        raise ValueError('this file has no instructions for an agent')
    description = meta.get('description') or ''
    if not description:
        para = next((p for p in re.split(r'\n\s*\n', body) if p.strip() and not p.lstrip().startswith('#')), '')
        description = re.sub(r'\s+', ' ', para)[:200]
    mark = str(meta.get('mark') or meta.get('icon') or '').lower().replace('agent-', '')
    if mark not in MARKS:
        mark = guess_mark(name + ' ' + description)
    return {'name': name, 'description': _plain(re.sub(r'\s+', ' ', description), 300), 'mark': mark,
            'instructions': body[:MAX_TEXT],
            'extra': {k: _plain(v, 300) for k, v in meta.items()
                      if k not in ('name', 'description', 'mark', 'icon', 'id')}}


def guess_mark(text: str) -> str:
    t = str(text or '').lower()
    for mark, words in (('reviewer', ('review', 'check', 'critic', 'audit', 'verif', 'test')),
                        ('searcher', ('search', 'find', 'source', 'literature', 'scout', 'research')),
                        ('reader', ('read', 'summar', 'paper')),
                        ('writer', ('writ', 'edit', 'draft', 'explain', 'copy')),
                        ('coder', ('code', 'program', 'debug', 'develop', 'engineer', 'python', 'refactor')),
                        ('planner', ('plan', 'project', 'manag', 'organi')),
                        ('synthesist', ('synthes', 'theor', 'connect', 'compar')),
                        ('teacher', ('teach', 'tutor', 'learn', 'course')),
                        ('translator', ('translat', 'language')),
                        ('analyst', ('analy', 'data', 'statist', 'plot')),
                        ('designer', ('design', 'ui', 'ux', 'visual', 'poster', 'slide'))):
        if any(w in t for w in words):
            return mark
    return 'custom'


def render(agent: dict) -> str:
    """The file of an agent: a ``---`` header and its instructions (readable by Claude Code and other tools)."""
    lines = ['---', f"name: {agent['name']}", f"description: {agent.get('description', '')}",
             f"mark: {agent.get('mark', 'custom')}"]
    for k, v in (agent.get('extra') or {}).items():
        if k not in ('name', 'description', 'mark') and re.fullmatch(r'[A-Za-z_][\w-]*', k):
            lines.append(f'{k}: {v}')
    lines += ['---', '', str(agent.get('instructions', '')).strip(), '']
    return '\n'.join(lines)


class Agents:
    """The agents of one engine: built-in ones (adjustable) and the user's own."""

    def __init__(self, root, crew_text=None):
        self.root = Path(root) / 'agents'
        self.crew_text = crew_text or (lambda skill: '')      # skill name → current SKILL.md text (with lessons)

    # ---------------------------------------------------------------- reading
    def _file(self, agent_id: str) -> Path:
        return self.root / f'{slug(agent_id)}.md'

    def _builtin(self, agent_id: str) -> dict:
        spec = BUILTIN[agent_id]
        text = spec.get('instructions', '')
        if agent_id in CREW:
            text = ''
            try:
                text = self.crew_text(CREW[agent_id]) or ''
            except Exception:
                text = ''
            if text.startswith('---'):
                text = re.sub(r'^---.*?\n---\s*\n', '', text, count=1, flags=re.S)
            if not text.strip():
                from .newspaper.crew import ROLES
                text = ROLES[CREW[agent_id]]['base']
        return {'id': agent_id, 'name': spec['name'], 'mark': spec['mark'], 'description': spec['description'],
                'instructions': text.strip(), 'builtin': True, 'changed': False, 'extra': {}}

    def get(self, agent_id: str) -> dict | None:
        agent_id = slug(agent_id)
        path = self._file(agent_id)
        own = None
        if path.is_file():
            try:
                own = parse(path.read_text(encoding='utf8'), agent_id)
            except (OSError, ValueError):
                own = None
        if agent_id in BUILTIN:
            base = self._builtin(agent_id)
            if own:
                base.update(name=own['name'], description=own['description'], mark=own['mark'],
                            instructions=own['instructions'], changed=True, extra=own.get('extra') or {})
            return base
        if not own:
            return None
        return dict(own, id=agent_id, builtin=False, changed=False)

    def all(self, with_text: bool = False) -> list[dict]:
        out = []
        seen = set()
        for agent_id in ORDER:
            a = self.get(agent_id)
            if a:
                out.append(a)
                seen.add(agent_id)
        own = []
        if self.root.is_dir():
            for path in sorted(self.root.glob('*.md')):
                if path.stem in seen or path.stem in BUILTIN:
                    continue
                a = self.get(path.stem)
                if a:
                    a['added'] = path.stat().st_mtime
                    own.append(a)
        out += sorted(own, key=lambda a: a['name'].lower())
        if not with_text:
            out = [{k: v for k, v in a.items() if k != 'instructions'} for a in out]
        return out

    def known(self, ids) -> list[dict]:
        out = []
        for i in ids or []:
            a = self.get(str(i))
            if a and a['id'] not in [x['id'] for x in out]:
                out.append(a)
        return out

    # ---------------------------------------------------------------- writing
    def save(self, agent_id: str, data: dict) -> dict:
        """Create (``agent_id`` empty) or change an agent. A built-in agent keeps its id; changing it writes your
        version beside the original (Reset removes it)."""
        name = _plain(data.get('name'), 60)
        instructions = str(data.get('instructions') or '').strip()[:MAX_TEXT]
        if not name:
            raise ValueError('give the agent a name')
        if not instructions:
            raise ValueError('write what the agent should do (its instructions)')
        mark = str(data.get('mark') or '').replace('agent-', '')
        if mark not in MARKS:
            mark = guess_mark(name + ' ' + str(data.get('description') or ''))
        description = _plain(re.sub(r'\s+', ' ', str(data.get('description') or '')), 300)
        if not description:
            description = re.sub(r'\s+', ' ', instructions.lstrip('# ').split('\n\n')[0])[:200]
        if not agent_id:
            agent_id = self._free_id(name)
        agent_id = slug(agent_id)
        old = self.get(agent_id)
        extra = dict((old or {}).get('extra') or {})
        extra.update({k: _plain(v, 300) for k, v in (data.get('extra') or {}).items()})
        self.root.mkdir(parents=True, exist_ok=True)
        if not old and len(list(self.root.glob('*.md'))) >= MAX_AGENTS:
            raise ValueError(f'at most {MAX_AGENTS} agents')
        agent = {'name': name, 'description': description, 'mark': mark, 'instructions': instructions, 'extra': extra}
        path = self._file(agent_id)
        temp = path.with_suffix('.tmp')
        temp.write_text(render(agent), encoding='utf8')
        temp.replace(path)
        return self.get(agent_id)

    def _free_id(self, name: str) -> str:
        base = slug(name)
        agent_id, n = base, 2
        while agent_id in BUILTIN or self._file(agent_id).exists():
            agent_id = f'{base}-{n}'
            n += 1
        return agent_id

    def remove(self, agent_id: str) -> dict:
        """Delete your agent, or reset a built-in one to its original."""
        agent_id = slug(agent_id)
        path = self._file(agent_id)
        existed = path.is_file()
        if existed:
            path.unlink()
        if agent_id in BUILTIN:
            return {'reset': existed, 'agent': self.get(agent_id)}
        if not existed:
            raise KeyError('no such agent')
        return {'removed': agent_id}

    def import_bytes(self, data: bytes, name: str = '') -> dict:
        """One file: ``.md`` / ``.txt`` (an agent), ``.json`` (one agent or a list), ``.zip`` (every agent file in
        it). Returns ``{'imported': [agents], 'skipped': [{'name', 'why'}]}``."""
        lower = str(name or '').lower()
        found: list[tuple[str, str]] = []
        if lower.endswith('.zip') or data[:4] == b'PK\x03\x04':
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for info in z.infolist()[:500]:
                        n = info.filename
                        if info.is_dir() or info.file_size > 400_000 or '__MACOSX' in n:
                            continue
                        if n.lower().endswith(('.md', '.markdown', '.txt', '.json')) and \
                                Path(n).name.lower() not in ('readme.md', 'license.md', 'changelog.md', 'contributing.md'):
                            found.append((Path(n).name, z.read(info).decode('utf8', 'replace')))
            except zipfile.BadZipFile as exc:
                raise ValueError('this .zip file cannot be read') from exc
        else:
            found.append((Path(name or 'agent.md').name, data.decode('utf8', 'replace')))
        return self.import_texts(found)

    def import_texts(self, files: list[tuple[str, str]]) -> dict:
        imported, skipped = [], []
        for fname, text in files:
            stem = Path(fname).stem
            items: list[dict] = []
            try:
                if fname.lower().endswith('.json'):
                    raw = json.loads(text)
                    for item in raw if isinstance(raw, list) else raw.get('agents', [raw]) if isinstance(raw, dict) else []:
                        if isinstance(item, dict):
                            items.append({'name': item.get('name', stem), 'description': item.get('description', ''),
                                          'mark': item.get('mark') or item.get('icon', ''),
                                          'instructions': item.get('instructions') or item.get('prompt') or
                                          item.get('system') or ''})
                else:
                    items.append(parse(text, stem.replace('-', ' ').replace('_', ' ')))
            except (ValueError, AttributeError) as exc:
                skipped.append({'name': fname, 'why': str(exc) or 'not an agent'})
                continue
            for item in items:
                try:
                    agent_id = self._free_id(item['name'])
                    imported.append(self.save(agent_id, dict(item, extra=dict(item.get('extra') or {},
                                                                              imported=time.strftime('%Y-%m-%d')))))
                except ValueError as exc:
                    skipped.append({'name': fname, 'why': str(exc)})
        if not imported and not skipped:
            skipped.append({'name': '', 'why': 'no agent file was found'})
        return {'imported': imported, 'skipped': skipped}

    # ---------------------------------------------------------------- what the model is told
    def context(self, chosen: list[str], with_files: bool, folder: Path | None = None) -> str:
        """Instructions for one request. ``chosen`` empty: every agent is available and the model decides which
        ones help (one or several). Agents with tools get the instructions as files to read when needed (fewer
        tokens); chat models get the chosen agents' instructions in full."""
        everyone = self.all(with_text=True)
        if not everyone:
            return ''
        picked = [a for a in self.known(chosen)] if chosen else []
        if folder is not None and with_files:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                for a in everyone:
                    (folder / f"{a['id']}.md").write_text(render(a), encoding='utf8')
            except OSError:
                folder = None
        lines = ['## Specialist agents']
        if picked:
            names = ', '.join(a['name'] for a in picked)
            lines.append(f'For this request the user asked these agents to do the work: {names}. Work as each of '
                         'them, in a sensible order (for example Searcher → Reader → Writer → Reviewer), following '
                         'their instructions below. When you can run sub-agents (a Task or agent tool), give each '
                         'agent its own sub-agent with its instructions, in parallel when they do not depend on '
                         'each other. Begin your answer with one short line naming the agents that worked, e.g. '
                         f'"Agents: {names}".')
            for a in picked:
                lines += ['', f"### {a['name']}", a['instructions']]
            return '\n'.join(lines)
        lines.append('The user left the choice of agents to you. These specialists are available; for each request '
                     'decide which ones help — none for a simple answer, one, or several (in a sensible order, or in '
                     'parallel sub-agents when you can run them). When you use one, follow its instructions, and '
                     'begin your answer with one short line naming the agents that worked (e.g. "Agents: Searcher, '
                     'Writer"); say nothing about agents when you used none.')
        for a in everyone:
            where = f" — instructions: `{folder / (a['id'] + '.md')}`" if folder is not None and with_files else ''
            lines.append(f"- **{a['name']}**: {a['description']}{where}")
        if not (folder is not None and with_files):
            lines.append('Their methods in short: Searcher finds and judges sources and cites them exactly; Reader '
                         'keeps every number and unit as written; Writer starts with the answer and explains the '
                         'mechanism; Reviewer lists problems most serious first; Planner gives small ordered steps.')
        return '\n'.join(lines)
