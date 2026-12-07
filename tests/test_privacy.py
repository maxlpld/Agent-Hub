"""No personal data in the repository or the built package (tools/privacy_scan.py, also run by local-ci before
every push), and the scan itself finds what it must find."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import privacy_scan  # noqa: E402


def test_repository_is_clean():
    assert privacy_scan.scan_repo() == []


def test_scan_finds_personal_values():
    planted = '\n'.join(['path /home/alice/project', 'mail alice@uni-example.de', 'ip 100.64.12.7',
                         'token ghp_' + 'a' * 36, 'host laptop.tail9a8b.ts.net', 'the Nano Companion'])
    found = privacy_scan.scan_text('planted', planted)
    kinds = {f.split(': ')[1] for f in found}
    assert kinds == {'home path', 'e-mail address', 'IP address', 'token or key', 'tailnet name', 'private beta part'}
    assert privacy_scan.scan_text('ok', 'http://127.0.0.1:8765 me@example.org /home/agenthub myserver.tail1234.ts.net') == []
    # a merge made on github.com is committed by GitHub itself; any other address there is still a finding
    assert privacy_scan.scan_text('ok', 'GitHub <noreply@github.com>') == []
    assert privacy_scan.scan_text('x', 'alice@github.com') == ['x: e-mail address: alice@github.com']


def test_built_wheel_is_clean(tmp_path):
    r = subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-q', '-w', str(tmp_path),
                        str(ROOT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    wheel = next(tmp_path.glob('agent_hub-*.whl'))
    assert privacy_scan.scan_archive(wheel) == []
    import zipfile
    names = zipfile.ZipFile(wheel).namelist()
    assert any(n.endswith('web/src/index.html') or n.endswith('web/dist/index.html') for n in names)


def test_the_users_own_private_values_are_searched_without_being_printed(tmp_path, monkeypatch):
    """0.8: values of "Your details" / "Project values" on this computer, and a local word list, count as findings."""
    import json
    sys.path.insert(0, str(ROOT / 'tools'))
    import privacy_scan
    lib = tmp_path / 'share' / 'agent-hub' / 'library'
    (lib / 'p1').mkdir(parents=True)
    (lib / 'me.private.json').write_text(json.dumps({'name': 'Jane Q. Sample'}))
    (lib / 'p1' / 'profile.private.json').write_text(json.dumps({'staff.number': '998877'}))
    words = tmp_path / 'words.txt'
    words.write_text('# comment\nZebrafinch\n')
    monkeypatch.setenv('AGENT_HUB_DATA', str(tmp_path / 'share'))
    monkeypatch.setenv('AGENT_HUB_PRIVACY_WORDS', str(words))
    monkeypatch.setattr(privacy_scan, '_PERSONAL', None)
    found = privacy_scan.scan_text('x.md', 'Signed: jane q. sample, staff 998877, zebrafinch')
    assert sorted(found) == ['x.md: listed private word (line 2)', 'x.md: private value name',
                             'x.md: private value staff.number']
    assert not any('Jane' in f or '998877' in f for f in found)              # never printed
    monkeypatch.setattr(privacy_scan, '_PERSONAL', None)
