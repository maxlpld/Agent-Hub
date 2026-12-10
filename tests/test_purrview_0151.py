"""0.15.1: the paper is called Purrview, and its masthead shows only the date (no edition number, no reading time)."""
from pathlib import Path

from agent_hub.newspaper import render

ROOT = Path(__file__).resolve().parents[1]


def test_print_masthead_is_purrview_with_the_date_only():
    page = render.html_edition({'date': '2026-12-10', 'number': 7, 'reading_minutes': 15, 'articles': [], 'sources': []})
    head = page.split('<section', 1)[0]
    assert '<h1>Purrview</h1>' in head and '2026-12-10' in head
    assert 'Edition' not in head and 'min of reading' not in head and 'Daily Paper' not in page


def test_no_old_name_left_in_the_interface():
    for folder in ('src/agent_hub/web/src', 'src/agent_hub/ui', 'src/agent_hub/newspaper', 'src/agent_hub/engine'):
        for p in (ROOT / folder).rglob('*'):
            if p.suffix in ('.py', '.js', '.html', '.json') and 'vendor' not in p.parts:
                assert 'Daily Paper' not in p.read_text(encoding='utf8'), p
    js = (ROOT / 'src/agent_hub/web/src/js/newspaper.js').read_text(encoding='utf8')
    assert 'min of reading' not in js and '· Edition' not in js
