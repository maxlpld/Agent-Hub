"""Purrview test helpers: recorded provider responses (generic sample data in tests/fixtures/newspaper), a fake
transport for ``newspaper.net.Client`` (no test touches the network), fake PDFs and a fake writing model."""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from pathlib import Path

FIX = Path(__file__).resolve().parent / 'fixtures' / 'newspaper'
EMPTY_ATOM = '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding='utf8')


def fake_pdf(pages: list[str]) -> bytes:
    """Starts like a PDF; ``fake_pages`` reads it back (installed over ``fulltext._pages`` in the tests)."""
    return b'%PDF-1.4\n%FAKE\n' + json.dumps(pages).encode('utf8')


def fake_pages(pdf: bytes) -> list[str]:
    return json.loads(pdf.split(b'%FAKE\n', 1)[1].decode('utf8'))


PAPER_PAGES = [
    'Coherent control of Topic A in System B\nAbstract\nWe report coherent control of Topic A.\n1 Introduction\n'
    'Topic A has been studied for years. Here we ask whether it can be controlled.\n',
    '2 Results\nThe coherence time is 12.5 ns at 4.2 K, three times longer than before.\nThe signal grows with '
    'a power of 1.5 between 2 K and 10 K.\nFigure 1. Coherence time versus temperature for System B.\n'
    'Figure 2. Pulse sequence used for the control.\n',
    '3 Discussion\nThe longer coherence suggests weaker coupling to the substrate.\n4 Conclusions\nControl of '
    'Topic A in System B is possible at 4.2 K.\nReferences\n[1] H. Classic, Foundations of Topic A, Review of '
    'Examples 3, 10 (2015), doi:10.5555/classic.2015.010\n[2] I. Prior, Early measurements of System B (2019)\n',
]


def article_json(invented: bool = True, read_next_title: str = 'Foundations of Topic A',
                 source_ref: str = 'Results') -> dict:
    results = [{'long': 'The coherence time reaches 12.5 ns at 4.2 K.', 'short': '12.5 ns at 4.2 K.',
                'source_ref': source_ref},
               {'long': 'The signal grows with a power of 1.5 between 2 K and 10 K.', 'short': 'Power law, 1.5.',
                'source_ref': 'p. 2'}]
    if invented:
        results.append({'long': 'The device works up to 77 K.', 'short': 'Works to 77 K.', 'source_ref': 'Results'})
    return {
        'tldr': {'long': 'Topic A in System B can be controlled coherently. Its coherence lasts 12.5 ns.',
                 'short': 'Topic A can be controlled.'},
        'question': {'long': 'Can Topic A be controlled coherently in System B?', 'short': 'Can it be controlled?'},
        'approach': {'long': 'Pulsed excitation of System B at 4.2 K.', 'short': 'Pulses at 4.2 K.'},
        'results': results,
        'key_figure': {'figure_index': 1, 'long': 'Look at how the coherence time falls as the temperature rises.',
                       'short': 'Coherence versus temperature.'},
        'why_it_matters': {'long': 'This could matter for your work on Topic A.', 'short': 'Relevant to Topic A.'},
        'limitations': [{'long': 'Only one sample was measured.', 'short': 'One sample.'}],
        'glossary': [{'term': 'Coherence time', 'long': 'How long a quantum state keeps its phase.',
                      'short': 'Phase lifetime.'}],
        'read_next': [{'title': read_next_title, 'doi': '10.5555/classic.2015.010' if 'Foundations' in read_next_title
                       else '10.5555/made.up.999', 'long': 'The basics.', 'short': 'Basics.'}],
    }


