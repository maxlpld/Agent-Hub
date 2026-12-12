"""Purrview engine package (agent_hub.newspaper): sources, ranking, slots, writing, budget, faithfulness
checks, full text, printing, schedule, retention and feed. Offline: recorded generic responses only."""
from __future__ import annotations

import datetime as dt
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from newspaper_helpers import (API_BACKEND, API_BACKEND_2, CLAUDE_BACKEND, LOCAL_BACKEND, PAPER_PAGES, FakeNet,
                               article_json, fake_generated_pages, fake_pdf, fixture, make_hooks, word_renderer,
                               write_settings)


@pytest.fixture
def root(tmp_path):
    r = tmp_path / 'hub'
    r.mkdir()
    return r


# ------------------------------------------------------------------------------------------ net
def test_user_agent_is_polite_and_never_hardcodes_an_address():
    from agent_hub import __version__
    from agent_hub.newspaper import net
    assert net.user_agent('') == f'AgentHub/{__version__}'
    assert net.user_agent('reader@example.org') == f'AgentHub/{__version__} (mailto:reader@example.org)'
    seen = []

    def transport(method, url, headers, data, timeout):
        seen.append((headers['User-Agent'], timeout))
        return (503, {'Retry-After': '1'}, b'') if len(seen) < 3 else (200, {}, b'{"ok": 1}')
    sleeps = []
    c = net.Client('reader@example.org', transport=transport, sleep=sleeps.append, timeout=7)
    assert c.get_json('https://api.openalex.org/works') == {'ok': 1}
    assert len(seen) == 3 and all(t == 7 for _ua, t in seen)              # retried with backoff, timeout always set
    assert seen[0][0].endswith('(mailto:reader@example.org)')
    assert sleeps and sleeps[0] >= 1                                      # Retry-After honoured


def test_rate_limit_per_host():
    from agent_hub.newspaper import net
    now = [100.0]
    sleeps = []
    c = net.Client(transport=lambda *a: (200, {}, b'{}'), sleep=lambda s: (sleeps.append(s), now.__setitem__(0, now[0] + s)),
                   clock=lambda: now[0], intervals={'export.arxiv.org': 3.0})
    c.get('https://export.arxiv.org/api/query')
    c.get('https://export.arxiv.org/api/query')
    c.get('https://api.crossref.org/works')
    assert sleeps == [3.0]                                                # only the second arXiv call waited
    with pytest.raises(ValueError):
        c.get('http://example.org/insecure')                              # plain HTTP only for local services


# ------------------------------------------------------------------------------------------ sources
def test_parsers_read_the_recorded_responses():
    from agent_hub.newspaper import sources
    ax = sources.parse_arxiv(fixture('arxiv.xml'))
    assert [p['arxiv'] for p in ax] == ['2612.00001', '2612.00002', '2612.00003']
    assert ax[0]['title'] == 'Coherent control of Topic A in System B' and ax[0]['doi'] == '10.5555/journal.a.2026.001'
    assert ax[0]['oa_url'].startswith('https://arxiv.org/pdf/') and ax[0]['license'] == 'cc-by'
    oa = sources.parse_openalex(json.loads(fixture('openalex.json')))
    assert oa[0]['abstract'].startswith('We report coherent control of Topic A')
    assert oa[1]['oa_url'] == 'https://example.org/oa/002.pdf' and oa[1]['license'] == 'cc-by'
    assert oa[2]['retracted'] and oa[0]['arxiv'] == '2612.00001'
    cr = sources.parse_crossref(json.loads(fixture('crossref.json')))
    assert cr[0]['date'] == '2026-12-05' and cr[0]['authors'] == ['Eve Placeholder']
    assert 'jats' not in cr[0]['abstract'] and cr[0]['references'] == ['10.5555/classic.2015.010']
    assert cr[1]['retracted']                                             # updated-by: retraction
    up = sources.parse_unpaywall(json.loads(fixture('unpaywall.json')))
    assert up == {'is_oa': True, 'pdf': 'https://example.org/repository/001.pdf',
                  'landing': 'https://example.org/repository/001', 'license': 'cc-by', 'version': 'acceptedVersion'}
    s2 = sources.parse_semantic_scholar(json.loads(fixture('s2.json')))
    assert s2['citation_count'] == 7 and s2['references'][0]['doi'] == '10.5555/classic.2015.010'
    rss = sources.parse_rss(fixture('rss.xml'))
    assert rss[0]['doi'] == '10.5555/journal.a.2026.002' and rss[0]['date'] == '2026-12-05'


def test_preprint_and_journal_version_are_one_item_with_both_links():
    from agent_hub.newspaper import sources
    items = sources.deduplicate(sources.parse_arxiv(fixture('arxiv.xml')) +
                                sources.parse_openalex(json.loads(fixture('openalex.json'))) +
                                sources.parse_crossref(json.loads(fixture('crossref.json'))) +
                                sources.parse_rss(fixture('rss.xml')))
    one = [p for p in items if p['title'] == 'Coherent control of Topic A in System B']
    assert len(one) == 1
    p = one[0]
    assert p['links']['arxiv'] == 'https://arxiv.org/abs/2612.00001'
    assert p['links']['doi'] == 'https://doi.org/10.5555/journal.a.2026.001'
    assert p['venue'] == 'Journal of Examples' and set(p['sources']) >= {'arxiv', 'openalex'}
    assert len([x for x in items if x.get('doi') == '10.5555/journal.a.2026.002']) == 1    # openalex + crossref + rss
    # by title alone (no shared id)
    a = sources.paper(title='On Topic A in System B, revisited', arxiv='2612.09999', kind='preprint')
    b = sources.paper(title='On Topic A in system B — revisited', doi='10.5555/x.1', venue='Journal of Examples')
    merged = sources.deduplicate([a, b])
    assert len(merged) == 1 and merged[0]['doi'] == '10.5555/x.1' and merged[0]['arxiv'] == '2612.09999'


