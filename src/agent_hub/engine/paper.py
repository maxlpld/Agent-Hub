"""Purrview inside the engine: hooks that connect ``agent_hub.newspaper`` to the engine, and the routes of
``/api/v1/newspaper/…`` plus the Magic Mirror feed (documented in docs/API.md and docs/NEWSPAPER.md).

The newspaper's work (collecting, downloading, writing, rendering, printing) runs in its own threads, never on the
engine loop; engine state (chats, usage, events) is changed on the loop.
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from pathlib import Path

from .server import ApiError


class EngineHooks:
    def __init__(self, engine):
        self.engine = engine

    def backends(self):
        return [dict(b) for b in list(self.engine.backends)]

    def ai_conf(self):
        return dict(self.engine.ai_conf or {})

    def limits(self, group):
        try:
            return self.engine.limits.get(group)
        except Exception:
            return None

    def api_key(self, backend):
        from .. import settings_store as ss
        from ..agents.security import CredentialStore
        conn = backend.get('connection') or {}
        if conn.get('id'):
            return ss.api_key(conn)
        return CredentialStore().get(backend.get('provider', '')) if backend.get('provider') else ''

    def record_usage(self, row):
        """The edition's tokens in the usage figures, as the account "Purrview"."""
        usage = {k: row.get(k) for k in ('input_tokens', 'output_tokens', 'cached_tokens', 'cache_write_tokens',
                                         'cost_usd', 'source') if row.get(k) is not None}

        def go():
            self.engine.ledger.record(chat='', project='', backend=row.get('backend', ''), group=row.get('group', ''),
                                      account='Purrview', model=row.get('model', ''), usage=usage,
                                      mode='daily-paper')
            self.engine.events.publish('usage.changed')
        self.engine.loop.call_soon(go)

    def notify(self, kind, title, text, **data):
        self.engine.loop.call_soon(lambda: self.engine.notify(kind, title, text, **data))

    def publish(self, event, **payload):
        self.engine.events.publish(event, **payload)

    def client(self, contact):
        from ..newspaper import net
        return net.Client(contact)

    def now(self):
        return dt.datetime.now()

    def consensus_ready(self):
        try:
            from ..research import consensus, tools
            return bool(tools.consensus_enabled(dict(self.engine.conf or {})) and consensus.signed_in())
        except Exception:
            return False

    def consensus(self, query):
        """0.19: Consensus' answer for Purrview, when the user is signed in to it (Settings › Research sources)."""
        try:
            from ..research import consensus, tools
            if not tools.consensus_enabled(dict(self.engine.conf or {})) or not consensus.signed_in():
                return ''
            return consensus.search(str(query)[:300])
        except Exception:
            return ''

    def create_chat(self, title, summary, context):
        """A new chat in "Research & literature" (General when that project was removed): the stored presentation
        as the first message and the extracted text as a file waiting in the composer (no new download)."""
        eng = self.engine
        safe = ''.join(c for c in title if c.isalnum() or c in ' -_')[:60].strip() or 'paper'
        meta = eng.files.save(f'{safe} (Purrview).md',
                              ('# ' + title + '\n\n' + summary + '\n\n## Extracted text\n\n' + context).encode('utf8'),
                              source='daily-paper')

        def make():
            project = 'research' if eng.store.project('research') else ''
            chat = eng.store.new_chat(project=project, backend=eng.conf.get('default_backend', 'auto'), title=title)
            eng.store.add_message(chat['id'], 'assistant', 'From Purrview (stored presentation, not a new '
                                  'summary):\n\n' + summary, kind='daily-paper')
            from .. import files as filemod
            eng.store.set_meta(chat['id'], context_files=[filemod.public_meta(meta)])
            eng.chats_changed(chat['id'])
            return chat['id']
        chat_id = eng.call(make)
        from .. import files as filemod
        return {'chat': chat_id, 'title': title, 'files': [filemod.public_meta(meta)]}

    def chat_texts(self, projects):
        eng = self.engine
        since = time.time() - 14 * 86400

        def collect():
            out = []
            for pid in projects:
                for c in eng.store.chats(project=pid)[:30]:
                    full = eng.store.get_chat(c['id']) or {}
                    out += [m.get('display') or m.get('content', '') for m in full.get('messages') or []
                            if m.get('role') == 'user' and m.get('ts', 0) >= since]
            return out
        return eng.call(collect)


    def install_skills(self, skills):
        """The research crew's skills, written into the engine's skill library (0.9.2)."""
        lib = getattr(self.engine, 'skills', None)
        if lib is None:
            return []
        return lib.install_builtin(skills, source='Agent Hub research crew (Purrview)')


