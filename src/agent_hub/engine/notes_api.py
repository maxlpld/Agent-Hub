"""Routes for files in Notes (0.15): import any file, read it back, highlights, the reading position, the PDF and
image tools (with Undo), and "Ask Mona" about a note or a passage of it. Documented in docs/API.md."""
from __future__ import annotations

import urllib.parse

from .server import ApiError

CONTEXT_CHARS = 60_000


class NotesFileRoutes:
    def notes_file_routes(self, r):
        b = '/api/v1/notes'
        r('POST', b + '/import', self.notes_import)
        r('GET', b + '/tools', self.notes_tools)
        r('POST', b + '/tools/merge', self.notes_merge)
        r('GET', b + '/{id}/file', self.notes_file)
        r('PUT', b + '/{id}/file', self.notes_file_replace)
        r('POST', b + '/{id}/undo', self.notes_undo)
        r('GET', b + '/{id}/text', self.notes_text)
        r('POST', b + '/{id}/highlights', self.notes_highlights)
        r('PUT', b + '/{id}/position', self.notes_position)
        r('POST', b + '/{id}/tool', self.notes_tool)
        r('POST', b + '/{id}/ask', self.notes_ask)
        # 0.22: long written or dictated notes → a structured prompt, written by the model the user picks
        r('POST', b + '/{id}/prompt', self.notes_prompt)
        r('GET', b + '/prompt/{job}', self.notes_prompt_result)
        r('DELETE', b + '/prompt/{job}', self.notes_prompt_cancel)
        # 0.23: pictures in a note's text, and photos of paper read by a model (never kept)
        r('POST', b + '/{id}/images', self.notes_image_add)
        r('GET', b + '/{id}/images/{name}', self.notes_image)
        r('POST', '/api/v1/capture', self.capture_start)
        r('GET', '/api/v1/capture/{job}', lambda q: self._captures().get(q.params['job']))
        r('DELETE', '/api/v1/capture/{job}', lambda q: self._captures().cancel(q.params['job']))
        # 0.16: signatures (drawn or imported once, used on every device)
        r('GET', '/api/v1/signatures', lambda q: {'signatures': self._notes().signatures.list()})
        r('POST', '/api/v1/signatures', self.signature_add)
        r('GET', '/api/v1/signatures/{sid}/image', lambda q: (200, self._notes().signatures.image(q.params['sid']), 'image/png'))
        r('PUT', '/api/v1/signatures/{sid}', lambda q: self._notes().signatures.rename(q.params['sid'], str(q.get('name') or '')))
        r('DELETE', '/api/v1/signatures/{sid}', self.signature_delete)

    # ---- helpers
    def _notes(self):
        return self.engine.organizer.notes

    def _captures(self):
        if getattr(self.engine, 'captures', None) is None:
            from ..capture import Captures
            self.engine.captures = Captures(self.engine.root, lambda: self.engine.backends)
        return self.engine.captures

    # ---- 0.23: pictures and photos of paper
    def notes_image_add(self, q):
        raw, _ = self._raw_body(q)
        out = self._notes().add_image(q.params['id'], urllib.parse.unquote(q.q('name', 'picture.jpg')), raw)
        return out

    def notes_image(self, q):
        data, mime = self._notes().image(q.params['id'], urllib.parse.unquote(q.params['name']))
        return 200, data, mime

    def capture_start(self, q):
        """A photo of handwritten notes, a handwritten to-do list or a sketch, as the body (``?kind=notes|todo|
        sketch&backend=&local=1``). The photo is read by the model, then deleted; ``GET /capture/{job}`` gives
        the result once."""
        from ..capture import CaptureError
        raw, _ = self._raw_body(q)
        try:
            return self._captures().start(q.q('kind', ''), raw, q.q('backend', 'auto') or 'auto',
                                          q.q('local', '') in ('1', 'true'))
        except CaptureError as exc:
            raise ValueError(str(exc)) from None

    def _changed_note(self, note_id: str, **extra):
        self.engine.events.publish('organizer.changed', kind='notes', note=note_id, **extra)

    @staticmethod
    def _raw_body(q) -> tuple[bytes, str]:
        raw = q.body.get('_raw') if isinstance(q.body, dict) else None
        if not raw:
            raise ValueError('send the file as the request body')
        return raw, str(q.body.get('_type') or '')

    # ---- signatures
    def signature_add(self, q):
        """The body is the picture (a drawn signature as PNG, or a photo or scan of one); ``?name=``."""
        data, _ = self._raw_body(q)
        item = self._notes().signatures.add(data, urllib.parse.unquote(q.q('name', '')))
        self.engine.events.publish('organizer.changed', kind='signatures')
        return item

    def signature_delete(self, q):
        if not self._notes().signatures.delete(q.params['sid']):
            raise KeyError('no such signature')
        self.engine.events.publish('organizer.changed', kind='signatures')
        return {'deleted': True}

    # ---- import, read, replace
    def notes_import(self, q):
        """The request body is the file. ``?name=`` its file name, ``?project=``, ``?as=file`` keeps a Markdown or
        text file as a file (otherwise it becomes a note you can edit)."""
        from ..organizer.notefiles import clean_name, decode_text, text_kind
        data, _ = self._raw_body(q)
        name = clean_name(urllib.parse.unquote(q.q('name', 'file')))
        fields = {'project': q.q('project', ''), 'tags': q.q('tags', '')}
        kind = None if q.q('as') == 'file' else text_kind(name, data)
        if kind:
            note = self.org_call(lambda o: o.notes.create(dict(fields, kind=kind, body=decode_text(data),
                                                                title=name.rsplit('.', 1)[0] or name)))
        else:
            note = self._notes().add_file(name, data, fields)
        self._changed_note(note['id'])
        return note

    def notes_file(self, q):
        note = self._notes().raw(q.params['id'])
        if note.get('kind') != 'file':
            body = str(note.get('body') or '')
            ext = '.txt' if note.get('kind') == 'txt' else '.md'
            return 200, body.encode('utf8'), ('text/plain' if ext == '.txt' else 'text/markdown') + '; charset=utf-8'
        meta = note.get('file') or {}
        data = self._notes().files.read(q.params['id'])
        mime = meta.get('mime') or 'application/octet-stream'
        if mime.startswith('text/') or mime in ('image/svg+xml', 'text/html'):
            mime = 'text/plain; charset=utf-8' if mime != 'image/svg+xml' else mime   # never run as a page
        return 200, data, mime

    def notes_file_replace(self, q):
        """A new version of the file (for example a page the reader drew itself); the old one stays for Undo."""
        data, _ = self._raw_body(q)
        name = q.q('name', '') or None
        note = self._notes().replace_file(q.params['id'], data, name, keep_highlights=q.q('highlights', '1') != '0')
        self._changed_note(note['id'])
        return note

    def notes_undo(self, q):
        note = self._notes().undo_file(q.params['id'])
        self._changed_note(note['id'])
        return note

    def notes_text(self, q):
        note = self._notes().raw(q.params['id'])
        limit = max(1000, min(int(q.q('max', '200000') or 200000), 400_000))
        text = self._notes().files.text(note['id']) if note.get('kind') == 'file' else str(note.get('body') or '')
        return {'text': text[:limit], 'truncated': len(text) > limit, 'chars': len(text)}

    # ---- highlights and the reading position (merged on the engine: no conflicts)
    def notes_highlights(self, q):
        body = q.body if isinstance(q.body, dict) else {}
        items = self._notes().highlights(q.params['id'], add=body.get('add'), remove=body.get('remove'),
                                         change=body.get('change'))
        self._changed_note(q.params['id'], highlights=True)
        return {'highlights': items}

    def notes_position(self, q):
        pos = self._notes().set_position(q.params['id'], q.body if isinstance(q.body, dict) else {})
        self.engine.events.publish('notes.position', note=q.params['id'], position=pos,
                                   device=(q.device or {}).get('id', ''))
        return pos

    # ---- tools
    def notes_tools(self, q):
        from .. import doctools
        return {'tools': doctools.describe(), 'available': doctools.available()}

    def _apply(self, note: dict, result: dict, op: str) -> dict:
        """Store what a tool made: the same note changed (Undo keeps the old file) or new notes next to it."""
        store = self._notes()
        out = {'text': result.get('text', ''), 'created': [], 'note': None}
        files = result.get('files') or []
        fields = {'project': note.get('project', ''), 'tags': note.get('tags') or []}
        if result.get('in_place') and len(files) == 1 and note.get('kind') == 'file':
            name, data = files[0]
            out['note'] = store.replace_file(note['id'], data, name,
                                             keep_highlights=op not in ('pdf.keep', 'pdf.delete', 'pdf.reverse'))
            self._changed_note(note['id'])
        else:
            for name, data in files:
                created = store.add_file(name, data, dict(fields))
                out['created'].append(created)
                self._changed_note(created['id'])
        if op == 'pdf.text' and result.get('text'):
            created = self.org_call(lambda o: o.notes.create(dict(fields, kind='txt', body=result['text'],
                                                                  title=f"{note.get('title', 'PDF')} (text)")))
            out['created'].append(created)
            out['text'] = ''
            self._changed_note(created['id'])
        return out

    def notes_tool(self, q):
        """``{op, args, others: [note ids], as_new}``: one operation on this note's file (see GET /notes/tools)."""
        from .. import doctools
        body = q.body if isinstance(q.body, dict) else {}
        op = str(body.get('op') or '')
        note = self._notes().raw(q.params['id'])
        args = dict(body.get('args') or {})
        if body.get('as_new'):
            args['as_new'] = True
        if note.get('kind') == 'file':
            data, name = self._notes().files.read(note['id']), (note.get('file') or {}).get('name', 'file')
        else:
            data = str(note.get('body') or '').encode('utf8')
            name = (note.get('title') or 'Note') + ('.txt' if note.get('kind') == 'txt' else '.md')
        if op == 'pdf.annotate' and 'highlights' not in args:
            args['highlights'] = note.get('highlights') or []
        if op == 'pdf.sign':                         # 0.16: the signatures by id → their pictures
            placed = []
            for pl in args.get('placements') or []:
                try:
                    png = self._notes().signatures.image(str(pl.get('signature') or ''))
                except KeyError:
                    raise ApiError(400, 'choose one of your signatures')
                placed.append(dict(pl, png=png))
            args['placements'] = placed
        others = [self._notes().files.read(str(i)) for i in body.get('others') or []]
        try:
            result = doctools.run(op, data, name, args, others)
        except doctools.ToolError as exc:
            raise ApiError(400, str(exc))
        return self._apply(note, result, op)

    def notes_merge(self, q):
        """``{ids: [...]}``: PDFs merged (or pictures put into one PDF) as a new note, in the order given."""
        from .. import doctools
        ids = [str(i) for i in (q.get('ids') or [])]
        if len(ids) < 2:
            raise ValueError('choose at least two notes')
        notes = [self._notes().raw(i) for i in ids]
        datas = [self._notes().files.read(i) for i in ids]
        first = notes[0]
        name = (first.get('file') or {}).get('name', 'merged.pdf')
        op = 'pdf.merge' if all((n.get('file') or {}).get('mime') == 'application/pdf' for n in notes) else 'image.pdf'
        try:
            result = doctools.run(op, datas[0], name, {}, datas[1:])
        except doctools.ToolError as exc:
            raise ApiError(400, str(exc))
        return self._apply(first, result, op)

    # ---- 0.22: notes → prompt
    PROMPT_BRIEF = (
        'Turn the notes below into one clear, well-structured prompt for an AI assistant. The notes may be long, '
        'dictated, repetitive or out of order.\n\n'
        'Write the prompt so that it can be sent as it is:\n'
        '- start with the goal in one or two sentences;\n'
        '- then the context the assistant needs (only what the notes say: invent nothing);\n'
        '- then the task as numbered steps or requirements, in a sensible order;\n'
        '- then constraints, preferences and what to avoid;\n'
        '- then the expected result and its format;\n'
        '- end with "Open questions" only if the notes leave something essential undecided.\n'
        'Keep every concrete detail (names, numbers, file names, deadlines). Write in the language of the notes. '
        'Use plain Markdown headings. Answer with the prompt only: no introduction, no comment, no code fence '
        'around it. Do not carry out the task, use no tool and change no file.')

    def notes_prompt(self, q):
        """``{backend, text, style}``: ask the chosen model to rewrite the note (or ``text``, e.g. a selection) as
        a structured prompt. The work runs as a short chat of its own, so every kind of model can do it and its
        usage is counted like any other; ``GET …/notes/prompt/{job}`` gives the result. Returns ``{job}``."""
        body = q.body if isinstance(q.body, dict) else {}
        note = self._notes().raw(q.params['id'])
        text = str(body.get('text') or '').strip()
        if not text:
            text = (self._notes().files.text(note['id']) if note.get('kind') == 'file'
                    else str(note.get('body') or '')).strip()
        if not text:
            raise ValueError('this note is empty: write or dictate something first')
        cut = text[:CONTEXT_CHARS]
        backend = str(body.get('backend') or 'auto')
        extra = str(body.get('style') or '').strip()[:600]
        message = (self.PROMPT_BRIEF + ('\n\nAlso: ' + extra if extra else '') +
                   f"\n\nTitle of the notes: {note.get('title') or 'Untitled'}\n\nNotes:\n\"\"\"\n{cut}\n\"\"\"" +
                   ('\n\n(The notes were cut here: they are longer.)' if len(text) > CONTEXT_CHARS else ''))

        def go():
            store = self.engine.store
            if backend != 'auto' and not any(b.get('key') == backend for b in self.engine.backends):
                raise ValueError('this model is not available now: pick another one')
            chat = store.new_chat(project='', backend=backend, title='Prompt from: ' + (note.get('title') or 'a note')[:60])
            chat.update(archived=True, helper='notes-prompt', note=note['id'])          # not in the chat list
            store.save_chat(chat)
            run = self.engine.run_for(chat['id'])
            meta = {'display': 'Write a prompt from my notes', 'prompt': message, 'note': note['id']}
            if not run.send('Write a prompt from my notes', backend, meta=meta):
                raise RuntimeError('the model could not be started')
            return {'job': chat['id'], 'run': run.snapshot()}
        return self.call(go)

    def notes_prompt_result(self, q):
        """``{state: 'running' | 'done' | 'error' | 'asking', text, model, backend, error}``. The helper chat is
        removed once its result was read."""
        cid = q.params['job']

        def get():
            store = self.engine.store
            chat = store.get_chat(cid)
            if chat is None or chat.get('helper') != 'notes-prompt':
                raise KeyError('no such prompt job')
            run = self.engine.runs.get(cid)
            state = run.state if run is not None else 'done'
            snap = run.snapshot() if run is not None else {}
            if run is not None and (run.busy or state in ('queued', 'running')):
                return {'state': 'running', 'text': snap.get('partial', ''), 'info': snap.get('info', '')}
            if state == 'approval' or snap.get('approvals') or snap.get('route') or snap.get('budget'):
                return {'state': 'asking', 'chat': cid, 'text': '',
                        'error': 'The model asks for an answer before it goes on: open its chat to reply.'}
            answers = [m for m in chat.get('messages') or [] if m.get('role') == 'assistant' and m.get('content')]
            text = _strip_fence(answers[-1]['content']) if answers else ''
            out = {'state': 'done' if text else 'error', 'text': text, 'model': (answers[-1].get('model') if answers else '') or
                   snap.get('model', ''), 'backend': snap.get('backend') or chat.get('backend', ''),
                   'error': '' if text else (snap.get('error') or 'The model gave no answer.')}
            if run is not None:
                run.shutdown()
                self.engine.runs.pop(cid, None)
            store.delete_chat(cid)
            self.engine.chats_changed(cid)
            return out
        return self.call(get)

    def notes_prompt_cancel(self, q):
        cid = q.params['job']

        def stop():
            chat = self.engine.store.get_chat(cid)
            if chat is None or chat.get('helper') != 'notes-prompt':
                raise KeyError('no such prompt job')
            run = self.engine.runs.get(cid)
            if run is not None:
                try:
                    run.stop()
                except Exception:
                    pass
                run.shutdown()
                self.engine.runs.pop(cid, None)
            self.engine.store.delete_chat(cid)
            self.engine.chats_changed(cid)
            return {'cancelled': cid}
        return self.call(stop)

    # ---- Ask Mona about a note, a page or a passage
    def notes_ask(self, q):
        """``{question, selection, page, action}``: a message to Mona in the note's own chat (made the first time),
        with the note's text, the passage and how to change the file. Returns ``{chat, run}``."""
        body = q.body if isinstance(q.body, dict) else {}
        note = self._notes().raw(q.params['id'])
        question = str(body.get('question') or '').strip()
        selection = str(body.get('selection') or '').strip()[:8000]
        if not question:
            raise ValueError('ask something')
        if note.get('kind') == 'file':
            text = self._notes().files.text(note['id'])
            meta = note.get('file') or {}
            what = f"the file \"{meta.get('name', '')}\" ({meta.get('mime', '')})"
        else:
            text = str(note.get('body') or '')
            what = 'a ' + ('plain-text' if note.get('kind') == 'txt' else 'Markdown') + ' note'
        lines = [f"The user is reading the note \"{note.get('title', '')}\" in Mona's Notes: {what}. "
                 f"Its note id is {note['id']}.",
                 "To change it (compress, rotate, delete or extract pages, convert, write a summary as a new note …) "
                 "use the mona-notes tools when you have them, or the command line: "
                 f"python -m agent_hub.notes_tools --help. Say what you changed; the user can undo a change in Notes."]
        if body.get('page'):
            lines.append(f"They are on page {int(body['page'])}.")
        if selection:
            lines.append('They selected this passage:\n"""\n' + selection + '\n"""')
        if text:
            cut = text[:CONTEXT_CHARS]
            lines.append('Text of the note' + (' (the beginning)' if len(text) > CONTEXT_CHARS else '') +
                         ':\n"""\n' + cut + '\n"""')
        else:
            lines.append('No text could be read from it (a picture or a scan): open the file with your tools if '
                         'you can, or say what you would need.')
        context = '\n\n'.join(lines)

        def go():
            store = self.engine.store
            chat_id = note.get('chat') or ''
            if not chat_id or store.get_chat(chat_id) is None:
                chat = store.new_chat(project=note.get('project', ''), backend='auto',
                                      title='About ' + (note.get('title') or 'a note')[:60])
                chat_id = chat['id']
                self.engine.organizer.notes.update(note['id'], {'chat': chat_id})
                self.engine.chats_changed(chat_id)
            run = self.engine.run_for(chat_id)
            if run.state == 'interrupted':
                run.set_state('idle')
            meta = {'display': question, 'prompt': context + '\n\n' + question, 'note': note['id']}
            chat = store.get_chat(chat_id)
            if not run.send(question, str(chat.get('backend') or 'auto'), meta=meta):
                raise RuntimeError('Mona is still answering in this note\'s chat: wait a moment or stop it')
            return {'chat': chat_id, 'run': run.snapshot()}
        out = self.call(go)
        self._changed_note(note['id'])
        return out



def _strip_fence(text: str) -> str:
    """A prompt a model wrapped in one code fence after all, without the fence."""
    import re
    text = str(text or '').strip()
    m = re.fullmatch(r'```[a-zA-Z]*\n(.*?)\n```', text, flags=re.S)
    return (m.group(1) if m else text).strip()
