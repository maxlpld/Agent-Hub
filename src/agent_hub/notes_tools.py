"""The user's notes and the files in them, for every agent (0.15): an MCP server over stdio (``mona-notes``) and a
command line, both talking to the running engine on this computer (with its local token), so a change shows up
at once on every device and can be undone in Notes.

    python -m agent_hub.notes_tools list "battery paper"
    python -m agent_hub.notes_tools read <note id>
    python -m agent_hub.notes_tools create "Summary" --body "..."      (Markdown; --text for plain text)
    python -m agent_hub.notes_tools ops                                (every PDF and image operation)
    python -m agent_hub.notes_tools tool <note id> pdf.compress --args '{"level": "strong"}'
    python -m agent_hub.notes_tools merge <id> <id> …
    python -m agent_hub.notes_tools import ~/Downloads/report.pdf
    python -m agent_hub.notes_tools export <note id> ~/Desktop/report.pdf
    python -m agent_hub.notes_tools --mcp
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

SERVER = 'mona-notes'


class NotesError(Exception):
    pass


def _engine():
    from .engine.runner import connect_local
    info = connect_local()
    if info is None:
        raise NotesError('Mona\'s engine is not running on this computer, so the notes cannot be reached.')
    return info


def call(method: str, path: str, body=None, raw: bytes | None = None, ctype: str = 'application/json',
         binary: bool = False):
    info = _engine()
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(info['url'] + path, method=method, data=data,
                                 headers={'Authorization': 'Bearer ' + info['token'], 'Content-Type': ctype})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            message = json.loads(exc.read()).get('error') or str(exc)
        except Exception:
            message = str(exc)
        raise NotesError(message) from exc
    except OSError as exc:
        raise NotesError(f'the engine did not answer: {exc}') from exc
    return payload if binary else json.loads(payload or b'{}')


def _short(note: dict) -> dict:
    keys = ('id', 'title', 'kind', 'project', 'tags', 'updated', 'preview', 'highlight_count')
    out = {k: note[k] for k in keys if k in note}
    if note.get('file'):
        out['file'] = {k: note['file'].get(k) for k in ('name', 'mime', 'size')}
    return out


# ---------------------------------------------------------------- operations
def notes_list(query: str = '', project: str | None = None, limit: int = 30) -> list[dict]:
    params = {'q': query}
    if project is not None:
        params['project'] = project
    notes = call('GET', '/api/v1/notes?' + urllib.parse.urlencode(params)).get('notes', [])
    return [_short(n) for n in notes[:max(1, min(int(limit or 30), 200))]]


def note_read(note_id: str, max_chars: int = 60000) -> dict:
    note = call('GET', f'/api/v1/notes/{urllib.parse.quote(note_id)}')
    out = _short(note)
    text = call('GET', f'/api/v1/notes/{urllib.parse.quote(note_id)}/text?max={int(max_chars)}')
    out['text'] = text.get('text', '')
    out['truncated'] = text.get('truncated', False)
    if note.get('kind') == 'file' and note.get('body'):
        out['user_notes'] = note['body']
    if note.get('highlights'):
        out['highlights'] = [{k: h.get(k) for k in ('page', 'text', 'note', 'color')} for h in note['highlights']]
    return out


def note_create(title: str, body: str, kind: str = 'md', project: str = '') -> dict:
    return _short(call('POST', '/api/v1/notes', {'title': title, 'body': body, 'kind': kind if kind in ('md', 'txt') else 'md',
                                                  'project': project}))


def note_update(note_id: str, body: str | None = None, title: str | None = None, append: str | None = None) -> dict:
    fields = {}
    if append:
        current = call('GET', f'/api/v1/notes/{urllib.parse.quote(note_id)}')
        fields['body'] = (current.get('body') or '').rstrip() + '\n\n' + append
    elif body is not None:
        fields['body'] = body
    if title is not None:
        fields['title'] = title
    return _short(call('PUT', f'/api/v1/notes/{urllib.parse.quote(note_id)}', fields))


def note_ops() -> dict:
    return call('GET', '/api/v1/notes/tools')


def note_tool(note_id: str, op: str, args: dict | None = None, others: list | None = None, as_new: bool = False) -> dict:
    out = call('POST', f'/api/v1/notes/{urllib.parse.quote(note_id)}/tool',
               {'op': op, 'args': args or {}, 'others': others or [], 'as_new': bool(as_new)})
    return {'changed': _short(out['note']) if out.get('note') else None,
            'created': [_short(n) for n in out.get('created') or []], 'message': out.get('text', '')}


def note_merge(ids: list[str]) -> dict:
    out = call('POST', '/api/v1/notes/tools/merge', {'ids': list(ids)})
    return {'created': [_short(n) for n in out.get('created') or []], 'message': out.get('text', '')}


def note_import(path: str, as_file: bool = False, project: str = '') -> dict:
    from .files import is_sensitive
    p = Path(path).expanduser()
    if is_sensitive(p):
        raise NotesError('this file is never read (keys, tokens, password stores)')
    if not p.is_file():
        raise NotesError(f'no file at {p}')
    params = {'name': p.name, 'project': project}
    if as_file:
        params['as'] = 'file'
    return _short(call('POST', '/api/v1/notes/import?' + urllib.parse.urlencode(params), raw=p.read_bytes(),
                       ctype='application/octet-stream'))


def note_export(note_id: str, path: str) -> dict:
    data = call('GET', f'/api/v1/notes/{urllib.parse.quote(note_id)}/file', binary=True)
    target = Path(path).expanduser()
    if target.is_dir():
        note = call('GET', f'/api/v1/notes/{urllib.parse.quote(note_id)}')
        name = (note.get('file') or {}).get('name') or (note.get('title') or 'note') + (
            '.txt' if note.get('kind') == 'txt' else '.md')
        target = target / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {'path': str(target), 'size': len(data)}


# ---------------------------------------------------------------- agents' instructions
def agent_context(python: str | None = None) -> str:
    command = ' '.join(f'"{p}"' if ' ' in p else p for p in [python or sys.executable, '-m', 'agent_hub.notes_tools'])
    return ('\n## The user\'s notes and files (Notes page)\n'
            'Notes hold Markdown, plain text and files (PDFs, pictures, anything). When the user asks about a note, '
            'a PDF or a picture in their notes, or asks you to compress, convert, merge, split, rotate, extract or '
            'delete pages, summarise into a note and so on, do it on the note itself. With MCP tools use the '
            f'`{SERVER}` server; with a shell: `{command} list "<words>"`, `{command} read <id>`, '
            f'`{command} ops`, `{command} tool <id> <operation> --args \'{{...}}\'`, `{command} merge <id> <id>`, '
            f'`{command} create "<title>" --body "<markdown>"`, `{command} import <path>`, '
            f'`{command} export <id> <path>`. A change made in place can be undone in Notes; say what you did.\n')


def mcp_entry(python: str | None = None) -> dict:
    return {'type': 'stdio', 'command': python or sys.executable, 'args': ['-m', 'agent_hub.notes_tools', '--mcp']}


def codex_args(python: str | None = None) -> list[str]:
    entry = mcp_entry(python)
    return ['-c', f'mcp_servers.{SERVER}.command={json.dumps(entry["command"])}',
            '-c', f'mcp_servers.{SERVER}.args={json.dumps(entry["args"])}']


def setup(python: str | None = None) -> dict:
    """For the engine: like the research tools (MCP entry, Codex options, allowed tool, instructions)."""
    return {'name': SERVER, 'mcp': mcp_entry(python), 'codex_args': codex_args(python), 'allowed': ['mcp__' + SERVER],
            'env': {}, 'text': agent_context(python)}


# ---------------------------------------------------------------- MCP
_ID = {'type': 'string', 'description': 'The note id (from notes_list)'}
TOOLS = [
    {'name': 'notes_list', 'description': 'Find notes (Markdown, text and files) by words in their title, text, '
     'file contents or highlights. Without words: the latest notes.',
     'inputSchema': {'type': 'object', 'properties': {'query': {'type': 'string'}, 'project': {'type': 'string'},
                                                      'limit': {'type': 'integer', 'default': 30}}}},
    {'name': 'note_read', 'description': 'One note: its text (for a PDF or document: the text read from the file), '
     'the user\'s highlights and comments.',
     'inputSchema': {'type': 'object', 'required': ['id'], 'properties': {'id': _ID,
                                                                           'max_chars': {'type': 'integer', 'default': 60000}}}},
    {'name': 'note_create', 'description': 'Create a note (Markdown by default; kind "txt" for plain text).',
     'inputSchema': {'type': 'object', 'required': ['title', 'body'], 'properties': {
         'title': {'type': 'string'}, 'body': {'type': 'string'}, 'kind': {'type': 'string', 'enum': ['md', 'txt']},
         'project': {'type': 'string'}}}},
    {'name': 'note_update', 'description': 'Change a text note: new body, new title, or text appended at the end.',
     'inputSchema': {'type': 'object', 'required': ['id'], 'properties': {
         'id': _ID, 'body': {'type': 'string'}, 'title': {'type': 'string'}, 'append': {'type': 'string'}}}},
    {'name': 'note_operations', 'description': 'List the PDF, image and text operations note_tool can run.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'note_tool', 'description': 'Run one operation on a note\'s file, e.g. pdf.compress {"level": '
     '"strong"}, pdf.rotate {"angle": 90, "pages": "1-3"}, pdf.delete {"pages": "4"}, pdf.keep {"pages": "3,1,2"}, '
     'pdf.extract {"pages": "2-5"}, pdf.split {"every": 1} or {"ranges": "1-3, 4-"}, pdf.protect {"password"}, '
     'pdf.unlock {"password"}, pdf.metadata {"title", "author"}, pdf.annotate (writes the highlights into a copy), '
     'pdf.sign {"placements": [{"page": 1, "rect": [x1, y1, x2, y2] in PDF points, "signature": "<id from '
     'signatures_list>"}]} (only when the user asked to sign), '
     'pdf.text, image.edit {"rotate", "flip", "width", "height", "percent", "crop", "grey"}, image.compress '
     '{"level"}, image.convert {"format": "png|jpeg|webp|pdf"}, text.pdf (a PDF of a text note), doc.pdf (Word, Excel, '
     'PowerPoint or OpenDocument to PDF, with LibreOffice). Changes in place '
     'keep the old version for Undo; as_new makes a new note instead.',
     'inputSchema': {'type': 'object', 'required': ['id', 'op'], 'properties': {
         'id': _ID, 'op': {'type': 'string'}, 'args': {'type': 'object'},
         'others': {'type': 'array', 'items': {'type': 'string'}, 'description': 'more note ids (merge)'},
         'as_new': {'type': 'boolean', 'default': False}}}},
    {'name': 'signatures_list', 'description': "The user's saved signatures (id, name, size) for pdf.sign. Sign "
     'only when the user asked for it.', 'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'note_merge', 'description': 'Merge PDFs (or put pictures into one PDF) as a new note, in this order.',
     'inputSchema': {'type': 'object', 'required': ['ids'], 'properties': {'ids': {'type': 'array', 'items': {'type': 'string'}}}}},
    {'name': 'note_import', 'description': 'Put a file from this computer into Notes (Markdown and text become '
     'editable notes unless as_file).',
     'inputSchema': {'type': 'object', 'required': ['path'], 'properties': {
         'path': {'type': 'string'}, 'as_file': {'type': 'boolean'}, 'project': {'type': 'string'}}}},
    {'name': 'note_export', 'description': 'Save a note\'s file (or its text) to a path on this computer.',
     'inputSchema': {'type': 'object', 'required': ['id', 'path'], 'properties': {'id': _ID, 'path': {'type': 'string'}}}},
]


def call_tool(name: str, a: dict):
    a = a or {}
    if name == 'notes_list':
        return notes_list(str(a.get('query', '')), a.get('project'), a.get('limit', 30))
    if name == 'note_read':
        return note_read(str(a.get('id', '')), int(a.get('max_chars') or 60000))
    if name == 'note_create':
        return note_create(str(a.get('title', '')), str(a.get('body', '')), str(a.get('kind', 'md')),
                           str(a.get('project', '')))
    if name == 'note_update':
        return note_update(str(a.get('id', '')), a.get('body'), a.get('title'), a.get('append'))
    if name == 'note_operations':
        return note_ops()
    if name == 'note_tool':
        return note_tool(str(a.get('id', '')), str(a.get('op', '')), a.get('args') or {}, a.get('others') or [],
                         bool(a.get('as_new')))
    if name == 'signatures_list':
        return call('GET', '/api/v1/signatures').get('signatures', [])
    if name == 'note_merge':
        return note_merge([str(i) for i in a.get('ids') or []])
    if name == 'note_import':
        return note_import(str(a.get('path', '')), bool(a.get('as_file')), str(a.get('project', '')))
    if name == 'note_export':
        return note_export(str(a.get('id', '')), str(a.get('path', '')))
    raise NotesError('Unknown tool ' + str(name))


def handle_mcp(message: dict):
    method, msg_id = message.get('method'), message.get('id')
    if msg_id is None:
        return None

    def reply(result):
        return {'jsonrpc': '2.0', 'id': msg_id, 'result': result}
    if method == 'initialize':
        version = (message.get('params') or {}).get('protocolVersion') or '2024-11-05'
        return reply({'protocolVersion': version, 'capabilities': {'tools': {}},
                      'serverInfo': {'name': SERVER, 'version': '1.0'},
                      'instructions': 'The user\'s notes in Mona and the files in them (PDFs, pictures, text).'})
    if method == 'ping':
        return reply({})
    if method == 'tools/list':
        return reply({'tools': TOOLS})
    if method == 'tools/call':
        params = message.get('params') or {}
        try:
            result = call_tool(params.get('name'), params.get('arguments') or {})
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=1)
            return reply({'content': [{'type': 'text', 'text': text}], 'isError': False})
        except NotesError as exc:
            return reply({'content': [{'type': 'text', 'text': str(exc)}], 'isError': True})
        except Exception as exc:
            return reply({'content': [{'type': 'text', 'text': f'Internal error: {exc}'}], 'isError': True})
    if method in ('resources/list', 'prompts/list'):
        return reply({method.split('/')[0]: []})
    return {'jsonrpc': '2.0', 'id': msg_id, 'error': {'code': -32601, 'message': 'Method not found: ' + str(method)}}


def serve_mcp(stdin=None, stdout=None) -> int:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            answer = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        else:
            answer = handle_mcp(message) if isinstance(message, dict) else None
        if answer is not None:
            stdout.write(json.dumps(answer, ensure_ascii=False) + '\n')
            stdout.flush()
    return 0


def main(argv=None) -> int:
    import argparse
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['--mcp']:
        return serve_mcp()
    parser = argparse.ArgumentParser(prog='python -m agent_hub.notes_tools', description='The notes in Mona '
                                     '(text and files) for agents with a shell. Prints JSON.')
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('list'); p.add_argument('query', nargs='?', default=''); p.add_argument('--limit', type=int, default=30)
    p = sub.add_parser('read'); p.add_argument('id'); p.add_argument('--max', type=int, default=60000)
    p = sub.add_parser('create'); p.add_argument('title'); p.add_argument('--body', default=''); p.add_argument('--text', action='store_true')
    p = sub.add_parser('append'); p.add_argument('id'); p.add_argument('text')
    sub.add_parser('ops')
    p = sub.add_parser('tool'); p.add_argument('id'); p.add_argument('op'); p.add_argument('--args', default='{}')
    p.add_argument('--others', nargs='*', default=[]); p.add_argument('--new', action='store_true')
    p = sub.add_parser('merge'); p.add_argument('ids', nargs='+')
    p = sub.add_parser('import'); p.add_argument('path'); p.add_argument('--as-file', action='store_true')
    p = sub.add_parser('export'); p.add_argument('id'); p.add_argument('path')
    a = parser.parse_args(argv)
    try:
        if a.cmd == 'list':
            out = notes_list(a.query, None, a.limit)
        elif a.cmd == 'read':
            out = note_read(a.id, a.max)
        elif a.cmd == 'create':
            out = note_create(a.title, a.body, 'txt' if a.text else 'md')
        elif a.cmd == 'append':
            out = note_update(a.id, append=a.text)
        elif a.cmd == 'ops':
            out = note_ops()
        elif a.cmd == 'tool':
            out = note_tool(a.id, a.op, json.loads(a.args), a.others, a.new)
        elif a.cmd == 'merge':
            out = note_merge(a.ids)
        elif a.cmd == 'import':
            out = note_import(a.path, a.as_file)
        else:
            out = note_export(a.id, a.path)
    except (NotesError, ValueError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