def test_collect_uses_every_source_and_skips_a_broken_one(root):
    from agent_hub.newspaper import net, profile, sources
    conf = write_settings(root, rss_feeds=['https://example.org/feed.rss'], published_only=False)
    fake = FakeNet()

    def flaky(method, url, headers, data, timeout):
        if 'crossref' in url:
            raise OSError('down')
        if url.startswith('https://example.org/feed.rss'):
            return 200, {}, fixture('rss.xml').encode()
        return fake(method, url, headers, data, timeout)
    logs = []
    items = sources.collect(conf, profile.Profile(conf), net.Client('reader@example.org', transport=flaky,
                                                                  sleep=lambda s: None, retries=0),
                            dt.date(2026, 12, 1), log=lambda *a: logs.append(a))
    titles = {p['title'] for p in items}
    assert 'Coherent control of Topic A in System B' in titles and 'Phonons in System D' in titles
    assert any(entry[0] == 'source-error' and 'crossref' in entry[1] for entry in logs)
    assert all('mailto=reader%40example.org' in u for u in fake.urls('api.openalex.org'))


# ------------------------------------------------------------------------------------------ ranking
class FakeEmbedder:
    """Two dimensions: how much a text talks about Topic A, and about Topic C."""
    name = 'fake'

    def embed(self, texts):
        return [[t.count('Topic A') + 0.01, t.count('Topic C') + 0.01] for t in texts]


def _profile(conf, state=None, now=None):
    from agent_hub.newspaper.profile import Profile
    return Profile(conf, state or {}, now)


def test_profile_similarity_mutes_and_scores(root):
    from agent_hub.newspaper import rank, sources
    conf = write_settings(root)
    papers = sources.deduplicate(sources.parse_arxiv(fixture('arxiv.xml')))
    ranked = rank.score(papers, _profile(conf), FakeEmbedder())
    assert ranked[0]['title'] == 'Coherent control of Topic A in System B'
    assert all('Topic Z' not in p['title'] for p in ranked)               # muted topic removed
    shown = rank.score(papers, _profile(conf), FakeEmbedder(), shown={ranked[0]['id']})
    assert shown[0]['id'] != ranked[0]['id']                              # already shown goes down


def test_tfidf_fallback_needs_no_model(root):
    from agent_hub.newspaper import rank, sources
    conf = write_settings(root)
    papers = sources.parse_arxiv(fixture('arxiv.xml'))
    corpus = [rank.paper_text(p) for p in papers]
    emb = rank.make_embedder(conf, None, corpus)                          # no embedding model set
    assert isinstance(emb, rank.TfidfEmbedder)
    ranked = rank.score(papers, _profile(conf), emb)
    assert ranked[0]['arxiv'] == '2612.00001'


def test_mmr_prefers_diversity():
    from agent_hub.newspaper import rank
    a = {'id': 'a', 'score': 1.0, '_vec': [1.0, 0.0]}
    a2 = {'id': 'a2', 'score': 0.99, '_vec': [1.0, 0.01]}
    c = {'id': 'c', 'score': 0.8, '_vec': [0.0, 1.0]}
    assert [p['id'] for p in rank.mmr([a, a2, c], 2, lam=0.6)] == ['a', 'c']


def test_feedback_moves_the_weights_and_a_new_rating_replaces_the_old(root):
    from agent_hub.newspaper.feedback import Feedback
    fb = Feedback(root)
    art = {'id': 'doi:10.5555/x', 'concepts': ['Topic A'], 'sources': ['arxiv'], 'venue': 'Journal of Examples',
           'slot': 'core'}
    fb.rate(art, quality=5, relevance=5)
    w = fb.weights()
    assert w['topic']['topic a'] > 0 and w['source']['arxiv'] > 0 and w['venue']['journal of examples'] > 0
    first = w['topic']['topic a']
    fb.rate(art, relevance=5)
    assert fb.weights()['topic']['topic a'] == pytest.approx(first)       # replaced, not added twice
    fb.rate(art, relevance=1, tags=['Not my field'])
    assert fb.weights()['topic']['topic a'] < 0
    fb.rate(art, comment='Too much jargon in the approach.')
    assert fb.get(art['id'])['comments'][0]['text'] == 'Too much jargon in the approach.'


def test_focus_fades_slowly_after_a_change(root):
    from agent_hub.newspaper import profile, settings
    t0 = 1_800_000_000.0
    conf = write_settings(root, focus='Topic A', keywords=[], focus_half_life_days=30)
    profile.track_focus(root, conf, t0)
    conf = settings.save(root, {'focus': 'Topic C'})
    profile.track_focus(root, conf, t0 + 10)
    state = profile.load_state(root)
    weights = dict(profile.Profile(conf, state, t0 + 10 + 30 * 86400).anchors())
    assert weights['Topic C'] == 1.0 and weights['Topic A'] == pytest.approx(0.5, abs=0.01)
    later = dict(profile.Profile(conf, state, t0 + 10 + 60 * 86400).anchors())
    assert later['Topic A'] == pytest.approx(0.25, abs=0.01)