def service(engine):
    """The engine's one Newspaper (created on first use)."""
    paper = getattr(engine, '_newspaper', None)
    if paper is None:
        from ..newspaper.job import Newspaper
        paper = engine._newspaper = Newspaper(Path(engine.root), EngineHooks(engine))
    return paper


class Ticking:
    """Runs ``Newspaper.tick`` off the engine loop, one at a time (called from the 30 s ticker)."""

    def __init__(self, engine):
        self.engine = engine
        self.thread = None

    def __call__(self):
        if self.thread is not None and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._go, daemon=True, name='daily-paper-tick')
        self.thread.start()

    def _go(self):
        try:
            service(self.engine).tick()
        except Exception:
            import traceback
            traceback.print_exc()


class NewspaperRoutes:
    """Mixed into ``engine.api.Api``."""

    def newspaper_routes(self, r):
        base = '/api/v1/newspaper'
        art = base + '/editions/{id}/articles/{article}'
        r('GET', base + '/status', lambda q: self.paper.status())
        r('GET', base + '/check', lambda q: {'checks': self.paper.check()})
        r('GET', base + '/editions', lambda q: {'editions': self.paper.editions(), 'unread': self.paper.store.unread()})
        r('GET', base + '/editions/{id}', lambda q: self.paper.edition(q.params['id'], mark_read=q.q('read') == '1'))
        r('GET', base + '/editions/{id}/html', self.np_html)
        r('GET', base + '/editions/{id}/pdf', self.np_pdf)
        r('POST', base + '/editions/{id}/print', self.np_print)
        r('POST', base + '/run', self.np_run)
        r('POST', art + '/rate', self.np_rate)
        r('POST', art + '/tag', lambda q: self.paper.rate(q.params['id'], q.params['article'],
                                                          tags=list(q.get('tags') or [])))
        r('POST', art + '/comment', self.np_comment)
        r('POST', art + '/star', lambda q: self.paper.star(q.params['id'], q.params['article'], bool(q.get('star', True))))
        r('POST', art + '/fulltext', lambda q: self.paper.get_full_text(q.params['id'], q.params['article']))
        r('POST', art + '/upload', self.np_upload)
        r('GET', art + '/pdf', self.np_article_pdf)
        r('POST', art + '/write', lambda q: self.paper.write_now(q.params['id'], q.params['article']))   # 0.16
        r('GET', art + '/figure/{n}', self.np_figure)
        r('POST', art + '/discuss', lambda q: self.paper.discuss(q.params['id'], q.params['article']))
        r('GET', base + '/printers', lambda q: self._np_printers())
        r('POST', base + '/printers/test', self.np_test_page)
        r('POST', base + '/print-device', self.np_print_device)
        # 0.14: Settings › Purrview › Printing: what works, what is missing, and the buttons to try it
        r('GET', base + '/printing/check', lambda q: self._np_check())
        r('POST', base + '/printing/repair', self.np_repair)
        r('GET', base + '/printing/test-pdf', self.np_test_pdf)
        r('POST', base + '/printing/print-latest', lambda q: self.paper.print_latest(str(q.get('where') or '')))
        r('GET', base + '/settings', lambda q: self.paper.public_settings())
        r('PUT', base + '/settings', self.np_put_settings)
        r('POST', base + '/library/signin', self.np_library_signin)
        r('POST', base + '/library/session', self.np_library_session)
        r('GET', base + '/library/status', self.np_library_status)
        r('POST', base + '/library/test', self.np_library_test)
        r('GET', base + '/notes', lambda q: {'notes': self.paper.feedback.notes(),
                                             'comments': len(self.paper.feedback.comments())})
        r('PUT', base + '/notes', lambda q: {'notes': self.paper.feedback.set_notes(str(q.get('notes', '')))})
        r('POST', base + '/notes/regenerate', lambda q: {'notes': self.paper.regenerate_notes()})
        # the research crew (0.9.2): agents that practise on every edition
        r('GET', base + '/crew', lambda q: self.paper.crew_summary())
        r('POST', base + '/crew/learn', lambda q: self.paper.learn_all())
        r('POST', base + '/crew/reflect', lambda q: {'practice_notes': self.paper.reflect_now()})
        r('PUT', base + '/crew/notes', self.np_crew_notes)
        r('POST', base + '/crew/forget', self.np_crew_forget)
        r('POST', base + '/feed/token', self.np_feed_token)
        r('GET', base + '/suggestions', lambda q: {'suggestions': [s for s in self.paper.suggestions.items()
                                                                   if s['state'] == 'open']})
        r('POST', base + '/suggestions/{id}', lambda q: self.paper.suggestions.answer(
            q.params['id'], bool(q.get('accept')), self.paper.root))

    @property
    def paper(self):
        return service(self.engine)

    # ---- editions
    def np_crew_notes(self, q):
        notes = self.paper.crew.set_practice_notes(str(q.get('notes', '')))
        self.paper.refresh_crew()
        return {'practice_notes': notes}

    def np_crew_forget(self, q):
        if q.get('confirm') is not True:
            raise ApiError(400, 'send {"confirm": true} to start the practice again')
        self.paper.crew.forget()
        self.paper.refresh_crew()
        return {'ok': True}

    def np_html(self, q):
        from ..newspaper import render
        e = self.paper.edition(q.params['id'])
        path = self.paper.store.edition_dir(e['id']) / 'edition.html'
        data = path.read_bytes() if path.is_file() else render.html_edition(e).encode('utf8')
        return 200, data, 'text/html; charset=utf-8'

    def np_pdf(self, q):
        eid = self.paper.store.edition(q.params['id'])['id']
        path = self.paper.store.edition_dir(eid) / 'print.pdf'
        if not path.is_file() or q.q('fresh') == '1':
            try:
                path = self.paper.print_pdf(eid)
            except RuntimeError as exc:
                raise ApiError(409, str(exc))
        return 200, path.read_bytes(), 'application/pdf'

    def np_print(self, q):
        try:
            return self.paper.print_edition(self.paper.store.edition(q.params['id'])['id'], str(q.get('where') or ''))
        except RuntimeError as exc:
            raise ApiError(409, str(exc))

    def np_run(self, q):
        return {'edition': self.paper.start(scheduled=False)}

    # ---- articles
    def np_rate(self, q):
        fields = {k: int(q.get(k)) for k in ('quality', 'relevance') if q.get(k) is not None}
        if not fields:
            raise ValueError('give quality and/or relevance (1-5)')
        return self.paper.rate(q.params['id'], q.params['article'], **fields)

    def np_comment(self, q):
        text = str(q.get('text', '')).strip()
        if not text:
            raise ValueError('empty comment')
        return self.paper.rate(q.params['id'], q.params['article'], comment=text)

    def np_upload(self, q):
        raw = q.body.get('_raw') if isinstance(q.body, dict) else None
        if not raw:
            raise ValueError('send the PDF as the request body')
        return self.paper.upload_pdf(q.params['id'], q.params['article'], raw)

    def np_article_pdf(self, q):
        found = self.paper.open_pdf(q.params['id'], q.params['article'])
        if found.get('path') and q.q('url') != '1':
            return 200, Path(found['path']).read_bytes(), 'application/pdf'
        return found if found.get('url') else {'file': True}

    def np_figure(self, q):
        """0.16: one figure of an article (cut from its PDF), PNG; 404 when there is no picture of it."""
        a = self.paper.article(q.params['id'], q.params['article'])
        try:
            index = int(q.params['n'])
        except ValueError:
            raise KeyError('no such figure')
        png = self.paper.figure_png(q.params['id'], a, index)
        if not png:
            raise KeyError('no picture of this figure')
        return 200, png, 'image/png'

    # ---- printing
    def _np_printers(self):
        from ..newspaper import printing, render
        out = printing.list_printers()
        out['renderer'] = render.renderer_name()
        out['devices'] = self.paper.devices.online()
        return out

    def np_test_page(self, q):
        from ..newspaper import printing
        return printing.test_page(self.paper.conf)

    def _np_check(self):
        from ..newspaper import printing
        out = printing.check(self.paper.conf)
        state = self.paper.store.state()
        out['last_ok'] = state.get('last_print_ok') or ({k: v for k, v in (state.get('last_print') or {}).items()}
                                                        if (state.get('last_print') or {}).get('ok') else None)
        out['last_error'] = state.get('last_print_error')
        out['devices'] = self.paper.devices.online()
        out['system_fix'] = self._np_system_fix(out)
        return out

    def _np_system_fix(self, found: dict) -> str:
        """What only an administrator can do (system packages), for where Mona runs."""
        from ..newspaper import printing
        needs_libs = bool(found.get('weasyprint_error')) and 'system libraries' in found.get('weasyprint_error', '')
        needs_cups = not found.get('cups_client') or not found.get('cups_server')
        if not (needs_libs or needs_cups):
            return ''
        if found.get('deployment') == 'container':
            return printing.DOCKER_FIX + (' Then install CUPS on the server if it is not there: sudo apt install cups.'
                                          if needs_cups else '')
        if found.get('platform', '').startswith('linux'):
            pkgs = (['cups', 'cups-client'] if needs_cups else []) + \
                (['libpango-1.0-0', 'libpangoft2-1.0-0', 'libharfbuzz-subset0', 'fonts-dejavu-core'] if needs_libs else [])
            return 'On this computer: sudo apt install ' + ' '.join(pkgs)
        if found.get('platform') == 'darwin' and needs_libs:
            return 'On this Mac: brew install pango (WeasyPrint uses it).'
        return ''

    def np_repair(self, q):
        """Installs the missing Python parts (WeasyPrint, PyMuPDF, pypdf) into Mona's own extras folder."""
        from .. import extras
        res = extras.install('newspaper')
        return dict(res, check=self._np_check())

    def np_test_pdf(self, q):
        from ..newspaper import render
        try:
            return 200, render.test_pdf(self.paper.conf.get('paper', 'A4')), 'application/pdf'
        except Exception as exc:
            raise ValueError(str(exc) if 'renderer' in str(exc).lower() else 'The PDF could not be made: ' + str(exc))

    def np_print_device(self, q):
        """A paired desktop app says it is online and can print (heartbeat, every minute)."""
        if not q.get('desktop'):
            raise ValueError('only the desktop app announces itself as a printing device')
        self.paper.devices.announce(q.device.get('id', ''), str(q.get('name') or q.device.get('name', '')),
                                    list(q.get('printers') or []))
        return {'ok': True, 'online': len(self.paper.devices.online())}

    # ---- settings, library, feed
    def np_put_settings(self, q):
        body = dict(q.body or {})
        conf = self.paper.save_settings(body)
        self.engine.events.publish('newspaper.settings')
        return dict(self.paper.public_settings(), saved=sorted(k for k in conf))

    def np_library_signin(self, q):
        """Where to sign in: the proxy's login page (the app opens it in a window; the session cookie comes back
        through ``/library/session``)."""
        import urllib.parse
        conf = self.paper.conf
        prefix = conf.get('library_proxy') or ''
        if not prefix:
            raise ValueError('set the proxy prefix first')
        parts = urllib.parse.urlsplit(prefix)
        return {'url': f'{parts.scheme}://{parts.netloc}/login', 'host': parts.netloc,
                'method': conf.get('library_signin', 'session')}

    def np_library_session(self, q):
        from ..newspaper import settings
        cookie = str(q.get('cookie', '')).strip()
        if len(cookie) > 8000:
            raise ValueError('that does not look like a session cookie')
        settings.secret_set('library_session', cookie)
        self.paper.store.update_state(library_session='ok' if cookie else 'none', library_notice_day='')
        return {'ok': True, 'has_library_session': bool(cookie)}

    def np_library_status(self, q):
        from ..newspaper import settings
        conf = self.paper.conf
        today = dt.date.today().isoformat()
        used = self.paper.store.library_count(today)
        return {'enabled': conf['library_enabled'], 'state': self.paper.store.state().get(
            'library_session', 'ok' if settings.secret_get('library_session') else 'none'),
            'has_library_session': bool(settings.secret_get('library_session')),
            'used_today': used, 'remaining': max(0, min(settings.LIBRARY_HARD_MAX, conf['library_daily_max']) - used)}

    def np_library_test(self, q):
        """Tries one DOI now: open access first, then the library (counts toward the daily maximum)."""
        from ..newspaper import fulltext, sources
        doi = sources.norm_doi(str(q.get('doi', '')))
        if not doi:
            raise ValueError('give a DOI such as 10.1234/abcd')
        conf = self.paper.conf
        client = self.paper.hooks.client(conf.get('contact_email', ''))
        p = sources.paper(doi=doi)
        oa = fulltext.fetch_open_access(dict(p), client, conf)
        if oa:
            return {'ok': True, 'via': 'open-access', 'source': oa['source']}
        lib = fulltext.Library(conf, self.paper.store, client, self.paper.hooks.notify)
        if not lib.enabled:
            return {'ok': False, 'via': '', 'reason': 'No open-access copy, and library access is off.'}
        try:
            got = lib.fetch(p)
        except fulltext.LibrarySignIn as exc:
            return {'ok': False, 'via': 'library', 'reason': 'Library sign-in needed: ' + str(exc), 'signin': True}
        return {'ok': bool(got), 'via': 'library' if got else '', 'reason': '' if got else
                'The library did not return a PDF for this DOI.'}

    def np_feed_token(self, q):
        return {'token': self.paper.regenerate_feed_token()}

    def feed(self, query: dict):
        """``GET /feed/daily-paper.rss?token=…`` (no device token: the feed's own token)."""
        from ..newspaper import feed, settings
        paper = self.paper
        if not paper.conf.get('feed_enabled'):
            return 404, b'{"error": "Purrview feed is off"}', 'application/json; charset=utf-8'
        if not feed.token_ok((query.get('token') or [''])[0], settings.secret_get('feed_token')):
            return 401, b'{"error": "wrong or missing feed token"}', 'application/json; charset=utf-8'
        editions = []
        for e in paper.editions()[:7]:
            if e.get('status') == 'ready':
                try:
                    editions.append(paper.store.edition(e['id']))
                except KeyError:
                    continue
        return 200, feed.rss(editions).encode('utf8'), 'application/rss+xml; charset=utf-8'
