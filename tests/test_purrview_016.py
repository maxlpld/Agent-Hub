"""0.16: Purrview explains the paper — a pedagogical recap that keeps to the source, the key equations, and the
figures that illustrate it (their pictures cut from the PDF); the agents (Claude Code, Codex) write when no key or
local model can; an article that stays "abstract only" says why, and "Write it now" writes it."""
from __future__ import annotations

import io
import json
import types

import pytest

from newspaper_helpers import (API_BACKEND, CLAUDE_BACKEND, FakeNet, article_json, fake_generated_pages, make_hooks,
                               write_settings)


@pytest.fixture
def root(tmp_path):
    return tmp_path / 'data'


def recap_json():
    out = article_json(invented=False)
    out['recap'] = {'long': 'Topic A is hard to control.\n\nThe authors cooled System B to 4.2 K and used pulses. '
                            'The coherence time reached 12.5 ns. It lasted 99 days in a second sample.',
                    'short': 'Controlled at 4.2 K for 12.5 ns.'}
    out['key_equations'] = [{'latex': '$T_2 \\propto T^{-1.5}$', 'source_ref': 'p. 2',
                             'long': 'The coherence time falls with temperature.', 'short': 'Falls with T.'}]
    out['figures'] = [{'figure_index': 1, 'long': 'Coherence time against temperature.', 'short': 'T2 vs T.'},
                      {'figure_index': 2, 'long': 'The pulse sequence.', 'short': 'Pulses.'},
                      {'figure_index': 9, 'long': 'A figure that does not exist.', 'short': 'None.'}]
    return out


def _paper(root, monkeypatch, backends, writer=None):
    from agent_hub.newspaper import job
    fake_generated_pages(monkeypatch)
    write_settings(root)
    fake = FakeNet(writer=writer or (lambda body: recap_json()))
    hooks = make_hooks(fake, backends)
    return job.Newspaper(root, hooks), hooks, fake


def test_the_article_explains_the_paper_with_equations_and_figures(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch, [API_BACKEND])
    seen = []
    fake.writer = lambda body: (seen.append(body['messages'][0]['content']), recap_json())[1]
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    t = a['text']
    assert 'pedagogical' in seen[0] and '"recap"' in seen[0] and '"key_equations"' in seen[0]
    assert 'Topic A is hard to control.' in t['recap']['long'] and '\n\n' in t['recap']['long']
    assert '99 days' not in t['recap']['long'] and '12.5 ns' in t['recap']['long']        # checked against the source
    assert t['key_equations'][0]['latex'] == 'T_2 \\propto T^{-1.5}'
    assert [f['figure_index'] for f in t['figures']] == [1, 2]                              # figure 9 does not exist
    assert [f['index'] for f in a['figures']] == [1, 2] and a['figures'][0]['explain']['long']
    from agent_hub.newspaper import render
    page = render.article_html(a, 'long', private=True, image_data={1: b'\x89PNG fake'})
    assert 'The paper, explained' in page and 'Key equations' in page and '<h3>Figures</h3>' in page
    assert 'T<sub>2</sub>' in page and page.count('data:image/png') == 1


def test_an_older_answer_without_a_recap_is_still_valid():
    from agent_hub.newspaper import write
    art = write.validate(json.dumps(article_json(False)))
    assert art['recap'] is None and art['key_equations'] == [] and [f['figure_index'] for f in art['figures']] == [1]
    assert write.SCHEMA_VERSION == 2                                                   # older summaries are rewritten


def test_the_agents_write_when_nothing_else_can(root, monkeypatch):
    from agent_hub.newspaper import write
    calls = []

    def fake_run(args, input='', **kw):
        calls.append(args)
        return types.SimpleNamespace(returncode=0, stderr='', stdout=json.dumps(
            {'result': json.dumps(recap_json()), 'usage': {'input_tokens': 100, 'output_tokens': 50}}))
    monkeypatch.setattr(write.subprocess, 'run', fake_run)
    paper, hooks, fake = _paper(root, monkeypatch, [CLAUDE_BACKEND])
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    assert calls and calls[0][0] == 'claude' and a['text'] and a['text']['recap']
    assert a['writer'] == 'Claude Code'


def test_abstract_only_says_why_and_write_it_now_writes_it(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch, [])
    eid = paper.start(wait=True)
    e = paper.edition(eid)
    a = e['articles'][0]
    assert a['text'] is None and 'no model could write it' in a['why_plain']
    from agent_hub.newspaper import render
    assert a['why_plain'] in render.html_edition(e)
    # a writer appears (an API key was added): "Write it now" writes it from the kept full text
    hooks.backends = lambda: [API_BACKEND]
    out = paper.write_now(eid, a['key'])
    assert out['rewritten'] is True
    b = paper.edition(eid)['articles'][0]
    assert b['text']['recap'] and b['why_plain'] == '' and [f['index'] for f in b['figures']] == [1, 2]


def test_a_writer_error_is_explained(root, monkeypatch):
    paper, hooks, fake = _paper(root, monkeypatch, [API_BACKEND], writer=lambda body: {'not': 'an article'})
    eid = paper.start(wait=True)
    a = paper.edition(eid)['articles'][0]
    assert a['text'] is None and 'Not written' in a['why_plain'] and 'Write it now' in a['why_plain']


def test_figure_pictures_are_cut_from_the_pdf():
    from PIL import Image
    from agent_hub import doctools
    from agent_hub.newspaper import fulltext
    buf = io.BytesIO()
    Image.effect_noise((900, 700), 40).convert('RGB').save(buf, 'PNG')
    pdf = doctools.images_to_pdf([buf.getvalue()])
    png = fulltext.figure_crop(pdf, 1, 1)
    assert png and png.startswith(b'\x89PNG')
    assert Image.open(io.BytesIO(png)).size[0] >= 300
    assert fulltext.figure_crop(doctools.text_to_pdf('only text', markdown=False), 1, 1) is None