def test_shortlist_uses_the_local_model_or_keeps_the_order(root):
    from agent_hub.newspaper import rank
    conf = write_settings(root)
    papers = [{'id': 'x', 'title': 'X', 'abstract': '', 'score': 0.9}, {'id': 'y', 'title': 'Y', 'abstract': '',
                                                                            'score': 0.5}]
    assert rank.shortlist(list(papers), _profile(conf), None) == papers
    judged = rank.shortlist(list(papers), _profile(conf),
                            lambda prompt: '{"score": 10, "one_line_reason": "spot on"}' if 'Title: Y' in prompt
                            else '{"score": 0, "one_line_reason": "off topic"}')
    assert judged[0]['id'] == 'y' and judged[0]['reason'] == 'spot on'


# ------------------------------------------------------------------------------------------ slots
def test_background_is_found_in_the_citation_graph():
    from agent_hub.newspaper import edition, sources
    classic = sources.paper(title='Foundations of Topic A', doi='10.5555/classic.2015.010', date='2015')
    recent = sources.paper(title='Last year on Topic A', doi='10.5555/recent', date=str(dt.date.today().year))
    c1 = dict(sources.paper(title='New A', doi='10.5555/n1'), s2_references=[classic, recent])
    c2 = dict(sources.paper(title='New B', doi='10.5555/n2'), s2_references=[classic])
    old, new = edition.find_background([c1], [c1, c2], set(), dt.date.today())
    assert old['doi'] == '10.5555/classic.2015.010' and new['title'] == 'New A'
    assert edition.find_background([c1], [c1, c2], {classic['id']}, dt.date.today()) is None   # never shown twice


def test_exploration_is_labelled_as_the_assistants_commentary(root):
    from agent_hub.newspaper import edition, render, sources
    conf = write_settings(root, focus='Topic A measured using pulsed excitation', keywords=[], papers=2,
                          background_slot=False)
    papers = sources.parse_arxiv(fixture('arxiv.xml'))
    from agent_hub.newspaper import rank
    ranked = rank.score(papers, _profile(conf), rank.TfidfEmbedder([rank.paper_text(p) for p in papers] +
                                                                    [conf['focus']]))
    chosen = edition.choose(ranked, conf, _profile(conf), rank.TfidfEmbedder([rank.paper_text(p) for p in papers] +
                                                                              [conf['focus']]), set())
    slots = {p['slot']: p for p in chosen}
    assert set(slots) == {'core', 'exploration'}
    assert slots['exploration']['arxiv'] == '2612.00002'                  # same method, other subject
    art = dict(slots['exploration'], text=article_json(invented=False), version='long')
    html = render.article_html(art, 'long', private=True)
    assert 'Why this could matter to you' in html and "assistant's own reasoning" in html.replace('&#x27;', "'")


# ------------------------------------------------------------------------------------------ writing and budget
def test_schema_validation_needs_long_and_short():
    from agent_hub.newspaper import write
    art = write.validate(json.dumps(article_json()))
    assert all(art[f]['long'] and art[f]['short'] for f in write.TEXT_FIELDS)
    assert all(r['long'] and r['short'] and r['source_ref'] for r in art['results'])
    bad = article_json()
    bad['tldr'] = 'only one version'
    with pytest.raises(write.SchemaError):
        write.validate(bad)
    with pytest.raises(write.SchemaError):
        write.validate('no json here')


def test_the_cached_prefix_is_identical_across_papers_and_days():
    from agent_hub.newspaper import write
    a = write.prefix('Keep it short.', 'English')
    assert a == write.prefix('Keep it short.', 'English') and a.startswith(write.SYSTEM_PROMPT)
    assert 'Keep it short.' in a


def test_anthropic_requests_use_prompt_caching_and_the_batch_api():
    from agent_hub.newspaper import net, write
    calls = []

    def transport(method, url, headers, data, timeout):
        body = json.loads(data) if data else None
        calls.append((method, url, body))
        if url.endswith('/messages/batches'):
            return 200, {}, b'{"id": "b1", "processing_status": "in_progress"}'
        if url.endswith('/messages/batches/b1'):
            return 200, {}, b'{"id": "b1", "processing_status": "ended", "results_url": "https://api.anthropic.com/v1/r"}'
        if url.endswith('/v1/r'):
            row = {'custom_id': 'p1', 'result': {'type': 'succeeded', 'message': {
                'content': [{'type': 'text', 'text': json.dumps(article_json(False))}],
                'usage': {'input_tokens': 100, 'cache_read_input_tokens': 800, 'output_tokens': 400}}}}
            row2 = dict(row, custom_id='p2')
            return 200, {}, (json.dumps(row) + '\n' + json.dumps(row2)).encode()
        return 404, {}, b''
    backend = {'key': 'api:a', 'kind': 'api', 'group': 'api', 'provider': 'anthropic', 'wire': 'anthropic',
               'model': 'claude-haiku-4-5'}
    w = write.ApiWriter(backend, net.Client(transport=transport, sleep=lambda s: None), 'k', use_batch=True, poll=0)
    out = w.write([{'id': 'p1', 'user': 'a'}, {'id': 'p2', 'user': 'b'}], write.prefix())
    created = calls[0][2]
    assert calls[0][1].endswith('/messages/batches')
    assert created['requests'][0]['params']['system'][0]['cache_control'] == {'type': 'ephemeral'}
    assert set(out) == {'p1', 'p2'} and out['p1'][1]['cached_tokens'] == 800
    assert out['p1'][1]['input_tokens'] == 900 and out['p1'][1]['cost_usd'] > 0


