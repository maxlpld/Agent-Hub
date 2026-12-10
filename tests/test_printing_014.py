"""0.14 — the Daily Paper prints out of the box, and says clearly what is missing when it cannot.

On a Docker server the edition could not be printed: ``[Errno 2] No such file or directory: 'lp'``, "CUPS is not
installed", "No PDF renderer found". Now the image has the printing client, WeasyPrint's libraries and fonts and the
Python parts, the container reaches the server's CUPS through its socket, updates keep the parts, a Repair button
adds missing Python parts, every error is a sentence that says what to do, and a printing problem never stops the
edition. Colour printing can be turned off. (The image itself is checked on CI by tools/check_printing_image.sh.)"""
from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from engine_helpers import Api, install_fake

ROOT = Path(__file__).resolve().parents[1]


def _run(table):
    """A fake subprocess.run: answers by the command's first two words."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        key = ' '.join(cmd[:2])
        if key not in table:
            return types.SimpleNamespace(returncode=0, stdout='', stderr='')
        out = table[key]
        if isinstance(out, Exception):
            raise out
        return types.SimpleNamespace(returncode=out[0], stdout=out[1], stderr=out[2] if len(out) > 2 else '')
    run.calls = calls
    return run


# ------------------------------------------------------------------ clear messages
@pytest.mark.parametrize('raw, says', [
    (FileNotFoundError(2, "No such file or directory: 'lp'"), 'printing software (CUPS) is not installed'),
    ('no lpstat', 'printing software (CUPS) is not installed'),
    ('lpstat: Unable to connect to server: No such file or directory', 'cannot be reached'),
    ('lp: Error - scheduler not responding.\nscheduler is not running', 'cannot be reached'),
    ('lp: Error - scheduler not responding.', 'cannot be reached'),
    ('lp: Error - No default destination.', 'No printer is chosen'),
    ('lp: The printer or class does not exist.', 'not known to CUPS'),
    ('no printers', 'has no printer'),
])
def test_raw_errors_become_sentences_that_say_what_to_do(raw, says):
    from agent_hub.newspaper import printing
    text = printing.explain(raw, 'EPSON_ET_1810', platform='linux')
    assert says in text and 'Errno' not in text


def test_the_docker_fix_is_named_in_a_container(monkeypatch):
    from agent_hub.newspaper import printing
    monkeypatch.setenv('AGENT_HUB_CONTAINER', '1')
    text = printing.explain(FileNotFoundError(2, "No such file or directory: 'lp'"), platform='linux')
    assert 'install.sh | sudo bash -s -- --docker' in text and 'sudo apt install cups' in text


# ------------------------------------------------------------------ printers, status, colour
def test_printers_their_status_and_no_default():
    from agent_hub.newspaper import printing
    run = _run({'lpstat -r': (0, 'scheduler is running\n'),
                'lpstat -e': (0, 'EPSON_ET_1810_Series\nOffice\n'),
                'lpstat -d': (0, 'no system default destination\n'),
                'lpstat -p': (0, 'printer EPSON_ET_1810_Series is idle.  enabled since Thu\n'
                                 'printer Office disabled since Wed -\n\treason unknown\n')})
    found = printing.list_printers(run=run, platform='linux')
    assert found['printers'] == ['EPSON_ET_1810_Series', 'Office'] and found['default'] == ''
    assert found['status'] == {'EPSON_ET_1810_Series': 'ready', 'Office': 'paused'}
    c = printing.check({'printer': 'EPSON_ET_1810_Series'}, run=run, platform='linux')
    assert c['selected_state'] == 'ready' and c['cups_server'] and not any('No printer is chosen' in p for p in c['problems'])
    c = printing.check({}, run=run, platform='linux')            # no default, none chosen: said clearly
    assert any('No printer is chosen' in p for p in c['problems'])
    c = printing.check({'printer': 'Office'}, run=run, platform='linux')
    assert any('paused' in p for p in c['problems'])
    c = printing.check({'printer': 'Gone'}, run=run, platform='linux')
    assert any('"Gone" is not known' in p for p in c['problems'])


def test_colour_or_black_and_white():
    from agent_hub.newspaper import printing
    colour = printing.lp_command(Path('/tmp/x.pdf'), 'EPSON', 1, True, 'A4', color=True)
    grey = printing.lp_command(Path('/tmp/x.pdf'), 'EPSON', 1, True, 'A4', color=False)
    assert 'print-color-mode=color' in colour and 'print-color-mode=monochrome' not in colour
    assert 'print-color-mode=monochrome' in grey and 'ColorModel=Gray' in grey
    assert colour[:3] == ['lp', '-d', 'EPSON'] and colour[-1] == str(Path('/tmp/x.pdf'))
    from agent_hub.newspaper import settings
    assert settings.DEFAULTS['print_color'] is True


def test_printing_without_lp_says_so_and_does_not_raise(tmp_path):
    from agent_hub.newspaper import printing
    pdf = tmp_path / 'e.pdf'
    pdf.write_bytes(b'%PDF-1.4')
    run = _run({'lp -d': FileNotFoundError(2, "No such file or directory: 'lp'")})
    res = printing.print_file(pdf, {'printer': 'EPSON', 'print_color': False}, run=run, platform='linux')
    assert res['ok'] is False and 'not installed' in res['error']
    run = _run({'lp -d': (1, '', 'lp: Unable to connect to server'), 'lpstat -r': (0, 'scheduler is running')})
    res = printing.print_file(pdf, {'printer': 'EPSON'}, run=run, platform='linux')
    assert res['ok'] is False and 'cannot be reached' in res['error']
    run = _run({'lp -d': (0, 'request id is EPSON-12 (1 file(s))')})
    res = printing.print_file(pdf, {'printer': 'EPSON', 'print_color': False}, run=run, platform='linux')
    assert res['ok'] is True and res['error'] == '' and 'print-color-mode=monochrome' in run.calls[0]


# ------------------------------------------------------------------ the edition is never held up by printing
class _Store:
    def __init__(self, tmp):
        self.tmp = tmp
        self._state = {}

    def edition(self, eid):
        return {'id': eid, 'date': eid[:10], 'status': 'ready', 'articles': []}

    def editions(self):
        return [{'id': '2026-12-10-a', 'date': '2026-12-10', 'status': 'ready'}]

    def edition_dir(self, eid):
        return self.tmp

    def state(self):
        return dict(self._state)

    def update_state(self, **kw):
        self._state.update(kw)

    def save_edition(self, e):
        pass


def _job(tmp_path, conf, published):
    from agent_hub.newspaper import job as jobmod

    class Paper(jobmod.Newspaper):
        conf = None                         # the settings in memory instead of the data folder
    j = Paper.__new__(Paper)
    j.store = _Store(tmp_path)
    j.conf = conf
    j.devices = types.SimpleNamespace(online=lambda: [])
    j.hooks = types.SimpleNamespace(publish=lambda kind, **kw: published.append((kind, kw)))
    j._images = lambda e: {}
    return j


def test_a_failing_pdf_or_printer_never_raises_and_is_remembered(tmp_path, monkeypatch):
    import datetime as dt
    from agent_hub.newspaper import printing, render, settings
    conf = dict(settings.DEFAULTS, print_enabled=True, print_time='05:00', print_where='engine')
    published = []
    j = _job(tmp_path, conf, published)
    monkeypatch.setattr(render, 'fit_pages', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('No PDF renderer on this computer')))
    res = j.print_edition('2026-12-10-a')
    assert res['ok'] is False and 'No PDF renderer' in res['error']
    assert j.store.state()['last_print_error']['error'].startswith('No PDF renderer')
    monkeypatch.setattr(render, 'fit_pages', lambda *a, **k: (b'%PDF-1.4', {'pages': 1}))
    monkeypatch.setattr(printing, 'print_file', lambda path, conf: {'ok': False, 'error': 'The printing service (CUPS) cannot be reached.'})
    j._print_tick(dt.datetime(2026, 12, 10, 6, 0))                     # the scheduled print, after its time
    state = j.store.state()
    assert state['print_skipped'] == '2026-12-10' and 'cannot be reached' in state['last_print_error']['error']
    assert ('newspaper.print_failed', {'edition': '2026-12-10-a', 'error': 'The printing service (CUPS) cannot be reached.'}) in published
    monkeypatch.setattr(printing, 'print_file', lambda path, conf: {'ok': True, 'error': ''})
    assert j.print_latest()['ok'] is True and j.store.state()['last_print_ok']['edition'] == '2026-12-10-a'


def test_a_paired_desktop_gets_the_colour_choice(tmp_path):
    from agent_hub.newspaper import settings
    published = []
    j = _job(tmp_path, dict(settings.DEFAULTS, print_where='device', print_color=False), published)
    j.devices = types.SimpleNamespace(online=lambda: [{'id': 'd1', 'name': 'Desktop'}])
    j.print_pdf = lambda eid: tmp_path / 'print.pdf'
    assert j.print_edition('2026-12-10-a')['ok'] is True
    assert published[0][0] == 'newspaper.print' and published[0][1]['color'] is False


# ------------------------------------------------------------------ Repair: Mona's own folder for missing parts
def test_repair_installs_only_what_is_missing_into_monas_folder(tmp_path, monkeypatch):
    from agent_hub import extras
    monkeypatch.setattr(extras, 'folder', lambda: tmp_path / 'extras')
    monkeypatch.setattr(extras, 'missing', lambda name='newspaper': ['weasyprint>=60'])
    run = _run({})
    res = extras.install('newspaper', run=run)
    cmd = run.calls[0]
    assert res['ok'] and res['installed'] == ['weasyprint>=60']
    assert cmd[:4] == [sys.executable, '-m', 'pip', 'install'] and '--target' in cmd and cmd[-1] == 'weasyprint>=60'
    assert str(tmp_path / 'extras') in sys.path                            # importable right away
    sys.path.remove(str(tmp_path / 'extras'))


def test_updates_keep_the_daily_paper_parts():
    from agent_hub.engine import selfupdate
    assert selfupdate.NEWSPAPER_DEPS == ['weasyprint>=60', 'pymupdf>=1.23', 'pypdf>=4', 'pillow>=10']
    src = (ROOT / 'src' / 'agent_hub' / 'engine' / 'selfupdate.py').read_text()
    assert src.count('_newspaper_deps(') == 3                              # container, server, the helper


def test_the_docker_setup_has_everything_and_no_privileges():
    text = (ROOT / 'packaging' / 'docker-compose.yml').read_text()
    for pkg in ('cups-client', 'libpango-1.0-0', 'libpangoft2-1.0-0', 'libharfbuzz-subset0', 'fonts-dejavu-core',
                '"weasyprint>=60"', '"pymupdf>=1.23"', '"pypdf>=4"'):
        assert pkg in text, pkg
    assert '      CUPS_SERVER: /run/cups/cups.sock' in text
    assert '      - /run/cups:/run/cups:ro' in text and '      - agent-hub-home:/home/agenthub' in text
    import re
    keys = '\n'.join(line.split('#')[0] for line in text.splitlines())             # without the comments
    for forbidden in (r'^\s*privileged:', r'^\s*cap_add:', r'631', r'network_mode:\s*host', r'^\s*devices:'):
        assert not re.search(forbidden, keys, re.M), forbidden                        # no port, no privilege
    install = (ROOT / 'packaging' / 'install.sh').read_text()
    assert 'cups-client libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core' in install
    assert '"weasyprint>=60" "pymupdf>=1.23" "pypdf>=4"' in install
    ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text()
    assert 'tools/check_printing_image.sh' in ci


# ------------------------------------------------------------------ the routes
@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    from agent_hub.engine.runner import start
    handle = start(tmp_path / 'data', detect=False, ticker=False)
    install_fake(handle.engine)
    api = Api(handle.url, handle.token())
    api.call('PUT', '/api/v1/settings', {'first_run_done': True, 'mode': 'local'})
    yield handle, api
    handle.stop()


def test_check_and_print_latest_routes(hub):
    handle, api = hub
    c = api.get('/api/v1/newspaper/printing/check')
    for key in ('renderer', 'weasyprint', 'cups_client', 'cups_server', 'printers', 'selected', 'problems',
                'last_ok', 'last_error', 'system_fix', 'deployment'):
        assert key in c, key
    r = api.post('/api/v1/newspaper/printing/print-latest')
    assert r['ok'] is False and 'no edition yet' in r['error']
    api.call('PUT', '/api/v1/newspaper/settings', {'print_color': False})
    assert api.get('/api/v1/newspaper/settings')['print_color'] is False


def test_a_test_pdf_without_any_printer(hub):
    from agent_hub.newspaper import render
    handle, api = hub
    if not render.renderer_name():
        api.call('GET', '/api/v1/newspaper/printing/test-pdf', expect=400)          # says what is missing
        pytest.skip('no PDF renderer on this computer (CI checks the Docker image with WeasyPrint)')
    try:
        render.test_pdf()
    except Exception as exc:                                     # Playwright without a downloaded Chromium
        pytest.skip(f'the PDF renderer cannot run here: {str(exc).splitlines()[0]}')
    pdf = api.get('/api/v1/newspaper/printing/test-pdf')
    assert pdf[:4] == b'%PDF'


def test_no_printing_service_is_said_even_when_lpstat_lists_nothing_and_succeeds():
    """Found by the Docker check on CI: without a CUPS server, ``lpstat -e`` prints nothing and exits 0."""
    from agent_hub.newspaper import printing
    run = _run({'lpstat -r': (1, 'scheduler is not running\n'), 'lpstat -e': (0, '')})
    found = printing.list_printers(run=run, platform='linux')
    assert 'cannot be reached' in found['error'] and found['printers'] == []
    c = printing.check({}, run=run, platform='linux')
    assert c['cups_server'] is False and any('cannot be reached' in p for p in c['problems'])



def test_a_failed_print_without_a_printing_service_names_the_real_cause(tmp_path):
    """Found by the Docker check on CI: with no CUPS server, lp says "No default destination"."""
    from agent_hub.newspaper import printing
    pdf = tmp_path / 'e.pdf'
    pdf.write_bytes(b'%PDF-1.4')
    run = _run({'lp -n': (1, '', 'lp: Error - No default destination.'), 'lpstat -r': (1, 'scheduler is not running')})
    res = printing.print_file(pdf, {}, run=run, platform='linux')
    assert res['ok'] is False and 'cannot be reached' in res['error']
    run = _run({'lp -n': (1, '', 'lp: Error - No default destination.'), 'lpstat -r': (0, 'scheduler is running')})
    res = printing.print_file(pdf, {}, run=run, platform='linux')
    assert 'No printer is chosen' in res['error']
