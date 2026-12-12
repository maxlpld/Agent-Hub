"""Routes of linked applications (0.18), mixed into ``engine.api.Api``. See :mod:`agent_hub.apps` and
docs/INTEGRATION_CONTRACT.md ("Linked applications")."""
from __future__ import annotations


class AppsRoutes:
    def apps_routes(self, r):
        b = '/api/v1/apps'
        r('GET', b, lambda q: {'apps': self.engine.apps.list()})
        r('GET', b + '/{app}', lambda q: self.engine.apps.describe(q.params['app']))
        r('PUT', b + '/{app}', self.app_register)
        r('DELETE', b + '/{app}', lambda q: {'removed': self.engine.apps.unregister(q.params['app'])})
        # synced folders
        r('GET', b + '/{app}/sync/{key}', lambda q: self.engine.apps.sync_manifest(q.params['app'], q.params['key']))
        r('GET', b + '/{app}/sync/{key}/file', lambda q: (200, self.engine.apps.sync_read(
            q.params['app'], q.params['key'], self._app_path(q)), 'application/octet-stream'))
        r('PUT', b + '/{app}/sync/{key}/file', self.app_sync_put)
        r('DELETE', b + '/{app}/sync/{key}/file', self.app_sync_delete)
        # live: what the user has open, requests from agents
        r('PUT', b + '/{app}/live', self.app_live)
        r('DELETE', b + '/{app}/live', self.app_closed)
        r('GET', b + '/{app}/requests', lambda q: {'requests': self.engine.apps.wait_requests(
            q.params['app'], float(q.q('wait', '25') or 25))})
        r('POST', b + '/{app}/requests/{rid}', lambda q: {'ok': self.engine.apps.answer(
            q.params['app'], q.params['rid'], (q.body or {}).get('message') or None,
            str((q.body or {}).get('summary') or ''))})
        # ask an open application from a page (e.g. LaTeX › From SPM Studio)
        r('POST', b + '/{app}/ask', self.app_ask)

    @staticmethod
    def _app_path(q) -> str:
        return q.q('path')                     # parse_qs decoded it already

    def app_register(self, q):
        result = self.engine.apps.register(q.params['app'], q.body or {})
        self.engine.events.publish('apps.changed', app=q.params['app'])
        return result

    def _synced(self, q, result):
        self.engine.events.publish('apps.files', app=q.params['app'], key=q.params['key'], path=self._app_path(q))
        return result

    def app_sync_put(self, q):
        raw = (q.body or {}).get('_raw', b'') if isinstance(q.body, dict) else b''
        return self._synced(q, self.engine.apps.sync_write(q.params['app'], q.params['key'], self._app_path(q),
                                                           raw or b''))

    def app_sync_delete(self, q):
        return self._synced(q, self.engine.apps.sync_delete(q.params['app'], q.params['key'], self._app_path(q)))

    def app_live(self, q):
        was = self.engine.apps.is_live(q.params['app'])
        result = self.engine.apps.report(q.params['app'], (q.body or {}).get('state') or {})
        if not was:
            self.engine.events.publish('apps.changed', app=q.params['app'])
        return result

    def app_closed(self, q):
        self.engine.apps.closed(q.params['app'])
        self.engine.events.publish('apps.changed', app=q.params['app'])
        return {'ok': True}

    def app_ask(self, q):
        """A page asks an open application for something (``{"request": {...}}``); waits up to 60 s for the answer."""
        import threading
        app = q.params['app']
        if not self.engine.apps.is_live(app):
            raise RuntimeError(((self.engine.apps.info(app) or {}).get('name') or app) + ' is not open')
        box, done = {}, threading.Event()

        def answered(message, summary=''):
            box.update(message=message, summary=summary)
            done.set()
        self.engine.apps.ask(app, {'kind': 'action', 'request': (q.body or {}).get('request') or {}}, answered)
        if not done.wait(60):
            raise TimeoutError('no answer from the application')
        return box