def test_over_budget_reduces_papers_then_falls_back_in_order():
    from agent_hub.newspaper import write
    pre = write.prefix()
    jobs = [{'id': f'p{i}', 'user': 'x' * 8000} for i in range(3)]
    tried = []

    class W(write.Writer):
        def __init__(self, name, cloud=True):
            self.name, self.key, self.cloud, self.model = name, name, cloud, 'gpt-4.1-mini'

        def write(self, js, pre, deadline=None):
            tried.append((self.name, [j['id'] for j in js]))
            return {j['id']: (json.dumps(article_json(False)), {'input_tokens': 10, 'output_tokens': 10}) for j in js}
    one = write.estimate(jobs[:1], pre, 'gpt-4.1-mini', False)['tokens']
    conf = {'daily_token_budget': one * 2 + 10, 'cost_cap_usd': 0}
    allowed, est = write.plan(jobs, W('a'), pre, conf)
    assert [j['id'] for j in allowed] == ['p0', 'p1'] and est['tokens'] <= conf['daily_token_budget']
    # nothing fits the first key: the second key is tried, then the local model, which has no budget
    conf = {'daily_token_budget': 50, 'cost_cap_usd': 0}
    results, rows = write.write_all(jobs, [W('key-1'), W('key-2'), W('local', cloud=False)], pre, conf)
    assert tried == [('local', ['p0', 'p1', 'p2'])] and set(results) == {'p0', 'p1', 'p2'}
    assert all(r['backend'] == 'local' for r in rows)
    # a cost cap below the estimate also falls back
    tried.clear()
    results, _rows = write.write_all(jobs[:1], [W('key-1')], pre, {'daily_token_budget': 0, 'cost_cap_usd': 0.000001})
    assert tried == [] and results == {}                                   # → abstract only


def test_usage_guard_blocks_a_busy_or_unknown_subscription():
    from agent_hub.newspaper import write
    now = 1_800_000_000.0
    conf = {'guard_percent': 50, 'guard_hours': 4, 'writing_backend': 'claude-code', 'fallback': 'chain'}
    busy = {'windows': {'five_hour': {'used': 0.7, 'resets_at': now + 5 * 3600}}}
    soon = {'windows': {'five_hour': {'used': 0.2, 'resets_at': now + 3600}}}
    far = {'windows': {'weekly': {'used': 0.2, 'resets_at': now + 5 * 86400}}}
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: busy, conf, now)[0] is False
    # 0.16: unknown usage lets the agent write by default; "Unknown usage is fine" off blocks it as before
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: None, conf, now) == (True, '')
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: None, dict(conf, guard_allow_unknown=False), now)[0] is False
    # 0.19: a window far from its reset but hardly used (the weekly one) no longer keeps the agent from writing;
    # one above the guard still does, unless it resets soon (what is left would be lost)
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: far, conf, now) == (True, '')
    full_week = {'windows': {'weekly': {'used': 0.8, 'resets_at': now + 5 * 86400}}}
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: full_week, conf, now)[0] is False
    ending = {'windows': {'five_hour': {'used': 0.7, 'resets_at': now + 1800}}}
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: ending, conf, now) == (True, '')
    assert write.usage_guard(CLAUDE_BACKEND, lambda g: soon, conf, now) == (True, '')
    order, notes = write.chain(conf, [CLAUDE_BACKEND, API_BACKEND, LOCAL_BACKEND], lambda g: busy, now)
    assert [b['key'] for b in order] == ['api:c1', 'ollama:small'] and 'skipped' in notes[0]
    order, _ = write.chain(conf, [CLAUDE_BACKEND, API_BACKEND, LOCAL_BACKEND], lambda g: soon, now)
    assert order[0]['key'] == 'claude-code'
    # 0.16: a subscription not chosen comes last, after every key and local model ("Let the agents write") …
    order, _ = write.chain({'fallback': 'chain'}, [CLAUDE_BACKEND, API_BACKEND_2, API_BACKEND, LOCAL_BACKEND])
    assert [b['key'] for b in order] == ['api:c2', 'api:c1', 'ollama:small', 'claude-code']
    # … and never with that setting off, or with "abstracts only"
    order, _ = write.chain({'fallback': 'chain', 'agents_write': False}, [CLAUDE_BACKEND, API_BACKEND_2, API_BACKEND, LOCAL_BACKEND])
    assert [b['key'] for b in order] == ['api:c2', 'api:c1', 'ollama:small']
    order, _ = write.chain({'fallback': 'abstract'}, [CLAUDE_BACKEND])
    assert order == []
    # alone, the agent writes (the case that showed only abstracts), unless its window is busy
    order, notes = write.chain({'fallback': 'chain'}, [CLAUDE_BACKEND], lambda g: None, now)
    assert [b['key'] for b in order] == ['claude-code']
    order, notes = write.chain(dict(conf, writing_backend=''), [CLAUDE_BACKEND], lambda g: busy, now)
    assert order == [] and 'skipped' in notes[0]


