"""Routes of the Code page (0.13) and of the chat's file preview, mixed into ``engine.api.Api``.

Every Code route needs a device that may use the Code page (the engine computer, or a paired device when
Settings › Code allows it) and an opened folder; paths are relative to that folder and cannot leave it."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from ..code import files as cfiles
from ..code import pyenv


def _ctype(name: str) -> str:
    kind = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    if kind.startswith('text/') or kind in ('application/json', 'application/javascript', 'image/svg+xml'):
        kind += '; charset=utf-8'
    return kind


class CodeRoutes:
    def code_routes(self, r):
        b = '/api/v1/code'
        r('GET', b, lambda q: self.engine.code.overview(q.device))
        r('POST', b + '/open', self.code_open)
        r('DELETE', b + '/recent', lambda q: self._c(q) or self.engine.code.forget(q.q('path')) or {'ok': True})
        r('GET', b + '/browse', lambda q: self._c(q) or self.engine.code.browse(q.q('path')))
        r('GET', b + '/folder', lambda q: self.engine.code.describe(self._folder(q)))
        r('POST', b + '/mkdir', self.code_mkdir)                                         # 0.24: New folder
        r('GET', b + '/peek', lambda q: self.engine.code.peek(self._folder(q)))            # 0.24: a card's preview
        r('PUT', b + '/tabs', lambda q: self.engine.code.remember_tabs(self._folder(q), q.body or {}) or {'ok': True})
        r('GET', b + '/tree', lambda q: cfiles.list_dir(self._folder(q), q.q('path')))
        r('GET', b + '/file', lambda q: cfiles.read(self._folder(q), q.q('path')))
        r('GET', b + '/raw', self.code_raw)
        r('PUT', b + '/file', self.code_save)
        r('DELETE', b + '/file', lambda q: self.engine.code.delete(self._folder(q), q.q('path')))
        r('POST', b + '/create', lambda q: self._changed(q, cfiles.create(self._folder(q), str(q.get('path', '')),
                                                                          bool(q.get('dir')))))
        r('POST', b + '/rename', lambda q: self.engine.code.rename(self._folder(q), str(q.get('path', '')),
                                                                   str(q.get('to', ''))))
        # ---- drafts: unsaved edits that follow you to another device (0.13.2)
        r('GET', b + '/drafts', lambda q: {'drafts': self.engine.code.drafts(self._folder(q))})
        r('PUT', b + '/draft', lambda q: self.engine.code.keep_draft(self._folder(q), str(q.get('path', '')),
                                                                     str(q.get('content', '')), q.get('base_mtime'))
          or {'ok': True})
        r('DELETE', b + '/draft', lambda q: self.engine.code.drop_draft(self._folder(q), q.q('path')) or {'ok': True})
        r('GET', b + '/files', lambda q: {'files': [rel for rel, _ in cfiles.walk(self._folder(q), limit=20000)]})
        r('GET', b + '/search', lambda q: {'hits': cfiles.search(self._folder(q), q.q('q'))})
        r('POST', b + '/format', lambda q: self.engine.code.format(self._folder(q), str(q.get('path', '')),
                                                                   str(q.get('content', ''))))
        r('POST', b + '/watch', lambda q: self.engine.code.ping(self._folder(q)) or {'ok': True})
        # ---- Python
        r('GET', b + '/python', lambda q: pyenv.info(self._folder(q), self.engine.conf))
        r('POST', b + '/venv', lambda q: self.engine.code.create_venv(self._folder(q)))
        r('GET', b + '/packages', lambda q: pyenv.packages(self._folder(q), self.engine.conf))
        r('POST', b + '/packages', lambda q: self.engine.code.install(self._folder(q), q.get('specs', '')))
        r('DELETE', b + '/packages', lambda q: self.engine.code.uninstall(self._folder(q), q.q('name')))
        # ---- programs
        r('POST', b + '/run', lambda q: self.engine.code.run(self._folder(q), str(q.get('path', '') or ''),
                                                             str(q.get('command', '') or '')))
        r('PUT', b + '/run-command', lambda q: self.engine.code.set_run_command(self._folder(q),
                                                                               str(q.get('command', ''))) or {'ok': True})
        r('POST', b + '/terminal', lambda q: self.engine.code.terminal(self._folder(q), str(q.get('command', '')),
                                                                       str(q.get('cwd', '') or '')))
        r('GET', b + '/jobs', lambda q: {'jobs': self.engine.code.jobs.list(self._folder(q))})
        r('GET', b + '/jobs/{id}', lambda q: self._job(q).snapshot(with_output=True))
        r('POST', b + '/jobs/{id}/input', lambda q: self._job(q) and self.engine.code.jobs.write(
            q.params['id'], str(q.get('text', ''))) or {'ok': True})
        r('POST', b + '/jobs/{id}/stop', lambda q: self._job(q) and self.engine.code.jobs.stop(q.params['id']))
        # ---- what the agent changed
        r('GET', b + '/changes', lambda q: {'changes': self.engine.code.review.changes(self._folder(q))})
        r('GET', b + '/changes/file', lambda q: {'change': self.engine.code.review.file_changes(
            self._folder(q), q.q('path'))})
        r('POST', b + '/changes/accept', lambda q: self._reviewed(q, self.engine.code.review.accept(
            self._folder(q), str(q.get('path', '')), str(q.get('hunk', '') or ''))))
        r('POST', b + '/changes/reject', lambda q: self._reviewed(q, self.engine.code.review.reject(
            self._folder(q), str(q.get('path', '')), str(q.get('hunk', '') or ''))))
        r('POST', b + '/changes/accept-all', lambda q: self._reviewed(q, {'accepted': self.engine.code.review.accept_all(
            self._folder(q))}))
        r('POST', b + '/changes/reject-all', lambda q: self._reviewed(q, {'rejected': self.engine.code.review.reject_all(
            self._folder(q))}))
        # ---- the folder's chat with Mona
        r('POST', b + '/chat', lambda q: self.call(lambda: self.engine.code.chat_for(self._folder(q))))
        # ---- the chat's file preview (files an agent made, listed under its reply)
        r('GET', '/api/v1/chats/{id}/file', self.chat_file)

    # ------------------------------------------------------------ helpers
    def code_mkdir(self, q):
        from pathlib import Path
        self._c(q)
        p = Path(str(q.get('path', '')).strip()).expanduser()
        if not p.is_absolute() or p == Path(p.anchor):
            raise ValueError('give the full path of the new folder')
        if p.exists() and not p.is_dir():
            raise FileExistsError('a file of that name is already there')
        p.mkdir(parents=True, exist_ok=True)
        return {'path': str(p)}

    def _c(self, q):
        self.engine.code.check(q.device)

    def _folder(self, q) -> str:
        self._c(q)
        folder = q.q('folder') or (q.body.get('folder') if isinstance(q.body, dict) else '')
        return self.engine.code.folder(folder)

    def _job(self, q):
        self._c(q)
        return self.engine.code.jobs.get(q.params['id'])

    def _changed(self, q, result):
        self.engine.events.publish('code.changed', folder=self._folder(q), paths=[result.get('path', '')], by='you')
        return result

    def _reviewed(self, q, result):
        self.engine.events.publish('code.changed', folder=self._folder(q), paths=[result.get('path', '')] if
                                   isinstance(result, dict) and result.get('path') else [], by='review')
        return result

    def code_open(self, q):
        self._c(q)
        return self.engine.code.open(str(q.get('path', '')))

    def code_raw(self, q):
        p = cfiles.inside(self._folder(q), q.q('path'))
        if not p.is_file():
            raise KeyError('no such file')
        if p.stat().st_size > 60_000_000:
            raise ValueError('this file is too large to show')
        return 200, p.read_bytes(), _ctype(p.name)

    def code_save(self, q):
        folder = self._folder(q)
        body = q.body or {}
        return self.engine.code.save(folder, str(body.get('path', '')), str(body.get('content', '')),
                                     body.get('base_mtime'), bool(body.get('force')))

    def chat_file(self, q):
        """A file listed under one of this chat's replies: its bytes, or (``as=text``) its readable text."""
        chat = self.chat_or_404(q.params['id'])
        wanted = q.q('path')
        listed = None
        for m in chat.get('messages') or []:
            if m.get('role') != 'assistant':
                continue
            for f in m.get('files') or []:
                if isinstance(f, dict) and f.get('path') == wanted:
                    listed = f
        if listed is None:
            raise PermissionError('this file is not one of the files listed in this chat')
        p = Path(wanted)
        if not p.is_file():
            raise KeyError('the file is not there any more')
        if q.q('as') == 'text':
            from .. import files as filemod
            out = filemod.extract(p)
            return {'name': p.name, 'kind': out.get('kind', ''), 'text': out.get('text', ''),
                    'summary': out.get('summary', ''), 'error': out.get('error', ''),
                    'truncated': bool(out.get('truncated'))}
        if p.stat().st_size > 60_000_000:
            raise ValueError('this file is too large to show')
        return 200, p.read_bytes(), _ctype(p.name)
