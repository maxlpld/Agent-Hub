"""Purrview 0.19: papers are read, not their abstracts. Only published work from established journals; the whole
paper and pictures of its figures go to the writer; a fact checker reads the source again and corrects the article;
a paper that cannot be read in full gives way to one that can; Consensus (when signed in) finds papers and gives
each article its context; a hardly used weekly window no longer keeps Claude Code or Codex from writing."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from newspaper_helpers import (API_BACKEND, CLAUDE_BACKEND, FakeNet, PAPER_PAGES, article_json, fake_generated_pages,
                               make_hooks, write_settings)


@pytest.fixture
def root(tmp_path):
    return tmp_path / 'hub'


def _paper(root, monkeypatch, backends=None, writer=None, hooks_extra=None, **extra):
    from agent_hub.newspaper import job
    fake_generated_pages(monkeypatch)
    write_settings(root, **extra)
    fake = FakeNet(writer=writer)
    hooks = make_hooks(fake, backends)
    for name, fn in (hooks_extra or {}).items():
        setattr(hooks, name, fn)
    return job.Newspaper(root, hooks), hooks, fake


# ------------------------------------------------------------------ what is presented
def test_preprints_are_left_out_and_published_arxiv_entries_stay():
    from agent_hub.newspaper import sources
    pre = sources.paper(title='A preprint', arxiv='2612.00001', venue='arXiv', kind='preprint', sources=['arxiv'])
    own_doi = sources.paper(title='A preprint with its arXiv DOI', doi='10.48550/arXiv.2612.00002', venue='arXiv',
                            kind='preprint', sources=['arxiv'])
    journal = sources.paper(title='Published', doi='10.5555/j.1', venue='Journal of Examples', sources=['crossref'])
    arxiv_published = sources.paper(title='On arXiv, published', arxiv='2612.00003', doi='10.5555/j.2',
                                    venue='arXiv', kind='preprint', sources=['arxiv'])
    repo = sources.paper(title='In a repository', doi='10.5555/j.3', venue='bioRxiv', kind='preprint',
                         sources=['openalex'])
    assert [sources.is_published(p) for p in (pre, own_doi, journal, arxiv_published, repo)] == \
        [False, False, True, True, False]


def test_only_established_journals_or_the_ones_the_user_listed(root):
    from agent_hub.newspaper import net, quality, sources, store
    conf = write_settings(root, journals=['1111-1111'])
    fake = FakeNet()
    fake.small_journals = {'1111-1111', '2222-2222'}
    client = net.Client('reader@example.org', transport=fake, sleep=lambda s: None)
    papers = [sources.paper(title='Big journal', doi='10.5555/a', issn=['9999-9999']),
              sources.paper(title='Small journal', doi='10.5555/b', issn=['2222-2222']),
              sources.paper(title='Small but listed by the user', doi='10.5555/c', issn=['1111-1111']),
              sources.paper(title='No journal known', doi='10.5555/none')]
    st = store.Store(root)
    monkey_listed = {'1111-1111'}
    stats = quality.journal_stats(['9999-9999', '2222-2222', '1111-1111'], client, conf, st)
    assert [quality.verdict(p, stats, conf, monkey_listed)[0] for p in papers] == [True, False, True, False]
    asked = len(fake.urls('/sources'))
    quality.journal_stats(['9999-9999', '2222-2222'], client, conf, st)            # kept for 30 days: no new request
    assert len(fake.urls('/sources')) == asked
    assert quality.established(papers, client, dict(conf, journal_quality='any'), st)[0] == papers


def test_the_whole_paper_reaches_the_writer_not_a_selection():
    from agent_hub.newspaper import fulltext
    pages = ['A letter without section headings\nWe measure the gap of System B.\n' + 'Text of the first page. ' * 80,
             'The gap is 3.2 meV at 1.5 K.\nFigure 1. The gap versus temperature.\n' + 'More results follow. ' * 80,
             'Acknowledgments\nWe thank everyone.\nReferences\n[1] A. Author, Title (2020)\n']
    info = fulltext.analyse(pages)
    old = fulltext.condense(info, 'The abstract.', 8000)
    new = fulltext.full_source(info, 'The abstract.', 24000)
    assert '3.2 meV' not in old                       # what 0.18 sent: the abstract and the captions
    assert '3.2 meV' in new and '[p. 2]' in new and 'A. Author, Title' not in new and '[p. 2, Figure 1]' in new
    short = fulltext.full_source(info, 'The abstract.', 300)
    assert len(short) < len(new) and 'We thank everyone' not in short and '[p. 2, Figure 1]' in short
    assert fulltext.readable(info) and not fulltext.readable(fulltext.analyse(['Preview\nAbstract\nOnly this.']))


def test_a_journal_page_that_names_its_pdf_is_an_open_access_route():
    from agent_hub.newspaper import fulltext
    page = b'<html><head><meta name="citation_pdf_url" content="/articles/x.pdf"></head></html>'
    assert fulltext.pdf_link(page, 'https://journal.example.org/articles/x') == 'https://journal.example.org/articles/x.pdf'
    assert fulltext.pdf_link(b'<html>login</html>', 'https://journal.example.org/') == ''


# ------------------------------------------------------------------ how it is written
def test_the_article_is_written_from_the_whole_paper_then_checked_by_a_second_call(root, monkeypatch):
    calls = []

    def writer(body):
        system = body['messages'][0]['content']
        user = body['messages'][1]['content']
        text = user if isinstance(user, str) else ' '.join(p.get('text', '') for p in user if p.get('type') == 'text')
        calls.append(('review' if system.startswith('You are the fact checker') else 'write', text))
        if calls[-1][0] == 'review':
            art = article_json(False)
            art['recap'] = {'long': 'Topic A is hard to control. The coherence time reached 12.5 ns at 4.2 K.',
                            'short': 'Controlled at 4.2 K.'}
            art['review'] = ['Removed a temperature that is not in the paper.']
            return art
        return article_json(True)
    paper, hooks, _fake = _paper(root, monkeypatch, writer=writer)
    e = paper.edition(paper.start(wait=True))
    first = e['articles'][0]
    assert first['access'] == 'open-access' and first['reviewed'] is True
    kinds = [k for k, _t in calls]
    assert kinds.count('write') >= 1 and kinds.count('review') == kinds.count('write')
    write_text = next(t for k, t in calls if k == 'write')
    assert '[p. 1, Introduction]' in write_text and '[p. 3, Discussion]' in write_text       # the whole paper
    review_text = next(t for k, t in calls if k == 'review')
    assert 'Source text:' in review_text and 'Article to check:' in review_text and '77 K' in review_text
    assert '77 K' not in json.dumps(first['text']) and first['text']['review']
    assert first['text']['recap']['long'].startswith('Topic A is hard to control')
    assert any(r.get('step') == 'review' for r in e['usage']['rows'])
    # review off: one call per paper
    calls.clear()
    paper2, _h, _f = _paper(root.parent / 'second', monkeypatch, writer=writer, review_pass=False)
    paper2.start(wait=True)
    assert [k for k, _t in calls].count('review') == 0


def test_a_review_that_is_not_valid_keeps_the_first_version():
    from agent_hub.newspaper import write

    class W(write.Writer):
        name, key, model, cloud = 'w', 'w', 'm', False

        def write(self, jobs, pre, deadline=None):
            if pre.startswith('You are the fact checker'):
                return {j['id']: ('not json at all', {}) for j in jobs}
            return {j['id']: (json.dumps(article_json(False)), {}) for j in jobs}
    logs = []
    results, _rows = write.write_all([{'id': 'a', 'user': 'u', 'source': 'the source', 'review': True}], [W()], 'pre',
                                     {}, None, lambda *x: logs.append(x))
    assert results['a']['article']['tldr']['long'] and not results['a'].get('reviewed')
    assert any(x[0] == 'review-schema' for x in logs)


def test_figure_pictures_go_to_the_model_and_the_agent_is_told_where_the_paper_is(tmp_path):
    from agent_hub.newspaper import write, net
    seen = {}

    def transport(method, url, headers, data, timeout):
        seen['body'] = json.loads(data)
        if seen.setdefault('n', 0) == 0 and seen.get('fail_first'):
            seen['n'] = 1
            return 400, {}, b'{"error": "this model cannot read images"}'
        return 200, {}, json.dumps({'choices': [{'message': {'content': '{}'}}], 'usage': {}}).encode()
    client = net.Client('', transport=transport, sleep=lambda s: None, retries=0)
    w = write.ApiWriter(API_BACKEND, client, 'k')
    job = {'id': 'a', 'user': 'the paper', 'images': [(2, b'\x89PNG fake')]}
    w.write([job], 'pre')
    parts = seen['body']['messages'][1]['content']
    assert [p['type'] for p in parts] == ['text', 'text', 'image_url'] and parts[1]['text'] == 'Figure 2:'
    seen.clear()
    seen['fail_first'] = True                               # a model without vision: the text alone, same call
    w.write([job], 'pre')
    assert seen['body']['messages'][1]['content'] == 'the paper'
    a = write.ApiWriter(dict(API_BACKEND, wire='anthropic', provider='anthropic'), client, 'k')
    params = a._anthropic_params(job, 'pre')
    assert [p['type'] for p in params['messages'][0]['content']] == ['text', 'text', 'image']
    # Claude Code: works in the folder of the paper and may read it
    ran = []

    def run(args, **kw):
        ran.append((args, kw))
        return type('R', (), {'returncode': 0, 'stdout': json.dumps({'result': '{}', 'usage': {}}), 'stderr': ''})()
    pdf = tmp_path / 'paper.pdf'
    pdf.write_bytes(b'%PDF-')
    write.CliWriter(CLAUDE_BACKEND, run=run).write([{'id': 'a', 'user': 'u', 'files': [str(pdf)]}], 'pre')
    args, kw = ran[0]
    assert '--allowedTools' in args and kw['cwd'] == str(tmp_path) and 'paper.pdf' in kw['input']
    assert write.estimate([dict(job, source='s' * 4000, review=True)], 'pre', 'gpt-4.1-mini', False)['tokens'] > \
        write.estimate([{'id': 'a', 'user': 'the paper'}], 'pre', 'gpt-4.1-mini', False)['tokens'] + 2000


def test_a_paper_that_cannot_be_read_gives_way_to_one_that_can(root, monkeypatch):
    paper, _hooks, fake = _paper(root, monkeypatch, papers=1, background_slot=False, exploration_slot=False)
    real = fake.__call__
    first_title = {}

    def no_pdf_for_the_first(method, url, headers, data, timeout):
        status, h, body = real(method, url, headers, data, timeout)
        return status, h, body
    e = paper.edition(paper.start(wait=True))
    assert len(e['articles']) == 1 and e['articles'][0]['access'] == 'open-access'
    # every route to a PDF closed: the best paper is still presented, from its abstract, and says so
    from agent_hub.newspaper import fulltext
    monkeypatch.setattr(fulltext, 'fetch_open_access', lambda p, client, conf: None)
    paper.store.update_state(shown=[])
    for f in (root / 'newspaper' / 'cache').glob('*'):
        f.unlink()
    e2 = paper.edition(paper.start(wait=True))
    assert e2['status'] == 'ready' and e2['articles'] and e2['articles'][0]['abstract_only']
    assert e2['articles'][0]['title'] == e['articles'][0]['title']                # nothing readable replaced it


def test_replacement_picks_the_next_readable_paper(root, monkeypatch):
    from agent_hub.newspaper import fulltext
    paper, _hooks, _fake = _paper(root, monkeypatch, papers=1, background_slot=False, exploration_slot=False)
    real = fulltext.fetch_open_access
    refused = []

    def only_later_papers(p, client, conf):
        if not refused:
            refused.append(p.get('title'))
            return None
        if p.get('title') == refused[0]:
            return None
        return real(p, client, conf)
    monkeypatch.setattr(fulltext, 'fetch_open_access', only_later_papers)
    e = paper.edition(paper.start(wait=True))
    a = e['articles'][0]
    assert a['title'] != refused[0] and not a['abstract_only'] and a['slot'] == 'core'
    assert any('is presented instead' in n for n in e['notes'])


# ------------------------------------------------------------------ Consensus
LITERATURE = ('1. Foundations of Topic A — H. Classic (2015), Review of Examples. https://doi.org/10.5555/classic.2015.010\n'
              'Finding: coherence times in System B stay below 5 ns.\n')


def test_consensus_gives_each_article_its_context_and_invented_works_are_dropped(root, monkeypatch):
    asked = []

    def writer(body):
        user = body['messages'][1]['content']
        text = user if isinstance(user, str) else ' '.join(p.get('text', '') for p in user if p.get('type') == 'text')
        art = article_json(False)
        if 'Published literature on this question' in text or 'Article to check' in text:
            art['context'] = {'long': 'Earlier work kept coherence below 5 ns. This paper reaches 12.5 ns. '
                                      'A third group reported 99 ns.',
                              'short': 'Longer than the 5 ns of earlier work.',
                              'works': [{'title': 'Foundations of Topic A', 'doi': '10.5555/classic.2015.010'},
                                        {'title': 'An invented comparison', 'doi': '10.5555/made.up'}]}
        return art
    paper, _hooks, _fake = _paper(root, monkeypatch, writer=writer,
                                  hooks_extra={'consensus': lambda q: (asked.append(q), LITERATURE)[1]})
    e = paper.edition(paper.start(wait=True))
    ctx = e['articles'][0]['text']['context']
    assert [w['title'] for w in ctx['works']] == ['Foundations of Topic A']
    assert '5 ns' in ctx['long'] and '99 ns' not in ctx['long']
    assert e['articles'][0]['title'] in asked                       # asked about the paper's own question
    assert any('focus' in q or 'Topic A' in q for q in asked)       # and about the reader's focus (candidates)


def test_without_consensus_there_is_no_context(root, monkeypatch):
    def writer(body):
        art = article_json(False)
        art['context'] = {'long': 'It agrees with everything.', 'short': 'Agrees.', 'works': [{'title': 'X', 'doi': ''}]}
        return art
    paper, _hooks, _fake = _paper(root, monkeypatch, writer=writer)
    e = paper.edition(paper.start(wait=True))
    assert e['articles'][0]['text'].get('context') is None


def test_older_settings_get_the_new_reading_defaults_once(root):
    from agent_hub.newspaper import settings
    folder = settings.folder(root)
    (folder / 'settings.json').write_text(json.dumps({'token_cap': 8000, 'daily_token_budget': 60000, 'papers': 4}))
    conf = settings.load(root)
    assert conf['token_cap'] == 24000 and conf['daily_token_budget'] == 300000 and conf['papers'] == 4
    settings.save(root, {'token_cap': 8000})                        # chosen now: kept
    assert settings.load(root)['token_cap'] == 8000
    assert conf['published_only'] and conf['journal_quality'] == 'established' and conf['review_pass']


# ------------------------------------------------------------------ 0.20.1
def test_a_subscription_is_not_stopped_by_the_token_budget_or_the_cost_cap():
    from agent_hub.newspaper import write
    big = [{'id': str(i), 'user': 'x' * 200000, 'source': 'y' * 100000, 'review': True} for i in range(5)]
    agent = write.CliWriter(CLAUDE_BACKEND, run=lambda *a, **k: None)
    allowed, _est = write.plan(big, agent, 'pre', {'daily_token_budget': 60000, 'cost_cap_usd': 0.5})
    assert len(allowed) == 5
    from agent_hub.newspaper import net
    api = write.ApiWriter(API_BACKEND, net.Client('', transport=lambda *a: (200, {}, b'{}')), 'k')
    assert write.plan(big, api, 'pre', {'daily_token_budget': 60000})[0] == []        # a paid key still is


def test_the_abstract_is_read_from_the_paper_when_the_metadata_has_none():
    from agent_hub.newspaper import fulltext
    body = ('We show that photon correlations measure critical fluctuations in a correlated electron system. '
            'The second-order correlation function changes at the transition, and its width follows the '
            'correlation time of the electrons, which grows near the critical point. ') * 2
    with_heading = fulltext.analyse(['A title\nA. Author, B. Author\nUniversity of Somewhere\nAbstract\n' + body
                                     + '\nI. INTRODUCTION\nText of the introduction.'])
    assert fulltext.abstract_of(with_heading).startswith('We show that photon correlations')
    assert 'INTRODUCTION' not in fulltext.abstract_of(with_heading)
    lines = [body[i:i + 90] for i in range(0, len(body), 90)]
    no_heading = fulltext.analyse(['Photon correlation spectroscopy\nN. Kiper,1 B. Evrard1\n1Institute for Quantum '
                                   'Electronics, ETH\n(Received 1 July 2026; published 12 December 2026)\n'
                                   + '\n'.join(lines) + '\nDOI: 10.1103/xyz\nI. INTRODUCTION\nMore text here.'])
    got = fulltext.abstract_of(no_heading)
    assert got.startswith('We show that photon') and 'Institute' not in got and 'DOI' not in got
    assert fulltext.abstract_of(fulltext.analyse(['Title only\nA. Author'])) == ''


def test_an_article_is_never_a_title_alone(root, monkeypatch):
    from agent_hub.newspaper import sources
    paper, _hooks, fake = _paper(root, monkeypatch, backends=[], papers=2, background_slot=False,
                                 exploration_slot=False)
    real = sources.collect

    def without_abstracts(*a, **k):
        found = real(*a, **k)
        for p in found:
            p['abstract'] = ''
        return found
    monkeypatch.setattr(sources, 'collect', without_abstracts)
    monkeypatch.setattr(sources, 'parse_crossref', lambda data: [])
    from agent_hub.newspaper import fulltext
    monkeypatch.setattr(fulltext, 'abstract_of', lambda info: '')
    e = paper.edition(paper.start(wait=True))
    assert e['articles'] == [] and any('Left out (not written, and no abstract to show)' in n for n in e['notes'])
    # with the abstract read from the paper itself, it is shown (and says why it was not written)
    monkeypatch.setattr(fulltext, 'abstract_of', lambda info: 'word ' * 60)
    paper.store.update_state(shown=[])
    e2 = paper.edition(paper.start(wait=True))
    assert e2['articles'] and all(len(a['abstract'].split()) >= 30 and a['why_plain'] for a in e2['articles'])