# ------------------------------------------------------------------------------------------ verify
def test_invented_number_removed_bad_reference_flagged_invented_read_next_dropped():
    from agent_hub.newspaper import fulltext, verify, write
    info = fulltext.analyse(PAPER_PAGES)
    source = fulltext.condense(info, 'We report coherent control of Topic A.', 8000)
    art = write.validate(article_json(invented=True, read_next_title='A paper nobody wrote', source_ref='Chapter 9'))
    checked, log = verify.check(art, source, fulltext.valid_refs(info), info['references'], [], info['figures'])
    texts = ' '.join(r['long'] for r in checked['results'])
    assert '77 K' not in texts and '12.5 ns' in texts
    assert any(e['check'] == 'number' and '77' in e['numbers'] for e in log)
    assert checked['results'][0]['flag'] and any(e['check'] == 'source_ref' for e in log)
    assert checked['read_next'] == [] and any(e['check'] == 'read_next' for e in log)
    good, _ = verify.check(write.validate(article_json(invented=False)), source, fulltext.valid_refs(info),
                           info['references'], [], info['figures'])
    assert good['read_next'][0]['doi'] == '10.5555/classic.2015.010'         # found in the reference list
    assert not any(r.get('flag') for r in good['results'])


def test_number_forms_are_normalised():
    from agent_hub.newspaper import verify
    src = verify.normalise_numbers('a density of 3.2 × 10^12 cm−2 and −4.5 eV, 12 500 counts')
    assert not verify.numbers_ok('3.2x10^12 per cm2', src)
    assert not verify.numbers_ok('-4.5 eV', src) and not verify.numbers_ok('12,500 counts', src)
    assert verify.numbers_ok('3.3 × 10^12', src)


def test_figure_images_only_when_the_licence_allows():
    from agent_hub.newspaper import verify
    assert verify.image_allowed('cc-by', private=False) and verify.image_allowed('cc0', private=False)
    assert not verify.image_allowed('cc-by-nc-nd', private=False) and not verify.image_allowed('', private=False)
    assert verify.image_allowed('', private=True)


# ------------------------------------------------------------------------------------------ full text
def test_open_access_is_preferred_over_the_library(root):
    from agent_hub.newspaper import fulltext, net, store
    conf = write_settings(root, library_enabled=True, library_proxy='https://library-proxy.example.edu/login?url=')
    fake = FakeNet()
    client = net.Client('reader@example.org', transport=fake, sleep=lambda s: None)
    lib = fulltext.Library(conf, store.Store(root), client)
    p = {'id': 'doi:10.5555/journal.a.2026.001', 'title': 'Coherent control of Topic A in System B',
         'doi': '10.5555/journal.a.2026.001', 'links': {'doi': 'https://doi.org/10.5555/journal.a.2026.001'}}
    got = fulltext.get_full_text(p, client, conf, lib)
    assert got['via'] == 'open-access' and not fake.urls('library-proxy')


def test_library_only_for_chosen_papers_capped_per_day_and_no_login_loop(root, monkeypatch):
    from agent_hub.newspaper import fulltext, net, settings, store
    conf = write_settings(root, library_enabled=True, library_proxy='https://library-proxy.example.edu/login?url=',
                          library_daily_max=2)
    fake = FakeNet()
    client = net.Client('', transport=fake, sleep=lambda s: None)
    notes = []
    s = store.Store(root)
    lib = fulltext.Library(conf, s, client, lambda *a, **k: notes.append(a))
    closed = {'id': 'doi:10.5555/closed', 'title': 'Closed paper', 'doi': '10.5555/closed',
              'links': {'doi': 'https://doi.org/10.5555/closed'}}
    # no session yet: one notification, no request to the proxy, and not again the same day
    with pytest.raises(fulltext.LibrarySignIn):
        lib.fetch(closed, '2026-12-07')
    with pytest.raises(fulltext.LibrarySignIn):
        lib.fetch(closed, '2026-12-07')
    assert len(notes) == 1 and notes[0][1] == 'Library sign-in needed' and not fake.urls('library-proxy')
    settings.secret_set('library_session', 'session=abc')
    assert lib.fetch(closed, '2026-12-07')['via'] == 'library'
    assert lib.fetch(dict(closed, id='doi:10.5555/c2', links={'doi': 'https://doi.org/10.5555/c2'}), '2026-12-07')
    assert lib.fetch(dict(closed, id='doi:10.5555/c3', links={'doi': 'https://doi.org/10.5555/c3'}), '2026-12-07') is None
    assert len(fake.urls('library-proxy')) == 2                          # capped at the daily maximum
    assert fake.requests[-1]['headers']['Cookie'] == 'session=abc'
    # the session expires: cleared, no retry loop
    fake.library_ok = False
    s.update_state(library_notice_day='')
    with pytest.raises(fulltext.LibrarySignIn):
        lib.fetch(closed, '2026-12-08')
    assert settings.secret_get('library_session') == ''
    with pytest.raises(fulltext.LibrarySignIn):
        lib.fetch(closed, '2026-12-08')
    assert len(fake.urls('library-proxy')) == 3
    # the hard maximum is 10 whatever the setting says
    assert settings.save(root, {'library_daily_max': 50})['library_daily_max'] == 10


def test_library_secrets_never_reach_plain_files(root, tmp_path):
    from agent_hub.agents.security import CredentialStore
    from agent_hub.engine.vault import Vault
    from agent_hub.newspaper import job
    CredentialStore.vault = Vault(tmp_path / 'vault')
    try:
        paper = job.Newspaper(root)
        paper.save_settings({'library_password': 'pw-SECRET-123', 'library_username': 'reader',
                             'library_proxy': 'https://library-proxy.example.edu/login?url='})
        from agent_hub.newspaper import settings
        settings.secret_set('library_session', 'cookie-SECRET-456')
        for f in list(root.rglob('*')) + list((tmp_path / 'vault').rglob('*')):
            if f.is_file():
                data = f.read_bytes()
                assert b'SECRET' not in data, f
        pub = paper.public_settings()
        assert pub['has_library_password'] and pub['has_library_session'] and 'library_password' not in pub
        assert settings.secret_get('library_password') == 'pw-SECRET-123'
    finally:
        CredentialStore.vault = None