class FakeNet:
    """A transport for ``net.Client``: answers from the recorded fixtures; records every request."""

    def __init__(self, writer=None, library_ok=True):
        self.requests: list[dict] = []
        self.writer = writer or (lambda body: article_json())
        self.library_ok = library_ok
        self.pdf = fake_pdf(PAPER_PAGES)
        self.small_journals: set = set()
        self.by_doi: dict = {'results': []}

    def __call__(self, method, url, headers, data, timeout):
        self.requests.append({'method': method, 'url': url, 'headers': dict(headers), 'data': data})
        parts = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(parts.query)
        host, path = parts.netloc, parts.path
        if host == 'export.arxiv.org':
            sq = (q.get('search_query') or [''])[0]
            return 200, {}, (fixture('arxiv.xml') if sq.startswith('cat:') else EMPTY_ATOM).encode()
        if host == 'api.openalex.org':
            if path == '/sources':
                asked = (q.get('filter') or [''])[0]
                if asked.startswith('issn:'):                 # 0.19: the journals' figures (established or not)
                    rows = [{'display_name': 'Journal ' + i, 'issn_l': i, 'issn': [i], 'type': 'journal',
                             'summary_stats': {'h_index': 12 if i in self.small_journals else 300,
                                               '2yr_mean_citedness': 1.0}}
                            for i in asked[5:].split('|')]
                    return 200, {}, json.dumps({'results': rows}).encode()
                return 200, {}, json.dumps({'results': [{'issn_l': '1234-5678'}]}).encode()
            if (q.get('filter') or [''])[0].startswith('doi:'):
                return 200, {}, json.dumps(self.by_doi).encode()
            return 200, {}, fixture('openalex.json').encode()
        if host == 'api.crossref.org':
            if path == '/works':
                filt = (q.get('filter') or [''])[0]
                if filt.startswith('updates:'):
                    if filt.endswith('10.5555/journal.a.2026.004'):
                        return 200, {}, fixture('crossref_notice.json').encode()
                    return 200, {}, b'{"message": {"items": []}}'
                return 200, {}, fixture('crossref.json').encode()
            doi = urllib.parse.unquote(path[len('/works/'):])
            for it in json.loads(fixture('crossref.json'))['message']['items']:
                if it['DOI'] == doi:
                    return 200, {}, json.dumps({'message': it}).encode()
            return 404, {}, b'{}'
        if host == 'api.unpaywall.org':
            if path.endswith('10.5555/journal.a.2026.001'):
                return 200, {}, fixture('unpaywall.json').encode()
            return 404, {}, b'{}'
        if host == 'api.semanticscholar.org':
            return 200, {}, fixture('s2.json').encode()
        if host == 'arxiv.org' and path.startswith('/pdf/'):
            return 200, {'Content-Type': 'application/pdf'}, self.pdf
        if host == 'example.org' and path.endswith('.pdf'):
            return 200, {'Content-Type': 'application/pdf'}, self.pdf
        if host == 'library-proxy.example.edu':
            if headers.get('Cookie') and self.library_ok:
                return 200, {'Content-Type': 'application/pdf'}, self.pdf
            return 200, {'Content-Type': 'text/html'}, b'<html><form action="/login">Please login</form></html>'
        if host == 'api.example.org' and path.endswith('/chat/completions'):
            body = json.loads(data)
            out = self.writer(body)
            return 200, {}, json.dumps({'choices': [{'message': {'content': json.dumps(out)}}],
                                        'usage': {'prompt_tokens': 900, 'completion_tokens': 300}}).encode()
        if host == 'example.org':
            return 200, {'Content-Type': 'text/html'}, b'<html>landing page</html>'
        return 404, {}, b'not recorded'

    def urls(self, needle: str) -> list[str]:
        return [r['url'] for r in self.requests if needle in r['url']]


API_BACKEND = {'key': 'api:c1', 'kind': 'api', 'group': 'api', 'provider': 'openai', 'wire': 'openai',
               'model': 'gpt-4.1-mini', 'base': 'https://api.example.org/v1', 'label': 'Test API · gpt-4.1-mini'}
API_BACKEND_2 = dict(API_BACKEND, key='api:c2', label='Second key · gpt-4.1-mini')
LOCAL_BACKEND = {'key': 'ollama:small', 'kind': 'ollama', 'group': 'local', 'model': 'small',
                 'base': 'http://127.0.0.1:11434', 'label': 'Local · small'}
CLAUDE_BACKEND = {'key': 'claude-code', 'kind': 'claude-code', 'group': 'anthropic', 'label': 'Claude Code',
                  'executable': 'claude'}


def make_hooks(fake: FakeNet, backends=None, now=None, limits=None):
    from agent_hub.newspaper import job, net

    class H(job.Hooks):
        def __init__(self):
            self.usage, self.notes, self.events, self.chats = [], [], [], []
            self.clock = now or dt.datetime(2026, 12, 7, 3, 0, 30)

        def backends(self):
            return list(backends if backends is not None else [API_BACKEND])

        def api_key(self, backend):
            return 'test-key'

        def limits(self, group):
            return (limits or {}).get(group)

        def record_usage(self, row):
            self.usage.append(row)

        def notify(self, kind, title, text, **data):
            self.notes.append((kind, title, text, data))

        def publish(self, event, **payload):
            self.events.append((event, payload))

        def client(self, contact):
            return net.Client(contact, transport=fake, sleep=lambda s: None)

        def now(self):
            return self.clock

        def create_chat(self, title, summary, context):
            self.chats.append((title, summary, context))
            return {'chat': 'c1', 'title': title}

    return H()


SETTINGS = {'enabled': True, 'time': '03:00', 'arxiv_categories': ['physics.gen-ph'], 'journals': ['1234-5678'],
            'focus': 'coherent control of Topic A in System B', 'keywords': ['Topic A', 'System B'],
            'muted': ['Topic Z'], 'contact_email': 'reader@example.org', 'papers': 3, 'reading_minutes': 30}


def write_settings(root, **extra):
    from agent_hub.newspaper import settings
    return settings.save(root, dict(SETTINGS, **extra))


def fake_generated_pages(monkeypatch):
    from agent_hub.newspaper import fulltext
    monkeypatch.setattr(fulltext, '_pages', fake_pages)


def word_renderer():
    """``render(html, paper)`` returning a fake PDF whose page count grows with the amount of visible text."""
    def render(text, paper):
        visible = re.sub(r'<style>.*?</style>', '', text, flags=re.S)
        visible = re.sub(r'<[^>]+>', ' ', visible)
        n = len(visible.split())
        img = text.count('<img')
        pages = max(1, (n + 120 * img) // 160 + 1)
        return b'%PDF-1.4\n' + b'/Type /Page\n' * pages
    return render