def test_extraction_finds_sections_figures_and_references():
    from agent_hub.newspaper import fulltext
    info = fulltext.analyse(PAPER_PAGES)
    assert [s['title'] for s in info['sections']][:3] == ['abstract', 'introduction', 'results']
    assert [f['index'] for f in info['figures']] == [1, 2]
    assert info['figures'][0]['caption'].startswith('Coherence time versus temperature')
    assert info['references'][0]['doi'] == '10.5555/classic.2015.010'
    text = fulltext.condense(info, 'Abstract text.', 8000)
    assert '[p. 2, Results]' in text and '[p. 2, Figure 1]' in text and 'Introduction (end)' in text
    assert len(fulltext.condense(info, 'Abstract text.', 1000)) <= 4000 + 200


def test_a_real_pdf_is_read_when_pypdf_is_installed():
    pytest.importorskip('pypdf')
    from agent_hub.newspaper import fulltext
    stream = b'BT /F1 12 Tf 50 780 Td (Results) Tj 0 -20 Td (The value is 12.5 ns.) Tj ET'
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 << '
            b'/Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>',
            b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream']
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f'{i} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 5\n0000000000 65535 f \n' + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
    out += f'trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    info = fulltext.extract(bytes(out))
    assert 'The value is 12.5 ns.' in info['pages'][0] and info['sections'][0]['title'] == 'results'


# ------------------------------------------------------------------------------------------ the whole job
def _paper(root, monkeypatch, backends=None, writer=None, **extra):
    from agent_hub.newspaper import job
    fake_generated_pages(monkeypatch)
    write_settings(root, **extra)
    fake = FakeNet(writer=writer)
    hooks = make_hooks(fake, backends)
    return job.Newspaper(root, hooks), hooks, fake


def test_a_whole_edition_offline(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch)
    eid = paper.start(wait=True)
    e = paper.edition(eid)
    assert e['status'] == 'ready', e.get('error')
    slots = [a['slot'] for a in e['articles']]
    assert slots[0] == 'core' and len(e['articles']) <= 3
    first = e['articles'][0]
    assert first['title'] == 'Coherent control of Topic A in System B' and first['access'] == 'open-access'
    assert '77 K' not in json.dumps(first['text'])                          # verified
    assert any(c['check'] == 'number' for c in first['checks'])
    assert all('Retracted' not in a['title'] and 'Topic Z' not in a['title'] for a in e['articles'])
    assert e['sources'] and all(s['title'] for s in e['sources'])
    assert e['usage']['input_tokens'] > 0 and e['usage']['writers'] == ['api:c1']
    assert hooks.usage and all(r['backend'] == 'api:c1' for r in hooks.usage)
    assert ('newspaper.ready', {'edition': eid}) in hooks.events
    assert any(t == "Today's paper is ready" for _k, t, _x, _d in hooks.notes)
    stages = [p['stage'] for ev, p in hooks.events if ev == 'newspaper.progress']
    assert stages[0] == 'collect' and stages[-1] == 'publish'
    assert (paper.store.edition_dir(eid) / 'edition.html').is_file()
    # the library was never used for candidates (it is not even enabled), and only chosen papers were downloaded
    assert not fake.urls('library-proxy')
    assert len(fake.urls('/pdf/')) + len(fake.urls('.pdf')) <= 2 * len(e['articles'])


def test_the_cache_prevents_a_second_summary(root, monkeypatch):
    calls = []
    paper, hooks, _fake = _paper(root, monkeypatch, writer=lambda body: (calls.append(1), article_json())[1])
    eid = paper.start(wait=True)
    first = len(calls)
    assert first >= 1
    paper.store.update_state(shown=[])                                    # show the same papers again
    eid2 = paper.start(wait=True)
    assert eid2 == eid + '-2' and paper.edition(eid2)['status'] == 'ready'
    assert len(calls) == first                                            # no new writing call
    assert 'earlier' in paper.edition(eid2)['articles'][0]['writer']


def test_no_model_means_abstract_only(root, monkeypatch):
    paper, hooks, _fake = _paper(root, monkeypatch, backends=[])
    e = paper.edition(paper.start(wait=True))
    assert e['status'] == 'ready' and all(a['text'] is None for a in e['articles'])
    assert hooks.usage == []
    from agent_hub.newspaper import render
    assert 'No abstract available' in render.html_edition(dict(e, articles=[dict(e['articles'][0], abstract='')]))


def test_a_retracted_paper_is_never_chosen(root, monkeypatch):
    paper, _hooks, _fake = _paper(root, monkeypatch, papers=6, reading_minutes=120, background_slot=False,
                                  exploration_slot=False)
    e = paper.edition(paper.start(wait=True))
    dois = {a.get('doi') for a in e['articles']}
    assert '10.5555/journal.a.2026.003' not in dois                       # is_retracted in OpenAlex
    assert '10.5555/journal.a.2026.004' not in dois                       # retraction notice in Crossref


def test_discuss_reuses_the_stored_text(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch)
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    before = len(fake.requests)
    out = paper.discuss(eid, a['id'])
    assert out['chat'] == 'c1' and len(fake.requests) == before          # no download, no new summary
    title, summary, context = hooks.chats[0]
    assert title == a['title'] and 'TL;DR' in summary and '[p. 2, Results]' in context


def test_get_full_text_and_upload_rewrite_an_abstract_only_article(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch)
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    paper.store.update_article(eid, a['id'], text=None, abstract_only=True, access='abstract', pdf_file=None)
    paper.store.cache(a['id'], article=None, basis='abstract')
    res = paper.upload_pdf(eid, a['id'], fake_pdf(PAPER_PAGES))
    assert res == {'ok': True, 'rewritten': True}
    b = paper.article(eid, a['id'])
    assert not b['abstract_only'] and b['access'] == 'upload'
    assert b['text']['tldr']['long']
    with pytest.raises(ValueError):
        paper.upload_pdf(eid, a['id'], b'not a pdf')


def test_open_pdf_prefers_the_cached_copy_then_links(root, monkeypatch):
    paper, _hooks, _fake = _paper(root, monkeypatch, library_enabled=True,
                                  library_proxy='https://library-proxy.example.edu/login?url=')
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    assert Path(paper.open_pdf(eid, a['id'])['path']).is_file()
    paper.store.update_article(eid, a['id'], pdf_file=None, oa_url='', fulltext_url='',
                               links={'doi': 'https://doi.org/10.5555/closed'})
    assert paper.open_pdf(eid, a['id'])['url'].startswith('https://library-proxy.example.edu/login?url=https://doi.org/')


# ------------------------------------------------------------------------------------------ reading time, printing
def test_reading_time_switches_to_short_versions_then_drops_articles():
    from agent_hub.newspaper import edition
    long_text = {'tldr': {'long': 'word ' * 300, 'short': 'word ' * 20}}
    arts = [{'id': 'a', 'slot': 'core', 'text': long_text}, {'id': 'b', 'slot': 'background', 'text': long_text},
            {'id': 'c', 'slot': 'exploration', 'text': long_text}]
    kept, minutes = edition.fit_reading_time([dict(a) for a in arts], 3)
    assert [a['id'] for a in kept] == ['a', 'b', 'c'] and [a['version'] for a in kept] == ['long', 'short', 'short']
    kept, minutes = edition.fit_reading_time([dict(a) for a in arts], 1)
    assert [a['id'] for a in kept] == ['a'] or all(a['version'] == 'short' for a in kept)


def _edition_for_print():
    t = article_json(False)
    t['glossary'] = [{'term': f'Term {i}', 'long': 'definition ' * 30, 'short': 'def'} for i in range(8)]
    arts = [{'id': s, 'slot': s, 'slot_label': s.title(), 'title': 'On Topic A in System B', 'text': t,
             'version': 'long', 'reason': 'why'} for s in ('core', 'background', 'exploration')]
    return {'id': '2026-12-07', 'date': '2026-12-07', 'number': 1, 'articles': arts, 'sources': [], 'usage': {}}


def test_page_limit_fitting_reduces_in_the_right_order_and_keeps_10pt():
    from agent_hub.newspaper import render
    html_seen = []

    def render_fn(text, paper):
        html_seen.append(text)
        return word_renderer()(text, paper)
    pdf, info = render.fit_pages(_edition_for_print(), {'max_pages': 1, 'paper': 'A4'}, render=render_fn,
                                 count=render.count_pages)
    assert info['steps'] == list(render.STEPS[:len(info['steps'])])        # in the given order
    assert len(info['steps']) >= 3 and info['body_pt'] >= 10
    assert all('font-size: 10.5pt' in h for h in html_seen)                 # never below 10 pt
    assert 'Glossary' not in html_seen[-1] if 'no glossary' in info['steps'] else True
    _pdf, small = render.fit_pages(_edition_for_print(), {'max_pages': 50}, render=render_fn, count=render.count_pages)
    assert small['steps'] == []


def test_lp_is_called_with_the_chosen_options(tmp_path):
    from agent_hub.newspaper import printing
    pdf = tmp_path / 'print.pdf'
    pdf.write_bytes(b'%PDF-1.4')
    calls = []

    class R:
        returncode, stdout, stderr = 0, 'request id is Printer-1', ''
    res = printing.print_file(pdf, {'printer': 'Office_Printer', 'copies': 2, 'duplex': True, 'paper': 'Letter'},
                              run=lambda cmd, **kw: (calls.append(cmd), R())[1], platform='linux')
    assert res['ok'] and calls[0][:5] == ['lp', '-d', 'Office_Printer', '-n', '2']
    assert 'sides=two-sided-long-edge' in calls[0] and 'media=Letter' in calls[0] and calls[0][-1] == str(pdf)
    out = printing.list_printers(run=lambda cmd, **kw: type('R', (), {
        'returncode': 0, 'stderr': '', 'stdout': 'Office_Printer\nLab_Printer\n' if cmd[1] == '-e' else
        'system default destination: Office_Printer\n'})(), platform='linux')
    assert out['printers'] == ['Office_Printer', 'Lab_Printer'] and out['default'] == 'Office_Printer'


def test_a_paired_device_prints_when_the_engine_has_no_printer(root, monkeypatch):
    from agent_hub.newspaper import render
    paper, hooks, _fake = _paper(root, monkeypatch, print_enabled=True, print_where='device', print_time='05:00',
                                 print_offline='later')
    monkeypatch.setattr(render, 'render_pdf', lambda html, paper='A4': b'%PDF-1.4\n/Type /Page\n')
    eid = paper.start(scheduled=True, wait=True)
    hooks.clock = dt.datetime(2026, 12, 7, 5, 1)
    paper.tick()
    assert not [e for e, _p in hooks.events if e == 'newspaper.print']     # no device online: later today
    paper.devices.announce('dev1', 'Desk PC', ['Office_Printer'])
    paper.tick()
    printed = [p for e, p in hooks.events if e == 'newspaper.print']
    assert printed and printed[0]['edition'] == eid and printed[0]['devices'] == ['dev1']
    paper.tick()
    assert len([e for e, _p in hooks.events if e == 'newspaper.print']) == 1   # once a day


# ------------------------------------------------------------------------------------------ schedule, retention, feed
def test_runs_once_per_day_with_catch_up_and_never_twice(root, monkeypatch):
    paper, hooks, _fake = _paper(root, monkeypatch)
    hooks.clock = dt.datetime(2026, 12, 7, 2, 59)
    assert not paper.due()
    hooks.clock = dt.datetime(2026, 12, 7, 9, 30)                           # engine was down at 03:00
    assert paper.due()
    eid = paper.tick()
    assert eid == '2026-12-07'
    paper.wait()
    assert not paper.due() and paper.tick() == ''                          # never twice the same day
    paper.save_settings({'catch_up': False})
    hooks.clock = dt.datetime(2026, 12, 8, 9, 30)
    assert not paper.due()                                                 # without catch-up: missed is missed
    hooks.clock = dt.datetime(2026, 12, 8, 3, 5)
    assert paper.due()
    paper.save_settings({'days': [0]})                                     # Tuesday is not chosen
    assert not paper.due()


def test_retention_deletes_old_editions_and_files_but_keeps_starred(root, monkeypatch):
    paper, hooks, _fake = _paper(root, monkeypatch)
    eid = paper.start(wait=True)
    e = paper.edition(eid)
    starred, other = e['articles'][0], e['articles'][1] if len(e['articles']) > 1 else None
    paper.star(eid, starred['id'], True)
    assert (paper.store.edition_dir(eid) / 'files').is_dir()
    removed = paper.store.prune(14, dt.date(2026, 12, 7) + dt.timedelta(days=15))
    assert removed == [eid] and not paper.store.edition_dir(eid).exists()
    kept = paper.store.starred()
    assert [k['id'] for k in kept] == [starred['id']] and (paper.store.starred_dir / kept[0]['pdf']).is_file()
    assert other is None or other['id'] not in [k['id'] for k in kept]


def test_feed_is_valid_rss_without_images(root, monkeypatch):
    from agent_hub.newspaper import feed
    paper, _hooks, _fake = _paper(root, monkeypatch)
    paper.start(wait=True)
    xml = feed.rss([paper.edition(e['id']) for e in paper.editions()])
    tree = ET.fromstring(xml.encode('utf8'))
    items = tree.findall('./channel/item')
    assert items and all(i.findtext('title') for i in items)
    assert '<img' not in xml and 'enclosure' not in xml and 'Commentary' not in xml
    assert items[0].findtext('link').startswith('https://doi.org/')
    assert feed.token_ok('abc', 'abc') and not feed.token_ok('', '') and not feed.token_ok('x', 'abc')


def test_no_newspaper_default_contains_user_data():
    import sys
    from agent_hub.newspaper import settings
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'tools'))
    import privacy_scan
    text = json.dumps(settings.DEFAULTS)
    assert privacy_scan.scan_text('defaults', text) == []
    for key in ('focus', 'keywords', 'interests', 'seed_dois', 'authors', 'muted', 'arxiv_categories', 'journals',
                'rss_feeds', 'contact_email', 'library_proxy', 'library_username', 'printer', 'suggest_projects'):
        assert not settings.DEFAULTS[key], key                             # empty: filled in by the user
    for f in (root / 'src' / 'agent_hub' / 'newspaper').glob('*.py'):
        assert privacy_scan.scan_text(f.name, f.read_text(encoding='utf8')) == [], f.name


def test_profile_suggestions_are_cards_never_applied_silently(root):
    from agent_hub.newspaper import profile, settings
    conf = write_settings(root)
    words = profile.suggest_from_texts(conf, ['nanowires again'] * 3 + ['more nanowires please'])
    assert words == ['nanowires']
    s = profile.Suggestions(root)
    card = s.add(words)[0]
    assert 'nanowires' not in settings.load(root)['keywords']              # not applied yet
    s.answer(card['id'], True, root)
    assert 'nanowires' in settings.load(root)['keywords']


def test_a_real_print_pdf_fits_the_page_limit():
    """With a real renderer (WeasyPrint, or headless Chromium through Playwright): skipped only when neither runs."""
    from agent_hub.newspaper import render
    if not render.renderer_name():
        pytest.skip('no PDF renderer here (WeasyPrint or Playwright)')
    try:
        pdf, info = render.fit_pages(_edition_for_print(), {'max_pages': 2, 'paper': 'A4'})
    except Exception as exc:                                    # Playwright installed without its Chromium
        if 'Executable doesn' in str(exc) or 'playwright install' in str(exc):
            pytest.skip(f'Chromium for Playwright is not available: {str(exc).splitlines()[0]}')
        raise
    assert pdf.startswith(b'%PDF') and info['pages'] == render.count_pages(pdf)
    assert info['within_limit'] and info['pages'] <= 2 and info['steps'][0] == 'short versions'
